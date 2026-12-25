"""Boundary, determinism, malicious-evidence, and privacy tests for AG-17 evidence budgets."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from agentguard import cli
from agentguard.contracts import CaseResult, CheckResult, EvidenceBudget, SuiteReport
from agentguard.reporting import (
    DEFAULT_EVIDENCE_BUDGET,
    ReportBudgetError,
    ReportWriteError,
    apply_evidence_budget,
    write_json_report,
)

ROOT = Path(__file__).resolve().parents[2]


def _make_check(
    check_id: str,
    status: str = "PASS",
    evidence: dict | None = None,
) -> CheckResult:
    return CheckResult(
        check_id=check_id,
        check_type="contains",
        status=status,
        reason_code="synthetic_reason",
        evidence={} if evidence is None else evidence,
    )


def _make_report(cases: list[CaseResult]) -> SuiteReport:
    counts = {"pass": 0, "fail": 0, "error": 0, "total": len(cases)}
    for case in cases:
        counts[case.status.lower()] += 1
    return SuiteReport(
        suite_name="budget-suite",
        runner_version="0.1.0",
        counts=counts,
        elapsed_ms=1.0,
        cases=cases,
    )


def _single_report(evidence: dict) -> SuiteReport:
    return _make_report(
        [CaseResult(case_id="case-1", status="PASS", checks=[_make_check("c1", "PASS", evidence)])]
    )


def _mixed_report() -> SuiteReport:
    return _make_report(
        [
            CaseResult(
                case_id="case-pass",
                status="PASS",
                checks=[_make_check("p1", "PASS", {"matched": True, "count": 1})],
            ),
            CaseResult(
                case_id="case-fail",
                status="FAIL",
                checks=[_make_check("f1", "FAIL", {"unexpected": 2, "missing": 1})],
            ),
            CaseResult(
                case_id="case-error",
                status="ERROR",
                checks=[_make_check("e1", "ERROR", {"available": False, "limit": 5})],
            ),
        ]
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_report_bytes": True},
        {"max_report_bytes": 100.0},
        {"max_report_bytes": "100"},
        {"max_report_bytes": 63},
        {"max_evidence_bytes": 1},
        {"max_evidence_bytes": True},
        {"max_evidence_keys_per_check": -1},
        {"max_evidence_keys_per_check": 21},
        {"max_total_evidence_keys": -1},
        {"max_total_evidence_keys": 60_001},
        {"max_report_bytes": 128, "max_evidence_bytes": 129},
        {"on_exceed": "drop_cases"},
        {"unexpected_flag": 1},
    ],
)
def test_evidence_budget_rejects_invalid_configuration(kwargs):
    with pytest.raises(ValidationError):
        EvidenceBudget(**kwargs)


def test_default_budget_is_explicit_and_bounded():
    assert isinstance(DEFAULT_EVIDENCE_BUDGET, EvidenceBudget)
    assert DEFAULT_EVIDENCE_BUDGET.on_exceed == "error"
    assert DEFAULT_EVIDENCE_BUDGET.max_evidence_keys_per_check == 20


@pytest.mark.parametrize("bad_budget", [{"max_report_bytes": 500}, "SYNTHETIC_BUDGET", 42])
def test_non_model_budget_rejected_without_leaking(tmp_path, bad_budget):
    with pytest.raises(ReportBudgetError) as exc:
        write_json_report(_single_report({"count": 1}), tmp_path / "out.json", budget=bad_budget)
    assert "SYNTHETIC_BUDGET" not in str(exc.value)


def test_mutated_budget_rejected(tmp_path):
    budget = EvidenceBudget()
    object.__setattr__(budget, "max_report_bytes", 1)
    with pytest.raises(ReportBudgetError):
        write_json_report(_single_report({"count": 1}), tmp_path / "out.json", budget=budget)


def test_exact_key_boundaries_in_error_mode(tmp_path):
    report = _single_report({"count": 1, "matched": True})
    ok_path = tmp_path / "ok.json"
    write_json_report(
        report,
        ok_path,
        budget=EvidenceBudget(max_evidence_keys_per_check=2, max_total_evidence_keys=2),
    )
    assert json.loads(ok_path.read_text(encoding="utf-8"))["cases"][0]["checks"][0]["evidence"] == {
        "count": 1,
        "matched": True,
    }

    fail_path = tmp_path / "existing.json"
    fail_path.write_text("keep-me", encoding="utf-8")
    with pytest.raises(ReportBudgetError):
        write_json_report(report, fail_path, budget=EvidenceBudget(max_evidence_keys_per_check=1))
    assert fail_path.read_text(encoding="utf-8") == "keep-me"
    assert not list(tmp_path.glob(".agentguard-*.tmp"))

    with pytest.raises(ReportBudgetError):
        write_json_report(report, fail_path, budget=EvidenceBudget(max_total_evidence_keys=1))
    assert fail_path.read_text(encoding="utf-8") == "keep-me"


def test_exact_evidence_and_report_byte_boundaries(tmp_path):
    # Hand-calculated compact evidence: len(b'{"count":1}') == 11
    report = _single_report({"count": 1})
    exact_ev_bytes = len(b'{"count":1}')
    assert exact_ev_bytes == 11

    ok_path = tmp_path / "ev-ok.json"
    write_json_report(report, ok_path, budget=EvidenceBudget(max_evidence_bytes=11))
    full_size = len(ok_path.read_bytes())

    with pytest.raises(ReportBudgetError):
        write_json_report(
            report, tmp_path / "ev-fail.json", budget=EvidenceBudget(max_evidence_bytes=10)
        )

    exact_report_path = tmp_path / "report-ok.json"
    write_json_report(
        report,
        exact_report_path,
        budget=EvidenceBudget(max_report_bytes=full_size, max_evidence_bytes=full_size),
    )
    assert len(exact_report_path.read_bytes()) == full_size

    with pytest.raises(ReportBudgetError):
        write_json_report(
            report,
            tmp_path / "report-fail.json",
            budget=EvidenceBudget(max_report_bytes=full_size - 1, max_evidence_bytes=full_size - 1),
        )


def test_deterministic_truncation_prioritizes_error_then_fail_then_pass(tmp_path):
    report = _mixed_report()
    budget = EvidenceBudget(
        max_evidence_keys_per_check=1,
        max_total_evidence_keys=2,
        on_exceed="truncate",
    )
    bounded = apply_evidence_budget(report, budget)
    by_case = {case.case_id: case for case in bounded.cases}

    # Verdicts and counts are preserved identically.
    assert bounded.counts == {"pass": 1, "fail": 1, "error": 1, "total": 3}
    assert by_case["case-error"].status == "ERROR"
    assert by_case["case-fail"].status == "FAIL"
    assert by_case["case-pass"].status == "PASS"

    # Sorted keys: ERROR keeps "available", FAIL keeps "missing", PASS gets truncated to {}.
    assert by_case["case-error"].checks[0].evidence == {"available": False}
    assert by_case["case-fail"].checks[0].evidence == {"missing": 1}
    assert by_case["case-pass"].checks[0].evidence == {}

    # Caller's original report is untouched.
    assert report.cases[0].checks[0].evidence == {"matched": True, "count": 1}

    # Evidence dict insertion order must not affect serialized output bytes.
    dict_reordered = _make_report(
        [
            CaseResult(
                case_id="case-pass",
                status="PASS",
                checks=[_make_check("p1", "PASS", {"count": 1, "matched": True})],
            ),
            CaseResult(
                case_id="case-fail",
                status="FAIL",
                checks=[_make_check("f1", "FAIL", {"missing": 1, "unexpected": 2})],
            ),
            CaseResult(
                case_id="case-error",
                status="ERROR",
                checks=[_make_check("e1", "ERROR", {"limit": 5, "available": False})],
            ),
        ]
    )
    p1 = tmp_path / "a.json"
    p2 = tmp_path / "b.json"
    write_json_report(report, p1, budget=budget)
    write_json_report(dict_reordered, p2, budget=budget)
    assert p1.read_bytes() == p2.read_bytes()

    # Case ordering must not change which evidence survives per case_id.
    case_reordered = _make_report(list(reversed(dict_reordered.cases)))
    bounded_reordered = apply_evidence_budget(case_reordered, budget)
    assert {c.case_id: c.checks[0].evidence for c in bounded_reordered.cases} == {
        c.case_id: c.checks[0].evidence for c in bounded.cases
    }


def test_truncation_enforces_max_evidence_bytes_hand_calculated():
    # 2 checks: baseline "{}" * 2 = 4 bytes.
    # Adding "available":false to ERROR check adds len('"available":false') - 0 = 17 bytes -> 21.
    # Adding "limit":5 would add len(',"limit":5') = 10 bytes -> 31.
    report = _make_report(
        [
            CaseResult(
                case_id="e",
                status="ERROR",
                checks=[_make_check("c1", "ERROR", {"available": False, "limit": 5})],
            ),
            CaseResult(
                case_id="p",
                status="PASS",
                checks=[_make_check("c2", "PASS", {"count": 1})],
            ),
        ]
    )
    # 21 bytes allows ERROR "available":false only; FAIL/PASS "count":1 (+11 -> 32) won't fit.
    bounded = apply_evidence_budget(
        report, EvidenceBudget(max_evidence_bytes=21, on_exceed="truncate")
    )
    assert bounded.cases[0].checks[0].evidence == {"available": False}
    assert bounded.cases[1].checks[0].evidence == {}

    # 3 bytes cannot even fit "{}" for 2 checks (4 bytes) -> explicit error.
    with pytest.raises(ReportBudgetError):
        apply_evidence_budget(report, EvidenceBudget(max_evidence_bytes=3, on_exceed="truncate"))


def test_truncation_enforces_max_report_bytes_and_rejects_impossible_limit(tmp_path):
    report = _mixed_report()
    empty_target = tmp_path / "empty.json"
    empty_report = apply_evidence_budget(
        report, EvidenceBudget(max_total_evidence_keys=0, on_exceed="truncate")
    )
    write_json_report(empty_report, empty_target)
    empty_size = len(empty_target.read_bytes())

    full_target = tmp_path / "full.json"
    write_json_report(report, full_target)
    full_size = len(full_target.read_bytes())
    assert full_size > empty_size

    # Budget between empty and full trims evidence deterministically to fit max_report_bytes.
    mid_budget = empty_size + (full_size - empty_size) // 2
    mid_target = tmp_path / "mid.json"
    write_json_report(
        report,
        mid_target,
        budget=EvidenceBudget(
            max_report_bytes=mid_budget, max_evidence_bytes=mid_budget, on_exceed="truncate"
        ),
    )
    raw = mid_target.read_bytes()
    assert len(raw) <= mid_budget
    loaded = json.loads(raw.decode("utf-8"))
    assert loaded["counts"] == {"pass": 1, "fail": 1, "error": 1, "total": 3}

    # Budget smaller than empty-evidence report must fail explicitly without overwriting.
    protected = tmp_path / "protected.json"
    protected.write_text("previous", encoding="utf-8")
    with pytest.raises(ReportBudgetError):
        write_json_report(
            report,
            protected,
            budget=EvidenceBudget(
                max_report_bytes=empty_size - 1,
                max_evidence_bytes=empty_size - 1,
                on_exceed="truncate",
            ),
        )
    assert protected.read_text(encoding="utf-8") == "previous"


def test_malicious_evidence_redacted_before_budgeting(tmp_path):
    report = _single_report({"count": 1})
    report.cases[0].checks[0].evidence = {
        "count": 1,
        "SYNTHETIC_SECRET_KEY": "S" * 50_000,
        "output": "SYNTHETIC_OUTPUT_MARKER",
        "matched": "SYNTHETIC_STRING_VALUE",
        "limit": float("nan"),
        "expected": 10**20,
        "actual": {"nested": "SYNTHETIC_NESTED"},
    }
    target = tmp_path / "safe.json"
    # Only {"count":1} (1 key, 11 bytes) survives redaction, so tight budget succeeds.
    write_json_report(
        report,
        target,
        budget=EvidenceBudget(max_evidence_keys_per_check=1, max_evidence_bytes=11),
    )
    text = target.read_text(encoding="utf-8")
    assert "SYNTHETIC_" not in text
    assert json.loads(text)["cases"][0]["checks"][0]["evidence"] == {"count": 1}


@pytest.mark.parametrize(
    "bad_evidence", [None, "SYNTHETIC_RAW", ["x"], {f"k{i}": i for i in range(1001)}]
)
def test_invalid_evidence_container_fails_explicitly_without_leak(tmp_path, bad_evidence):
    report = _single_report({"count": 1})
    report.cases[0].checks[0].evidence = bad_evidence
    with pytest.raises(ReportWriteError) as exc:
        write_json_report(report, tmp_path / "bad.json")
    assert "SYNTHETIC_RAW" not in str(exc.value)


@pytest.mark.parametrize(
    "fixture,expected_code",
    [("passing.yaml", 0), ("failing.yaml", 1), ("error.yaml", 2)],
)
def test_cli_preserves_exit_codes(tmp_path, fixture, expected_code):
    code = cli.main(["run", str(ROOT / "examples" / fixture), "--out", str(tmp_path / "out.json")])
    assert code == expected_code


def test_cli_returns_2_with_safe_message_on_budget_error(tmp_path, capsys):
    with patch(
        "agentguard.cli.write_json_report",
        side_effect=ReportBudgetError("Report exceeds configured budget."),
    ):
        code = cli.main(
            ["run", str(ROOT / "examples/passing.yaml"), "--out", str(tmp_path / "out.json")]
        )
    assert code == 2
    err = capsys.readouterr().err
    assert "AgentGuard error:" in err
    assert "SYNTHETIC" not in err
