# Copyright (c) 2026 MultiTunnel contributors.
"""End-to-end security, registry, recovery, update and controller tests."""

from __future__ import annotations

from argparse import Namespace
from asyncio import run
from hashlib import sha256
from http import HTTPStatus
from json import dumps, loads
from sqlite3 import DatabaseError, connect
from sys import modules
from time import time
from tomllib import TOMLDecodeError
from typing import TYPE_CHECKING, Final, Protocol, TextIO, cast
from zipfile import ZipFile

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import AsyncClient, MockTransport, Request, Response
from starlette.testclient import TestClient

from tools.charter.multitunnel import admin as admin_module
from tools.charter.multitunnel.admin import certificates, recovery
from tools.charter.multitunnel.admin import main as admin_main
from tools.charter.multitunnel.auth import Principal
from tools.charter.multitunnel.control import create_control
from tools.charter.multitunnel.deployment import Deployment, Plan
from tools.charter.multitunnel.failover import Failover, FailoverPolicy
from tools.charter.multitunnel.policy import PolicyStore, Rule
from tools.charter.multitunnel.recovery import Lease, RecoveryStore
from tools.charter.multitunnel.registry import (
    DnsZone,
    Endpoint,
    Registry,
    update_cloudflare_cname,
)
from tools.charter.multitunnel.telemetry import Trace, trace_from_header
from tools.charter.multitunnel.trust import (
    Grant,
    GrantStore,
    create_certificate_authority,
    issue_machine_certificate,
    issue_server_certificate,
)
from tools.charter.multitunnel.updater_agent import UpdateAgent, UpdateFeed
from tools.charter.multitunnel.updates import SignedUpdater, VerifiedRelease

from .support import config

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from starlette.types import ASGIApp

    from tools.charter.multitunnel.config import Config


class ProcessStreams(Protocol):
    """Expose the live process streams used by the CLI test harness.

    Attributes:
        stdout: Currently captured standard output stream.
        stderr: Currently captured standard error stream.

    """

    stdout: TextIO
    stderr: TextIO


class HttpResponse(Protocol):
    """Shared response interface for httpx and the Starlette test client."""

    @property
    def status_code(self) -> int:
        """Return the HTTP status.

        Returns:
            HTTP status code.

        """
        ...

    @property
    def headers(self) -> Mapping[str, str]:
        """Return the response headers.

        Returns:
            Header mapping.

        """
        ...

    @property
    def text(self) -> str:
        """Return the decoded body.

        Returns:
            Text body.

        """
        ...

    def json(self) -> dict[str, str]:
        """Decode the response body.

        Returns:
            JSON object.

        """
        ...


class DeploymentChange(Protocol):
    """Minimal public deployment plan contract.

    Attributes:
        digest: Hash of staged configuration bytes.

    """

    digest: str


class Constants:
    """Reusable test identities and domain strings.

    Attributes:
        token: Secure bootstrap token.
        zone: Cloudflare account zone ID.
        url: Verified external test URL.
        two: Reference value for two.
        three: Reference value for three.
        min_secret_length: Minimum accepted secret length.
        min_output_length: Minimum encrypted output length.
        private_mode: Owner-only filesystem permissions.
        secret: Sensitive fixture value for credential handling.
        invalid_token: Deliberately unusable credential.

    """

    token: Final[str] = "a" * 48
    zone: Final[str] = "0" * 32
    url: Final[str] = "https://one.example.org"
    two: Final[int] = 2
    three: Final[int] = 3
    min_secret_length: Final[int] = 32
    min_output_length: Final[int] = 40
    private_mode: Final[int] = 0o600
    secret: Final[str] = "sec" + "ret"
    invalid_token: Final[str] = "b" + "ad"


