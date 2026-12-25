"""Versioned, deterministic, redacted regression snapshots (ADR-0004)."""

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agentguard.contracts import (
    MAX_BYTES,
    RegressionSnapshot,
    SnapshotCase,
    SnapshotCaseCheck,
    SuiteReport,
    validate_json,
)

SNAPSHOT_FORMAT_VERSION = 1
SUPPORTED_SNAPSHOT_VERSIONS = (1,)

# Registry of explicit, pure, lossless (from_version, to_version) migration steps.
_MIGRATIONS: dict[tuple[int, int], Callable[[dict[str, Any]], dict[str, Any]]] = {}


class SnapshotError(ValueError):
    """A regression snapshot could not be created, migrated, loaded, or written."""


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SnapshotError("Duplicate mapping key.")
        result[key] = value
    return result


def _constant(_: str) -> Any:
    raise SnapshotError("Non-finite JSON number.")


def _encode_snapshot(snapshot: RegressionSnapshot) -> bytes:
    payload = snapshot.model_dump(mode="json", by_alias=True)
    text = (
        json.dumps(
            payload,
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_BYTES:
        raise SnapshotError("Snapshot exceeds size limit.")
    return encoded


def create_snapshot(report: SuiteReport) -> RegressionSnapshot:
    """Create a deterministic, redacted RegressionSnapshot from a validated SuiteReport."""
    if not isinstance(report, SuiteReport):
        raise SnapshotError("Invalid suite report for snapshot.")
    try:
        validated = SuiteReport.model_validate(report.model_dump())
        cases = [
            SnapshotCase(
                case_id=case.case_id,
                status=case.status,
                checks=[
                    SnapshotCaseCheck(
                        check_id=check.check_id,
                        check_type=check.check_type,
                        status=check.status,
                        reason_code=check.reason_code,
                    )
                    for check in case.checks
                ],
            )
            for case in validated.cases
        ]
        return RegressionSnapshot(
            snapshot_version=SNAPSHOT_FORMAT_VERSION,
            report_schema_version=validated.schema_version,
            suite_name=validated.suite_name,
            adapter=validated.adapter,
            counts=dict(validated.counts),
            cases=cases,
        )
    except SnapshotError:
        raise
    except Exception:
        raise SnapshotError("Invalid suite report for snapshot.") from None


def write_snapshot(snapshot: RegressionSnapshot, path: str | Path) -> Path:
    """Serialize and atomically write a RegressionSnapshot as deterministic UTF-8 JSON."""
    if not isinstance(snapshot, RegressionSnapshot):
        raise SnapshotError("Invalid regression snapshot.")
    temporary: Path | None = None
    try:
        validated = RegressionSnapshot.model_validate(snapshot.model_dump())
        encoded = _encode_snapshot(validated)
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".agentguard-snapshot-",
            suffix=".tmp",
            dir=destination.parent,
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        return destination
    except SnapshotError:
        raise
    except Exception:
        raise SnapshotError("Snapshot write failed.") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def load_snapshot(path: str | Path) -> RegressionSnapshot:
    """Load and strictly validate a RegressionSnapshot from a bounded UTF-8 .json file."""
    source = Path(path)
    if source.suffix.lower() != ".json":
        raise SnapshotError("Unsupported snapshot format.")
    try:
        with source.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise SnapshotError("Snapshot exceeds size limit.")
        text = data.decode("utf-8")
        payload = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
        validate_json(payload)
        if type(payload) is not dict:
            raise SnapshotError("Invalid regression snapshot.")
        return RegressionSnapshot.model_validate(payload)
    except SnapshotError:
        raise
    except Exception:
        raise SnapshotError("Invalid or unsupported regression snapshot.") from None


def migrate_snapshot(
    snapshot: RegressionSnapshot | dict[str, Any],
    *,
    target_version: int = SNAPSHOT_FORMAT_VERSION,
) -> RegressionSnapshot:
    """Explicitly migrate a validated snapshot payload to target_version without fabrication."""
    if type(target_version) is not int or target_version not in SUPPORTED_SNAPSHOT_VERSIONS:
        raise SnapshotError("Unsupported target snapshot version.")
    try:
        if isinstance(snapshot, RegressionSnapshot):
            data = RegressionSnapshot.model_validate(snapshot.model_dump()).model_dump(mode="json")
        elif type(snapshot) is dict:
            validate_json(snapshot)
            data = dict(snapshot)
        else:
            raise SnapshotError("Invalid snapshot for migration.")

        source_version = data.get("snapshot_version")
        if type(source_version) is not int or source_version not in SUPPORTED_SNAPSHOT_VERSIONS:
            raise SnapshotError("Unsupported source snapshot version.")
        if source_version > target_version:
            raise SnapshotError("Snapshot downgrade is not supported.")

        current = source_version
        while current < target_version:
            step = _MIGRATIONS.get((current, current + 1))
            if step is None:
                raise SnapshotError("Unsupported snapshot migration path.")
            data = step(data)
            current += 1

        return RegressionSnapshot.model_validate(data)
    except SnapshotError:
        raise
    except Exception:
        raise SnapshotError("Invalid snapshot for migration.") from None
