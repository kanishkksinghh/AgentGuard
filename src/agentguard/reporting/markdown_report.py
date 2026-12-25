"""Atomic, privacy-preserving Markdown report export."""

import html
import os
import tempfile
from pathlib import Path

from agentguard.contracts import SuiteReport
from agentguard.reporting.json_report import ReportWriteError, _safe_evidence


def _escape_cell(value: object) -> str:
    """Escape untrusted text for a Markdown table cell."""
    text = html.escape(str(value), quote=True)
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("`", "\\`")
        .replace("*", "\\*")
        .replace("_", "\\_")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _format_evidence(evidence: dict) -> str:
    """Format only the existing JSON exporter's safe evidence fields."""
    safe = _safe_evidence(evidence)
    if not safe:
        return "—"

    parts = []
    for key in sorted(safe):
        value = safe[key]
        if type(value) is bool:
            rendered = str(value).lower()
        else:
            rendered = str(value)
        parts.append(f"{key}={rendered}")
    return _escape_cell("; ".join(parts))


def _render_markdown(report: SuiteReport) -> str:
    """Render a validated report without including raw fixture content."""
    data = report.model_dump(mode="json", by_alias=True)
    counts = data["counts"]

    if not data["cases"]:
        raise ReportWriteError("Report write failed.")

    verdict = "ERROR" if counts["error"] else "FAIL" if counts["fail"] else "PASS"

    lines = [
        "# AgentGuard Report",
        "",
        f"**Suite:** {_escape_cell(data['suite_name'])}",
        "",
        "## Verdict",
        "",
        verdict,
        "",
        "## Counts",
        "",
        "| PASS | FAIL | ERROR | TOTAL |",
        "| ---: | ---: | ---: | ---: |",
        (f"| {counts['pass']} | {counts['fail']} | {counts['error']} | {counts['total']} |"),
        "",
        "## Findings",
        "",
        "| Case | Check | Type | Status | Reason | Evidence |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    priority = {"ERROR": 0, "FAIL": 1, "PASS": 2}
    findings = [(case, check) for case in data["cases"] for check in case["checks"]]
    findings.sort(
        key=lambda item: (
            priority[item[1]["status"]],
            item[0]["case_id"],
            item[1]["check_id"],
        )
    )

    for case, check in findings:
        lines.append(
            "| "
            + " | ".join(
                (
                    _escape_cell(case["case_id"]),
                    _escape_cell(check["check_id"]),
                    _escape_cell(check["check_type"]),
                    _escape_cell(check["status"]),
                    _escape_cell(check["reason_code"]),
                    _format_evidence(check["evidence"]),
                )
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Limitations",
            "",
            (
                "- This report contains redacted metadata and allowlisted numeric or "
                "boolean evidence only."
            ),
            "- Raw inputs, outputs, tool arguments, and exception contents are not exported.",
            "- Findings describe the supplied report; they do not trigger a new evaluation.",
            "",
        ]
    )
    return "\n".join(lines)


def write_markdown_report(report: SuiteReport, path: str | Path) -> Path:
    """Write an atomic Markdown report using only validated, redacted report data.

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
        encoded = _render_markdown(validated)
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
