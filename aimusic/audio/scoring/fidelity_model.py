"""Canonical records for deterministic offline audio-fidelity scoring."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any, Mapping

from aimusic.audio.scoring.profile import FidelityProfile, load_fidelity_profile


STATES = ("passed", "failed", "unmeasured", "not_applicable")


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _sha(value: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("expected lowercase SHA-256")
    return value


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError(f"{name} must be nonempty printable text")
    return value


def _path(value: str) -> str:
    _text("path", value)
    if "\\" in value:
        raise ValueError("paths must use portable forward slashes")
    parsed = PurePosixPath(value)
    if parsed.is_absolute() or str(parsed) != value or any(part in ("", ".", "..") for part in parsed.parts):
        raise ValueError("path must be normalized and relative")
    return value


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{name} must be finite")
    return float(value)


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        if any(not isinstance(k, str) for k in value):
            raise ValueError("canonical mapping keys must be strings")
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [_plain(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite canonical value")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError(f"unsupported canonical value: {type(value).__name__}")


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        if any(not isinstance(k, str) for k in value):
            raise ValueError("canonical mapping keys must be strings")
        return MappingProxyType({k: _freeze_value(v) for k, v in value.items()})
    if isinstance(value, tuple | list):
        return tuple(_freeze_value(v) for v in value)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite canonical value")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError(f"unsupported canonical value: {type(value).__name__}")


def _frozen(value: Mapping[str, Any]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("canonical evidence must be a mapping")
    return _freeze_value(value)


@dataclass(frozen=True)
class InputRef:
    path: str
    sha256: str
    size: int
    kind: str
    role: str | None = None

    def __post_init__(self) -> None:
        _path(self.path)
        _sha(self.sha256)
        if type(self.size) is not int or not 0 <= self.size <= 2 * 1024**3:
            raise ValueError("input size outside bounded range")
        _text("input kind", self.kind)
        if self.role is not None:
            _text("role", self.role)

    def to_dict(self) -> dict[str, Any]:
        result = {"path": self.path, "sha256": self.sha256, "size": self.size, "kind": self.kind}
        if self.role is not None:
            result["role"] = self.role
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "InputRef":
        allowed = {"path", "sha256", "size", "kind", "role"}
        if set(data) - allowed or not {"path", "sha256", "size", "kind"} <= set(data):
            raise ValueError("invalid input reference fields")
        return cls(data["path"], data["sha256"], data["size"], data["kind"], data.get("role"))


@dataclass(frozen=True)
class MetricResult:
    name: str
    state: str
    domain: str
    required: bool
    value: float | None
    floor: float | None
    higher_is_better: bool
    observations: Mapping[str, Any]
    reason: str | None

    def __post_init__(self) -> None:
        _text("metric name", self.name)
        if self.state not in STATES:
            raise ValueError("invalid metric state")
        _text("metric domain", self.domain)
        if type(self.required) is not bool or type(self.higher_is_better) is not bool:
            raise ValueError("metric flags must be boolean")
        if self.value is not None:
            object.__setattr__(self, "value", _finite(self.value, "metric value"))
        if self.floor is not None:
            object.__setattr__(self, "floor", _finite(self.floor, "metric floor"))
        measured = self.state in ("passed", "failed")
        if measured != (self.value is not None):
            raise ValueError("measured states require values and unmeasured states forbid them")
        if not measured and not self.reason:
            raise ValueError("unmeasured/not-applicable metric requires a reason")
        if self.required and not measured:
            raise ValueError("required metric cannot be unmeasured or not applicable")
        if measured:
            value, floor = self.value, self.floor
            if value is None or floor is None:
                raise ValueError("measured metric requires its admission floor")
            threshold_passed = value >= floor if self.higher_is_better else value <= floor
            if (self.state == "passed") != threshold_passed:
                raise ValueError("metric state contradicts value, floor, and comparison direction")
        if self.reason is not None:
            _text("metric reason", self.reason)
        object.__setattr__(self, "observations", _frozen(self.observations))

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "state": self.state, "domain": self.domain,
                "required": self.required, "value": self.value, "floor": self.floor,
                "higher_is_better": self.higher_is_better,
                "observations": _plain(self.observations), "reason": self.reason}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MetricResult":
        fields = ("name", "state", "domain", "required", "value", "floor",
                  "higher_is_better", "observations", "reason")
        if set(data) != set(fields):
            raise ValueError("invalid metric fields")
        return cls(*(data[name] for name in fields))


@dataclass(frozen=True)
class ArtifactResult:
    path: str
    role: str
    domain: str
    metrics: tuple[MetricResult, ...]

    def __post_init__(self) -> None:
        _path(self.path)
        _text("role", self.role)
        _text("domain", self.domain)
        object.__setattr__(self, "metrics", tuple(self.metrics))
        names = [m.name for m in self.metrics]
        if not names or len(names) != len(set(names)):
            raise ValueError("artifact metrics must be nonempty and unique")

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "role": self.role, "domain": self.domain,
                "metrics": [m.to_dict() for m in self.metrics]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ArtifactResult":
        if set(data) != {"path", "role", "domain", "metrics"}:
            raise ValueError("invalid artifact fields")
        return cls(data["path"], data["role"], data["domain"],
                   tuple(MetricResult.from_dict(row) for row in data["metrics"]))


@dataclass(frozen=True)
class AggregateResult:
    state: str
    ranking: float | None
    required_metrics: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.state not in ("passed", "failed"):
            raise ValueError("aggregate state must be passed or failed")
        if self.ranking is not None:
            ranking = _finite(self.ranking, "ranking")
            if not 0 <= ranking <= 1:
                raise ValueError("ranking must be in [0, 1]")
            object.__setattr__(self, "ranking", ranking)
        object.__setattr__(self, "required_metrics", tuple(self.required_metrics))
        if not self.required_metrics or len(set(self.required_metrics)) != len(self.required_metrics):
            raise ValueError("required metrics must be nonempty and unique")

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state, "ranking": self.ranking,
                "required_metrics": list(self.required_metrics)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "AggregateResult":
        if set(data) != {"state", "ranking", "required_metrics"}:
            raise ValueError("invalid aggregate fields")
        return cls(data["state"], data["ranking"], tuple(data["required_metrics"]))


@dataclass(frozen=True)
class ScoringRequest:
    reference: InputRef
    candidates: tuple[InputRef, ...]
    render_manifest: InputRef
    profile: FidelityProfile
    output_names: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "output_names", tuple(self.output_names))
        if not self.candidates:
            raise ValueError("scoring requires at least one candidate")
        paths = [self.reference.path, self.render_manifest.path, *(c.path for c in self.candidates)]
        if len(paths) != len(set(paths)):
            raise ValueError("scoring inputs must be distinct")
        if len(self.output_names) != len(set(self.output_names)) or not self.output_names:
            raise ValueError("output names must be nonempty and unique")
        for name in self.output_names:
            _path(name)
        if set(paths) & set(self.output_names):
            raise ValueError("scoring inputs cannot alias outputs")

    def to_dict(self) -> dict[str, Any]:
        return {"schema": "aimusic.audio-fidelity-request/1",
                "reference": self.reference.to_dict(),
                "candidates": [c.to_dict() for c in self.candidates],
                "render_manifest": self.render_manifest.to_dict(),
                "profile": self.profile.to_dict(), "output_names": list(self.output_names)}

    @property
    def sha256(self) -> str:
        return hashlib.sha256(canonical_bytes(self.to_dict())).hexdigest()


@dataclass(frozen=True)
class FidelityReport:
    request_sha256: str
    inputs: tuple[InputRef, ...]
    profile: FidelityProfile
    targets_sha256: str
    artifacts: tuple[ArtifactResult, ...]
    aggregate: AggregateResult
    scorer: Mapping[str, Any]
    runtime: Mapping[str, Any]
    limitations: tuple[str, ...]

    def __post_init__(self) -> None:
        _sha(self.request_sha256)
        _sha(self.targets_sha256)
        object.__setattr__(self, "inputs", tuple(self.inputs))
        object.__setattr__(self, "artifacts", tuple(self.artifacts))
        if not isinstance(self.limitations, (tuple, list)):
            raise ValueError("report limitations must be a sequence of strings")
        limitations = tuple(self.limitations)
        for limitation in limitations:
            _text("report limitation", limitation)
        object.__setattr__(self, "limitations", limitations)
        object.__setattr__(self, "scorer", _frozen(self.scorer))
        object.__setattr__(self, "runtime", _frozen(self.runtime))
        if not self.inputs or not self.artifacts or not self.limitations:
            raise ValueError("report inputs, artifacts and limitations must be nonempty")
        metric_rows = [m for a in self.artifacts for m in a.metrics]
        required = [m for m in metric_rows if m.required]
        passed = bool(required) and all(m.state == "passed" for m in required)
        if (self.aggregate.state == "passed") != passed:
            raise ValueError("aggregate state contradicts required metrics")
        if set(self.aggregate.required_metrics) != {m.name for m in required}:
            raise ValueError("aggregate required metric list contradicts artifacts")

    def to_dict(self) -> dict[str, Any]:
        return {"schema": "aimusic.audio-fidelity-report/1",
                "request_sha256": self.request_sha256,
                "inputs": [i.to_dict() for i in self.inputs],
                "profile": self.profile.to_dict(), "targets_sha256": self.targets_sha256,
                "artifacts": [a.to_dict() for a in self.artifacts],
                "aggregate": self.aggregate.to_dict(), "scorer": _plain(self.scorer),
                "runtime": _plain(self.runtime), "limitations": list(self.limitations)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "FidelityReport":
        expected = {"schema", "request_sha256", "inputs", "profile", "targets_sha256",
                    "artifacts", "aggregate", "scorer", "runtime", "limitations"}
        if set(data) != expected or data.get("schema") != "aimusic.audio-fidelity-report/1":
            raise ValueError("invalid fidelity report fields/schema")
        profile = data["profile"]
        if not isinstance(profile, Mapping):
            raise ValueError("report profile must be a mapping")
        return cls(data["request_sha256"], tuple(InputRef.from_dict(v) for v in data["inputs"]),
                   load_fidelity_profile(profile, enabled=profile.get("enabled", True), strict=True),
                   data["targets_sha256"], tuple(ArtifactResult.from_dict(v) for v in data["artifacts"]),
                   AggregateResult.from_dict(data["aggregate"]), data["scorer"], data["runtime"],
                   data["limitations"])


def load_report(data: bytes) -> FidelityReport:
    try:
        value = json.loads(data.decode("utf-8"), parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"invalid fidelity report JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("fidelity report must be a JSON object")
    return FidelityReport.from_dict(value)
