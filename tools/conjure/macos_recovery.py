"""Acquire and verify Apple macOS recovery images without third parties.

Apple's Internet Recovery service offers a ``BaseSystem.dmg`` together with a
signed chunklist. This module speaks that protocol itself: it requests the
offer over HTTPS, downloads the payload through Arach, and refuses to keep an
image unless the chunklist is signed by Apple and every chunk matches.

The payload CDN does not present a valid TLS certificate, so integrity rests
entirely on the chunklist signature rather than on the transport.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from http import HTTPStatus
from http.client import HTTPResponse, HTTPSConnection
from pathlib import Path
from platform import system
from secrets import token_hex
from shutil import move
from struct import Struct
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, Literal, Protocol, final
from urllib.parse import urlsplit

from tools.arach import Download, DownloadManager
from tools.conjure.qemu_images import ExportError

if TYPE_CHECKING:
    from urllib.parse import SplitResult
type OsType = Literal["default", "latest"]


@final
class Constants:
    """Protocol constants of Apple's recovery service.

    Attributes:
        session_host: Host that issues sessions and recovery offers.
        offer_path: Path that answers recovery-image requests.
        user_agent: User agent the service expects.
        timeout_seconds: Per-request network timeout.
        zero_serial: Placeholder serial accepted for generic requests.
        offer_keys: Keys every offer must contain.
        trusted_suffix: Host suffix every offered URL must end with.
        default_board: Board whose recovery offers macOS Sequoia.
        image_name: Base name of the installed Intel macOS recovery image.
        apple_system: ``platform.system()`` value of an Apple Mac.
        header: Layout of the chunklist header.
        chunk: Layout of one chunklist entry.
        header_size: Size of the chunklist header in bytes.
        chunk_size: Size of one chunklist entry in bytes.
        signature_size: Size of an RSA-2048 signature in bytes.
        public_exponent: RSA public exponent of Apple's signing key.
        public_modulus: RSA modulus of Apple's chunklist signing key.
        padding_fill: Count of ``ff`` bytes in the PKCS#1 v1.5 padding.
        digest_prefix: DER prefix that identifies a SHA-256 digest.

    """

    session_host: Final[str] = "osrecovery.apple.com"
    offer_path: Final[str] = "/InstallationPayload/RecoveryImage"
    user_agent: Final[str] = "InternetRecovery/1.0"
    timeout_seconds: Final[float] = 30.0
    zero_serial: Final[str] = "0" * 17
    offer_keys: Final[tuple[str, ...]] = (
        "AP",
        "AU",
        "AH",
        "AT",
        "CU",
        "CH",
        "CT",
    )
    trusted_suffix: Final[str] = ".apple.com"
    default_board: Final[str] = "Mac-7BA5B2D9E42DDD94"
    image_name: Final[str] = "macos-amd64-qemu"
    apple_system: Final[str] = "Darwin"
    header: Final[Struct] = Struct(format="<4sIBBBxQQQ")
    chunk: Final[Struct] = Struct(format="<I32s")
    header_size: Final[int] = header.size
    chunk_size: Final[int] = chunk.size
    signature_size: Final[int] = 256
    public_exponent: Final[int] = 0x10001
    public_modulus: Final[int] = int(
        (
            "c3e748cad9cd384329e10e25a91e43e1a762ff529ade578c935bddf9b13f2179"
            "d4855e6fc89e9e29ca12517d17dfa1edce0bebf0ea7b461ffe61d94e2bdf72c1"
            "96f89acd3536b644064014dae25a15db6bb0852ecbd120916318d1ccdea3c84c"
            "92ed743fc176d0baca920d3fcf3158aff731f88ce0623182a8ed67e650515f75"
            "745909f07d415f55fc15a35654d118c55a462d37a3acda08612f3f3f6571761e"
            "fccbcc299aee99b3a4fd6212ccfff5ef37a2c334e871191f7e1c31960e010a54"
            "e86fa3f62e6d6905e1cd57732410a3eb0c6b4defdabe9f59bf1618758c751cd5"
            "6cef851d1c0eaa1c558e37ac108da9089863d20e2e7e4bf475ec66fe6b3efdcf"
        ),
        base=16,
    )
    padding_fill: Final[int] = 202
    digest_prefix: Final[bytes] = bytes.fromhex(
        "003031300d060960864801650304020105000420",
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RecoveryRequest:
    """Select which recovery image to request.

    Attributes:
        board_id: Mac board identifier whose supported releases are offered.
        os_type: ``latest`` for the newest supported release, ``default``
            for the release the board shipped with.

    """

    board_id: str
    os_type: OsType = "latest"


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RecoveryOffer:
    """Describe one recovery image offer.

    Attributes:
        product: Apple product identifier of the image.
        image_url: Location of ``BaseSystem.dmg``.
        image_token: Asset token that authorises the image download.
        chunklist_url: Location of the signed chunklist.
        chunklist_token: Asset token that authorises the chunklist download.

    """

    product: str
    image_url: str
    image_token: str
    chunklist_url: str
    chunklist_token: str

    @property
    def image_download(self) -> Download:
        """Describe the authorised image download.

        Returns:
            Arach download carrying the asset token.

        """
        return _authorised(
            url=self.image_url,
            token=self.image_token,
            filename="BaseSystem.dmg",
        )

    @property
    def chunklist_download(self) -> Download:
        """Describe the authorised chunklist download.

        Returns:
            Arach download carrying the asset token.

        """
        return _authorised(
            url=self.chunklist_url,
            token=self.chunklist_token,
            filename="BaseSystem.chunklist",
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ChunkEntry:
    """Describe one signed chunk of the recovery image.

    Attributes:
        size: Chunk length in bytes.
        digest: Expected SHA-256 digest of the chunk.

    """

    size: int
    digest: bytes


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RecoveryImage:
    """Locate one verified recovery image on disk.

    Attributes:
        image: Verified ``BaseSystem.dmg`` path.
        chunklist: Signed chunklist stored beside the image.
        product: Apple product identifier, or empty when nothing was fetched.

    """

    image: Path
    chunklist: Path
    product: str = ""


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RecoveryTools:
    """Bundle the replaceable collaborators of a recovery fetch.

    Attributes:
        transport: Exchange used for the offer; HTTPS when ``None``.
        downloader: Downloader used for the payload; Arach when ``None``.
        modulus: Public modulus of the signing key; Apple's by default.

    """

    transport: Transport | None = None
    downloader: Downloader | None = None
    modulus: int = Constants.public_modulus


class Transport(Protocol):
    """Exchange one HTTP request with the recovery service."""

    def exchange(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> tuple[dict[str, str], bytes]:
        """Send one request.

        Args:
            method: HTTP method.
            path: Request path.
            headers: Request headers.
            body: Optional request body.

        Returns:
            Lower-cased response headers and the response body.

        """
        ...


class Downloader(Protocol):
    """Download authorised files into a directory."""

    def __call__(
        self,
        *,
        links: tuple[Download, ...],
        directory: Path,
    ) -> tuple[Path, ...]:
        """Download every link.

        Args:
            links: Downloads to perform.
            directory: Destination directory.

        Returns:
            Downloaded paths in link order.

        """
        ...


@final
class HttpsTransport:
    """Talk to the recovery service over HTTPS."""

    @staticmethod
    def exchange(
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> tuple[dict[str, str], bytes]:
        """Send one HTTPS request.

        Args:
            method: HTTP method.
            path: Request path.
            headers: Request headers.
            body: Optional request body.

        Returns:
            Lower-cased response headers and the response body.

        Raises:
            ExportError: When the service answers with an error status.

        """
        connection: HTTPSConnection = HTTPSConnection(
            host=Constants.session_host,
            timeout=Constants.timeout_seconds,
        )
        try:
            connection.request(
                method=method,
                url=path,
                body=body,
                headers=headers,
            )
            response: HTTPResponse = connection.getresponse()
            payload: bytes = response.read()
            if response.status != HTTPStatus.OK:
                msg: str = f"Recovery service answered HTTP {response.status}"
                raise ExportError(msg)
            received: dict[str, str] = {
                name.lower(): value for name, value in response.getheaders()
            }
        finally:
            connection.close()
        return received, payload


def _authorised(*, url: str, token: str, filename: str) -> Download:
    """Describe a download that carries Apple's asset token.

    Args:
        url: Asset location.
        token: Asset token from the offer.
        filename: Name to save the asset under.

    Returns:
        Arach download with the headers the CDN requires.

    """
    return Download(
        url=url,
        filename=filename,
        headers=(
            ("User-Agent", Constants.user_agent),
            ("Cookie", f"AssetToken={token}"),
        ),
    )


def _require_apple(*, url: str) -> str:
    """Accept only HTTP(S) locations on Apple's own domain.

    Args:
        url: Location offered by the service.

    Returns:
        The same location.

    Raises:
        ExportError: When the location is not an Apple HTTP(S) URL.

    """
    parts: SplitResult = urlsplit(url=url)
    host: str = parts.hostname or ""
    if parts.scheme not in {"http", "https"} or not host.endswith(
        Constants.trusted_suffix,
    ):
        msg: str = f"Recovery offer points outside Apple: {url}"
        raise ExportError(msg)
    return url


def parse_offer(*, text: str) -> RecoveryOffer:
    """Parse the service's ``KEY: value`` answer into an offer.

    Args:
        text: Response body of the recovery-image request.

    Returns:
        The offered image and chunklist.

    Raises:
        ExportError: When a required field is missing.

    """
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition(": ")
        if separator:
            fields[key] = value.strip()
    missing: list[str] = [
        key for key in Constants.offer_keys if key not in fields
    ]
    if missing:
        msg: str = f"Recovery offer lacks {', '.join(missing)}"
        raise ExportError(msg)
    return RecoveryOffer(
        product=fields["AP"],
        image_url=_require_apple(url=fields["AU"]),
        image_token=fields["AT"],
        chunklist_url=_require_apple(url=fields["CU"]),
        chunklist_token=fields["CT"],
    )


def _session_cookie(*, headers: dict[str, str]) -> str:
    """Extract the session cookie from a handshake response.

    Args:
        headers: Lower-cased response headers.

    Returns:
        The ``session=...`` cookie.

    Raises:
        ExportError: When no session cookie was issued.

    """
    for part in headers.get("set-cookie", "").split(sep="; "):
        if part.startswith("session="):
            return part
    msg: str = "Recovery service issued no session"
    raise ExportError(msg)


def request_offer(
    *,
    request: RecoveryRequest,
    transport: Transport | None = None,
) -> RecoveryOffer:
    """Ask Apple which recovery image a board may install.

    Args:
        request: Board and release selection.
        transport: Exchange used for the requests; HTTPS by default.

    Returns:
        The offered image and chunklist.

    """
    channel: Transport = HttpsTransport() if transport is None else transport
    base: dict[str, str] = {
        "Connection": "close",
        "User-Agent": Constants.user_agent,
    }
    handshake, _ = channel.exchange(
        method="GET",
        path="/",
        headers=base,
        body=None,
    )
    fields: dict[str, str] = {
        "cid": token_hex(nbytes=8).upper(),
        "sn": Constants.zero_serial,
        "bid": request.board_id,
        "k": token_hex(nbytes=32).upper(),
        "fg": token_hex(nbytes=32).upper(),
        "os": request.os_type,
    }
    _, answer = channel.exchange(
        method="POST",
        path=Constants.offer_path,
        headers={
            **base,
            "Cookie": _session_cookie(headers=handshake),
            "Content-Type": "text/plain",
        },
        body="\n".join(
            f"{key}={value}" for key, value in fields.items()
        ).encode(),
    )
    return parse_offer(text=answer.decode(encoding="utf-8"))


def _read_header(*, data: bytes) -> tuple[int, int]:
    """Validate a chunklist header.

    Args:
        data: Complete chunklist bytes.

    Returns:
        The chunk count and the signature method.

    Raises:
        ExportError: When the header is truncated or inconsistent.

    """
    msg: str
    if len(data) < Constants.header_size:
        msg = "Chunklist is truncated"
        raise ExportError(msg)
    (
        magic,
        size,
        version,
        chunk_method,
        signature_method,
        count,
        chunk_offset,
        signature_offset,
    ) = Constants.header.unpack_from(buffer=data)
    consistent: bool = (
        magic == b"CNKL"
        and size == Constants.header_size
        and version == 1
        and chunk_method == 1
        and signature_method in {1, 2}
        and count > 0
        and chunk_offset == Constants.header_size
        and signature_offset
        == Constants.header_size + Constants.chunk_size * count
    )
    if not consistent:
        msg = "Chunklist header is invalid"
        raise ExportError(msg)
    return count, signature_method


def _verify_signature(
    *,
    digest: bytes,
    signature: bytes,
    modulus: int,
) -> None:
    """Check an RSA PKCS#1 v1.5 SHA-256 signature over the chunklist.

    Args:
        digest: SHA-256 digest of the signed bytes.
        signature: Little-endian RSA signature.
        modulus: Public modulus of the signing key.

    Raises:
        ExportError: When the signature does not match.

    """
    expected: int = int.from_bytes(
        bytes=b"\x00\x01"
        + b"\xff" * Constants.padding_fill
        + Constants.digest_prefix
        + digest,
        byteorder="big",
    )
    recovered: int = pow(
        base=int.from_bytes(bytes=signature, byteorder="little"),
        exp=Constants.public_exponent,
        mod=modulus,
    )
    if recovered != expected:
        msg: str = "Chunklist signature is not valid"
        raise ExportError(msg)


def parse_chunklist(
    *,
    data: bytes,
    modulus: int = Constants.public_modulus,
) -> tuple[ChunkEntry, ...]:
    """Verify a signed chunklist and return its entries.

    Args:
        data: Complete chunklist bytes.
        modulus: Public modulus of the signing key; Apple's by default.

    Returns:
        The signed chunk sizes and digests in image order.

    Raises:
        ExportError: When the chunklist is malformed, unsigned or forged.

    """
    count, method = _read_header(data=data)
    end: int = Constants.header_size + Constants.chunk_size * count
    signature: bytes = data[end:]
    if method != 1 or len(signature) != Constants.signature_size:
        msg: str = "Chunklist is not signed"
        raise ExportError(msg)
    _verify_signature(
        digest=sha256(data=data[:end]).digest(),
        signature=signature,
        modulus=modulus,
    )
    return tuple(
        ChunkEntry(size=size, digest=digest)
        for size, digest in Constants.chunk.iter_unpack(
            data[Constants.header_size : end],
        )
    )


def verify_image(*, image: Path, entries: tuple[ChunkEntry, ...]) -> None:
    """Check every chunk of an image against its signed chunklist.

    Args:
        image: Recovery image to verify.
        entries: Signed chunk sizes and digests.

    Raises:
        ExportError: When a chunk is short, altered, or data trails the list.

    """
    with image.open(mode="rb") as stream:
        for number, entry in enumerate(iterable=entries, start=1):
            chunk: bytes = stream.read(entry.size)
            if len(chunk) != entry.size:
                msg: str = f"Recovery image chunk {number} is truncated"
                raise ExportError(msg)
            if sha256(data=chunk).digest() != entry.digest:
                msg = f"Recovery image chunk {number} does not match"
                raise ExportError(msg)
        if stream.read(1):
            msg = "Recovery image is larger than its chunklist"
            raise ExportError(msg)


def require_licence(*, accepted: bool, host: str | None = None) -> None:
    """Refuse to fetch macOS unless Apple's licence terms are respected.

    Apple's macOS licence permits macOS in a virtual machine only on
    Apple-branded hardware. An Apple Mac satisfies that by itself; any other
    host must acknowledge it explicitly.

    Args:
        accepted: Whether the user acknowledged the restriction.
        host: ``platform.system()`` value of this machine; detected when
            omitted.

    Raises:
        ExportError: When the host is not a Mac and nothing was accepted.

    """
    machine: str = system() if host is None else host
    if machine == Constants.apple_system or accepted:
        return
    msg: str = (
        "Apple's licence allows macOS virtual machines only on Apple "
        "hardware; pass --accept-apple-licence to confirm you comply"
    )
    raise ExportError(msg)


def arach_downloader(
    *,
    links: tuple[Download, ...],
    directory: Path,
) -> tuple[Path, ...]:
    """Download links with Arach.

    Args:
        links: Downloads to perform.
        directory: Destination directory.

    Returns:
        Downloaded paths in link order.

    """
    return DownloadManager(output_dir=directory).download(links=links)


def fetch_recovery(
    *,
    request: RecoveryRequest,
    directory: Path,
    name: str,
    tools: RecoveryTools | None = None,
) -> RecoveryImage:
    """Fetch, verify and install one recovery image.

    A complete verified pair already in ``directory`` is verified again and
    reused without any network traffic. An existing pair that fails
    verification is reported, never overwritten.

    Args:
        request: Board and release selection.
        directory: Directory that receives ``NAME.dmg`` and ``NAME.chunklist``.
        name: Base name of the installed files.
        tools: Replaceable collaborators; real network and Arach by default.

    Returns:
        The verified image and its chunklist.

    """
    settings: RecoveryTools = RecoveryTools() if tools is None else tools
    download: Downloader = settings.downloader or arach_downloader
    image: Path = directory / f"{name}.dmg"
    chunklist: Path = directory / f"{name}.chunklist"
    if image.is_file() and chunklist.is_file():
        verify_image(
            image=image,
            entries=parse_chunklist(
                data=chunklist.read_bytes(),
                modulus=settings.modulus,
            ),
        )
        return RecoveryImage(image=image, chunklist=chunklist)
    offer: RecoveryOffer = request_offer(
        request=request,
        transport=settings.transport,
    )
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".recovery-", dir=directory) as staging:
        fetched_chunklist, fetched_image = download(
            links=(offer.chunklist_download, offer.image_download),
            directory=Path(staging),
        )
        verify_image(
            image=fetched_image,
            entries=parse_chunklist(
                data=fetched_chunklist.read_bytes(),
                modulus=settings.modulus,
            ),
        )
        _ = move(src=fetched_image, dst=image)
        _ = move(src=fetched_chunklist, dst=chunklist)
    return RecoveryImage(
        image=image,
        chunklist=chunklist,
        product=offer.product,
    )
