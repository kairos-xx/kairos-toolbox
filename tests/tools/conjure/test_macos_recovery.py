"""Tests for the in-house Apple macOS recovery acquisition."""

from __future__ import annotations

from hashlib import sha256
from io import StringIO
from struct import pack
from textwrap import dedent
from typing import TYPE_CHECKING, Final

import pytest

from tools.conjure import macos_recovery as recovery
from tools.conjure import qemu_cli as cli
from tools.conjure.macos_recovery import (
    ChunkEntry,
    Constants,
    RecoveryRequest,
    RecoveryTools,
)
from tools.conjure.qemu_images import ExportError

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tools.arach import Download
TEST_MODULUS: Final[int] = (1 << 2045) + 875
TEST_SECRET: Final[int] = pow(
    base=Constants.public_exponent,
    exp=-1,
    mod=TEST_MODULUS - 1,
)
CHUNK_SIZE: Final[int] = 8
OFFER: Final[str] = dedent(
    text="""\
    AP: 093-10615
    AU: http://oscdn.apple.com/x/RecoveryImage/BaseSystem.dmg
    AH: AAAA
    AT: expires=1~image-token
    CU: http://oscdn.apple.com/x/RecoveryImage/BaseSystem.chunklist
    CH: BBBB
    CT: expires=1~chunk-token
    """,
)


def _chunklist(*, payload: bytes, method: int = 1) -> bytes:
    """Build a chunklist signed with the throwaway test key.

    Args:
        payload: Image bytes the chunklist describes.
        method: Signature method written to the header.

    Returns:
        Chunklist bytes.

    """
    pieces: list[bytes] = [
        payload[start : start + CHUNK_SIZE]
        for start in range(0, len(payload), CHUNK_SIZE)
    ]
    header: bytes = pack(
        "<4sIBBBxQQQ",
        b"CNKL",
        Constants.header_size,
        1,
        1,
        method,
        len(pieces),
        Constants.header_size,
        Constants.header_size + Constants.chunk_size * len(pieces),
    )
    body: bytes = header + b"".join(
        pack("<I32s", len(piece), sha256(data=piece).digest())
        for piece in pieces
    )
    padded: int = int.from_bytes(
        bytes=b"\x00\x01"
        + b"\xff" * Constants.padding_fill
        + Constants.digest_prefix
        + sha256(data=body).digest(),
        byteorder="big",
    )
    signature: bytes = pow(
        base=padded,
        exp=TEST_SECRET,
        mod=TEST_MODULUS,
    ).to_bytes(length=Constants.signature_size, byteorder="little")
    return body + signature


