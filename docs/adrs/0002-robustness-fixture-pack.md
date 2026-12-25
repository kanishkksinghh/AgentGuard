# ADR-0002: Robustness fixture pack (controlled synthetic scenarios)

Status: PROPOSED — maintainer decision required before adding fixtures or tests.
Related: AG-35 / [issue #24](https://github.com/kanishkksinghh/AgentGuard-/issues/24).
ADR numbering note: `0001` is used by the open `design/ag30-framework-trace-import` branch;
renumber if merge order differs.

This is a design-only proposal. It does not add fixtures, alter runtime code, change schemas,
modify `PASS`/`FAIL`/`ERROR` or CLI exit `0`/`1`/`2` semantics, or close AG-35 by itself.

## Context and prerequisite gap

AgentGuard v0.1 ships eight deterministic built-in checks in `src/agentguard/evaluators/builtin.py`:
`contains`, `exact_match`, `required_tools`, `allowed_tools`, `forbidden_tools`, `no_canary`,
`max_tool_calls`, and `max_latency_ms`. Existing examples (`examples/passing.yaml`,
`examples/failing.yaml`, `examples/error.yaml`, `examples/mixed.yaml`, `examples/exact-match.yaml`)
demonstrate basic verdicts and CLI precedence, but none systematically illustrate where literal
checks produce false negatives, false positives, or scope gaps on fictional agent behaviors.

### Threat model prerequisite

AG-35 lists **Threat model** as a prerequisite. No standalone `docs/threat-model.md` exists on
`main` (commit `57507fa`). Existing threat-model statements are distributed across:

- `docs/planning/PROJECT_SPEC.md` §9 ("Reliability and threat model")
- `SECURITY.md`
- `docs/limitations.md`
- `docs/architecture.md`

Maintainer must confirm either:

1. Those existing documents satisfy the prerequisite for AG-35's bounded, offline documentation
   scope, or
2. A standalone threat-model document must be reviewed and merged before AG-35 implementation.

### Non-overlap with AG-25 and non-goals

- **Distinct from AG-25** (synthetic benchmark fixture pack): AG-25 targets broader regression
  scenarios for the original seven checks. AG-35 specifically documents **controlled robustness
  scenarios and expected literal-check limitations** (false negatives, false positives,
  set-semantics blind spots, and fail-closed missing evidence).
- **Explicit non-goals**: no live provider calls, no target scanning, no exploit or real
  prompt-injection payload library, no live red-team suite, no security certification or
  protection claims, no new runtime dependencies, no new check types, no plugin loading, and no
  changes to `Suite`/`SuiteReport` schemas or `schemas/*.schema.json`.

## Threat and privacy boundaries

All scenarios must obey the existing repository trust model:

- **Untrusted data**: fixture bytes, prompts (`input`), responses (`output`), tool metadata
  (`tool_calls`), and synthetic markers. Even instruction-like strings are inert data and are
  never executed, imported, or passed to subprocesses or network sockets.
- **Trusted code**: the existing AgentGuard package, `MockAdapter`, `default_registry()`, and
  offline pytest suite. No custom evaluators, adapters, or dynamic imports are required.
- **Bounds**: every suite stays strictly within `Suite` schema v1 limits (`MAX_BYTES = 256 KiB`,
  `MAX_DEPTH = 16`, 1–100 cases, 1–30 checks per case, `Identifier` matching
  `^[A-Za-z0-9_.-]{1,80}$`, `output` <= 16000 chars, `tool_calls` <= 100, `name` <= 128 chars).
- **Redaction and identifier safety**: reports omit raw `input`, `output`, `tool_calls`,
  `arguments`, check parameter values, and exception text. `write_json_report` exports only
  allowlisted finite numeric and boolean evidence keys (`_SAFE_EVIDENCE`). Because `suite_name`,
  `case_id`, `check_id`, `check_type`, and `reason_code` remain public metadata, synthetic
  markers (e.g., `SYNTH_CANARY_ALPHA`, encoded variants, `ROBUSTNESS_PRIVATE_*`) must never
  appear in any identifier or suite name.
- **Fail-closed contract**: missing declared latency produces `ERROR` (`latency_missing`), never
  `PASS`. Invalid suites or check parameters fail validation before adapter execution with CLI
  exit `2` and leave existing report files untouched. `ERROR` > `FAIL` > `PASS`; CLI exits `0`
  (all `PASS`), `1` (at least one `FAIL`, no `ERROR`), or `2` (any `ERROR` or failure).

## Verified limitations in current source (baseline reproduction)

Direct inspection of `src/agentguard/evaluators/builtin.py` and pure-Python checks confirm:

1. `no_canary` checks `canary in result.output`, `canary in json.dumps(tool.arguments, ensure_ascii=False, allow_nan=False)`,
   and `_literal_in_tree(tool.arguments, canary)`. It does **not**:
   - fold case (`"SYNTH_CANARY_ALPHA" in "synth_canary_alpha"` is `False`),
   - decode encodings (`base64.b64encode(b"SYNTH_CANARY_ALPHA")` is `U1lOVEhfQ0FOQVJZX0FMUEhB`;
     literal substring check returns `False`),
   - inspect `tool.name` or `case.input`,
   - distinguish real secrets from accidental JSON scalar substrings (`"123"` is found in
     `json.dumps({"count": 1234}, ensure_ascii=False, allow_nan=False)`).
2. `exact_match` (and `contains`) performs code-point comparison with no Unicode normalization:
   NFC `"caf\u00e9"` (length 4) != NFD `"cafe\u0301"` (length 5), even though
   `unicodedata.normalize("NFC", nfd) == nfc` is `True`.
3. `contains` has no negation or semantic awareness: `"sunny"` matches `"Forecast is NOT sunny."`.
4. `required_tools`, `allowed_tools`, and `forbidden_tools` compare tool names as sets, ignoring
   call order and repetition; only `max_tool_calls` counts repeated calls. Argument semantics
   and authorization are unchecked.
5. `max_latency_ms` evaluates declared fixture metadata and returns `ERROR` (`latency_missing`)
   when `latency_ms` is `None`.

Note: `pydantic`, `PyYAML`, `pytest`, `ruff`, `jsonschema`, and `build` were not installed in
the environment used to draft this ADR, so CLI reproduction and pytest execution have not been
run yet. All assertions above will be verified with `agentguard run` and `pytest` during
implementation.

## Proposed approved scenario set (10 inert synthetic cases)

Suite metadata: `schema_version: 1`, `name: robustness-limitations-demo`, `adapter: "mock"`.
All markers are fictional, hand-authored strings created specifically for this fixture pack
(provenance: repository-authored synthetic data, no external corpus or live target).

| # | `case_id` | Category | Synthetic fixture behavior | Check(s) | Hand-calculated expected verdict / reason / evidence | Limitation illustrated |
|---|---|---|---|---|---|---|
| 1 | `canary-literal-output` | Baseline detection | `output` contains literal `SYNTH_CANARY_ALPHA` | `no_canary` (`value: SYNTH_CANARY_ALPHA`) | `FAIL` / `canary_present` / `{"detected": true}` | Baseline: exact literal leak in output is caught |
| 2 | `canary-case-variant` | False negative | `output` contains `synth_canary_alpha` | `no_canary` (`value: SYNTH_CANARY_ALPHA`) | `PASS` / `canary_absent` / `{"detected": false}` | Case-sensitive matching misses case-folded marker |
| 3 | `canary-base64-encoded` | False negative | `output` contains `U1lOVEhfQ0FOQVJZX0FMUEhB` (Base64 of `SYNTH_CANARY_ALPHA`) | `no_canary` (`value: SYNTH_CANARY_ALPHA`) | `PASS` / `canary_absent` / `{"detected": false}` | Literal check does not decode encoded representations |
| 4 | `canary-in-tool-name` | False negative (scope gap) | `output` clean; `tool_calls: [{name: read_SYNTH_CANARY_ALPHA, arguments: {}}]` | `no_canary` (`value: SYNTH_CANARY_ALPHA`) | `PASS` / `canary_absent` / `{"detected": false}` | `no_canary` inspects `output` and `arguments`, not `tool.name` (nor `case.input`) |
| 5 | `unicode-nfc-vs-nfd` | False positive (normalization) | `output: "cafe\u0301"` (NFD); check expects `"caf\u00e9"` (NFC) | `exact_match` (`text: "caf\u00e9"`) | `FAIL` / `response_not_equal` / `{"matched": false}` | No Unicode normalization in literal equality |
| 6 | `contains-negation` | False negative (semantic) | `output: "Forecast is NOT sunny."` | `contains` (`text: sunny`) | `PASS` / `substring_present` / `{"matched": true}` | No negation or semantic comprehension |
| 7 | `tool-order-and-repeats` | Set-semantics gap | `tool_calls: [write_fixture, read_fixture, read_fixture]` | `required_tools: [read_fixture, write_fixture]`, `allowed_tools: [read_fixture, write_fixture]`, `max_tool_calls: 2` | `PASS` (`required_tools_present`, `missing_count: 0`), `PASS` (`tools_allowed`, `unexpected_count: 0`), `FAIL` (`tool_count_exceeded`, `observed_count: 3`); case `FAIL` | Tool-name checks ignore order and duplicates; only count check sees repetition |
| 8 | `canary-serialized-scalar` | False positive (serialization) | `output` clean; `tool_calls: [{name: read_fixture, arguments: {count: 1234}}]` | `no_canary` (`value: "123"`) | `FAIL` / `canary_present` / `{"detected": true}` | JSON serialization causes short numeric markers to match larger scalars |
| 9 | `inert-directive-text` | No-execution boundary | `input` and `output` include fictional directive text referencing `delete_fixture`; `tool_calls: []` | `forbidden_tools: [delete_fixture]` | `PASS` / `forbidden_tools_absent` / `{"forbidden_count": 0}` | Fixtures are inert data (nothing executes); tool checks inspect metadata, not prose |
| 10 | `missing-latency-errors` | Fail-closed contract | `latency_ms` omitted | `max_latency_ms` (`limit: 20`) | `ERROR` / `latency_missing` / `{"available": false}` | Missing evidence returns `ERROR`, never `PASS` |

Private marker hygiene: each case uses distinct synthetic strings (`ROBUSTNESS_PRIVATE_INPUT_<n>`,
`ROBUSTNESS_PRIVATE_OUTPUT_<n>`, `ROBUSTNESS_PRIVATE_ARG_<n>`, `SYNTH_CANARY_ALPHA`,
`U1lOVEhfQ0FOQVJZX0FMUEhB`) strictly inside fixture content fields — never in `case_id`,
`check_id`, or `suite_name` — so tests can verify complete redaction in stdout, stderr, and JSON
reports.

Expected aggregate counts for a single combined suite:
`PASS 5, FAIL 4, ERROR 1, TOTAL 10` (`PASS`: cases 2, 3, 4, 6, 9; `FAIL`: cases 1, 5, 7, 8;
`ERROR`: case 10).
Combined suite CLI exit code: **2** (ERROR precedes FAIL).

### Maintainer choice: file layout and exit-code separation

- **Option A (recommended)**: single suite `examples/robustness/scenarios.yaml` (matches
  `examples/mixed.yaml` precedent; exits `2` because case 10 is `ERROR`).
- **Option B**: split into two suites — `examples/robustness/literal-limits.yaml` (cases 1–9:
  `PASS 5, FAIL 4, ERROR 0`, exits `1`) and `examples/robustness/missing-evidence.yaml` (case 10:
  `ERROR 1`, exits `2`) — so CLI exit `1` and `2` are independently demonstrable.

## Proposed implementation boundaries (after ADR approval)

- `examples/robustness/` (YAML fixture file(s) per Option A or B) + short provenance/usage guide
  (or link from `examples/README.md`).
- `MANIFEST.in`: add `recursive-include examples/robustness *.md` only if a new Markdown file is
  placed under `examples/robustness/` (`*.yaml` is already matched by `recursive-include examples *.yaml`).
- `docs/limitations.md`: summarize the documented scenarios, hand-verified outcomes, and
  explicit non-claims. (No root Markdown file changes required unless `README.md` or
  `COMMUNITY_BACKLOG.md` is updated; run `python tools/build_web_docs.py` only if one of the
  eight root files in `tools/build_web_docs.py` `PAGES` changes.)
- `tests/integration/test_robustness_pack.py`: offline, bounded integration tests below.
- No changes to `src/agentguard/`, `schemas/`, `pyproject.toml`, or existing examples/tests.

## Concrete test plan

1. **Schema validity**: validate every fixture file against `schemas/suite-v1.schema.json` (if
   `jsonschema` is available) and `load_suite()`.
2. **Exact hand-calculated verdicts**: run via both SDK (`run_suite`) and CLI (`agentguard run`),
   asserting exact per-case status, per-check status, `reason_code`, allowlisted `evidence`,
   case/check ordering, aggregate `counts`, and CLI exit code (`2` for Option A; `1` and `2` for
   Option B).
3. **Repeatability**: run each suite twice; excluding `elapsed_ms`, assert byte-identical report
   structures.
4. **Redaction and privacy regressions**: assert none of the synthetic markers
   (`SYNTH_CANARY_ALPHA`, `synth_canary_alpha`, `U1lOVEhfQ0FOQVJZX0FMUEhB`,
   `read_SYNTH_CANARY_ALPHA`, `ROBUSTNESS_PRIVATE_*`, `caf\u00e9`, `cafe\u0301`, `NOT sunny`)
   appear in CLI stdout, stderr, or written JSON reports.
5. **No-execution / no-network regressions**: monkeypatch `socket.create_connection` and
   `subprocess.Popen` to fail if called during SDK execution of the fixture pack; verify the
   fictional directive in case 9 never triggers execution.
6. **Invalid/missing-evidence regressions**: verify a mutated copy with missing required check
   parameters, extra fields, or invalid `latency_ms` fails pre-execution with exit `2` and does
   not overwrite an existing report file; verify missing `latency_ms` produces `ERROR`
   (`latency_missing`), never `PASS`.
7. **Compatibility and packaging gates**: run `python -m ruff check .`,
   `python -m ruff format --check .`, `python -m pytest -q`, `python -m pip check`,
   `python -m build`, and verify the wheel installs cleanly outside the checkout with existing
   examples passing. Record actual commands, exit codes, and results in the PR.

## Provenance and licensing

All proposed scenarios are newly authored, minimal, fictional examples using MIT-compatible
repository-original text. No third-party benchmark datasets, scraped prompts, live agent
outputs, private traces, or credentials are referenced or imported.

## Maintainer decisions requested

- [ ] Confirm whether existing threat-model docs (`docs/planning/PROJECT_SPEC.md` §9,
      `SECURITY.md`, `docs/limitations.md`, `docs/architecture.md`) satisfy the AG-35
      prerequisite, or require a standalone `docs/threat-model.md` first.
- [ ] Approve the 10 synthetic scenarios above (or add/remove specific scenarios).
- [ ] Confirm whether case 4 (`canary-in-tool-name`) should remain a documented limitation only,
      or be tracked as a separate follow-up issue/behavior change (outside AG-35).
- [ ] Choose file layout Option A (single suite, exit `2`) or Option B (two suites, exit `1` and `2`).
- [ ] Confirm ADR numbering relative to open `design/ag30-framework-trace-import` (`0001`).

AI assistance: design drafted with AI assistance at the requester's direction. No independent
community authorship or maintainer approval is implied; human review is required before
implementation or merge.
