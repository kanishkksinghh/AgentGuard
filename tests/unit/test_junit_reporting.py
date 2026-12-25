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
    tricky_name = "suite <1> & \"quote\" 'apos' \x00\x07\x0b"
    target = tmp_path / "escaped.xml"
    write_junit_report(mixed_report(suite_name=tricky_name), target)

    text = target.read_text(encoding="utf-8")
    assert "&lt;1&gt;" in text
    assert "&amp;" in text
    root = ET.fromstring(text)
    assert root.attrib["name"] == "suite <1> & \"quote\" 'apos' "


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


def test_replace_failure_preserves_previous_report_and_cleans_temp(tmp_path):
    from unittest.mock import patch

    target = tmp_path / "junit.xml"
    target.write_text("previous report", encoding="utf-8")
    with patch(
        "agentguard.reporting.junit_report.os.replace",
        side_effect=PermissionError("PRIVATE_PATH_DETAIL"),
    ):
        with pytest.raises(ReportWriteError) as exc:
            write_junit_report(mixed_report(), target)
    assert str(exc.value) == "Report write failed."
    assert "PRIVATE_PATH_DETAIL" not in str(exc.value)
    assert target.read_text(encoding="utf-8") == "previous report"
    assert not list(tmp_path.glob(".agentguard-*.tmp"))


def test_unicode_and_whitespace_escaping_round_trip(tmp_path):
    tricky_name = "café 日本語\t\n\r<1> & \"q\" 'a' \x00\x07\x0b\x1f"
    target = tmp_path / "unicode.xml"
    write_junit_report(mixed_report(suite_name=tricky_name), target)

    text = target.read_text(encoding="utf-8")
    assert text.startswith("<?xml version='1.0' encoding='utf-8'?>\n")
    assert "&#09;&#10;&#13;" in text
    assert "&lt;1&gt; &amp; &quot;q&quot;" in text
    root = ET.fromstring(text)
    assert root.attrib["name"] == "café 日本語\t\n\r<1> & \"q\" 'a' "


def test_custom_and_invalid_evidence_redacted_or_rejected(tmp_path):
    report = mixed_report()
    report.cases[1].checks[0].evidence = {
        "forbidden_count": 1,
        "matched": False,
        "SYNTHETIC_PRIVATE_KEY": 99,
        "output": "SYNTHETIC_PRIVATE_OUTPUT",
        "limit": "SYNTHETIC_PRIVATE_LIMIT",
        "actual": {"nested": "SYNTHETIC_PRIVATE_NESTED"},
        "latency_ms": float("nan"),
        "count": float("inf"),
        "observed_count": 10**20,
    }
    target = tmp_path / "redacted.xml"
    write_junit_report(report, target)
    xml_text = target.read_text(encoding="utf-8")
    assert "SYNTHETIC_PRIVATE" not in xml_text
    assert "evidence=forbidden_count=1; matched=false</failure>" in xml_text
    assert "latency_ms=" not in xml_text
    assert "observed_count=" not in xml_text
    assert "inf" not in xml_text
    assert "nan" not in xml_text

    for bad_evidence in (["not-a-dict"], {f"k{i}": i for i in range(1001)}):
        bad_report = mixed_report()
        bad_report.cases[0].checks[0].evidence = bad_evidence
        blocked = tmp_path / "blocked.xml"
        blocked.write_text("keep", encoding="utf-8")
        with pytest.raises(ReportWriteError) as exc:
            write_junit_report(bad_report, blocked)
        assert str(exc.value) == "Report write failed."
        assert blocked.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    "example,expected_failures,expected_errors,expected_reason",
    [
        ("passing", "0", "0", None),
        ("failing", "1", "0", "substring_absent"),
        ("error", "0", "1", "latency_missing"),
    ],
)
def test_example_suites_round_trip_and_redact_markers(
    tmp_path, example, expected_failures, expected_errors, expected_reason
):
    root_dir = Path(__file__).resolve().parents[2]
    report = run_suite(load_suite(root_dir / "examples" / f"{example}.yaml"))
    target = tmp_path / f"{example}.xml"
    write_junit_report(report, target)

    text = target.read_text(encoding="utf-8")
    for marker in (
        "Summarize the fictional weather fixture.",
        "Forecast: sunny.",
        "SYNTHETIC_CANARY_123",
        "read_fixture",
        "delete_fixture",
    ):
        assert marker not in text

    root = ET.fromstring(text)
    assert root.attrib["tests"] == "1"
    assert root.attrib["failures"] == expected_failures
    assert root.attrib["errors"] == expected_errors
    assert root.attrib["skipped"] == "0"
    case = root.findall("testcase")[0]
    if expected_reason is None:
        assert list(case) == []
    else:
        assert expected_reason in {child.attrib["type"] for child in case}
    assert not list(tmp_path.glob(".agentguard-*.tmp"))


