# Adding a trusted evaluator

Registration happens explicitly in trusted Python code. Suite files cannot import code. Evaluators consume normalized inert results and return `CheckResult`; parameter validators reject invalid configuration before the adapter runs. Preserve the contract and avoid network or tool execution.

```python
from agentguard import AgentResult, Check, CheckResult
from agentguard.evaluators import default_registry


def validate_empty(params: dict) -> None:
    if params != {}:
        raise ValueError("No parameters accepted")


def empty_response(check: Check, result: AgentResult) -> CheckResult:
    matched = result.output == ""
    return CheckResult(
        check_id=check.id,
        check_type=check.type,
        status="PASS" if matched else "FAIL",
        reason_code="response_empty" if matched else "response_nonempty",
        evidence={"matched": matched},
    )


registry = default_registry()
registry.register("empty_response", empty_response, validate_empty)
```

Use this registry with `run_suite(suite, adapter, registry)`. A class exposing `evaluate(check, result)` can also be registered. `registry.validate(check)` checks the type and params; `registry.evaluate(check, result)` validates and evaluates. Duplicate names and unknown types are rejected. `registry.types` lists registered types. Use a fresh registry to avoid modifying another caller's configuration.

Public reasons must be stable bounded codes, never exception text or content from a fixture. Evidence must not contain responses, prompts, tool arguments, canaries or arbitrary strings. The JSON writer only preserves approved numeric/boolean keys, such as `matched`, `count`, `limit` and `latency_ms`; do not assume custom evidence is exported. Future evidence-policy extensions require review.

Add independent tests for PASS, FAIL, invalid params, exact boundaries and exception handling. Assert the runner turns evaluator exceptions into ERROR and that reports contain no raw content. Run `python -m pytest -q` and Ruff checks before submitting. New builtin types require strict parameter bounds and documented semantics. Trusted extensions have process permissions; registration does not create a sandbox.

The built-in `exact_match` check illustrates full-string equality with strict parameters and content-free evidence; see [checks](checks.md#exact-response-equality). `tool_sequence` illustrates multi-parameter validation with repeated tool names; see [checks](checks.md#tool-call-sequence-matching).
