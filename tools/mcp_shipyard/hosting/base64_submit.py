# Copyright (c) 2026 Project contributors.
"""Submit files or a zip for analysis through base64 ``GET`` requests.

Some callers can only issue ``GET`` requests: a chat agent with a fetch
tool, a browser address bar, a shell with only ``curl``. These endpoints
let them hand a project to application without a multipart upload:

* ``GET /v1/submit?data=<base64>`` queues a run from a payload small
  enough to fit a URL.
* ``GET /v1/submit/chunk`` stages one numbered piece of a larger payload;
  ``GET /v1/submit/commit`` joins the pieces and queues the run, and
  ``GET /v1/submit/abort`` discards them.

The payload is either an archive (zip, tar or tar.gz), submitted as is, or
one file, which is wrapped into a zip under the given ``name``. Both
standard and URL-safe base64 are accepted, with or without padding.

Authentication is the API key in the ``Authorization`` header, exactly as
for every other route, so a page on another site cannot cause a submission
on a caller's behalf. The monitor records the request path only, never the
query string; an HTTP server's own access log may still contain it, so use
the multipart route for code that must not appear in logs.
"""

from __future__ import annotations

from base64 import b64decode
from binascii import Error as Base64Error
from dataclasses import dataclass
from io import BytesIO
from re import compile as compile_pattern
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, Annotated, Final, Protocol, final
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import Depends, Query, Request

from mcp_shipyard.hosting.archive import sniff_format
from mcp_shipyard.hosting.errors import InvalidRequestError, NotFoundError
from mcp_shipyard.hosting.models import Submission

if TYPE_CHECKING:
    from collections.abc import Callable
    from re import Pattern

    from mcp_shipyard.hosting.context import ApiContext
    from mcp_shipyard.hosting.models import JsonObject
    from mcp_shipyard.hosting.submitter import Submitted
    from tools.conjure.job_security import Principal


@final
class Constants:
    """Fixed limits and values of base64 submission.

    Attributes:
        max_get_bytes: Most decoded bytes one ``GET`` may carry.
        max_name_bytes: Longest accepted file name.
        max_chunks: Most chunks one upload may have.
        max_uploads: Most staged uploads one tenant may hold.
        upload_ttl_seconds: How long an unfinished upload is kept.
        zip_date: Fixed timestamp so wrapping a file is deterministic.
        file_mode: Unix mode recorded for a wrapped file.
        upload_id: Pattern a client-chosen upload id must match.

    """

    max_get_bytes: Final[int] = 6000
    max_name_bytes: Final[int] = 255
    max_chunks: Final[int] = 4096
    max_uploads: Final[int] = 16
    upload_ttl_seconds: Final[float] = 600.0
    zip_date: Final[tuple[int, int, int, int, int, int]] = (
        1980,
        1,
        1,
        0,
        0,
        0,
    )
    file_mode: Final[int] = 0o644
    upload_id: Final[Pattern[str]] = compile_pattern(
        pattern=r"^[A-Za-z0-9_-]{8,64}$",
    )


def decode_base64(*, text: str, limit: int) -> bytes:
    """Decode a base64 query value of either alphabet.

    A literal ``+`` in a query string reaches the server as a space, so
    spaces are read as ``+``. Line breaks are dropped and missing padding
    is restored.

    Args:
        text: The query value.
        limit: Most decoded bytes accepted.

    Returns:
        The decoded bytes.

    Raises:
        InvalidRequestError: When the text is empty, not base64, or would
            decode to more than ``limit`` bytes.

    """
    compact: str = (
        text.replace(" ", "+")
        .replace("\r", "")
        .replace("\n", "")
        .replace("-", "+")
        .replace("_", "/")
    ).rstrip("=")
    if not compact:
        msg: str = "No data supplied"
        raise InvalidRequestError(msg)
    if len(compact) * 3 // 4 > limit:
        msg = f"Payload exceeds {limit} bytes"
        raise InvalidRequestError(msg)
    padded: str = compact + "=" * (-len(compact) % 4)
    try:
        return b64decode(s=padded, validate=True)
    except (Base64Error, ValueError):
        msg = "Payload is not valid base64"
        raise InvalidRequestError(msg) from None


