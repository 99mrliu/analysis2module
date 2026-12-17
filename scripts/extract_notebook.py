#!/usr/bin/env python3
"""Extract heuristic file and variable lineage from a Python Jupyter notebook."""
from __future__ import annotations

import argparse
import ast
import builtins
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Cell:
    index: int
    cell_id: str
    source: str
    execution_count: int | None
    ok: bool
    reads: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    mutations: list[str] = field(default_factory=list)
    dynamic: bool = False
    kept: bool = False


def _add(items: list[str], value: str) -> None:
    if value not in items:
        items.append(value)


def _looks_like_path(value: str) -> bool:
    return bool(value and ("/" in value or "\\" in value or re.search(r"\.[A-Za-z0-9]{1,10}$", value)))


class CellAnalysis(ast.NodeVisitor):
    def __init__(self, path_vars: dict[str, str]):
        self.path_vars = path_vars
        self.reads: list[str] = []
        self.writes: list[str] = []
        self.defines: list[str] = []
        self.uses: list[str] = []
        self.mutations: list[str] = []
        self.dynamic = False

    def _path(self, node) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _looks_like_path(node.value):
            return node.value
        if isinstance(node, ast.Name):
            return self.path_vars.get(node.id)
        return None

    def _mutate(self, node) -> None:
        while isinstance(node, (ast.Subscript, ast.Attribute)):
            node = node.value
        if isinstance(node, ast.Name):
            _add(self.defines, node.id)
            _add(self.uses, node.id)
            _add(self.mutations, node.id)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            _add(self.defines, node.id)
        elif isinstance(node.ctx, ast.Load):
            _add(self.uses, node.id)

    def visit_Import(self, node):
        for alias in node.names:
            _add(self.defines, alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name != "*":
                _add(self.defines, alias.asname or alias.name)

    def visit_FunctionDef(self, node):
        _add(self.defines, node.name)
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node):
        path = self._path(node.value)
        if path:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.path_vars[target.id] = path
        for target in node.targets:
            if isinstance(target, (ast.Subscript, ast.Attribute)):
                self._mutate(target)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if isinstance(node.target, (ast.Subscript, ast.Attribute)):
            self._mutate(node.target)
        self.generic_visit(node)

    def visit_Call(self, node):
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
        if name in {"eval", "exec", "globals", "locals", "vars", "compile"}:
            self.dynamic = True
        mutating = name in {"append", "extend", "insert", "remove", "discard", "pop", "clear", "sort", "reverse", "update", "add", "setdefault", "fit", "partial_fit", "set_params"}
        inplace = any(keyword.arg == "inplace" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True for keyword in node.keywords)
        if isinstance(node.func, ast.Attribute) and (mutating or inplace):
            self._mutate(node.func.value)
        if name == "open" and node.args:
            path = self._path(node.args[0])
            mode = "r"
            if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                mode = str(node.args[1].value)
            for keyword in node.keywords:
                if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                    mode = str(keyword.value.value)
            if path:
                if any(flag in mode for flag in "wax+"):
                    _add(self.writes, path)
                if "r" in mode or "+" in mode:
                    _add(self.reads, path)
        elif node.args:
            path = self._path(node.args[0])
            if path and name.startswith("read_"):
                _add(self.reads, path)
            elif path and (name.startswith(("to_", "write_")) or name in {"savefig", "save"}):
                _add(self.writes, path)
        self.generic_visit(node)


def _source(raw: dict) -> str:
    source = raw.get("source", "")
    return "".join(source) if isinstance(source, list) else str(source)


def _load_cells(notebook: dict) -> tuple[list[Cell], list[str], str]:
    language = str((notebook.get("metadata", {}).get("language_info", {}) or {}).get("name", "python")).lower()
    warnings: list[str] = []
    if language != "python":
        return [], [f"Only Python static analysis is supported; review {language} cells manually."], language
    cells: list[Cell] = []
    path_vars: dict[str, str] = {}
    for index, raw in enumerate(notebook.get("cells", [])):
        if raw.get("cell_type") != "code":
            continue
        source = _source(raw)
        failed = any(output.get("output_type") == "error" for output in raw.get("outputs", []))
        cell = Cell(index, str(raw.get("id", f"cell-{index}")), source, raw.get("execution_count"), not failed)
        try:
            tree = ast.parse(source)
        except SyntaxError:
            warnings.append(f"cell {index} is not valid standalone Python; shell commands and magics require manual review")
        else:
            analysis = CellAnalysis(path_vars)
            analysis.visit(tree)
            cell.reads, cell.writes = analysis.reads, analysis.writes
            cell.defines = analysis.defines
            cell.uses = [name for name in analysis.uses if name not in set(dir(builtins))]
            cell.mutations = analysis.mutations
            cell.dynamic = analysis.dynamic
            if analysis.dynamic:
                warnings.append(f"cell {index} uses dynamic state (eval/exec/globals/locals/vars/compile); lineage is limited")
        cells.append(cell)
    return cells, warnings, language


