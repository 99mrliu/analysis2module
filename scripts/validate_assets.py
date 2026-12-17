#!/usr/bin/env python3
"""Run static checks or explicitly authorized original-versus-module comparisons."""
from __future__ import annotations

import argparse
import json
import inspect
import math
import os
import runpy
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

RESULT_PREFIX = "__A2M_RESULT__"


def _identifier(value: str) -> str:
    import keyword
    import re

    name = re.sub(r"\W", "_", value)
    if not name or name[0].isdigit():
        name = "value_" + name
    return name + "_value" if keyword.iskeyword(name) else name


def _source(raw: dict) -> str:
    source = raw.get("source", "")
    return "".join(source) if isinstance(source, list) else str(source)


def _json_safe(value):
    if hasattr(value, "tolist"):
        return _json_safe(value.tolist())
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except (ValueError, TypeError):
            pass
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return repr(value)


def _compare(left, right, mode: str, rtol: float = 1e-7, atol: float = 1e-9) -> bool:
    if mode == "numeric" and isinstance(left, (int, float)) and isinstance(right, (int, float)) and not isinstance(left, bool) and not isinstance(right, bool):
        return math.isclose(left, right, rel_tol=rtol, abs_tol=atol)
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_compare(left[key], right[key], mode, rtol, atol) for key in left)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(_compare(a, b, mode, rtol, atol) for a, b in zip(left, right))
    return left == right


