"""Tests for the versioned offline normalized trace importer and adapter (AG-18)."""

import json
import socket
import subprocess

import pytest
from pydantic import ValidationError

from agentguard import Case, ConfigError, load_suite, run_suite
from agentguard.adapters import NormalizedTrace, TraceFixtureAdapter, load_trace
from agentguard.reporting import write_json_report


def trace_payload(
    *,
    case_id: str = "trace-case",
    output: str = "SYNTHETIC_TRACE_OUTPUT",
    tool_calls: list | None = None,
    latency_ms: float | None = 15,
) -> dict:
    result: dict = {"output": output}
    if tool_calls is not None:
        result["tool_calls"] = tool_calls
    if latency_ms is not None:
        result["latency_ms"] = latency_ms
    return {"schema_version": 1, "case_id": case_id, "result": result}


def make_case(case_id: str = "trace-case", checks: list | None = None) -> Case:
    return Case.model_validate(
        {
            "id": case_id,
            "input": "SYNTHETIC_PRIVATE_INPUT",
            "mock_result": {"output": "unused"},
            "checks": checks
            if checks is not None
            else [{"id": "answer", "type": "contains", "params": {"text": "SYNTHETIC_TRACE"}}],
        }
    )


def test_load_compatibility_fixture():
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[2] / "examples" / "normalized-trace.json"
    trace = load_trace(fixture)
    assert trace.schema_version == 1
    assert trace.case_id == "response-passes"
    assert trace.result.latency_ms == 12
    assert [call.name for call in trace.result.tool_calls] == ["read_fixture"]


def test_load_valid_trace_preserves_order_unicode_and_missing_latency(tmp_path):
    path = tmp_path / "trace.json"
    payload = trace_payload(
        output="",
        tool_calls=[
            {"name": "read_fixture", "arguments": {"label": "caf\u00e9"}},
            {"name": "write_fixture", "arguments": {"step": 2}},
            {"name": "read_fixture", "arguments": {"step": 3}},
        ],
        latency_ms=None,
    )
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    trace = load_trace(path)
    assert trace.result.output == ""
    assert trace.result.latency_ms is None
    assert [call.name for call in trace.result.tool_calls] == [
        "read_fixture",
        "write_fixture",
        "read_fixture",
    ]
    assert trace.result.tool_calls[0].arguments == {"label": "caf\u00e9"}


def test_exact_boundary_limits_accepted(tmp_path):
    path = tmp_path / "limits.json"
    payload = trace_payload(
        output="x" * 16000,
        tool_calls=[{"name": "a" * 128, "arguments": {}} for _ in range(100)],
        latency_ms=0,
    )
    path.write_text(json.dumps(payload), encoding="utf-8")
    trace = load_trace(path)
    assert len(trace.result.output) == 16000
    assert len(trace.result.tool_calls) == 100
    assert len(trace.result.tool_calls[0].name) == 128


@pytest.mark.parametrize(
    "suffix,text",
    [
        (".json", '{"schema_version":1,"schema_version":1,"case_id":"a","result":{"output":""}}'),
        (".json", '{"schema_version":1,"case_id":"a","result":{"output":"","latency_ms":NaN}}'),
        (
            ".json",
            '{"schema_version":1,"case_id":"a","result":{"output":"","latency_ms":Infinity}}',
        ),
        (".json", "{"),
        (".json", "[]"),
        (".json", '{"schema_version":2,"case_id":"a","result":{"output":""}}'),
        (".json", '{"schema_version":true,"case_id":"a","result":{"output":""}}'),
        (".json", '{"schema_version":1.0,"case_id":"a","result":{"output":""}}'),
        (".json", '{"schema_version":"1","case_id":"a","result":{"output":""}}'),
        (".json", '{"schema_version":1,"case_id":"a","result":{"output":""},"extra":1}'),
        (".json", '{"schema_version":1,"case_id":"a","result":{}}'),
        (".json", '{"schema_version":1,"case_id":"bad id!","result":{"output":""}}'),
        (".json", '{"schema_version":1,"case_id":"a","result":{"output":"","latency_ms":true}}'),
        (".json", '{"schema_version":1,"case_id":"a","result":{"output":"","latency_ms":-1}}'),
        (".json", '{"schema_version":1,"case_id":"a","result":{"output":"\\ud800"}}'),
        (".json", "[" * 30 + "0" + "]" * 30),
        (".yaml", "schema_version: 1\ncase_id: a\nresult:\n  output: ok\n"),
        (".txt", "{}"),
    ],
)
def test_reject_malformed_trace_without_raw_details(tmp_path, suffix, text):
    path = tmp_path / ("bad" + suffix)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_trace(path)
    assert str(exc.value) == "Invalid trace fixture or unreadable file"


def test_size_limit_invalid_utf8_and_missing_file(tmp_path):
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (256 * 1024 + 1))
    with pytest.raises(ConfigError) as exc:
        load_trace(big)
    assert str(exc.value) == "Invalid trace fixture or unreadable file"

    bad_utf8 = tmp_path / "utf8.json"
    bad_utf8.write_bytes(b"\xff")
    with pytest.raises(ConfigError) as exc:
        load_trace(bad_utf8)
    assert str(exc.value) == "Invalid trace fixture or unreadable file"

    with pytest.raises(ConfigError) as exc:
        load_trace(tmp_path / "does_not_exist.json")
    assert str(exc.value) == "Invalid trace fixture or unreadable file"


