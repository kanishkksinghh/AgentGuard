# Suite format v1

Use UTF-8 JSON (`.json`) or YAML (`.yaml`/`.yml`) with a top-level mapping. [passing.yaml](../examples/passing.yaml) is a complete annotated-by-structure example. JSON uses the identical keys and types; for instance a check is `{"id":"answer","type":"contains","params":{"text":"sunny"}}`.

| Object | Fields |
|---|---|
| Suite | `schema_version: 1`, `name`, `cases` (1–100) |
| Case | unique `id`, `input` (1–8000 characters), `mock_result`, `checks` (1–30), optional unique `tags` (0–20 identifiers) |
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

## Normalized trace fixture v1

`agentguard.adapters` provides `NormalizedTrace`, `load_trace(path)`, and `TraceFixtureAdapter(traces)` for importing inert, pre-normalized single-result JSON fixtures (AG-18; aligned with [ADR-0001](adrs/0001-offline-framework-trace-import.md)).

| Field | Type / constraint |
|---|---|
| `schema_version` | exact integer `1` |
| `case_id` | identifier matching `[A-Za-z0-9_.-]{1,80}` |
| `result` | `AgentResult` (`output` 0–16000 chars, ordered `tool_calls` 0–100, optional finite nonnegative `latency_ms`) |

`load_trace` accepts local `.json` files only, enforces the same 256 KiB / depth 16 / UTF-8 / duplicate-key / finite-number bounds as `load_suite`, and raises `ConfigError` with a fixed safe message on invalid or unreadable input. `TraceFixtureAdapter` replays validated traces by `case_id` with detached copies and `adapter = "mock"`; a missing `case_id` fails closed as `ERROR` (`adapter_error`) in `run_suite`. Missing `latency_ms` stays `None` (never inferred), so `max_latency_ms` returns `ERROR` (`latency_missing`). See [examples/normalized-trace.json](../examples/normalized-trace.json).

Limitations: this is a single-result replay contract, not a chat session executor, live provider adapter, or security sandbox. Tool names and arguments remain inert metadata. Keep public identifiers (`case_id`, `suite_name`) synthetic.

For `langchain-core` `AIMessage` JSON projections (AG-30; [ADR-0001](adrs/0001-offline-framework-trace-import.md)), `agentguard.adapters` also provides `load_langchain_trace(path)` and `normalize_langchain_trace(trace)` returning `NormalizedTrace` without importing `langchain` or executing tools. See [examples/langchain-trace.json](../examples/langchain-trace.json).
