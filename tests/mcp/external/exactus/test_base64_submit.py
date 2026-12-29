# Copyright (c) 2026 Project contributors.
"""Tests for submitting files or zips to exactus through base64 GETs."""

from __future__ import annotations

from base64 import b64encode, urlsafe_b64encode
from io import BytesIO
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, cast, final
from zipfile import ZipFile

from fastapi.testclient import TestClient
from mcp_shipyard.hosting.base64_submit import (
    Constants as SubmitConstants,
)
from mcp_shipyard.hosting.base64_submit import (
    StagedUploads,
    archive_for,
    decode_base64,
    safe_name,
    wrap_file,
)
from mcp_shipyard.hosting.errors import InvalidRequestError, NotFoundError

from mcp.external.exactus.runtime import Runtime
from mcp.external.exactus.settings import ServiceSettings
from tests.mcp.external.exactus.test_run_pipeline import FakeDocker
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.models import JsonObject

    from tests.tools.district.helpers import Response


@final
class Constants:
    """Fixed values of these tests.

    Attributes:
        alice: Authorization header of the submitting tenant.
        bob: Authorization header of another tenant.
        root: Authorization header of the administrator.
        source: Source text the analyzed file holds.
        min_pieces: Chunks needed for the gap test.

    """

    alice: Final[dict[str, str]] = {
        "Authorization": "Bearer alice-alice-alice-alice",
    }
    bob: Final[dict[str, str]] = {
        "Authorization": "Bearer bobby-bobby-bobby-bobby",
    }
    root: Final[dict[str, str]] = {
        "Authorization": "Bearer root-root-root-root-root",
    }
    source: Final[bytes] = b"x = 1\n"
    min_pieces: Final[int] = 3


def _zip() -> bytes:
    """Build a tiny project archive.

    Returns:
        Zip bytes.

    """
    buffer: BytesIO = BytesIO()
    with ZipFile(file=buffer, mode="w") as bundle:
        bundle.writestr(zinfo_or_arcname="a.py", data=Constants.source)
    return buffer.getvalue()


def _runtime(*, root: Path, docker: FakeDocker) -> Runtime:
    """Build a started runtime over the fake Docker.

    Args:
        root: Data root.
        docker: The executor double.

    Returns:
        The started runtime.

    """
    cp: Path = root / "docker"
    empty: Path = root / "empty"
    empty.mkdir(parents=True, exist_ok=True)
    _ = cp.write_text(
        data=f"#!/bin/sh\ntar -cf - -C {empty} .\n",
        encoding="utf-8",
    )
    cp.chmod(mode=0o755)
    runtime: Runtime = Runtime(
        settings=ServiceSettings(
            api_keys=(
                "alice|submit,read,cancel,artifacts|alice-alice-alice-alice",
                "bob|submit,read|bobby-bobby-bobby-bobby",
                "root|admin|root-root-root-root-root",
            ),
            data_root=str(object=root / "data"),
            docker_executable=str(object=cp),
            image_name="python@sha256:" + "a" * 64,
            hook_poll_seconds=0.05,
            telemetry_seconds=0.05,
        ),
        executor=docker,
    )
    runtime.start()
    return runtime


def _members(*, data: bytes) -> dict[str, bytes]:
    """Read every member of a zip.

    Args:
        data: Zip bytes.

    Returns:
        Content by member name.

    """
    with ZipFile(file=BytesIO(initial_bytes=data)) as bundle:
        return {name: bundle.read(name=name) for name in bundle.namelist()}


def test_decode_accepts_both_alphabets_and_missing_padding() -> None:
    """Standard, URL-safe, unpadded and wrapped inputs all decode."""
    raw: bytes = bytes(range(256))
    standard: str = b64encode(s=raw).decode(encoding="ascii")
    url: str = urlsafe_b64encode(s=raw).decode(encoding="ascii")
    for text in (
        standard,
        url,
        standard.rstrip("="),
        url.rstrip("="),
        standard[:40] + "\n" + standard[40:],
    ):
        expect(actual=decode_base64(text=text, limit=1000), expected=raw)


def test_decode_repairs_plus_signs_turned_into_spaces() -> None:
    """A query string turns ``+`` into a space; the decoder undoes it."""
    raw: bytes = b"\xfb\xef\xbe" * 4
    standard: str = b64encode(s=raw).decode(encoding="ascii")
    check(condition="+" in standard, reason="fixture must contain '+'")
    expect(
        actual=decode_base64(text=standard.replace("+", " "), limit=100),
        expected=raw,
    )


