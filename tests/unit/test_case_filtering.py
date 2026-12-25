"""Case ID and tag filtering semantics, fail-closed errors, and CLI coverage."""

import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from agentguard import AgentResult, Suite, run_suite
from agentguard.loader import ConfigError
from agentguard.reporting import write_json_report
from agentguard.runner import filter_cases


def sample_suite() -> Suite:
    return Suite.model_validate(
        {
            "schema_version": 1,
            "name": "filter-demo",
            "cases": [
                {
                    "id": "case-a",
                    "input": "SYNTHETIC_INPUT_A",
                    "tags": ["smoke", "alpha"],
                    "mock_result": {"output": "ok-a"},
                    "checks": [{"id": "c", "type": "contains", "params": {"text": "ok-a"}}],
                },
                {
                    "id": "case-b",
                    "input": "SYNTHETIC_INPUT_B",
                    "tags": ["beta"],
                    "mock_result": {"output": "wrong"},
                    "checks": [{"id": "c", "type": "contains", "params": {"text": "expected"}}],
                },
                {
                    "id": "case-c",
                    "input": "SYNTHETIC_INPUT_C",
                    "tags": ["smoke", "beta"],
                    "mock_result": {"output": "ok-c"},
                    "checks": [{"id": "c", "type": "contains", "params": {"text": "ok-c"}}],
                },
            ],
        }
    )


def test_preserves_order_and_deduplicates_selectors():
    filtered = filter_cases(sample_suite(), case_ids=["case-c", "case-a", "case-c"])
    assert [case.id for case in filtered.cases] == ["case-a", "case-c"]

    by_tag = filter_cases(sample_suite(), tags=["beta", "smoke", "smoke"])
    assert [case.id for case in by_tag.cases] == ["case-a", "case-b", "case-c"]


def test_id_and_tag_combine_with_and_logic():
    filtered = filter_cases(sample_suite(), case_ids=["case-a", "case-b"], tags=["beta"])
    assert [case.id for case in filtered.cases] == ["case-b"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"case_ids": ["missing"]},
        {"case_ids": ["case-a", "missing"]},
        {"tags": ["missing-tag"]},
        {"case_ids": ["case-a"], "tags": ["beta"]},
        {"case_ids": [""]},
        {"tags": [""]},
        {"case_ids": "case-a"},
        {"tags": [123]},
    ],
)
def test_unmatched_or_invalid_filters_fail_closed_before_adapter(kwargs):
    class Spy:
        name = "mock"
        calls = 0

        def run(self, case):
            self.calls += 1
            return AgentResult(output="")

    spy = Spy()
    with pytest.raises(ConfigError):
        run_suite(sample_suite(), adapter=spy, **kwargs)
    assert spy.calls == 0


def test_duplicate_case_tags_rejected():
    doc = sample_suite().model_dump()
    doc["cases"][0]["tags"] = ["smoke", "smoke"]
    with pytest.raises(ValidationError):
        Suite.model_validate(doc)


def test_excluded_cases_not_executed_or_written(tmp_path):
    class Spy:
        name = "mock"
        seen: list[str] = []

        def run(self, case):
            self.seen.append(case.id)
            return case.mock_result

    spy = Spy()
    report = run_suite(sample_suite(), adapter=spy, case_ids=["case-a"])
    assert spy.seen == ["case-a"]
    assert report.counts == {"pass": 1, "fail": 0, "error": 0, "total": 1}
    out = tmp_path / "report.json"
    write_json_report(report, out)
    text = out.read_text(encoding="utf-8")
    assert "case-b" not in text and "SYNTHETIC_INPUT_B" not in text


def test_cli_case_and_tag_exit_codes(tmp_path):
    suite_path = tmp_path / "suite.json"
    suite_path.write_text(sample_suite().model_dump_json(), encoding="utf-8")

    pass_out = tmp_path / "pass.json"
    res_pass = subprocess.run(
        [
            sys.executable,
            "-m",
            "agentguard.cli",
            "run",
            str(suite_path),
            "--case",
            "case-c",
            "--case",
            "case-a",
            "--out",
            str(pass_out),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_pass.returncode == 0
    payload = json.loads(pass_out.read_text(encoding="utf-8"))
    assert [c["case_id"] for c in payload["cases"]] == ["case-a", "case-c"]
    assert payload["counts"] == {"pass": 2, "fail": 0, "error": 0, "total": 2}

    fail_out = tmp_path / "fail.json"
    res_fail = subprocess.run(
        [
            sys.executable,
            "-m",
            "agentguard.cli",
            "run",
            str(suite_path),
            "--tag",
            "beta",
            "--out",
            str(fail_out),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_fail.returncode == 1
    assert json.loads(fail_out.read_text(encoding="utf-8"))["counts"] == {
        "pass": 1,
        "fail": 1,
        "error": 0,
        "total": 2,
    }

    miss_out = tmp_path / "missing.json"
    res_miss = subprocess.run(
        [
            sys.executable,
            "-m",
            "agentguard.cli",
            "run",
            str(suite_path),
            "--case",
            "does-not-exist",
            "--out",
            str(miss_out),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_miss.returncode == 2 and not miss_out.exists()
