"""Atomic UTF-8 JSON reports with a deliberately narrow evidence policy."""

import json
import math
import os
import tempfile
from pathlib import Path

from agentguard.contracts import EvidenceBudget, SuiteReport

DEFAULT_EVIDENCE_BUDGET = EvidenceBudget()

_STATUS_PRIORITY = {"ERROR": 0, "FAIL": 1, "PASS": 2}
_MAX_RAW_EVIDENCE_KEYS = 1000

# Keys are implementation-defined, never copied from arbitrary payloads.
_SAFE_EVIDENCE = frozenset(
    {
        "available",
        "matched",
        "missing_count",
        "unexpected_count",
        "forbidden_count",
        "observed_count",
        "required_count",
        "allowed_count",
        "tool_count",
        "limit",
        "latency_ms",
        "count",
        "detected",
        "output_match",
        "arguments_match",
        "leaked",
        "present",
        "actual",
        "expected",
        "missing",
        "unexpected",
        "forbidden",
        "within_limit",
        "canary_found",
    }
)


class ReportWriteError(ValueError):
    """A report could not be serialized or written; details are intentionally private."""


class ReportBudgetError(ReportWriteError):
    """A report or its redacted evidence exceeded the configured budget."""


def _safe_evidence(value: object) -> dict:
    if type(value) is not dict or len(value) > _MAX_RAW_EVIDENCE_KEYS:
        raise ValueError("Invalid evidence container")
    return {
        key: item
        for key, item in value.items()
        if key in _SAFE_EVIDENCE
        and (type(item) is bool or (type(item) in (int, float) and math.isfinite(item)))
        and (type(item) is bool or abs(item) <= 1e15)
    }


