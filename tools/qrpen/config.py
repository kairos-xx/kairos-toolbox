"""Load ``[tool.qrpen]`` settings from the nearest ``pyproject.toml``."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from tomllib import loads
from typing import cast

type QrpenValue = str | int | float | bool


@dataclass(frozen=True)
class QrpenConfig:
    """Defaults from ``[tool.qrpen]`` and its ``mode`` array entries.

    Attributes:
        shared: Keys from the ``[tool.qrpen]`` table.
        modes: Per-mode tables keyed by output mode.
        calibrations: Per-agent calibration tables keyed by context.

    """

    shared: dict[str, QrpenValue] = field(default_factory=dict)
    modes: dict[str, dict[str, QrpenValue]] = field(default_factory=dict)
    calibrations: dict[str, dict[str, QrpenValue]] = field(
        default_factory=dict,
    )

    @classmethod
    def load(cls, *, start: Path | None = None) -> QrpenConfig:
        """Read settings from the first ``pyproject.toml`` found upward.

        Args:
            start: Directory to search from; defaults to the cwd.

        Returns:
            Parsed shared and per-mode defaults, empty when unconfigured.

        """
        directory: Path = (start or Path.cwd()).resolve()
        for parent in (directory, *directory.parents):
            candidate: Path = parent / "pyproject.toml"
            if not candidate.is_file():
                continue
            data: dict[str, object] = loads(
                candidate.read_text(encoding="utf-8"),
            )
            tool: dict[str, object] = (
                cast(typ="dict[str, object]", val=tool_raw)
                if isinstance((tool_raw := data.get("tool", {})), dict)
                else {}
            )
            qrpen: dict[str, object] = (
                cast(typ="dict[str, object]", val=qrpen_raw)
                if isinstance((qrpen_raw := tool.get("qrpen", {})), dict)
                else {}
            )
            modes: dict[str, dict[str, QrpenValue]] = {
                key: cast(typ="dict[str, QrpenValue]", val=value)
                for key, value in qrpen.items()
                if isinstance(value, dict) and key != "calibration"
            }
            calibrations: dict[str, dict[str, QrpenValue]] = {}
            calibration_value: object = qrpen.get("calibration", {})
            if isinstance(calibration_value, dict):
                calibration_raw: dict[str, object] = cast(
                    typ="dict[str, object]",
                    val=calibration_value,
                )
                for agent, contexts_value in calibration_raw.items():
                    contexts_raw: dict[str, object]
                    if not isinstance(contexts_value, dict):
                        continue
                    contexts_raw = cast(
                        typ="dict[str, object]",
                        val=contexts_value,
                    )
                    for context, settings_raw in contexts_raw.items():
                        if isinstance(settings_raw, dict):
                            calibrations[f"{agent}.{context}"] = cast(
                                typ="dict[str, QrpenValue]",
                                val=settings_raw,
                            )
            return cls(
                shared={
                    key: value
                    for key, value in qrpen.items()
                    if isinstance(value, str | int | float | bool)
                },
                modes=modes,
                calibrations=calibrations,
            )
        return cls()

    def merged(self, *, mode: str) -> dict[str, QrpenValue]:
        """Return shared defaults overlaid with one mode's overrides.

        Args:
            mode: Mode name whose overrides take precedence.

        Returns:
            Merged settings dictionary for the mode.

        """
        return {**self.shared, **self.modes.get(mode, {})}

    def calibrated(
        self,
        *,
        mode: str,
        agent: str,
        context: str,
    ) -> dict[str, QrpenValue]:
        """Overlay renderer calibration for one agent and host context.

        Args:
            mode: Output mode receiving the calibration.
            agent: Agent/provider name.
            context: Rendering surface such as ``plugin`` or ``desktop``.

        Returns:
            Mode settings with the most specific calibration applied.

        """
        return {
            **self.merged(mode=mode),
            **self.calibrations.get(f"{agent}.*", {}),
            **self.calibrations.get(f"{agent}.{context}", {}),
        }
