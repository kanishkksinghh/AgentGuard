"""Export a versioned editor schema for the built-in suite checks."""

import copy
import json
from pathlib import Path

from agentguard.contracts import Suite
from agentguard.evaluators import default_registry

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "schemas" / "suite-v1.schema.json"


def parameter_schemas() -> dict[str, dict]:
    """Explicit structural equivalents of the built-in parameter validators."""
    text = {"type": "string", "minLength": 1, "maxLength": 16000}
    names = {
        "type": "array",
        "minItems": 1,
        "maxItems": 100,
        "uniqueItems": True,
        "items": {"type": "string", "minLength": 1, "maxLength": 128},
    }
    allowed = copy.deepcopy(names)
    allowed["minItems"] = 0
    sequence_names = {
        "type": "array",
        "minItems": 1,
        "maxItems": 100,
        "items": {"type": "string", "minLength": 1, "maxLength": 128},
    }
    sequence_mode = {
        "type": "string",
        "enum": ["contiguous", "exact", "subsequence"],
    }
    values = {
        "contains": ("text", text),
        "exact_match": ("text", {"type": "string", "minLength": 0, "maxLength": 16000}),
        "required_tools": ("names", names),
        "allowed_tools": ("names", allowed),
        "forbidden_tools": ("names", names),
        "no_canary": ("value", text),
        "max_tool_calls": ("limit", {"type": "integer", "minimum": 0, "maximum": 2**63 - 1}),
        "max_latency_ms": ("limit", {"type": "number", "minimum": 0}),
    }
    schemas = {
        name: {
            "type": "object",
            "additionalProperties": False,
            "required": [key],
            "properties": {key: copy.deepcopy(value)},
        }
        for name, (key, value) in values.items()
    }
    schemas["tool_sequence"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["names", "mode"],
        "properties": {
            "names": sequence_names,
            "mode": sequence_mode,
        },
    }
    if set(schemas) != set(default_registry().types):
        raise ValueError("Update the suite schema for changed built-in checks")
    return schemas


def build_schema() -> dict:
    """Preserve Suite's structural constraints and narrow Check to built-in variants."""
    schema = Suite.model_json_schema()
    identifier = schema["$defs"]["Check"]["properties"]["id"]
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$defs"]["Check"] = {
        "title": "Built-in Check",
        "oneOf": [
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "type", "params"],
                "properties": {
                    "id": copy.deepcopy(identifier),
                    "type": {"const": name},
                    "params": params,
                },
            }
            for name, params in sorted(parameter_schemas().items())
        ],
    }
    return schema


def schema_bytes() -> bytes:
    return (
        json.dumps(build_schema(), ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
        + "\n"
    ).encode("utf-8")


def main() -> None:
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    DESTINATION.write_bytes(schema_bytes())


if __name__ == "__main__":
    main()
