# Source, composition, and validation rules

Accept papers, Python repositories, and Python notebooks. A paper supplies evidence; a notebook or Python file supplies implementation code. Do not fabricate an operator when no safe implementation source exists.

## Source closure

Prefer public package APIs. `reuse_package` wraps the declared public API without reading or copying source; `reuse_repository` performs source extraction. Repository extraction may include only selected top-level functions, recursively used local functions, used imports, and literal global constants. Reject relative imports, undeclared external import roots, unresolved globals, unsupported symbols, and uncertain local-module dependencies with `manual_review`. Do not copy arbitrary module-level executable code.

## Notebook lineage

Track file targets and variable targets. Preserve common in-place mutations, including subscript assignment, list mutation, model fitting, and explicit `inplace=True` calls. Record dynamic constructs such as `eval`, `exec`, `globals`, `locals`, `vars`, and `compile` as limitations rather than guessing runtime state.

## Independent contract dimensions

Keep implementation strategy, typed operator interface, `cli`, `composition_mode`, `conversion_status`, execution status, and validation status independent. A task can expose a CLI and participate in a DAG simultaneously. `manual_review` preserves provenance without generating an executable.

## Port data flow

Connect output ports to input ports explicitly. Check port existence, unique producers, type compatibility, dependency consistency, and cycles before generating review output. CLI serialization is independent of graph composition.

## Minimal example and validation

Prefer official fixtures and examples, then paper cases, then clearly labeled synthetic data. Recommend rather than execute external examples by default. Only an explicit `--execute` request authorizes original-versus-module comparisons in temporary directories with bounded timeouts. Static checks, successful execution, expected-output matching, and original-versus-module equivalence must be reported separately.
