#!/usr/bin/env python3
"""Render review files and real notebook-derived operators from a module blueprint."""
from __future__ import annotations

import argparse
import ast
import json
import keyword
import re
import symtable
import sys
import warnings
from pathlib import Path

from check_blueprint import validate_blueprint


MISSING = object()


CLI_HELPERS = '''
import inspect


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


def _parse_cli_value(value, value_type, value_format):
    if value_format == "json":
        with open(value, encoding="utf-8") as handle:
            return json.load(handle)
    if value_format == "csv":
        with open(value, encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))
    if value_type == "integer":
        return int(value)
    if value_type == "number":
        return float(value)
    if value_type == "boolean":
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        raise ValueError(f"invalid boolean: {value}")
    return value


def _print_cli_result(result):
    if result is None:
        return
    try:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except TypeError as error:
        raise TypeError("result is not JSON serializable; declare a file output instead") from error
'''


def _ordered_tasks(blueprint: dict) -> list[dict]:
    tasks = {task["id"]: task for task in blueprint["tasks"]}
    ordered: list[str] = []
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visited:
            return
        visited.add(task_id)
        for dependency in tasks[task_id]["depends_on"]:
            if dependency in tasks:
                visit(dependency)
        ordered.append(task_id)

    for task_id in tasks:
        visit(task_id)
    return [tasks[task_id] for task_id in ordered]


def _evidence(task: dict) -> str:
    return "; ".join(f"{item['source']}: {item['locator']}" for item in task["evidence"])


def _implementation(task: dict) -> str:
    implementation = task["implementation"]
    parts = [implementation["strategy"]]
    for field in ("reference", "api", "version"):
        if implementation.get(field):
            parts.append(f"{field}: {implementation[field]}")
    return "; ".join(parts)


def _code_ref(task: dict) -> str:
    code = task.get("code")
    if code is None:
        return "no extractable implementation"
    if "cells" in code:
        return f"{code['source']}:cells {', '.join(str(cell) for cell in code['cells'])}"
    return f"{code['source']}:symbol {code['symbol']}"


def render_review(blueprint: dict) -> str:
    project = blueprint["project"]
    lines = [
        f"# {project.get('title') or project['name']}",
        "",
        "This review is generated from `module-blueprint.json`. Edit the blueprint, not this report.",
        "",
        "## Target results",
        "",
    ]
    lines += [f"- `{target}`" for target in blueprint["targets"]] or ["- Whole-notebook analysis"]
    example = blueprint["example"]
    execution = blueprint["execution"]
    lines += [
        "",
        "## Minimal example",
        "",
        f"- Kind: `{example['kind']}`",
        f"- Path: `{example['path']}`",
        f"- Reason: {example['reason']}",
        f"- Run command: {example['run_command']}",
        "",
        "## Execution",
        "",
        f"- Status: `{execution['status']}`",
        f"- Validation status: `{blueprint['validation']['status']}`",
    ]
    lines += [f"- Evidence: {item}" for item in execution["evidence"]]
    lines += ["", "## Sources", "", "| ID | Type | Path |", "|---|---|---|"]
    lines += [f"| {source['id']} | {source['type']} | `{source['path']}` |" for source in blueprint["sources"]]
    lines += [
        "",
        "## Operator plan",
        "",
        "| Task | Code reference | CLI | Composition | Conversion | Implementation | Depends on | Evidence |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for task in _ordered_tasks(blueprint):
        lines.append(
            f"| `{task['id']}` — {task['name']} | {_code_ref(task)} | {task['cli']} | {task['composition_mode']} | "
            f"{task['conversion_status']} | "
            f"{_implementation(task)} | {', '.join(task['depends_on']) or '—'} | {_evidence(task)} |"
        )
    lines += ["", "## Port links", ""]
    for link in blueprint["links"]:
        lines.append(f"- `{link['from']['task']}.{link['from']['port']}` → `{link['to']['task']}.{link['to']['port']}`")
    lines += ["", "## Environment", "", f"- Python: `{blueprint['environment']['python']}`"]
    for dependency in blueprint["environment"]["dependencies"]:
        lines.append(f"- `{dependency['name']}` `{dependency['version']}` — {dependency['evidence']}")
    lines += ["", "## Open questions", ""]
    questions = list(blueprint["open_questions"])
    questions += [f"{task['id']}: {item}" for task in blueprint["tasks"] for item in task.get("unknowns", [])]
    lines += [f"- {item}" for item in questions] or ["- None recorded."]
    lines += [
        "",
        "## Validation boundary",
        "",
        "Operators preserve extracted notebook code. Review manual steps and run them on representative data before treating the assets as reusable or scientifically equivalent.",
        "",
    ]
    return "\n".join(lines)


def _identifier(value: str) -> str:
    name = re.sub(r"\W", "_", value)
    if not name or name[0].isdigit():
        name = "value_" + name
    if keyword.iskeyword(name):
        name += "_value"
    return name


def _source(raw: dict) -> str:
    source = raw.get("source", "")
    return "".join(source) if isinstance(source, list) else str(source)


def _load_sources(blueprint: dict, source_root: Path) -> dict[str, object]:
    package_sources = {
        task["code"]["source"]
        for task in blueprint["tasks"]
        if task.get("code") and task["implementation"]["strategy"] == "reuse_package" and "symbol" in task["code"]
    }
    loaded = {}
    for source in blueprint["sources"]:
        if source["type"] not in {"notebook", "python"} or source["id"] in package_sources:
            continue
        path = Path(source_root) / source["path"]
        try:
            content = path.read_text(encoding="utf-8")
            loaded[source["id"]] = json.loads(content) if source["type"] == "notebook" else content
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"cannot read source {source['id']}: {error}") from None
    return loaded


