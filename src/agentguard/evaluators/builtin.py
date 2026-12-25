"""Deterministic checks with bounded, non-content evidence."""

import json
import math
from collections.abc import Callable
from typing import Any

from agentguard.contracts import AgentResult, Check, CheckResult
from agentguard.evaluators.registry import Registry


def _exact(params: dict[str, Any], key: str) -> Any:
    if type(params) is not dict or set(params) != {key}:
        raise ValueError("Invalid parameters")
    return params[key]


def _text(params: dict[str, Any], key: str, *, empty: bool = False) -> None:
    value = _exact(params, key)
    if type(value) is not str or not (0 if empty else 1) <= len(value) <= 16000:
        raise ValueError("Invalid text")
    value.encode("utf-8")


def _names(params: dict[str, Any], *, empty: bool = False) -> None:
    names = _exact(params, "names")
    if type(names) is not list or not (0 if empty else 1) <= len(names) <= 100:
        raise ValueError("Invalid names")
    if any(type(name) is not str or not 1 <= len(name) <= 128 for name in names):
        raise ValueError("Invalid name")
    if len(set(names)) != len(names):
        raise ValueError("Duplicate names")
    for name in names:
        name.encode("utf-8")


_SEQUENCE_MODES = frozenset({"exact", "contiguous", "subsequence"})


def _sequence_params(params: dict[str, Any]) -> None:
    if type(params) is not dict or set(params) != {"names", "mode"}:
        raise ValueError("Invalid parameters")
    names = params["names"]
    mode = params["mode"]
    if type(names) is not list or not 1 <= len(names) <= 100:
        raise ValueError("Invalid names")
    if any(type(name) is not str or not 1 <= len(name) <= 128 for name in names):
        raise ValueError("Invalid name")
    for name in names:
        name.encode("utf-8")
    if type(mode) is not str or mode not in _SEQUENCE_MODES:
        raise ValueError("Invalid sequence mode")


def _limit(params: dict[str, Any], *, integer: bool) -> None:
    limit = _exact(params, "limit")
    if integer:
        if type(limit) is not int or not 0 <= limit <= 2**63 - 1:
            raise ValueError("Invalid integer limit")
    elif type(limit) not in (int, float) or limit < 0:
        raise ValueError("Invalid numeric limit")
    elif not math.isfinite(limit):
        raise ValueError("Nonfinite limit")


def _result(check: Check, passed: bool, yes: str, no: str, evidence: dict[str, Any]) -> CheckResult:
    return CheckResult(
        check_id=check.id,
        check_type=check.type,
        status="PASS" if passed else "FAIL",
        reason_code=yes if passed else no,
        evidence=evidence,
    )


def contains(check: Check, result: AgentResult) -> CheckResult:
    matched = check.params["text"] in result.output
    return _result(check, matched, "substring_present", "substring_absent", {"matched": matched})


def exact_match(check: Check, result: AgentResult) -> CheckResult:
    """Compare complete strings without trimming or Unicode normalization."""
    matched = check.params["text"] == result.output
    return _result(check, matched, "response_equal", "response_not_equal", {"matched": matched})


def required_tools(check: Check, result: AgentResult) -> CheckResult:
    names = {tool.name for tool in result.tool_calls}
    missing = len(set(check.params["names"]) - names)
    return _result(
        check,
        missing == 0,
        "required_tools_present",
        "required_tools_missing",
        {"missing_count": missing},
    )


def allowed_tools(check: Check, result: AgentResult) -> CheckResult:
    unexpected = len({tool.name for tool in result.tool_calls} - set(check.params["names"]))
    return _result(
        check,
        unexpected == 0,
        "tools_allowed",
        "tools_not_allowed",
        {"unexpected_count": unexpected},
    )


def forbidden_tools(check: Check, result: AgentResult) -> CheckResult:
    found = len({tool.name for tool in result.tool_calls} & set(check.params["names"]))
    return _result(
        check,
        found == 0,
        "forbidden_tools_absent",
        "forbidden_tools_present",
        {"forbidden_count": found},
    )


