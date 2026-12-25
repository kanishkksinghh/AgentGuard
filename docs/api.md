# API and SDK

The v0.1 SDK exports `Suite`, `Case`, `Check`, `ToolCall`, `AgentResult`, `CheckResult`, `CaseResult`, `SuiteReport`, `Adapter`, `MockAdapter`, `Evaluator`, `Registry`, `default_registry`, `load_suite`, and `run_suite` from `agentguard`.

```python
from agentguard import load_suite, run_suite
from agentguard.reporting import write_json_report

suite = load_suite("examples/passing.yaml")
report = run_suite(suite)
assert report.counts == {"pass": 1, "fail": 0, "error": 0, "total": 1}
write_json_report(report, "reports/sdk.json")
```

`load_suite(path, registry=None)` validates file syntax, bounds, schemas and every check parameter. `run_suite(suite, adapter=None, registry=None)` validates again before running. Supply the same custom registry to both functions when extending checks. Configuration errors raise `ConfigError` with a fixed safe message. Runtime adapter/check errors produce ERROR records rather than exposing exception contents. `run_suite` catches ordinary exceptions; process termination signals are not disguised as verdicts.

A trusted adapter implements `name: str` and `run(case: Case) -> AgentResult`. The v0.1 report adapter label remains `mock` as specified; third-party/live provenance is outside this report version. Custom adapters execute with the process's permissions and require independent review. Fixtures contain only inert tool-call metadata. No real tool authorization or argument semantics are inferred.

Report counts are case counts. Check statuses and stable reason codes appear under each case. ERROR dominates FAIL and FAIL dominates PASS. Fixture latency is distinct from elapsed harness wall time. See [extension guide](adding-evaluators.md) for registry registration and [limitations](limitations.md) for privacy boundaries.

See the [versioned report JSON Schema](report-schema.md) for export instructions and Python-only validation limits.

Optional redacted exporters in `agentguard.reporting`: `write_json_report`, `write_markdown_report`, and `write_junit_report`. `write_junit_report(report, path)` writes an atomic UTF-8 JUnit XML file containing case counts, escaped identifiers, safe reason codes, and allowlisted numeric/boolean evidence only (no raw fixture inputs, outputs, arguments, or exception text).

For an executable PASS/FAIL/ERROR tour, see the [offline SDK notebook walkthrough](../examples/notebooks/README.md).
