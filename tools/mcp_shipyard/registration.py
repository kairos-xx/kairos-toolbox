"""Manage native MCP registrations independently of their applications."""

from __future__ import annotations

from datetime import date, datetime, time
from json import dumps
from os import environ
from re import fullmatch
from shutil import which
from subprocess import run
from tomllib import loads as load_toml
from typing import TYPE_CHECKING, cast

from .client_json import document, edit
from .client_storage import locked, read, write

if TYPE_CHECKING:
    from pathlib import Path
    from subprocess import CompletedProcess

    from .client_targets import ClientTarget
    from .models import JsonObject, JsonValue
type NativeValue = (
    str
    | int
    | float
    | bool
    | None
    | date
    | datetime
    | time
    | list[NativeValue]
    | dict[str, NativeValue]
)


class ClientRegistration:
    """Preserve foreign servers and remove only recorded owned entries."""

    def __init__(self, *, target: ClientTarget, name: str, owner: str) -> None:
        """Bind explicit native paths and integration ownership.

        Args:
            target: Native client configuration schema.
            name: Stable server identifier.
            owner: Integration owning this registration.

        Raises:
            ValueError: When an integration identifier is malformed.

        """
        if any(
            fullmatch(pattern=r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", string=value)
            is None
            for value in (name, owner)
        ):
            msg: str = "Invalid native MCP integration identifier"
            raise ValueError(msg)
        self._target: ClientTarget = target
        self._name: str = name
        self._owner: str = owner
        self._receipt: Path = target.path.with_name(
            name=target.path.name + ".mcp-shipyard-owners.json",
        )

    def install(self, *, entry: JsonObject) -> Path:
        """Install atomically per target while retaining recoverable intent.

        Args:
            entry: Trusted stdio server definition, without embedded API keys.

        Returns:
            Native configuration path.

        Raises:
            ValueError: When an existing foreign server would be replaced.
            RuntimeError: When the native writer does not install the entry.

        """
        with locked(path=self._target.path):
            owners: JsonObject = self._owners()
            current: JsonObject | None = self._entry()
            record: JsonValue = owners.get(self._name)
            if record is not None:
                self._require_owned(record=record, current=current)
            elif current is not None and current != entry:
                msg: str = (
                    "A different native MCP server already uses this name"
                )
                raise ValueError(msg)
            owners[self._name] = {
                "owner": self._owner,
                "entry": entry,
                "previous": current,
            }
            self._save(owners=owners)
            self._replace(entry=entry)
            actual: JsonObject | None = self._entry()
            if actual is None or any(
                actual.get(name) != value for name, value in entry.items()
            ):
                msg = "Native writer did not install the selected MCP server"
                raise RuntimeError(msg)
            owners[self._name] = {"owner": self._owner, "entry": actual}
            self._save(owners=owners)
        return self._target.path

    def uninstall(self) -> bool:
        """Remove a recorded server only when its native entry still matches.

        Returns:
            Whether this integration had an owned registration to remove.

        Raises:
            RuntimeError: When the native writer does not remove the entry.

        """
        if not self._target.path.exists() and not self._receipt.exists():
            return False
        with locked(path=self._target.path):
            owners: JsonObject = self._owners()
            record: JsonValue = owners.get(self._name)
            if record is None:
                return False
            current: JsonObject | None = self._entry()
            self._require_owned(record=record, current=current)
            if current is not None:
                self._replace(entry=None)
            if self._entry() is not None:
                msg: str = "Native writer did not remove the owned MCP server"
                raise RuntimeError(msg)
            del owners[self._name]
            self._save(owners=owners)
        return True

    def _entry(self) -> JsonObject | None:
        """Read only the selected native entry, including native TOML configs.

        Returns:
            Current server definition or None.

        Raises:
            TypeError: When a native table or server entry is malformed.

        """
        text: str = read(path=self._target.path)
        data: JsonObject = (
            _json(value=cast(typ="NativeValue", val=load_toml(text)))
            if self._target.native_cli and text.strip()
            else document(text=text)
        )
        group: JsonValue = data.get(self._target.group, {})
        if not isinstance(group, dict):
            msg: str = "Native MCP server table must contain an object"
            raise TypeError(msg)
        entry: JsonValue = group.get(self._name)
        if entry is not None and not isinstance(entry, dict):
            msg = "Native MCP server entry must contain an object"
            raise TypeError(msg)
        return entry

    def _owners(self) -> JsonObject:
        """Load supported ownership state without adopting foreign servers.

        Returns:
            Server-name ownership records.

        Raises:
            ValueError: When a receipt is malformed or from a newer schema.

        """
        data: JsonObject = document(text=read(path=self._receipt))
        if not data:
            return {}
        owners: JsonValue = data.get("servers")
        if (
            type(data.get("version")) is not int
            or data["version"] != 1
            or (not isinstance(owners, dict))
        ):
            msg: str = "Unsupported native MCP ownership receipt"
            raise ValueError(msg)
        return owners

    def _require_owned(
        self,
        *,
        record: JsonValue,
        current: JsonObject | None,
    ) -> None:
        """Refuse externally changed registrations and unrelated owners.

        Args:
            record: Private receipt or interrupted installation intent.
            current: Native registration at the time of the operation.

        Raises:
            ValueError: When ownership or expected native content differs.

        """
        if not isinstance(record, dict) or record.get("owner") != self._owner:
            msg: str = "Native MCP registration belongs to another owner"
            raise ValueError(msg)
        if (
            current is not None
            and current != record.get("entry")
            and ("previous" not in record or current != record["previous"])
        ):
            msg = "Native MCP registration changed outside Shipyard"
            raise ValueError(msg)

    def _save(self, *, owners: JsonObject) -> None:
        """Commit private ownership state before and after native changes.

        Args:
            owners: Complete preserved ownership state.

        """
        write(
            path=self._receipt,
            text=dumps(obj={"version": 1, "servers": owners}, indent=2) + "\n",
        )

    def _replace(self, *, entry: JsonObject | None) -> None:
        """Use a native TOML writer or preserve native JSONC source text.

        Args:
            entry: Desired registration, or None for removal.

        """
        if self._target.native_cli:
            self._native(entry=entry)
            return
        before: str = read(path=self._target.path)
        after: str = edit(
            text=before,
            group=self._target.group,
            name=self._name,
            entry=entry,
        )
        write(path=self._target.path, text=after, expected=before, backup=True)

    def _native(self, *, entry: JsonObject | None) -> None:
        """Let Codex preserve its own native TOML format in an isolated root.

        Args:
            entry: Desired command and arguments, or None for removal.

        Raises:
            RuntimeError: When the native writer is unavailable or fails.
            ValueError: When a command does not meet the native stdio schema.

        """
        executable: str | None = which(cmd=self._target.native_cli)
        if executable is None:
            msg: str = "Install the selected client's native CLI first"
            raise RuntimeError(msg)
        environment: dict[str, str] = dict(environ)
        environment["CODEX_HOME"] = str(object=self._target.path.parent)
        arguments: list[str] = [executable, "mcp"]
        if entry is None:
            arguments.extend(("remove", self._name))
        else:
            command: JsonValue = entry.get("command")
            args: JsonValue = entry.get("args", [])
            if (
                not isinstance(command, str)
                or not isinstance(args, list)
                or any(not isinstance(arg, str) for arg in args)
            ):
                msg = "Native MCP installation requires a stdio command"
                raise ValueError(msg)
            arguments.extend(("add", self._name, "--", command))
            arguments.extend(arg for arg in args if isinstance(arg, str))
        result: CompletedProcess[bytes] = run(
            args=arguments,
            env=environment,
            check=False,
            capture_output=True,
            timeout=30,
        )
        if result.returncode:
            msg = "Native MCP registration command failed"
            raise RuntimeError(msg)


def _json(*, value: NativeValue) -> JsonObject:
    """Select JSON-compatible fields from native TOML without serializing it.

    Args:
        value: Parsed native root document.

    Returns:
        JSON-compatible object for registration ownership comparisons.

    Raises:
        TypeError: When the native root cannot be represented as an object.

    """
    converted: JsonValue = _value(value=value)
    if not isinstance(converted, dict):
        msg: str = "Native MCP configuration must contain an object"
        raise TypeError(msg)
    return converted


def _value(*, value: NativeValue) -> JsonValue:
    """Normalize scalar comparisons without writing foreign native data.

    Args:
        value: Parsed TOML value.

    Returns:
        JSON-compatible comparison value; native dates become text.

    """
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {name: _value(value=item) for name, item in value.items()}
    if isinstance(value, list):
        return [_value(value=item) for item in value]
    return value