def _imports(notebook: dict, selected_nodes: list[ast.AST]) -> list[str]:
    required_names = {
        node.id
        for selected in selected_nodes
        for node in ast.walk(selected)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    imports: list[str] = []
    for cell in notebook.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(_source(cell))
        except SyntaxError:
            continue
        for node in tree.body:
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.Import):
                bound = {alias.asname or alias.name.split(".")[0] for alias in node.names}
            else:
                bound = {alias.asname or alias.name for alias in node.names}
            if bound & required_names:
                text = ast.unparse(node)
                if text not in imports:
                    imports.append(text)
    return imports


def _cli_argument(argument: dict) -> str:
    name = argument["name"]
    if argument["parse"]:
        return f"_parse_cli_value(args.{name}, {argument['type']!r}, {argument['format']!r})"
    return f"args.{name}"


def _default_expressions(arguments: list[dict]) -> list[ast.AST]:
    defaults = []
    optional_seen = False
    for argument in arguments:
        if argument["required"]:
            if optional_seen:
                raise ValueError(f"task {argument.get('task_id', '')}: optional inputs must follow required inputs")
            continue
        optional_seen = True
        value = None if argument["default"] is MISSING else argument["default"]
        defaults.append(ast.parse(repr(value), mode="eval").body)
    return defaults


class Parameterize(ast.NodeTransformer):
    def __init__(self, paths: dict[str, str], variables: dict[str, str]):
        self.paths = paths
        self.variables = variables

    def visit_Constant(self, node):
        if isinstance(node.value, str) and node.value in self.paths:
            replacement = ast.Name(id=self.paths[node.value], ctx=ast.Load())
            return ast.copy_location(replacement, node)
        return node

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in self.variables:
            node.id = self.variables[node.id]
        return node


def _arguments(task: dict) -> list[dict]:
    arguments = []
    for endpoint in task["inputs"]:
        arguments.append({
            "name": _identifier(endpoint["name"]),
            "type": endpoint["type"],
            "format": endpoint["format"],
            "path": endpoint.get("path"),
            "variable": endpoint.get("variable"),
            "parameter": _identifier(endpoint["name"]),
            "required": endpoint["required"],
            "default": endpoint.get("default", MISSING),
            "parse": True,
        })
    for endpoint in task["outputs"]:
        if endpoint.get("path"):
            arguments.append({
                "name": _identifier(endpoint["name"]),
                "type": endpoint["type"],
                "format": endpoint["format"],
                "path": endpoint["path"],
                "variable": endpoint.get("variable"),
                "parameter": endpoint.get("variable") or _identifier(endpoint["name"]),
                "required": endpoint.get("required", True),
                "default": endpoint.get("default", MISSING),
                "parse": False,
            })
    names = [argument["name"] for argument in arguments]
    if len(names) != len(set(names)):
        raise ValueError(f"task {task['id']}: endpoint names are not unique after Python normalization")
    return arguments