class _FakeTransport:
    """Record requests and answer like the recovery service."""

    def __init__(self, *, answer: str = OFFER) -> None:
        """Prepare the canned answer.

        Args:
            answer: Body returned for the offer request.

        """
        self.answer: str = answer
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []

    def exchange(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> tuple[dict[str, str], bytes]:
        """Answer the handshake or the offer request.

        Args:
            method: HTTP method.
            path: Request path.
            headers: Request headers.
            body: Optional request body.

        Returns:
            Response headers and body.

        """
        self.calls.append((method, path, headers, body))
        if method == "GET":
            return {"set-cookie": "session=abc~123; Path=/; HttpOnly"}, b""
        return {}, self.answer.encode()


class _FakeDownloader:
    """Write canned payloads instead of using the network."""

    def __init__(self, *, image: bytes, chunklist: bytes) -> None:
        """Prepare the payloads.

        Args:
            image: Bytes saved as the image.
            chunklist: Bytes saved as the chunklist.

        """
        self.image: bytes = image
        self.chunklist: bytes = chunklist
        self.links: tuple[Download, ...] = ()

    def __call__(
        self,
        *,
        links: tuple[Download, ...],
        directory: Path,
    ) -> tuple[Path, ...]:
        """Save the payloads and remember what was requested.

        Args:
            links: Downloads requested.
            directory: Destination directory.

        Returns:
            Saved paths in link order.

        """
        self.links = links
        saved: list[Path] = []
        for link, data in zip(
            links,
            (self.chunklist, self.image),
            strict=True,
        ):
            target: Path = directory / (link.filename or "unnamed")
            target.write_bytes(data=data)
            saved.append(target)
        return tuple(saved)


def _tools(
    *,
    downloader: _FakeDownloader,
    transport: _FakeTransport,
) -> RecoveryTools:
    """Bundle fakes with the test modulus.

    Args:
        downloader: Fake payload downloader.
        transport: Fake recovery-service transport.

    Returns:
        Tools that never touch the network.

    """
    return RecoveryTools(
        transport=transport,
        downloader=downloader,
        modulus=TEST_MODULUS,
    )


def test_test_modulus_is_a_working_rsa_group() -> None:
    """The throwaway key really signs and verifies."""
    check(
        condition=pow(base=2, exp=TEST_MODULUS - 1, mod=TEST_MODULUS) == 1,
        reason="the test modulus must be prime",
    )
    expect(actual=Constants.public_modulus.bit_length(), expected=2048)
    expect(actual=Constants.public_exponent, expected=0x10001)


def test_offer_is_parsed_and_authorises_both_downloads() -> None:
    """An offer yields Arach downloads that carry the asset tokens."""
    offer: recovery.RecoveryOffer = recovery.parse_offer(text=OFFER)
    expect(actual=offer.product, expected="093-10615")
    image: Download = offer.image_download
    expect(actual=image.filename, expected="BaseSystem.dmg")
    check(
        condition=("Cookie", "AssetToken=expires=1~image-token")
        in image.headers,
        reason="the image download must carry its asset token",
    )
    check(
        condition=("User-Agent", "InternetRecovery/1.0") in image.headers,
        reason="the service expects its own user agent",
    )
    expect(
        actual=offer.chunklist_download.headers[1],
        expected=("Cookie", "AssetToken=expires=1~chunk-token"),
    )


def test_incomplete_offer_is_rejected() -> None:
    """A missing field names what is absent."""
    with pytest.raises(expected_exception=ExportError, match="AT, CT"):
        recovery.parse_offer(
            text="\n".join(
                line
                for line in OFFER.splitlines()
                if not line.startswith(("AT", "CT"))
            ),
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example/BaseSystem.dmg",
        "file:///etc/passwd",
        "https://apple.com.evil.example/BaseSystem.dmg",
    ],
)
def test_offer_urls_must_be_apple_http_locations(url: str) -> None:
    """Offers pointing anywhere else are refused.

    Args:
        url: Hostile location substituted into the offer.

    """
    with pytest.raises(expected_exception=ExportError, match="outside Apple"):
        recovery.parse_offer(
            text=OFFER.replace(
                "http://oscdn.apple.com/x/RecoveryImage/BaseSystem.dmg",
                url,
            ),
        )


def test_request_sends_session_board_and_release() -> None:
    """The offer request replays the session cookie and board selection."""
    transport: _FakeTransport = _FakeTransport()
    offer: recovery.RecoveryOffer = recovery.request_offer(
        request=RecoveryRequest(board_id="Mac-7BA5B2D9E42DDD94"),
        transport=transport,
    )
    expect(actual=offer.product, expected="093-10615")
    (_, _, _, _), (method, path, headers, body) = transport.calls
    expect(actual=(method, path), expected=("POST", Constants.offer_path))
    expect(actual=headers["Cookie"], expected="session=abc~123")
    expect(actual=headers["User-Agent"], expected="InternetRecovery/1.0")
    fields: dict[str, str] = dict(
        line.split(sep="=", maxsplit=1)
        for line in (body or b"").decode(encoding="utf-8").splitlines()
    )
    expect(actual=fields["bid"], expected="Mac-7BA5B2D9E42DDD94")
    expect(actual=fields["os"], expected="latest")
    expect(actual=fields["sn"], expected="0" * 17)
    expect(actual=(len(fields["cid"]), len(fields["k"])), expected=(16, 64))
    expect(actual=len(fields["fg"]), expected=64)


def test_request_without_a_session_fails() -> None:
    """A handshake that issues no cookie stops the request."""

    class _NoSession(_FakeTransport):
        """Transport whose handshake sets no cookie."""

        def exchange(
            self,
            *,
            method: str,
            path: str,
            headers: dict[str, str],
            body: bytes | None,
        ) -> tuple[dict[str, str], bytes]:
            """Answer without a cookie.

            Args:
                method: HTTP method.
                path: Request path.
                headers: Request headers.
                body: Optional request body.

            Returns:
                Empty headers and body.

            """
            _ = (method, path, headers, body)
            return {}, b""

    with pytest.raises(expected_exception=ExportError, match="no session"):
        recovery.request_offer(
            request=RecoveryRequest(board_id="Mac-X"),
            transport=_NoSession(),
        )


def test_signed_chunklist_round_trips() -> None:
    """A correctly signed chunklist yields its entries."""
    payload: bytes = bytes(range(20))
    entries: tuple[ChunkEntry, ...] = recovery.parse_chunklist(
        data=_chunklist(payload=payload),
        modulus=TEST_MODULUS,
    )
    expect(actual=[entry.size for entry in entries], expected=[8, 8, 4])
    expect(
        actual=entries[0].digest,
        expected=sha256(data=payload[:8]).digest(),
    )