def test_decode_refuses_bad_empty_and_oversized_input() -> None:
    """Garbage, nothing and too much are all invalid requests.

    Raises:
        AssertionError: If bad input is accepted.

    """
    for text, limit in (
        ("%%%%", 100),
        ("", 100),
        ("====", 100),
        ("A" * 400, 10),
        ("ab$d", 100),
    ):
        try:
            _ = decode_base64(text=text, limit=limit)
        except InvalidRequestError:
            continue
        msg: str = f"{text[:10]!r} should have been refused"
        raise AssertionError(msg)


def test_names_are_normalized_and_hostile_ones_refused() -> None:
    """Relative names normalize; traversal and absolute paths do not.

    Raises:
        AssertionError: If a hostile name is accepted.

    """
    expect(
        actual=safe_name(name="src\\pkg/./mod.py"),
        expected="src/pkg/mod.py",
    )
    expect(actual=safe_name(name="a.py"), expected="a.py")
    for hostile in (
        "../etc/passwd",
        "a/../../b",
        "/abs/path",
        "C:/windows",
        "",
        "///",
        "bad\x00name",
        "x" * 300,
    ):
        try:
            _ = safe_name(name=hostile)
        except InvalidRequestError:
            continue
        msg: str = f"{hostile[:20]!r} should have been refused"
        raise AssertionError(msg)


def test_wrapping_a_file_is_deterministic_and_readable() -> None:
    """The same file always yields identical zip bytes."""
    first: bytes = wrap_file(name="pkg/a.py", data=Constants.source)
    expect(
        actual=first,
        expected=wrap_file(name="pkg/a.py", data=Constants.source),
    )
    expect(
        actual=_members(data=first),
        expected={"pkg/a.py": Constants.source},
    )


def test_archive_for_passes_archives_and_wraps_named_files() -> None:
    """Archives pass through; a name makes the payload a single file.

    Raises:
        AssertionError: If an empty or unnamed payload is accepted.

    """
    archive: bytes = _zip()
    expect(actual=archive_for(data=archive, name=None), expected=archive)
    wrapped: bytes = archive_for(data=Constants.source, name="m.py")
    expect(actual=_members(data=wrapped), expected={"m.py": Constants.source})
    named_archive: bytes = archive_for(data=archive, name="x.zip")
    expect(actual=sorted(_members(data=named_archive)), expected=["x.zip"])
    for data, name in ((b"", "a.py"), (Constants.source, None)):
        try:
            _ = archive_for(data=data, name=name)
        except InvalidRequestError:
            continue
        msg: str = "payload should have been refused"
        raise AssertionError(msg)


def test_staging_joins_in_order_and_replaces_resent_chunks() -> None:
    """Chunks join by number, and resending a number replaces it.

    Raises:
        AssertionError: If a committed upload is still readable.

    """
    table: StagedUploads = StagedUploads(byte_limit=100)
    _ = table.put(owner="a", upload="upload-01", sequence=1, data=b"BB")
    _ = table.put(owner="a", upload="upload-01", sequence=0, data=b"xx")
    size: int = table.put(
        owner="a",
        upload="upload-01",
        sequence=0,
        data=b"AAA",
    )
    expect(actual=size, expected=5)
    expect(
        actual=table.take(owner="a", upload="upload-01", count=2),
        expected=b"AAABB",
    )
    try:
        _ = table.take(owner="a", upload="upload-01", count=2)
    except NotFoundError:
        return
    msg: str = "a committed upload must be gone"
    raise AssertionError(msg)


def test_commit_demands_exactly_the_announced_chunks() -> None:
    """A gap or a surplus chunk is refused and nothing is lost.

    Raises:
        AssertionError: If a wrong chunk count is accepted.

    """
    table: StagedUploads = StagedUploads(byte_limit=100)
    _ = table.put(owner="a", upload="upload-02", sequence=0, data=b"a")
    _ = table.put(owner="a", upload="upload-02", sequence=2, data=b"c")
    for count in (3, 1, 0):
        try:
            _ = table.take(owner="a", upload="upload-02", count=count)
        except InvalidRequestError:
            continue
        msg: str = f"count={count} should have been refused"
        raise AssertionError(msg)
    _ = table.put(owner="a", upload="upload-02", sequence=1, data=b"b")
    expect(
        actual=table.take(owner="a", upload="upload-02", count=3),
        expected=b"abc",
    )


