"""Tool sequence ordering, repetition, boundaries, preexecution rejection, and privacy."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agentguard import AgentResult, Check, Suite, ToolCall, load_suite, run_suite
from agentguard.evaluators import CheckValidationError, builtin, default_registry
from agentguard.loader import ConfigError
from agentguard.reporting import write_json_report


def calls(*names: str) -> list[ToolCall]:
    return [ToolCall(name=name, arguments={}) for name in names]


@pytest.mark.parametrize(
    "expected,mode,observed,matched,missing",
    [
        (["search", "fetch"], "exact", ["search", "fetch"], True, 0),
        (["search", "fetch"], "exact", ["fetch", "search"], False, 2),
        (["search", "fetch"], "exact", ["search", "fetch", "parse"], False, 0),
        (["search", "fetch"], "exact", ["search"], False, 1),
        (["search", "fetch"], "exact", [], False, 2),
        (["search", "search"], "exact", ["search", "search"], True, 0),
        (["search", "search"], "exact", ["search"], False, 1),
        (["fetch", "parse"], "contiguous", ["init", "fetch", "parse", "done"], True, 0),
        (["fetch", "parse"], "contiguous", ["fetch", "init", "parse"], False, 1),
        (["fetch", "parse"], "contiguous", ["parse", "fetch"], False, 1),
        (["a", "a"], "contiguous", ["a", "x", "a", "a"], True, 0),
        (["a", "a"], "contiguous", ["a", "x", "a"], False, 1),
        (["search", "fetch"], "contiguous", [], False, 2),
        (["search", "fetch"], "subsequence", ["init", "search", "mid", "fetch", "end"], True, 0),
        (["search", "fetch"], "subsequence", ["fetch", "search"], False, 1),
        (["search", "search"], "subsequence", ["search", "mid", "search"], True, 0),
        (["search", "search"], "subsequence", ["search"], False, 1),
        (["search", "fetch"], "subsequence", [], False, 2),
        (["x"] * 100, "exact", ["x"] * 100, True, 0),
    ],
)
def test_tool_sequence_modes(expected, mode, observed, matched, missing):
    check = Check(id="seq", type="tool_sequence", params={"names": expected, "mode": mode})
    result = default_registry().evaluate(
        check, AgentResult(output="ok", tool_calls=calls(*observed))
    )
    assert result.status == ("PASS" if matched else "FAIL")
    assert result.reason_code == ("tool_sequence_matched" if matched else "tool_sequence_mismatch")
    assert result.evidence == {
        "matched": matched,
        "observed_count": len(observed),
        "missing_count": missing,
    }


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"names": ["search"]},
        {"mode": "exact"},
        {"names": [], "mode": "exact"},
        {"names": [], "mode": "contiguous"},
        {"names": [], "mode": "subsequence"},
        {"names": ["search"], "mode": "ordered"},
        {"names": ["search"], "mode": None},
        {"names": ["search"], "mode": True},
        {"names": ["search"], "mode": "exact", "extra": 1},
        {"names": [""], "mode": "exact"},
        {"names": ["x" * 129], "mode": "exact"},
        {"names": ["x"] * 101, "mode": "exact"},
        {"names": [1], "mode": "exact"},
        {"names": "search", "mode": "exact"},
    ],
)
def test_invalid_parameters(params):
    with pytest.raises(CheckValidationError):
        default_registry().validate(
            Check.model_construct(id="seq", type="tool_sequence", params=params)
        )


def make_suite(expected=None, mode="exact", observed=None):
    return Suite.model_validate(
        {
            "schema_version": 1,
            "name": "sequence-tests",
            "cases": [
                {
                    "id": "one",
                    "input": "SYNTHETIC_INPUT",
                    "mock_result": {
                        "output": "SYNTHETIC_OUTPUT",
                        "tool_calls": [
                            {"name": name, "arguments": {"secret": "SYNTHETIC_ARG"}}
                            for name in (
                                ["SYNTHETIC_TOOL_A", "SYNTHETIC_TOOL_B"]
                                if observed is None
                                else observed
                            )
                        ],
                    },
                    "checks": [
                        {
                            "id": "seq",
                            "type": "tool_sequence",
                            "params": {
                                "names": (
                                    ["SYNTHETIC_TOOL_A", "SYNTHETIC_TOOL_B"]
                                    if expected is None
                                    else expected
                                ),
                                "mode": mode,
                            },
                        }
                    ],
                }
            ],
        }
    )


def test_invalid_parameters_prevent_adapter_execution():
    document = make_suite()
    document.cases[0].checks[0].params = {"names": [], "mode": "exact"}

    class Spy:
        name = "mock"
        calls = 0

        def run(self, case):
            self.calls += 1
            return AgentResult(output="")

    adapter = Spy()
    with pytest.raises(ConfigError):
        run_suite(document, adapter)
    assert adapter.calls == 0


def test_evaluator_exception_is_safe_error(monkeypatch):
    def broken(check, result):
        raise RuntimeError("SYNTHETIC_EXCEPTION")

    monkeypatch.setattr(builtin, "tool_sequence", broken)
    report = run_suite(make_suite(), registry=default_registry())
    check = report.cases[0].checks[0]
    assert check.status == "ERROR" and check.reason_code == "evaluator_error"
    assert report.counts == {"pass": 0, "fail": 0, "error": 1, "total": 1}
    assert "SYNTHETIC_EXCEPTION" not in report.model_dump_json()


@pytest.mark.parametrize("matched", [True, False])
def test_report_excludes_tool_names_and_arguments(tmp_path, matched):
    observed = ["SYNTHETIC_TOOL_A", "SYNTHETIC_TOOL_B"] if matched else ["SYNTHETIC_TOOL_B"]
    report = run_suite(make_suite(observed=observed))
    destination = tmp_path / "report.json"
    write_json_report(report, destination)
    text = destination.read_text(encoding="utf-8")
    for sensitive in [
        "SYNTHETIC_TOOL_A",
        "SYNTHETIC_TOOL_B",
        "SYNTHETIC_ARG",
        "SYNTHETIC_INPUT",
        "SYNTHETIC_OUTPUT",
    ]:
        assert sensitive not in text
    expected_evidence = {
        "matched": matched,
        "observed_count": len(observed),
        "missing_count": 0 if matched else 2,
    }
    assert json.loads(text)["cases"][0]["checks"][0]["evidence"] == expected_evidence


@pytest.mark.parametrize(
    "observed,code",
    [(["a", "b"], 0), (["b", "a"], 1)],
)
def test_installed_cli_tool_sequence(tmp_path, observed, code):
    source, target = tmp_path / "suite.json", tmp_path / "report.json"
    source.write_text(
        make_suite(expected=["a", "b"], mode="exact", observed=observed).model_dump_json(),
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-m", "agentguard.cli", "run", str(source), "--out", str(target)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == code
    assert json.loads(target.read_text())["counts"]["pass" if code == 0 else "fail"] == 1


def test_invalid_cli_parameters_exit_two_without_report(tmp_path):
    document = make_suite().model_dump()
    document["cases"][0]["checks"][0]["params"] = {"names": [], "mode": "exact"}
    source, target = tmp_path / "invalid.json", tmp_path / "report.json"
    source.write_text(json.dumps(document), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "agentguard.cli", "run", str(source), "--out", str(target)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 2 and not target.exists()


def test_new_example_runs_with_all_passes():
    path = Path(__file__).resolve().parents[2] / "examples/tool-sequence.yaml"
    assert run_suite(load_suite(path)).counts == {"pass": 3, "fail": 0, "error": 0, "total": 3}
