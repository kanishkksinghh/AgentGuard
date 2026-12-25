"""AgentGuard's offline fixture evaluation SDK."""

from agentguard.adapters import Adapter, MockAdapter, Trace, TraceAdapter, load_trace
from agentguard.contracts import (
    AgentResult,
    Case,
    CaseResult,
    Check,
    CheckResult,
    Suite,
    SuiteReport,
    ToolCall,
)
from agentguard.evaluators.base import Evaluator
from agentguard.evaluators.registry import Registry, default_registry
from agentguard.loader import ConfigError, load_suite
from agentguard.runner import run_suite

__version__ = "0.1.0"
__all__ = [
    "Adapter",
    "AgentResult",
    "Case",
    "CaseResult",
    "Check",
    "CheckResult",
    "ConfigError",
    "Evaluator",
    "MockAdapter",
    "Registry",
    "Suite",
    "SuiteReport",
    "ToolCall",
    "Trace",
    "TraceAdapter",
    "load_trace",
    "default_registry",
    "load_suite",
    "run_suite",
]
