# ADR-0004: Versioned regression snapshot format and migration policy

Status: PROPOSED — maintainer decision required; blocked on AG-20 comparison design.
Related: AG-31 / [issue #20](https://github.com/kanishkksinghh/AgentGuard-/issues/20);
prerequisite AG-20 / [issue #13](https://github.com/kanishkksinghh/AgentGuard-/issues/13).

This is a **design-only proposal**. It does not implement snapshot serialization, alter
`src/agentguard/contracts.py`, modify `schemas/*.schema.json`, or close AG-31 by itself.

## Context and prerequisite gate

AgentGuard v0.1 currently writes `SuiteReport` (`schema_version: 1`) via
`write_json_report` (`src/agentguard/reporting/json_report.py`), which includes
non-deterministic `elapsed_ms`, `runner_version`, and allowlisted per-check `evidence`
whose values can vary across runs or budgets. Long-lived suites need a stable, versioned,
redacted baseline snapshot format so teams can persist a golden verdict baseline and
detect regressions across releases without storing raw prompts, responses, arguments,
or volatile timing fields.

### Prerequisite status (AG-20)

AG-31 explicitly depends on **AG-20 (Report comparison SDK)**. No report-comparison
contract is merged on `main` (`4d1a050`) yet. Implementation of AG-31 must wait until:

1. AG-20's comparison contract and compatibility rules are reviewed and merged, and
2. A maintainer approves this ADR's snapshot schema, canonicalization, and migration policy.

## Proposed snapshot contract (`snapshot_version: 1`)

A regression snapshot is an inert, deterministic UTF-8 JSON object derived strictly
from a validated `SuiteReport` (never directly from raw `Suite` inputs or `AgentResult`
payloads):

- `snapshot_version`: exact integer `1` (rejects `bool`, `float`, `str`, or unsupported ints).
- `report_schema_version`: exact integer `1` (provenance of the source `SuiteReport`).
- `suite_name`: bounded string (`1..128` chars, synthetic).
- `adapter`: `"mock"` (matches `SuiteReport.adapter`).
- `counts`: `{"pass": int, "fail": int, "error": int, "total": int}` (verified consistent
  with `cases`).
- `cases`: ordered list of snapshot case records, each containing:
  - `case_id`: `Identifier` (`^[A-Za-z0-9_.-]{1,80}$`, unique within `cases`).
  - `status`: `"PASS" | "FAIL" | "ERROR"` (verified consistent with `checks`).
  - `checks`: ordered list of snapshot check records, each containing:
    - `check_id`: `Identifier` (unique within the case).
    - `check_type`: `Identifier`.
    - `status`: `"PASS" | "FAIL" | "ERROR"`.
    - `reason_code`: `Identifier`.

### Deliberate omissions for stability and privacy

- **Omitted volatile fields:** `elapsed_ms` and `runner_version` are excluded so repeated
  evaluations of the same suite and verdicts produce byte-identical snapshots.
- **Omitted evidence values:** per-check `evidence` is omitted by default (or optionally
  governed by a future maintainer-approved flag) because evidence values such as
  `observed_count` or budget-truncated keys are not required for verdict/reason
  regression detection and could cause noisy diffs under `EvidenceBudget(on_exceed="truncate")`.
- **No raw content:** raw `input`, `output`, `tool_calls`, `arguments`, synthetic markers,
  and exception text are never present in `SuiteReport` and cannot enter a snapshot.

### Stable serialization rules

- Serialized as UTF-8 JSON with `sort_keys=True`, `indent=2`, `ensure_ascii=False`,
  `allow_nan=False`, and a trailing `\n` (`newline="\n"`), written atomically via temp file
  + `os.fsync` + `os.replace` (matching `write_json_report`).
- Case and check order from `SuiteReport` is preserved (not re-sorted) so diffing tools
  and AG-20 comparisons see deterministic suite order.

## Migration and compatibility policy

1. **Strict version validation:** `load_snapshot(path)` accepts `.json` files only, enforces
   `MAX_BYTES` (`256 KiB`), `MAX_DEPTH` (`16`), duplicate-key rejection, finite numbers,
   and exact `snapshot_version` integer checking.
2. **Explicit forward/backward incompatibility:**
   - Unknown `snapshot_version` (e.g., `2`, `0`, `true`, `1.0`, `"1"`) fails closed with a
     fixed safe `SnapshotError` (no raw payload or filesystem path details).
   - Never silently coerce, drop unknown fields (`extra="forbid"`), or guess defaults for
     missing required fields.
3. **Explicit migration path (`migrate_snapshot`):**
   - Future `snapshot_version: 2` must define an explicit, pure, deterministic
     `v1 -> v2` migration function (or registry of `(from_version, to_version)` steps)
     in trusted Python code.
   - Migrations must be opt-in or explicitly surfaced, preserve `PASS`/`FAIL`/`ERROR`
     verdicts and `reason_code`s, and never fabricate missing evidence or convert `ERROR`
     to `PASS`.
   - Downgrades (e.g., `v2 -> v1`) are rejected unless losslessness is explicitly proven.

## Threat and privacy boundaries

- **Untrusted inputs:** snapshot JSON files on disk, `suite_name`, `case_id`, `check_id`,
  `check_type`, and `reason_code`. Although validated, public identifiers remain visible
  in snapshots and must stay synthetic.
- **Bounds:** `MAX_BYTES = 256 KiB`, `MAX_DEPTH = 16`, `cases` 1–100, `checks` 1–30 per
  case, `validate_json()` node/string limits.
- **Fail-closed error handling:** malformed JSON, duplicate keys, unknown fields,
  inconsistent `counts` or case `status`, or missing/unsupported `snapshot_version` raise
  `SnapshotError` with a fixed content-free message and leave any target file untouched.
- **No execution / no network / no new dependencies:** pure Pydantic `StrictModel` +
  stdlib `json`/`pathlib`/`tempfile`; no `pickle`, `eval`, dynamic imports, or URLs.
- **CLI preservation:** existing `PASS`/`FAIL`/`ERROR` semantics and CLI exit codes
  `0`/`1`/`2` remain unchanged.

## Proposed implementation boundaries (after AG-20 + ADR approval)

- `src/agentguard/contracts.py`: `SnapshotCaseCheck`, `SnapshotCase`, `RegressionSnapshot`
  (`StrictModel` subclasses).
- `src/agentguard/reporting/snapshot.py`: `SnapshotError`, `create_snapshot(report)`,
  `write_snapshot(snapshot, path)`, `load_snapshot(path)`, and version-dispatch hook for
  `migrate_snapshot(...)`.
- `src/agentguard/reporting/__init__.py`: export public snapshot helpers.
- `docs/api.md` and `docs/report-schema.md`: document snapshot contract and migration rules.
- No changes to `Suite`, `Case`, `SuiteReport`, `schemas/suite-v1.schema.json`,
  `schemas/suite-report-v1.schema.json`, or CLI exit codes.

## Concrete test plan

1. **Stable serialization:** two independent `run_suite` calls with different `elapsed_ms`
   produce byte-identical snapshot JSON files.
2. **Round-trip & schema strictness:** `write_snapshot` -> `load_snapshot` round-trips
   cleanly; `extra="forbid"`, duplicate keys, non-UTF-8, >256 KiB, depth >16, and
   inconsistent `counts`/`status` reject with `SnapshotError` without overwriting existing
   files.
3. **Version & migration checks:** `snapshot_version` values `True`, `1.0`, `"1"`, `0`, `2`
   reject cleanly; `migrate_snapshot` tests cover valid `v1 -> v1` no-op, explicit
   rejection of unsupported target/source versions, and preservation of `PASS`/`FAIL`/`ERROR`.
4. **Privacy regressions:** snapshots generated from `examples/mixed.yaml` and canary
   suites contain zero raw inputs, outputs, arguments, synthetic markers, or exception text.
5. **AG-20 integration:** snapshots or their projected `SuiteReport` equivalents integrate
   with AG-20 comparison without false regressions from `elapsed_ms` or `runner_version`.
6. **Full gates:** `ruff check .`, `ruff format --check .`, `pytest -q`, `pip check`,
   `build`, and clean-wheel verification.

## Maintainer decisions requested

- [ ] Confirm AG-20 comparison contract compatibility with the proposed snapshot fields.
- [ ] Approve omitting `elapsed_ms`, `runner_version`, and per-check `evidence` from
      `snapshot_version: 1` (vs. opt-in `evidence` inclusion).
- [ ] Approve `SnapshotError` fail-closed semantics and explicit-only migration policy.

AI assistance: design drafted with AI assistance at the requester's direction. No
independent community authorship or maintainer approval is implied; human review is
required before implementation or merge.
