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

Optional redacted exporters in `agentguard.reporting`: `write_json_report`, `write_markdown_report`, and `write_junit_report`. `write_junit_report(report, path)` writes an atomic UTF-8 JUnit XML file containing case counts (`tests`, `failures`, `errors`, `skipped="0"`), escaped identifiers, stripped XML 1.0 control characters, safe reason codes, and allowlisted numeric/boolean evidence only (no raw fixture inputs, outputs, arguments, or exception text). Checks within a case are emitted in deterministic `(ERROR before FAIL, check_id)` order, and invalid reports or I/O errors fail closed with `ReportWriteError("Report write failed.")` without overwriting an existing file. From the CLI, pass `--format junit --out <path>` (JSON remains the default regardless of file suffix; `--out` is required for JUnit; exit codes `0`/`1`/`2` are unchanged). See [limitations](limitations.md#junit-xml-exporter-limitations) for exporter boundaries.

## Evidence and report budgets

Trusted Python callers may pass an `EvidenceBudget` to `write_json_report(report, path, *, budget=None)` or `apply_evidence_budget(report, budget=None)` (exported from `agentguard.reporting`, with `EvidenceBudget` defined in `agentguard.contracts`). Budgets are never read from untrusted suite files.

- `max_report_bytes` (default `8 * 1024 * 1024`, bounds `64..10 * 1024 * 1024`): maximum UTF-8 byte length of the serialized JSON report including the trailing newline.
- `max_evidence_bytes` (default `4 * 1024 * 1024`, bounds `2..10 * 1024 * 1024`, must be `<= max_report_bytes`): maximum sum of compact UTF-8 JSON bytes (`sort_keys=True, separators=(",", ":")`) across every check's redacted evidence object.
- `max_evidence_keys_per_check` (default `20`, bounds `0..20`): maximum allowlisted evidence keys retained per check.
- `max_total_evidence_keys` (default `60_000`, bounds `0..60_000`): maximum allowlisted evidence keys retained across all cases and checks.
- `on_exceed` (default `"error"`): `"error"` fails closed with `ReportBudgetError` (a subclass of `ReportWriteError` with a fixed content-free message) without overwriting existing files; `"truncate"` deterministically drops optional evidence entries in priority order (`ERROR` -> `FAIL` -> `PASS`, then `case_id`, `check_id`, and sorted key order) while preserving every case, check, status, reason code, and count. If even empty `{}` evidence exceeds `max_evidence_bytes` or `max_report_bytes`, `ReportBudgetError` is still raised.

Redaction runs before budget counting, so disallowed keys, raw strings, nested values, non-finite numbers, and oversized numbers are stripped first and never counted or exported. See [ADR-0003](adrs/0003-configurable-evidence-budget.md) for design details.

## Regression snapshot format

`agentguard.contracts` defines `RegressionSnapshot`, `SnapshotCase`, and `SnapshotCaseCheck` (`snapshot_version: 1`), and `agentguard.reporting` exports `SnapshotError`, `create_snapshot`, `write_snapshot`, `load_snapshot`, and `migrate_snapshot` ([ADR-0004](adrs/0004-regression-snapshot-format.md)).

- `create_snapshot(report)` derives a deterministic, redacted baseline strictly from a validated `SuiteReport`, preserving case and check order while omitting volatile `elapsed_ms`, `runner_version`, and per-check `evidence`.
- `write_snapshot(snapshot, path)` writes sorted, indented UTF-8 JSON (`allow_nan=False`, trailing `\n`) atomically without overwriting existing files on validation or I/O errors.
- `load_snapshot(path)` accepts `.json` files up to 256 KiB and depth 16, rejects duplicate keys, unknown fields, non-finite numbers, and unsupported versions, and fails closed with `SnapshotError`.
- `migrate_snapshot(snapshot, target_version=1)` validates `v1 -> v1` no-op migrations and rejects unsupported versions, downgrades, or missing required fields without fabricating defaults. See [limitations](limitations.md#regression-snapshot-limitations) for compatibility boundaries and AG-20 status.

For an executable PASS/FAIL/ERROR tour, see the [offline SDK notebook walkthrough](../examples/notebooks/README.md).

