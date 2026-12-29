"""Optional post-build platform signing."""

from __future__ import annotations

from shutil import which
from subprocess import run
from typing import TYPE_CHECKING, final

from tools.stationer.portable.errors import ToolchainError

if TYPE_CHECKING:
    from pathlib import Path


@final
class Signing:
    """Sign finalized native artifacts without mutating them afterward."""

    @staticmethod
    def macos(*, app: Path, identity: str) -> None:
        """Deep-sign a finalized macOS app bundle.

        Args:
            app: App bundle to sign.
            identity: codesign identity.

        Raises:
            ToolchainError: When ``codesign`` is unavailable.

        """
        tool: str | None = which(cmd="codesign")
        if tool is None:
            msg: str = "codesign is unavailable."
            raise ToolchainError(msg)
        run(
            args=[
                tool,
                "--force",
                "--deep",
                "--options",
                "runtime",
                "--sign",
                identity,
                str(object=app),
            ],
            check=True,
        )

    @staticmethod
    def windows(
        *,
        executable: Path,
        certificate: Path,
        password: str | None = None,
    ) -> None:
        """Sign a finalized PE using osslsigncode.

        Args:
            executable: PE file to sign in place.
            certificate: PKCS#12 certificate.
            password: Optional certificate password.

        Raises:
            ToolchainError: When ``osslsigncode`` is unavailable.

        """
        tool: str | None = which(cmd="osslsigncode")
        if tool is None:
            msg: str = "osslsigncode is unavailable."
            raise ToolchainError(msg)
        signed: Path = executable.with_suffix(
            suffix=executable.suffix + ".signed",
        )
        args: list[str] = [
            tool,
            "sign",
            "-pkcs12",
            str(object=certificate),
            "-in",
            str(object=executable),
            "-out",
            str(object=signed),
        ]
        if password is not None:
            args.extend(("-pass", password))
        run(args=args, check=True)
        signed.replace(target=executable)
