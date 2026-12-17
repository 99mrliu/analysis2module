# Module blueprint contract

`module-blueprint.json` is the external source of truth. Schema 0.3.0 separates implementation strategy, operator interfaces, composition, conversion, execution, and validation.

## Top-level fields

Required fields are `schema_version`, `project`, `sources`, `targets`, `example`, `execution`, `validation`, `environment`, `tasks`, `links`, `deliverables`, and `open_questions`. The version is `0.3.0`.

- `execution`: `{status, evidence}`; `not_executed` or `user_reported` with evidence.
- `validation`: `{status, cases}`; statuses are `not_validated`, `static_passed`, `run_passed`, `output_matched`, and `failed`.
- `environment`: `{python, dependencies}`; dependency names are import roots used for closure checks.
- `deliverables`: unique `python_cli` and/or `workflow_dag` entries.

## Operator fields

Each task requires a unique snake-case `id`, `name`, `kind`, `summary`, `code`, `evidence`, `inputs`, `outputs`, `depends_on`, `composition_mode`, `cli`, `conversion_status`, `implementation`, `confidence`, and `unknowns`.

- `composition_mode`: `standalone`, `workflow`, or `both`.
- `cli`: independent boolean controlling argparse generation.
- `conversion_status`: `extractable` or `manual_review`.
- `code`: `{source, cells}` for a notebook, `{source, symbol}` for a top-level Python function, or `null` only for manual review. Cells and symbol are mutually exclusive.
- `implementation.strategy`: `reuse_package`, `reuse_repository`, `reuse_checkpoint`, `reimplement`, or `unknown`.

## Port interface and serialization

Every input and output port requires a unique `name`, a `type`, and a serialization `format`. Inputs also require boolean `required`; `path` and `variable` mappings are optional strings. Optional inputs may declare a JSON `default`; original function defaults are used when optional arguments are omitted. Positional-only and keyword-only calls follow the actual function signature.

Types are `string`, `integer`, `number`, `boolean`, `path`, `sequence`, `table`, `object`, and `any`. Formats are:

- `raw`: typed CLI scalar parsing for string, integer, number, and boolean.
- `path`: a file or directory path passed as a string; mandatory for `path` ports.
- `json`: a JSON file for sequence, table, and object inputs; JSON output for returned variables.
- `csv`: CSV rows as dictionaries; valid only for table ports.

JSON variable outputs use `json.dumps`, not repr. Non-JSON-serializable values require file outputs.

## Port-level links

Each link is `{from: {task, port}, to: {task, port}}`. The source must be a declared output, the target a declared input, and each input has at most one producer. The source task must appear in the target task's `depends_on`; self-links and cycles are rejected. Matching types are compatible, integer can feed number, and `any` accepts all types.

## Validation cases

Each case has an `id`, an existing `task`, an `inputs` object, optional `setup_files`, optional `expected_outputs`, `compare` (`exact` or `numeric`), and positive `timeout_seconds` up to 300. Inputs must correspond to required task inputs or declared file-output parameters; expected outputs must be declared ports. Setup paths must be relative and contain no parent traversal.

Default validation compiles generated operators without running scientific code. `--execute` runs original and modular implementations in separate temporary directories and compares their outputs and optional expected values. Static checks, run completion, and output equivalence are different claims.
