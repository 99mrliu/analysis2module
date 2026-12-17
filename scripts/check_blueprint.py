#!/usr/bin/env python3
"""Validate an Analysis2Module blueprint using only the standard library."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

KINDS = {"data_analysis", "algorithm_operator", "workflow_step", "non_computational", "uncertain"}
DELIVERABLES = {"python_cli", "workflow_dag"}
COMPOSITION_MODES = {"standalone", "workflow", "both"}
CONVERSION_STATUSES = {"extractable", "manual_review"}
CONFIDENCE = {"explicit", "inferred", "uncertain"}
IMPLEMENTATION_STRATEGIES = {"reuse_package", "reuse_repository", "reuse_checkpoint", "reimplement", "unknown"}
EXAMPLE_KINDS = {"official_fixture", "official_example", "paper_case", "synthetic", "user_provided", "unresolved"}
EXECUTION_STATUSES = {"not_executed", "user_reported"}
VALIDATION_STATUSES = {"not_validated", "static_passed", "run_passed", "output_matched", "failed"}
PORT_TYPES = {"string", "integer", "number", "boolean", "path", "sequence", "table", "object", "any"}
FORMATS = {"raw", "path", "json", "csv"}
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _endpoints(value, field: str, task_id: str, errors: list[str]) -> dict[str, str]:
    ports: dict[str, str] = {}
    if not isinstance(value, list):
        errors.append(f"task {task_id}: {field} must be a list")
        return ports
    for endpoint in value:
        if not isinstance(endpoint, dict) or not isinstance(endpoint.get("name"), str) or not endpoint.get("name"):
            errors.append(f"task {task_id}: every {field} entry needs a non-empty name")
            continue
        name = endpoint["name"]
        if name in ports:
            errors.append(f"task {task_id}: duplicate {field} port {name!r}")
        if endpoint.get("type") not in PORT_TYPES:
            errors.append(f"task {task_id}: unknown port type {endpoint.get('type')!r}")
        if endpoint.get("format") not in FORMATS:
            errors.append(f"task {task_id}: port {name} needs a valid serialization format")
        if endpoint.get("type") == "path" and endpoint.get("format") != "path":
            errors.append(f"task {task_id}: path port {name} must use path serialization")
        if endpoint.get("format") == "csv" and endpoint.get("type") != "table":
            errors.append(f"task {task_id}: csv serialization is only valid for table ports")
        if field == "inputs" and not isinstance(endpoint.get("required"), bool):
            errors.append(f"task {task_id}: input {name} needs boolean required")
        for key in ("path", "variable"):
            if key in endpoint and not isinstance(endpoint[key], str):
                errors.append(f"task {task_id}: endpoint {name} field {key} must be a string")
        ports[name] = endpoint.get("type")
    return ports


def _compatible(source: str, target: str) -> bool:
    return target == "any" or source == target or (source == "integer" and target == "number")


def validate_blueprint(document: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(document, dict):
        return {"ok": False, "errors": ["blueprint must be a JSON object"], "warnings": []}

    required = (
        "schema_version", "project", "sources", "targets", "example", "execution", "validation",
        "environment", "tasks", "links", "deliverables", "open_questions",
    )
    for key in required:
        if key not in document:
            errors.append(f"missing required field: {key}")
    if document.get("schema_version") != "0.3.0":
        errors.append("schema_version must be '0.3.0'")

    project = document.get("project")
    if not isinstance(project, dict) or not isinstance(project.get("name"), str):
        errors.append("project.name must be a string")

    sources = document.get("sources")
    source_ids: set[str] = set()
    source_types: dict[str, str] = {}
    if not isinstance(sources, list):
        errors.append("sources must be a list")
        sources = []
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            errors.append(f"source {index} must be an object")
            continue
        source_id = source.get("id")
        if not isinstance(source_id, str) or not source_id:
            errors.append(f"source {index} needs a non-empty id")
            continue
        if source_id in source_ids:
            errors.append(f"duplicate source id: {source_id}")
        source_ids.add(source_id)
        if not isinstance(source.get("type"), str) or not isinstance(source.get("path"), str):
            errors.append(f"source {source_id}: string type and path are required")
        else:
            source_types[source_id] = source["type"]

    targets = document.get("targets")
    if not isinstance(targets, list) or not all(isinstance(target, str) for target in targets):
        errors.append("targets must be a list of result names or paths")

    example = document.get("example")
    if not isinstance(example, dict):
        errors.append("example must be an object")
    else:
        if example.get("kind") not in EXAMPLE_KINDS:
            errors.append(f"unknown example kind: {example.get('kind')!r}")
        for field in ("path", "reason", "run_command"):
            if not isinstance(example.get(field), str):
                errors.append(f"example.{field} must be a string")

    execution = document.get("execution")
    if not isinstance(execution, dict):
        errors.append("execution must be an object")
    else:
        if execution.get("status") not in EXECUTION_STATUSES:
            errors.append(f"unknown execution status: {execution.get('status')!r}")
        evidence = execution.get("evidence")
        if not isinstance(evidence, list) or not all(isinstance(item, str) for item in evidence):
            errors.append("execution.evidence must be a list of strings")
        elif execution.get("status") == "user_reported" and not evidence:
            errors.append("user_reported execution requires execution evidence")

    validation = document.get("validation")
    if not isinstance(validation, dict):
        errors.append("validation must be an object")
    else:
        if validation.get("status") not in VALIDATION_STATUSES:
            errors.append(f"unknown validation status: {validation.get('status')!r}")
        if not isinstance(validation.get("cases"), list):
            errors.append("validation.cases must be a list")

    environment = document.get("environment")
    if not isinstance(environment, dict) or not isinstance(environment.get("python"), str) or not isinstance(environment.get("dependencies"), list):
        errors.append("environment needs string python and a dependencies list")
    else:
        for dependency in environment["dependencies"]:
            if not isinstance(dependency, dict) or not all(isinstance(dependency.get(field), str) for field in ("name", "version", "evidence")):
                errors.append("every environment dependency needs string name, version, and evidence fields")

    tasks = document.get("tasks")
    task_ids: set[str] = set()
    dependencies: dict[str, list[str]] = {}
    input_ports: dict[str, dict[str, str]] = {}
    output_ports: dict[str, dict[str, str]] = {}
    cli_tasks: dict[str, bool] = {}
    if not isinstance(tasks, list):
        errors.append("tasks must be a list")
        tasks = []
    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            errors.append(f"task {index} must be an object")
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str) or not ID_RE.fullmatch(task_id):
            errors.append(f"task {index}: id must match {ID_RE.pattern}")
            continue
        if task_id in task_ids:
            errors.append(f"duplicate task id: {task_id}")
        task_ids.add(task_id)
        if not isinstance(task.get("name"), str) or not task.get("name"):
            errors.append(f"task {task_id}: name is required")
        if task.get("kind") not in KINDS:
            errors.append(f"task {task_id}: unknown kind {task.get('kind')!r}")
        if task.get("confidence") not in CONFIDENCE:
            errors.append(f"task {task_id}: unknown confidence {task.get('confidence')!r}")
        if task.get("composition_mode") not in COMPOSITION_MODES:
            errors.append(f"task {task_id}: unknown composition_mode {task.get('composition_mode')!r}")
        if task.get("conversion_status") not in CONVERSION_STATUSES:
            errors.append(f"task {task_id}: unknown conversion_status {task.get('conversion_status')!r}")
        if not isinstance(task.get("cli"), bool):
            errors.append(f"task {task_id}: cli must be boolean")
        else:
            cli_tasks[task_id] = task["cli"]

        evidence = task.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"task {task_id}: at least one evidence entry is required")
            evidence = []
        for item in evidence:
            if not isinstance(item, dict) or not isinstance(item.get("locator"), str):
                errors.append(f"task {task_id}: every evidence entry needs a locator")
                continue
            if item.get("source") not in source_ids:
                errors.append(f"task {task_id}: evidence references unknown source {item.get('source')!r}")

        input_ports[task_id] = _endpoints(task.get("inputs"), "inputs", task_id, errors)
        output_ports[task_id] = _endpoints(task.get("outputs"), "outputs", task_id, errors)
        if task.get("kind") in {"data_analysis", "algorithm_operator", "workflow_step"}:
            if not task.get("inputs"):
                warnings.append(f"task {task_id}: computational task has no declared inputs")
            if not task.get("outputs"):
                warnings.append(f"task {task_id}: computational task has no declared outputs")

        depends_on = task.get("depends_on")
        if not isinstance(depends_on, list) or not all(isinstance(item, str) for item in depends_on):
            errors.append(f"task {task_id}: depends_on must be a list of task ids")
            depends_on = []
        dependencies[task_id] = depends_on

        code = task.get("code")
        if code is None:
            if task.get("conversion_status") != "manual_review":
                errors.append(f"task {task_id}: code is required unless conversion_status is manual_review")
        elif not isinstance(code, dict):
            errors.append(f"task {task_id}: code must be an object or null")
        else:
            source_id = code.get("source")
            if source_id not in source_ids:
                errors.append(f"task {task_id}: code references unknown source {source_id!r}")
            elif "cells" in code and "symbol" in code:
                errors.append(f"task {task_id}: code cannot contain both cells and symbol")
            elif "cells" in code:
                if source_types.get(source_id) != "notebook":
                    errors.append(f"task {task_id}: cell code source {source_id!r} is not a notebook")
                cells = code["cells"]
                if not isinstance(cells, list) or not cells or not all(isinstance(cell, int) and not isinstance(cell, bool) and cell >= 0 for cell in cells):
                    errors.append(f"task {task_id}: code.cells must be a non-empty list of non-negative integers")
            elif "symbol" in code:
                if source_types.get(source_id) != "python":
                    errors.append(f"task {task_id}: symbol code source {source_id!r} is not a Python file")
                if not isinstance(code["symbol"], str) or not code["symbol"]:
                    errors.append(f"task {task_id}: code.symbol must be a non-empty string")
            else:
                errors.append(f"task {task_id}: code needs cells or symbol")

        implementation = task.get("implementation")
        if task.get("kind") in {"data_analysis", "algorithm_operator", "workflow_step"} and implementation is None:
            errors.append(f"task {task_id}: implementation is required for computational tasks")
        elif implementation is not None:
            if not isinstance(implementation, dict):
                errors.append(f"task {task_id}: implementation must be an object")
            else:
                strategy = implementation.get("strategy")
                if strategy not in IMPLEMENTATION_STRATEGIES:
                    errors.append(f"task {task_id}: unknown implementation strategy {strategy!r}")
                elif strategy == "unknown":
                    warnings.append(f"task {task_id}: implementation strategy is unknown")
                elif not isinstance(implementation.get("reference"), str) or not implementation.get("reference"):
                    errors.append(f"task {task_id}: implementation.reference is required")
                for field in ("api", "version"):
                    if field in implementation and not isinstance(implementation[field], str):
                        errors.append(f"task {task_id}: implementation.{field} must be a string")

    for task_id, depends_on in dependencies.items():
        for dependency in depends_on:
            if dependency not in task_ids:
                errors.append(f"task {task_id}: depends_on references unknown task {dependency!r}")

    links = document.get("links")
    if not isinstance(links, list):
        errors.append("links must be a list")
        links = []
    linked_inputs: set[tuple[str, str]] = set()
    for link in links:
        if not isinstance(link, dict):
            errors.append("every link must be an object")
            continue
        source = link.get("from")
        target = link.get("to")
        if not isinstance(source, dict) or not isinstance(target, dict):
            errors.append("every link needs from and to objects")
            continue
        source_task, source_port = source.get("task"), source.get("port")
        target_task, target_port = target.get("task"), target.get("port")
        if source_task not in task_ids or target_task not in task_ids:
            errors.append("link references an unknown task")
            continue
        if source_task == target_task:
            errors.append(f"task {source_task}: self-link is not allowed")
        if source_port not in output_ports.get(source_task, {}):
            errors.append(f"task {source_task}: unknown output port {source_port!r}")
            continue
        if target_port not in input_ports.get(target_task, {}):
            errors.append(f"task {target_task}: unknown input port {target_port!r}")
            continue
        source_type = output_ports[source_task][source_port]
        target_type = input_ports[target_task][target_port]
        if not _compatible(source_type, target_type):
            errors.append(
                f"link {source_task}.{source_port} -> {target_task}.{target_port}: "
                f"incompatible port types {source_type} -> {target_type}"
            )
        input_key = (target_task, target_port)
        if input_key in linked_inputs:
            errors.append(f"task {target_task}: input {target_port} has multiple producers")
        linked_inputs.add(input_key)
        if source_task not in dependencies.get(target_task, []):
            errors.append(f"task {target_task}: link from {source_task} is missing task dependency")

    validation_cases = validation.get("cases", []) if isinstance(validation, dict) else []
    if isinstance(validation_cases, list):
        for case in validation_cases:
            if not isinstance(case, dict):
                errors.append("every validation case must be an object")
                continue
            if not isinstance(case.get("id"), str) or not case.get("id"):
                errors.append("validation case needs a non-empty id")
            task_id = case.get("task")
            if task_id not in task_ids:
                errors.append(f"unknown validation task: {task_id!r}")
                continue
            inputs = case.get("inputs")
            if not isinstance(inputs, dict):
                errors.append(f"validation case {case.get('id')}: inputs must be an object")
                continue
            output_path_inputs = {
                endpoint["name"] for endpoint in next(task for task in tasks if task["id"] == task_id)["outputs"]
                if isinstance(endpoint, dict) and endpoint.get("path")
            }
            allowed_inputs = set(input_ports.get(task_id, {})) | output_path_inputs
            for name in inputs:
                if name not in allowed_inputs:
                    errors.append(f"task {task_id}: unknown validation input {name!r}")
            task_code = next(task for task in tasks if task["id"] == task_id)["code"]
            for endpoint in next(task for task in tasks if task["id"] == task_id)["inputs"]:
                if endpoint.get("required") and endpoint["name"] not in inputs and "default" not in endpoint and "symbol" not in task_code:
                    errors.append(f"task {task_id}: missing required validation input {endpoint['name']!r}")
            expected = case.get("expected_outputs")
            if expected is not None and not isinstance(expected, dict):
                errors.append(f"validation case {case.get('id')}: expected_outputs must be an object")
            elif isinstance(expected, dict):
                for name in expected:
                    if name not in output_ports.get(task_id, {}):
                        errors.append(f"task {task_id}: unknown expected output {name!r}")
            setup_files = case.get("setup_files", [])
            if not isinstance(setup_files, list):
                errors.append(f"validation case {case.get('id')}: setup_files must be a list")
            else:
                for item in setup_files:
                    if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("content", ""), str):
                        errors.append(f"validation case {case.get('id')}: invalid setup file")
                        continue
                    path = item["path"]
                    if Path(path).is_absolute() or path.startswith(("\\", "/")) or ".." in Path(path).parts:
                        errors.append(f"validation case {case.get('id')}: unsafe setup path {path!r}")
            if case.get("compare", "exact") not in {"exact", "numeric"}:
                errors.append(f"validation case {case.get('id')}: compare must be exact or numeric")
            timeout = case.get("timeout_seconds", 30)
            if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0 or timeout > 300:
                errors.append(f"validation case {case.get('id')}: timeout_seconds must be in (0, 300]")

    visiting: set[str] = set()
    visited: set[str] = set()
    cycle_reported = False

    def visit(task_id: str) -> None:
        nonlocal cycle_reported
        if task_id in visiting:
            if not cycle_reported:
                errors.append("task dependencies contain a cycle")
                cycle_reported = True
            return
        if task_id in visited:
            return
        visiting.add(task_id)
        for dependency in dependencies.get(task_id, []):
            if dependency in task_ids:
                visit(dependency)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in task_ids:
        visit(task_id)

    deliverables = document.get("deliverables")
    if not isinstance(deliverables, list):
        errors.append("deliverables must be a list")
        deliverables = []
    for deliverable in deliverables:
        if not isinstance(deliverable, str) or deliverable not in DELIVERABLES:
            errors.append(f"unknown deliverable: {deliverable!r}")
    normalized_deliverables = [item for item in deliverables if isinstance(item, str)]
    if len(normalized_deliverables) != len(set(normalized_deliverables)):
        errors.append("deliverables must not contain duplicates")
    for task_id, cli in cli_tasks.items():
        if cli and "python_cli" not in deliverables:
            warnings.append(f"task {task_id}: CLI requested but python_cli is not listed in deliverables")

    if not isinstance(document.get("open_questions"), list):
        errors.append("open_questions must be a list")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blueprint", type=Path)
    args = parser.parse_args()
    try:
        document = json.loads(args.blueprint.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "errors": [str(error)], "warnings": []}, indent=2))
        return 2
    result = validate_blueprint(document)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