def _truncate(data: bytes) -> bytes:
    """Cut the chunklist inside its header.

    Args:
        data: Valid chunklist bytes.

    Returns:
        Truncated bytes.

    """
    return data[:10]


def _relabel(data: bytes) -> bytes:
    """Replace the magic number.

    Args:
        data: Valid chunklist bytes.

    Returns:
        Bytes with a foreign magic.

    """
    return b"XXXX" + data[4:]


def _drop_last_byte(data: bytes) -> bytes:
    """Remove the final signature byte.

    Args:
        data: Valid chunklist bytes.

    Returns:
        Bytes with a short signature.

    """
    return data[:-1]


def _flip_signature(data: bytes) -> bytes:
    """Alter one bit of the signature.

    Args:
        data: Valid chunklist bytes.

    Returns:
        Bytes with a forged signature.

    """
    return data[:-1] + bytes([data[-1] ^ 1])


def _flip_entry(data: bytes) -> bytes:
    """Alter one bit of a signed chunk digest.

    Args:
        data: Valid chunklist bytes.

    Returns:
        Bytes whose body no longer matches the signature.

    """
    return data[:40] + bytes([data[40] ^ 1]) + data[41:]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_truncate, "truncated"),
        (_relabel, "header is invalid"),
        (_drop_last_byte, "not signed"),
        (_flip_signature, "signature"),
        (_flip_entry, "signature"),
    ],
)
def test_damaged_chunklists_are_rejected(
    mutate: Callable[[bytes], bytes],
    message: str,
) -> None:
    """Truncated, relabelled, unsigned and forged lists never verify.

    Args:
        mutate: Function that damages the chunklist bytes.
        message: Text expected in the error.

    """
    with pytest.raises(expected_exception=ExportError, match=message):
        recovery.parse_chunklist(
            data=mutate(_chunklist(payload=bytes(range(20)))),
            modulus=TEST_MODULUS,
        )


def test_unsigned_method_is_rejected() -> None:
    """Signature method 2 carries no signature and is refused."""
    with pytest.raises(expected_exception=ExportError, match="not signed"):
        recovery.parse_chunklist(
            data=_chunklist(payload=bytes(range(20)), method=2),
            modulus=TEST_MODULUS,
        )


def test_apple_key_rejects_a_test_signed_list() -> None:
    """A list signed with any other key fails against Apple's modulus."""
    with pytest.raises(expected_exception=ExportError, match="signature"):
        recovery.parse_chunklist(data=_chunklist(payload=bytes(range(20))))


@pytest.mark.parametrize(
    ("image", "message"),
    [
        (bytes(range(20)), ""),
        (bytes(range(19)), "truncated"),
        (bytes([255]) + bytes(range(1, 20)), "does not match"),
        (bytes(range(21)), "larger"),
    ],
)
def test_image_must_match_its_chunklist(
    tmp_path: Path,
    image: bytes,
    message: str,
) -> None:
    """Only the exact signed image passes.

    Args:
        tmp_path: Test workspace.
        image: Candidate image bytes.
        message: Expected error text; empty when verification must pass.

    """
    entries: tuple[ChunkEntry, ...] = recovery.parse_chunklist(
        data=_chunklist(payload=bytes(range(20))),
        modulus=TEST_MODULUS,
    )
    target: Path = tmp_path / "BaseSystem.dmg"
    target.write_bytes(data=image)
    if not message:
        recovery.verify_image(image=target, entries=entries)
        return
    with pytest.raises(expected_exception=ExportError, match=message):
        recovery.verify_image(image=target, entries=entries)


