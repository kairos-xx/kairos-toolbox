"""Tests for metrics, tracing, webhooks and backups."""

from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
from sqlite3 import DatabaseError, connect
from typing import TYPE_CHECKING, Final, final

import pytest

from tools.conjure.job_ops import (
    NullTracer,
    OpenTelemetryTracer,
    OpsError,
    WebhookRequest,
    WebhookTransport,
    backup_database,
    check_webhook_target,
    deliver_webhook,
    render_metrics,
    restore_database,
    sign_webhook,
    verify_webhook,
)

from .helpers import check, expect


@final
class Constants:
    """Group module-level constants.

    Attributes:
        secret: Grouped module constant.
        short: Grouped module constant.

    """

    secret: Final[str] = "s" + "3cret"
    short: Final[str] = "s"


if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from pathlib import Path
    from sqlite3 import Connection as SQLiteConnection


def test_metrics_use_the_prometheus_text_format() -> None:
    """Each status is one labelled sample, sorted, with HELP and TYPE."""
    text: str = render_metrics(counts={"running": 2, "queued": 5})
    expect(
        actual=text.splitlines(),
        expected=[
            "# HELP conjure_jobs Jobs by status.",
            "# TYPE conjure_jobs gauge",
            'conjure_jobs{status="queued"} 5',
            'conjure_jobs{status="running"} 2',
        ],
    )


def test_signatures_verify_and_detect_tampering() -> None:
    """A body signed with the secret verifies; any change does not."""
    header: str = sign_webhook(
        secret=Constants.secret,
        timestamp=1000,
        body=b"{}",
    )
    verify_webhook(
        secret=Constants.secret,
        header=header,
        body=b"{}",
        now=1010,
    )
    for secret, body in (("other", b"{}"), ("s3cret", b"{ }")):
        with pytest.raises(expected_exception=OpsError, match="mismatch"):
            verify_webhook(secret=secret, header=header, body=body, now=1010)


def test_stale_and_malformed_signatures_are_rejected() -> None:
    """Old timestamps and garbage headers fail before comparison."""
    header: str = sign_webhook(
        secret=Constants.short,
        timestamp=1000,
        body=b"x",
    )
    with pytest.raises(expected_exception=OpsError, match="tolerance"):
        verify_webhook(
            secret=Constants.short,
            header=header,
            body=b"x",
            now=5000,
        )
    for bad in ("", "nonsense", "t=abc,v1=ff", "t=1"):
        with pytest.raises(expected_exception=OpsError, match="Malformed"):
            verify_webhook(
                secret=Constants.short,
                header=bad,
                body=b"x",
                now=1,
            )


@pytest.mark.parametrize(
    argnames=("url", "addresses"),
    argvalues=[
        ("http://example.com/hook", ["93.184.216.34"]),
        ("https:///hook", ["93.184.216.34"]),
        ("https://example.com/hook", []),
        ("https://internal/hook", ["10.0.0.5"]),
        ("https://loop/hook", ["127.0.0.1"]),
        ("https://meta/hook", ["169.254.169.254"]),
        ("https://mixed/hook", ["93.184.216.34", "192.168.1.1"]),
    ],
)
def test_unsafe_webhook_targets_are_refused(
    url: str,
    addresses: list[str],
) -> None:
    """Non-HTTPS URLs and non-public addresses never pass.

    Args:
        url: Destination.
        addresses: What the host resolves to.

    """
    with pytest.raises(expected_exception=OpsError, match="Webhook"):
        check_webhook_target(url=url, resolve=lambda _host: addresses)


def test_public_https_targets_pass() -> None:
    """A globally routable HTTPS host is accepted."""
    check_webhook_target(
        url="https://example.com/hook",
        resolve=lambda _host: ["93.184.216.34"],
    )


def _database(*, path: Path) -> None:
    """Create a small database.

    Args:
        path: Database file.

    """
    db: SQLiteConnection = connect(database=path)
    db.execute("CREATE TABLE t (v TEXT)")
    db.execute("INSERT INTO t VALUES ('kept')")
    db.commit()
    db.close()


def test_backup_and_restore_round_trip(tmp_path: Path) -> None:
    """A restored database holds the backed-up rows.

    Args:
        tmp_path: Isolated workspace.

    """
    _database(path=tmp_path / "live.db")
    digest: str = backup_database(
        source=tmp_path / "live.db",
        destination=tmp_path / "b.db",
    )
    expect(actual=len(digest), expected=64)
    restore_database(backup=tmp_path / "b.db", destination=tmp_path / "r.db")
    db: SQLiteConnection = connect(database=tmp_path / "r.db")
    expect(
        actual=db.execute("SELECT v FROM t").fetchall(),
        expected=[("kept",)],
    )
    db.close()


def test_backups_never_overwrite(tmp_path: Path) -> None:
    """Existing destinations are refused for both operations.

    Args:
        tmp_path: Isolated workspace.

    """
    _database(path=tmp_path / "live.db")
    (tmp_path / "b.db").write_bytes(data=b"x")
    with pytest.raises(expected_exception=OpsError, match="exists"):
        _ = backup_database(
            source=tmp_path / "live.db",
            destination=tmp_path / "b.db",
        )
    _ = backup_database(
        source=tmp_path / "live.db",
        destination=tmp_path / "c.db",
    )
    with pytest.raises(expected_exception=OpsError, match="exists"):
        restore_database(
            backup=tmp_path / "c.db",
            destination=tmp_path / "live.db",
        )


