"""Bounded offline parser properties; seeds are local to each property."""

import copy
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
import yaml
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from agentguard import load_suite, run_suite
from agentguard.contracts import MAX_BYTES, MAX_DEPTH
from agentguard.loader import ConfigError
from agentguard.reporting import write_json_report

# No global profile, persistent example database, deadlines or suppressed checks.
# Small input bounds control work without a timing threshold that varies by host.
BOUNDED = settings(max_examples=40, database=None, deadline=None, print_blob=True)
TEXT = st.text(alphabet='abcXYZ019 _-\n\t"\\é晴🌍', max_size=24)
NONEMPTY = st.text(alphabet="abcXYZ019 é晴🌍", min_size=1, max_size=24)
KEY = st.text(alphabet="abcXYZ019_", min_size=1, max_size=8)
SCALAR = st.one_of(st.none(), st.booleans(), st.integers(-1000, 1000), TEXT)


def json_values(depth):
    """Explicit recursion depth and branching caps, independent of shrinking."""
    if depth == 0:
        return SCALAR
    child = json_values(depth - 1)
    return st.one_of(
        SCALAR,
        st.lists(child, max_size=2),
        st.dictionaries(KEY, child, max_size=2),
    )


ARGUMENTS = st.dictionaries(KEY, json_values(2), max_size=2)


@st.composite
def suites(draw):
    cases = []
    for index in range(draw(st.integers(1, 3))):
        output = draw(TEXT)
        calls = draw(
            st.lists(st.fixed_dictionaries({"name": NONEMPTY, "arguments": ARGUMENTS}), max_size=3)
        )
        cases.append(
            {
                "id": f"case-{index}",
                "input": draw(NONEMPTY),
                "mock_result": {
                    "output": output,
                    "tool_calls": calls,
                    "latency_ms": draw(st.one_of(st.none(), st.integers(0, 1000))),
                },
                "checks": [
                    {"id": "text", "type": "contains", "params": {"text": draw(NONEMPTY)}},
                    {"id": "calls", "type": "max_tool_calls", "params": {"limit": 3}},
                    {"id": "latency", "type": "max_latency_ms", "params": {"limit": 1000}},
                ],
            }
        )
    return {"schema_version": 1, "name": draw(NONEMPTY), "cases": cases}


def encode(value, suffix):
    if suffix == ".json":
        return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False).encode("utf-8")


def rejected(data, suffix):
    """Exercise the public loader, including its fixed error/log privacy boundary."""
    assert len(data) <= MAX_BYTES + 1
    stdout, stderr = StringIO(), StringIO()
    with TemporaryDirectory(prefix="ag23-") as folder:
        path = Path(folder) / ("synthetic" + suffix)
        path.write_bytes(data)
        with redirect_stdout(stdout), redirect_stderr(stderr):
            with pytest.raises(ConfigError) as error:
                load_suite(path)
        assert str(error.value) == "Invalid suite configuration or unreadable file"
        assert error.value.__suppress_context__
        assert stdout.getvalue() == stderr.getvalue() == ""


@seed(2301)
@BOUNDED
@given(suites())
def test_generated_suites_json_yaml_round_trip(value):
    with TemporaryDirectory(prefix="ag23-") as folder:
        documents = []
        for suffix in (".json", ".yaml"):
            data = encode(value, suffix)
            assert len(data) < 32768
            path = Path(folder) / ("suite" + suffix)
            path.write_bytes(data)
            suite = load_suite(path)
            documents.append(suite.model_dump())
            assert [case.id for case in suite.cases] == [case["id"] for case in value["cases"]]
            for expected, actual in zip(value["cases"], suite.cases, strict=True):
                assert actual.input == expected["input"]
                assert actual.mock_result.output == expected["mock_result"]["output"]
                assert [call.model_dump() for call in actual.mock_result.tool_calls] == expected[
                    "mock_result"
                ]["tool_calls"]
                assert [check.id for check in actual.checks] == ["text", "calls", "latency"]
        assert documents[0] == documents[1]


CORRUPTIONS = (
    "version",
    "missing_cases",
    "missing_output",
    "extra_field",
    "duplicate_case",
    "duplicate_check",
    "unknown_check",
    "extra_param",
    "bool_limit",
    "wrong_arguments",
)


@seed(2302)
@BOUNDED
@given(suites())
def test_each_corruption_rejects_in_both_formats(value):
    # Apply every mutation to every generated suite, never rely on random sampling
    # to happen to exercise a particular invalidity category.
    for corruption in CORRUPTIONS:
        invalid = copy.deepcopy(value)
        case = invalid["cases"][0]
        if corruption == "version":
            invalid["schema_version"] = True
        elif corruption == "missing_cases":
            del invalid["cases"]
        elif corruption == "missing_output":
            del case["mock_result"]["output"]
        elif corruption == "extra_field":
            case["private_extra"] = "SYNTHETIC_PRIVATE_MARKER"
        elif corruption == "duplicate_case":
            invalid["cases"].append(copy.deepcopy(case))
        elif corruption == "duplicate_check":
            case["checks"].append(copy.deepcopy(case["checks"][0]))
        elif corruption == "unknown_check":
            case["checks"][0]["type"] = "unknown_check"
        elif corruption == "extra_param":
            case["checks"][0]["params"]["extra"] = "SYNTHETIC_PRIVATE_MARKER"
        elif corruption == "bool_limit":
            case["checks"][1]["params"]["limit"] = False
        else:
            case["mock_result"]["tool_calls"] = [{"name": "inert", "arguments": []}]
        for suffix in (".json", ".yaml"):
            rejected(encode(invalid, suffix), suffix)