def safe_name(*, name: str) -> str:
    r"""Normalize a client file name to a safe relative path.

    Args:
        name: Name given by the client; ``\\`` is read as ``/``.

    Returns:
        The relative POSIX path without empty or ``.`` segments.

    Raises:
        InvalidRequestError: When the name is absolute, climbs out with
            ``..``, holds control characters, is empty, or is too long.

    """
    normalized: str = name.replace("\\", "/")
    parts: list[str] = [
        part for part in normalized.split(sep="/") if part not in {"", "."}
    ]
    invalid: bool = (
        not parts
        or normalized.startswith("/")
        or ".." in parts
        or ":" in parts[0]
        or any(ord(character) < ord(" ") for character in normalized)
    )
    joined: str = "/".join(parts)
    if invalid or len(joined.encode(encoding="utf-8")) > (
        Constants.max_name_bytes
    ):
        msg: str = "Invalid file name"
        raise InvalidRequestError(msg)
    return joined


def wrap_file(*, name: str, data: bytes) -> bytes:
    """Wrap one file into a zip archive, deterministically.

    Args:
        name: Sanitized relative path inside the archive.
        data: File content.

    Returns:
        Zip bytes.

    """
    buffer: BytesIO = BytesIO()
    info: ZipInfo = ZipInfo(
        filename=name,
        date_time=Constants.zip_date,
    )
    info.compress_type = ZIP_DEFLATED
    info.external_attr = Constants.file_mode << 16
    with ZipFile(file=buffer, mode="w") as bundle:
        bundle.writestr(zinfo_or_arcname=info, data=data)
    return buffer.getvalue()


def archive_for(*, data: bytes, name: str | None) -> bytes:
    """Turn a decoded payload into archive bytes.

    A payload given a ``name`` is always one file and is wrapped. Without
    a name it must already be an archive.

    Args:
        data: Decoded payload.
        name: File name, when the payload is a single file.

    Returns:
        Archive bytes ready for submission.

    Raises:
        InvalidRequestError: When the payload is empty, or has no name and
            is not a zip or tar archive.

    """
    if not data:
        msg: str = "Payload is empty"
        raise InvalidRequestError(msg)
    if name:
        return wrap_file(name=safe_name(name=name), data=data)
    try:
        _ = sniff_format(data=data)
    except InvalidRequestError:
        msg = (
            "Send a zip or tar(.gz) archive, or give 'name' to submit "
            "the payload as one file"
        )
        raise InvalidRequestError(msg) from None
    return data


def split_csv(*, value: str | None) -> tuple[str, ...]:
    """Split a comma-separated query value.

    Args:
        value: Raw value.

    Returns:
        Trimmed non-empty items.

    """
    if not value:
        return ()
    return tuple(item.strip() for item in value.split(sep=",") if item.strip())


@final
@dataclass(slots=True)
class _Staged:
    """One unfinished chunked upload.

    Attributes:
        chunks: Decoded pieces by sequence number.
        size: Total decoded bytes held.
        touched: Monotonic time of the last change.

    """

    chunks: dict[int, bytes]
    size: int
    touched: float