def test_restore_rejects_a_modified_backup(tmp_path: Path) -> None:
    """A backup altered after creation, or without a checksum, is refused.

    Args:
        tmp_path: Isolated workspace.

    """
    _database(path=tmp_path / "live.db")
    _ = backup_database(
        source=tmp_path / "live.db",
        destination=tmp_path / "b.db",
    )
    with (tmp_path / "b.db").open(mode="ab") as stream:
        _ = stream.write(b"tamper")
    with pytest.raises(expected_exception=OpsError, match="checksum"):
        restore_database(
            backup=tmp_path / "b.db",
            destination=tmp_path / "r.db",
        )
    (tmp_path / "b.db.sha256").unlink()
    with pytest.raises(expected_exception=OpsError, match="checksum"):
        restore_database(
            backup=tmp_path / "b.db",
            destination=tmp_path / "r.db",
        )


def test_restore_rejects_a_corrupt_database(tmp_path: Path) -> None:
    """A checksummed but corrupt file fails the integrity check.

    Args:
        tmp_path: Isolated workspace.

    """
    bad: Path = tmp_path / "bad.db"
    bad.write_bytes(data=b"SQLite format 3\x00" + b"\xff" * 4096)
    (tmp_path / "bad.db.sha256").write_text(
        data=sha256(data=bad.read_bytes()).hexdigest(),
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=DatabaseError):
        restore_database(backup=bad, destination=tmp_path / "r.db")


class FakeOtel:
    """Records spans opened through the adapter."""

    def __init__(self) -> None:
        """Start with no spans."""
        self.events: list[str] = []

    @contextmanager
    def start_as_current_span(
        self,
        name: str,
        *,
        attributes: Mapping[str, str],
    ) -> Generator[None]:
        """Record entry and exit.

        Args:
            name: Span name.
            attributes: Span attributes.

        Yields:
            Nothing.

        """
        self.events.append(f"enter {name} {dict(attributes)}")
        yield
        self.events.append(f"exit {name}")


def test_tracer_adapters() -> None:
    """The OpenTelemetry adapter wraps work; the null tracer is inert."""
    otel: FakeOtel = FakeOtel()
    with OpenTelemetryTracer(tracer=otel).span(
        name="run",
        attributes={"a": "1"},
    ):
        otel.events.append("work")
    expect(
        actual=otel.events,
        expected=["enter run {'a': '1'}", "work", "exit run"],
    )
    with NullTracer().span(name="x", attributes={}):
        check(condition=True, reason="unreachable")


def _public(_host: str) -> list[str]:
    """Resolve every host to a public address.

    Args:
        _host: Host name.

    Returns:
        A globally routable address.

    """
    return ["93.184.216.34"]


class Sender:
    """Records deliveries and answers with scripted statuses."""

    def __init__(self, *, statuses: list[int | type[OSError]]) -> None:
        """Script the answers.

        Args:
            statuses: One entry per call: an HTTP status, or an exception
                class to raise.

        """
        self.statuses: list[int | type[OSError]] = statuses
        self.sent: list[tuple[str, bytes, dict[str, str]]] = []

    def post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        """Record a delivery and return the next scripted status.

        Args:
            url: Destination.
            body: Request body.
            headers: Request headers.

        Returns:
            The scripted HTTP status.

        Raises:
            OSError: When the script calls for a connection error.

        """
        self.sent.append((url, body, headers))
        answer: int | type[OSError] = self.statuses[
            min(len(self.sent), len(self.statuses)) - 1
        ]
        if isinstance(answer, int):
            return answer
        raise answer


def _request(*, url: str = "https://example.com/h") -> WebhookRequest:
    """Build a request signed with the test key.

    Args:
        url: Destination.

    Returns:
        The request.

    """
    return WebhookRequest(
        url=url,
        body=b"{}",
        secret=Constants.secret,
        now=1000.0,
    )


def test_delivery_signs_and_reports_success() -> None:
    """A 2xx reply ends delivery with a verifiable signature."""
    sender: Sender = Sender(statuses=[204])
    check(
        condition=deliver_webhook(
            request=_request(),
            transport=WebhookTransport(resolve=_public, post=sender.post),
        ),
        reason="delivery failed",
    )
    expect(actual=len(sender.sent), expected=1)
    verify_webhook(
        secret=Constants.secret,
        header=sender.sent[0][2]["X-Conjure-Signature"],
        body=sender.sent[0][1],
        now=1000.0,
    )


def test_delivery_retries_then_gives_up() -> None:
    """Failures and connection errors are retried a bounded number of times."""
    sender: Sender = Sender(statuses=[ConnectionError, 500, 503])
    check(
        condition=not deliver_webhook(
            request=_request(),
            transport=WebhookTransport(
                resolve=_public,
                post=sender.post,
                attempts=3,
            ),
        ),
        reason="reported success",
    )
    expect(actual=len(sender.sent), expected=3)


def test_refused_targets_are_never_contacted() -> None:
    """A private address raises before any request is made."""
    sender: Sender = Sender(statuses=[200])
    with pytest.raises(expected_exception=OpsError, match="Webhook"):
        _ = deliver_webhook(
            request=_request(url="https://internal/h"),
            transport=WebhookTransport(
                resolve=lambda _host: ["10.0.0.1"],
                post=sender.post,
            ),
        )
    expect(actual=sender.sent, expected=[])
