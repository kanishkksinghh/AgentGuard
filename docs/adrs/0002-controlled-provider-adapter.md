# ADR-0002: Controlled provider adapter interface

Status: PROPOSED — maintainer review, separate authorization, and threat review required before implementation.
Related: AG-33 / issue #22; related design boundaries: AG-28 / issue #17 (adapter timeout isolation), AG-27 / issue #16 (plugin API versioning).

Scope of this ADR: design-only proposal and concrete offline test plan for a controlled provider adapter interface with a mock-only default. No runtime code, new dependency, credential handling, live provider call, or schema change is introduced by this ADR.

## Context and current baseline

On `main` (`a817063`), AgentGuard is strictly offline and fixture-driven:

- `src/agentguard/adapters/base.py` defines `Adapter` (`name: str`, `run(case: Case) -> AgentResult`).
- `src/agentguard/adapters/mock.py` defines `MockAdapter` (`name = "mock"`), returning a detached copy of `case.mock_result`.
- `src/agentguard/runner.py` defaults `adapter` to `MockAdapter()`, validates the full `Suite` before invoking `adapter.run(case.model_copy(deep=True))` once per case, catches ordinary `Exception` values into `CheckResult(..., status="ERROR", reason_code="adapter_error", evidence={})`, lets `BaseException` propagate, and always sets `SuiteReport.adapter = "mock"`.
- `src/agentguard/cli.py` always constructs `MockAdapter()` and exposes no flag to select another adapter. Exit codes are `0` (all PASS), `1` (at least one FAIL, no ERROR), and `2` (ERROR, config failure, execution failure, or report write failure).
- `src/agentguard/contracts.py` fixes `SuiteReport.adapter: Literal["mock"] = "mock"` and enforces strict, bounded Pydantic validation (`extra="forbid"`, `strict=True`, `revalidate_instances="always"`, `MAX_BYTES = 256 * 1024`, `MAX_DEPTH = 16`, `AgentResult.output <= 16000`, `<= 100` tool calls, finite nonnegative `latency_ms`).
- `src/agentguard/reporting/json_report.py` writes only allowlisted scalar boolean/numeric evidence keys (`_SAFE_EVIDENCE`) and suppresses exception details via `ReportWriteError("Report write failed.") from None`.
- `SECURITY.md` and `docs/limitations.md` explicitly note that in-process Python adapters run with process permissions without a sandbox or forced timeout isolation.

### Decision gates

AG-33 is explicitly design-first and carries prerequisites for separate authorization and threat review:

1. **Gate 1 — Phase 1 (mock-only interface & offline tests):** Maintainer approves the interface contracts, bounds, failure taxonomy, and privacy boundaries below. After approval, a focused follow-up PR may add the opt-in interface, a deterministic fake/mock transport, and offline tests. No live network transport is permitted under Gate 1.
2. **Gate 2 — Phase 2 (any live provider implementation):** Requires separate explicit owner authorization, a formal threat review, credential-storage/rotation approval, network egress policy, a report-schema provenance decision (`SuiteReport.adapter`), and an AG-28 decision on worker-process timeout isolation.

This ADR does not satisfy Gate 2, authorize live provider calls, or close AG-33 by itself.

## Goals and non-goals

Goals:

- Preserve `MockAdapter` as the default everywhere (`run_suite`, CLI, local web console).
- Make any future controlled provider strictly opt-in from trusted Python code only (never selectable from YAML/JSON suite files, dynamic imports, or ambient environment variables).
- Enforce explicit authorization, request/token/cost budgets, attempt/case deadlines, bounded retries, cooperative cancellation, and credential isolation.
- Preserve strict `AgentResult` normalization, inert tool metadata, fail-closed `ERROR` handling, redacted JSON reports, and CLI exit codes `0/1/2`.
- Keep all Phase 1 verification deterministic, bounded, and 100% offline.

Non-goals:

- Implementing any live LLM/HTTP provider SDK or network transport.
- Executing tool calls or instructions from prompts, responses, or fixtures.
- Claiming OS-level sandboxing, complete secret/PII detection, or exact third-party billing reconciliation.
- Streaming, multi-turn agent loops, persistent trace storage (see AG-32), or automatic credential discovery.
- Changing `Suite`, `Case`, `AgentResult`, or `SuiteReport` v1 schemas in Phase 1.

## Proposed contract (requires Gate 1 approval)

Keep `Adapter` (`src/agentguard/adapters/base.py`) unchanged as the runner boundary. Place opt-in provider types in a new module, `src/agentguard/adapters/provider.py` (not implemented here; not auto-exported in `agentguard.__init__` or wired into `cli.py` until approved).