def _main_lines(task: dict, symbol: str, arguments: list[dict]) -> list[str]:
    description = json.dumps(f"{task['name']}. Extracted from {task['code']['source']}.")
    lines = ["", "", "def main() -> int:", f"    parser = argparse.ArgumentParser(description={description})"]
    for argument in arguments:
        lines.append(
            f"    parser.add_argument('--{argument['name'].replace('_', '-')}', "
            f"required={argument['required']}, help={json.dumps(argument['type'])})"
        )
    lines += ["    args = parser.parse_args()", "    values = {}"]
    for argument in arguments:
        assignment = f"values[{json.dumps(argument['parameter'])}] = {_cli_argument(argument)}"
        if argument["required"]:
            lines.append(f"    {assignment}")
        else:
            lines += [f"    if args.{argument['name']} is not None:", f"        {assignment}"]
    lines += [
        f"    result = _invoke_operator({symbol}, values)",
        "    _print_cli_result(result)",
        "    return 0",
        "",
        "",
        "if __name__ == '__main__':",
        "    raise SystemExit(main())",
    ]
    return lines


def _notebook_operator(task: dict, notebook: dict, include_cli: bool) -> str:
    code = task["code"]
    arguments = _arguments(task)
    paths = {argument["path"]: argument["name"] for argument in arguments if argument["path"]}
    variables = {
        argument["variable"]: argument["name"]
        for argument in arguments
        if argument["variable"] and argument["variable"] != argument["name"]
    }
    body = []
    for index in code["cells"]:
        try:
            raw = notebook["cells"][index]
        except IndexError:
            raise ValueError(f"task {task['id']}: notebook cell {index} does not exist") from None
        if raw.get("cell_type") != "code":
            raise ValueError(f"task {task['id']}: notebook cell {index} is not a code cell")
        try:
            tree = ast.parse(_source(raw))
        except SyntaxError:
            raise ValueError(f"task {task['id']}: cell {index} is not standalone Python; use manual_review") from None
        parameterize = Parameterize(paths, variables)
        body.extend(parameterize.visit(node) for node in tree.body)

    returns = [output["variable"] for output in task["outputs"] if output.get("variable")]
    if returns:
        body.append(ast.Return(value=ast.Tuple(elts=[ast.Name(id=name, ctx=ast.Load()) for name in returns], ctx=ast.Load()) if len(returns) > 1 else ast.Name(id=returns[0], ctx=ast.Load())))
    function = ast.FunctionDef(
        name=task["id"],
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg=argument["name"]) for argument in arguments],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=_default_expressions(arguments),
        ),
        body=body or [ast.Pass()],
        decorator_list=[],
        returns=None,
        type_comment=None,
    )
    ast.fix_missing_locations(function)
    lines = ["#!/usr/bin/env python3", *_imports(notebook, body)]
    if include_cli:
        lines.extend(["import argparse", "import csv", "import json", CLI_HELPERS])
    lines += [
        "",
        f"IMPLEMENTATION = {task['implementation']!r}",
        f"SOURCE_REF = {code!r}",
        "",
        ast.unparse(function),
    ]
    if include_cli:
        lines += _main_lines(task, task["id"], arguments)
    source = "\n".join(lines) + "\n"
    compile(source, f"<{task['id']}>", "exec")
    return source


def _source_cli_arguments(task: dict, available: set[str] | None, optional_parameters: set[str]) -> list[dict]:
    arguments = []
    endpoints = [(endpoint, True) for endpoint in task["inputs"]] + [
        (endpoint, False) for endpoint in task["outputs"] if endpoint.get("path")
    ]
    for endpoint, parse in endpoints:
        parameter = endpoint.get("variable") or endpoint["name"]
        if available is not None and parameter not in available:
            raise ValueError(f"task {task['id']}: function has no parameter {parameter!r}")
        required = endpoint.get("required", True) and parameter not in optional_parameters
        arguments.append({
            "name": _identifier(endpoint["name"]),
            "parameter": parameter,
            "type": endpoint["type"],
            "format": endpoint["format"],
            "parse": parse,
            "required": required,
        })
    return arguments