def capture_admin_streams(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rebind cached CLI streams to pytest's active capture streams.

    The CLI imports sys.stdout and sys.stderr at module initialization.
    Pytest replaces those streams at test time, so the imported references
    otherwise bypass ``capsys`` and produce empty captured output.

    Args:
        monkeypatch: Fixture for reversible changes to CLI stream bindings.

    """
    streams: ProcessStreams = cast(typ="ProcessStreams", val=modules["sys"])
    monkeypatch.setattr(
        target=admin_module,
        name="stdout",
        value=streams.stdout,
    )
    monkeypatch.setattr(
        target=admin_module,
        name="stderr",
        value=streams.stderr,
    )


def require(*, condition: bool) -> None:
    """Fail clearly without relying on the disabled Python assert statement.

    Args:
        condition: Condition under evaluation.

    Raises:
        AssertionError: The supplied condition is not met.

    """
    if not condition:
        msg: str = "Expected condition was not satisfied"
        raise AssertionError(msg)


def signed_archive(
    *,
    root: Path,
    entries: dict[str, bytes],
) -> tuple[SignedUpdater, Path, Path, Path]:
    """Create a signed disposable release for offline verification tests.

    Args:
        root: Temporary test directory.
        entries: ZIP member names and content.

    Returns:
        Updater and archive, manifest and detached signature.

    """
    private: Ed25519PrivateKey = Ed25519PrivateKey.generate()
    public: Path = root / "publisher.pem"
    _ = public.write_bytes(
        data=private.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ),
    )
    archive: Path = root / "update.zip"
    with ZipFile(file=archive, mode="w") as target:
        for name, contents in entries.items():
            target.writestr(zinfo_or_arcname=name, data=contents)
    manifest: Path = root / "manifest.json"
    _ = manifest.write_text(
        data=dumps(
            obj={
                "version": "2.0.1",
                "sha256": sha256(data=archive.read_bytes()).hexdigest(),
            },
        ),
    )
    signature: Path = root / "manifest.sig"
    _ = signature.write_bytes(data=private.sign(data=manifest.read_bytes()))
    return (
        SignedUpdater(target=root / "deployed", public_key=public),
        archive,
        manifest,
        signature,
    )


def test_grants_roles_scopes_expiry_and_revoke(tmp_path: Path) -> None:
    """Scoped credentials must respect expiry.

    Scoped credentials must respect expiry, role, resources and
    revocation.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    store: GrantStore = GrantStore(path=tmp_path / "grants.sqlite")
    expires: float = time() + 100
    token: str = store.issue(
        name="operator",
        role="operator",
        expires=expires,
        machines=("host1",),
        services=("api",),
    )
    grant: Grant | None = store.resolve(token=token, now=time())
    require(condition=grant is not None)
    require(
        condition=grant is not None
        and grant.permits(action="operate", machine="host1", service="api"),
    )
    require(condition=grant is not None and not grant.permits(action="enroll"))
    require(
        condition=grant is not None
        and not grant.permits(action="operate", machine="host2"),
    )
    require(
        condition=store.resolve(token=Constants.invalid_token, now=time())
        is None,
    )
    require(condition=store.resolve(token=token, now=expires + 1) is None)
    require(condition=store.revoke(token=token))
    require(condition=store.resolve(token=token, now=time()) is None)
    require(condition=not store.revoke(token=token))
    for invalid in ("anonymous", "sudo"):
        with pytest.raises(expected_exception=ValueError, match=r".+"):
            _ = store.issue(name="test", role=invalid, expires=expires)
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = store.issue(name="", role="admin", expires=expires)
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = store.issue(name="test", role="viewer", expires=time() - 1)
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = store.issue(
            name="test",
            role="viewer",
            expires=expires,
            machines=("bad,name",),
        )


def test_recovery_lease_fencing_backup_restore(tmp_path: Path) -> None:
    """Leadership must fence expired holders.

    Leadership must fence expired holders and recovery verify durable
    state.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    store: RecoveryStore = RecoveryStore(path=tmp_path / "state.sqlite")
    first: Lease | None = store.acquire(
        resource="control",
        holder="a",
        duration=15,
        now=100.0,
    )
    require(condition=first is not None and first.fencing == 1)
    require(
        condition=store.acquire(
            resource="control",
            holder="b",
            duration=15,
            now=101.0,
        )
        is None,
    )
    renewed: Lease | None = store.acquire(
        resource="control",
        holder="a",
        duration=10,
        now=102.0,
    )
    require(condition=renewed is not None and renewed.fencing == 1)
    changed: Lease | None = store.acquire(
        resource="control",
        holder="b",
        duration=10,
        now=120.0,
    )
    require(condition=changed is not None and changed.fencing == Constants.two)
    require(condition=store.current(resource="control", now=121.0) == changed)
    require(condition=store.current(resource="control", now=131.0) is None)
    for duration in (0.0, 100.0):
        with pytest.raises(expected_exception=ValueError, match=r".+"):
            _ = store.acquire(
                resource="control",
                holder="a",
                duration=duration,
                now=100.0,
            )
    backup: Path = store.backup(destination=tmp_path / "backup.sqlite")
    require(condition=RecoveryStore.verify(database=backup))
    with connect(database=store.path) as db:
        _ = db.execute("DELETE FROM leadership")
    store.restore(source=backup)
    require(condition=store.current(resource="control", now=121.0) == changed)
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = store.backup(destination=store.path)
    invalid: Path = tmp_path / "invalid.sqlite"
    _ = invalid.write_bytes(data=b"not a database")
    with pytest.raises(expected_exception=DatabaseError):
        store.restore(source=invalid)


def test_registry_priorities_and_idempotent_reconciliation(
    tmp_path: Path,
) -> None:
    """Logical identities must remain independent of machine and provider.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    registry: Registry = Registry(path=tmp_path / "registry.sqlite")
    entries: tuple[Endpoint, ...] = (
        Endpoint(
            service="api",
            machine="linux",
            url="https://b.example.org",
            healthy=True,
            priority=20,
        ),
        Endpoint(
            service="api",
            machine="mac",
            url=Constants.url,
            healthy=True,
            priority=10,
        ),
        Endpoint(
            service="api",
            machine="backup",
            url="https://c.example.org",
            healthy=False,
            priority=1,
        ),
    )
    registry.reconcile(service="api", endpoints=entries)
    require(condition=registry.routes(service="api")[0].machine == "mac")
    require(
        condition=len(registry.routes(service="api", healthy_only=True))
        == Constants.two,
    )
    registry.reconcile(service="api", endpoints=entries)
    require(condition=len(registry.routes(service="api")) == Constants.three)
    registry.reconcile(service="api", endpoints=entries[:1])
    require(condition=len(registry.routes(service="api")) == 1)
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        registry.reconcile(service="bad", endpoints=entries)
    for url in (
        "http://one.example.org",
        "https://user:secret@one.example.org",
        "https://one.example.org/private",
    ):
        with pytest.raises(expected_exception=ValueError, match=r".+"):
            _ = Endpoint(service="api", machine="test", url=url)


def test_path_policies_specificity_and_no_public_bypass(
    tmp_path: Path,
) -> None:
    """Route-specific rules must preserve default service protection.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    store: PolicyStore = PolicyStore(path=tmp_path / "policy.sqlite")
    principal: Principal = Principal(
        subject="github:42",
        email="allowed@example.org",
    )
    store.reconcile(
        service="api",
        rules=(
            Rule(method="GET", prefix="/admin", action="deny"),
            Rule(
                method="POST",
                prefix="/admin",
                action="allow_subject",
                value="github:42",
            ),
            Rule(method="*", prefix="/private", action="authenticated"),
            Rule(
                method="WEBSOCKET",
                prefix="/socket",
                action="allow_email",
                value="allowed@example.org",
            ),
        ),
    )
    require(
        condition=not store.permits(
            service="api",
            method="GET",
            path="/admin",
            principal=principal,
        ),
    )
    require(
        condition=store.permits(
            service="api",
            method="POST",
            path="/admin/update",
            principal=principal,
        ),
    )
    require(
        condition=not store.permits(
            service="api",
            method="POST",
            path="/admin/update",
            principal=None,
        ),
    )
    require(
        condition=store.permits(
            service="api",
            method="GET",
            path="/administrator",
            principal=None,
        ),
    )
    require(
        condition=not store.permits(
            service="api",
            method="GET",
            path="/private/a",
            principal=None,
        ),
    )
    require(
        condition=store.permits(
            service="api",
            method="GET",
            path="/private/a",
            principal=principal,
        ),
    )
    require(
        condition=store.permits(
            service="api",
            method="WEBSOCKET",
            path="/socket",
            principal=principal,
        ),
    )
    require(
        condition=not store.permits(
            service="api",
            method="WEBSOCKET",
            path="/socket",
            principal=None,
        ),
    )
    store.reconcile(service="api", rules=())
    require(
        condition=store.permits(
            service="api",
            method="GET",
            path="/admin",
            principal=None,
        ),
    )
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = Rule(method="X", prefix="/test", action="deny")
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = Rule(method="GET", prefix="test", action="deny")


def test_telemetry_context_rejects_spoofing() -> None:
    """Trace propagation must sanitize malformed external identifiers."""
    parent: str = "00-" + "1" * 32 + "-" + "2" * 16 + "-01"
    child: Trace = trace_from_header(incoming=parent)
    require(condition=child.trace_id == "1" * 32 and child.span_id != "2" * 16)
    require(condition=child.header.endswith("-01"))
    root: Trace = trace_from_header(incoming="broken; token=leak")
    require(condition=len(root.trace_id) == Constants.min_secret_length)
    require(condition="leak" not in root.header)


def test_ca_and_short_lived_identity_certificates(tmp_path: Path) -> None:
    """Verify that machine certificates are CA-signed X.509 credentials.

    Machine identities must be X.509 client-auth certificates signed by
    a private CA.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    ca: Path = tmp_path / "ca.crt"
    ca_key: Path = tmp_path / "ca.key"
    create_certificate_authority(
        certificate=ca,
        key=ca_key,
        common_name="MultiTunnel test CA",
    )
    with pytest.raises(expected_exception=FileExistsError):
        create_certificate_authority(
            certificate=ca,
            key=ca_key,
            common_name="test",
        )
    serial: int = issue_machine_certificate(
        ca_cert=ca,
        ca_key=ca_key,
        machine="mac",
        certificate=tmp_path / "mac.crt",
        key=tmp_path / "mac.key",
    )
    require(condition=serial > 0)
    require(
        condition=(tmp_path / "mac.key").stat().st_mode & 0o777
        == Constants.private_mode,
    )
    issue_server_certificate(
        ca_cert=ca,
        ca_key=ca_key,
        hostname="fleet.example.org",
        certificate=tmp_path / "server.crt",
        key=tmp_path / "server.key",
    )
    require(
        condition=b"BEGIN CERTIFICATE"
        in (tmp_path / "server.crt").read_bytes(),
    )
    for machine in ("invalid/../name", "", "NOCAPS"):
        with pytest.raises(expected_exception=ValueError, match=r".+"):
            _ = issue_machine_certificate(
                ca_cert=ca,
                ca_key=ca_key,
                machine=machine,
                certificate=tmp_path / "x.crt",
                key=tmp_path / "x.key",
            )


def test_signed_updates_staging_rollback_and_validation(
    tmp_path: Path,
) -> None:
    """Only pinned publisher signatures authorize release activation.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    updater, archive, manifest, signature = signed_archive(
        root=tmp_path,
        entries={"app.txt": b"updated"},
    )
    updater.target.mkdir()
    _ = (updater.target / "app.txt").write_bytes(data=b"previous")
    verified: VerifiedRelease = updater.verify(
        archive=archive,
        manifest=manifest,
        signature=signature,
    )
    require(condition=verified.version == "2.0.1" and verified.files == 1)
    require(
        condition=updater.stage(
            archive=archive,
            manifest=manifest,
            signature=signature,
        )
        == verified,
    )
    updater.activate()
    require(condition=(updater.target / "app.txt").read_bytes() == b"updated")
    require(condition=updater.rollback())
    require(condition=(updater.target / "app.txt").read_bytes() == b"previous")
    require(condition=not updater.rollback())
    _ = signature.write_bytes(data=b"invalid")
    with pytest.raises(expected_exception=InvalidSignature):
        _ = updater.verify(
            archive=archive,
            manifest=manifest,
            signature=signature,
        )
    unsafe, archive2, manifest2, signature2 = signed_archive(
        root=tmp_path,
        entries={"../escape": b"no"},
    )
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = unsafe.verify(
            archive=archive2,
            manifest=manifest2,
            signature=signature2,
        )


def test_cloudflare_dns_explicit_ownership_and_hysteresis(
    tmp_path: Path,
) -> None:
    """Owned DNS updates require stable health and a verified DNS record.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    calls: list[str] = []

    def handler(request: Request) -> Response:
        """Provide an isolated fake Cloudflare API.

        Args:
            request: Outbound provider API request.

        Returns:
            Provider-shaped response.

        """
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/dns_records"):
            return Response(
                status_code=200,
                json={
                    "result": [
                        {
                            "id": "abc",
                            "type": "CNAME",
                            "name": "api.example.org",
                            "content": "old.example.org",
                        },
                    ],
                },
            )
        if request.method == "PATCH":
            return Response(status_code=200, json={"success": True})
        return Response(
            status_code=200,
            json={"result": {"name": "example.org"}},
        )

    async def checks() -> None:
        """Exercise dry run, applied DNS and denied ownership."""
        async with AsyncClient(
            transport=MockTransport(handler=handler),
            timeout=5,
        ) as client:
            plan: dict[str, str] = await update_cloudflare_cname(
                client=client,
                api_token=Constants.secret,
                zone=DnsZone(
                    zone_id=Constants.zone,
                    hostname="api.example.org",
                ),
                target="one.example.org",
            )
            require(condition=plan["target"] == "one.example.org")
            require(
                condition=not any(call.startswith("PATCH") for call in calls),
            )
            result: dict[str, str] = await update_cloudflare_cname(
                client=client,
                api_token=Constants.secret,
                zone=DnsZone(
                    zone_id=Constants.zone,
                    hostname="api.example.org",
                ),
                target="one.example.org",
                dry_run=False,
            )
            require(condition=result["previous"] == "old.example.org")
            require(condition=any(call.startswith("PATCH") for call in calls))
            with pytest.raises(expected_exception=ValueError, match=r".+"):
                _ = await update_cloudflare_cname(
                    client=client,
                    api_token=Constants.secret,
                    zone=DnsZone(
                        zone_id=Constants.zone,
                        hostname="api.invalid.org",
                    ),
                    target="one.example.org",
                )

    run(main=checks())
    registry: Registry = Registry(path=tmp_path / "registry.sqlite")
    registry.reconcile(
        service="api",
        endpoints=(
            Endpoint(
                service="api",
                machine="mac",
                url=Constants.url,
                healthy=True,
            ),
        ),
    )
    failover: Failover = Failover(
        registry=registry,
        policy=FailoverPolicy(
            service="api",
            hostname="api.example.org",
            zone_id=Constants.zone,
        ),
    )
    require(condition=failover.observe(now=100.0) is None)
    require(condition=failover.observe(now=101.0) is None)
    require(condition=failover.observe(now=102.0) == "one.example.org")
    registry.reconcile(service="api", endpoints=())
    require(condition=failover.observe(now=103.0) is None)
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = FailoverPolicy(service="", hostname="bad", zone_id=Constants.zone)


def test_config_transaction_commit_and_rollback(tmp_path: Path) -> None:
    """Invalid candidate must not replace the active config.

    Invalid candidate must not replace the active config or affect
    rollback.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    original: bytes = (
        b'[manager]\nstate_dir="'
        + (tmp_path / "state").as_posix().encode()
        + b'"\n'
        + b'[services.api]\nprovider="ngrok"\nhostname="api.ngrok-free.app"\n'
        + b'port=8000\ngateway_port=8100\npolicy="public"\n'
    )
    config_path: Path = tmp_path / "tunnels.toml"
    _ = config_path.write_bytes(data=original)
    deployment: Deployment = Deployment(config=config_path)
    with pytest.raises(expected_exception=TOMLDecodeError):
        _ = deployment.prepare(contents=b"broken [")
    require(condition=config_path.read_bytes() == original)
    plan: Plan = deployment.prepare(
        contents=original.replace(b"port=8000", b"port=8001"),
    )
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = deployment.commit(
            digest="bad",
            probe=lambda config: bool(config.services),
        )
    require(
        condition=not deployment.commit(
            digest=plan.digest,
            probe=lambda config: not bool(config.services),
        ),
    )
    require(
        condition=deployment.commit(
            digest=plan.digest,
            probe=lambda config: bool(config.services),
        ),
    )
    require(condition=b"port=8001" in config_path.read_bytes())
    require(condition=deployment.rollback())
    require(condition=config_path.read_bytes() == original)
    require(condition=not deployment.rollback())


def test_advanced_controller_roles_events_registry_and_console(
    tmp_path: Path,
) -> None:
    """The API must enforce role and machine scopes.

    The API enforces role and machine scopes while maintaining
    durable audit cursors.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    app: ASGIApp = create_control(
        state_dir=tmp_path / "fleet",
        operator_token=Constants.token,
    )
    root: dict[str, str] = {"Authorization": f"Bearer {Constants.token}"}
    with TestClient(app=app) as client:
        dashboard: HttpResponse = client.get("/console")
        require(condition=dashboard.status_code == HTTPStatus.OK)
        require(condition="Content-Security-Policy" in dashboard.headers)
        require(condition="__CSP_NONCE__" not in dashboard.text)
        script: HttpResponse = client.get("/console/code.js")
        stylesheet: HttpResponse = client.get("/console/style.css")
        require(condition=script.status_code == HTTPStatus.OK)
        require(condition=stylesheet.status_code == HTTPStatus.OK)
        require(condition="javascript" in script.headers["content-type"])
        require(condition="text/css" in stylesheet.headers["content-type"])
        require(condition="<script src=" in dashboard.text)
        require(condition="<style>" not in dashboard.text)
        require(
            condition=client.get("/v2/machines").status_code
            == HTTPStatus.FORBIDDEN,
        )
        viewer: HttpResponse = client.post(
            url="/v2/grants",
            headers=root,
            json={
                "name": "viewer",
                "role": "viewer",
                "expires": time() + 120,
                "machines": ["mac"],
                "services": ["api"],
            },
        )
        require(condition=viewer.status_code == HTTPStatus.CREATED)
        viewer_headers: dict[str, str] = {
            "Authorization": f"Bearer {viewer.json()['token']}",
        }
        require(
            condition=client.get(
                "/v2/machines",
                headers=viewer_headers,
            ).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=client.post(
                url="/v2/commands",
                headers=viewer_headers,
                json={"machine": "mac", "action": "status"},
            ).status_code
            == HTTPStatus.FORBIDDEN,
        )
        require(
            condition=client.get(
                "/v2/events",
                headers=viewer_headers,
            ).status_code
            == HTTPStatus.FORBIDDEN,
        )
        enrolled: HttpResponse = client.post(
            url="/v2/enroll",
            headers=root,
            json={"machine": "mac"},
        )
        require(condition=enrolled.status_code == HTTPStatus.CREATED)
        require(
            condition=len(enrolled.json()["token"])
            > Constants.min_secret_length,
        )
        require(
            condition=client.get("/v2/machines", headers=root).status_code
            == HTTPStatus.OK,
        )
        queued: HttpResponse = client.post(
            url="/v2/commands",
            headers=root,
            json={"machine": "mac", "action": "status"},
        )
        require(condition=queued.status_code == HTTPStatus.ACCEPTED)
        require(
            condition=client.post(
                url="/v2/commands",
                headers=root,
                json={"machine": "mac", "action": "shell"},
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/grants",
                headers=root,
                json=["invalid"],
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/registry",
                headers=root,
                json={
                    "service": "api",
                    "endpoints": [
                        {
                            "machine": "mac",
                            "url": Constants.url,
                            "priority": 10,
                            "healthy": True,
                        },
                    ],
                },
            ).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=len(
                cast(
                    typ="dict[str, list[dict[str, str]]]",
                    val=client.get(
                        "/v2/registry?service=api",
                        headers=root,
                    ).json(),
                )["endpoints"],
            )
            == 1,
        )
        require(
            condition=client.get(
                "/v2/registry?service=api",
                headers=viewer_headers,
            ).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=client.get(
                "/v2/registry?service=other",
                headers=viewer_headers,
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        events: list[dict[str, str | int | float]] = cast(
            typ="dict[str, list[dict[str, str | int | float]]]",
            val=client.get("/v2/events?after=0", headers=root).json(),
        )["events"]
        require(condition=len(events) >= Constants.two)
        cursor: int = int(events[-1]["id"])
        require(
            condition=cast(
                typ="dict[str, list[str]]",
                val=client.get(
                    f"/v2/events?after={cursor}",
                    headers=root,
                ).json(),
            )["events"]
            == [],
        )
        require(
            condition="multitunnel_"
            in client.get("/v2/metrics", headers=root).text,
        )
        require(
            condition=client.get(
                "/v2/events?after=bad",
                headers=root,
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/backup",
                headers=root,
                json={},
            ).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=cast(
                typ="dict[str, dict[str, int]]",
                val=client.post(
                    url="/v2/leader",
                    headers=root,
                    json={"holder": "node1"},
                ).json(),
            )["lease"]["fencing"]
            == 1,
        )
        require(
            condition=client.get("/v2/leader", headers=root).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=cast(
                typ="dict[str, bool]",
                val=client.post(
                    url="/v2/grants/revoke",
                    headers=root,
                    json={"token": viewer.json()["token"]},
                ).json(),
            )["revoked"],
        )
        require(
            condition=client.get(
                "/v2/machines",
                headers=viewer_headers,
            ).status_code
            == HTTPStatus.FORBIDDEN,
        )


def test_signed_update_agent_rejects_bad_feed_and_rolls_back(
    tmp_path: Path,
) -> None:
    """An opt-in update must verify signatures.

    An opt-in update must verify signatures and roll back failed health
    checks.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    updater, archive, manifest, signature = signed_archive(
        root=tmp_path,
        entries={"release.txt": b"new"},
    )
    updater.target.mkdir()
    _ = (updater.target / "release.txt").write_bytes(data=b"old")
    feed: UpdateFeed = UpdateFeed(
        manifest_url="https://updates.example.org/manifest.json",
        archive_url="https://updates.example.org/release.zip",
        signature_url="https://updates.example.org/manifest.sig",
    )
    for invalid in (
        "http://updates.example.org/bad",
        "https://attacker.example.org/bad",
    ):
        with pytest.raises(expected_exception=ValueError, match=r".+"):
            _ = UpdateFeed(
                manifest_url=invalid,
                archive_url=feed.archive_url,
                signature_url=feed.signature_url,
            )
    assets: dict[str, bytes] = {
        "/manifest.json": manifest.read_bytes(),
        "/release.zip": archive.read_bytes(),
        "/manifest.sig": signature.read_bytes(),
    }

    def handler(request: Request) -> Response:
        """Provide a deterministic same-origin signed update feed.

        Args:
            request: Request for a signed artifact.

        Returns:
            Matching artifact bytes.

        """
        return Response(status_code=200, content=assets[request.url.path])

    async def verify() -> None:
        """Exercise opt-in activation and post-update rollback."""
        agent: UpdateAgent = UpdateAgent(updater=updater, feed=feed)
        async with AsyncClient(
            transport=MockTransport(handler=handler),
        ) as client:

            async def unhealthy() -> bool:
                """Simulate a failed post-update health gate.

                Returns:
                    The observed test result.


                """
                return False

            async def healthy() -> bool:
                """Simulate a healthy restored service.

                Returns:
                    The observed test result.


                """
                return True

            inspected: VerifiedRelease = await agent.check(
                client=client,
                healthy=healthy,
            )
            require(condition=inspected.version == "2.0.1")
            require(
                condition=(updater.target / "release.txt").read_bytes()
                == b"old",
            )
            with pytest.raises(expected_exception=RuntimeError):
                _ = await agent.check(
                    client=client,
                    healthy=unhealthy,
                    apply=True,
                )
            require(
                condition=(updater.target / "release.txt").read_bytes()
                == b"old",
            )
            _ = await agent.check(client=client, healthy=healthy, apply=True)
            require(
                condition=(updater.target / "release.txt").read_bytes()
                == b"new",
            )

    run(main=verify())


def test_admin_recovery_actions_independently(tmp_path: Path) -> None:
    """Verify backup, restore and fenced leases independently of CLI order.

    Args:
        tmp_path: Isolated state and backup directory.

    """
    settings: Config = config(tmp_path=tmp_path)
    backup: Path = tmp_path / "recovery-backup.sqlite"
    args: Namespace = Namespace(file=backup, name="test-leader")
    require(
        condition=recovery(action="backup", args=args, config=settings)
        == str(object=backup)
        and backup.is_file(),
    )
    require(
        condition=recovery(action="restore", args=args, config=settings)
        == "ok",
    )
    lease_result: dict[str, float | int] = cast(
        typ="dict[str, float | int]",
        val=loads(s=recovery(action="lease", args=args, config=settings)),
    )
    require(condition=lease_result.get("fencing", 0) >= 1)


def test_admin_certificate_actions_independently(tmp_path: Path) -> None:
    """Verify all certificate actions without depending on earlier CLI steps.

    Args:
        tmp_path: Isolated certificate output directory.

    """
    ca: Path = tmp_path / "authority.crt"
    ca_key: Path = tmp_path / "authority.key"
    args: Namespace = Namespace(name="test CA", certificate=ca, key=ca_key)
    require(condition=certificates(action="ca-create", args=args) == "ok")
    require(condition=ca.is_file() and ca_key.is_file())
    machine: Path = tmp_path / "machine.crt"
    machine_args: Namespace = Namespace(
        ca_cert=ca,
        ca_key=ca_key,
        name="mac",
        certificate=machine,
        key=tmp_path / "machine.key",
    )
    require(
        condition=bool(certificates(action="cert-machine", args=machine_args))
        and machine.is_file(),
    )
    server: Path = tmp_path / "server.crt"
    server_args: Namespace = Namespace(
        ca_cert=ca,
        ca_key=ca_key,
        name="api.example.org",
        certificate=server,
        key=tmp_path / "server.key",
    )
    require(
        condition=certificates(action="cert-server", args=server_args) == "ok"
        and server.is_file(),
    )


def test_admin_cli_local_trust_and_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Administrative CLI exercises scoped issuance.

    Administrative CLI exercises scoped issuance, recovery and
    certificate generation.

    Args:
        tmp_path: Isolated temporary workspace.
        monkeypatch: Fixture for replacing external dependencies.
        capsys: Captured output fixture.


    """
    config_file: Path = tmp_path / "tunnels.toml"
    _ = config_file.write_text(
        data=f'[manager]\nstate_dir="{tmp_path / "state"}"\n'
        "[identity.github]\n"
        '[services.api]\nprovider="ngrok"\nhostname="api.ngrok-free.app"\n'
        'port=8000\ngateway_port=8100\npolicy="public"\n',
    )

    def execute(
        *,
        action: str,
        options: tuple[str, ...] = (),
    ) -> tuple[int, str]:
        """Exercise a complete parse-and-dispatch administrative command.

        Args:
            action: Allowed CLI action name.
            options: Additional explicit command arguments.

        Returns:
            Exit code and captured standard output.

        """
        monkeypatch.setattr(
            target="sys.argv",
            name=[
                "multitunnel-admin",
                action,
                "--config",
                str(object=config_file),
                *options,
            ],
        )
        capture_admin_streams(monkeypatch=monkeypatch)
        result: int = admin_main()
        return result, capsys.readouterr().out

    expiry: str = "1"
    code, token = execute(
        action="grant",
        options=("--name", "audit", "--role", "auditor", "--days", expiry),
    )
    require(
        condition=code == 0
        and len(token.strip()) > Constants.min_output_length,
    )
    code, output = execute(action="revoke", options=("--token", token.strip()))
    require(condition=code == 0 and "true" in output)
    ca: Path = tmp_path / "ca.crt"
    ca_key: Path = tmp_path / "ca.key"
    require(
        condition=execute(
            action="ca-create",
            options=(
                "--certificate",
                str(object=ca),
                "--key",
                str(object=ca_key),
                "--name",
                "test CA",
            ),
        )[0]
        == 0,
    )
    require(
        condition=execute(
            action="cert-machine",
            options=(
                "--ca-cert",
                str(object=ca),
                "--ca-key",
                str(object=ca_key),
                "--certificate",
                str(object=tmp_path / "mac.crt"),
                "--key",
                str(object=tmp_path / "mac.key"),
                "--name",
                "mac",
            ),
        )[0]
        == 0,
    )
    require(
        condition=execute(
            action="cert-server",
            options=(
                "--ca-cert",
                str(object=ca),
                "--ca-key",
                str(object=ca_key),
                "--certificate",
                str(object=tmp_path / "server.crt"),
                "--key",
                str(object=tmp_path / "server.key"),
                "--name",
                "control.example.org",
            ),
        )[0]
        == 0,
    )
    backup: Path = tmp_path / "backup.sqlite"
    require(
        condition=execute(
            action="backup",
            options=("--file", str(object=backup)),
        )[0]
        == 0,
    )
    require(
        condition=execute(
            action="restore",
            options=("--file", str(object=backup)),
        )[0]
        == 0,
    )
    require(
        condition=execute(action="lease", options=("--name", "node1"))[0] == 0,
    )
    require(
        condition=execute(
            action="deploy-prepare",
            options=("--file", str(object=config_file)),
        )[0]
        == 0,
    )
    require(condition=execute(action="deploy-rollback")[0] == 0)
    require(
        condition=execute(
            action="grant",
            options=("--role", "bad", "--name", "test"),
        )[0]
        == 1,
    )


def test_admin_cli_verified_updates_and_deployment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI release operations require manifest signatures.

    CLI release operations require manifest signatures and preserve
    rollback state.

    Args:
        tmp_path: Isolated temporary workspace.
        monkeypatch: Fixture for replacing external dependencies.
        capsys: Captured output fixture.

    Raises:
        AssertionError: When deployment preparation reports a nonzero exit.

    """
    config_file: Path = tmp_path / "tunnels.toml"
    _ = config_file.write_text(
        data=f'[manager]\nstate_dir="{tmp_path / "state"}"\n'
        "[identity.github]\n"
        '[services.api]\nprovider="ngrok"\nhostname="api.ngrok-free.app"\n'
        'port=8000\ngateway_port=8100\npolicy="public"\n',
    )
    updater, archive, manifest, signature = signed_archive(
        root=tmp_path,
        entries={"version.txt": b"2.0.1"},
    )
    updater.target.mkdir()
    _ = (updater.target / "version.txt").write_bytes(data=b"1.0.0")
    common: tuple[str, ...] = (
        "--target",
        str(object=updater.target),
        "--key",
        str(object=updater.public_key),
        "--file",
        str(object=archive),
        "--manifest",
        str(object=manifest),
        "--signature",
        str(object=signature),
    )

    def execute(*, command: str, options: tuple[str, ...]) -> tuple[int, str]:
        """Execute and capture one administrative CLI invocation.

        Args:
            command: Administrator command.
            options: Additional arguments.

        Returns:
            Exit code and output string.

        """
        monkeypatch.setattr(
            target="sys.argv",
            name=[
                "multitunnel-admin",
                command,
                "--config",
                str(object=config_file),
                *options,
            ],
        )
        capture_admin_streams(monkeypatch=monkeypatch)
        code: int = admin_main()
        captured: tuple[str, str] = capsys.readouterr()
        return code, captured[0] if code == 0 else captured[1]

    require(condition=execute(command="update-verify", options=common)[0] == 0)
    require(condition=execute(command="update-stage", options=common)[0] == 0)
    require(
        condition=execute(command="update-activate", options=common)[0] == 0,
    )
    require(
        condition=(updater.target / "version.txt").read_bytes() == b"2.0.1",
    )
    require(
        condition=execute(command="update-rollback", options=common)[0] == 0,
    )
    require(
        condition=(updater.target / "version.txt").read_bytes() == b"1.0.0",
    )
    candidate: Path = tmp_path / "candidate.toml"
    _ = candidate.write_bytes(
        data=config_file.read_bytes().replace(b"port=8000", b"port=8002"),
    )
    status_code: int
    planned: str
    status_code, planned = execute(
        command="deploy-prepare",
        options=("--file", str(object=candidate)),
    )
    if status_code:
        msg: str = f"deploy-prepare failed: {planned.strip()}"
        raise AssertionError(msg)
    digest: str = cast(typ="dict[str, str]", val=loads(s=planned))["digest"]
    require(
        condition=execute(
            command="deploy-commit",
            options=("--digest", digest),
        )[0]
        == 0,
    )
    require(condition=b"port=8002" in config_file.read_bytes())
    require(condition=execute(command="deploy-rollback", options=())[0] == 0)


def test_signed_release_refuses_unsafe_archives_and_missing_staged_content(
    tmp_path: Path,
) -> None:
    """Release extraction must fail closed.

    Release extraction must fail closed before loading
    attacker-controlled files.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    updater, archive, manifest, signature = signed_archive(
        root=tmp_path,
        entries={"release.txt": b"new"},
    )
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        updater.activate()
    require(condition=not updater.rollback())
    _ = archive.write_bytes(data=archive.read_bytes() + b"tampered")
    with pytest.raises(expected_exception=ValueError, match=r".+"):
        _ = updater.verify(
            archive=archive,
            manifest=manifest,
            signature=signature,
        )
    _ = manifest.write_bytes(data=manifest.read_bytes() + b" ")
    with pytest.raises(expected_exception=InvalidSignature):
        _ = updater.verify(
            archive=archive,
            manifest=manifest,
            signature=signature,
        )
    for name in ("/etc/passwd", "dir/../../outside", "x\\evil"):
        folder: Path = tmp_path / f"untrusted-{len(name)}"
        folder.mkdir(exist_ok=True)
        other, bad_archive, bad_manifest, bad_signature = signed_archive(
            root=folder,
            entries={name: b"bad"},
        )
        with pytest.raises(expected_exception=ValueError, match=r".+"):
            _ = other.verify(
                archive=bad_archive,
                manifest=bad_manifest,
                signature=bad_signature,
            )


def test_controller_validates_malformed_inputs_and_scoped_operator(
    tmp_path: Path,
) -> None:
    """Validate operator scopes and reject unknown routes.

    Operator scopes, unknown routes and malformed registry updates must
    be denied.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    state: Path = tmp_path / "state"
    app: ASGIApp = create_control(
        state_dir=state,
        operator_token=Constants.token,
    )
    root: dict[str, str] = {"Authorization": f"Bearer {Constants.token}"}
    with TestClient(app=app) as client:
        operator_response: HttpResponse = client.post(
            url="/v2/grants",
            headers=root,
            json={
                "name": "operator",
                "role": "operator",
                "expires": time() + 120,
                "machines": ["linux"],
                "services": ["api"],
            },
        )
        require(condition=operator_response.status_code == HTTPStatus.CREATED)
        scoped: dict[str, str] = {
            "Authorization": (f"Bearer {operator_response.json()['token']}"),
        }
        require(
            condition=client.post(
                url="/v2/enroll",
                headers=scoped,
                json={"machine": "linux"},
            ).status_code
            == HTTPStatus.FORBIDDEN,
        )
        require(
            condition=client.post(
                url="/v2/commands",
                headers=scoped,
                json={"machine": "unknown", "action": "status"},
            ).status_code
            == HTTPStatus.FORBIDDEN,
        )
        require(
            condition=client.get("/v2/routes", headers=scoped).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=client.get("/v2/metrics", headers=scoped).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=client.get("/v2/leader", headers=scoped).status_code
            == HTTPStatus.OK,
        )
        require(
            condition=client.get("/v2/no-route", headers=scoped).status_code
            == HTTPStatus.NOT_FOUND,
        )
        require(
            condition=client.post(
                url="/v2/grants",
                headers=root,
                json={"name": "bad", "role": "viewer", "expires": []},
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/registry",
                headers=root,
                json={"service": "api", "endpoints": "invalid"},
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/registry",
                headers=root,
                json={"service": "api", "endpoints": ["invalid"]},
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/registry",
                headers=root,
                json={
                    "service": "api",
                    "endpoints": [{"machine": "linux", "url": Constants.url}],
                },
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/registry",
                headers={**root, "Content-Type": "application/json"},
                content=b"wrong",
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/registry",
                headers={**root, "Content-Type": "application/json"},
                content=b"{" + b"a" * 40000 + b"}",
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/leader",
                headers=root,
                json={"holder": ""},
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.get("/v2/registry", headers=root).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.get(
                "/v2/events?after=not-a-number",
                headers=root,
            ).status_code
            == HTTPStatus.BAD_REQUEST,
        )
        require(
            condition=client.post(
                url="/v2/not-found",
                headers=root,
                json={},
            ).status_code
            == HTTPStatus.NOT_FOUND,
        )


def test_failover_can_apply_verified_dns_and_respects_cooldown(
    tmp_path: Path,
) -> None:
    """Stable health observations trigger a single owned-zone DNS update.

    Args:
        tmp_path: Isolated temporary workspace.


    """
    registry: Registry = Registry(path=tmp_path / "route.sqlite")
    registry.reconcile(
        service="api",
        endpoints=(
            Endpoint(
                service="api",
                machine="mac",
                url=Constants.url,
                healthy=True,
            ),
        ),
    )
    failover: Failover = Failover(
        registry=registry,
        policy=FailoverPolicy(
            service="api",
            hostname="api.example.org",
            zone_id=Constants.zone,
        ),
    )

    def handler(request: Request) -> Response:
        """Model a valid Cloudflare zone and CNAME update response.

        Args:
            request: Outbound API request.

        Returns:
            Mocked provider response.

        """
        if request.method == "PATCH":
            return Response(status_code=200, json={"success": True})
        if request.url.path.endswith("dns_records"):
            return Response(
                status_code=200,
                json={
                    "result": [
                        {
                            "id": "123",
                            "name": "api.example.org",
                            "type": "CNAME",
                            "content": "old.example.org",
                        },
                    ],
                },
            )
        return Response(
            status_code=200,
            json={"result": {"name": "example.org"}},
        )

    async def execute() -> None:
        """Require a stable candidate before changing DNS."""
        async with AsyncClient(
            transport=MockTransport(handler=handler),
        ) as client:
            require(
                condition=await failover.reconcile(
                    client=client,
                    token=Constants.secret,
                    now=100.0,
                )
                is None,
            )
            require(
                condition=await failover.reconcile(
                    client=client,
                    token=Constants.secret,
                    now=101.0,
                )
                is None,
            )
            planned: dict[str, str] | None = await failover.reconcile(
                client=client,
                token=Constants.secret,
                now=102.0,
            )
            require(
                condition=planned is not None
                and planned["target"] == "one.example.org",
            )
            applied: dict[str, str] | None = await failover.reconcile(
                client=client,
                token=Constants.secret,
                now=103.0,
                apply=True,
            )
            require(
                condition=applied is not None
                and applied["previous"] == "old.example.org",
            )
            require(
                condition=await failover.reconcile(
                    client=client,
                    token=Constants.secret,
                    now=104.0,
                    apply=True,
                )
                is None,
            )

    run(main=execute())
