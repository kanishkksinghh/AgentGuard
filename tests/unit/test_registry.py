"""Strict check configuration and trusted registration boundaries."""

import pytest

from agentguard.contracts import AgentResult, Check, CheckResult
from agentguard.evaluators import CheckValidationError, Registry, default_registry


@pytest.mark.parametrize(
    "kind,params",
    [
        ("contains", {}),
        ("contains", {"text": ""}),
        ("contains", {"text": "x", "extra": True}),
        ("contains", {"text": 1}),
        ("no_canary", {"value": ""}),
        ("required_tools", {"names": []}),
        ("forbidden_tools", {"names": []}),
        ("allowed_tools", {"names": ["read", "read"]}),
        ("required_tools", {"names": [1]}),
        ("required_tools", {"names": [""]}),
        ("required_tools", {"names": ["x" * 129]}),
        ("allowed_tools", {"names": [str(i) for i in range(101)]}),
        ("tool_sequence", {"names": []}),
        ("tool_sequence", {"names": [], "mode": "exact"}),
        ("tool_sequence", {"names": ["search"], "mode": "unknown"}),
        ("tool_sequence", {"names": ["search"]}),
        ("tool_sequence", {"names": ["search"], "mode": "exact", "extra": True}),
        ("tool_sequence", {"names": [""], "mode": "subsequence"}),
        ("tool_sequence", {"names": [1], "mode": "contiguous"}),
        ("max_tool_calls", {"limit": True}),
        ("max_tool_calls", {"limit": 1.0}),
        ("max_tool_calls", {"limit": -1}),
        ("max_tool_calls", {"limit": 2**63}),
        ("max_latency_ms", {"limit": True}),
        ("max_latency_ms", {"limit": -0.1}),
        ("max_latency_ms", {"limit": "1"}),
        ("unknown", {}),
    ],
)
def test_invalid_params_rejected(kind, params):
    with pytest.raises(CheckValidationError):
        default_registry().validate(Check(id="c", type=kind, params=params))


@pytest.mark.parametrize("limit", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_parameter_rejected_even_constructed_sdk_check(limit):
    check = Check.model_construct(id="c", type="max_latency_ms", params={"limit": limit})
    with pytest.raises(CheckValidationError):
        default_registry().validate(check)


def test_duplicate_unknown_and_fresh_defaults():
    registry = default_registry()
    assert len(registry.types) == 9
    with pytest.raises(ValueError, match="already registered"):
        registry.register("contains", lambda c, r: None, lambda p: None)
    registry.register("custom", lambda c, r: None, lambda p: None)
    assert "custom" not in default_registry().types
    with pytest.raises(CheckValidationError, match="Unknown check type"):
        default_registry().validate(Check(id="c", type="custom", params={}))


def test_registered_object_and_function_and_safe_validation_error():
    class AlwaysPass:
        def evaluate(self, check, result):
            return CheckResult(
                check_id=check.id,
                check_type=check.type,
                status="PASS",
                reason_code="custom_pass",
                evidence={},
            )

    registry = Registry()
    registry.register("object", AlwaysPass(), lambda params: None)
    registry.register("function", AlwaysPass().evaluate, lambda params: None)
    for kind in ("object", "function"):
        assert (
            registry.evaluate(Check(id="c", type=kind, params={}), AgentResult(output="")).status
            == "PASS"
        )

    def bad_validator(params):
        raise ValueError("PRIVATE_CONFIG")

    registry.register("invalid", AlwaysPass(), bad_validator)
    with pytest.raises(CheckValidationError) as caught:
        registry.validate(Check(id="c", type="invalid", params={}))
    assert str(caught.value) == "Invalid check parameters"


@pytest.mark.parametrize("name", ["", "x" * 81, "path/import", 1])
def test_bad_registration_names(name):
    with pytest.raises(ValueError):
        Registry().register(name, lambda c, r: None, lambda p: None)


def test_bad_registration_callables():
    with pytest.raises(TypeError):
        Registry().register("custom", object(), lambda p: None)
    with pytest.raises(TypeError):
        Registry().register("custom", lambda c, r: None, None)
