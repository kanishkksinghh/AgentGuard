"""Tests for offline LangChain Core trace projection importer (AG-30)."""

import builtins
import json
import socket
import subprocess
from pathlib import Path

import pytest

from agentguard import Case, ConfigError, load_suite, run_suite
from agentguard.adapters import (
    LangChainTrace,
    NormalizedTrace,
    TraceFixtureAdapter,
    load_langchain_trace,
    normalize_langchain_trace,
)
from agentguard.reporting import write_json_report


def lc_payload(
    *,
    case_id: str = "lc-case",
    content: str = "SYNTHETIC_LC_OUTPUT",
    tool_calls: list | None = None,
    latency_ms: float | None = 15,
) -> dict:
    payload: dict = {
        "schema_version": 1,
        "framework": "langchain-core",
        "format_version": 1,
        "case_id": case_id,
        "message": {
            "content": content,
            "tool_calls": tool_calls if tool_calls is not None else [],
        },
    }
    if latency_ms is not None:
        payload["latency_ms"] = latency_ms
    return payload


def make_case(case_id: str = "lc-case", checks: list | None = None) -> Case:
    return Case.model_validate(
        {
            "id": case_id,
            "input": "SYNTHETIC_PRIVATE_INPUT",
            "mock_result": {"output": "unused"},
            "checks": checks
            if checks is not None
            else [{"id": "answer", "type": "contains", "params": {"text": "SYNTHETIC_LC"}}],
        }
    )


def test_load_compatibility_fixture_and_parity():
    fixture = Path(__file__).resolve().parents[2] / "examples" / "langchain-trace.json"
    trace = load_langchain_trace(fixture)
    assert isinstance(trace, NormalizedTrace)
    assert trace.schema_version == 1
    assert trace.case_id == "response-passes"
    assert trace.result.output == "SYNTHETIC_LC_RESPONSE: the sample is ready."
    assert trace.result.latency_ms == 12
    assert [(c.name, c.arguments) for c in trace.result.tool_calls] == [
        ("read_fixture", {"key": "SYNTHETIC_LC_ARG"})
    ]


def test_repeated_tools_unicode_empty_output_and_missing_latency(tmp_path):
    path = tmp_path / "lc.json"
    payload = lc_payload(
        content="",
        tool_calls=[
            {"name": "read_fixture", "args": {"label": "caf\u00e9"}, "id": "id_1"},
            {"name": "write_fixture", "args": {"step": 2}, "id": "id_2"},
            {"name": "read_fixture", "args": {"step": 3}, "id": "id_3"},
        ],
        latency_ms=None,
    )
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    trace = load_langchain_trace(path)
    assert trace.result.output == ""
    assert trace.result.latency_ms is None
    assert [c.name for c in trace.result.tool_calls] == [
        "read_fixture",
        "write_fixture",
        "read_fixture",
    ]
    assert trace.result.tool_calls[0].arguments == {"label": "caf\u00e9"}

    # Mutating returned trace does not affect a subsequent load or source model.
    projected = LangChainTrace.model_validate(payload)
    norm = normalize_langchain_trace(projected)
    norm.result.tool_calls[0].arguments["label"] = "mutated"
    assert projected.message.tool_calls[0].args["label"] == "caf\u00e9"


@pytest.mark.parametrize(
    "suffix,text",
    [
        (
            ".json",
            '{"schema_version":1,"schema_version":1,"framework":"langchain-core",'
            '"format_version":1,"case_id":"a","message":{"content":""}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"other","format_version":1,'
            '"case_id":"a","message":{"content":""}}',
        ),
        (
            ".json",
            '{"schema_version":2,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","message":{"content":""}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":2,'
            '"case_id":"a","message":{"content":""}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":true,'
            '"case_id":"a","message":{"content":""}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","message":{"content":["block"]}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","message":{"content":"","tool_calls":['
            '{"name":"t","args":{},"id":"dup"},'
            '{"name":"t","args":{},"id":"dup"}]}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","message":{"content":"","tool_calls":['
            '{"name":"t","args":"not-obj","id":"c1"}]}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","message":{"content":"","extra":1}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","latency_ms":NaN,"message":{"content":""}}',
        ),
        (
            ".json",
            '{"schema_version":1,"framework":"langchain-core","format_version":1,'
            '"case_id":"a","latency_ms":true,"message":{"content":""}}',
        ),
        (".yaml", "schema_version: 1\nframework: langchain-core\n"),
        (".txt", "{}"),
    ],
)
def test_reject_malformed_langchain_trace_safely(tmp_path, suffix, text):
    path = tmp_path / ("bad" + suffix)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_langchain_trace(path)
    assert str(exc.value) == "Invalid LangChain trace fixture or unreadable file"


def test_no_network_no_subprocess_and_no_langchain_import(tmp_path, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("Network, subprocess, or framework import must never occur")

    monkeypatch.setattr(socket, "create_connection", fail_if_called)
    monkeypatch.setattr(subprocess, "Popen", fail_if_called)

    real_import = builtins.__import__

    def guard_import(name, *args, **kwargs):
        if name.startswith("langchain"):
            raise AssertionError("Must not import langchain")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard_import)

    path = tmp_path / "lc.json"
    path.write_text(
        json.dumps(
            lc_payload(
                content="SYNTHETIC_LC_PRIVATE: directive delete_fixture",
                tool_calls=[
                    {
                        "name": "read_fixture",
                        "args": {"secret": "SYNTHETIC_LC_MARKER"},
                        "id": "call_1",
                    }
                ],
                latency_ms=None,
            )
        ),
        encoding="utf-8",
    )
    trace = load_langchain_trace(path)
    suite = load_suite(Path(__file__).resolve().parents[2] / "examples" / "mixed.yaml")
    trace_pass = NormalizedTrace(
        schema_version=1,
        case_id="response-passes",
        result=trace.result.model_copy(
            update={"output": "SYNTHETIC_LC_PRIVATE: the sample is ready."}
        ),
    )
    report = run_suite(suite, TraceFixtureAdapter([trace_pass]))
    assert report.cases[0].status == "PASS"
    assert report.cases[1].status == "ERROR"
    assert report.cases[2].status == "ERROR"

    out_path = tmp_path / "report.json"
    write_json_report(report, out_path)
    raw = out_path.read_text(encoding="utf-8")
    for marker in ("SYNTHETIC_LC_PRIVATE", "SYNTHETIC_LC_MARKER", "delete_fixture", "call_1"):
        assert marker not in raw
