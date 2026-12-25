"""Export fidelity and Python-only report validation boundaries."""

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import ValidationError
from referencing import Registry

from agentguard import SuiteReport, load_suite, run_suite

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "report_export", ROOT / "tools/export_report_schema.py"
)
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


@pytest.fixture(scope="module")
def schema_validator():
    schema = json.loads((ROOT / "schemas/suite-report-v1.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    # An explicit empty registry has no external-resource retrieval callback.
    # The artifact's local definitions resolve without network access.
    return Draft202012Validator(schema, registry=Registry())


def test_committed_schema_matches_repeated_export():
    actual = (ROOT / "schemas/suite-report-v1.schema.json").read_bytes()
    assert actual == exporter.schema_bytes() == exporter.schema_bytes()
    assert json.loads(actual) == SuiteReport.model_json_schema()
    assert actual.endswith(b"\n") and b"\r" not in actual


def test_real_export_command_is_reproducible_outside_checkout(tmp_path):
    project = tmp_path / "synthetic project"
    tools = project / "tools"
    tools.mkdir(parents=True)
    script = tools / "export_report_schema.py"
    script.write_bytes((ROOT / "tools/export_report_schema.py").read_bytes())
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    expected = (ROOT / "schemas/suite-report-v1.schema.json").read_bytes()
    for _ in range(2):
        completed = subprocess.run(
            [sys.executable, str(script)],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            timeout=20,
            check=True,
        )
        assert completed.stdout == completed.stderr == b""
        actual = (project / "schemas/suite-report-v1.schema.json").read_bytes()
        assert actual == expected
        assert str(project).encode() not in actual


def test_schema_contract_and_local_references():
    schema = json.loads(exporter.schema_bytes())
    assert schema["properties"]["schema_version"]["const"] == 1
    assert {"suite_name", "runner_version", "counts", "cases", "elapsed_ms"} <= set(
        schema["required"]
    )
    for definition in ["CaseResult", "CheckResult"]:
        assert schema["$defs"][definition]["properties"]["status"]["enum"] == [
            "PASS",
            "FAIL",
            "ERROR",
        ]
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "$ref" in node:
                assert node["$ref"].startswith("#/")
                resolved = schema
                for part in node["$ref"][2:].split("/"):
                    resolved = resolved[part.replace("~1", "/").replace("~0", "~")]
                assert isinstance(resolved, dict)
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


@pytest.mark.parametrize("example", ["passing", "failing", "error"])
def test_all_example_reports_accepted_by_model_and_schema(example, schema_validator):
    report = run_suite(load_suite(ROOT / "examples" / (example + ".yaml")))
    schema_validator.validate(report.model_dump())
    assert SuiteReport.model_validate(report.model_dump()).model_dump() == report.model_dump()


@pytest.mark.parametrize(
    "mutation",
    [
        "required_root",
        "required_case",
        "required_check",
        "case_status",
        "check_status",
        "version",
        "bool_version",
        "extra_root",
        "negative_elapsed",
        "empty_cases",
    ],
)
def test_schema_rejects_structural_violations(mutation, schema_validator):
    data = run_suite(load_suite(ROOT / "examples/passing.yaml")).model_dump()
    if mutation == "required_root":
        del data["suite_name"]
    elif mutation == "required_case":
        del data["cases"][0]["case_id"]
    elif mutation == "required_check":
        del data["cases"][0]["checks"][0]["check_id"]
    elif mutation == "case_status":
        data["cases"][0]["status"] = "UNKNOWN"
    elif mutation == "check_status":
        data["cases"][0]["checks"][0]["status"] = "UNKNOWN"
    elif mutation == "version":
        data["schema_version"] = 2
    elif mutation == "bool_version":
        data["schema_version"] = True
    elif mutation == "extra_root":
        data["unexpected"] = 1
    elif mutation == "negative_elapsed":
        data["elapsed_ms"] = -1
    else:
        data["cases"] = []
    with pytest.raises(SchemaValidationError):
        schema_validator.validate(data)


@pytest.mark.parametrize(
    "mutation",
    ["counts", "aggregate", "duplicate_cases", "duplicate_checks", "float_version", "evidence"],
)
def test_structural_schema_does_not_replace_python_validators(mutation, schema_validator):
    data = run_suite(load_suite(ROOT / "examples/passing.yaml")).model_dump()
    if mutation == "counts":
        data["counts"]["total"] = 9
    elif mutation == "aggregate":
        data["cases"][0]["checks"][0]["status"] = "FAIL"
    elif mutation == "duplicate_cases":
        data["cases"].append(copy.deepcopy(data["cases"][0]))
        data["counts"]["pass"] = data["counts"]["total"] = 2
    elif mutation == "duplicate_checks":
        data["cases"][0]["checks"].append(copy.deepcopy(data["cases"][0]["checks"][0]))
    elif mutation == "float_version":
        data["schema_version"] = 1.0
    else:
        data["cases"][0]["checks"][0]["evidence"] = {"content": "SYNTHETIC_PRIVATE_MARKER"}
    schema_validator.validate(data)
    with pytest.raises(ValidationError):
        SuiteReport.model_validate(data)


@pytest.mark.parametrize(
    "mutation",
    ["status", "version", "counts", "aggregate", "duplicate_cases", "duplicate_checks", "required"],
)
def test_model_still_rejects_invalid_reports(mutation):
    data = run_suite(load_suite(ROOT / "examples/passing.yaml")).model_dump()
    if mutation == "status":
        data["cases"][0]["checks"][0]["status"] = "UNKNOWN"
    elif mutation == "version":
        data["schema_version"] = True
    elif mutation == "counts":
        data["counts"]["total"] = 9
    elif mutation == "aggregate":
        data["cases"][0]["checks"][0]["status"] = "FAIL"
    elif mutation == "duplicate_cases":
        data["cases"].append(copy.deepcopy(data["cases"][0]))
        data["counts"]["pass"] = data["counts"]["total"] = 2
    elif mutation == "duplicate_checks":
        data["cases"][0]["checks"].append(copy.deepcopy(data["cases"][0]["checks"][0]))
    else:
        del data["suite_name"]
    with pytest.raises(ValidationError):
        SuiteReport.model_validate(data)