@final
class StagedUploads:
    """Hold chunked uploads, bounded in number, size and age."""

    def __init__(
        self,
        *,
        byte_limit: int,
        clock: Callable[[], float] = monotonic,
        ttl: float = Constants.upload_ttl_seconds,
    ) -> None:
        """Create an empty table.

        Args:
            byte_limit: Most bytes one upload may hold in total.
            clock: Monotonic clock in seconds.
            ttl: Idle seconds before an upload is discarded.

        """
        self._limit: int = byte_limit
        self._clock: Callable[[], float] = clock
        self._ttl: float = ttl
        self._lock: Lock = Lock()
        self._uploads: dict[tuple[str, str], _Staged] = {}

    def put(
        self,
        *,
        owner: str,
        upload: str,
        sequence: int,
        data: bytes,
    ) -> int:
        """Stage one chunk, replacing any earlier chunk with its number.

        Args:
            owner: Tenant name.
            upload: Client-chosen upload id.
            sequence: Zero-based chunk number.
            data: Decoded chunk.

        Returns:
            Total bytes now staged for the upload.

        Raises:
            InvalidRequestError: When the id or number is invalid, the
                tenant holds too many uploads, or the upload would exceed
                its size limit.

        """
        if not Constants.upload_id.match(string=upload):
            msg: str = "Upload id must be 8-64 letters, digits, - or _"
            raise InvalidRequestError(msg)
        if not 0 <= sequence < Constants.max_chunks:
            msg = f"Chunk number must be below {Constants.max_chunks}"
            raise InvalidRequestError(msg)
        with self._lock:
            self._expire()
            key: tuple[str, str] = (owner, upload)
            staged: _Staged | None = self._uploads.get(key)
            if staged is None:
                held: int = sum(
                    1 for other in self._uploads if other[0] == owner
                )
                if held >= Constants.max_uploads:
                    msg = "Too many unfinished uploads; commit or abort one"
                    raise InvalidRequestError(msg)
                staged = _Staged(chunks={}, size=0, touched=self._clock())
            size: int = (
                staged.size
                - len(staged.chunks.get(sequence, b""))
                + len(
                    data,
                )
            )
            if size > self._limit:
                msg = f"Upload exceeds {self._limit} bytes"
                raise InvalidRequestError(msg)
            staged.chunks[sequence] = data
            staged.size = size
            staged.touched = self._clock()
            self._uploads[key] = staged
            return size

    def take(self, *, owner: str, upload: str, count: int) -> bytes:
        """Join and remove a finished upload.

        Args:
            owner: Tenant name.
            upload: Upload id.
            count: Number of chunks the client says it sent.

        Returns:
            The chunks joined in order.

        Raises:
            NotFoundError: When no such upload is staged.
            InvalidRequestError: When the chunks are not exactly
                ``0..count-1``; the upload stays staged so the client can
                send what is missing.

        """
        with self._lock:
            self._expire()
            staged: _Staged | None = self._uploads.get((owner, upload))
            if staged is None:
                msg: str = "Unknown or expired upload"
                raise NotFoundError(msg)
            missing: list[int] = [
                number
                for number in range(count)
                if number not in staged.chunks
            ]
            extra: bool = any(number >= count for number in staged.chunks)
            if count < 1 or missing or extra:
                msg = (
                    f"Chunks missing: {missing[:20]}"
                    if missing
                    else f"Staged chunks do not match count={count}"
                )
                raise InvalidRequestError(msg)
            del self._uploads[(owner, upload)]
            return b"".join(staged.chunks[number] for number in range(count))

    def drop(self, *, owner: str, upload: str) -> bool:
        """Discard an upload.

        Args:
            owner: Tenant name.
            upload: Upload id.

        Returns:
            Whether it existed.

        """
        with self._lock:
            return self._uploads.pop((owner, upload), None) is not None

    def _expire(self) -> None:
        """Discard uploads idle for longer than the timeout."""
        cutoff: float = self._clock() - self._ttl
        for key in [
            key
            for key, staged in self._uploads.items()
            if staged.touched < cutoff
        ]:
            del self._uploads[key]


@final
@dataclass(kw_only=True)
class QueryOptions:
    """Run options accepted as query parameters.

    Attributes:
        pipeline: Named pipeline to run.
        tools: Comma-separated tool names to run.
        includes: Comma-separated include globs.
        excludes: Comma-separated exclude globs.
        priority: Scheduling priority.
        idempotency_key: Caller dedupe key.
        webhook_url: Delivery target for run events.
        webhook_secret: Signing secret, generated when omitted.
        webhook_progress: Whether ``job.progress`` events fire.

    """

    pipeline: Annotated[str | None, Query()] = None
    tools: Annotated[str | None, Query()] = None
    includes: Annotated[str | None, Query()] = None
    excludes: Annotated[str | None, Query()] = None
    priority: Annotated[int, Query(ge=-100, le=100)] = 0
    idempotency_key: Annotated[str | None, Query()] = None
    webhook_url: Annotated[str | None, Query()] = None
    webhook_secret: Annotated[str | None, Query()] = None
    webhook_progress: Annotated[bool, Query()] = False


class Authorizer(Protocol):
    """Check that a request's principal holds a scope."""

    def __call__(self, *, request: Request, scope: str) -> Principal:
        """Authorize one request.

        Args:
            request: Incoming request, already authenticated.
            scope: Permission the route needs.

        Returns:
            The authenticated principal.

        """
        ...