def _related(left: str, right: str) -> bool:
    if left == right:
        return True
    if left.startswith("/") or right.startswith("/"):
        return left.startswith(right.rstrip("/") + "/") or right.startswith(left.rstrip("/") + "/")
    return Path(left).name == Path(right).name


def _default_targets(cells: list[Cell]) -> list[str]:
    targets: list[str] = []
    successful = [cell for cell in cells if cell.ok]
    for cell in successful:
        for path in cell.writes:
            if not any(other.index > cell.index and any(_related(path, read) for read in other.reads) for other in successful):
                _add(targets, path)
    return targets


def _lineage(cells: list[Cell], targets: list[str]) -> dict:
    successful = [cell for cell in cells if cell.ok]
    kept: set[int] = set()
    unresolved: dict[int, list[str]] = {}
    queue: list[Cell] = []

    def producer(path: str, before: int | None) -> Cell | None:
        candidates = [cell for cell in successful if before is None or cell.index < before]
        matches = [cell for cell in candidates if any(_related(path, write) for write in cell.writes)]
        return matches[-1] if matches else None

    def keep(cell: Cell) -> None:
        if cell.index not in kept:
            kept.add(cell.index)
            queue.append(cell)

    for target in targets:
        found = producer(target, None)
        if found:
            keep(found)
            continue
        variable_producers = [cell for cell in successful if target in cell.defines]
        if variable_producers:
            keep(variable_producers[-1])
    while queue:
        cell = queue.pop()
        for path in cell.reads:
            found = producer(path, cell.index)
            if found:
                keep(found)
        for name in cell.uses:
            if name in cell.defines and name not in cell.mutations:
                continue
            candidates = [other for other in successful if other.index < cell.index and name in other.defines]
            if candidates:
                keep(candidates[-1])
            else:
                unresolved.setdefault(cell.index, [])
                _add(unresolved[cell.index], name)
    last = max(kept) if kept else -1
    possibly_state = [cell.index for cell in successful if cell.index < last and cell.index not in kept and (cell.defines or cell.writes)]
    produced = [(path, cell.index) for cell in successful for path in cell.writes]
    unmatched = [
        target for target in targets
        if not any(_related(target, path) for path, _ in produced)
        and not any(target in cell.defines for cell in successful)
    ]
    return {
        "kept": sorted(kept),
        "possibly_state": possibly_state,
        "unresolved_names": [{"cell": index, "names": unresolved[index]} for index in sorted(unresolved)],
        "unmatched_targets": unmatched,
    }


def extract_notebook(path: Path, targets: list[str] | None = None) -> dict:
    path = Path(path)
    notebook = json.loads(path.read_text(encoding="utf-8"))
    cells, warnings, language = _load_cells(notebook)
    targets = _default_targets(cells) if targets is None else targets
    lineage = _lineage(cells, targets)
    kept = set(lineage["kept"])
    for cell in cells:
        cell.kept = cell.index in kept
    return {
        "notebook": str(path),
        "language": language,
        "targets": targets,
        "cells": [asdict(cell) for cell in cells],
        **lineage,
        "mutations": [cell.index for cell in cells if cell.mutations],
        "dynamic_state": [cell.index for cell in cells if cell.dynamic],
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook", type=Path)
    parser.add_argument("--target", action="append")
    parser.add_argument("--out", type=Path, default=Path("notebook-analysis.json"))
    args = parser.parse_args()
    try:
        result = extract_notebook(args.notebook, args.target)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, indent=2))
        return 1
    print(json.dumps({
        "ok": True,
        "output": str(args.out),
        "kept": len(result["kept"]),
        "cells": len(result["cells"]),
        "targets": len(result["targets"]),
        "warnings": result["warnings"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