@seed(2303)
@BOUNDED
@given(key=KEY, value=NONEMPTY)
def test_nested_duplicate_keys_and_yaml_aliases_reject(key, value):
    # Embed duplicates in otherwise valid input so rejection cannot be explained
    # by a missing suite field. Serialize duplicate occurrences as text explicitly.
    document = {
        "schema_version": 1,
        "name": "synthetic",
        "cases": [
            {
                "id": "case",
                "input": "inert",
                "mock_result": {"output": "ok", "tool_calls": [{"name": "inert", "arguments": {}}]},
                "checks": [{"id": "check", "type": "contains", "params": {"text": "ok"}}],
            }
        ],
    }
    pair = json.dumps(key) + ": " + json.dumps(value)
    text = json.dumps(document).replace(
        '"arguments": {}', '"arguments": {' + pair + ", " + pair + "}"
    )
    assert json.loads(text)["cases"][0]["mock_result"]["tool_calls"][0]["arguments"] == {key: value}
    rejected(text.encode(), ".json")
    text = yaml.safe_dump(document, sort_keys=False)
    line = f"          {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
    duplicate = "arguments:\n" + line + "\n" + line
    duplicated = text.replace("arguments: {}", duplicate)
    assert yaml.safe_load(duplicated)["cases"][0]["mock_result"]["tool_calls"][0]["arguments"] == {
        key: value
    }
    rejected(duplicated.encode(), ".yaml")
    # Both alias occurrences live in an otherwise valid arguments object.
    alias = "arguments:\n          first: &synthetic [1]\n          second: *synthetic"
    rejected(text.replace("arguments: {}", alias).encode(), ".yaml")


@seed(2304)
@BOUNDED
@given(depth=st.integers(MAX_DEPTH + 1, MAX_DEPTH + 8), leaf=SCALAR)
def test_overdeep_nested_arguments_reject(depth, leaf):
    value = leaf
    for _ in range(depth):
        value = [value]
    document = {
        "schema_version": 1,
        "name": "synthetic",
        "cases": [
            {
                "id": "case",
                "input": "inert",
                "mock_result": {
                    "output": "ok",
                    "tool_calls": [{"name": "inert", "arguments": {"deep": value}}],
                },
                "checks": [{"id": "check", "type": "contains", "params": {"text": "ok"}}],
            }
        ],
    }
    for suffix in (".json", ".yaml"):
        rejected(encode(document, suffix), suffix)


@seed(2305)
@BOUNDED
@given(tail=st.binary(max_size=128))
def test_malformed_encoding_and_truncated_documents_reject(tail):
    for suffix in (".json", ".yaml"):
        rejected(b"\xff" + tail, suffix)
    rejected(b'{"schema_version":1,"private":"' + tail.hex().encode(), ".json")


@seed(2306)
@BOUNDED
@given(argument=ARGUMENTS, extra=TEXT)
def test_generated_replay_preserves_verdicts_and_redaction(argument, extra):
    marker = "SYNTHETIC_PRIVATE_MARKER"
    cases = []
    for case_id, check in [
        ("pass", {"id": "check", "type": "contains", "params": {"text": marker}}),
        ("fail", {"id": "check", "type": "contains", "params": {"text": "ABSENT_TOKEN"}}),
        ("error", {"id": "check", "type": "max_latency_ms", "params": {"limit": 1}}),
    ]:
        cases.append(
            {
                "id": case_id,
                "input": marker,
                "mock_result": {
                    "output": marker + extra,
                    "tool_calls": [
                        {
                            "name": "inert_tool",
                            "arguments": {"private": marker, "generated": argument},
                        }
                    ],
                },
                "checks": [check],
            }
        )
    document = {"schema_version": 1, "name": "synthetic", "cases": cases}
    with TemporaryDirectory(prefix="ag23-") as folder:
        path = Path(folder) / "suite.json"
        path.write_bytes(encode(document, ".json"))
        with (
            patch("socket.socket", side_effect=AssertionError("Network forbidden")) as network,
            patch("subprocess.Popen", side_effect=AssertionError("Process forbidden")) as process,
            patch("os.system", side_effect=AssertionError("Tool execution forbidden")) as tool,
        ):
            report = run_suite(load_suite(path))
        network.assert_not_called()
        process.assert_not_called()
        tool.assert_not_called()
        assert [case.status for case in report.cases] == ["PASS", "FAIL", "ERROR"]
        assert report.counts == {"pass": 1, "fail": 1, "error": 1, "total": 3}
        assert report.cases[2].checks[0].reason_code == "latency_missing"
        target = Path(folder) / "report.json"
        write_json_report(report, target)
        text = target.read_text(encoding="utf-8")
        for private in (marker, "inert_tool", "ABSENT_TOKEN", "generated"):
            assert private not in text


@seed(2307)
@BOUNDED
@given(argument=ARGUMENTS)
def test_nonfinite_values_in_nested_arguments_reject(argument):
    for number in (float("nan"), float("inf"), float("-inf")):
        document = {
            "schema_version": 1,
            "name": "synthetic",
            "cases": [
                {
                    "id": "case",
                    "input": "inert",
                    "mock_result": {
                        "output": "ok",
                        "tool_calls": [
                            {
                                "name": "inert",
                                "arguments": {"generated": argument, "invalid": [number]},
                            }
                        ],
                    },
                    "checks": [{"id": "check", "type": "contains", "params": {"text": "ok"}}],
                }
            ],
        }
        rejected(json.dumps(document, allow_nan=True).encode(), ".json")
        rejected(yaml.safe_dump(document, sort_keys=False).encode(), ".yaml")