@final
class Base64Routes:
    """The base64 ``GET`` submission routes."""

    def __init__(
        self,
        *,
        context: ApiContext,
        authorize: Authorizer,
        uploads: StagedUploads | None = None,
    ) -> None:
        """Bind the routes to the service.

        Args:
            context: Shared service collaborators.
            authorize: Scope check shared with the other routes.
            uploads: Chunk staging; a fresh table when omitted.

        """
        self._context: ApiContext = context
        self._authorize: Authorizer = authorize
        self.uploads: StagedUploads = uploads or StagedUploads(
            byte_limit=context.settings.upload_max_bytes,
        )

    async def submit(
        self,
        request: Request,
        data: Annotated[str, Query()],
        options: Annotated[QueryOptions, Depends()],
        name: Annotated[str | None, Query()] = None,
    ) -> JsonObject:
        """Queue a run from one base64 payload.

        Args:
            request: Incoming request.
            data: Base64 of an archive, or of one file when ``name`` is set.
            options: Run options sent as query parameters.
            name: File name, when ``data`` is a single file.

        Returns:
            The new run id, follow URLs and any generated webhook secret.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        payload: bytes = decode_base64(
            text=data,
            limit=Constants.max_get_bytes,
        )
        return self._queue(
            principal=principal,
            archive=archive_for(data=payload, name=name),
            options=options,
        )

    async def chunk(
        self,
        request: Request,
        upload: Annotated[str, Query()],
        seq: Annotated[int, Query(ge=0)],
        data: Annotated[str, Query()],
    ) -> JsonObject:
        """Stage one numbered piece of a larger payload.

        Args:
            request: Incoming request.
            upload: Client-chosen upload id, 8-64 letters, digits, - or _.
            seq: Zero-based chunk number; resending a number replaces it.
            data: Base64 of this piece.

        Returns:
            The upload id, the chunk number and the bytes staged so far.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        size: int = self.uploads.put(
            owner=principal.name,
            upload=upload,
            sequence=seq,
            data=decode_base64(text=data, limit=Constants.max_get_bytes),
        )
        return {"upload": upload, "seq": seq, "staged_bytes": size}

    async def commit(
        self,
        request: Request,
        upload: Annotated[str, Query()],
        count: Annotated[int, Query(ge=1, le=Constants.max_chunks)],
        options: Annotated[QueryOptions, Depends()],
        name: Annotated[str | None, Query()] = None,
    ) -> JsonObject:
        """Join the staged pieces and queue the run.

        Args:
            request: Incoming request.
            upload: Upload id used for the chunks.
            count: Number of chunks sent; they must be exactly ``0..count-1``.
            options: Run options sent as query parameters.
            name: File name, when the joined payload is a single file.

        Returns:
            The new run id, follow URLs and any generated webhook secret.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        joined: bytes = self.uploads.take(
            owner=principal.name,
            upload=upload,
            count=count,
        )
        return self._queue(
            principal=principal,
            archive=archive_for(data=joined, name=name),
            options=options,
        )

    async def abort(
        self,
        request: Request,
        upload: Annotated[str, Query()],
    ) -> JsonObject:
        """Discard a staged upload.

        Args:
            request: Incoming request.
            upload: Upload id used for the chunks.

        Returns:
            The upload id and whether anything was discarded.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        return {
            "upload": upload,
            "discarded": self.uploads.drop(
                owner=principal.name,
                upload=upload,
            ),
        }

    def _queue(
        self,
        *,
        principal: Principal,
        archive: bytes,
        options: QueryOptions,
    ) -> JsonObject:
        """Queue one run through the shared submission pipeline.

        Args:
            principal: Authenticated tenant.
            archive: Archive bytes.
            options: Run options.

        Returns:
            The new run id, status, follow URLs and any webhook secret.

        """
        submitted: Submitted = self._context.submitter.submit(
            principal=principal,
            submission=Submission(
                data=archive,
                pipeline=options.pipeline or None,
                tools=split_csv(value=options.tools),
                includes=split_csv(value=options.includes),
                excludes=split_csv(value=options.excludes),
                priority=options.priority,
                idempotency_key=options.idempotency_key or None,
                webhook_url=options.webhook_url or None,
                webhook_secret=options.webhook_secret or None,
                webhook_progress=options.webhook_progress,
            ),
            via="rest-get",
        )
        result: JsonObject = {
            "run_id": submitted.job.id,
            "status": submitted.job.status,
            "urls": self._context.service.urls(run_id=submitted.job.id),
        }
        if submitted.webhook_secret:
            result["webhook_secret"] = submitted.webhook_secret
        return result
