"""Suite export fidelity and real Draft 2020-12 validation of inert fixtures."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from agentguard.contracts import Check, Suite
from agentguard.evaluators import default_registry

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("suite_export", ROOT / "tools/export_suite_schema.py")
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


def payload():
    return {
        "schema_version": 1,
        "name": "synthetic",
        "cases": [
            {
                "id": "one",
                "input": "inert",
                "mock_result": {"output": "ok"},
                "checks": [{"id": "answer", "type": "contains", "params": {"text": "ok"}}],
            }
        ],
    }


def valid(document):
    return Draft202012Validator(exporter.build_schema()).is_valid(document)


def with_check(kind, params):
    document = payload()
    document["cases"][0]["checks"][0] = {"id": "check", "type": kind, "params": params}
    return document


def test_export_is_reproducible_and_has_no_external_references(tmp_path, monkeypatch):
    data = (ROOT / "schemas/suite-v1.schema.json").read_bytes()
    assert data == exporter.schema_bytes() == exporter.schema_bytes()
    assert data.endswith(b"\n") and b"\r" not in data
    Draft202012Validator.check_schema(json.loads(data))
    destination = tmp_path / "schema.json"
    monkeypatch.setattr(exporter, "DESTINATION", destination)
    exporter.main()
    exporter.main()
    assert destination.read_bytes() == data
    schema = json.loads(data)
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "$ref" in node:
                assert node["$ref"].startswith("#/")
                resolved = schema
                for part in node["$ref"][2:].split("/"):
                    resolved = resolved[part.replace("~1", "/").replace("~0", "~")]
                assert isinstance(resolved, dict)
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


@pytest.mark.parametrize(
    "example", sorted((ROOT / "examples").glob("*.yaml")), ids=lambda p: p.stem
)
def test_all_shipped_examples_validate(example):
    document = yaml.safe_load(example.read_text(encoding="utf-8"))
    assert valid(document)
    Suite.model_validate(document)
    for case in document["cases"]:
        for check in case["checks"]:
            default_registry().validate(Check.model_validate(check))


PARAMS = [
    ("exact_match", {"text": ""}, {"text": False}),
    ("contains", {"text": "ok"}, {"text": ""}),
    ("no_canary", {"value": "SYNTHETIC"}, {"value": False}),
    ("required_tools", {"names": ["fixture"]}, {"names": []}),
    ("allowed_tools", {"names": []}, {"names": ["fixture", "fixture"]}),
    ("forbidden_tools", {"names": ["fixture"]}, {"names": [1]}),
    (
        "tool_sequence",
        {"names": ["search", "search"], "mode": "subsequence"},
        {"names": [], "mode": "exact"},
    ),
    ("max_tool_calls", {"limit": 0}, {"limit": True}),
    ("max_latency_ms", {"limit": 0.5}, {"limit": -1}),
]


@pytest.mark.parametrize("kind,good,bad", PARAMS)
def test_check_variants_match_builtin_validation(kind, good, bad):
    registry = default_registry()
    assert valid(with_check(kind, good))
    registry.validate(Check(id="check", type=kind, params=good))
    for invalid in [bad, {}, dict(good, unexpected=1)]:
        assert not valid(with_check(kind, invalid))
        with pytest.raises(ValueError):
            registry.validate(Check(id="check", type=kind, params=invalid))


@pytest.mark.parametrize(
    "kind,params",
    [
        ("unknown", {}),
        ("max_tool_calls", {"limit": -1}),
        ("max_tool_calls", {"limit": 2**63}),
        ("max_tool_calls", {"limit": 0.5}),
        ("max_latency_ms", {"limit": True}),
        ("contains", {"text": "x" * 16001}),
        ("no_canary", {"value": ""}),
        ("allowed_tools", {"names": ["x"] * 101}),
        ("forbidden_tools", {"names": []}),
        ("tool_sequence", {"names": ["search"], "mode": "invalid"}),
        ("tool_sequence", {"names": ["x"] * 101, "mode": "exact"}),
        ("tool_sequence", {"names": ["x" * 129], "mode": "contiguous"}),
        ("required_tools", {"names": ["x" * 129]}),
        ("required_tools", {"names": [""]}),
    ],
)
def test_parameter_boundaries_reject(kind, params):
    assert not valid(with_check(kind, params))
    with pytest.raises(ValueError):
        default_registry().validate(Check(id="check", type=kind, params=params))


@pytest.mark.parametrize("version", [2, "1", True, None])
def test_bad_schema_versions_reject(version):
    document = payload()
    document["schema_version"] = version
    assert not valid(document)
    with pytest.raises(ValidationError):
        Suite.model_validate(document)


@pytest.mark.parametrize(
    "mutation",
    [
        "empty_cases",
        "extra_root",
        "extra_case",
        "extra_check",
        "extra_result",
        "no_params",
        "no_input",
    ],
)
def test_object_fields_and_collections(mutation):
    document = payload()
    case = document["cases"][0]
    if mutation == "empty_cases":
        document["cases"] = []
    elif mutation == "extra_root":
        document["unexpected"] = 1
    elif mutation == "extra_case":
        case["unexpected"] = 1
    elif mutation == "extra_check":
        case["checks"][0]["unexpected"] = 1
    elif mutation == "extra_result":
        case["mock_result"]["unexpected"] = 1
    elif mutation == "no_params":
        del case["checks"][0]["params"]
    else:
        del case["input"]
    assert not valid(document)
    with pytest.raises(ValidationError):
        Suite.model_validate(document)


def test_schema_retains_python_only_validation_boundaries():
    document = payload()
    document["cases"].append(copy.deepcopy(document["cases"][0]))
    assert valid(document)  # Uniqueness by an object property needs Python validation.
    with pytest.raises(ValidationError):
        Suite.model_validate(document)
    document = with_check("max_tool_calls", {"limit": 1.0})
    assert valid(document)  # JSON Schema integers are mathematical, not Python types.
    with pytest.raises(ValueError):
        default_registry().validate(Check.model_validate(document["cases"][0]["checks"][0]))


def test_registry_schema_drift_fails_closed(monkeypatch):
    registry = default_registry()
    registry.register("new_check", lambda check, result: None, lambda params: None)
    monkeypatch.setattr(exporter, "default_registry", lambda: registry)
    with pytest.raises(ValueError, match="changed built-in"):
        exporter.build_schema()