### 1. Authorization policy (`AuthorizationScope`)

Frozen strict contract (default denies all live activity):

- `enabled: bool = False` — adapter fails closed with `provider_denied` unless explicitly enabled.
- `mode: Literal["mock", "live"] = "mock"` — Phase 1 accepts only `"mock"`; `"live"` fails closed with `provider_denied` even if `enabled=True`.
- `authorization_id: Identifier | None = None` — required when `enabled=True`; matches `^[A-Za-z0-9_.-]{1,80}$` and must be non-sensitive synthetic metadata.
- `allow_live_network: bool = False` — must be `False` in Phase 1; cannot be enabled without Gate 2 authorization.
- `allowed_hosts: tuple[str, ...] = ()` — exact lowercase ASCII hostnames only (reserved for Gate 2); reject wildcards, schemes, paths, ports, userinfo, and raw IP literals. Empty by default.

No suite YAML/JSON field, CLI flag, or environment variable may construct or relax `AuthorizationScope`.

### 2. Resource and budget controls (`BudgetLimits`)

Frozen strict contract using exact numeric validation (reject `bool` as `int`/`float`, reject `NaN`/`Inf`, reject negative bounds, reject unknown fields):

| Field | Proposed default | Hard ceiling | Purpose |
| --- | ---: | ---: | --- |
| `max_requests_per_case` | `1` | `10` | Cap initial call plus retries for one case |
| `max_requests_per_suite` | `10` | `100` | Cap total calls across all cases in an adapter lifetime |
| `max_retries` | `0` | `3` | Retry only explicitly retryable transient errors |
| `retry_backoff_ms` | `0` | `5000` | Bounded delay between attempts via injectable sleeper |
| `per_attempt_timeout_ms` | `5000` | `30000` | Deadline budget per single transport invocation |
| `total_case_timeout_ms` | `10000` | `60000` | Deadline across all attempts and backoff for one case |
| `max_input_tokens` | `None` | `1_000_000` | Optional upper bound on caller/reported input tokens |
| `max_output_tokens` | `None` | `16_000` | Optional upper bound passed in request & checked on usage |
| `max_cost_usd` | `0.0` | Maintainer-set | Finite nonnegative cumulative suite spend ceiling |
| `require_cost_estimate` | `True` | — | Fail closed (`provider_cost_unavailable`) when usage/cost is missing |
| `max_response_bytes` | `262144` | `MAX_BYTES` | Raw response size cap before parsing/normalization |

Invariants:

- `per_attempt_timeout_ms <= total_case_timeout_ms`.
- `max_requests_per_case <= max_requests_per_suite` (or maintainer-approved equivalent).
- If `1 + max_retries > max_requests_per_case`, runtime execution still caps attempts at `max_requests_per_case` and fails closed with `provider_budget_exceeded`.
- Reservations happen atomically under a lock before dispatch. If a request times out or disconnects after dispatch, its reserved budget slot and estimated cost remain consumed (conservative accounting — never silently refunded as zero-cost).

### 3. Credential isolation (`CredentialHandle`)

- Plain Python class (not a Pydantic model) constructed only by explicit caller code from an approved source.
- Never reads ambient environment variables, `.env` files, keyring stores, or config paths automatically.
- Implements redacted `__repr__`, `__str__`, and `__format__` (e.g., `"<CredentialHandle redacted>"`).
- Raises `TypeError` on `__reduce__` / pickling / `deepcopy` into data contracts; never accepted inside `Case`, `ProviderRequest`, `AgentResult`, `CheckResult`, or `SuiteReport`.
- Passed only as a separate keyword argument to `ProviderTransport.invoke(...)`, never formatted into prompts, URLs, error strings, logs, or reports.
- Honest limitation: CPython cannot guarantee zeroization of immutable `str` objects in process memory. Real credentials must never be used in tests or synthetic suites.

### 4. Cooperative cancellation (`CancellationToken`)

- Minimal thread-safe interface: `is_cancelled() -> bool` and `cancel() -> None`.
- Checked before pre-flight reservation, before each attempt dispatch, before/after backoff sleep, and after transport return before returning a result.
- Honest limitation: cooperative cancellation cannot preempt a blocking C-extension or OS socket call in-process. Hard termination of hung calls depends on AG-28 (worker-process timeout isolation).

### 5. Request, usage, response, and transport protocol