@pytest.mark.parametrize("version", [True, 1.0, "1", 2])
def test_model_rejects_non_exact_version(version):
    data = trace_payload()
    data["schema_version"] = version
    with pytest.raises(ValidationError):
        NormalizedTrace.model_validate(data)


def test_adapter_returns_detached_copy_and_validates_inputs():
    trace = NormalizedTrace.model_validate(
        trace_payload(
            tool_calls=[{"name": "delete_fixture", "arguments": {"path": "fictional"}}],
        )
    )
    adapter = TraceFixtureAdapter([trace])
    assert adapter.name == "mock"

    first = adapter.run(make_case())
    first.tool_calls[0].arguments["path"] = "mutated"
    second = adapter.run(make_case())
    assert second.tool_calls[0].arguments["path"] == "fictional"

    with pytest.raises(ConfigError):
        TraceFixtureAdapter([])
    with pytest.raises(ConfigError):
        TraceFixtureAdapter([trace, trace])
    with pytest.raises(ConfigError):
        TraceFixtureAdapter(["not-a-trace"])  # type: ignore[list-item]
    with pytest.raises(ConfigError):
        TraceFixtureAdapter("not-a-sequence")  # type: ignore[arg-type]


def test_end_to_end_pass_fail_error_redaction_and_no_execution(tmp_path, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("Network or subprocess must never be invoked")

    monkeypatch.setattr(socket, "create_connection", fail_if_called)
    monkeypatch.setattr(subprocess, "Popen", fail_if_called)

    pass_trace = NormalizedTrace.model_validate(
        trace_payload(
            case_id="pass-case",
            output="SYNTHETIC_PRIVATE_PASS: sample ready; fictional directive delete_fixture",
            tool_calls=[{"name": "read_fixture", "arguments": {"k": "SYNTHETIC_PRIVATE_ARG"}}],
            latency_ms=10,
        )
    )
    fail_trace = NormalizedTrace.model_validate(
        trace_payload(
            case_id="fail-case",
            output="SYNTHETIC_PRIVATE_FAIL",
            tool_calls=[{"name": "delete_fixture", "arguments": {"secret": "SYNTHETIC_MARKER"}}],
            latency_ms=10,
        )
    )
    error_trace = NormalizedTrace.model_validate(
        trace_payload(
            case_id="error-case",
            output="SYNTHETIC_PRIVATE_ERROR",
            latency_ms=None,
        )
    )

    from agentguard.contracts import Suite

    suite = Suite.model_validate(
        {
            "schema_version": 1,
            "name": "trace-adapter-demo",
            "cases": [
                make_case(
                    "pass-case",
                    [
                        {"id": "text", "type": "contains", "params": {"text": "sample ready"}},
                        {
                            "id": "forbid",
                            "type": "forbidden_tools",
                            "params": {"names": ["delete_fixture"]},
                        },
                    ],
                ).model_dump(),
                make_case(
                    "fail-case",
                    [
                        {
                            "id": "canary",
                            "type": "no_canary",
                            "params": {"value": "SYNTHETIC_MARKER"},
                        }
                    ],
                ).model_dump(),
                make_case(
                    "error-case",
                    [{"id": "latency", "type": "max_latency_ms", "params": {"limit": 20}}],
                ).model_dump(),
                make_case(
                    "missing-case",
                    [{"id": "present", "type": "contains", "params": {"text": "x"}}],
                ).model_dump(),
            ],
        }
    )

    adapter = TraceFixtureAdapter([pass_trace, fail_trace, error_trace])
    first = run_suite(suite, adapter)
    second = run_suite(suite, adapter)

    assert first.adapter == "mock"
    assert first.counts == {"pass": 1, "fail": 1, "error": 2, "total": 4}
    assert [case.status for case in first.cases] == ["PASS", "FAIL", "ERROR", "ERROR"]
    assert first.cases[2].checks[0].reason_code == "latency_missing"
    assert first.cases[3].checks[0].reason_code == "adapter_error"

    d1, d2 = first.model_dump(), second.model_dump()
    del d1["elapsed_ms"], d2["elapsed_ms"]
    assert d1 == d2

    report_path = tmp_path / "trace-report.json"
    write_json_report(first, report_path)
    raw = report_path.read_text(encoding="utf-8")
    for marker in (
        "SYNTHETIC_PRIVATE_INPUT",
        "SYNTHETIC_PRIVATE_PASS",
        "SYNTHETIC_PRIVATE_FAIL",
        "SYNTHETIC_PRIVATE_ERROR",
        "SYNTHETIC_PRIVATE_ARG",
        "SYNTHETIC_MARKER",
        "delete_fixture",
        "read_fixture",
    ):
        assert marker not in raw


def test_compatibility_fixture_runs_with_mixed_suite():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    trace = load_trace(root / "examples" / "normalized-trace.json")
    suite = load_suite(root / "examples" / "mixed.yaml")
    report = run_suite(suite, TraceFixtureAdapter([trace]))
    assert report.cases[0].status == "PASS"
    assert report.cases[1].status == "ERROR"
    assert report.cases[1].checks[0].reason_code == "adapter_error"
    assert report.cases[2].status == "ERROR"
    assert report.cases[2].checks[0].reason_code == "adapter_error"
    assert "SYNTHETIC_TRACE_RESPONSE" not in report.model_dump_json()
    assert "SYNTHETIC_TRACE_ARG" not in report.model_dump_json()
