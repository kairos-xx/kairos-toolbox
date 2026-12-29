# Copyright (c) 2026 Project contributors.
"""Configurable automatic cleanup for unattended District sessions."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from json import JSONDecodeError, dumps, loads
from pathlib import Path
from tomllib import TOMLDecodeError, load
from typing import ClassVar, cast

from .product import secure_private_file, state_directory

type JsonValue = (
    bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
    | None
)


class IdlePolicyError(ValueError):
    """Report an invalid idle-cleanup setting."""


@dataclass(frozen=True, slots=True, kw_only=True)
class IdlePolicy:
    """Decide when an unattended, inactive session is closed.

    Attributes:
        enabled: Whether automatic cleanup is active.
        timeout_hours: Required uninterrupted idle period.
        observer_lease_seconds: Lifetime of one viewer heartbeat.
        config_name: Per-user overrides file name in the state directory.

    """

    enabled: bool = True
    timeout_hours: float = 12.0
    observer_lease_seconds: float = 15.0
    config_name: ClassVar[str] = "idle.json"

    @classmethod
    def load(cls, *, home: Path, cwd: Path | None = None) -> IdlePolicy:
        """Load built-in, project, then per-user overrides.

        Args:
            home: Home directory owning District state.
            cwd: Directory to search upward for project configuration.

        Returns:
            Merged and validated idle policy.

        Raises:
            IdlePolicyError: If a configuration source is invalid.

        """
        values: dict[str, JsonValue] = {}
        project: Path | None = cls._project(start=cwd or Path.cwd())
        if project is not None:
            values.update(cls._project_values(path=project))
        path: Path = state_directory(home=home) / cls.config_name
        if path.exists():
            try:
                decoded: JsonValue = cast(
                    typ="JsonValue",
                    val=loads(s=path.read_text(encoding="utf-8")),
                )
            except (JSONDecodeError, OSError) as error:
                msg: str = "Invalid idle policy JSON."
                raise IdlePolicyError(msg) from error
            if not isinstance(decoded, dict):
                msg = "Idle policy must be a JSON object."
                raise IdlePolicyError(msg)
            values.update(decoded)
        return cls._validated(values=values)

    @property
    def timeout_seconds(self) -> float:
        """Return the idle interval in seconds.

        Returns:
            Idle timeout converted from hours to seconds.

        """
        return self.timeout_hours * 3600.0

    def save(self, *, home: Path) -> Path:
        """Persist per-user overrides and return their path.

        Args:
            home: Home directory owning District state.

        Returns:
            Path of the written overrides file.

        """
        path: Path = state_directory(home=home) / self.config_name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(
            data=dumps(obj=asdict(obj=self), indent=2) + "\n",
            encoding="utf-8",
        )
        secure_private_file(path=path)
        return path

    @classmethod
    def _validated(cls, *, values: dict[str, JsonValue]) -> IdlePolicy:
        """Validate supported policy values.

        Args:
            values: Merged policy overrides to validate.

        Returns:
            Validated idle policy.

        Raises:
            IdlePolicyError: If a key is unknown or a value is invalid.

        """
        unknown: set[str] = set(values) - {
            "enabled",
            "timeout_hours",
            "observer_lease_seconds",
        }
        if unknown:
            raise IdlePolicyError(
                "Unknown idle policy setting: " + ", ".join(sorted(unknown)),
            )
        enabled: JsonValue = values.get("enabled", True)
        timeout: JsonValue = values.get("timeout_hours", 12.0)
        lease: JsonValue = values.get("observer_lease_seconds", 15.0)
        if not isinstance(enabled, bool):
            msg: str = "enabled must be true or false."
            raise IdlePolicyError(msg)
        if isinstance(timeout, bool) or not isinstance(timeout, int | float):
            msg = "timeout_hours must be a number."
            raise IdlePolicyError(msg)
        if isinstance(lease, bool) or not isinstance(lease, int | float):
            msg = "observer_lease_seconds must be a number."
            raise IdlePolicyError(msg)
        if float(timeout) <= 0.0 or float(lease) <= 0.0:
            msg = "Idle durations must be greater than zero."
            raise IdlePolicyError(msg)
        return cls(
            enabled=enabled,
            timeout_hours=float(timeout),
            observer_lease_seconds=float(lease),
        )

    @staticmethod
    def _project(*, start: Path) -> Path | None:
        """Find the nearest project configuration.

        Args:
            start: Directory to begin searching upward from.

        Returns:
            Path to the nearest ``pyproject.toml``, or ``None``.

        """
        current: Path = start.resolve()
        for directory in (current, *current.parents):
            candidate: Path = directory / "pyproject.toml"
            if candidate.is_file():
                return candidate
        return None

    @staticmethod
    def _project_values(*, path: Path) -> dict[str, JsonValue]:
        """Read ``[tool.district.lifecycle]`` from one project.

        Args:
            path: Project ``pyproject.toml`` to read.

        Returns:
            Lifecycle override values from the project table.

        Raises:
            IdlePolicyError: If the file is unreadable or the table is
                not a mapping.

        """
        try:
            with path.open(mode="rb") as stream:
                document: dict[str, JsonValue] = cast(
                    typ="dict[str, JsonValue]",
                    val=load(stream),
                )
        except (OSError, TOMLDecodeError) as error:
            msg: str = "Invalid project idle policy."
            raise IdlePolicyError(msg) from error
        tool: JsonValue = document.get("tool", {})
        district: JsonValue = (
            tool.get("district", {}) if isinstance(tool, dict) else {}
        )
        lifecycle: JsonValue = (
            district.get("lifecycle", {}) if isinstance(district, dict) else {}
        )
        if not isinstance(lifecycle, dict):
            msg = "tool.district.lifecycle must be a table."
            raise IdlePolicyError(msg)
        return {str(object=key): value for key, value in lifecycle.items()}
