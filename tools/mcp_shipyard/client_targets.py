"""Describe native MCP configuration targets independently of any server."""

from __future__ import annotations

from dataclasses import dataclass
from platform import system
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True, kw_only=True)
class ClientTarget:
    """Select a native configuration format and its server-table key.

    Attributes:
        name: Native client identifier.
        path: Explicit native configuration path.
        group: Key containing named MCP servers.
        native_cli: Optional native writer required for a non-JSON format.

    """

    name: str
    path: Path
    group: str = "mcpServers"
    native_cli: str = ""


@final
class Constants:
    """List native clients supported by the shared installer.

    Attributes:
        names: Stable CLI target identifiers.

    """

    names: Final[tuple[str, ...]] = (
        "claude-code",
        "claude-desktop",
        "codex",
        "cursor",
        "vscode",
        "devin",
    )


def target(
    *,
    name: str,
    root: Path,
    project: bool = False,
    platform: str | None = None,
) -> ClientTarget:
    """Resolve native paths under the caller's explicit home or project root.

    Args:
        name: Native client identifier.
        root: Explicit home or project configuration root.
        project: Select project instead of user configuration.
        platform: Optional platform override for deterministic path tests.

    Returns:
        Native client schema and configuration path.

    Raises:
        ValueError: When a target or scope is unsupported.

    """
    host: str = platform or system()
    paths: dict[str, Path] = {
        "claude-code": root / (".mcp.json" if project else ".claude.json"),
        "codex": root / ".codex/config.toml",
        "cursor": root / ".cursor/mcp.json",
        "devin": root
        / (
            ".devin/mcp_config.json"
            if project
            else ".config/devin/mcp_config.json"
        ),
    }
    if name in paths:
        return ClientTarget(
            name=name,
            path=paths[name],
            group="mcp_servers" if name == "codex" else "mcpServers",
            native_cli="codex" if name == "codex" else "",
        )
    if name == "vscode" and project:
        return ClientTarget(
            name=name,
            path=root / ".vscode/mcp.json",
            group="servers",
        )
    bases: dict[str, Path] = {
        "Darwin": root / "Library/Application Support",
        "Windows": root / "AppData/Roaming",
    }
    base: Path = bases.get(host, root / ".config")
    if name == "vscode":
        return ClientTarget(
            name=name,
            path=base / "Code/User/mcp.json",
            group="servers",
        )
    if name == "claude-desktop" and not project:
        return ClientTarget(
            name=name,
            path=base / "Claude/claude_desktop_config.json",
        )
    msg: str = "Unknown MCP target or unsupported project scope"
    raise ValueError(msg)
