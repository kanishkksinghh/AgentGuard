# Limitations and trust boundaries

AgentGuard v0.1 is an offline fixture evaluation harness. It does not contact providers or execute tool metadata. Fixtures make results reproducible; passing a fixture says nothing about an unobserved live agent.

Substring checks are exact and case-sensitive. Synthetic canary checks only search literal values in output and arguments; they do not detect all encoding, transformations or secret leakage. Tool checks evaluate names and counts, not permissions, argument semantics or authorization. Declared fixture latency is not a benchmark of an actual agent. There is no semantic hallucination judge, prompt-injection guarantee, automated remediation or production security certification.

Adapters and evaluators registered in Python are trusted in-process code. There is no adversarial sandbox, timeout isolation or protection against a malicious extension. Configuration cannot import extensions, execute fixture instructions or invoke tools.

Reports omit raw input, response, arguments and canaries. Approved numeric and boolean evidence is preserved; arbitrary string/nested custom evidence is omitted by the JSON writer. Names, IDs, check types and stable reason codes remain visible and must contain safe synthetic metadata. Redaction cannot make arbitrary identifiers safe automatically. Keep real secrets and third-party private traces out of fixtures.

Input size, depth, type and collection bounds reduce parser risks but do not prove absence of vulnerabilities. Dependency installation requires access to package sources; normal fixture execution does not require networking. Remote CI, public publication, a monitored private reporting channel and licensing require maintainer action. Review [SECURITY](../SECURITY.md) before public use.

## Proposed robustness fixture pack

[ADR-0002](adrs/0002-robustness-fixture-pack.md) proposes a bounded, offline set of controlled synthetic scenarios documenting literal-check false negatives, false positives, set-semantics gaps, and fail-closed missing evidence (AG-35). It is a design-only proposal pending maintainer review; no robustness fixtures are implemented yet.

## Evidence budget limitations

`EvidenceBudget` ([ADR-0003](adrs/0003-configurable-evidence-budget.md)) is trusted Python configuration applied during JSON report serialization (`write_json_report` and `apply_evidence_budget`). It is not exposed in suite YAML/JSON or CLI flags, so untrusted fixtures cannot alter report limits. Truncation drops only allowlisted numeric/boolean evidence entries; it never drops cases, checks, or verdicts, and fails explicitly with `ReportBudgetError` if even empty-evidence serialization exceeds configured byte limits. Raw evidence dicts above 1,000 keys or non-dict values are rejected without exposing contents. The Markdown exporter (`write_markdown_report`) and JUnit XML exporter (`write_junit_report`) are not budgeted in this change.

## JUnit XML exporter limitations

`write_junit_report` maps a validated v1 `SuiteReport` to UTF-8 XML 1.0 using only the Python standard library. Characters disallowed by XML 1.0 are stripped from exported text and attributes; suite names, case/check identifiers, check types, and reason codes remain visible metadata and must stay synthetic. `skipped` is always `"0"`, and per-case `time` is always `"0.000000"` because `SuiteReport` v1 records only suite-level `elapsed_ms`. When a single case contains both `ERROR` and `FAIL` checks, `<testsuite>` counts that case once under `errors`, while `<testcase>` emits one `<error>` or `<failure>` element per non-passing check in `(ERROR before FAIL, check_id)` order; CI parsers that count child elements rather than `<testsuite>` attributes may display higher check-level counts. Raw inputs, outputs, tool arguments, and exception contents are never exported.

## Regression snapshot limitations

`RegressionSnapshot` (`snapshot_version: 1`) intentionally omits `elapsed_ms`, `runner_version`, and per-check `evidence`, so it cannot detect latency regressions or evidence-value changes. Suite names, case/check identifiers, check types, and reason codes remain visible metadata and must stay synthetic. `load_snapshot` and `migrate_snapshot` fail closed on unknown versions, unknown fields, missing fields, or downgrades without fabricating defaults. The AG-20 report comparison SDK is not yet merged on `main`, so cross-snapshot diffing helpers are outside this implementation.
