# Suite format v1

Use UTF-8 JSON (`.json`) or YAML (`.yaml`/`.yml`) with a top-level mapping. [passing.yaml](../examples/passing.yaml) is a complete annotated-by-structure example. JSON uses the identical keys and types; for instance a check is `{"id":"answer","type":"contains","params":{"text":"sunny"}}`.

| Object | Fields |
|---|---|
| Suite | `schema_version: 1`, `name`, `cases` (1–100) |
| Case | unique `id`, `input` (1–8000 characters), `mock_result`, `checks` (1–30) |
| AgentResult | `output` (up to 16000 characters), `tool_calls` (up to 100), optional nonnegative finite `latency_ms` |
| ToolCall | `name` (1–128 characters), `arguments` (JSON object, defaults to `{}`) |
| Check | unique-per-case `id`, `type`, `params` (JSON object) |

IDs match `[A-Za-z0-9_.-]{1,80}`. Unknown object fields and check types are rejected. Builtin parameters have exact schemas: see [checks](checks.md). Booleans cannot stand in for numeric thresholds; NaN and infinity are invalid. Strings and collections are bounded; arbitrary Python objects cannot appear in params or arguments.

Files are limited to 256 KiB and parsed depth to 16. Duplicate mapping keys, YAML aliases, custom tags, multiple YAML documents, and malformed or non-JSON data are rejected. Fixtures are data: a tool name such as `delete_fixture` never causes a tool execution.

`latency_ms` is the fixture's declared value. `elapsed_ms` in the report measures the local runner duration. They answer different questions. Missing latency is accepted as input, but a latency check without a value returns ERROR.

Case verdicts use ERROR before FAIL before PASS. Report counts count **cases**, not checks. JSON reports contain schema version, suite name, runner version, adapter, counts, elapsed time and ordered cases with check IDs/types/verdicts/reasons/evidence. Reports omit raw fixture content. Identifiers and reason codes remain public metadata; never put sensitive text there. Custom evidence is limited to approved numeric/boolean keys by the JSON writer.

On invalid input, the CLI returns 2 and creates no new report. Existing files remain untouched, so use a new output path for each independent verification. For valid suites, FAIL and ERROR results are written atomically to the selected report path. A report-write error also returns 2.

For a runnable example covering PASS, FAIL, and ERROR in one suite, see [mixed.yaml](../examples/mixed.yaml) and the [examples guide](../examples/README.md). It demonstrates ERROR taking precedence over FAIL in the aggregate CLI exit status.

See the [suite editor schema](suite-schema.md) for the versioned JSON Schema, regeneration command and validation limitations.
