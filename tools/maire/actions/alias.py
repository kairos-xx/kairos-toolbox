# Copyright (c) 2026 Project contributors.
"""Create the command aliases of an install."""

from __future__ import annotations

from re import fullmatch
from shlex import quote
from typing import TYPE_CHECKING, Final, final

from tools.maire.actions.base import ActionError
from tools.maire.model import Effect

if TYPE_CHECKING:
    from tools.maire.actions.base import Context
    from tools.maire.model.request import InstallRequest


@final
class Constants:
    """Fixed values of alias creation.

    Attributes:
        command_pattern: Shape of an accepted command name.

    """

    command_pattern: Final[str] = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"


@final
class CreateAlias:
    """Write one launcher script per command of the install."""

    @property
    def name(self) -> str:
        """Return the action's receipt name.

        Returns:
            ``CreateAlias``.

        """
        return "CreateAlias"

    @staticmethod
    def invert(*, effect: Effect, context: Context) -> None:
        """Remove the launchers.

        Args:
            effect: The recorded effect; empty when interrupted, in which
                case the launchers derived from the request are removed.
            context: The install and its target.

        """
        recorded: str | None = effect.data.get("paths")
        paths: list[str] = (
            recorded.splitlines()
            if recorded is not None
            else [
                f"{context.bin_dir}/{command}"
                for command in context.request.commands
                if fullmatch(pattern=Constants.command_pattern, string=command)
            ]
        )
        for path in paths:
            context.target.remove(path=context.guard(path=path))

    def apply(self, *, context: Context) -> Effect:
        """Write the launchers.

        A library install (``module_path``) runs ``-m module`` with the
        payload on ``PYTHONPATH``; otherwise the launcher runs the
        payload's ``<command>.pyz`` zipapp.

        Args:
            context: The install and its target.

        Returns:
            The effect listing the launchers written.

        Raises:
            ActionError: When a command name is not a plain file name.

        """
        request: InstallRequest = context.request
        created: list[str] = []
        for command in request.commands if request.create_aliases else ():
            if fullmatch(pattern=Constants.command_pattern, string=command):
                shim: str = context.guard(path=f"{context.bin_dir}/{command}")
                context.target.write(
                    destination=shim,
                    text=self._launcher(context=context, command=command),
                    executable=True,
                )
                created.append(shim)
            else:
                msg: str = f"Invalid command name: {command!r}"
                raise ActionError(msg)
        return Effect(action=self.name, data={"paths": "\n".join(created)})

    @staticmethod
    def _launcher(*, context: Context, command: str) -> str:
        """Render the launcher script of one command.

        Args:
            context: The install and its target.
            command: Command name.

        Returns:
            POSIX ``sh`` source.

        """
        payload: str = quote(s=f"{context.root}/{context.request.name}")
        interpreter: str = quote(s=context.interpreter)
        module: str | None = context.request.module_path
        if module is not None:
            return (
                "#!/bin/sh\n"
                f"PYTHONPATH={payload}${{PYTHONPATH:+:$PYTHONPATH}}\n"
                "export PYTHONPATH\n"
                f'exec {interpreter} -m {quote(s=module)} "$@"\n'
            )
        archive: str = quote(
            s=f"{context.root}/{context.request.name}/{command}.pyz",
        )
        return f'#!/bin/sh\nexec {interpreter} {archive} "$@"\n'
