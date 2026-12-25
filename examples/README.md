# Example fixtures

All fixtures are synthetic and offline-only. They do not contact providers or execute tool calls. Tool names and arguments are inert metadata.

## Mixed verdict example

Run from the repository root:

    python -m agentguard.cli run examples/mixed.yaml --out /tmp/mixed-report.json
    python -m agentguard.cli run examples/mixed.yaml --format junit --out /tmp/mixed-report.xml

The command writes a report (JSON by default, or redacted JUnit XML when `--format junit` is passed) and exits with code 2 because at least one case has an ERROR.

Expected aggregate counts: PASS 1, FAIL 1, ERROR 1, TOTAL 3.

Cases:
1. response-passes: PASS, reason code `substring_present`.
2. forbidden-tool-fails: FAIL, reason code `forbidden_tools_present`. The tool is never executed.
3. missing-latency-errors: ERROR, reason code `latency_missing`.

ERROR takes precedence over FAIL when determining the suite exit status. Therefore, this mixed suite exits with code 2, not 1.

This fixture is synthetic documentation and test data. It makes no performance, security benchmark, or real-provider claims.

## Normalized trace fixture example

[normalized-trace.json](normalized-trace.json) is a minimal schema v1 trace for `load_trace` and `TraceFixtureAdapter`:

    from agentguard import load_suite, run_suite
    from agentguard.adapters import TraceFixtureAdapter, load_trace

    trace = load_trace("examples/normalized-trace.json")
    suite = load_suite("examples/mixed.yaml")
    report = run_suite(suite, TraceFixtureAdapter([trace]))

In this snippet, `response-passes` evaluates against the imported trace (`PASS`), while cases absent from the trace adapter fail closed with `ERROR` (`adapter_error`). No tool calls are executed and no network access occurs.
