# Copyright (c) 2026 Project contributors.
"""Webhook hooks: durable subscriptions and event delivery.

A submission may register one webhook; the dispatcher thread then turns
run transitions and ``@activity.json`` progress into signed deliveries:
``job.queued``, ``job.running``, throttled ``job.progress`` and
``job.finished`` (with the report list). Delivery reuses conjure's
HMAC signing and SSRF target check; secrets stay server-side.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from json import dumps
from secrets import token_hex
from socket import AddressFamily, SocketKind, gaierror, getaddrinfo
from sqlite3 import Connection, Cursor, Row, connect
from threading import Event, Lock, Thread
from time import time
from typing import TYPE_CHECKING, Final, Protocol, final
from urllib.parse import urlsplit

from mcp_shipyard.hosting.models import AccessEvent, JsonObject, json_array
from tools.conjure.job_ops import OpsError, check_webhook_target, sign_webhook

if TYPE_CHECKING:
    from urllib.parse import SplitResult

    from mcp_shipyard.hosting.application import Progress as RunActivity
    from mcp_shipyard.hosting.monitor import MonitorStore
    from mcp_shipyard.hosting.service import RunService
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.job_store import JobRecord


@final
class Constants:
    """Fixed values of the hooks subsystem.

    Attributes:
        schema: Registry table created on first use.
        header: Signature header receivers verify.
        delivered_below: First HTTP status that is not a success.
        name: Dispatcher thread name.
        retry_seconds: Pause after a failed delivery before retrying.
        secret_bytes: Random bytes in a generated signing secret.
        stop_join_seconds: Longest join wait during shutdown.
        terminal: Queue statuses a run never leaves again.

    """

    schema: Final[str] = """
        CREATE TABLE IF NOT EXISTS hooks (
            run_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            url TEXT NOT NULL,
            secret TEXT NOT NULL,
            progress INTEGER NOT NULL,
            delivered_status TEXT,
            last_progress REAL NOT NULL DEFAULT -1,
            last_delivery_ms INTEGER NOT NULL DEFAULT 0
        );
    """
    header: Final[str] = "X-application-Signature"
    delivered_below: Final[int] = 300
    name: Final[str] = "shipyard-hooks"
    retry_seconds: Final[float] = 15.0
    secret_bytes: Final[int] = 24
    stop_join_seconds: Final[float] = 10.0
    terminal: Final[frozenset[str]] = frozenset(
        {"succeeded", "failed", "cancelled"},
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class HookRecord:
    """One registered webhook subscription.

    Attributes:
        run_id: Run the subscription watches.
        owner: Tenant that registered it.
        url: Delivery target.
        secret: Signing secret, never serialized by the API.
        progress: Whether ``job.progress`` deliveries are wanted.
        delivered_status: Last lifecycle status already delivered.
        last_progress: Last delivered overall fraction.
        last_delivery_ms: Epoch milliseconds of the last attempt.

    """

    run_id: str
    owner: str
    url: str
    secret: str
    progress: bool
    delivered_status: str | None
    last_progress: float
    last_delivery_ms: int

    def payload(self: HookRecord) -> JsonObject:
        """Serialize the subscription without its secret.

        Returns:
            The JSON-compatible hook payload.

        """
        return {
            "run_id": self.run_id,
            "owner": self.owner,
            "url": self.url,
            "progress": self.progress,
            "delivered_status": self.delivered_status,
        }


@final
class HookRegistry:
    """Durable webhook subscriptions."""

    def __init__(self, *, database: str) -> None:
        """Open the registry, creating the schema on first use.

        Args:
            database: SQLite path, or ``:memory:``.

        """
        self._lock: Lock = Lock()
        self._db: Connection = connect(
            database=database,
            check_same_thread=False,
        )
        self._db.row_factory = Row
        with self._lock, self._db:
            _ = self._db.execute(Constants.schema)

    def close(self: HookRegistry) -> None:
        """Close the database connection."""
        with self._lock:
            self._db.close()

    def register(
        self: HookRegistry,
        *,
        run_id: str,
        owner: str,
        url: str,
        secret: str,
        progress: bool,
    ) -> HookRecord:
        """Register or replace one run's webhook.

        Args:
            run_id: Run to watch.
            owner: Tenant registering.
            url: Delivery target.
            secret: Signing secret.
            progress: Whether ``job.progress`` deliveries are wanted.

        Returns:
            The stored subscription.

        """
        with self._lock, self._db:
            _ = self._db.execute(
                "INSERT INTO hooks (run_id, owner, url, secret, progress)"
                " VALUES (?,?,?,?,?)"
                " ON CONFLICT(run_id) DO UPDATE SET"
                " owner=excluded.owner, url=excluded.url,"
                " secret=excluded.secret, progress=excluded.progress,"
                " delivered_status=NULL, last_progress=-1,"
                " last_delivery_ms=0",
                (run_id, owner, url, secret, int(progress)),
            )
        return HookRecord(
            run_id=run_id,
            owner=owner,
            url=url,
            secret=secret,
            progress=progress,
            delivered_status=None,
            last_progress=-1.0,
            last_delivery_ms=0,
        )

    def unregister(self: HookRegistry, *, run_id: str) -> bool:
        """Remove one run's subscription.

        Args:
            run_id: Run whose hook is removed.

        Returns:
            ``True`` when a subscription was removed.

        """
        with self._lock, self._db:
            cursor: Cursor = self._db.execute(
                "DELETE FROM hooks WHERE run_id=?",
                (run_id,),
            )
            return cursor.rowcount == 1

    def get(self: HookRegistry, *, run_id: str) -> HookRecord | None:
        """Look up one run's subscription.

        Args:
            run_id: Run identifier.

        Returns:
            The subscription, or ``None``.

        """
        with self._lock, self._db:
            row: Row | None = self._db.execute(
                "SELECT * FROM hooks WHERE run_id=?",
                (run_id,),
            ).fetchone()
        return None if row is None else self._record(row=row)

    def list(
        self: HookRegistry,
        *,
        owner: str | None = None,
    ) -> list[HookRecord]:
        """List subscriptions, optionally one tenant's.

        Args:
            owner: Tenant filter; ``None`` lists every subscription.

        Returns:
            The matching subscriptions.

        """
        with self._lock, self._db:
            if owner is None:
                rows: list[Row] = self._db.execute(
                    "SELECT * FROM hooks ORDER BY run_id",
                ).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM hooks WHERE owner=? ORDER BY run_id",
                    (owner,),
                ).fetchall()
        return [self._record(row=row) for row in rows]

    def mark(
        self: HookRegistry,
        *,
        run_id: str,
        status: str | None,
        progress: float,
        delivered_ms: int,
    ) -> None:
        """Record what one subscription has delivered so far.

        Args:
            run_id: Watched run.
            status: Lifecycle status delivered, kept when ``None``.
            progress: Overall fraction delivered.
            delivered_ms: Epoch milliseconds of the attempt.

        """
        with self._lock, self._db:
            _ = self._db.execute(
                "UPDATE hooks SET"
                " delivered_status=COALESCE(?, delivered_status),"
                " last_progress=?, last_delivery_ms=? WHERE run_id=?",
                (status, progress, delivered_ms, run_id),
            )

    @staticmethod
    def _record(*, row: Row) -> HookRecord:
        """Convert a registry row.

        Args:
            row: Row from the hooks table.

        Returns:
            The matching record.

        """
        return HookRecord(
            run_id=str(object=row["run_id"]),
            owner=str(object=row["owner"]),
            url=str(object=row["url"]),
            secret=str(object=row["secret"]),
            progress=bool(row["progress"]),
            delivered_status=(
                str(object=row["delivered_status"])
                if row["delivered_status"] is not None
                else None
            ),
            last_progress=float(row["last_progress"]),
            last_delivery_ms=int(row["last_delivery_ms"]),
        )


def new_secret() -> str:
    """Generate a webhook signing secret.

    Returns:
        48 hexadecimal characters of entropy.

    """
    return token_hex(nbytes=Constants.secret_bytes)


def default_resolve(*, host: str) -> list[str]:
    """Resolve a host name for the webhook target check.

    Args:
        host: Host name to resolve.

    Returns:
        Its IP addresses, or an empty list on failure.

    """
    try:
        infos: list[
            tuple[
                AddressFamily,
                SocketKind,
                int,
                str,
                tuple[int, bytes]
                | tuple[str, int]
                | tuple[str, int, int, int],
            ]
        ] = getaddrinfo(host=host, port=None)
    except gaierror:
        return []
    return sorted({str(object=info[4][0]) for info in infos})


class HookTransport(Protocol):
    """How webhook deliveries reach the network."""

    def post(self, *, url: str, body: bytes, headers: dict[str, str]) -> int:
        """Send one request body.

        Args:
            url: Destination URL.
            body: Exact request body.
            headers: Request headers, signature included.

        Returns:
            The HTTP status the receiver answered with.

        """
        ...

    def resolve(self, *, host: str) -> list[str]:
        """Resolve a host name for the target check.

        Args:
            host: Host name to resolve.

        Returns:
            Its IP addresses.

        """
        ...


@final
class HttpTransport:
    """Deliver webhooks with ``http.client``, verifying TLS."""

    def __init__(self, *, timeout_seconds: float) -> None:
        """Configure the sender.

        Args:
            timeout_seconds: Socket timeout of one delivery attempt.

        """
        self._timeout: float = timeout_seconds

    @staticmethod
    def resolve(*, host: str) -> list[str]:
        """Resolve a host name for the target check.

        Args:
            host: Host name to resolve.

        Returns:
            Its IP addresses, or an empty list on failure.

        """
        return default_resolve(host=host)

    def post(self, *, url: str, body: bytes, headers: dict[str, str]) -> int:
        """Send one request body.

        Args:
            url: Destination ``http`` or ``https`` URL.
            body: Exact request body.
            headers: Request headers, signature included.

        Returns:
            The HTTP status the receiver answered with.

        Raises:
            ConnectionError: When the protocol exchange fails.

        """
        parts: SplitResult = urlsplit(url=url)
        connection: HTTPConnection = (
            HTTPSConnection(
                host=parts.hostname or "",
                port=parts.port,
                timeout=self._timeout,
            )
            if parts.scheme == "https"
            else HTTPConnection(
                host=parts.hostname or "",
                port=parts.port,
                timeout=self._timeout,
            )
        )
        target: str = parts.path or "/"
        if parts.query:
            target = f"{target}?{parts.query}"
        try:
            connection.request(
                method="POST",
                url=target,
                body=body,
                headers=headers,
            )
            return connection.getresponse().status
        except HTTPException as error:
            msg: str = f"Webhook exchange failed: {error}"
            raise ConnectionError(msg) from error
        finally:
            connection.close()


@final
class HookDispatcher:
    """Deliver signed run events to registered webhook targets."""

    def __init__(
        self,
        *,
        registry: HookRegistry,
        service: RunService,
        settings: HostingSettings,
        monitor: MonitorStore,
        transport: HookTransport,
    ) -> None:
        """Wire the dispatcher.

        Args:
            registry: Webhook subscriptions.
            service: Run queries (lookup, activity, reports).
            settings: Resolved service configuration.
            monitor: Access/event monitor.
            transport: Sender and host resolver.

        """
        self._registry: HookRegistry = registry
        self._service: RunService = service
        self._settings: HostingSettings = settings
        self._monitor: MonitorStore = monitor
        self._transport: HookTransport = transport
        self._retry_at: dict[str, int] = {}
        self._stop: Event = Event()
        self._thread: Thread | None = None

    def start(self: HookDispatcher) -> None:
        """Launch the delivery loop on a daemon thread."""
        if self._thread is not None:
            return
        self._thread = Thread(
            target=self._loop,
            name=Constants.name,
            daemon=True,
        )
        self._thread.start()

    def stop(self: HookDispatcher) -> None:
        """Signal the loop to leave and wait briefly for it."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=Constants.stop_join_seconds)
            self._thread = None

    def sweep_all(self: HookDispatcher) -> None:
        """Advance every subscription once."""
        for hook in self._registry.list():
            try:
                self.sweep(hook=hook)
            except (OSError, RuntimeError):
                continue

    def sweep(self: HookDispatcher, *, hook: HookRecord) -> None:
        """Advance one subscription's deliveries.

        Args:
            hook: Subscription to check.

        """
        job: JobRecord | None = self._service.find(run_id=hook.run_id)
        if job is None:
            return
        status: str = job.status
        if status in Constants.terminal and hook.delivered_status == status:
            return
        now_ms: int = round(number=time() * 1000)
        if self._retry_at.get(hook.run_id, 0) > now_ms:
            return
        activity: RunActivity = self._service.activity(job=job)
        overall: float = activity.overall_fraction
        if hook.delivered_status != status:
            delivered: bool = self._deliver(
                hook=hook,
                payload=self._lifecycle(job=job, activity=activity),
            )
            self._settle(
                hook=hook,
                delivered=delivered,
                status=status,
                overall=overall,
                now_ms=now_ms,
            )
            return
        if self._progress_due(
            hook=hook,
            status=status,
            overall=overall,
            now_ms=now_ms,
        ):
            delivered = self._deliver(
                hook=hook,
                payload={
                    "event": "job.progress",
                    "run_id": hook.run_id,
                    "status": status,
                    "at": _iso_now(),
                    "progress": activity.payload()["overall"],
                    "alive": activity.alive,
                    "stalled": activity.stalled,
                },
            )
            self._settle(
                hook=hook,
                delivered=delivered,
                status=None,
                overall=overall,
                now_ms=now_ms,
            )

    def _loop(self: HookDispatcher) -> None:
        """Sweep subscriptions until stopped."""
        while not self._stop.is_set():
            self.sweep_all()
            _ = self._stop.wait(timeout=self._settings.hook_poll_seconds)

    def _lifecycle(
        self: HookDispatcher,
        *,
        job: JobRecord,
        activity: RunActivity,
    ) -> JsonObject:
        """Build a lifecycle event for a status transition.

        Args:
            job: Run that changed status.
            activity: Its consolidated progress.

        Returns:
            The event body; terminal events carry the report list.

        """
        terminal: bool = job.status in Constants.terminal
        payload: JsonObject = {
            "event": "job.finished" if terminal else f"job.{job.status}",
            "run_id": job.id,
            "status": job.status,
            "exit_code": job.exit_code,
            "at": _iso_now(),
            "progress": activity.payload()["overall"],
        }
        if terminal:
            payload["reports"] = json_array(
                items=self._service.reports(job=job),
            )
        return payload

    def _progress_due(
        self: HookDispatcher,
        *,
        hook: HookRecord,
        status: str,
        overall: float,
        now_ms: int,
    ) -> bool:
        """Decide whether a throttled progress event is due.

        Args:
            hook: Subscription being checked.
            status: Current run status.
            overall: Current overall fraction.
            now_ms: Current epoch milliseconds.

        Returns:
            ``True`` when a ``job.progress`` delivery should fire.

        """
        spacing: float = self._settings.webhook_progress_seconds
        return (
            status == "running"
            and hook.progress
            and spacing > 0
            and overall != hook.last_progress
            and now_ms - hook.last_delivery_ms >= spacing * 1000
        )

    def _settle(
        self: HookDispatcher,
        *,
        hook: HookRecord,
        delivered: bool,
        status: str | None,
        overall: float,
        now_ms: int,
    ) -> None:
        """Record a delivery outcome, backing off after a failure.

        Args:
            hook: Subscription that was attempted.
            delivered: Whether the delivery succeeded.
            status: Lifecycle status delivered, ``None`` for progress.
            overall: Overall fraction at the attempt.
            now_ms: Epoch milliseconds of the attempt.

        """
        if not delivered:
            self._retry_at[hook.run_id] = now_ms + round(
                number=Constants.retry_seconds * 1000,
            )
            return
        _ = self._retry_at.pop(hook.run_id, None)
        self._registry.mark(
            run_id=hook.run_id,
            status=status,
            progress=overall,
            delivered_ms=now_ms,
        )

    def _deliver(
        self: HookDispatcher,
        *,
        hook: HookRecord,
        payload: JsonObject,
    ) -> bool:
        """Sign and post one event, retrying transient failures.

        Args:
            hook: Target subscription.
            payload: Event body.

        Returns:
            ``True`` once a delivery succeeded.

        """
        if not self._target_allowed(url=hook.url):
            self._record(hook=hook, payload=payload, ok=False)
            return False
        body: bytes = dumps(obj=payload).encode(encoding="utf-8")
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            self._settings.webhook_signature_header: sign_webhook(
                secret=hook.secret,
                timestamp=round(number=time()),
                body=body,
            ),
        }
        ok: bool = False
        for _ in range(self._settings.webhook_attempts):
            try:
                status: int = self._transport.post(
                    url=hook.url,
                    body=body,
                    headers=headers,
                )
            except OSError:
                continue
            if status < Constants.delivered_below:
                ok = True
                break
        self._record(hook=hook, payload=payload, ok=ok)
        return ok

    def _target_allowed(self: HookDispatcher, *, url: str) -> bool:
        """Apply the webhook target policy.

        Args:
            url: Delivery target.

        Returns:
            ``True`` when the target may be contacted.

        """
        if self._settings.webhook_allow_insecure:
            parts: SplitResult = urlsplit(url=url)
            return parts.scheme in {"http", "https"} and bool(parts.hostname)
        try:
            check_webhook_target(
                url=url,
                resolve=lambda host: self._transport.resolve(host=host),
            )
        except OpsError:
            return False
        return True

    def _record(
        self: HookDispatcher,
        *,
        hook: HookRecord,
        payload: JsonObject,
        ok: bool,
    ) -> None:
        """Record a delivery attempt in the monitor.

        Args:
            hook: Target subscription.
            payload: Event body.
            ok: Whether delivery succeeded.

        """
        self._monitor.record_access(
            event=AccessEvent(
                principal=hook.owner,
                transport="hooks",
                action="deliver",
                run_id=hook.run_id,
                detail={
                    "event": payload.get("event"),
                    "host": urlsplit(url=hook.url).hostname or "",
                },
                status="ok" if ok else "error",
                client="hooks",
            ),
        )


def _iso_now() -> str:
    """Return the current UTC time as ISO-8601.

    Returns:
        The current timestamp.

    """
    return datetime.now(tz=UTC).isoformat()
