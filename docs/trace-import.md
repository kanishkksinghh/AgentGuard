# Offline normalized trace replay (AG-18)

Use only local synthetic traces. Importing does not run an agent, tool, framework,
provider or serialized instruction. No additional dependency is required.

## Version 1 format

Each `.json` file contains one completed result:

```json
{
  "schema_version": 1,
  "case_id": "answer-and-tool",
  "result": {
    "output": "Synthetic sunny forecast.",
    "tool_calls": [{"name": "read_fixture", "arguments": {"key": "weather"}}],
    "latency_ms": 12
  }
}
```

The three envelope fields are required. Unknown fields and versions reject. Version
must be the integer `1`, excluding booleans and floats. `case_id` uses the existing
identifier rules (`[A-Za-z0-9_.-]{1,80}`). `result` uses the existing strict
`AgentResult`: required output (empty string allowed, maximum 16,000 characters),
up to 100 ordered tool calls, nonempty names up to 128 characters, JSON-object
arguments, and optional finite nonnegative numeric latency. Omitted calls default
to an empty list; omitted or null latency stays unknown. Text and tool metadata
are never inferred from other fields. Missing output rejects.

This is a completed-result envelope, not a conversation/stream/event format or an
arbitrary framework dump. Version 1 compatibility fixtures are in
[`examples/traces`](../examples/traces). Framework conversion is separate AG-30 work.

## SDK use from the repository root

```python
from agentguard import TraceAdapter, load_suite, load_trace, run_suite
from agentguard.reporting import write_json_report

suite = load_suite("examples/passing.yaml")
trace = load_trace("examples/traces/passing.json")
report = run_suite(suite, adapter=TraceAdapter([trace]))
assert report.counts == {"pass": 1, "fail": 0, "error": 0, "total": 1}
write_json_report(report, "reports/trace-replay.json")
```

`load_trace(path) -> Trace` reads at most 256 KiB plus one sentinel byte from an
explicit local JSON file, uses strict UTF-8, and rejects duplicate keys, nonfinite
numbers, extra fields, invalid JSON and existing structural limits (depth 16,
65,536 nodes, 1,000 entries per JSON collection). No URL fetching, path discovery,
YAML, deserialization of Python objects or plugin loading is supported. Ordinary
read/parse/validation failures raise `ConfigError` with the fixed message
`Invalid trace configuration or unreadable file`. Do not log parser exceptions.

`Trace` is also a strict Pydantic model for trusted programmatic construction.
Direct Pydantic validation errors can contain input values; do not log them or
use that lower-level surface as a privacy-safe file importer. The loader and
adapter expose safe errors. Nothing sanitizes trace contents held in memory.

`TraceAdapter(traces: list[Trace])` snapshots 1–100 typed traces, rejects duplicates
and invalid/mutated values, and returns a fresh validated result for each case ID.
Replaying ignores the case's `mock_result`; that field remains required by the
unchanged suite format. A missing trace raises a fixed safe error; `run_suite`
records `adapter_error` / ERROR for that case. Unused supplied traces are allowed;
they never select or add cases. Trace order does not change suite order.

Existing checks produce PASS/FAIL/ERROR normally. Missing latency with a latency
check yields ERROR. Declared fixture latency is distinct from measured harness
`elapsed_ms`. No CLI command or CLI exit behavior changes; existing run exits stay
0/1/2. The report adapter label remains `mock` to describe offline replay, without
claiming authenticated producer provenance. Use `write_json_report` for existing
content-free report output; raw traces, output and tool arguments are not included.
Identifiers remain visible: choose non-sensitive case/suite/check names.

This importer provides bounded validation, not a sandbox or a secret detector.
Trusted Python adapters/evaluators still execute with process permissions. Do not
feed real credentials, private traces or untrusted executable code to the SDK.
