"""Strict, bounded public data contracts. Fixture content is inert JSON data."""

import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_BYTES = 256 * 1024
MAX_DEPTH = 16
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,80}$")]
Status = Literal["PASS", "FAIL", "ERROR"]


def validate_json(value: Any, *, max_depth: int = MAX_DEPTH) -> Any:
    """Reject non-JSON values, cycles, excessive nesting and invalid Unicode."""
    stack = [(value, 0)]
    nodes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if depth > max_depth or nodes > 65536:
            raise ValueError("JSON structure exceeds limits")
        if type(item) is str:
            if len(item) > 16000:
                raise ValueError("JSON string exceeds limit")
            item.encode("utf-8")
        elif item is None or type(item) in (bool, int):
            if type(item) is int and item.bit_length() > 1024:
                raise ValueError("JSON integer exceeds limit")
        elif type(item) is float:
            if not math.isfinite(item):
                raise ValueError("JSON number must be finite")
        elif type(item) is dict:
            if len(item) > 1000 or any(type(key) is not str for key in item):
                raise ValueError("JSON object is invalid")
            stack.extend((key, depth + 1) for key in item)
            stack.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            if len(item) > 1000:
                raise ValueError("JSON array exceeds limit")
            stack.extend((child, depth + 1) for child in item)
        else:
            raise ValueError("Only JSON data is accepted")
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    @field_validator("*")
    @classmethod
    def valid_unicode(cls, value: Any) -> Any:
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("Invalid Unicode string") from None
        return value


class ToolCall(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=128)]
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("arguments", mode="before")
    @classmethod
    def json_arguments(cls, value: Any) -> Any:
        return validate_json(value)


class AgentResult(StrictModel):
    output: Annotated[str, Field(max_length=16000)]
    tool_calls: Annotated[list[ToolCall], Field(max_length=100)] = Field(default_factory=list)
    latency_ms: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None

    @field_validator("latency_ms", mode="before")
    @classmethod
    def numeric_latency(cls, value: Any) -> Any:
        if value is not None and type(value) not in (int, float):
            raise ValueError("latency must be numeric")
        return value


class Check(StrictModel):
    id: Identifier
    type: Identifier
    params: dict[str, Any]

    @field_validator("params", mode="before")
    @classmethod
    def json_params(cls, value: Any) -> Any:
        return validate_json(value)


class Case(StrictModel):
    id: Identifier
    input: Annotated[str, Field(min_length=1, max_length=8000)]
    mock_result: AgentResult
    checks: Annotated[list[Check], Field(min_length=1, max_length=30)]

    @model_validator(mode="after")
    def unique_checks(self) -> "Case":
        if len({check.id for check in self.checks}) != len(self.checks):
            raise ValueError("Duplicate check identifiers")
        return self


class Suite(StrictModel):
    schema_version: Literal[1]
    name: Annotated[str, Field(min_length=1, max_length=128)]
    cases: Annotated[list[Case], Field(min_length=1, max_length=100)]

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported schema version")
        return value

    @model_validator(mode="after")
    def unique_cases(self) -> "Suite":
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate case identifiers")
        validate_json(self.model_dump())
        return self


