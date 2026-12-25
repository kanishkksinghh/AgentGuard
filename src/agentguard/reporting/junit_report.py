"""Atomic, privacy-preserving JUnit XML report export."""

import os
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from agentguard.contracts import SuiteReport
from agentguard.reporting.json_report import ReportWriteError, _safe_evidence


def _xml_safe(value: object) -> str:
    """Remove characters disallowed in XML 1.0 text and attributes."""
    text = str(value)
    return "".join(
        ch
        for ch in text
        if ch in ("\t", "\n", "\r")
        or 0x20 <= ord(ch) <= 0xD7FF
        or 0xE000 <= ord(ch) <= 0xFFFD
        or 0x10000 <= ord(ch) <= 0x10FFFF
    )


def _format_evidence(evidence: dict) -> str:
    """Render allowlisted numeric and boolean evidence values only."""
    safe = _safe_evidence(evidence)
    if not safe:
        return ""
    parts = []
    for key in sorted(safe):
        value = safe[key]
        rendered = str(value).lower() if type(value) is bool else str(value)
        parts.append(f"{key}={rendered}")
    return "; ".join(parts)


def _render_junit(report: SuiteReport) -> str:
    """Render a validated report as JUnit XML without raw fixture content."""
    data = report.model_dump(mode="json", by_alias=True)
    counts = data["counts"]
    if not data["cases"]:
        raise ReportWriteError("Report write failed.")

    suite_name = _xml_safe(data["suite_name"])
    suite_el = ET.Element(
        "testsuite",
        attrib={
            "name": suite_name,
            "tests": str(counts["total"]),
            "failures": str(counts["fail"]),
            "errors": str(counts["error"]),
            "skipped": "0",
            "time": f"{data['elapsed_ms'] / 1000.0:.6f}",
        },
    )

    priority = {"ERROR": 0, "FAIL": 1, "PASS": 2}
    for case in data["cases"]:
        case_el = ET.SubElement(
            suite_el,
            "testcase",
            attrib={
                "classname": suite_name,
                "name": _xml_safe(case["case_id"]),
                "time": "0.000000",
            },
        )
        checks = sorted(
            case["checks"],
            key=lambda check: (priority[check["status"]], check["check_id"]),
        )
        for check in checks:
            if check["status"] == "PASS":
                continue
            tag = "error" if check["status"] == "ERROR" else "failure"
            summary = (
                f"check={_xml_safe(check['check_id'])} "
                f"type={_xml_safe(check['check_type'])} "
                f"reason={_xml_safe(check['reason_code'])}"
            )
            evidence_text = _format_evidence(check["evidence"])
            detail = f"{summary} evidence={evidence_text}" if evidence_text else summary
            child = ET.SubElement(
                case_el,
                tag,
                attrib={
                    "type": _xml_safe(check["reason_code"]),
                    "message": summary,
                },
            )
            child.text = detail

    ET.indent(suite_el, space="  ")
    return ET.tostring(suite_el, encoding="unicode", xml_declaration=True) + "\n"


def write_junit_report(report: SuiteReport, path: str | Path) -> Path:
    """Write an atomic JUnit XML report using only validated, redacted report data.

    The output is generated from an existing SuiteReport. Raw fixture content,
    arbitrary evidence, and exception details are never included.
    """
    temporary = None
    try:
        data = report.model_dump(mode="json", by_alias=True)
        for case in data.get("cases", []):
            for check in case.get("checks", []):
                check["evidence"] = _safe_evidence(check.get("evidence", {}))
        validated = SuiteReport.model_validate(data)
        encoded = _render_junit(validated)
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=".agentguard-",
            suffix=".tmp",
            dir=destination.parent,
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())

        os.replace(temporary, destination)
        return destination
    except Exception:
        raise ReportWriteError("Report write failed.") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
