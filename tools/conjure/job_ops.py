"""Operational support for the job service.

Prometheus-format metrics, an optional tracing hook, HMAC-signed webhooks
with an outbound-address policy, and checksum-verified database backups.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import file_digest, sha256
from hmac import HMAC, compare_digest
from hmac import new as hmac_new
from ipaddress import ip_address
from sqlite3 import Connection as SQLiteConnection
from sqlite3 import connect
from typing import TYPE_CHECKING, Final, Protocol, final, override
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from contextlib import AbstractContextManager
    from pathlib import Path
    from urllib.parse import SplitResult


class OpsError(ValueError):
    """Raised when a webhook, signature or backup fails verification."""


@final
class Constants:
    """Fixed values of the operations layer.

    Attributes:
        metric_prefix: Prefix of every exported metric.
        signature_version: Scheme label in the signature header.
        tolerance_seconds: Oldest accepted webhook timestamp.
        checksum_suffix: Suffix of a backup's checksum file.
        integrity_ok: Result of a healthy ``PRAGMA integrity_check``.
        delivered_below: First HTTP status that is not a success.

    """

    metric_prefix: Final[str] = "conjure_jobs"
    signature_version: Final[str] = "v1"
    tolerance_seconds: Final[int] = 300
    checksum_suffix: Final[str] = ".sha256"
    integrity_ok: Final[str] = "ok"
    delivered_below: Final[int] = 300


def render_metrics(*, counts: Mapping[str, int]) -> str:
    """Render job counts in the Prometheus text exposition format.

    Args:
        counts: Number of jobs per status.

    Returns:
        Text a Prometheus server can scrape.

    """
    name: str = f"{Constants.metric_prefix}"
    lines: list[str] = [
        f"# HELP {name} Jobs by status.",
        f"# TYPE {name} gauge",
    ]
    lines.extend(
        f'{name}{{status="{status}"}} {counts[status]}'
        for status in sorted(counts)
    )
    return "\n".join(lines) + "\n"


class Tracer(Protocol):
    """Creates spans around units of work."""

    def span(
        self,
        *,
        name: str,
        attributes: Mapping[str, str],
    ) -> AbstractContextManager[None]:
        """Open a span that closes when the context exits.

        Args:
            name: Span name.
            attributes: Span attributes.

        Returns:
            A context manager that ends the span on exit.

        """
        ...


class NullTracer(Tracer):
    """Tracer that records nothing."""

    @override
    @contextmanager
    def span(
        self,
        *,
        name: str,
        attributes: Mapping[str, str],
    ) -> Generator[None]:
        """Open a span that does nothing.

        Args:
            name: Span name.
            attributes: Span attributes.

        Yields:
            Nothing.

        """
        del name, attributes
        yield


class OpenTelemetryTracer:
    """Adapt an OpenTelemetry tracer to the :class:`Tracer` protocol."""

    def __init__(self, *, tracer: OtelTracer) -> None:
        """Wrap a tracer.

        Args:
            tracer: ``opentelemetry.trace.Tracer`` (or compatible).

        """
        self._tracer: OtelTracer = tracer

    @contextmanager
    def span(
        self,
        *,
        name: str,
        attributes: Mapping[str, str],
    ) -> Generator[None]:
        """Open an OpenTelemetry span as the current span.

        Args:
            name: Span name.
            attributes: Span attributes.

        Yields:
            Nothing; the span is current for the body.

        """
        with self._tracer.start_as_current_span(
            name=name,
            attributes=dict(attributes),
        ):
            yield


class SpanHandle(Protocol):
    """Whatever a tracer yields for the span; the adapter never inspects it."""


class OtelTracer(Protocol):
    """The slice of an OpenTelemetry tracer that is used."""

    def start_as_current_span(
        self,
        name: str,
        *,
        attributes: Mapping[str, str],
    ) -> AbstractContextManager[SpanHandle]:
        """Start a span and make it current.

        Args:
            name: Span name.
            attributes: Span attributes.

        Returns:
            A context manager that ends the span on exit.

        """
        ...


def sign_webhook(*, secret: str, timestamp: int, body: bytes) -> str:
    """Sign a webhook body so receivers can authenticate it.

    Args:
        secret: Shared signing secret.
        timestamp: Unix time of the delivery.
        body: Exact request body.

    Returns:
        Header value ``t=<timestamp>,v1=<hex hmac>``.

    """
    mac: HMAC = hmac_new(
        key=secret.encode(encoding="utf-8"),
        msg=f"{timestamp}.".encode() + body,
        digestmod=sha256,
    )
    return f"t={timestamp},{Constants.signature_version}={mac.hexdigest()}"


def verify_webhook(
    *,
    secret: str,
    header: str,
    body: bytes,
    now: float,
) -> None:
    """Check a webhook signature and its freshness.

    Args:
        secret: Shared signing secret.
        header: Received signature header.
        body: Exact request body.
        now: Current Unix time.

    Raises:
        OpsError: When the header is malformed, stale or does not match.

    """
    try:
        fields: dict[str, str] = dict(
            part.split(sep="=", maxsplit=1) for part in header.split(sep=",")
        )
        timestamp: int = int(fields["t"])
        received: str = fields[Constants.signature_version]
    except (KeyError, ValueError) as error:
        msg: str = "Malformed webhook signature"
        raise OpsError(msg) from error
    if abs(now - timestamp) > Constants.tolerance_seconds:
        msg = "Webhook timestamp outside the tolerance"
        raise OpsError(msg)
    expected: str = sign_webhook(
        secret=secret,
        timestamp=timestamp,
        body=body,
    ).split(sep=f"{Constants.signature_version}=")[1]
    if not compare_digest(expected, received):
        msg = "Webhook signature mismatch"
        raise OpsError(msg)


def check_webhook_target(
    *,
    url: str,
    resolve: Callable[[str], list[str]],
) -> None:
    """Refuse destinations that would reach internal services.

    The address is resolved here, but the sender connects later, so this
    check does not stop DNS rebinding; pair it with an egress allowlist.

    Args:
        url: Destination URL.
        resolve: Maps a host name to its IP addresses.

    Raises:
        OpsError: When the scheme is not HTTPS, the host is missing, or any
            address is private, loopback, link-local or otherwise not
            globally routable.

    """
    parts: SplitResult = urlsplit(url=url)
    if parts.scheme != "https" or not parts.hostname:
        msg: str = "Webhook URL must be an https URL with a host"
        raise OpsError(msg)
    addresses: list[str] = resolve(parts.hostname)
    if not addresses or any(
        not ip_address(address=address).is_global for address in addresses
    ):
        msg = "Webhook host resolves to a non-public address"
        raise OpsError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class WebhookRequest:
    """What to deliver and how to sign it.

    Attributes:
        url: Destination URL.
        body: Exact request body.
        secret: Shared signing secret.
        now: Current Unix time, used for the signature timestamp.

    """

    url: str
    body: bytes
    secret: str
    now: float


@dataclass(frozen=True, slots=True, kw_only=True)
class WebhookTransport:
    """How a webhook reaches the network.

    Attributes:
        resolve: Maps a host name to its IP addresses.
        post: Sends ``(url, body, headers)`` and returns the HTTP status.
        attempts: Most deliveries to try.

    """

    resolve: Callable[[str], list[str]]
    post: Callable[[str, bytes, dict[str, str]], int]
    attempts: int = 3


def deliver_webhook(
    *,
    request: WebhookRequest,
    transport: WebhookTransport,
) -> bool:
    """Send one signed webhook, retrying transient failures.

    The destination is checked first, so a refused address is never
    contacted. Any HTTP status below 300 counts as delivered; others and
    connection errors are retried up to ``transport.attempts`` times.

    Args:
        request: Destination, body, signing secret and time.
        transport: Address resolution, sender and retry budget.

    Returns:
        ``True`` once a delivery succeeded, ``False`` when all failed.

    """
    check_webhook_target(url=request.url, resolve=transport.resolve)
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "X-Conjure-Signature": sign_webhook(
            secret=request.secret,
            timestamp=int(request.now),
            body=request.body,
        ),
    }
    for _ in range(transport.attempts):
        try:
            status: int = transport.post(request.url, request.body, headers)
        except OSError:
            continue
        if status < Constants.delivered_below:
            return True
    return False


def backup_database(*, source: Path, destination: Path) -> str:
    """Copy a live SQLite database consistently and record its checksum.

    Args:
        source: Database to back up.
        destination: Backup file to create; it must not exist.

    Returns:
        The SHA-256 digest of the backup.

    Raises:
        OpsError: When the destination already exists.

    """
    if destination.exists():
        msg: str = "Backup destination already exists"
        raise OpsError(msg)
    origin: SQLiteConnection = connect(database=source)
    copy: SQLiteConnection = connect(database=destination)
    try:
        origin.backup(target=copy)
    finally:
        copy.close()
        origin.close()
    digest: str = _digest(path=destination)
    _ = destination.with_name(
        name=destination.name + Constants.checksum_suffix,
    ).write_text(data=digest, encoding="utf-8")
    return digest


def restore_database(*, backup: Path, destination: Path) -> None:
    """Restore a backup after verifying its checksum and integrity.

    Args:
        backup: Backup file made by :func:`backup_database`.
        destination: Database file to create; it must not exist.

    Raises:
        OpsError: When the checksum file is missing or wrong, the database
            is corrupt, or the destination already exists.

    """
    checksum: Path = backup.with_name(
        name=backup.name + Constants.checksum_suffix,
    )
    if destination.exists():
        msg: str = "Restore destination already exists"
        raise OpsError(msg)
    if not checksum.is_file() or _digest(path=backup) != checksum.read_text(
        encoding="utf-8",
    ):
        msg = "Backup checksum missing or mismatched"
        raise OpsError(msg)
    origin: SQLiteConnection = connect(database=backup)
    try:
        row: tuple[str] | None = origin.execute(
            "PRAGMA integrity_check",
        ).fetchone()
        if row is None or row[0] != Constants.integrity_ok:
            msg = "Backup failed the integrity check"
            raise OpsError(msg)
        copy: SQLiteConnection = connect(database=destination)
        try:
            origin.backup(target=copy)
        finally:
            copy.close()
    finally:
        origin.close()


def _digest(*, path: Path) -> str:
    """Hash a file.

    Args:
        path: File to hash.

    Returns:
        Hex SHA-256 digest.

    """
    with path.open(mode="rb") as stream:
        return file_digest(stream, "sha256").hexdigest()