def test_staging_is_bounded_in_size_count_and_time() -> None:
    """Size, per-tenant count, ids and age are all limited.

    Raises:
        AssertionError: If a limit is not enforced.

    """
    now: list[float] = [0.0]
    table: StagedUploads = StagedUploads(
        byte_limit=10,
        clock=lambda: now[0],
        ttl=5.0,
    )
    _ = table.put(owner="a", upload="upload-03", sequence=0, data=b"1234567")
    for upload, sequence, data in (
        ("upload-03", 1, b"1234"),
        ("bad id!", 0, b"x"),
        ("upload-04", -1, b"x"),
        ("upload-04", SubmitConstants.max_chunks, b"x"),
    ):
        try:
            _ = table.put(
                owner="a",
                upload=upload,
                sequence=sequence,
                data=data,
            )
        except InvalidRequestError:
            continue
        msg: str = f"{upload}/{sequence} should have been refused"
        raise AssertionError(msg)
    now[0] = 6.0
    try:
        _ = table.take(owner="a", upload="upload-03", count=1)
    except NotFoundError:
        pass
    else:
        msg = "an idle upload should have expired"
        raise AssertionError(msg)
    for index in range(SubmitConstants.max_uploads):
        _ = table.put(
            owner="a",
            upload=f"upload-{index:02d}",
            sequence=0,
            data=b"x",
        )
    try:
        _ = table.put(owner="a", upload="upload-extra", sequence=0, data=b"x")
    except InvalidRequestError:
        pass
    else:
        msg = "the per-tenant upload cap was not enforced"
        raise AssertionError(msg)
    _ = table.put(owner="b", upload="upload-extra", sequence=0, data=b"x")
    check(
        condition=table.drop(owner="b", upload="upload-extra"),
        reason="drop must report an existing upload",
    )
    check(
        condition=not table.drop(owner="b", upload="upload-extra"),
        reason="dropping twice must report nothing",
    )


def _await_finish(*, client: TestClient, run_id: str) -> JsonObject:
    """Wait for a run to leave the queue.

    Args:
        client: The test client.
        run_id: Run identifier.

    Returns:
        The final status document.

    Raises:
        AssertionError: When the run never finishes.

    """
    stop: float = monotonic() + 20.0
    while monotonic() < stop:
        state: JsonObject = client.get(
            url=f"/v1/runs/{run_id}",
            headers=Constants.alice,
        ).json()
        if state["status"] not in {"queued", "running"}:
            return state
        sleep(0.05)
    msg: str = "the run never finished"
    raise AssertionError(msg)


def test_a_zip_submitted_by_get_runs_and_finishes(tmp_path: Path) -> None:
    """A URL-safe base64 zip becomes a run that succeeds.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    docker: FakeDocker = FakeDocker()
    runtime: Runtime = _runtime(root=tmp_path, docker=docker)
    try:
        with TestClient(app=runtime.app) as client:
            data: str = urlsafe_b64encode(s=_zip()).decode(encoding="ascii")
            reply: Response = client.get(
                url="/v1/submit",
                params={"data": data, "tools": "lints"},
                headers=Constants.alice,
            )
            expect(actual=reply.status_code, expected=200)
            body: dict[str, object] = reply.json()
            check(condition="urls" in body, reason=f"no follow urls: {body}")
            final: JsonObject = _await_finish(
                client=client,
                run_id=str(object=body["run_id"]),
            )
            expect(actual=final["status"], expected="succeeded")
            mounted: Path = cast(typ="Path", val=docker.workspace)
            found: list[Path] = list(mounted.rglob(pattern="a.py"))
            check(condition=bool(found), reason="archive was not extracted")
            expect(actual=found[0].read_bytes(), expected=Constants.source)
    finally:
        runtime.stop()


def test_a_single_file_is_wrapped_and_analyzed(tmp_path: Path) -> None:
    """A named payload becomes a one-file project, with raw '+' intact.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    docker: FakeDocker = FakeDocker()
    runtime: Runtime = _runtime(root=tmp_path, docker=docker)
    source: bytes = b"\xfb\xef\xbe value = 2\n" * 3
    standard: str = b64encode(s=source).decode(encoding="ascii")
    check(condition="+" in standard, reason="fixture must contain '+'")
    try:
        with TestClient(app=runtime.app) as client:
            reply: Response = client.get(
                url=f"/v1/submit?data={standard}&name=pkg/mod.py&tools=lints",
                headers=Constants.alice,
            )
            expect(actual=reply.status_code, expected=200)
            _ = _await_finish(
                client=client,
                run_id=str(object=reply.json()["run_id"]),
            )
            mounted: Path = cast(typ="Path", val=docker.workspace)
            found: list[Path] = list(mounted.rglob(pattern="mod.py"))
            check(condition=bool(found), reason="file was not extracted")
            expect(actual=found[0].read_bytes(), expected=source)
            expect(actual=found[0].parent.name, expected="pkg")
    finally:
        runtime.stop()


