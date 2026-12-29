# Copyright (c) 2026 Project contributors.
"""Identity of the build pieces a guest downloads and the host can cache."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from re import fullmatch
from typing import TYPE_CHECKING, Final, Literal, final

from tools.stationer.partition.store import FormatError, component_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from tools.stationer.partition.target import Platform
type PieceKind = Literal["python", "pip-cache", "inno"]


@final
class Constants:
    """Group module-level constants.

    Attributes:
        fingerprint_pattern: Grouped module constant.
        version_pattern: Grouped module constant.
        short_digest: Grouped module constant.

    """

    fingerprint_pattern: Final[str] = "[0-9a-f]{12,64}"
    version_pattern: Final[str] = "[0-9A-Za-z][0-9A-Za-z._+-]*"
    short_digest: Final[int] = 12


@dataclass(frozen=True, slots=True, kw_only=True)
class Piece:
    """One cacheable thing a build guest would otherwise download.

    Attributes:
        kind: What the piece is (interpreter, pip cache, Inno Setup).
        platform: Platform the piece was produced for and is valid on.
        version: Version of the thing, such as ``3.13`` or ``6.7.3``.
        fingerprint: Lowercase hex digest of what the piece depends on,
            such as the normalized requirement set.

    """

    kind: PieceKind
    platform: Platform
    version: str
    fingerprint: str

    @property
    def name(self) -> str:
        """Return the validated, portable catalog component name.

        Returns:
            ``<kind>-<os>-<arch>-<abi>-<version>-<short fingerprint>``.

        Raises:
            FormatError: When the version or fingerprint is unsafe.

        """
        if (
            fullmatch(pattern=Constants.version_pattern, string=self.version)
            is None
        ):
            msg: str = f"Unsafe piece version: {self.version!r}"
            raise FormatError(msg)
        if (
            fullmatch(
                pattern=Constants.fingerprint_pattern,
                string=self.fingerprint,
            )
            is None
        ):
            msg = f"Invalid piece fingerprint: {self.fingerprint!r}"
            raise FormatError(msg)
        return component_name(
            value="-".join(
                (
                    self.kind,
                    self.platform.os,
                    self.platform.arch,
                    self.platform.abi,
                    self.version,
                    self.fingerprint[: Constants.short_digest],
                ),
            ),
        )


def requirements_fingerprint(*, requirements: Sequence[str]) -> str:
    """Fingerprint a requirement set independently of its formatting.

    Order, letter case, surrounding whitespace, blank lines, comment
    lines and repeated entries do not change the result.

    Args:
        requirements: Requirement lines such as ``pyinstaller==6.1``.

    Returns:
        Lowercase SHA-256 hex digest of the normalized set.

    """
    normalized: list[str] = sorted(
        {
            text
            for line in requirements
            if (text := line.strip().lower()) and (not text.startswith("#"))
        },
    )
    return sha256(
        data="\n".join(normalized).encode(encoding="utf-8"),
    ).hexdigest()
