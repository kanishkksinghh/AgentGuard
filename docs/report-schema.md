# Report JSON Schema v1

The committed structural schema is [suite-report-v1.schema.json](../schemas/suite-report-v1.schema.json).
Generate it from the repository root after installing the package:

```sh
python tools/export_report_schema.py
```

The exporter uses `SuiteReport.model_json_schema()` in Pydantic's default validation mode.
It writes sorted, indented UTF-8 JSON with LF newlines and a final newline. No timestamps,
paths, run data or fixtures are included. Git attributes preserve LF schema bytes on Windows checkouts. Local `$ref` definitions are self-contained.
Use the development environment to regenerate and run tests; dependency versions can change
Pydantic's generated formatting/structure, so review artifact changes after dependency updates.

This artifact describes structural constraints; it does not replace `SuiteReport.model_validate`
or runner validation. In particular, Python validators enforce count consistency, case/check ID
uniqueness, aggregate ERROR > FAIL > PASS consistency, exact schema-version typing (including
boolean rejection), finite numbers and restricted numeric/boolean evidence. These restrictions
are not all expressible in the exported schema. `schema_version` has a default and is therefore
not required by the exported validation schema, although runner-generated reports include it.

The tests verify byte-for-byte export fidelity, including running the actual exporter twice
from a temporary project outside the checkout. They check local references and use the existing
development-only `jsonschema` dependency's Draft 2020-12 validator to accept reports from all
three examples and reject structural errors: missing root/nested fields, invalid status/version,
extra fields, negative elapsed time and empty cases. An explicit registry disables external
resource retrieval; validation uses only the committed artifact and its local definitions.

Separate tests demonstrate that structurally valid reports can still fail Python validators:
inconsistent counts/verdicts, duplicate IDs, floating-point `1.0` versions and string evidence.
JSON Schema integer semantics accept `1.0`; Python's exact version check rejects it. Run the
model/runner validation as well. These tests do not certify general JSON Schema conformance
or privacy of arbitrary input. No dependency or runtime behavior change is introduced.

## Regression snapshot v1

`RegressionSnapshot` (`snapshot_version: 1`) is a separate deterministic baseline format derived
from `SuiteReport` (`report_schema_version: 1`) via `create_snapshot`, `write_snapshot`,
`load_snapshot`, and `migrate_snapshot`. It omits `elapsed_ms`, `runner_version`, and
per-check `evidence` for byte-identical serialization across runs while keeping
`schemas/suite-report-v1.schema.json` unchanged. See [ADR-0004](adrs/0004-regression-snapshot-format.md)
for the contract and migration rules.