@contextmanager
def _working_directory(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _setup_files(workdir: Path, files: list[dict]) -> None:
    for item in files:
        target = (workdir / item["path"]).resolve()
        if not target.is_relative_to(workdir.resolve()):
            raise ValueError(f"setup file escapes the temporary directory: {item['path']}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item.get("content", ""), encoding="utf-8")


def _arguments(task: dict, inputs: dict, module: bool, function) -> dict:
    signature = inspect.signature(function)
    values = {}
    endpoints = list(task["inputs"]) + [endpoint for endpoint in task["outputs"] if endpoint.get("path")]
    for endpoint in endpoints:
        name = endpoint["name"]
        parameter = _identifier(name) if module and "cells" in task["code"] else endpoint.get("variable") or name
        if name not in inputs:
            parameter_spec = signature.parameters.get(parameter)
            has_default = parameter_spec is not None and parameter_spec.default is not inspect.Parameter.empty
            if not endpoint.get("required", True) or has_default:
                continue
            raise ValueError(f"validation input is missing: {name}")
        values[parameter] = inputs[name]
    return values


def _invoke_operator(function, values):
    parameters = inspect.signature(function).parameters
    unexpected = set(values) - set(parameters)
    if unexpected:
        raise TypeError(f"unexpected arguments: {sorted(unexpected)}")
    missing = [
        name for name, parameter in parameters.items()
        if name not in values and parameter.default is inspect.Parameter.empty
        and parameter.kind not in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}
    ]
    if missing:
        raise TypeError(f"missing required arguments: {missing}")
    positional = []
    keywords = {}
    for name, parameter in parameters.items():
        if name not in values:
            continue
        value = values[name]
        if parameter.kind is inspect.Parameter.POSITIONAL_ONLY:
            positional.append(value)
        elif parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            positional.extend(value)
        elif parameter.kind is inspect.Parameter.VAR_KEYWORD:
            keywords.update(value)
        else:
            keywords[name] = value
    return function(*positional, **keywords)


def _returned_outputs(result, outputs: list[dict]) -> dict:
    variables = [endpoint["variable"] for endpoint in outputs if endpoint.get("variable")]
    if not variables:
        return {}
    if len(variables) == 1:
        return {variables[0]: result}
    if not isinstance(result, (list, tuple)) or len(result) != len(variables):
        raise ValueError("operator return does not match declared output variables")
    return dict(zip(variables, result))


def _file_outputs(task: dict, inputs: dict, original: bool) -> dict:
    outputs = {}
    for endpoint in task["outputs"]:
        if not endpoint.get("path"):
            continue
        path = endpoint["path"] if original else inputs.get(endpoint["name"], endpoint["path"])
        outputs[endpoint["name"]] = Path(path).read_text(encoding="utf-8")
    return outputs


def _run_original(task: dict, source_root: Path, scaffold: Path, inputs: dict, setup_files: list[dict]) -> dict:
    code = task["code"]
    with tempfile.TemporaryDirectory(prefix="a2m-original-") as tmp:
        workdir = Path(tmp)
        _setup_files(workdir, setup_files)
        with _working_directory(workdir):
            if "cells" in code:
                notebook_path = next(
                    source_root / source["path"]
                    for source in task["sources"]
                    if source["id"] == code["source"]
                )
                notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
                namespace = dict(inputs)
                for index in code["cells"]:
                    exec(compile(_source(notebook["cells"][index]), f"<cell-{index}>", "exec"), namespace)
                outputs = {endpoint["variable"]: namespace[endpoint["variable"]] for endpoint in task["outputs"] if endpoint.get("variable")}
            else:
                source_path = next(
                    source_root / source["path"]
                    for source in task["sources"]
                    if source["id"] == code["source"]
                )
                namespace = runpy.run_path(str(source_path))
                function = namespace[code["symbol"]]
                result = _invoke_operator(function, _arguments(task, inputs, module=False, function=function))
                outputs = _returned_outputs(result, task["outputs"])
            outputs.update(_file_outputs(task, inputs, original=True))
    return _json_safe(outputs)


def _run_module(task: dict, scaffold: Path, inputs: dict, setup_files: list[dict]) -> dict:
    code = task["code"]
    with tempfile.TemporaryDirectory(prefix="a2m-module-") as tmp:
        workdir = Path(tmp)
        _setup_files(workdir, setup_files)
        operator = scaffold / "operators" / f"{task['id']}.py"
        namespace = runpy.run_path(str(operator))
        symbol = code.get("symbol", task["id"])
        with _working_directory(workdir):
            function = namespace[symbol]
            result = _invoke_operator(function, _arguments(task, inputs, module=True, function=function))
            outputs = _returned_outputs(result, task["outputs"])
            outputs.update(_file_outputs(task, inputs, original=False))
    return _json_safe(outputs)


def _run_case(blueprint: dict, case: dict, scaffold: Path, source_root: Path) -> dict:
    task = next(task for task in blueprint["tasks"] if task["id"] == case["task"])
    task = {**task, "sources": blueprint["sources"]}
    outcomes = {}
    for label, runner in (
        ("original", lambda: _run_original(task, source_root, scaffold, case["inputs"], case.get("setup_files", []))),
        ("module", lambda: _run_module(task, scaffold, case["inputs"], case.get("setup_files", []))),
    ):
        try:
            outcomes[label] = {"status": "passed", "outputs": runner()}
        except Exception as error:
            outcomes[label] = {"status": "error", "error": f"{type(error).__name__}: {error}"}
    if outcomes["original"]["status"] == "error" or outcomes["module"]["status"] == "error":
        comparison = "error"
    else:
        original_outputs = outcomes["original"]["outputs"]
        module_outputs = outcomes["module"]["outputs"]
        comparison = "match" if _compare(original_outputs, module_outputs, case.get("compare", "exact")) else "mismatch"
        expected = case.get("expected_outputs")
        if expected is not None and not _compare(module_outputs, _json_safe(expected), case.get("compare", "exact")):
            comparison = "expected_mismatch"
    return {"id": case["id"], "task": case["task"], "comparison": comparison, **outcomes}


def _static_results(blueprint: dict, scaffold: Path) -> list[str]:
    if not scaffold.is_dir():
        raise ValueError(f"scaffold directory is missing: {scaffold}")
    expected = [f"{task['id']}.py" for task in blueprint["tasks"] if task["conversion_status"] == "extractable"]
    if not expected:
        raise ValueError("no executable operators available for static validation")
    operators = scaffold / "operators"
    if expected and not operators.is_dir():
        raise ValueError(f"operators directory is missing: {operators}")
    missing = [name for name in expected if not (operators / name).is_file()]
    if missing:
        raise ValueError(f"expected operators are missing: {', '.join(missing)}")
    checked = []
    for name in expected:
        path = operators / name
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
        checked.append(name)
    return checked


def validate_assets(blueprint: dict, scaffold: Path, source_root: Path, execute: bool = False) -> dict:
    scaffold = Path(scaffold)
    try:
        checked = _static_results(blueprint, scaffold)
    except SyntaxError as error:
        return {
            "status": "failed",
            "mode": "static_only",
            "run_status": "not_run",
            "output_status": "not_checked",
            "errors": [f"{error.filename}:{error.lineno}:{error.offset}: {error.msg}"],
            "error_details": [{
                "type": "syntax_error",
                "path": error.filename,
                "line": error.lineno,
                "column": error.offset,
                "message": error.msg,
            }],
            "cases": [],
        }
    except (OSError, ValueError) as error:
        return {
            "status": "failed",
            "mode": "static_only",
            "run_status": "not_run",
            "output_status": "not_checked",
            "errors": [str(error)],
            "cases": [],
        }
    if not execute or not blueprint["validation"]["cases"]:
        return {
            "status": "static_passed",
            "mode": "static_only",
            "run_status": "not_run",
            "output_status": "not_checked",
            "checked_operators": checked,
            "cases": [],
            "warning": "no validation cases" if execute else None,
        }

    case_results = []
    for case in blueprint["validation"]["cases"]:
        with tempfile.TemporaryDirectory(prefix="a2m-validation-payload-") as tmp:
            payload = Path(tmp) / "case.json"
            payload.write_text(json.dumps({
                "blueprint": blueprint,
                "case": case,
                "scaffold": str(scaffold.resolve()),
                "source_root": str(Path(source_root).resolve()),
            }), encoding="utf-8")
            try:
                completed = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), "--worker", str(payload)],
                    capture_output=True,
                    text=True,
                    timeout=case.get("timeout_seconds", 30),
                    check=False,
                )
                lines = [line for line in completed.stdout.splitlines() if line.startswith(RESULT_PREFIX)]
                if completed.returncode != 0 or not lines:
                    result = {"id": case["id"], "comparison": "error", "error": completed.stderr.strip() or completed.stdout.strip()}
                else:
                    result = json.loads(lines[-1][len(RESULT_PREFIX):])
            except subprocess.TimeoutExpired:
                result = {"id": case["id"], "comparison": "error", "error": "validation timed out"}
        case_results.append(result)
    matched = all(result["comparison"] == "match" for result in case_results)
    run_status = "passed" if all(
        result.get("original", {}).get("status") == "passed" and result.get("module", {}).get("status") == "passed"
        for result in case_results
    ) else "failed"
    comparisons = {result["comparison"] for result in case_results}
    if matched:
        output_status = "matched"
    elif "expected_mismatch" in comparisons:
        output_status = "expected_mismatch"
    elif "error" in comparisons:
        output_status = "error"
    else:
        output_status = "mismatch"
    return {
        "status": "output_matched" if matched else "failed",
        "mode": "execute",
        "run_status": run_status,
        "output_status": output_status,
        "checked_operators": checked,
        "cases": case_results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blueprint", type=Path, nargs="?")
    parser.add_argument("--scaffold", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        payload = json.loads(args.worker.read_text(encoding="utf-8"))
        result = _run_case(payload["blueprint"], payload["case"], Path(payload["scaffold"]), Path(payload["source_root"]))
        print(RESULT_PREFIX + json.dumps(result))
        return 0
    if not args.blueprint or not args.scaffold:
        parser.error("blueprint and --scaffold are required outside worker mode")
    blueprint = json.loads(args.blueprint.read_text(encoding="utf-8"))
    result = validate_assets(blueprint, args.scaffold, args.blueprint.resolve().parent, execute=args.execute)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] in {"static_passed", "output_matched"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