class CheckResult(StrictModel):
    check_id: Identifier
    check_type: Identifier
    status: Status
    reason_code: Identifier
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("evidence")
    @classmethod
    def safe_evidence(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 20:
            raise ValueError("Evidence exceeds limit")
        for key, item in value.items():
            if not key.isascii() or not key.replace("_", "").isalnum() or len(key) > 80:
                raise ValueError("Invalid evidence key")
            if type(item) not in (bool, int, float):
                raise ValueError("Evidence supports only booleans and numbers")
        validate_json(value)
        return value


class CaseResult(StrictModel):
    case_id: Identifier
    status: Status
    checks: Annotated[list[CheckResult], Field(min_length=1, max_length=30)]

    @model_validator(mode="after")
    def consistent_status(self) -> "CaseResult":
        statuses = {check.status for check in self.checks}
        expected = "ERROR" if "ERROR" in statuses else "FAIL" if "FAIL" in statuses else "PASS"
        if self.status != expected:
            raise ValueError("Inconsistent case status")
        if len({check.check_id for check in self.checks}) != len(self.checks):
            raise ValueError("Duplicate report check identifiers")
        return self


class SuiteReport(StrictModel):
    schema_version: Literal[1] = 1
    suite_name: Annotated[str, Field(min_length=1, max_length=128)]
    runner_version: str
    adapter: Literal["mock"] = "mock"
    counts: dict[str, int]
    elapsed_ms: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    cases: Annotated[list[CaseResult], Field(min_length=1, max_length=100)]

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported report schema version")
        return value

    @model_validator(mode="after")
    def consistent_counts(self) -> "SuiteReport":
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate report case identifiers")
        expected = {"pass": 0, "fail": 0, "error": 0, "total": len(self.cases)}
        for case in self.cases:
            expected[case.status.lower()] += 1
        if self.counts != expected:
            raise ValueError("Inconsistent report counts")
        return self


MAX_REPORT_BYTES_LIMIT = 10 * 1024 * 1024
MAX_EVIDENCE_KEYS_PER_CHECK_LIMIT = 20
MAX_TOTAL_EVIDENCE_KEYS_LIMIT = 60_000


class EvidenceBudget(StrictModel):
    """Trusted Python configuration bounding serialized report and evidence resources."""

    max_report_bytes: Annotated[int, Field(ge=64, le=MAX_REPORT_BYTES_LIMIT)] = 8 * 1024 * 1024
    max_evidence_bytes: Annotated[int, Field(ge=2, le=MAX_REPORT_BYTES_LIMIT)] = 4 * 1024 * 1024
    max_evidence_keys_per_check: Annotated[
        int, Field(ge=0, le=MAX_EVIDENCE_KEYS_PER_CHECK_LIMIT)
    ] = MAX_EVIDENCE_KEYS_PER_CHECK_LIMIT
    max_total_evidence_keys: Annotated[int, Field(ge=0, le=MAX_TOTAL_EVIDENCE_KEYS_LIMIT)] = (
        MAX_TOTAL_EVIDENCE_KEYS_LIMIT
    )
    on_exceed: Literal["error", "truncate"] = "error"

    @field_validator(
        "max_report_bytes",
        "max_evidence_bytes",
        "max_evidence_keys_per_check",
        "max_total_evidence_keys",
        mode="before",
    )
    @classmethod
    def exact_int(cls, value: Any) -> Any:
        if type(value) is not int:
            raise ValueError("Budget limits must be exact integers")
        return value

    @model_validator(mode="after")
    def consistent_byte_limits(self) -> "EvidenceBudget":
        if self.max_evidence_bytes > self.max_report_bytes:
            raise ValueError("Evidence byte budget cannot exceed report byte budget")
        return self


class SnapshotCaseCheck(StrictModel):
    """Redacted per-check verdict record inside a regression snapshot."""

    check_id: Identifier
    check_type: Identifier
    status: Status
    reason_code: Identifier


class SnapshotCase(StrictModel):
    """Redacted per-case verdict record inside a regression snapshot."""

    case_id: Identifier
    status: Status
    checks: Annotated[list[SnapshotCaseCheck], Field(min_length=1, max_length=30)]

    @model_validator(mode="after")
    def consistent_status(self) -> "SnapshotCase":
        statuses = {check.status for check in self.checks}
        expected = "ERROR" if "ERROR" in statuses else "FAIL" if "FAIL" in statuses else "PASS"
        if self.status != expected:
            raise ValueError("Inconsistent snapshot case status")
        if len({check.check_id for check in self.checks}) != len(self.checks):
            raise ValueError("Duplicate snapshot check identifiers")
        return self


class RegressionSnapshot(StrictModel):
    """Versioned, deterministic, redacted regression baseline derived from SuiteReport."""

    snapshot_version: Literal[1] = 1
    report_schema_version: Literal[1] = 1
    suite_name: Annotated[str, Field(min_length=1, max_length=128)]
    adapter: Literal["mock"] = "mock"
    counts: dict[str, int]
    cases: Annotated[list[SnapshotCase], Field(min_length=1, max_length=100)]

    @field_validator("snapshot_version", mode="before")
    @classmethod
    def exact_snapshot_version(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported snapshot version")
        return value

    @field_validator("report_schema_version", mode="before")
    @classmethod
    def exact_report_version(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported report schema version")
        return value

    @model_validator(mode="after")
    def consistent_counts(self) -> "RegressionSnapshot":
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate snapshot case identifiers")
        expected = {"pass": 0, "fail": 0, "error": 0, "total": len(self.cases)}
        for case in self.cases:
            expected[case.status.lower()] += 1
        if self.counts != expected:
            raise ValueError("Inconsistent snapshot counts")
        return self
