# Suite JSON Schema v1

The [suite schema](../schemas/suite-v1.schema.json) is a self-contained JSON Schema
Draft 2020-12 document for editor completion and structural validation of built-in fixtures.
It is generated from `Suite.model_json_schema()` plus explicit exact parameter schemas for
all nine built-in types. A registry-name drift guard prevents silently omitting new types.

Regenerate from the repository root after installing the development environment:

```sh
python tools/export_suite_schema.py
python -m pytest tests/unit/test_suite_schema.py -q
```

Output is sorted UTF-8 JSON, LF-terminated, without timestamps, local paths or fixture data.
Git attributes preserve LF bytes on Windows. Review generated changes after dependency updates.
The schema and exporter are included in source distributions. There is no new runtime dependency;
`jsonschema` is an approved development-only dependency for real schema validation tests.

## Editor use

Configure your editor's JSON Schema association for the `examples/*.yaml` or custom JSON/YAML
files to point to `schemas/suite-v1.schema.json`. Association syntax depends on the editor/plugin.
Keep editor-only metadata out of suite files: `$schema` is not an accepted Suite field, so adding
it directly to a fixture will cause the strict loader to reject that file. Validate only parsed,
JSON-compatible data; schema validation never executes described tools.

## Rules and limits

The schema rejects unknown fields/types/parameters, missing required parameters, unsupported
versions, duplicate tool-name lists, invalid string/list bounds and invalid numeric limits.
`allowed_tools` permits an empty list; required/forbidden lists do not. The max-tool-call limit
is a nonnegative integer bounded to 2**63-1; latency thresholds are nonnegative numbers.
Custom trusted registry types require their own schema; this artifact deliberately describes
only the nine shipped checks and does not alter runtime registration.

The schema does not replace `load_suite` or registry/Pydantic validation. Python still enforces
unique case/check IDs, file byte limits, whole-document depth/node budgets, duplicate mapping keys,
YAML alias/tag/multiple-document rules, valid UTF-8 strings and finite numeric handling. JSON Schema
uses mathematical integer semantics and can accept `1.0` where strict Python integer checks reject
it. File parsing and these cross-field/resource rules remain authoritative in the loader.

An incomplete result can be structurally valid: omitted latency remains allowed and returns ERROR
only when evaluated with a latency check. PASS/FAIL/ERROR and CLI exit semantics are unchanged.

`exact_match` requires exactly `text`, a string of 0–16000 characters; empty expected responses are valid.

`tool_sequence` requires `names` (1–100 tool names, duplicates allowed) and `mode` (`exact`,
`contiguous`, or `subsequence`).