def test_bad_get_submissions_are_refused(tmp_path: Path) -> None:
    """No credential, bad data, hostile names and big payloads fail.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path, docker=FakeDocker())
    try:
        with TestClient(app=runtime.app) as client:
            good: str = urlsafe_b64encode(s=_zip()).decode(encoding="ascii")
            expect(
                actual=client.get(url=f"/v1/submit?data={good}").status_code,
                expected=401,
            )
            for query in (
                "data=%25%25%25",
                "data=",
                f"data={good}&name=../escape.py",
                "data=" + "A" * 9000,
                "data=" + b64encode(s=b"just text").decode(encoding="ascii"),
            ):
                reply: Response = client.get(
                    url=f"/v1/submit?{query}",
                    headers=Constants.alice,
                )
                check(
                    condition=reply.status_code in {400, 422},
                    reason=f"{query[:30]!r} gave {reply.status_code}",
                )
    finally:
        runtime.stop()


def _send(*, client: TestClient, pieces: list[bytes], number: int) -> int:
    """Stage one chunk of the shared upload.

    Args:
        client: The test client.
        pieces: Chunk payloads by sequence number.
        number: Chunk number.

    Returns:
        The HTTP status.

    """
    return client.get(
        url="/v1/submit/chunk",
        params={
            "upload": "upload-alpha",
            "seq": number,
            "data": urlsafe_b64encode(s=pieces[number]).decode(
                encoding="ascii",
            ),
        },
        headers=Constants.alice,
    ).status_code


def test_a_large_payload_is_submitted_in_chunks(tmp_path: Path) -> None:
    """Chunks stage, a gap is reported, and the commit queues the run.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    docker: FakeDocker = FakeDocker()
    runtime: Runtime = _runtime(root=tmp_path, docker=docker)
    archive: bytes = _zip()
    pieces: list[bytes] = [
        archive[start : start + 40] for start in range(0, len(archive), 40)
    ]
    check(
        condition=len(pieces) >= Constants.min_pieces,
        reason="fixture needs several chunks",
    )
    try:
        with TestClient(app=runtime.app) as client:
            for number in range(len(pieces)):
                if number != 1:
                    expect(
                        actual=_send(
                            client=client,
                            pieces=pieces,
                            number=number,
                        ),
                        expected=200,
                    )
            gap: Response = client.get(
                url="/v1/submit/commit",
                params={"upload": "upload-alpha", "count": len(pieces)},
                headers=Constants.alice,
            )
            expect(actual=gap.status_code, expected=400)
            check(
                condition="[1]" in gap.text,
                reason=f"the gap must be named: {gap.text}",
            )
            stranger: Response = client.get(
                url="/v1/submit/commit",
                params={"upload": "upload-alpha", "count": len(pieces)},
                headers=Constants.bob,
            )
            expect(actual=stranger.status_code, expected=404)
            expect(
                actual=_send(client=client, pieces=pieces, number=1),
                expected=200,
            )
            done: Response = client.get(
                url="/v1/submit/commit",
                params={
                    "upload": "upload-alpha",
                    "count": len(pieces),
                    "tools": "lints",
                },
                headers=Constants.alice,
            )
            expect(actual=done.status_code, expected=200)
            final: JsonObject = _await_finish(
                client=client,
                run_id=str(object=done.json()["run_id"]),
            )
            expect(actual=final["status"], expected="succeeded")
    finally:
        runtime.stop()


def test_abort_discards_an_upload_and_paths_stay_out_of_the_monitor(
    tmp_path: Path,
) -> None:
    """Abort reports what it removed; the audit trail omits the payload.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path, docker=FakeDocker())
    secret: str = urlsafe_b64encode(s=b"TOP-SECRET-SOURCE").decode(
        encoding="ascii",
    )
    try:
        with TestClient(app=runtime.app) as client:
            _ = client.get(
                url="/v1/submit/chunk",
                params={"upload": "upload-beta1", "seq": 0, "data": secret},
                headers=Constants.alice,
            )
            first: JsonObject = client.get(
                url="/v1/submit/abort",
                params={"upload": "upload-beta1"},
                headers=Constants.alice,
            ).json()
            second: JsonObject = client.get(
                url="/v1/submit/abort",
                params={"upload": "upload-beta1"},
                headers=Constants.alice,
            ).json()
            expect(actual=first["discarded"], expected=True)
            expect(actual=second["discarded"], expected=False)
            audit: Response = client.get(
                url="/v1/monitor/accesses",
                headers=Constants.root,
            )
            expect(actual=audit.status_code, expected=200)
            check(
                condition=secret not in audit.text
                and "/v1/submit/chunk" in audit.text,
                reason="monitor must record the path but never the payload",
            )
    finally:
        runtime.stop()