def _package_operator(task: dict, include_cli: bool) -> str:
    code = task["code"]
    implementation = task["implementation"]
    module = implementation["reference"]
    symbol = code["symbol"]
    if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", module) or not symbol.isidentifier():
        raise ValueError(f"task {task['id']}: reuse_package requires an importable module reference and public symbol")
    lines = ["#!/usr/bin/env python3", f"from {module} import {symbol}"]
    if include_cli:
        lines.extend(["import argparse", "import csv", "import json", CLI_HELPERS])
    lines += ["", f"IMPLEMENTATION = {implementation!r}", f"SOURCE_REF = {code!r}"]
    if include_cli:
        arguments = _source_cli_arguments(task, None, set())
        lines += _main_lines(task, symbol, arguments)
    source = "\n".join(lines) + "\n"
    compile(source, f"<{task['id']}>", "exec")
    return source


def _python_operator(task: dict, source_text: str, include_cli: bool, dependencies: list[dict]) -> str:
    if task["implementation"]["strategy"] == "reuse_package":
        return _package_operator(task, include_cli)
    code = task["code"]
    symbol = code["symbol"]
    try:
        tree = ast.parse(source_text)
    except SyntaxError as error:
        raise ValueError(f"task {task['id']}: invalid Python source: {error}") from None
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    if symbol not in functions:
        raise ValueError(f"task {task['id']}: top-level function {symbol!r} was not found; use manual_review for other symbols")

    needed: set[str] = set()

    def include_dependencies(name: str) -> None:
        if name in needed:
            return
        needed.add(name)
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Name) and node.id in functions:
                include_dependencies(node.id)

    include_dependencies(symbol)
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in needed]

    module_table = symtable.symtable(source_text, f"<{task['id']}>", "exec")
    function_tables = {child.get_name(): child for child in module_table.get_children() if child.get_type() == "function"}
    referenced_globals: set[str] = set()
    for name in needed:
        for table_symbol in function_tables[name].get_symbols():
            if table_symbol.is_referenced() and (table_symbol.is_global() or table_symbol.is_free()):
                referenced_globals.add(table_symbol.get_name())

    import_nodes: dict[int, set[str]] = {}
    import_roots: dict[int, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            import_nodes[id(node)] = {alias.asname or alias.name.split(".")[0] for alias in node.names}
            import_roots[id(node)] = next(iter(node.names)).name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            import_nodes[id(node)] = {alias.asname or alias.name for alias in node.names}
            import_roots[id(node)] = (node.module or "").split(".")[0]

    constant_nodes: dict[int, set[str]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not all(isinstance(target, ast.Name) for target in targets):
            continue
        try:
            ast.literal_eval(node.value)
        except (ValueError, TypeError, SyntaxError):
            continue
        constant_nodes[id(node)] = {target.id for target in targets}

    available = set(functions) | set(dir(__builtins__))
    for names in import_nodes.values():
        available.update(names)
    for names in constant_nodes.values():
        available.update(names)
    unresolved = sorted(referenced_globals - available)
    if unresolved:
        raise ValueError(f"task {task['id']}: unresolved global {unresolved[0]!r}; dependency closure requires manual_review")

    declared = {dependency["name"] for dependency in dependencies}
    needed_imports = []
    for node in tree.body:
        if id(node) not in import_nodes or not (import_nodes[id(node)] & referenced_globals):
            continue
        if isinstance(node, ast.ImportFrom) and node.level:
            raise ValueError(f"task {task['id']}: dependency closure cannot include relative imports; use manual_review")
        root = import_roots[id(node)]
        if root not in sys.stdlib_module_names and root not in declared:
            raise ValueError(f"task {task['id']}: undeclared dependency {root!r}; use manual_review")
        needed_imports.append(node)
    needed_constants = [node for node in tree.body if id(node) in constant_nodes and constant_nodes[id(node)] & referenced_globals]
    support_nodes = sorted([*needed_imports, *needed_constants], key=lambda node: node.lineno)
    imports = [ast.unparse(node) for node in support_nodes]
    lines = ["#!/usr/bin/env python3", *imports]
    if include_cli:
        lines.extend(["import argparse", "import csv", "import json", CLI_HELPERS])
    lines += ["", f"IMPLEMENTATION = {task['implementation']!r}", f"SOURCE_REF = {code!r}", ""]
    lines += [ast.unparse(node) for node in selected]

    if include_cli:
        signature = functions[symbol].args
        available = {
            arg.arg
            for arg in [
                *signature.posonlyargs,
                *signature.args,
                *signature.kwonlyargs,
            ]
        }
        positional = list(signature.args)
        default_count = len(signature.defaults)
        optional_parameters = {
            arg.arg for arg in positional[len(positional) - default_count:] if default_count
        }
        optional_parameters.update(
            arg.arg for arg, default in zip(signature.kwonlyargs, signature.kw_defaults) if default is not None
        )
        arguments = _source_cli_arguments(task, available, optional_parameters)
        lines += _main_lines(task, symbol, arguments)
    source = "\n".join(lines) + "\n"
    compile(source, f"<{task['id']}>", "exec")
    return source


def _dag(tasks: list[dict], project: str, links: list[dict], validation: dict) -> str:
    nodes = [{
        "id": task["id"],
        "name": task["name"],
        "code": task["code"],
        "inputs": task["inputs"],
        "outputs": task["outputs"],
        "depends_on": task["depends_on"],
        "evidence": task["evidence"],
        "implementation": task["implementation"],
        "composition_mode": task["composition_mode"],
        "cli": task["cli"],
        "conversion_status": task["conversion_status"],
    } for task in tasks]
    edges = [{"from": dependency, "to": task["id"]} for task in tasks for dependency in task["depends_on"]]
    return json.dumps({
        "schema_version": "0.3.0",
        "engine": "neutral",
        "project": project,
        "nodes": nodes,
        "edges": edges,
        "links": links,
        "validation": validation,
    }, indent=2) + "\n"


def _manual_warnings(blueprint: dict) -> list[str]:
    return [
        f"task {task['id']}: manual_review required; no executable operator was generated"
        for task in blueprint["tasks"]
        if task["conversion_status"] == "manual_review"
    ]


def render_scaffold(blueprint: dict, output: Path, review_only: bool = False, source_root: Path | None = None) -> list[Path]:
    validation = validate_blueprint(blueprint)
    if not validation["ok"]:
        raise ValueError("; ".join(validation["errors"]))
    output = Path(output)
    ordered = _ordered_tasks(blueprint)
    warnings = validation["warnings"] + _manual_warnings(blueprint)
    files: dict[str, str] = {}
    if not review_only:
        if any(task["conversion_status"] != "manual_review" for task in ordered):
            sources = _load_sources(blueprint, Path(source_root or Path.cwd()))
            for task in ordered:
                if task["conversion_status"] == "manual_review":
                    continue
                code = task["code"]
                include_cli = task["cli"]
                if task["implementation"]["strategy"] == "reuse_package" and "symbol" in code:
                    content = _package_operator(task, include_cli)
                    files[f"scaffold/operators/{task['id']}.py"] = content
                    continue
                source = sources[code["source"]]
                if "cells" in code:
                    content = _notebook_operator(task, source, include_cli)
                else:
                    content = _python_operator(task, source, include_cli, blueprint["environment"]["dependencies"])
                files[f"scaffold/operators/{task['id']}.py"] = content
        if "workflow_dag" in blueprint["deliverables"]:
            files["scaffold/workflow/dag.json"] = _dag(
                ordered,
                blueprint["project"]["name"],
                blueprint["links"],
                blueprint["validation"],
            )
        files["scaffold/environment.json"] = json.dumps({
            **blueprint["environment"],
            "status": "declared evidence, not an exhaustive lockfile",
        }, indent=2) + "\n"
        for relative in files:
            path = output / relative
            if path.exists():
                raise FileExistsError(f"refusing to overwrite generated scaffold: {path}")

    output.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    review = output / "review.md"
    review.write_text(render_review(blueprint), encoding="utf-8")
    written.append(review)
    for relative, content in files.items():
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    checks = output / "checks.json"
    checks.write_text(json.dumps({
        **validation,
        "warnings": warnings,
        "complete": not _manual_warnings(blueprint),
        "execution": blueprint["execution"],
        "validation": blueprint["validation"],
        "static_only": True,
        "review_only": review_only,
        "generated": [path.relative_to(output).as_posix() for path in written],
    }, indent=2) + "\n", encoding="utf-8")
    written.append(checks)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blueprint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-only", action="store_true")
    args = parser.parse_args()
    try:
        blueprint = json.loads(args.blueprint.read_text(encoding="utf-8"))
        written = render_scaffold(
            blueprint,
            args.output,
            review_only=args.review_only,
            source_root=args.blueprint.resolve().parent,
        )
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, indent=2))
        return 1
    print(json.dumps({"ok": True, "generated": [str(path) for path in written]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
