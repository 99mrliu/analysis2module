---
name: analysis2module
description: Accept a paper, a Python repository, or a Python Jupyter notebook and turn actual source code into an auditable module blueprint, typed Python operators, port-level neutral DAGs, minimal-example recommendations, and static or explicitly authorized output-comparison reports. Use when converting research implementations into reusable computational assets without executing external examples by default. Paper is optional evidence when a repository or notebook supplies implementation code.
---

# Analysis2Module

## Overview

The default first-run deliverables are `module-blueprint.json` and `review.md`. Create them in `./<source-stem>-module/` when no output directory is specified. Do not stop to ask for an output directory unless every safe default would overwrite existing work.

Accept a paper, a Python repository, or a Python Jupyter notebook. Paper is optional evidence. Generate actual source code only from a notebook cell or Python file symbol; otherwise use `manual_review` instead of inventing an implementation.

## Workflow

### 1. Inspect implementation and lineage

For a notebook, set `SKILL_DIR` to this Skill's directory and run:

```bash
python3 "$SKILL_DIR/scripts/extract_notebook.py" analysis.ipynb \
  --out notebook-analysis.json
```

Use `--target <path-or-variable>` for file and variable targets. Review failed cells, unresolved names, mutations, `dynamic_state`, and unmatched targets. Variable definitions and common in-place mutations participate in lineage. `eval`, `exec`, `globals`, `locals`, `vars`, and `compile` are explicit dynamic-state limitations; route unsupported state to `manual_review`.

For a paper, identify the official implementation. For a repository, inspect public APIs, examples, tests, fixtures, environment files, and Python modules. Prefer a package's public API over copying internal implementation details.

### 2. Recommend a minimal example

Resolve `official_fixture`, `official_example`, `paper_case`, then clearly labeled `synthetic`; use `unresolved` when no candidate is defensible. Evaluate provenance, dependencies, expected runtime, and output verifiability. Record the path, reason, and recommended command.

Do not install dependencies or execute external examples by default. Keep `execution.status` as `not_executed`; use `user_reported` only with supplied evidence. Validation status is separate from source execution status.

### 3. Define independent operator contracts

Apply `references/routing-rules.md` and keep these concerns separate:

- `implementation.strategy`: `reuse_package`, `reuse_repository`, `reuse_checkpoint`, `reimplement`, or `unknown`.
- Operator interface: typed `inputs` and `outputs` with explicit serialization.
- `cli`: whether to generate an argparse entry point.
- `composition_mode`: `standalone`, `workflow`, or `both`; CLI and DAG composition are not mutually exclusive.
- `conversion_status`: `extractable` or `manual_review`.
- Validation status: static or runtime evidence, independent of conversion and source execution.

Use `raw` for string, integer, number, and boolean CLI scalars; `path` for file and directory paths; JSON files for sequence, table, and object values; CSV files for table rows. JSON variable outputs are printed as JSON, not Python repr. Unsupported objects require file outputs rather than implicit string conversion.

Connect specific output ports to input ports in `links`. Check port existence, unique producers, type compatibility, task dependencies, and cycles before review. Integer outputs may feed number inputs; `any` accepts all types.

### 4. Validate the blueprint before approval

Read `references/blueprint-schema.md` and write `<project>/module-blueprint.json`.

```bash
python3 "$SKILL_DIR/scripts/check_blueprint.py" <project>/module-blueprint.json
python3 "$SKILL_DIR/scripts/render_scaffold.py" <project>/module-blueprint.json \
  --output <project> --review-only
```

Check required fields, source references, endpoint formats, source-specific code references, port-level links, and validation cases. Validation setup paths must stay inside temporary directories. Stop for explicit approval before generating assets.

### 5. Generate source-derived assets

```bash
python3 "$SKILL_DIR/scripts/render_scaffold.py" <project>/module-blueprint.json \
  --output <project>
```

`reuse_package` wraps the declared public package API without reading or copying its source. `reuse_repository` performs source extraction. Repository extraction includes only a provable dependency closure: used public functions, local helper functions, used imports, and literal global constants. Relative imports, undeclared external packages, unresolved globals, unsupported symbols, and unclear local-module dependencies require `manual_review`; never generate a misleading executable.

Notebook path literals become arguments and variable outputs become returns. Optional inputs use declared defaults, original function defaults are left unset, and positional-only or keyword-only arguments are invoked through `inspect.signature`. Existing scaffold files are never overwritten.

### 6. Validate statically or with explicit authorization

Default mode performs static checks without executing original or generated scientific code. Missing scaffolds, operators directories, and expected operators are validation failures, not `static_passed`:

```bash
python3 "$SKILL_DIR/scripts/validate_assets.py" <project>/module-blueprint.json \
  --scaffold <project>/scaffold --report <project>/validation.json
```

Only after the user authorizes execution in a safe environment, use Validate Mode:

```bash
python3 "$SKILL_DIR/scripts/validate_assets.py" <project>/module-blueprint.json \
  --scaffold <project>/scaffold --report <project>/validation.json --execute
```

Validate Mode uses declared minimal cases and timeouts in separate temporary directories. It compares original implementation output, modular implementation output, and optional expected output. Distinguish `static_passed`, `run_passed`, `output_matched`, mismatches, and execution errors. Timeout is bounded, but this is not a security sandbox; do not install dependencies automatically.

For public release, use public sources and data. Remove credentials, internal addresses, private identifiers, and non-portable absolute paths. Do not add WDL, Nextflow, Docker, Snakemake, CWL, queue, executor, or HPC functionality.

## Resources

- `references/blueprint-schema.md`: schema 0.3.0, serialization, port links, and validation cases
- `references/routing-rules.md`: source closure, composition, conversion, and review rules
- `assets/module-blueprint.example.json`, `assets/analysis.example.ipynb`, and `assets/analysis_helpers.example.py`: mixed notebook/repository example
- `scripts/extract_notebook.py`: file and variable lineage with mutation and dynamic-state reporting
- `scripts/check_blueprint.py`: deterministic blueprint and validation-case checks
- `scripts/render_scaffold.py`: typed operator and port-level DAG rendering
- `scripts/validate_assets.py`: static checks and authorized original-versus-module comparisons
