# Copyright (c) 2026 MultiTunnel contributors.
"""Opt-in automatic signed release polling.

Opt-in automatic signed release polling with rollback on failed health
gates.
"""

from __future__ import annotations

from asyncio import to_thread
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, final
from urllib.parse import urlsplit

from anyio import open_file

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from httpx import AsyncClient

    from tools.charter.multitunnel.updates import (
        SignedUpdater,
        VerifiedRelease,
    )


@final
class Constants:
    """Bounded update-check policy.

    Attributes:
        maximum_download: Maximum accepted downloaded artifact size.

    """

    maximum_download: Final[int] = 200_000_000


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class UpdateFeed:
    """Explicit trusted signed-update source.

    Attributes:
        manifest_url: HTTPS signed manifest location.
        archive_url: HTTPS release archive.
        signature_url: HTTPS raw manifest signature.

    """

    manifest_url: str
    archive_url: str
    signature_url: str

    def __post_init__(self) -> None:
        """Require HTTPS and a single trusted origin for all update files.

        Raises:
            ValueError: URLs are not same-origin HTTPS.

        """
        urls: tuple[str, ...] = (
            self.manifest_url,
            self.archive_url,
            self.signature_url,
        )
        origins: set[tuple[str, str | None, int | None]] = {
            (
                urlsplit(url=url).scheme,
                urlsplit(url=url).hostname,
                urlsplit(url=url).port,
            )
            for url in urls
        }
        if len(origins) != 1 or not all(
            urlsplit(url=url).scheme == "https" and urlsplit(url=url).hostname
            for url in urls
        ):
            msg: str = "Update feed must use a single HTTPS origin"
            raise ValueError(msg)


@final
class UpdateAgent:
    """Download, validate, activate and roll back signed releases.

    Download, validate, activate and roll back signed releases when
    explicitly enabled.
    """

    def __init__(self, *, updater: SignedUpdater, feed: UpdateFeed) -> None:
        """Pin publisher trust and update feed.

        Args:
            updater: Release verifier using trusted Ed25519 public key.
            feed: Authorized update source URLs.

        """
        self.updater: SignedUpdater = updater
        self.feed: UpdateFeed = feed

    async def check(
        self,
        *,
        client: AsyncClient,
        healthy: Callable[[], Awaitable[bool]],
        apply: bool = False,
    ) -> VerifiedRelease:
        """Verify publisher signature, optionally activate and validate health.

        Args:
            client: HTTPS client with verified server trust.
            healthy: Injected post-update health gate.
            apply: Explicit consent for automatic filesystem activation.

        Returns:
            Verified release metadata.

        Raises:
            RuntimeError: Update failed post-activation health gate and was
                rolled back.

        """
        with TemporaryDirectory(prefix="multitunnel-feed-") as temporary:
            folder: Path = Path(temporary)
            manifest: Path = folder / "manifest.json"
            signature: Path = folder / "manifest.sig"
            archive: Path = folder / "release.zip"
            for source, destination in (
                (self.feed.manifest_url, manifest),
                (self.feed.signature_url, signature),
                (self.feed.archive_url, archive),
            ):
                await self._download(
                    client=client,
                    url=source,
                    destination=destination,
                )
            if not apply:
                return self.updater.verify(
                    archive=archive,
                    manifest=manifest,
                    signature=signature,
                )
            verified: VerifiedRelease = self.updater.stage(
                archive=archive,
                manifest=manifest,
                signature=signature,
            )
            self.updater.activate()
            if not await healthy():
                _ = self.updater.rollback()
                msg: str = (
                    "Signed update rolled back after failed health validation"
                )
                raise RuntimeError(msg)
            return verified

    @staticmethod
    async def _download(
        *,
        client: AsyncClient,
        url: str,
        destination: Path,
    ) -> None:
        """Stream a bounded remote update asset to a private temporary file.

        Args:
            client: TLS-verifying HTTP transport.
            url: Trusted HTTPS asset URL.
            destination: Private staging file.

        Raises:
            ValueError: Remote file exceeds maximum expected size.

        """
        size: int = 0
        async with client.stream(
            method="GET",
            url=url,
            follow_redirects=False,
        ) as response:
            _ = response.raise_for_status()
            async with await open_file(file=destination, mode="wb") as output:
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > Constants.maximum_download:
                        msg: str = "Update asset exceeds size limit"
                        raise ValueError(msg)
                    _ = await output.write(chunk)
        await to_thread(destination.chmod, 0o600)
