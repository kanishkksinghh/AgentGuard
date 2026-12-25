# Example fixtures

All fixtures are synthetic and offline-only. They do not contact providers or execute tool calls. Tool names and arguments are inert metadata.

## Mixed verdict example

Run from the repository root:

    python -m agentguard.cli run examples/mixed.yaml --out /tmp/mixed-report.json

The command writes a report and exits with code 2 because at least one case has an ERROR.

Expected aggregate counts: PASS 1, FAIL 1, ERROR 1, TOTAL 3.

Cases:
1. response-passes: PASS, reason code `substring_present`.
2. forbidden-tool-fails: FAIL, reason code `forbidden_tools_present`. The tool is never executed.
3. missing-latency-errors: ERROR, reason code `latency_missing`.

ERROR takes precedence over FAIL when determining the suite exit status. Therefore, this mixed suite exits with code 2, not 1.

This fixture is synthetic documentation and test data. It makes no performance, security benchmark, or real-provider claims.
