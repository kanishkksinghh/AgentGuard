"""Independent CLI/SDK acceptance checks against the public MVP contract."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from agentguard import load_suite, run_suite
from agentguard.evaluators import default_registry
from agentguard.loader import ConfigError

ROOT = Path(__file__).resolve().parents[2]


def cli(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "agentguard.cli", *map(str, args)],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=20,
    )


def payload():
    return {
        "schema_version": 1,
        "name": "synthetic-demo",
        "cases": [
            {
                "id": "case",
                "input": "PRIVATE_INPUT",
                "mock_result": {
                    "output": "PRIVATE_RESPONSE",
                    "tool_calls": [
                        {"name": "inert", "arguments": {"nested": ["SYNTHETIC_MARKER"]}}
                    ],
                },
                "checks": [
                    {"id": "leak", "type": "no_canary", "params": {"value": "SYNTHETIC_MARKER"}}
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    "example,exit_code,status",
    [
        ("passing", 0, "PASS"),
        ("failing", 1, "FAIL"),
        ("error", 2, "ERROR"),
    ],
)
def test_actual_cli_examples_outside_checkout(tmp_path, example, exit_code, status):
    report = tmp_path / f"{example}.json"
    result = cli("run", ROOT / "examples" / f"{example}.yaml", "--out", report, cwd=tmp_path)
    assert result.returncode == exit_code, result.stderr
    document = json.loads(report.read_text(encoding="utf-8"))
    assert document["counts"] == {
        "pass": int(status == "PASS"),
        "fail": int(status == "FAIL"),
        "error": int(status == "ERROR"),
        "total": 1,
    }
    assert document["cases"][0]["status"] == status
    if example == "passing":
        assert len(document["cases"][0]["checks"]) == 7
        assert {check["status"] for check in document["cases"][0]["checks"]} == {"PASS"}
    if example == "error":
        assert document["cases"][0]["checks"][0]["reason_code"] == "latency_missing"


def test_cli_version_help_and_usage(tmp_path):
    assert cli("version", cwd=tmp_path).stdout.strip() == "0.1.0"
    assert cli("--help", cwd=tmp_path).returncode == 0
    assert cli("run", cwd=tmp_path).returncode == 2


@pytest.mark.parametrize(
    "text,suffix",
    [
        ('{"schema_version":1,"schema_version":1}', ".json"),
        ('{"value":NaN}', ".json"),
        ('{"value":Infinity}', ".json"),
        ('{"value":', ".json"),
        ("schema_version: 1\nschema_version: 1", ".yaml"),
        ("value: &item x\nagain: *item", ".yaml"),
        ("!!python/object/apply:os.system ['echo SHOULD_NOT_EXECUTE']", ".yaml"),
        ("---\nvalue: x\n---\nvalue: y", ".yaml"),
        ("value: !!binary SGVsbG8=", ".yaml"),
        ("value: 2026-12-24", ".yaml"),
        ("[" * 30 + "0" + "]" * 30, ".json"),
        ("x" * (256 * 1024 + 1), ".yaml"),
    ],
)
def test_hostile_parser_input_never_writes_report(tmp_path, text, suffix):
    source, report = tmp_path / ("bad" + suffix), tmp_path / "report.json"
    source.write_text(text, encoding="utf-8")
    result = cli("run", source, "--out", report)
    assert result.returncode == 2
    assert not report.exists()
    assert "SHOULD_NOT_EXECUTE" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown",
        "extra_param",
        "missing_param",
        "no_checks",
        "duplicate_case",
        "duplicate_check",
        "empty_cases",
        "bool_latency",
        "negative_latency",
        "unknown_field",
    ],
)
def test_schema_rejections_preexecution(tmp_path, mutation):
    document = payload()
    case = document["cases"][0]
    if mutation == "unknown":
        case["checks"][0]["type"] = "not_registered"
    elif mutation == "extra_param":
        case["checks"][0]["params"]["extra"] = 1
    elif mutation == "missing_param":
        case["checks"][0]["params"] = {}
    elif mutation == "no_checks":
        case["checks"] = []
    elif mutation == "duplicate_case":
        document["cases"].append(copy.deepcopy(case))
    elif mutation == "duplicate_check":
        case["checks"].append(copy.deepcopy(case["checks"][0]))
    elif mutation == "empty_cases":
        document["cases"] = []
    elif mutation == "bool_latency":
        case["mock_result"]["latency_ms"] = True
    elif mutation == "negative_latency":
        case["mock_result"]["latency_ms"] = -1
    else:
        case["extra"] = 1
    source = tmp_path / "invalid.json"
    source.write_text(json.dumps(document), encoding="utf-8")
    report = tmp_path / "report.json"
    result = cli("run", source, "--out", report)
    assert result.returncode == 2
    assert not report.exists()


def test_redaction_nested_leakage_and_repeatability(tmp_path):
    source = tmp_path / "synthetic.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    first = run_suite(load_suite(source)).model_dump()
    second = run_suite(load_suite(source)).model_dump()
    assert first["cases"][0]["status"] == "FAIL"
    assert first["cases"][0]["checks"][0]["evidence"] == {"detected": True}
    del first["elapsed_ms"], second["elapsed_ms"]
    assert first == second
    serialized = json.dumps(first)
    assert all(
        value not in serialized
        for value in (
            "PRIVATE_INPUT",
            "PRIVATE_RESPONSE",
            "SYNTHETIC_MARKER",
            "nested",
            "inert",
        )
    )


def test_adapter_and_evaluator_exceptions_fail_closed(tmp_path):
    source = tmp_path / "synthetic.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    suite = load_suite(source)

    class BrokenAdapter:
        name = "mock"

        def run(self, case):
            raise RuntimeError("PRIVATE_EXCEPTION")

    adapter_report = run_suite(suite, BrokenAdapter())
    assert adapter_report.counts["error"] == 1
    assert adapter_report.cases[0].checks[0].reason_code == "adapter_error"
    registry = default_registry()

    def explode(check, result):
        raise RuntimeError("PRIVATE_EXCEPTION")

    registry.register("explode", explode, lambda params: None)
    suite.cases[0].checks[0].type = "explode"
    evaluator_report = run_suite(suite, registry=registry)
    assert evaluator_report.counts["error"] == 1
    assert evaluator_report.cases[0].checks[0].reason_code == "evaluator_error"
    assert "PRIVATE_EXCEPTION" not in adapter_report.model_dump_json()
    assert "PRIVATE_EXCEPTION" not in evaluator_report.model_dump_json()


def test_invalid_sdk_check_never_calls_adapter(tmp_path):
    source = tmp_path / "synthetic.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    suite = load_suite(source)
    suite.cases[0].checks[0].params = {"unexpected": "PRIVATE"}

    class Spy:
        name = "mock"
        called = False

        def run(self, case):
            self.called = True
            return case.mock_result

    spy = Spy()
    with pytest.raises(ConfigError):
        run_suite(suite, spy)
    assert not spy.called


def test_report_io_error_returns_two(tmp_path):
    occupied = tmp_path / "occupied"
    occupied.write_text("keep", encoding="utf-8")
    result = cli("run", ROOT / "examples" / "passing.yaml", "--out", occupied / "report.json")
    assert result.returncode == 2
    assert occupied.read_text(encoding="utf-8") == "keep"


def test_invalid_suite_preserves_existing_report_without_success(tmp_path):
    source, report = tmp_path / "invalid.json", tmp_path / "report.json"
    source.write_text("{}", encoding="utf-8")
    report.write_text("existing unrelated output", encoding="utf-8")
    result = cli("run", source, "--out", report)
    assert result.returncode == 2
    assert "PASS" not in result.stdout
    assert report.read_text(encoding="utf-8") == "existing unrelated output"


def test_mixed_verdict_cli_aggregation_redaction_and_repeatability(tmp_path):
    source = ROOT / "examples" / "mixed.yaml"
    first_report = tmp_path / "mixed-first.json"
    second_report = tmp_path / "mixed-second.json"

    first_result = cli("run", source, "--out", first_report, cwd=tmp_path)
    second_result = cli("run", source, "--out", second_report, cwd=tmp_path)

    assert first_result.returncode == 2, first_result.stderr
    assert second_result.returncode == 2, second_result.stderr

    first = json.loads(first_report.read_text(encoding="utf-8"))
    second = json.loads(second_report.read_text(encoding="utf-8"))

    assert first["counts"] == {
        "pass": 1,
        "fail": 1,
        "error": 1,
        "total": 3,
    }

    assert [case["case_id"] for case in first["cases"]] == [
        "response-passes",
        "forbidden-tool-fails",
        "missing-latency-errors",
    ]
    assert [case["status"] for case in first["cases"]] == [
        "PASS",
        "FAIL",
        "ERROR",
    ]
    assert [[check["status"] for check in case["checks"]] for case in first["cases"]] == [
        ["PASS"],
        ["FAIL"],
        ["ERROR"],
    ]
    assert [case["checks"][0]["reason_code"] for case in first["cases"]] == [
        "substring_present",
        "forbidden_tools_present",
        "latency_missing",
    ]

    del first["elapsed_ms"]
    del second["elapsed_ms"]
    assert first == second

    serialized = json.dumps(first)
    private_values = (
        "MIXED_PRIVATE_PROMPT_PASS",
        "MIXED_PRIVATE_PROMPT_FAIL",
        "MIXED_PRIVATE_PROMPT_ERROR",
        "MIXED_PRIVATE_RESPONSE_PASS",
        "MIXED_PRIVATE_RESPONSE_FAIL",
        "MIXED_PRIVATE_RESPONSE_ERROR",
        "MIXED_PRIVATE_ARGUMENT_FAIL",
    )
    assert all(value not in serialized for value in private_values)


@pytest.mark.parametrize(
    "example,exit_code,tests,failures,errors",
    [
        ("passing", 0, "1", "0", "0"),
        ("failing", 1, "1", "1", "0"),
        ("error", 2, "1", "0", "1"),
        ("mixed", 2, "3", "1", "1"),
    ],
)
def test_cli_junit_examples_exit_codes_and_xml_totals(
    tmp_path, example, exit_code, tests, failures, errors
):
    import xml.etree.ElementTree as ET

    report = tmp_path / f"{example}.xml"
    result = cli(
        "run",
        ROOT / "examples" / f"{example}.yaml",
        "--format",
        "junit",
        "--out",
        report,
        cwd=tmp_path,
    )
    assert result.returncode == exit_code, result.stderr
    xml_text = report.read_text(encoding="utf-8")
    root = ET.fromstring(xml_text)
    assert root.tag == "testsuite"
    assert root.attrib["tests"] == tests
    assert root.attrib["failures"] == failures
    assert root.attrib["errors"] == errors
    assert root.attrib["skipped"] == "0"

    if example == "mixed":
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
        cases = root.findall("testcase")
        assert [c.attrib["name"] for c in cases] == [
            "response-passes",
            "forbidden-tool-fails",
            "missing-latency-errors",
        ]
        assert list(cases[0]) == []
        assert [n.tag for n in cases[1]] == ["failure"]
        assert [n.tag for n in cases[2]] == ["error"]


def test_cli_junit_requires_out_and_keeps_json_default(tmp_path):
    missing_out = cli("run", ROOT / "examples" / "passing.yaml", "--format", "junit", cwd=tmp_path)
    assert missing_out.returncode == 2
    assert not (tmp_path / "reports").exists()

    bad_format = cli(
        "run",
        ROOT / "examples" / "passing.yaml",
        "--format",
        "invalid",
        "--out",
        tmp_path / "out.xml",
        cwd=tmp_path,
    )
    assert bad_format.returncode == 2
    assert not (tmp_path / "out.xml").exists()

    default_json = tmp_path / "still-json.xml"
    result = cli("run", ROOT / "examples" / "passing.yaml", "--out", default_json, cwd=tmp_path)
    assert result.returncode == 0
    assert json.loads(default_json.read_text(encoding="utf-8"))["schema_version"] == 1


def test_cli_junit_invalid_suite_and_io_error_preserve_existing(tmp_path):
    source = tmp_path / "invalid.json"
    source.write_text("{}", encoding="utf-8")
    existing = tmp_path / "existing.xml"
    existing.write_text("keep-me", encoding="utf-8")
    invalid_result = cli("run", source, "--format", "junit", "--out", existing, cwd=tmp_path)
    assert invalid_result.returncode == 2
    assert existing.read_text(encoding="utf-8") == "keep-me"

    occupied = tmp_path / "occupied"
    occupied.write_text("keep", encoding="utf-8")
    io_result = cli(
        "run",
        ROOT / "examples" / "passing.yaml",
        "--format",
        "junit",
        "--out",
        occupied / "report.xml",
        cwd=tmp_path,
    )
    assert io_result.returncode == 2
    assert occupied.read_text(encoding="utf-8") == "keep"
