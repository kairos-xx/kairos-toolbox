# Copyright (c) 2026 Project contributors.
"""The ``install``, ``uninstall`` and ``list`` commands of maire.

Each command acts on the local machine through :class:`HostTarget`. A
receipt per installed tool is kept in the layout's receipts directory, so
uninstalling needs only the tool's name and undoes exactly what was done.
"""

from __future__ import annotations

from dataclasses import dataclass
from json import loads
from pathlib import Path
from re import fullmatch
from sys import executable
from typing import TYPE_CHECKING, Final, cast, final

from tools.maire.actions import (
    Context,
    HostTarget,
    install,
    uninstall,
)
from tools.maire.model import Answers, InstallRequest, Receipt

if TYPE_CHECKING:
    from tools.maire.model.receipt import JsonValue


@final
class Constants:
    """Fixed values of the host commands.

    Attributes:
        name_pattern: Shape of an installed tool's name.
        receipt_suffix: Extension of a receipt file.

    """

    name_pattern: Final[str] = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
    receipt_suffix: Final[str] = ".json"


class CommandError(RuntimeError):
    """Raised when a command cannot proceed; the message is for the user."""


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Layout:
    """Where installs live on the machine.

    Attributes:
        root: Directory payloads are placed in, one folder per tool.
        bin_dir: Directory command launchers are created in.
        receipts: Directory receipts are kept in.

    """

    root: Path
    bin_dir: Path
    receipts: Path

    @classmethod
    def per_user(cls, *, home: Path | None = None) -> Layout:
        """Return the per-user layout.

        Args:
            home: Home directory; the current user's when omitted.

        Returns:
            Payloads under ``~/.local/share/maire``, launchers in
            ``~/.local/bin``.

        """
        base: Path = (home or Path.home()) / ".local"
        return cls(
            root=base / "share" / "maire" / "apps",
            bin_dir=base / "bin",
            receipts=base / "share" / "maire" / "receipts",
        )

    def receipt_for(self, *, name: str) -> Path:
        """Return the receipt path of a tool.

        Args:
            name: Tool name.

        Returns:
            ``<receipts>/<name>.json``.

        Raises:
            CommandError: When the name is not a plain identifier, which
                keeps a name from reaching outside the receipts folder.

        """
        if fullmatch(pattern=Constants.name_pattern, string=name) is None:
            msg: str = f"Invalid tool name: {name!r}"
            raise CommandError(msg)
        return self.receipts / f"{name}{Constants.receipt_suffix}"


def install_tool(
    *,
    manifest: Path,
    payload: Path,
    layout: Layout,
    interpreter: str = executable,
    dry_run: bool = False,
) -> Receipt:
    """Install a tool from its manifest and payload.

    Args:
        manifest: ``install.json`` describing the tool.
        payload: Directory holding the files to place.
        layout: Where the install lands.
        interpreter: Python the command launchers run.
        dry_run: Plan without changing the machine.

    Returns:
        The receipt of what was (or would be) done.

    Raises:
        CommandError: When the manifest or payload cannot be used.

    """
    if not manifest.is_file():
        msg: str = f"No such manifest: {manifest}"
        raise CommandError(msg)
    if not payload.is_dir():
        msg = f"No such payload directory: {payload}"
        raise CommandError(msg)
    document: JsonValue = cast(
        typ="JsonValue",
        val=loads(s=manifest.read_text(encoding="utf-8")),
    )
    if not isinstance(document, dict):
        msg = "The manifest must be a JSON object"
        raise CommandError(msg)
    request: InstallRequest = InstallRequest.from_install_json(
        document=document,
        answers=Answers(values={}),
        payload_dir=payload.resolve(),
    )
    receipt: Path = layout.receipt_for(name=request.name)
    if receipt.exists() and not dry_run:
        msg = f"{request.name} is already installed; uninstall it first"
        raise CommandError(msg)
    layout.receipts.mkdir(parents=True, exist_ok=True)
    return install(
        context=_context(
            request=request,
            layout=layout,
            interpreter=interpreter,
        ),
        receipt=receipt,
        dry_run=dry_run,
    )


def uninstall_tool(
    *,
    name: str,
    layout: Layout,
    interpreter: str = executable,
) -> Receipt:
    """Undo an install from its receipt.

    Args:
        name: Tool name.
        layout: Where the install lives.
        interpreter: Python recorded in the context; unused by undo.

    Returns:
        The receipt that was undone.

    Raises:
        CommandError: When the tool is not installed.

    """
    path: Path = layout.receipt_for(name=name)
    journal: Path = path.with_suffix(suffix=".journal")
    if not path.is_file() and not journal.is_file():
        msg: str = f"{name} is not installed"
        raise CommandError(msg)
    recorded: Receipt = (
        Receipt.load(path=path)
        if path.is_file()
        else Receipt(
            schema=0,
            name=name,
            version="0",
            scope="user",
            effects=(),
            pending=(),
        )
    )
    request: InstallRequest = InstallRequest(
        name=recorded.name,
        version=recorded.version,
        kind="tool",
        scope=recorded.scope,
        payload_dir=layout.root / recorded.name,
        commands=(),
        module_path=None,
        extension_dir=None,
        interpreter=None,
        editors=(),
        create_aliases=True,
        download_python=False,
        dependencies=(),
    )
    return uninstall(
        context=_context(
            request=request,
            layout=layout,
            interpreter=interpreter,
        ),
        receipt=path,
    )


def installed_tools(*, layout: Layout) -> tuple[Receipt, ...]:
    """List the installed tools.

    Args:
        layout: Where installs live.

    Returns:
        Their receipts, ordered by name.

    """
    if not layout.receipts.is_dir():
        return ()
    return tuple(
        Receipt.load(path=path)
        for path in sorted(
            layout.receipts.glob(pattern=f"*{Constants.receipt_suffix}"),
        )
    )


def _context(
    *,
    request: InstallRequest,
    layout: Layout,
    interpreter: str,
) -> Context:
    """Build the context of a host install.

    Args:
        request: The install.
        layout: Where it lands.
        interpreter: Python the launchers run.

    Returns:
        The context over the local machine.

    """
    return Context(
        request=request,
        target=HostTarget(),
        root=str(object=layout.root),
        bin_dir=str(object=layout.bin_dir),
        interpreter=interpreter,
    )
