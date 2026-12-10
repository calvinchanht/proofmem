"""Trusted gateway binding and runtime discovery for local host orchestration."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .admin import doctor
from .gateway_adapter import SUPPORTED_OPERATIONS, invoke
from .ownership import bind_store_owner, normalize_owner_agent_id

BINDING_VERSION = "proofmem-host-gateway-binding-v1"
DEFAULT_RUNTIME_NAME = "proofmem.sqlite3"
CURRENT_POINTER_NAME = "current.txt"
DEPLOYMENT_MANIFEST_NAME = "DEPLOYMENT_MANIFEST.json"

DoctorFunction = Callable[[str | Path], dict[str, Any]]
InvokeFunction = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class RuntimeDiscovery:
    """Server-owned deployment and runtime discovery evidence."""

    deployment_root: Path
    release_path: Path
    release_name: str
    manifest_path: Path
    database_path: Path
    database_sha256: str
    doctor_report: dict[str, Any]

    def public_evidence(self) -> dict[str, Any]:
        """Return path-minimized evidence suitable for durable reports."""
        return {
            "binding_version": BINDING_VERSION,
            "release_name": self.release_name,
            "manifest_present": self.manifest_path.is_file(),
            "runtime_name": self.database_path.name,
            "runtime_sha256": self.database_sha256,
            "doctor_ok": bool(self.doctor_report.get("ok")),
            "applied_migrations": list(self.doctor_report.get("applied_migrations") or []),
        }


@dataclass(frozen=True)
class DispatchEvidence:
    """Path-free evidence for one exact trusted gateway dispatch."""

    operation: str
    request_id: str
    arguments_sha256: str
    response_status: str


@dataclass
class TrustedGatewayLifecycleClient:
    """Doctor-gated lifecycle client over the trusted gateway adapter."""

    database_path: Path
    owner_agent_id: str
    doctor_fn: DoctorFunction = doctor
    invoke_fn: InvokeFunction = invoke
    dispatches: list[DispatchEvidence] = field(default_factory=list)
    _doctor_report: dict[str, Any] | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.database_path = Path(self.database_path).resolve()
        self.owner_agent_id = normalize_owner_agent_id(self.owner_agent_id)

    @property
    def doctor_report(self) -> dict[str, Any] | None:
        return self._doctor_report

    def verify_runtime(self) -> dict[str, Any]:
        """Fail closed unless the selected server-owned database passes doctor."""
        if not self.database_path.is_file():
            raise FileNotFoundError(f"runtime database missing: {self.database_path.name}")
        bind_store_owner(self.database_path, self.owner_agent_id)
        report = self.doctor_fn(self.database_path)
        if not report.get("ok"):
            raise RuntimeError("runtime doctor gate failed")
        self._doctor_report = report
        return report

    def call(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dispatch one exact lifecycle call through ``gateway_adapter.invoke``."""
        if operation not in SUPPORTED_OPERATIONS:
            raise ValueError("unsupported lifecycle operation")
        if not isinstance(arguments, dict):
            raise ValueError("lifecycle arguments must be an object")
        if self._doctor_report is None:
            self.verify_runtime()
        payload = {
            "operation": operation,
            "database_path": str(self.database_path),
            "owner_agent_id": self.owner_agent_id,
            "arguments": dict(arguments),
        }
        result = self.invoke_fn(payload)
        self.dispatches.append(dispatch_evidence(operation, arguments, result))
        return result


def discover_runtime(
    deployment_root: str | Path,
    *,
    runtime_name: str = DEFAULT_RUNTIME_NAME,
    doctor_fn: DoctorFunction = doctor,
) -> RuntimeDiscovery:
    """Discover the pinned release and healthy server-owned runtime database."""
    root = Path(deployment_root).resolve()
    release = read_release_pointer(root)
    verify_release_boundary(root, release)
    manifest = release / DEPLOYMENT_MANIFEST_NAME
    if not manifest.is_file():
        raise FileNotFoundError("deployment manifest missing")
    database = root / "runtime" / runtime_name
    if not database.is_file():
        raise FileNotFoundError(f"runtime database missing: {runtime_name}")
    report = doctor_fn(database)
    if not report.get("ok"):
        raise RuntimeError("discovered runtime failed doctor")
    return RuntimeDiscovery(
        root,
        release,
        release.name,
        manifest,
        database,
        sha256_file(database),
        report,
    )


def read_release_pointer(deployment_root: Path) -> Path:
    pointer = deployment_root / CURRENT_POINTER_NAME
    if not pointer.is_file():
        raise FileNotFoundError("deployment current pointer missing")
    raw = pointer.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError("deployment current pointer is empty")
    release = Path(raw)
    if not release.is_absolute():
        release = deployment_root / release
    return release.resolve()


def verify_release_boundary(deployment_root: Path, release_path: Path) -> None:
    releases_root = (deployment_root / "releases").resolve()
    try:
        release_path.relative_to(releases_root)
    except ValueError as exc:
        raise ValueError("deployment pointer escapes releases root") from exc
    if not release_path.is_dir():
        raise FileNotFoundError("deployment release path missing")


def dispatch_evidence(
    operation: str,
    arguments: dict[str, Any],
    result: dict[str, Any],
) -> DispatchEvidence:
    request_id = str(arguments.get("request_id") or "")
    return DispatchEvidence(
        operation,
        request_id,
        sha256_json(arguments),
        str(result.get("status") or "unknown"),
    )


def read_jsonl_receipts(path: str | Path) -> list[dict[str, Any]]:
    """Read complete persisted host receipts after process restart."""
    receipt_path = Path(path)
    if not receipt_path.is_file():
        raise FileNotFoundError("host receipt log missing")
    receipts: list[dict[str, Any]] = []
    for line_number, raw in enumerate(receipt_path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError(f"receipt line {line_number} must be an object")
        receipts.append(value)
    return receipts


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_json(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
