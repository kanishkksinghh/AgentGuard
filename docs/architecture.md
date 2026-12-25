# Architecture

AgentGuard v0.1 evaluates inert, synthetic local fixtures. CLI → strict loader → runner → trusted adapter → pure evaluator registry → case aggregation → redacted JSON report.

The contracts in `AgentGuard_JCode/PROJECT_SPEC.md` sections 6–8 are frozen for this implementation. Python 3.11+ and a src package layout are required. JSON and YAML inputs are bounded to 256 KiB and depth 16; schemas reject unknown fields, duplicate identifiers, unsafe YAML, and invalid numeric values. Check-specific validation happens before adapter execution.

`run_suite` preserves case/check order. Ordinary adapter or evaluator exceptions become safe ERROR verdicts. ERROR dominates FAIL; FAIL dominates PASS. Report counts count cases. Fixture latency is declared data, while elapsed_ms measures harness execution.

Adapters and registered evaluators are trusted Python code, not a sandbox. Fixtures never cause imports, subprocesses, tools, or network calls. Nine builtins use literal output matching and tool metadata (including ordered sequences). Reports expose identifiers and safe scalar evidence; authors must keep names and identifiers non-sensitive.

Planning files remain unchanged in AgentGuard_JCode. Codex native workers replace JCode session mechanics. Local verification is separate from public publication, license approval, and remote CI.

## Proposed framework trace import

[ADR-0001](adrs/0001-offline-framework-trace-import.md) defines the offline framework trace import contract. `agentguard.adapters.langchain_trace` implements the bounded `langchain-core` `AIMessage` JSON projection (`load_langchain_trace`, `normalize_langchain_trace`) returning `NormalizedTrace` without importing `langchain` or executing tool calls.

## Proposed controlled provider adapter

[ADR-0002](adrs/0002-controlled-provider-adapter.md) proposes an opt-in, mock-only-default
controlled provider adapter contract with explicit authorization, budget, timeout,
cancellation, and credential-isolation boundaries. It is a design-only proposal awaiting
maintainer review and separate authorization; no provider implementation is added by this ADR.
