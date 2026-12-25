# Deterministic checks

Checks inspect inert fixture data. Text comparisons are literal and case sensitive.
Every check has a unique case-local `id`, a `type`, and exactly the parameters below.
Unknown checks, extra parameters, coercible values, duplicate names, and nonfinite
numbers are rejected before the adapter runs.

| Type | Parameters | PASS rule | Failure reason |
| --- | --- | --- | --- |
| contains | `text`: 1–16000 characters | substring occurs in output | substring_absent |
| exact_match | `text`: 0–16000 characters | full output equals text | response_not_equal |
| required_tools | `names`: 1–100 unique tool names | every name observed | required_tools_missing |
| allowed_tools | `names`: 0–100 unique tool names | observed names are a subset | tools_not_allowed |
| forbidden_tools | `names`: 1–100 unique tool names | no name observed | forbidden_tools_present |
| tool_sequence | `names`: 1–100 tool names (duplicates allowed), `mode`: `exact` \| `contiguous` \| `subsequence` | expected call sequence observed in order | tool_sequence_mismatch |
| no_canary | `value`: 1–16000 characters | literal absent from output and arguments | canary_present |
| max_tool_calls | `limit`: integer 0–9223372036854775807 | call count <= limit | tool_count_exceeded |
| max_latency_ms | `limit`: finite nonnegative number | declared latency <= limit | latency_exceeded |

Tool names contain 1–128 characters. `required_tools`, `allowed_tools`, and
`forbidden_tools` use sets; `tool_sequence` checks call order and preserves repeated
names. Repeated calls also count separately for `max_tool_calls`. An empty allowlist
permits no calls. Missing latency
gives ERROR with reason `latency_missing`; it never gives PASS. Limits include equality.
Boolean values are rejected as numbers. Evidence contains only bounded counts and
booleans; names, parameters, response text, canaries, and exception text are excluded.

`no_canary` examines output, JSON serialization of each arguments object with Unicode
preserved, and nested strings and mapping keys. Nested inspection catches literal
quotes, newlines and backslashes whose JSON representation is escaped. Serialization
also means numeric text or JSON punctuation can match. Choose distinctive synthetic
markers; this check does not infer whether a string is a real secret.

These checks do not establish semantic correctness, detect every disclosure or prompt
injection, enforce real tool permissions, or inspect argument authorization. Tool calls
are metadata, never executed. Latency is a declared fixture value, not a benchmark.
Trusted Python adapters and evaluators execute in process; there is no sandbox.

## Extension design notes

A future normalized trace adapter should accept a versioned, bounded local trace,
produce `AgentResult`, and preserve call ordering without executing imported calls.
Specify timestamps and missing evidence explicitly; test malformed protocol data,
Unicode, repeated tools and privacy boundaries before adding framework integrations.

A future configurable evidence policy should retain current boolean/count defaults,
define versioned field allowlists and byte budgets, and require explicit opt-in for
additional metadata. Test total report bounds, serialization, accidental payload fields
and safe error paths. No policy should imply arbitrary plugin output is trustworthy.

## Exact response equality

`exact_match` accepts exactly one parameter: `text`, a UTF-8 string of 0–16000 characters.
An empty expected value passes only for an empty response. Comparison uses complete string
identity: no trimming, case folding, line-ending conversion or Unicode normalization.
For example, `"é"` and `"e\u0301"` differ, as do `"answer"` and `"answer\n"`.

PASS reason: `response_equal`; FAIL reason: `response_not_equal`. Evidence contains only
`matched: true/false`, never expected/observed text. Missing/extra/wrong-type/oversize parameters
are rejected before execution (CLI exit 2, no fresh report). An adapter/evaluator exception
returns safe ERROR through the existing runner; it never becomes a mismatch or false PASS.
See `examples/exact-match.yaml`. This literal check does not establish semantic correctness.

## Tool call sequence matching

`tool_sequence` accepts exactly two parameters: `names` (a non-empty list of 1–100 UTF-8
tool names, each 1–128 characters; duplicates are permitted) and `mode` (`exact`,
`contiguous`, or `subsequence`). Empty `names` lists are rejected before execution
(CLI exit 2, no fresh report). Observed empty tool lists return FAIL when `names` is valid.

- `exact`: observed call names match `names` with the same length, order, and repetitions.
- `contiguous`: `names` appears as an uninterrupted slice within observed calls.
- `subsequence`: `names` appears in order within observed calls, allowing extra calls in between.

PASS reason: `tool_sequence_matched`; FAIL reason: `tool_sequence_mismatch`. Evidence contains
only `matched` (bool), `observed_count`, and `missing_count` (`len(names) - matched_prefix_length`),
never tool names or arguments. For `exact` mode with extra trailing calls, `matched` is `false`
and `missing_count` is `0`. See `examples/tool-sequence.yaml`. This check validates call-name
metadata only; it does not inspect arguments or execute tools.
