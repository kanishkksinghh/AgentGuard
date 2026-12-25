"""Synchronous evaluation orchestration with explicit fail-closed results."""

from collections.abc import Sequence
from time import perf_counter

from agentguard.adapters import Adapter, MockAdapter
from agentguard.contracts import AgentResult, CaseResult, Check, CheckResult, Suite, SuiteReport
from agentguard.evaluators.registry import Registry, default_registry
from agentguard.loader import ConfigError


def _error(check: Check, reason: str) -> CheckResult:
    return CheckResult(
        check_id=check.id, check_type=check.type, status="ERROR", reason_code=reason, evidence={}
    )


def _normalize_selectors(values: Sequence[str] | None) -> set[str] | None:
    if values is None:
        return None
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ConfigError("Invalid case filter")
    selected: set[str] = set()
    for item in values:
        if type(item) is not str or not 1 <= len(item) <= 80:
            raise ConfigError("Invalid case filter")
        selected.add(item)
    return selected if selected else None


def filter_cases(
    suite: Suite,
    *,
    case_ids: Sequence[str] | None = None,
    tags: Sequence[str] | None = None,
) -> Suite:
    """Return a copy of suite containing only matching cases in original order.

    Multiple tags match any listed tag (OR). Combining case_ids and tags keeps
    only cases matching both (AND). Missing case IDs or zero matching cases fail
    closed with ConfigError so typos never produce a vacuous PASS.
    """
    wanted_ids = _normalize_selectors(case_ids)
    wanted_tags = _normalize_selectors(tags)
    if wanted_ids is None and wanted_tags is None:
        return suite
    available_ids = {case.id for case in suite.cases}
    if wanted_ids is not None and not wanted_ids.issubset(available_ids):
        raise ConfigError("Unknown case filter selection")
    selected = [
        case
        for case in suite.cases
        if (wanted_ids is None or case.id in wanted_ids)
        and (wanted_tags is None or any(tag in wanted_tags for tag in case.tags))
    ]
    if not selected:
        raise ConfigError("No cases matched the requested filter")
    return Suite.model_validate(
        {"schema_version": suite.schema_version, "name": suite.name, "cases": selected}
    )


def run_suite(
    suite: Suite,
    adapter: Adapter | None = None,
    registry: Registry | None = None,
    *,
    case_ids: Sequence[str] | None = None,
    tags: Sequence[str] | None = None,
) -> SuiteReport:
    """Validate the complete suite before invoking the trusted adapter once per case."""
    registry = registry if registry is not None else default_registry()
    adapter = adapter if adapter is not None else MockAdapter()
    try:
        suite = Suite.model_validate(suite.model_dump())
        for case in suite.cases:
            for check in case.checks:
                registry.validate(check)
    except Exception:
        raise ConfigError("Invalid suite configuration") from None
    suite = filter_cases(suite, case_ids=case_ids, tags=tags)
    started = perf_counter()
    cases = []
    for case in suite.cases:
        try:
            normalized = adapter.run(case.model_copy(deep=True))
            if not isinstance(normalized, AgentResult):
                raise ValueError("Invalid adapter result")
            result = AgentResult.model_validate(normalized.model_dump())
        except Exception:
            checks = [_error(check, "adapter_error") for check in case.checks]
        else:
            checks = []
            for check in case.checks:
                try:
                    checked = registry.evaluate(
                        check.model_copy(deep=True), result.model_copy(deep=True)
                    )
                    checked = CheckResult.model_validate(checked.model_dump())
                    if checked.check_id != check.id or checked.check_type != check.type:
                        raise ValueError("Evaluator returned incorrect identity")
                except Exception:
                    checked = _error(check, "evaluator_error")
                checks.append(checked)
        status = "PASS"
        if any(check.status == "ERROR" for check in checks):
            status = "ERROR"
        elif any(check.status == "FAIL" for check in checks):
            status = "FAIL"
        cases.append(CaseResult(case_id=case.id, status=status, checks=checks))
    counts = {"pass": 0, "fail": 0, "error": 0, "total": len(cases)}
    for case in cases:
        counts[case.status.lower()] += 1
    return SuiteReport(
        suite_name=suite.name,
        runner_version="0.1.0",
        adapter="mock",
        counts=counts,
        elapsed_ms=(perf_counter() - started) * 1000,
        cases=cases,
    )