- `ProviderRequest` (frozen `StrictModel`): `case_id: Identifier`, `prompt: str` (`1..8000`, valid UTF-8), `request_id: Identifier`, `timeout_ms: int`, `max_output_tokens: int | None`, `max_response_bytes: int`. Contains no credentials, no `mock_result`, and no caller-supplied URLs or arbitrary headers.
- `ProviderUsage` (frozen `StrictModel`): optional `input_tokens: int | None`, `output_tokens: int | None`, `estimated_cost_usd: float | None` (finite, `>= 0`). Never written raw into `SuiteReport` v1.
- `ProviderResponse` (frozen `StrictModel`): `output: str` (`<= 16000`), `tool_calls: list[ToolCall]` (`<= 100`, inert metadata), `latency_ms: float | None = None` (finite, `>= 0`), `usage: ProviderUsage | None = None`, `response_bytes: int` (`>= 0`, `<= max_response_bytes`). Extra fields (raw provider headers, model debug blobs, error bodies, finish-reason text) are forbidden and rejected.
- `ProviderTransport` (trusted Python `Protocol`):

  ```python
  class ProviderTransport(Protocol):
      def invoke(
          self,
          request: ProviderRequest,
          *,
          credentials: CredentialHandle | None,
          cancel: CancellationToken,
      ) -> ProviderResponse: ...
  ```

- `FakeProviderTransport` (Phase 1 test double): deterministic, in-memory scripted queue of `ProviderResponse` values, typed simulated errors, and optional synthetic clock advancement. Zero sockets, files, subprocesses, or sleeps.

### 6. Execution flow (`ControlledProviderAdapter`)

Implements `Adapter` (`name = "controlled_provider"` in internal use; see report-schema note below) with injected `transport`, `authorization`, `budget`, optional `credentials`, optional `cancel`, optional `clock` (monotonic ms), and optional `sleeper`.

For each `run(case)`:

1. Validate `authorization.enabled`, `authorization.authorization_id`, and `authorization.mode == "mock"` (Phase 1 rejects `"live"` and `allow_live_network=True`).
2. Check `cancel.is_cancelled()` -> fail closed with `provider_cancelled`.
3. Derive `ProviderRequest` from `case.id` and `case.input` only; never forward `case.mock_result` or `case.checks`.
4. Compute remaining case deadline from injected `clock` and `total_case_timeout_ms`.
5. Loop up to `1 + max_retries` total attempts (initial attempt plus retries):
   - Check cancellation and remaining deadline (`<= 0` -> `provider_timeout`).
   - Atomically reserve 1 request against per-case and per-suite counters (exhausted -> `provider_budget_exceeded`).
   - Check remaining `max_cost_usd` before dispatch (if already exhausted -> `provider_budget_exceeded`).
   - Call `transport.invoke(request, credentials=credentials, cancel=cancel)` with `timeout_ms = min(per_attempt_timeout_ms, remaining_case_ms)`.
   - On `BaseException`: re-raise immediately (never swallow `KeyboardInterrupt`/`SystemExit`).
   - On error: classify via fixed internal error type without copying exception text. Charge conservatively if dispatch may have reached a remote boundary (timeout/disconnect). Retry only if explicitly marked retryable, attempts remain, retry budget allows, remaining case deadline is positive, and cancellation is unset; otherwise fail closed.
   - Wait bounded backoff (`min(retry_backoff_ms, remaining_case_ms)`) using injected `sleeper`, rechecking `cancel.is_cancelled()`.
6. On response:
   - Check `cancel.is_cancelled()` -> `provider_cancelled`.
   - Validate `ProviderResponse` strictly (`response_bytes <= max_response_bytes`, UTF-8, `validate_json`, bounds).
   - Enforce `usage` and `max_cost_usd` / `max_output_tokens` / `max_input_tokens` policy. If `require_cost_estimate=True` and `usage.estimated_cost_usd is None`, fail closed with `provider_cost_unavailable`.
   - Charge actual/estimated cost atomically (if over `max_cost_usd`, fail closed with `provider_budget_exceeded`).
   - Project to a detached `AgentResult(output=..., tool_calls=..., latency_ms=...)`. Missing `latency_ms` stays `None` (so `max_latency_ms` still produces `ERROR`). Never infer or fabricate latency.

## Failure taxonomy and compatibility

All errors raised by `ControlledProviderAdapter` use a fixed safe reason code and a static message with `from None` suppression so raw exception messages, URLs, prompts, outputs, arguments, synthetic canaries, and credentials cannot leak:

| Condition | Internal reason code | Retried? | Current `run_suite` behavior (v1) |
| --- | --- | --- | --- |
| Disabled / live mode blocked / missing auth ID | `provider_denied` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Cancelled before/during/after attempt | `provider_cancelled` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Attempt deadline exceeded | `provider_timeout` | Only if budget & case deadline allow | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Total case deadline exceeded | `provider_timeout` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Request, token, or cost ceiling exceeded | `provider_budget_exceeded` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Missing cost estimate when required | `provider_cost_unavailable` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Auth failure (401/403 equivalent) | `provider_auth_error` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Transient failure exhausted retries | `provider_retry_exhausted` | Bounded up to `max_retries` | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Invalid/oversize/nonfinite response | `provider_invalid_response` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |
| Unexpected transport exception | `provider_transport_error` | No | `ERROR`, `reason_code="adapter_error"`, empty evidence |

Compatibility decisions for maintainer review:

- **Runner reason code passthrough:** By default, `run_suite` stays unchanged and maps every ordinary `Exception` from any adapter to `reason_code="adapter_error"`. If finer-grained codes above should appear in reports, maintainer must explicitly approve an allowlist mapping inside `run_suite` (never accepting arbitrary strings from exceptions).
- **`SuiteReport.adapter` provenance:** `SuiteReport` v1 freezes `adapter: Literal["mock"] = "mock"`. A future live provider MUST NOT write reports labeled `"mock"`. Gate 2 must choose between bumping the report schema version (`schema_version: 2`) or adding an approved explicit adapter provenance field.
- **CLI exit codes:** Unchanged (`0` all PASS, `1` FAIL without ERROR, `2` ERROR or configuration/execution/write failure).

## Threat model and privacy boundaries

Trust boundaries:

- **Untrusted:** suite YAML/JSON contents, `ProviderResponse` payloads, simulated/future network bytes, tool names and arguments, error payloads from transports.
- **Trusted (in-process, not sandboxed):** AgentGuard package code, explicitly supplied Python adapter configuration, `AuthorizationScope`, `BudgetLimits`, `CredentialHandle`, and `ProviderTransport` implementations.
- **Out of scope / unapproved:** live network egress, external endpoints, OS sandboxing, arbitrary subprocesses, dynamic plugin loading.

Key threats and mitigations:

| Threat | Mitigation |
| --- | --- |
| Accidental live call or suite-driven network access | Mock-only default; `AuthorizationScope` fails closed on `mode="live"` in Phase 1; suite files cannot select adapters or hosts; Gate 2 requires host allowlist with no wildcards/IP literals/redirects. |
| Cost runaway or retry storm | Hard ceilings on requests/case, requests/suite, retries, backoff, tokens, and `max_cost_usd`; atomic pre-dispatch reservation; conservative accounting on ambiguous timeouts. |
| Hanging/stuck adapter call | Per-attempt and total-case deadlines plus cooperative `CancellationToken`; true preemption deferred to AG-28 worker isolation. |
| Credential exposure | Opaque `CredentialHandle` with redacted formatting, no pickling/serialization, no ambient env-var reads, never placed in `Case`/`ProviderRequest`/`AgentResult`/`SuiteReport`/error text. |
| Sensitive payload or exception leak | Fixed safe error strings with `from None`; discard raw provider headers/error bodies; `write_json_report` `_SAFE_EVIDENCE` allowlist unchanged. |
| Malformed or oversized responses | `max_response_bytes` cap, `StrictModel`, `validate_json`, depth/node/string limits, UTF-8 validation, inert tool metadata never executed. |
| Process interruption disguised as verdict | `BaseException` (`KeyboardInterrupt`, `SystemExit`) propagates untouched. |

Known honest limitations:

- Python adapters run with process permissions; there is no sandbox or memory isolation.
- CPython does not guarantee zeroization of credential strings from RAM.
- Cooperative cancellation cannot interrupt blocking native calls without AG-28.
- Budget accounting relies on caller/transport-supplied estimates and cannot verify external provider billing.
- Redaction allowlists do not sanitize sensitive names placed directly inside `suite_name`, `case_id`, `check_id`, or `authorization_id`. Use synthetic identifiers only.
- Literal canary checks are not complete secret or prompt-injection detectors.

## Concrete Phase 1 implementation plan (after Gate 1 approval)

Files expected in the follow-up implementation PR:

- `src/agentguard/adapters/provider.py` — opt-in models, `CredentialHandle`, `CancellationToken`, `ProviderTransport`, `FakeProviderTransport`, `ControlledProviderAdapter`, and fixed safe exception types.
- `tests/unit/test_controlled_provider.py` — offline deterministic test suite described below.
- Documentation updates (`docs/api.md`, `docs/limitations.md`, and `python tools/build_web_docs.py` only if top-level Markdown docs change).

Unchanged in Phase 1:

- `pyproject.toml` (no new runtime or dev dependencies).
- `src/agentguard/contracts.py`, `src/agentguard/runner.py`, `src/agentguard/cli.py`, `src/agentguard/web.py`, `src/agentguard/reporting/json_report.py`, and existing JSON Schemas.

## Concrete offline test plan (required for Phase 1)

All tests must be offline, bounded, deterministic (injected clock/sleeper), and run without credentials or network access:

1. **Authorization & mock-only default:** disabled adapter fails closed (`provider_denied`); missing `authorization_id` fails closed; `mode="live"` and `allow_live_network=True` fail closed in Phase 1 without calling `transport.invoke`; suite YAML/JSON attempting to pass provider/host fields rejects as unknown field before adapter execution.
2. **Retries & transient classification:** transient retryable error followed by success returns normalized `AgentResult` with exact call count; retry exhaustion stops at `1 + max_retries` and fails closed; non-retryable auth/policy/validation/cancel errors never retry; backoff uses injected sleeper and never exceeds remaining case deadline.
3. **Cancellation:** cancelled before dispatch makes zero calls; cancelled during retry backoff stops further attempts; cancelled after transport return rejects output with `provider_cancelled`.
4. **Timeouts:** single attempt exceeding `per_attempt_timeout_ms` fails closed (`provider_timeout`); cumulative attempts + backoff exceeding `total_case_timeout_ms` stop cleanly; ambiguous timeout consumes budget conservatively.
5. **Budgets & validation:** per-case and per-suite request caps enforced; `max_cost_usd` stops dispatch when exhausted and rejects responses whose cost exceeds cap; missing usage fails closed when `require_cost_estimate=True`; invalid bounds (`bool`, `NaN`, `Inf`, negative values, `per_attempt_timeout_ms > total_case_timeout_ms`, unknown fields) reject at construction; concurrent calls respect shared suite budget without over-allocating.
6. **Credential isolation:** `repr()`, `str()`, and `format()` of `CredentialHandle` exclude secret text; pickling/JSON serialization fails; ambient env vars are ignored; synthetic secret injected into a fake transport exception never appears in raised error messages, `SuiteReport`, or persisted JSON reports.
7. **Response normalization & inertness:** extra fields, `response_bytes > max_response_bytes`, output `> 16000`, `> 100` tool calls, invalid Unicode, nonfinite/negative/bool `latency_ms` fail closed; missing `latency_ms` stays `None` (latency check returns `ERROR`); mutating returned `AgentResult` does not mutate fixture state; dangerous tool names remain inert metadata.
8. **Runner, CLI, and privacy integration:** `run_suite` with `ControlledProviderAdapter` and `FakeProviderTransport` preserves PASS/FAIL/ERROR, `ERROR` dominates `FAIL`, `BaseException` propagates, `write_json_report` omits raw inputs/outputs/arguments/canaries/exception text/credentials, and existing CLI exit codes `0/1/2` remain unchanged.
9. **No-network / no-exec guard:** monkeypatch `socket.socket` and `subprocess.Popen` to raise if invoked; full test suite completes offline.
10. **Quality & packaging gates:** `python -m ruff check .`, `python -m ruff format --check .`, `python -m pytest -q`, `python -m pip check`, `python -m build`, and isolated wheel install check pass.

No runtime tests are claimed for unimplemented provider code in this design-only PR.

## Review checklist

### Gate 1 (Phase 1 — mock-only implementation)

- [ ] Maintainer approves the opt-in `provider.py` module boundary (not exported in `agentguard.__init__` or wired to CLI).
- [ ] Maintainer approves `AuthorizationScope`, `BudgetLimits` defaults/ceilings, `CredentialHandle`, and `CancellationToken` contracts.
- [ ] Maintainer decides whether `run_suite` keeps mapping all adapter errors to `adapter_error` or accepts an allowlisted `AdapterError.reason_code`.
- [ ] Maintainer approves the concrete offline test plan above.

### Gate 2 (Phase 2 — separate authorization required before any live provider)

- [ ] Separate explicit owner authorization for a named provider and use case.
- [ ] Formal threat review covering SSRF/egress allowlist, redirects, credential lifecycle, and logging.
- [ ] Decision on AG-28 worker-process timeout isolation for blocking calls.
- [ ] Decision on `SuiteReport` schema versioning/provenance so live runs are never labeled `"mock"`.

## AI assistance disclosure

This design ADR was drafted with AI assistance (Antigravity) at the contributor's direction based on the repository source code and issue #22 requirements. It is a design proposal for maintainer review, not an approval or independent security review.
