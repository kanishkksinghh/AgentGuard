"""Offline replay, explicit missing evidence and redacted report integration."""

import builtins
import json
import socket
import subprocess
from pathlib import Path

from agentguard import Case, Check, Suite, TraceAdapter, load_trace, run_suite
from agentguard.reporting import write_json_report

ROOT = Path(__file__).resolve().parents[2]


def test_pass_fail_error_and_no_execution(monkeypatch, tmp_path, capsys):
    path = tmp_path / "local.json"
    marker = "SYNTHETIC_PRIVATE_MARKER"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "case_id": "pass",
                "result": {
                    "output": marker,
                    "tool_calls": [{"name": "execute_fixture", "arguments": {"text": marker}}],
                },
            }
        ),
        encoding="utf-8",
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Execution is forbidden")

    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.startswith(("langchain", "langsmith")):
            forbidden()
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(socket, "socket", forbidden)
        guard.setattr(socket, "create_connection", forbidden)
        guard.setattr(subprocess, "Popen", forbidden)
        guard.setattr(builtins, "__import__", guarded_import)
        trace = load_trace(path)
        traces = []
        cases = []
        for case_id, check in [
            ("pass", Check(id="check", type="contains", params={"text": marker})),
            ("fail", Check(id="check", type="contains", params={"text": "absent"})),
            ("error", Check(id="check", type="max_latency_ms", params={"limit": 20})),
            ("missing", Check(id="check", type="contains", params={"text": marker})),
        ]:
            cases.append(Case(id=case_id, input="inert", mock_result=trace.result, checks=[check]))
            if case_id != "missing":
                traces.append(trace.model_copy(update={"case_id": case_id}, deep=True))
        report = run_suite(
            Suite(schema_version=1, name="replay", cases=cases), adapter=TraceAdapter(traces)
        )
    assert [case.status for case in report.cases] == ["PASS", "FAIL", "ERROR", "ERROR"]
    assert report.counts == {"pass": 1, "fail": 1, "error": 2, "total": 4}
    assert report.cases[3].checks[0].reason_code == "adapter_error"
    target = tmp_path / "redacted.json"
    write_json_report(report, target)
    text = target.read_text(encoding="utf-8")
    for secret in (marker, "execute_fixture", "inert", str(path)):
        assert secret not in text
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
    repeated = run_suite(
        Suite(schema_version=1, name="replay", cases=cases), adapter=TraceAdapter(traces)
    )
    assert report.model_dump(exclude={"elapsed_ms"}) == repeated.model_dump(exclude={"elapsed_ms"})
