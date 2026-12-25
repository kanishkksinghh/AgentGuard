# ADR-0003: Configurable evidence budget

Status: IMPLEMENTED — pending maintainer review of additive public API surface.
Related: AG-17 / issue #10.

## Context

`CheckResult.evidence` already enforces a fixed ceiling of 20 allowlisted numeric/boolean keys
per check, while `write_json_report()` previously had no configurable limit on total evidence keys,
total evidence bytes, or total serialized report bytes. Future integrations need explicit,
trusted resource limits that fail closed by default, support deterministic truncation when opted
in, and strictly preserve redaction and `PASS`/`FAIL`/`ERROR` semantics.

## Decision

1. Add `EvidenceBudget(StrictModel)` in `src/agentguard/contracts.py` (no new dependencies and no
   changes to `SuiteReport` or `schemas/suite-report-v1.schema.json`):
   - `max_report_bytes`: exact `int`, default `8 * 1024 * 1024`, range `64..10 * 1024 * 1024`.
   - `max_evidence_bytes`: exact `int`, default `4 * 1024 * 1024`, range `2..10 * 1024 * 1024`,
     invariant `max_evidence_bytes <= max_report_bytes`.
   - `max_evidence_keys_per_check`: exact `int`, default `20`, range `0..20`.
   - `max_total_evidence_keys`: exact `int`, default `60_000`, range `0..60_000`.
   - `on_exceed`: `Literal["error", "truncate"]`, default `"error"`.
2. Add `DEFAULT_EVIDENCE_BUDGET`, `ReportBudgetError(ReportWriteError)`, and
   `apply_evidence_budget(report, budget=None)` in `src/agentguard/reporting/json_report.py`,
   re-exported from `agentguard.reporting`. Extend `write_json_report(report, path, *, budget=None)`
   with a backward-compatible keyword-only parameter defaulting to `DEFAULT_EVIDENCE_BUDGET`.
3. Redaction always runs first via `_safe_evidence()`, rejecting non-dict evidence containers or
   dicts with more than 1,000 raw keys without leaking contents, and stripping disallowed keys,
   non-finite numbers, strings, nested structures, and oversized numbers (`abs(x) > 1e15`) before
   any budget accounting.
4. Budget accounting is canonical and deterministic:
   - Evidence byte cost per check is the UTF-8 length of compact JSON with `sort_keys=True` and
     `separators=(",", ":")` (`"{}"` is 2 bytes).
   - Report byte cost is the UTF-8 length of the final indented JSON bytes including trailing `\n`.
5. Behavior when limits are exceeded:
   - `on_exceed="error"`: raise `ReportBudgetError("Report exceeds configured budget.")` before
     creating any temporary file or modifying the destination path.
   - `on_exceed="truncate"`: keep all cases, checks, statuses, reason codes, and counts intact;
     retain redacted evidence greedily in `(ERROR -> FAIL -> PASS, case_id, check_id, sorted key)`
     order within per-check key, global key, and total evidence byte caps. If serialized bytes
     still exceed `max_report_bytes`, binary-search the longest surviving priority prefix that fits.
     If even empty `{}` evidence exceeds `max_evidence_bytes` or `max_report_bytes`, raise
     `ReportBudgetError`.

## Consequences and limitations

- Configuration stays strictly in trusted Python code (never loaded from untrusted suite YAML/JSON
  or CLI flags).
- `schemas/suite-report-v1.schema.json` and CLI exit codes (`0`/`1`/`2`) remain unchanged.
- `ReportBudgetError` subclasses `ReportWriteError`, preserving existing error handling while
  allowing callers to distinguish budget exhaustion from I/O errors with a fixed safe message.
- `write_markdown_report()` is intentionally left unchanged in this scoped change.