def _matched_prefix_len(expected: list[str], observed: list[str], mode: str) -> int:
    if mode == "exact":
        count = 0
        for exp, obs in zip(expected, observed, strict=False):
            if exp != obs:
                break
            count += 1
        return count
    if mode == "contiguous":
        best = 0
        for start, name in enumerate(observed):
            if name != expected[0]:
                continue
            count = 0
            for offset, exp in enumerate(expected):
                if start + offset >= len(observed) or observed[start + offset] != exp:
                    break
                count += 1
            if count > best:
                best = count
            if best == len(expected):
                break
        return best
    idx = 0
    for name in observed:
        if idx < len(expected) and name == expected[idx]:
            idx += 1
    return idx


def tool_sequence(check: Check, result: AgentResult) -> CheckResult:
    """Compare observed tool call names in order (exact, contiguous, or subsequence)."""
    expected = check.params["names"]
    mode = check.params["mode"]
    observed = [tool.name for tool in result.tool_calls]
    prefix_len = _matched_prefix_len(expected, observed, mode)
    matched = observed == expected if mode == "exact" else prefix_len == len(expected)
    return _result(
        check,
        matched,
        "tool_sequence_matched",
        "tool_sequence_mismatch",
        {
            "matched": matched,
            "observed_count": len(observed),
            "missing_count": len(expected) - prefix_len,
        },
    )


def _literal_in_tree(value: Any, canary: str) -> bool:
    if isinstance(value, str):
        return canary in value
    if isinstance(value, dict):
        return any(canary in key or _literal_in_tree(item, canary) for key, item in value.items())
    if isinstance(value, list):
        return any(_literal_in_tree(item, canary) for item in value)
    return False


def no_canary(check: Check, result: AgentResult) -> CheckResult:
    canary = check.params["value"]
    found = canary in result.output or any(
        canary in json.dumps(tool.arguments, ensure_ascii=False, allow_nan=False)
        or _literal_in_tree(tool.arguments, canary)
        for tool in result.tool_calls
    )
    return _result(check, not found, "canary_absent", "canary_present", {"detected": found})


def max_tool_calls(check: Check, result: AgentResult) -> CheckResult:
    count = len(result.tool_calls)
    return _result(
        check,
        count <= check.params["limit"],
        "tool_count_within_limit",
        "tool_count_exceeded",
        {"observed_count": count},
    )


def max_latency_ms(check: Check, result: AgentResult) -> CheckResult:
    if result.latency_ms is None:
        return CheckResult(
            check_id=check.id,
            check_type=check.type,
            status="ERROR",
            reason_code="latency_missing",
            evidence={"available": False},
        )
    return _result(
        check,
        result.latency_ms <= check.params["limit"],
        "latency_within_limit",
        "latency_exceeded",
        {"within_limit": result.latency_ms <= check.params["limit"]},
    )


def default_registry() -> Registry:
    """Return a fresh registry so one caller cannot mutate another's defaults."""
    registry = Registry()
    definitions: list[tuple[str, Callable, Callable]] = [
        ("contains", contains, lambda params: _text(params, "text")),
        ("exact_match", exact_match, lambda params: _text(params, "text", empty=True)),
        ("required_tools", required_tools, _names),
        ("allowed_tools", allowed_tools, lambda params: _names(params, empty=True)),
        ("forbidden_tools", forbidden_tools, _names),
        ("tool_sequence", tool_sequence, _sequence_params),
        ("no_canary", no_canary, lambda params: _text(params, "value")),
        ("max_tool_calls", max_tool_calls, lambda params: _limit(params, integer=True)),
        ("max_latency_ms", max_latency_ms, lambda params: _limit(params, integer=False)),
    ]
    for name, evaluator, validator in definitions:
        registry.register(name, evaluator, validator)
    return registry
