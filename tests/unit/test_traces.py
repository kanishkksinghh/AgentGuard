"""Versioned synthetic trace compatibility and rejection boundaries."""

import copy
import json
from pathlib import Path

import pytest

from agentguard import ConfigError, Trace, TraceAdapter, load_suite, load_trace
from agentguard.contracts import MAX_BYTES

ROOT = Path(__file__).resolve().parents[2]


def payload():
    return {
        "schema_version": 1,
        "case_id": "answer-and-tool",
        "result": {
            "output": "Synthetic café 晴れ",
            "tool_calls": [{"name": "inert_fixture", "arguments": {"nested": ["🌍", 1]}}],
        },
    }


def read(tmp_path, value):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return load_trace(path)


@pytest.mark.parametrize("name", ["passing", "failing", "error"])
def test_versioned_compatibility_fixtures(name):
    trace = load_trace(ROOT / "examples" / "traces" / f"{name}.json")
    assert trace.schema_version == 1
    assert trace.case_id == "answer-and-tool"
    assert (trace.result.latency_ms is None) == (name == "error")


def test_unicode_order_and_copies(tmp_path):
    value = payload()
    value["result"]["tool_calls"] *= 2
    trace = read(tmp_path, value)
    adapter = TraceAdapter([trace])
    trace.result.output = "changed"
    trace.result.tool_calls[0].arguments.clear()
    case = load_suite(ROOT / "examples/passing.yaml").cases[0]
    first = adapter.run(case)
    assert first.output == value["result"]["output"]
    assert [call.name for call in first.tool_calls] == ["inert_fixture", "inert_fixture"]
    first.tool_calls[0].arguments.clear()
    assert adapter.run(case).tool_calls[0].arguments == {"nested": ["🌍", 1]}


@pytest.mark.parametrize("version", [True, False, 0, 2, 1.0, "1", None])
def test_version_restrictions(tmp_path, version):
    value = payload()
    value["schema_version"] = version
    with pytest.raises(ConfigError):
        read(tmp_path, value)


@pytest.mark.parametrize("field", ["schema_version", "case_id", "result"])
def test_required_fields(tmp_path, field):
    value = payload()
    del value[field]
    with pytest.raises(ConfigError):
        read(tmp_path, value)


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"output": None},
        {"output": 5},
        {"output": "x" * 16001},
        {"output": "", "extra": "unsupported"},
        {"output": "", "latency_ms": True},
        {"output": "", "latency_ms": "1"},
        {"output": "", "latency_ms": -1},
        {"output": "", "latency_ms": float("inf")},
        {"output": "", "tool_calls": [{"name": "x", "arguments": "{}"}]},
        {"output": "", "tool_calls": [{"name": ""}]},
        {"output": "", "tool_calls": [{"name": "x", "extra": 1}]},
        {"output": "", "tool_calls": [{"name": "x"}] * 101},
    ],
)
def test_invalid_results(tmp_path, result):
    value = payload()
    value["result"] = result
    with pytest.raises(ConfigError):
        read(tmp_path, value)


@pytest.mark.parametrize("case_id", ["", "x" * 81, "private/path", 42])
def test_invalid_identity(tmp_path, case_id):
    value = payload()
    value["case_id"] = case_id
    with pytest.raises(ConfigError):
        read(tmp_path, value)


@pytest.mark.parametrize(
    "data",
    [
        b'{"schema_version":1,"schema_version":1}',
        b'{"schema_version":1,"case_id":"a","result":{"output":"","output":""}}',
        b'{"private":NaN}',
        b'{"private":1e999}',
        b'{"private":',
        b"\xff",
        b"[]",
        b"null",
        b'{"private":"\\ud800"}',
        b"[" * 1100 + b"]" * 1100,
        b" " * (MAX_BYTES + 1),
    ],
)
def test_bad_bytes_have_safe_errors(tmp_path, data):
    path = tmp_path / "PRIVATE_PATH_MARKER.json"
    path.write_bytes(data)
    with pytest.raises(ConfigError) as error:
        load_trace(path)
    assert str(error.value) == "Invalid trace configuration or unreadable file"
    assert error.value.__suppress_context__


def test_bounds_and_extra_fields(tmp_path):
    value = payload()
    value["extra"] = "unsupported"
    with pytest.raises(ConfigError):
        read(tmp_path, value)
    value = payload()
    nested = "leaf"
    for _ in range(17):
        nested = [nested]
    value["result"]["tool_calls"][0]["arguments"] = {"deep": nested}
    with pytest.raises(ConfigError):
        read(tmp_path, value)
    value = {"schema_version": 1, "case_id": "a", "result": {"output": "x" * 16000}}
    trace = read(tmp_path, value)
    assert len(trace.result.output) == 16000
    assert read(tmp_path, {**value, "result": {"output": ""}}).result.output == ""
    data = json.dumps(value).encode()
    path = tmp_path / "boundary.json"
    path.write_bytes(data + b" " * (MAX_BYTES - len(data)))
    assert load_trace(path) == trace


def test_missing_file_or_wrong_format(tmp_path):
    for name in ("missing.json", "unsupported.yaml"):
        with pytest.raises(ConfigError):
            load_trace(tmp_path / name)


def test_collection_and_mutation_validation():
    trace = Trace.model_validate(payload())
    for records in ([], [trace, trace], [trace] * 101, [payload()], (trace,)):
        with pytest.raises(ConfigError, match="^Invalid trace collection$"):
            TraceAdapter(records)
    invalid = copy.deepcopy(trace)
    invalid.result.output = None
    with pytest.raises(ConfigError):
        TraceAdapter([invalid])


def test_missing_case_never_falls_back_to_mock():
    trace = Trace.model_validate(payload())
    trace.case_id = "different"
    case = load_suite(ROOT / "examples/passing.yaml").cases[0]
    with pytest.raises(ConfigError, match="^Missing or invalid trace result$"):
        TraceAdapter([trace]).run(case)
