# Copyright (c) 2026 Project contributors.
"""Run the District-lite client against a scripted loopback broker.

District-lite is the dependency-free shell a user downloads as a
``client.pyz`` archive.  The archive carries a ``preset.json`` saying
which environment to open, which broker routes to prefer and which
bearer token to present; every later call goes to
``{route}/v1/access/...``.

This example builds that archive in memory-adjacent form — a real zip
file with a real ``preset.json`` — then injects a scripted
``transport`` function (the same hook the test-suite uses) that plays
the broker's health, job-submit, job-log and job-status endpoints.  The
real ``main()`` then runs ``run -- echo example`` end to end: probe
routes, submit the job, stream its log, collect its exit code.
"""

from __future__ import annotations

from json import dumps, loads
from pathlib import Path
from sys import stdout
from time import time
from typing import Final, cast, final
from zipfile import ZIP_DEFLATED, ZipFile

from tools.district_lite.access import main as client_main


@final
class Constants:
    """Group module-level constants.

    Attributes:
        artifacts: Grouped module constant.

    """

    artifacts: Final[Path] = (
        Path(__file__).resolve().parents[3]
        / "artifacts"
        / "examples"
        / "tools"
        / "district_lite"
    )


def _broker(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes,
) -> tuple[int, bytes]:
    """Play the broker's access endpoints with canned responses.

    Args:
        method: HTTP verb the client used.
        url: Absolute URL the client resolved.
        headers: Request headers, including the bearer token.
        body: JSON request body.

    Returns:
        ``(status, body)`` matching the real broker's contract.

    """
    if url.endswith("/health"):
        return (200, b"{}")
    if (
        "/v1/access/" in url
        and headers.get("authorization") != "Bearer example-bearer-token"
    ):
        return (401, b'{"detail": "missing or wrong bearer token"}')
    if method == "POST" and url.endswith("/v1/access/jobs"):
        submitted: object = loads(s=body)
        argv: object = (
            cast(typ="dict[str,object]", val=submitted).get("argv")
            if isinstance(submitted, dict)
            else None
        )
        return (
            200,
            dumps(obj={"id": "job-example-1", "argv": argv}).encode(
                encoding="utf-8",
            ),
        )
    if "/log" in url:
        if url.endswith("offset=0"):
            return (
                200,
                b'{"text": "hello from the example job\\n", "next": 1}',
            )
        return (200, b'{"text": "", "next": 1}')
    return (
        (200, b'{"state": "exited", "exit": {"code": 0}}')
        if url.endswith("/v1/access/jobs/job-example-1")
        else (404, b'{"error": "unscripted"}')
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def main() -> int:
    """Run the scripted-broker demonstration.

    Returns:
        Exit status.

    """
    _line(text="== District-lite: scripted broker ==")
    archive: Path = Constants.artifacts / "client.pyz"
    Constants.artifacts.mkdir(parents=True, exist_ok=True)
    preset: dict[str, object] = {
        "env_id": "env-example-42",
        "token": "example-bearer-token",
        "routes": ("https://broker-a.invalid", "https://broker-b.invalid"),
        "expires_at": int(time()) + 3600,
    }
    bundle: ZipFile = ZipFile(file=archive, mode="w", compression=ZIP_DEFLATED)
    with bundle:
        bundle.writestr(zinfo_or_arcname="preset.json", data=dumps(obj=preset))
    _line(text=f"built client archive {archive} with embedded preset")
    status: int = client_main(
        arguments=("run", "--", "echo", "example"),
        archive=archive,
        transport=_broker,
    )
    _line(text=f"job exit status: {status}")
    _ = client_main(arguments=("info",), archive=archive, transport=_broker)
    return status