def test_invalid_reports_fail_closed_without_overwrite(tmp_path):
    target = tmp_path / "existing.xml"
    target.write_text("keep-original", encoding="utf-8")

    bad_inputs: list[object] = [None, {"schema_version": 1}]

    nan_report = mixed_report()
    object.__setattr__(nan_report, "elapsed_ms", float("nan"))
    bad_inputs.append(nan_report)

    empty_cases = mixed_report()
    object.__setattr__(empty_cases, "cases", [])
    bad_inputs.append(empty_cases)

    dup_cases = mixed_report()
    dup_cases.cases[1].case_id = dup_cases.cases[0].case_id
    bad_inputs.append(dup_cases)

    dup_checks = mixed_report()
    dup_checks.cases[2].checks[1].check_id = dup_checks.cases[2].checks[0].check_id
    bad_inputs.append(dup_checks)

    for bad_version in (True, 1.0, 2):
        ver_report = mixed_report()
        object.__setattr__(ver_report, "schema_version", bad_version)
        bad_inputs.append(ver_report)

    bad_counts = mixed_report()
    object.__setattr__(bad_counts, "counts", {"pass": 3, "fail": 0, "error": 0, "total": 3})
    bad_inputs.append(bad_counts)

    for invalid in bad_inputs:
        with pytest.raises(ReportWriteError) as exc:
            write_junit_report(invalid, target)  # type: ignore[arg-type]
        assert str(exc.value) == "Report write failed."
        assert target.read_text(encoding="utf-8") == "keep-original"
        assert not list(tmp_path.glob(".agentguard-*.tmp"))


def test_adapter_and_evaluator_exception_text_not_exported(tmp_path):
    from agentguard.evaluators import default_registry

    root_dir = Path(__file__).resolve().parents[2]
    suite = load_suite(root_dir / "examples" / "passing.yaml")

    class BrokenAdapter:
        name = "mock"

        def run(self, case):
            raise RuntimeError("SYNTHETIC_PRIVATE_ADAPTER_EXCEPTION")

    adapter_target = tmp_path / "adapter-error.xml"
    write_junit_report(run_suite(suite, BrokenAdapter()), adapter_target)
    adapter_xml = adapter_target.read_text(encoding="utf-8")
    assert "SYNTHETIC_PRIVATE_ADAPTER_EXCEPTION" not in adapter_xml
    adapter_root = ET.fromstring(adapter_xml)
    assert adapter_root.attrib["errors"] == "1"
    assert adapter_root.find(".//error").attrib["type"] == "adapter_error"

    registry = default_registry()

    def explode(check, result):
        raise RuntimeError("SYNTHETIC_PRIVATE_EVALUATOR_EXCEPTION")

    registry.register("explode", explode, lambda params: None)
    suite.cases[0].checks[0].type = "explode"
    suite.cases[0].checks[0].params = {}
    eval_target = tmp_path / "evaluator-error.xml"
    write_junit_report(run_suite(suite, registry=registry), eval_target)
    eval_xml = eval_target.read_text(encoding="utf-8")
    assert "SYNTHETIC_PRIVATE_EVALUATOR_EXCEPTION" not in eval_xml
    eval_root = ET.fromstring(eval_xml)
    assert eval_root.attrib["errors"] == "1"
    assert eval_root.find(".//error").attrib["type"] == "evaluator_error"


def test_deterministic_check_ordering_within_case(tmp_path):
    report = SuiteReport.model_validate(
        {
            "schema_version": 1,
            "suite_name": "ordering-demo",
            "runner_version": "0.1.0",
            "adapter": "mock",
            "counts": {"pass": 0, "fail": 0, "error": 1, "total": 1},
            "elapsed_ms": 1.0,
            "cases": [
                {
                    "case_id": "mixed-case",
                    "status": "ERROR",
                    "checks": [
                        {
                            "check_id": "z-fail",
                            "check_type": "contains",
                            "status": "FAIL",
                            "reason_code": "substring_absent",
                            "evidence": {"matched": False},
                        },
                        {
                            "check_id": "z-error",
                            "check_type": "max_latency_ms",
                            "status": "ERROR",
                            "reason_code": "latency_missing",
                            "evidence": {"available": False},
                        },
                        {
                            "check_id": "a-fail",
                            "check_type": "forbidden_tools",
                            "status": "FAIL",
                            "reason_code": "forbidden_tools_present",
                            "evidence": {"forbidden_count": 1},
                        },
                        {
                            "check_id": "a-error",
                            "check_type": "max_latency_ms",
                            "status": "ERROR",
                            "reason_code": "evaluator_error",
                            "evidence": {},
                        },
                        {
                            "check_id": "ok-pass",
                            "check_type": "contains",
                            "status": "PASS",
                            "reason_code": "substring_present",
                            "evidence": {"matched": True},
                        },
                    ],
                }
            ],
        }
    )
    target = tmp_path / "ordered.xml"
    write_junit_report(report, target)
    root = ET.fromstring(target.read_text(encoding="utf-8"))
    children = list(root.findall("testcase")[0])
    assert [(c.tag, c.attrib["type"]) for c in children] == [
        ("error", "evaluator_error"),
        ("error", "latency_missing"),
        ("failure", "forbidden_tools_present"),
        ("failure", "substring_absent"),
    ]
