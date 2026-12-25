"""Bounded JSON/YAML loading without executing fixture content."""

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from agentguard.contracts import MAX_BYTES, MAX_DEPTH, Suite, validate_json

if TYPE_CHECKING:
    from agentguard.evaluators.registry import Registry


class ConfigError(ValueError):
    """A safe configuration error containing no fixture or parser details."""


class _SafeLoader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise ConfigError("YAML aliases are not allowed")
        self._depth = getattr(self, "_depth", -1) + 1
        if self._depth > MAX_DEPTH:
            raise ConfigError("Configuration nesting exceeds limit")
        try:
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[str, Any]:
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if type(key) is not str or key in result:
                raise ConfigError("Invalid or duplicate mapping key")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError("Duplicate mapping key")
        result[key] = value
    return result


def _constant(_: str) -> Any:
    raise ConfigError("Non-finite JSON number")


def _read_document(path: str | Path, *, allowed_suffixes: tuple[str, ...]) -> Any:
    """Read a bounded UTF-8 JSON or YAML document without executing fixture content."""
    source = Path(path)
    if source.suffix.lower() not in allowed_suffixes:
        raise ConfigError("Unsupported configuration format")
    with source.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ConfigError("Configuration exceeds size limit")
    text = data.decode("utf-8")
    if source.suffix.lower() == ".json":
        payload = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    else:
        payload = yaml.load(text, Loader=_SafeLoader)
    validate_json(payload)
    return payload


def load_suite(path: str | Path, registry: "Registry | None" = None) -> Suite:
    """Load and validate a suite, including check parameters, before execution."""
    try:
        payload = _read_document(path, allowed_suffixes=(".json", ".yaml", ".yml"))
        suite = Suite.model_validate(payload)
        if registry is None:
            from agentguard.evaluators.registry import default_registry

            registry = default_registry()
        for case in suite.cases:
            for check in case.checks:
                registry.validate(check)
        return suite
    except Exception:
        raise ConfigError("Invalid suite configuration or unreadable file") from None