def _compact_evidence_bytes(evidence: dict) -> int:
    return len(
        json.dumps(
            evidence,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    )


def _encode_report(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode(
        "utf-8"
    )


def _validate_budget(budget: EvidenceBudget | None) -> EvidenceBudget:
    if budget is None:
        return DEFAULT_EVIDENCE_BUDGET
    if not isinstance(budget, EvidenceBudget):
        raise ReportBudgetError("Invalid evidence budget configuration.")
    try:
        return EvidenceBudget.model_validate(budget.model_dump())
    except Exception:
        raise ReportBudgetError("Invalid evidence budget configuration.") from None


def _sanitized_payload(report: SuiteReport) -> dict:
    data = report.model_dump(mode="json", by_alias=True)
    payload = {
        key: data[key]
        for key in (
            "schema_version",
            "suite_name",
            "runner_version",
            "adapter",
            "counts",
            "elapsed_ms",
        )
    }
    payload["cases"] = [
        {
            "case_id": case["case_id"],
            "status": case["status"],
            "checks": [
                {key: check[key] for key in ("check_id", "check_type", "status", "reason_code")}
                | {"evidence": _safe_evidence(check["evidence"])}
                for check in case["checks"]
            ],
        }
        for case in data["cases"]
    ]
    return SuiteReport.model_validate(payload).model_dump(mode="json")


def _apply_budget_to_payload(payload: dict, budget: EvidenceBudget) -> tuple[dict, bytes]:
    checks_ordered = sorted(
        (
            (case_idx, check_idx, case["case_id"], check["check_id"], check["status"])
            for case_idx, case in enumerate(payload["cases"])
            for check_idx, check in enumerate(case["checks"])
        ),
        key=lambda item: (_STATUS_PRIORITY[item[4]], item[2], item[3]),
    )
    total_checks = len(checks_ordered)
    if budget.on_exceed == "error":
        total_keys = 0
        total_bytes = 0
        for case_idx, check_idx, _, _, _ in checks_ordered:
            ev = payload["cases"][case_idx]["checks"][check_idx]["evidence"]
            if len(ev) > budget.max_evidence_keys_per_check:
                raise ReportBudgetError("Report exceeds configured budget.")
            total_keys += len(ev)
            total_bytes += _compact_evidence_bytes(ev)
        if total_keys > budget.max_total_evidence_keys or total_bytes > budget.max_evidence_bytes:
            raise ReportBudgetError("Report exceeds configured budget.")
        encoded = _encode_report(payload)
        if len(encoded) > budget.max_report_bytes:
            raise ReportBudgetError("Report exceeds configured budget.")
        return payload, encoded

    # Truncation mode: preserve all cases, checks, statuses, and reason codes.
    # Keep redacted evidence deterministically in ERROR -> FAIL -> PASS, case_id,
    # check_id, and sorted key order.
    base_bytes = 2 * total_checks  # "{}" per check
    if base_bytes > budget.max_evidence_bytes:
        raise ReportBudgetError("Report exceeds configured budget.")

    total_keys = 0
    total_bytes = base_bytes
    kept_entries: list[tuple[int, int, str, object]] = []
    for case_idx, check_idx, _, _, _ in checks_ordered:
        check = payload["cases"][case_idx]["checks"][check_idx]
        source = check["evidence"]
        kept: dict = {}
        current_bytes = 2
        for key in sorted(source):
            if len(kept) >= budget.max_evidence_keys_per_check:
                break
            if total_keys >= budget.max_total_evidence_keys:
                break
            value = source[key]
            candidate = kept | {key: value}
            candidate_bytes = _compact_evidence_bytes(candidate)
            delta = candidate_bytes - current_bytes
            if total_bytes + delta <= budget.max_evidence_bytes:
                kept = candidate
                current_bytes = candidate_bytes
                total_keys += 1
                total_bytes += delta
                kept_entries.append((case_idx, check_idx, key, value))
        check["evidence"] = kept

    payload = SuiteReport.model_validate(payload).model_dump(mode="json")
    encoded = _encode_report(payload)
    if len(encoded) <= budget.max_report_bytes:
        return payload, encoded

    # Total serialized JSON still exceeds max_report_bytes: keep the longest
    # highest-priority prefix of surviving evidence entries that fits.
    def _with_prefix(count: int) -> dict:
        for case in payload["cases"]:
            for check in case["checks"]:
                check["evidence"] = {}
        for case_idx, check_idx, key, value in kept_entries[:count]:
            payload["cases"][case_idx]["checks"][check_idx]["evidence"][key] = value
        return payload

    empty_payload = _with_prefix(0)
    if len(_encode_report(empty_payload)) > budget.max_report_bytes:
        raise ReportBudgetError("Report exceeds configured budget.")

    low, high = 0, len(kept_entries)
    while low < high:
        mid = (low + high + 1) // 2
        if len(_encode_report(_with_prefix(mid))) <= budget.max_report_bytes:
            low = mid
        else:
            high = mid - 1

    final_payload = SuiteReport.model_validate(_with_prefix(low)).model_dump(mode="json")
    return final_payload, _encode_report(final_payload)


def apply_evidence_budget(report: SuiteReport, budget: EvidenceBudget | None = None) -> SuiteReport:
    """Return a validated, redacted copy of report conforming to the configured budget."""
    active_budget = _validate_budget(budget)
    try:
        payload = _sanitized_payload(report)
        bounded, _ = _apply_budget_to_payload(payload, active_budget)
        return SuiteReport.model_validate(bounded)
    except ReportBudgetError:
        raise
    except Exception:
        raise ReportWriteError("Report write failed.") from None


def write_json_report(
    report: SuiteReport,
    path: str | Path,
    *,
    budget: EvidenceBudget | None = None,
) -> Path:
    """Write only report contract fields; replace the selected path atomically.

    Raw strings or nested values in custom evaluator evidence are omitted. Identifiers
    and reason codes are intentional public metadata: callers must keep them synthetic.
    An optional trusted EvidenceBudget bounds total report size and redacted evidence.
    """
    active_budget = _validate_budget(budget)
    temporary = None
    try:
        payload = _sanitized_payload(report)
        _, encoded = _apply_budget_to_payload(payload, active_budget)
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb",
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
    except ReportBudgetError:
        raise
    except Exception:
        raise ReportWriteError("Report write failed.") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
