"""Tests for versioned, deterministic, redacted regression snapshots (AG-31 / ADR-0004)."""

import json
from pathlib import Path

import pytest

import agentguard.reporting.snapshot as snapshot_module
from agentguard import load_suite, run_suite
from agentguard.contracts import (
    MAX_BYTES,
    CaseResult,
    CheckResult,
    RegressionSnapshot,
    SnapshotCase,
    SnapshotCaseCheck,
    SuiteReport,
)
from agentguard.reporting import (
    SNAPSHOT_FORMAT_VERSION,
    SnapshotError,
    create_snapshot,
    load_snapshot,
    migrate_snapshot,
    write_snapshot,
)

ROOT = Path(__file__).resolve().parents[2]


def _make_report(
    *,
    elapsed_ms: float = 1.25,
    runner_version: str = "0.1.0",
    evidence: dict | None = None,
) -> SuiteReport:
    return SuiteReport(
        suite_name="snapshot-suite",
        runner_version=runner_version,
        counts={"pass": 1, "fail": 1, "error": 1, "total": 3},
        elapsed_ms=elapsed_ms,
        cases=[
            CaseResult(
                case_id="case-pass",
                status="PASS",
                checks=[
                    CheckResult(
                        check_id="chk-b",
                        check_type="contains",
                        status="PASS",
                        reason_code="ok",
                        evidence={"matched": True} if evidence is None else evidence,
                    ),
                    CheckResult(
                        check_id="chk-a",
                        check_type="tool_allowlist",
                        status="PASS",
                        reason_code="allowed",
                        evidence={"allowed_count": 1},
                    ),
                ],
            ),
            CaseResult(
                case_id="case-fail",
                status="FAIL",
                checks=[
                    CheckResult(
                        check_id="chk-fail",
                        check_type="not_contains",
                        status="FAIL",
                        reason_code="forbidden_text",
                        evidence={"present": True},
                    )
                ],
            ),
            CaseResult(
                case_id="case-error",
                status="ERROR",
                checks=[
                    CheckResult(
                        check_id="chk-err",
                        check_type="max_latency_ms",
                        status="ERROR",
                        reason_code="missing_latency",
                        evidence={"available": False},
                    )
                ],
            ),
        ],
    )


def test_stable_serialization_ignores_volatile_fields_and_preserves_order(tmp_path: Path) -> None:
    report_a = _make_report(elapsed_ms=0.5, runner_version="0.1.0", evidence={"matched": True})
    report_b = _make_report(elapsed_ms=99.9, runner_version="0.2.0", evidence={"count": 42})

    snap_a = create_snapshot(report_a)
    snap_b = create_snapshot(report_b)
    assert snap_a == snap_b
    assert snap_a.snapshot_version == SNAPSHOT_FORMAT_VERSION == 1
    assert snap_a.report_schema_version == 1

    path_a = write_snapshot(snap_a, tmp_path / "a.json")
    path_b = write_snapshot(snap_b, tmp_path / "b.json")
    bytes_a = path_a.read_bytes()
    bytes_b = path_b.read_bytes()
    assert bytes_a == bytes_b
    assert bytes_a.endswith(b"\n")

    # Case and check order from SuiteReport must be preserved (chk-b before chk-a).
    parsed = json.loads(bytes_a.decode("utf-8"))
    assert [c["case_id"] for c in parsed["cases"]] == ["case-pass", "case-fail", "case-error"]
    assert [chk["check_id"] for chk in parsed["cases"][0]["checks"]] == ["chk-b", "chk-a"]
    assert "elapsed_ms" not in parsed
    assert "runner_version" not in parsed
    assert "evidence" not in parsed["cases"][0]["checks"][0]


def test_run_suite_twice_produces_byte_identical_snapshots(tmp_path: Path) -> None:
    suite = load_suite(ROOT / "examples" / "mixed.yaml")
    snap_1 = create_snapshot(run_suite(suite))
    snap_2 = create_snapshot(run_suite(suite))

    p1 = write_snapshot(snap_1, tmp_path / "run1.json")
    p2 = write_snapshot(snap_2, tmp_path / "run2.json")
    assert p1.read_bytes() == p2.read_bytes()


