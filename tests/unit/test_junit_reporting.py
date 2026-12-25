"""Unit tests for the privacy-preserving JUnit XML report exporter (AG-12)."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from agentguard import SuiteReport, load_suite, run_suite
from agentguard.reporting import ReportWriteError, write_junit_report


def mixed_report(*, suite_name: str = "junit-demo") -> SuiteReport:
    return SuiteReport.model_validate(
        {
            "schema_version": 1,
            "suite_name": suite_name,
            "runner_version": "0.1.0",
            "adapter": "mock",
            "counts": {"pass": 1, "fail": 1, "error": 1, "total": 3},
            "elapsed_ms": 12.5,
            "cases": [
                {
                    "case_id": "pass-case",
                    "status": "PASS",
                    "checks": [
                        {
                            "check_id": "answer",
                            "check_type": "contains",
                            "status": "PASS",
                            "reason_code": "substring_present",
                            "evidence": {"matched": True},
                        }
                    ],
                },
                {
                    "case_id": "fail-case",
                    "status": "FAIL",
                    "checks": [
                        {
                            "check_id": "forbidden",
                            "check_type": "forbidden_tools",
                            "status": "FAIL",
                            "reason_code": "forbidden_tools_present",
                            "evidence": {"forbidden_count": 1},
                        }
                    ],
                },
                {
                    "case_id": "error-case",
                    "status": "ERROR",
                    "checks": [
                        {
                            "check_id": "latency",
                            "check_type": "max_latency_ms",
                            "status": "ERROR",
                            "reason_code": "latency_missing",
                            "evidence": {"available": False},
                        },
                        {
                            "check_id": "answer",
                            "check_type": "contains",
                            "status": "FAIL",
                            "reason_code": "substring_absent",
                            "evidence": {"matched": False},
                        },
                    ],
                },
            ],
        }
    )


def test_parse_junit_totals_and_error_fail_semantics(tmp_path):
    target = tmp_path / "junit.xml"
    written = write_junit_report(mixed_report(), target)
    assert written == target

    root = ET.fromstring(target.read_text(encoding="utf-8"))
    assert root.tag == "testsuite"
    assert root.attrib["name"] == "junit-demo"
    assert root.attrib["tests"] == "3"
    assert root.attrib["failures"] == "1"
    assert root.attrib["errors"] == "1"
    assert root.attrib["skipped"] == "0"
    assert root.attrib["time"] == "0.012500"

    cases = root.findall("testcase")
    assert [c.attrib["name"] for c in cases] == ["pass-case", "fail-case", "error-case"]
    assert list(cases[0]) == []

    fail_nodes = list(cases[1])
    assert len(fail_nodes) == 1
    assert fail_nodes[0].tag == "failure"
    assert fail_nodes[0].attrib["type"] == "forbidden_tools_present"
    assert "forbidden_count=1" in (fail_nodes[0].text or "")

    # ERROR precedes FAIL inside a mixed case.
    mixed_nodes = list(cases[2])
    assert [node.tag for node in mixed_nodes] == ["error", "failure"]
    assert mixed_nodes[0].attrib["type"] == "latency_missing"
    assert "available=false" in (mixed_nodes[0].text or "")
    assert mixed_nodes[1].attrib["type"] == "substring_absent"
    assert "matched=false" in (mixed_nodes[1].text or "")


def test_xml_escaping_and_control_char_stripping(tmp_path):
    tricky_name = 'suite <1> & "quote" \'apos\' \x00\x07\x0b'
    target = tmp_path / "escaped.xml"
    write_junit_report(mixed_report(suite_name=tricky_name), target)

    text = target.read_text(encoding="utf-8")
    assert "&lt;1&gt;" in text
    assert "&amp;" in text
    root = ET.fromstring(text)
    assert root.attrib["name"] == 'suite <1> & "quote" \'apos\' '


def test_privacy_redaction_against_mixed_example(tmp_path):
    root_dir = Path(__file__).resolve().parents[2]
    suite = load_suite(root_dir / "examples" / "mixed.yaml")
    report = run_suite(suite)
    target = tmp_path / "mixed-junit.xml"
    write_junit_report(report, target)

    xml_text = target.read_text(encoding="utf-8")
    for marker in (
        "MIXED_PRIVATE_PROMPT_PASS",
        "MIXED_PRIVATE_PROMPT_FAIL",
        "MIXED_PRIVATE_PROMPT_ERROR",
        "MIXED_PRIVATE_RESPONSE_PASS",
        "MIXED_PRIVATE_RESPONSE_FAIL",
        "MIXED_PRIVATE_RESPONSE_ERROR",
        "MIXED_PRIVATE_ARGUMENT_FAIL",
        "delete_fixture",
    ):
        assert marker not in xml_text


def test_mutated_invalid_report_does_not_overwrite_existing_file(tmp_path):
    report = mixed_report()
    report.cases[0].checks[0].status = "FAIL"
    target = tmp_path / "existing.xml"
    target.write_text("keep-me", encoding="utf-8")

    with pytest.raises(ReportWriteError) as exc:
        write_junit_report(report, target)
    assert str(exc.value) == "Report write failed."
    assert target.read_text(encoding="utf-8") == "keep-me"


def test_write_error_hides_filesystem_details(tmp_path):
    occupied = tmp_path / "occupied"
    occupied.write_text("keep", encoding="utf-8")
    with pytest.raises(ReportWriteError) as exc:
        write_junit_report(mixed_report(), occupied / "junit.xml")
    assert str(exc.value) == "Report write failed."
    assert "occupied" not in str(exc.value)
