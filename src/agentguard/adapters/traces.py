"""Strict offline replay of explicitly selected, synthetic normalized traces."""

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import field_validator, model_validator

from agentguard.contracts import (
    MAX_BYTES,
    AgentResult,
    Case,
    Identifier,
    StrictModel,
    validate_json,
)
from agentguard.loader import ConfigError, _constant, _pairs


class Trace(StrictModel):
    """One completed result, not a session, executable tool or provenance claim."""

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
    def bounded_json(self) -> "Trace":
        validate_json(self.model_dump())
        return self


def load_trace(path: str | Path) -> Trace:
    """Read bounded local JSON; errors never expose the path or input contents."""
    try:
        source = Path(path)
        if source.suffix.lower() != ".json":
            raise ValueError("JSON required")
        with source.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Trace too large")
        payload = json.loads(
            data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant
        )
        validate_json(payload)
        return Trace.model_validate(payload)
    except Exception:
        raise ConfigError("Invalid trace configuration or unreadable file") from None


class TraceAdapter:
    """Replay up to 100 validated traces by case ID, without executing metadata."""

    name = "mock"

    def __init__(self, traces: list[Trace]) -> None:
        try:
            if type(traces) is not list or not 1 <= len(traces) <= 100:
                raise ValueError("Invalid trace collection")
            records = {}
            for trace in traces:
                if not isinstance(trace, Trace):
                    raise ValueError("Expected typed trace")
                copied = Trace.model_validate(trace.model_dump())
                if copied.case_id in records:
                    raise ValueError("Duplicate trace ID")
                records[copied.case_id] = copied.result
            self._results = records
        except Exception:
            raise ConfigError("Invalid trace collection") from None

    def run(self, case: Case) -> AgentResult:
        try:
            return AgentResult.model_validate(self._results[case.id].model_dump())
        except Exception:
            raise ConfigError("Missing or invalid trace result") from None