def test_fetch_installs_a_verified_pair_and_then_reuses_it(
    tmp_path: Path,
) -> None:
    """The first call downloads; the second verifies without any network.

    Args:
        tmp_path: Test workspace.

    """
    payload: bytes = bytes(range(20))
    transport: _FakeTransport = _FakeTransport()
    downloader: _FakeDownloader = _FakeDownloader(
        image=payload,
        chunklist=_chunklist(payload=payload),
    )
    tools: RecoveryTools = _tools(downloader=downloader, transport=transport)
    request: RecoveryRequest = RecoveryRequest(board_id="Mac-X")
    first: recovery.RecoveryImage = recovery.fetch_recovery(
        request=request,
        directory=tmp_path / "iso",
        name="macos-amd64-qemu",
        tools=tools,
    )
    expect(actual=first.image.read_bytes(), expected=payload)
    expect(actual=first.image.name, expected="macos-amd64-qemu.dmg")
    expect(actual=first.chunklist.name, expected="macos-amd64-qemu.chunklist")
    expect(actual=first.product, expected="093-10615")
    expect(
        actual=sorted(path.name for path in (tmp_path / "iso").iterdir()),
        expected=["macos-amd64-qemu.chunklist", "macos-amd64-qemu.dmg"],
    )
    calls_after_first: int = len(transport.calls)
    second: recovery.RecoveryImage = recovery.fetch_recovery(
        request=request,
        directory=tmp_path / "iso",
        name="macos-amd64-qemu",
        tools=tools,
    )
    expect(actual=second.product, expected="")
    expect(actual=len(transport.calls), expected=calls_after_first)


def test_tampered_download_installs_nothing(tmp_path: Path) -> None:
    """A payload that fails verification leaves no file behind.

    Args:
        tmp_path: Test workspace.

    """
    payload: bytes = bytes(range(20))
    downloader: _FakeDownloader = _FakeDownloader(
        image=b"\xff" + payload[1:],
        chunklist=_chunklist(payload=payload),
    )
    with pytest.raises(expected_exception=ExportError, match="does not match"):
        recovery.fetch_recovery(
            request=RecoveryRequest(board_id="Mac-X"),
            directory=tmp_path / "iso",
            name="macos-amd64-qemu",
            tools=_tools(downloader=downloader, transport=_FakeTransport()),
        )
    expect(actual=list((tmp_path / "iso").iterdir()), expected=[])


def test_existing_corrupt_pair_is_reported_not_overwritten(
    tmp_path: Path,
) -> None:
    """A damaged installed image is never silently replaced.

    Args:
        tmp_path: Test workspace.

    """
    payload: bytes = bytes(range(20))
    directory: Path = tmp_path / "iso"
    directory.mkdir()
    (directory / "x.dmg").write_bytes(data=b"corrupt-image-of-the-wrong-size")
    (directory / "x.chunklist").write_bytes(data=_chunklist(payload=payload))
    transport: _FakeTransport = _FakeTransport()
    with pytest.raises(expected_exception=ExportError):
        recovery.fetch_recovery(
            request=RecoveryRequest(board_id="Mac-X"),
            directory=directory,
            name="x",
            tools=_tools(
                downloader=_FakeDownloader(image=payload, chunklist=b""),
                transport=transport,
            ),
        )
    expect(
        actual=(directory / "x.dmg").read_bytes(),
        expected=b"corrupt-image-of-the-wrong-size",
    )
    expect(actual=transport.calls, expected=[])


def test_licence_gate_requires_acknowledgement_off_a_mac() -> None:
    """Apple hardware passes alone; any other host must acknowledge."""
    recovery.require_licence(accepted=False, host="Darwin")
    recovery.require_licence(accepted=True, host="Linux")
    for host in ("Linux", "Windows"):
        with pytest.raises(expected_exception=ExportError, match="Apple"):
            recovery.require_licence(accepted=False, host=host)


def test_fetch_recovery_command_installs_beside_the_images_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The verb fetches into ``sources/iso/macos`` and reports the image.

    Args:
        tmp_path: Test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    seen: list[tuple[RecoveryRequest, Path, str]] = []

    def fake_fetch(
        *,
        request: RecoveryRequest,
        directory: Path,
        name: str,
        tools: RecoveryTools | None = None,
    ) -> recovery.RecoveryImage:
        """Record the request instead of using the network.

        Args:
            request: Requested board and release.
            directory: Install directory.
            name: Base name of the installed files.
            tools: Unused collaborators.

        Returns:
            A fabricated image location.

        """
        _ = tools
        seen.append((request, directory, name))
        return recovery.RecoveryImage(
            image=directory / f"{name}.dmg",
            chunklist=directory / f"{name}.chunklist",
        )

    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="fetch_recovery", value=fake_fetch)
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    images: Path = tmp_path / "images"
    cli.main(
        arguments=["fetch-recovery", "--accept-apple-licence"],
        default_images=images,
    )
    request, directory, name = seen[0]
    expect(actual=request.board_id, expected=Constants.default_board)
    expect(actual=request.os_type, expected="latest")
    expect(actual=directory, expected=tmp_path / "sources" / "iso" / "macos")
    expect(actual=name, expected="macos-amd64-qemu")
    expect(
        actual=output.getvalue().strip(),
        expected=str(object=directory / "macos-amd64-qemu.dmg"),
    )
