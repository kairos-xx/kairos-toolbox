# Copyright (c) 2026 MultiTunnel contributors.
"""Signed release archive validation.

Signed release archive validation and reversible activation of local
deployments.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from json import loads
from pathlib import Path, PurePosixPath
from shutil import rmtree
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, cast, final
from zipfile import ZipFile, ZipInfo

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

if TYPE_CHECKING:
    from collections.abc import Mapping

    from cryptography.hazmat.primitives.asymmetric.types import PublicKeyTypes


@final
class Constants:
    """Limits preventing archive traversal and decompression bombs.

    Attributes:
        symlink_mode: UNIX file-mode bits denoting symbolic links.
        maximum_files: Maximum number of release members.
        maximum_expanded_bytes: Maximum sum of uncompressed member sizes.
        maximum_member_bytes: Maximum single expanded file size.

    """

    symlink_mode: Final[int] = 0o120000
    maximum_files: Final[int] = 3000
    maximum_expanded_bytes: Final[int] = 200_000_000
    maximum_member_bytes: Final[int] = 50_000_000


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedRelease:
    """Signature-verified immutable release description.

    Attributes:
        version: Release version string.
        digest: Verified archive SHA-256.
        files: Number of extracted files.

    """

    version: str
    digest: str
    files: int


@final
class SignedUpdater:
    """Verify detached Ed25519 signatures.

    Verify detached Ed25519 signatures before staging or activating
    releases.
    """

    def __init__(self, *, target: Path, public_key: Path) -> None:
        """Bind a release directory and pinned publisher key.

        Args:
            target: Current installation directory.
            public_key: Trusted Ed25519 public key PEM file.

        """
        self.target: Path = target
        self.public_key: Path = public_key
        self.staged: Path = target.with_name(name=f"{target.name}.staged")
        self.previous: Path = target.with_name(name=f"{target.name}.previous")

    def verify(
        self,
        *,
        archive: Path,
        manifest: Path,
        signature: Path,
    ) -> VerifiedRelease:
        """Authenticate the complete manifest and bound release archive.

        Args:
            archive: Release ZIP archive.
            manifest: UTF-8 JSON object with version and sha256.
            signature: Raw detached Ed25519 manifest signature.

        Returns:
            Verified release metadata.

        Raises:
            ValueError: Archive contents or manifest are unsafe or invalid.
            TypeError: Publisher public key is not an Ed25519 key.

        """
        if archive.stat().st_size > Constants.maximum_expanded_bytes:
            msg: str = "Release archive is too large"
            raise ValueError(msg)
        parsed: Mapping[str, str] = cast(
            typ="Mapping[str, str]",
            val=loads(s=manifest.read_bytes()),
        )
        data: bytes = manifest.read_bytes()
        key: PublicKeyTypes = serialization.load_pem_public_key(
            data=self.public_key.read_bytes(),
        )
        if not isinstance(key, Ed25519PublicKey):
            msg = "Expected a pinned Ed25519 publisher public key"
            raise TypeError(msg)
        key.verify(signature=signature.read_bytes(), data=data)
        digest: str = sha256(data=archive.read_bytes()).hexdigest()
        version: str = parsed.get("version", "")
        if not version or parsed.get("sha256") != digest:
            msg = "Release hash or version does not match the signed manifest"
            raise ValueError(msg)
        with ZipFile(file=archive) as contents:
            members: list[ZipInfo] = contents.infolist()
            if (
                len(members) > Constants.maximum_files
                or sum(item.file_size for item in members)
                > Constants.maximum_expanded_bytes
            ):
                msg = "Release archive exceeds extraction limits"
                raise ValueError(msg)
            for item in members:
                location: PurePosixPath = PurePosixPath(item.filename)
                mode: int = item.external_attr >> 16
                if (
                    not item.filename
                    or location.is_absolute()
                    or ".." in location.parts
                    or "\\" in item.filename
                    or item.file_size > Constants.maximum_member_bytes
                    or (mode & 0o170000) == Constants.symlink_mode
                ):
                    msg = "Release archive has an unsafe member"
                    raise ValueError(msg)
        return VerifiedRelease(
            version=version,
            digest=digest,
            files=len(members),
        )

    def stage(
        self,
        *,
        archive: Path,
        manifest: Path,
        signature: Path,
    ) -> VerifiedRelease:
        """Extract a validated release without replacing active installation.

        Args:
            archive: Signed release archive.
            manifest: Bound signed manifest.
            signature: Detached signature.

        Returns:
            Verified release description.

        """
        verified: VerifiedRelease = self.verify(
            archive=archive,
            manifest=manifest,
            signature=signature,
        )
        if self.staged.exists():
            rmtree(path=self.staged)
        with TemporaryDirectory(
            prefix="multitunnel-update-",
            dir=self.target.parent,
        ) as temporary:
            root: Path = Path(temporary)
            with ZipFile(file=archive) as contents:
                contents.extractall(path=root)
            _ = root.rename(target=self.staged)
        return verified

    def activate(self) -> None:
        """Swap staged files into place, retaining a rollback directory.

        Raises:
            ValueError: No release was verified and staged.

        """
        if not self.staged.is_dir():
            msg: str = "No validated release is staged"
            raise ValueError(msg)
        if self.previous.exists():
            rmtree(path=self.previous)
        if self.target.exists():
            _ = self.target.rename(target=self.previous)
        try:
            _ = self.staged.rename(target=self.target)
        except OSError:
            if self.previous.is_dir():
                _ = self.previous.rename(target=self.target)
            raise

    def rollback(self) -> bool:
        """Restore the previous signed release directory.

        Returns:
            True when a previous release was available.

        """
        if not self.previous.is_dir():
            return False
        if self.target.is_dir():
            rmtree(path=self.target)
        _ = self.previous.rename(target=self.target)
        return True
