"""Markdown report output, accessibility, and privacy regressions."""

from pathlib import Path
from unittest.mock import patch

import pytest

from agentguard import run_suite
from agentguard.adapters import MockAdapter
from agentguard.contracts import CaseResult, CheckResult, SuiteReport
from agentguard.evaluators import default_registry
from agentguard.loader import load_suite
from agentguard.reporting import ReportWriteError, write_markdown_report

ROOT = Path(__file__).resolve().parents[2]


def report():
    return run_suite(
        load_suite(ROOT / "examples/passing.yaml"),
        MockAdapter(),
        default_registry(),
    )


def sample_report():
    return SuiteReport(
        suite_name="demo",
        runner_version="0.1.0",
        counts={"pass": 1, "fail": 0, "error": 0, "total": 1},
        elapsed_ms=1.0,
        cases=[
            CaseResult(
                case_id="case-1",
                status="PASS",
                checks=[
                    CheckResult(
                        check_id="check-1",
                        check_type="exact_match",
                        status="PASS",
                        reason_code="matched",
                        evidence={"matched": True, "count": 2},
                    )
                ],
            )
        ],
    )


def test_markdown_golden_output(tmp_path):
    destination = tmp_path / "report.md"

    write_markdown_report(sample_report(), destination)

    assert destination.read_text(encoding="utf-8") == (
        "# AgentGuard Report\n"
        "\n"
        "**Suite:** demo\n"
        "\n"
        "## Verdict\n"
        "\n"
        "PASS\n"
        "\n"
        "## Counts\n"
        "\n"
        "| PASS | FAIL | ERROR | TOTAL |\n"
        "| ---: | ---: | ---: | ---: |\n"
        "| 1 | 0 | 0 | 1 |\n"
        "\n"
        "## Findings\n"
        "\n"
        "| Case | Check | Type | Status | Reason | Evidence |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| case-1 | check-1 | exact\\_match | PASS | matched | count=2; matched=true |\n"
        "\n"
        "## Limitations\n"
        "\n"
        "- This report contains redacted metadata and allowlisted numeric or boolean "
        "evidence only.\n"
        "- Raw inputs, outputs, tool arguments, and exception contents are not exported.\n"
        "- Findings describe the supplied report; they do not trigger a new evaluation.\n"
    )


def test_markdown_escapes_metadata_and_excludes_private_evidence(tmp_path):
    result = sample_report()
    result.suite_name = "demo|[private]*"
    result.cases[0].checks[0].evidence.update(
        {
            "matched": True,
            "SYNTHETIC_PRIVATE_KEY": 123,
            "output": "SYNTHETIC_PRIVATE_OUTPUT",
        }
    )
    destination = tmp_path / "report.md"

    write_markdown_report(result, destination)
    text = destination.read_text(encoding="utf-8")

    assert "demo\\|\\[private\\]\\*" in text
    assert "SYNTHETIC_PRIVATE" not in text
    assert "output=SYNTHETIC_PRIVATE_OUTPUT" not in text


def test_markdown_empty_evidence_is_explicit(tmp_path):
    result = sample_report()
    result.cases[0].checks[0].evidence.clear()
    destination = tmp_path / "report.md"

    write_markdown_report(result, destination)

    assert "| case-1 | check-1 | exact\\_match | PASS | matched | — |" in (
        destination.read_text(encoding="utf-8")
    )


def test_markdown_orders_errors_and_failures_before_passes(tmp_path):
    result = report()
    destination = tmp_path / "report.md"

    write_markdown_report(result, destination)
    text = destination.read_text(encoding="utf-8")

    assert "## Findings" in text
    assert "| Case | Check | Type | Status | Reason | Evidence |" in text
    assert text.index("## Verdict") < text.index("## Counts") < text.index("## Findings")
    assert text.index("## Findings") < text.index("## Limitations")


def test_markdown_rejects_empty_report_without_overwriting(tmp_path):
    result = sample_report()
    object.__setattr__(result, "cases", [])
    destination = tmp_path / "report.md"
    destination.write_text("previous report", encoding="utf-8")

    with pytest.raises(ReportWriteError):
        write_markdown_report(result, destination)

    assert destination.read_text(encoding="utf-8") == "previous report"


def test_markdown_large_report_is_bounded(tmp_path):
    cases = [
        CaseResult(
            case_id=f"case-{index}",
            status="PASS",
            checks=[
                CheckResult(
                    check_id="check-1",
                    check_type="exact_match",
                    status="PASS",
                    reason_code="matched",
                    evidence={"matched": True},
                )
            ],
        )
        for index in range(100)
    ]
    result = SuiteReport(
        suite_name="large-demo",
        runner_version="0.1.0",
        counts={"pass": 100, "fail": 0, "error": 0, "total": 100},
        elapsed_ms=1.0,
        cases=cases,
    )
    destination = tmp_path / "large.md"

    write_markdown_report(result, destination)
    text = destination.read_text(encoding="utf-8")

    assert text.count("| case-") == 100
    assert len(text) < 100_000


def test_markdown_write_failure_is_sanitized_and_cleans_temp(tmp_path):
    destination = tmp_path / "report.md"
    destination.write_text("previous report", encoding="utf-8")

    with patch(
        "agentguard.reporting.markdown_report.os.replace",
        side_effect=PermissionError("SYNTHETIC_PRIVATE_ERROR"),
    ):
        with pytest.raises(ReportWriteError) as error:
            write_markdown_report(sample_report(), destination)

    assert "SYNTHETIC_PRIVATE_ERROR" not in str(error.value)
    assert destination.read_text(encoding="utf-8") == "previous report"
    assert not list(tmp_path.glob(".agentguard-*.tmp"))