def test_round_trip_load_snapshot(tmp_path: Path) -> None:
    snap = create_snapshot(_make_report())
    target = write_snapshot(snap, tmp_path / "baseline.json")
    loaded = load_snapshot(target)
    assert loaded == snap


@pytest.mark.parametrize("bad_version", [True, False, 1.0, "1", 0, 2, -1, None])
def test_rejects_invalid_snapshot_version(tmp_path: Path, bad_version: object) -> None:
    payload = create_snapshot(_make_report()).model_dump(mode="json")
    payload["snapshot_version"] = bad_version
    target = tmp_path / "bad_ver.json"
    target.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SnapshotError):
        load_snapshot(target)


@pytest.mark.parametrize("bad_version", [True, 1.0, "1", 0, 2, None])
def test_rejects_invalid_report_schema_version(tmp_path: Path, bad_version: object) -> None:
    payload = create_snapshot(_make_report()).model_dump(mode="json")
    payload["report_schema_version"] = bad_version
    target = tmp_path / "bad_rep_ver.json"
    target.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SnapshotError):
        load_snapshot(target)


def test_load_snapshot_strict_validation_and_bounds(tmp_path: Path) -> None:
    base = create_snapshot(_make_report()).model_dump(mode="json")

    # Non-.json extension
    yaml_file = tmp_path / "baseline.yaml"
    yaml_file.write_text(json.dumps(base), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(yaml_file)

    # Extra unknown field (extra="forbid")
    extra_payload = dict(base)
    extra_payload["unexpected"] = "nope"
    extra_file = tmp_path / "extra.json"
    extra_file.write_text(json.dumps(extra_payload), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(extra_file)

    # Duplicate keys
    dup_file = tmp_path / "dup.json"
    dup_file.write_text('{"snapshot_version": 1, "snapshot_version": 1}', encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(dup_file)

    # Invalid UTF-8
    bad_utf8 = tmp_path / "bad_utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(SnapshotError):
        load_snapshot(bad_utf8)

    # Exceeds MAX_BYTES
    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b" " * (MAX_BYTES + 1))
    with pytest.raises(SnapshotError):
        load_snapshot(oversized)

    # Exceeds MAX_DEPTH
    deep: object = 1
    for _ in range(20):
        deep = {"nested": deep}
    deep_file = tmp_path / "deep.json"
    deep_file.write_text(json.dumps(deep), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(deep_file)

    # Inconsistent counts
    bad_counts = dict(base)
    bad_counts["counts"] = {"pass": 99, "fail": 0, "error": 0, "total": 3}
    bad_counts_file = tmp_path / "bad_counts.json"
    bad_counts_file.write_text(json.dumps(bad_counts), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(bad_counts_file)

    # Inconsistent case status
    bad_status = json.loads(json.dumps(base))
    bad_status["cases"][1]["status"] = "PASS"
    bad_status_file = tmp_path / "bad_status.json"
    bad_status_file.write_text(json.dumps(bad_status), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(bad_status_file)


def test_write_snapshot_error_does_not_overwrite_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "existing.json"
    target.write_text("KEEP_ME\n", encoding="utf-8")

    with pytest.raises(SnapshotError):
        write_snapshot({"not": "a snapshot"}, target)  # type: ignore[arg-type]

    assert target.read_text(encoding="utf-8") == "KEEP_ME\n"


def test_migrate_snapshot_v1_noop_and_preserves_verdicts() -> None:
    snap = create_snapshot(_make_report())
    migrated_from_model = migrate_snapshot(snap, target_version=1)
    migrated_from_dict = migrate_snapshot(snap.model_dump(mode="json"), target_version=1)

    assert migrated_from_model == snap
    assert migrated_from_dict == snap
    assert [c.status for c in migrated_from_dict.cases] == ["PASS", "FAIL", "ERROR"]


@pytest.mark.parametrize("bad_target", [True, 1.0, "1", 0, 2, -1])
def test_migrate_snapshot_rejects_unsupported_target_version(bad_target: object) -> None:
    snap = create_snapshot(_make_report())
    with pytest.raises(SnapshotError):
        migrate_snapshot(snap, target_version=bad_target)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_source", [True, 1.0, "1", 0, 2, None])
def test_migrate_snapshot_rejects_unsupported_source_version(bad_source: object) -> None:
    payload = create_snapshot(_make_report()).model_dump(mode="json")
    payload["snapshot_version"] = bad_source
    with pytest.raises(SnapshotError):
        migrate_snapshot(payload, target_version=1)


def test_migrate_snapshot_rejects_missing_fields_without_fabrication() -> None:
    payload = create_snapshot(_make_report()).model_dump(mode="json")
    del payload["counts"]
    with pytest.raises(SnapshotError):
        migrate_snapshot(payload, target_version=1)


def test_migrate_snapshot_downgrade_and_missing_path_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = create_snapshot(_make_report()).model_dump(mode="json")
    monkeypatch.setattr(snapshot_module, "SUPPORTED_SNAPSHOT_VERSIONS", (1, 2))
    monkeypatch.setattr(snapshot_module, "_MIGRATIONS", {})

    # Missing (1, 2) migration step fails explicitly
    with pytest.raises(SnapshotError):
        migrate_snapshot(payload, target_version=2)

    # Downgrade v2 -> v1 fails explicitly
    payload_v2 = dict(payload)
    payload_v2["snapshot_version"] = 2
    with pytest.raises(SnapshotError):
        migrate_snapshot(payload_v2, target_version=1)


def test_snapshot_privacy_no_raw_content_or_exception_leaks(tmp_path: Path) -> None:
    raw_secret = "SYNTHETIC_SECRET_VALUE_999"
    suite_path = tmp_path / "canary_suite.yaml"
    suite_path.write_text(
        "\n".join(
            [
                "schema_version: 1",
                "name: privacy-snapshot-suite",
                "cases:",
                "  - id: case-1",
                '    input: "USER_PROMPT_SHOULD_NOT_APPEAR"',
                "    mock_result:",
                f'      output: "AGENT_OUTPUT_{raw_secret}"',
                "      tool_calls:",
                "        - name: search_docs",
                '          arguments: {"query": "SECRET_ARG_VALUE"}',
                "      latency_ms: 5.0",
                "    checks:",
                "      - id: chk-canary",
                "        type: no_canary",
                f'        params: {{"value": "{raw_secret}"}}',
            ]
        ),
        encoding="utf-8",
    )
    suite = load_suite(suite_path)
    report = run_suite(suite)
    snap = create_snapshot(report)
    out = write_snapshot(snap, tmp_path / "privacy.json")
    content = out.read_text(encoding="utf-8")

    for forbidden in (
        "USER_PROMPT_SHOULD_NOT_APPEAR",
        "AGENT_OUTPUT_",
        raw_secret,
        "SECRET_ARG_VALUE",
        "search_docs",
    ):
        assert forbidden not in content

    # SnapshotError never leaks raw payload or filesystem paths.
    bad_path = tmp_path / "secret_dir_name" / "bad.json"
    bad_path.parent.mkdir(parents=True, exist_ok=True)
    bad_path.write_text('{"raw": "LEAK_CHECK_PAYLOAD"}', encoding="utf-8")
    with pytest.raises(SnapshotError) as exc_info:
        load_snapshot(bad_path)
    msg = str(exc_info.value)
    assert "LEAK_CHECK_PAYLOAD" not in msg
    assert "secret_dir_name" not in msg
    assert isinstance(snap, RegressionSnapshot)
    assert isinstance(snap.cases[0], SnapshotCase)
    assert isinstance(snap.cases[0].checks[0], SnapshotCaseCheck)
