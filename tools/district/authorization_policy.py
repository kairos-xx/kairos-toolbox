# Copyright (c) 2026 Project contributors.
"""Resolve host authorization requirements for District invitations."""

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch
from typing import TYPE_CHECKING, ClassVar, Final, Literal, cast

from .json_config import JsonConfig, JsonObject, JsonValue
from .product import state_directory

if TYPE_CHECKING:
    from pathlib import Path
type SecondFactor = Literal["none", "code"]


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorizationPolicy:
    """Apply host minimums without weakening an invitation request.

    Attributes:
        require_second_factor_for: Risk labels that force owner approval.
        config_name: Per-user global policy file.
        risks: Risk labels the policy file may require approval for.

    """

    require_second_factor_for: tuple[str, ...] = ()
    config_name: ClassVar[str] = "authorization.json"
    risks: ClassVar[Final[frozenset[str]]] = frozenset(
        {
            "full_disk",
            "write_files",
            "shell_input",
            "execute_commands",
            "network_access",
            "elevation",
            "device_access",
        },
    )

    @classmethod
    def load(cls, *, home: Path) -> AuthorizationPolicy:
        """Load and validate the host-wide authorization policy.

        Args:
            home: User home directory holding the state directory.

        Returns:
            The validated policy, or the empty default when no file exists.

        Raises:
            ValueError: When the file holds unknown settings, malformed risk
                names, or risks the host does not recognize.

        """
        document: JsonObject = JsonConfig.load(
            path=state_directory(home=home) / cls.config_name,
        )
        unknown: set[str] = set(document).difference(
            {"require_second_factor_for"},
        )
        if unknown:
            msg: str = "Unknown authorization policy setting: " + ", ".join(
                sorted(unknown),
            )
            raise ValueError(msg)
        value: JsonValue | None = document.get("require_second_factor_for", [])
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            msg = "require_second_factor_for must be a list of risk names"
            raise ValueError(msg)
        names: tuple[str, ...] = tuple(cast(typ="list[str]", val=value))
        if invalid := set(names).difference(cls.risks):
            msg = "Unknown authorization risk: " + ", ".join(sorted(invalid))
            raise ValueError(msg)
        return cls(require_second_factor_for=names)

    def second_factor(self, *, tunnel: dict[str, JsonValue]) -> SecondFactor:
        """Return the host requirement determined at first handshake.

        Args:
            tunnel: Tunnel policy carried by the invitation request.

        Returns:
            ``"code"`` when a risky scope needs owner approval, else
            ``"none"``.

        """
        required: set[str] = set(self.require_second_factor_for)
        if self._risks(tunnel=tunnel).intersection(required):
            return "code"
        return "none"

    @staticmethod
    def _risks(*, tunnel: dict[str, JsonValue]) -> set[str]:
        """Classify security-sensitive scopes in one tunnel policy.

        Args:
            tunnel: Tunnel policy carried by the invitation request.

        Returns:
            The risk labels the requested scopes map to.

        """
        result: set[str] = {
            name
            for name, key in (
                ("write_files", "writeFiles"),
                ("shell_input", "shellInput"),
                ("execute_commands", "executeCommands"),
                ("network_access", "networkAccess"),
                ("elevation", "elevation"),
                ("device_access", "deviceAccess"),
            )
            if tunnel.get(key) is True
        }
        folders: JsonValue | None = tunnel.get("folders")
        if isinstance(folders, list) and any(
            isinstance(folder, str)
            and (
                folder == "/"
                or fullmatch(pattern=r"[a-zA-Z]:[\\/]?", string=folder)
                is not None
            )
            for folder in folders
        ):
            result.add("full_disk")
        return result
