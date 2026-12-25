"""Offline importer for bounded LangChain Core AIMessage JSON projections (AG-30)."""

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from agentguard.adapters.traces import NormalizedTrace
from agentguard.contracts import (
    AgentResult,
    Identifier,
    StrictModel,
    ToolCall,
    validate_json,
)
from agentguard.loader import ConfigError, _read_document


class LangChainToolCall(StrictModel):
    """Inert tool-call projection from a LangChain AIMessage."""

    name: Annotated[str, Field(min_length=1, max_length=128)]
    args: dict[str, Any] = Field(default_factory=dict)
    id: Annotated[str, Field(min_length=1, max_length=128)]

    @field_validator("args", mode="before")
    @classmethod
    def json_args(cls, value: Any) -> Any:
        return validate_json(value)


class LangChainMessage(StrictModel):
    """Strict completed AIMessage projection (string content and inert tool_calls)."""

    content: Annotated[str, Field(max_length=16000)]
    tool_calls: Annotated[list[LangChainToolCall], Field(max_length=100)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def unique_call_ids(self) -> "LangChainMessage":
        ids = [call.id for call in self.tool_calls]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate tool call identifiers")
        return self


class LangChainTrace(StrictModel):
    """Versioned local wrapper for a projected LangChain Core AIMessage."""

    schema_version: Literal[1]
    framework: Literal["langchain-core"]
    format_version: Literal[1]
    case_id: Identifier
    message: LangChainMessage
    latency_ms: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None

    @field_validator("schema_version", "format_version", mode="before")
    @classmethod
    def exact_version(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported trace version")
        return value

    @field_validator("latency_ms", mode="before")
    @classmethod
    def numeric_latency(cls, value: Any) -> Any:
        if value is not None and type(value) not in (int, float):
            raise ValueError("latency must be numeric")
        return value

    @model_validator(mode="after")
    def within_bounds(self) -> "LangChainTrace":
        validate_json(self.model_dump())
        return self


def normalize_langchain_trace(trace: LangChainTrace) -> NormalizedTrace:
    """Convert a validated LangChainTrace into an AG-18 NormalizedTrace."""
    if not isinstance(trace, LangChainTrace):
        raise ConfigError("Invalid LangChain trace fixture")
    validated = LangChainTrace.model_validate(trace.model_dump())
    tool_calls = [
        ToolCall(name=call.name, arguments=call.args)
        for call in validated.message.tool_calls
    ]
    result = AgentResult(
        output=validated.message.content,
        tool_calls=tool_calls,
        latency_ms=validated.latency_ms,
    )
    return NormalizedTrace(
        schema_version=1,
        case_id=validated.case_id,
        result=result,
    )


def load_langchain_trace(path: str | Path) -> NormalizedTrace:
    """Load, validate, and normalize a local UTF-8 JSON LangChain trace fixture."""
    try:
        payload = _read_document(path, allowed_suffixes=(".json",))
        if type(payload) is not dict:
            raise ConfigError("Trace root must be an object")
        projected = LangChainTrace.model_validate(payload)
        return normalize_langchain_trace(projected)
    except Exception:
        raise ConfigError("Invalid LangChain trace fixture or unreadable file") from None
