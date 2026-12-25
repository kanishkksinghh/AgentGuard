# ADR-0002: Versioned normalized trace replay (AG-18)

Status: requester-approved contract; implementation proposed for maintainer PR review.
Related: upstream issue #11; prerequisite to the separate AG-30 design in PR #39.

The requester approved the exact envelope and public API in this development
session before implementation. This records that approval; it does not claim a
GitHub review or approval from an independent maintainer.

## Decision

Use one strict JSON envelope with required `schema_version: 1`, `case_id` and
`result: AgentResult`. Reuse the existing Adapter protocol, result validation,
evaluators and report format. Expose `Trace`, `load_trace(path)` and
`TraceAdapter(list[Trace])` from the SDK and adapters package. No new dependency.

The loader accepts only bounded, explicitly selected local JSON; failures have
fixed content-free errors. The adapter validates and snapshots its collection,
matches case IDs, and returns deep copies. Missing trace results become existing
runner adapter ERROR records, never fallback PASS results. Missing output rejects;
missing latency is not inferred. Raw inputs/outputs/arguments remain outside reports.

See [the format and threat/privacy boundaries](../trace-import.md) for limits,
failure messages, replay semantics and trusted programmatic model limitations.

## Compatibility and alternatives

No Suite/Case/report schema, CLI, registry or runner changes. Existing
`mock_result` remains required but is ignored by trace replay. Report label `mock`
describes replay, not a claim about framework origin. We deliberately avoid adding
a conversation schema, streaming merger, URL fetching or a second runner path.

Returning only an `AgentResult` from the loader would lose case identity and
versioning. Putting framework fields in this envelope would couple the shared
contract to unapproved producers. Framework projection remains separate AG-30 work.

## Verification plan

- Versioned synthetic compatibility fixtures and exact version/required-field tests.
- Strict invalid-result, duplicate-key, encoding, depth and file-boundary tests.
- Snapshot/result isolation, duplicate IDs and missing-case rejection.
- Offline end-to-end PASS/FAIL/ERROR and missing evidence; socket/subprocess/framework
  import guards, redacted persisted report assertions and deterministic replay.
- Full regression, Ruff, all CLI example exit statuses, build and clean-wheel replay.

Actual executed results are recorded in PROGRESS.md and FINAL_REPORT.md.
AI assistance: implementation and documentation developed with Codex at the
requester's direction, subject to human review; no independent-contributor claim.
