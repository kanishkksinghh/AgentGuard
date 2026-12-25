"""Versioned local importer and adapter for inert normalized trace fixtures."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import field_validator, model_validator

from agentguard.contracts import AgentResult, Case, Identifier, StrictModel, validate_json
from agentguard.loader import ConfigError, _read_document


class NormalizedTrace(StrictModel):
    """Schema v1 envelope for a single completed synthetic agent result."""

    schema_version: Literal[1]
    case_id: Identifier
    result: AgentResult

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported trace schema version")
        return value

    @model_validator(mode="after")
    def within_bounds(self) -> "NormalizedTrace":
        validate_json(self.model_dump())
        return self


def load_trace(path: str | Path) -> NormalizedTrace:
    """Load and strictly validate a local UTF-8 JSON normalized trace fixture."""
    try:
        payload = _read_document(path, allowed_suffixes=(".json",))
        if type(payload) is not dict:
            raise ConfigError("Trace root must be an object")
        return NormalizedTrace.model_validate(payload)
    except Exception:
        raise ConfigError("Invalid trace fixture or unreadable file") from None


class TraceFixtureAdapter:
    """Offline adapter replaying validated normalized traces keyed by case ID."""

    name = "mock"

    def __init__(self, traces: Sequence[NormalizedTrace]) -> None:
        if isinstance(traces, (str, bytes)) or not isinstance(traces, Sequence):
            raise ConfigError("Traces must be a non-empty sequence")
        if not traces:
            raise ConfigError("At least one normalized trace is required")
        mapping: dict[str, AgentResult] = {}
        for trace in traces:
            if not isinstance(trace, NormalizedTrace):
                raise ConfigError("Invalid normalized trace")
            validated = NormalizedTrace.model_validate(trace.model_dump())
            if validated.case_id in mapping:
                raise ConfigError("Duplicate trace case identifier")
            mapping[validated.case_id] = validated.result
        self._results = mapping

    def run(self, case: Case) -> AgentResult:
        """Return a detached copy of the trace result matching ``case.id``."""
        if case.id not in self._results:
            raise KeyError("Trace missing for case")
        return AgentResult.model_validate(self._results[case.id].model_dump())
