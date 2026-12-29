# Copyright (c) 2026 MultiTunnel contributors.
"""Administrator CLI for scoped credentials.

Administrator CLI for scoped credentials, recovery, signed updates and
mTLS.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from dataclasses import asdict
from json import dumps
from pathlib import Path
from sys import stderr, stdout
from time import time
from typing import cast

from tools.charter.multitunnel.config import Config, read_config
from tools.charter.multitunnel.deployment import Deployment
from tools.charter.multitunnel.recovery import Lease, RecoveryStore
from tools.charter.multitunnel.trust import (
    GrantStore,
    create_certificate_authority,
    issue_machine_certificate,
    issue_server_certificate,
)
from tools.charter.multitunnel.updates import SignedUpdater


def _parser() -> ArgumentParser:
    """Declare all administrative arguments using one strict schema.

    Returns:
        Configured command-line parser.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "action",
        choices=(
            "grant",
            "revoke",
            "backup",
            "restore",
            "lease",
            "ca-create",
            "cert-machine",
            "cert-server",
            "update-verify",
            "update-stage",
            "update-activate",
            "update-rollback",
            "deploy-prepare",
            "deploy-commit",
            "deploy-rollback",
        ),
    )
    _ = parser.add_argument(
        "--config",
        type=Path,
        default=Path("tunnels.toml"),
    )
    _ = parser.add_argument("--name", default="")
    _ = parser.add_argument("--role", default="viewer")
    _ = parser.add_argument("--machine", action="append", default=[])
    _ = parser.add_argument("--service", action="append", default=[])
    _ = parser.add_argument("--token", default="")
    _ = parser.add_argument("--days", type=int, default=30)
    _ = parser.add_argument("--file", type=Path)
    _ = parser.add_argument("--target", type=Path)
    _ = parser.add_argument("--key", type=Path)
    _ = parser.add_argument("--certificate", type=Path)
    _ = parser.add_argument("--ca-cert", type=Path)
    _ = parser.add_argument("--ca-key", type=Path)
    _ = parser.add_argument("--signature", type=Path)
    _ = parser.add_argument("--manifest", type=Path)
    _ = parser.add_argument("--digest", default="")
    return parser


def _grant(*, action: str, args: Namespace, config: Config) -> str:
    """Issue or revoke a cryptographically random scoped operator credential.

    Args:
        action: Grant or revoke request.
        args: Validated command-line options.
        config: Trusted runtime configuration.

    Returns:
        Newly issued credential or revocation status.

    """
    store: GrantStore = GrantStore(path=config.state_dir / "grants.sqlite")
    return (
        store.issue(
            name=cast(typ="str", val=args.name),
            role=cast(typ="str", val=args.role),
            expires=time() + cast(typ="int", val=args.days) * 86400,
            machines=cast(typ="list[str]", val=args.machine),
            services=cast(typ="list[str]", val=args.service),
        )
        if action == "grant"
        else dumps(obj=store.revoke(token=cast(typ="str", val=args.token)))
    )


def recovery(*, action: str, args: Namespace, config: Config) -> str:
    """Backup, verify-restore or acquire a locally fenced leadership lease.

    Args:
        action: Backup, restore or lease request.
        args: Validated command-line options.
        config: Trusted runtime configuration.

    Returns:
        Recovery operation status.

    """
    store: RecoveryStore = RecoveryStore(
        path=config.state_dir / "recovery.sqlite",
    )
    if action == "backup":
        return str(
            object=store.backup(destination=cast(typ="Path", val=args.file)),
        )
    if action == "restore":
        store.restore(source=cast(typ="Path", val=args.file))
        return "ok"
    lease: Lease | None = store.acquire(
        resource="controller",
        holder=cast(typ="str", val=args.name),
        duration=20,
        now=time(),
    )
    return dumps(
        obj={"fencing": lease.fencing, "expires": lease.expires}
        if lease
        else {},
    )


def certificates(*, action: str, args: Namespace) -> str:
    """Issue private CA, server or machine client-auth PEM certificates.

    Args:
        action: Certificate operation.
        args: Validated command-line options.

    Returns:
        Issued serial number or completion status.

    """
    certificate: Path = cast(typ="Path", val=args.certificate)
    key: Path = cast(typ="Path", val=args.key)
    if action == "ca-create":
        create_certificate_authority(
            certificate=certificate,
            key=key,
            common_name=cast(typ="str", val=args.name),
        )
        return "ok"
    if action == "cert-machine":
        return str(
            object=issue_machine_certificate(
                ca_cert=cast(typ="Path", val=args.ca_cert),
                ca_key=cast(typ="Path", val=args.ca_key),
                machine=cast(typ="str", val=args.name),
                certificate=certificate,
                key=key,
            ),
        )
    issue_server_certificate(
        ca_cert=cast(typ="Path", val=args.ca_cert),
        ca_key=cast(typ="Path", val=args.ca_key),
        hostname=cast(typ="str", val=args.name),
        certificate=certificate,
        key=key,
    )
    return "ok"


def _updates(*, action: str, args: Namespace) -> str:
    """Verify, stage, activate or roll back a publisher-signed release.

    Args:
        action: Signed release operation.
        args: Validated CLI options.

    Returns:
        Release version, signature details or rollback status.

    """
    updater: SignedUpdater = SignedUpdater(
        target=cast(typ="Path", val=args.target),
        public_key=cast(typ="Path", val=args.key),
    )
    if action == "update-verify":
        return dumps(
            obj=asdict(
                obj=updater.verify(
                    archive=cast(typ="Path", val=args.file),
                    manifest=cast(typ="Path", val=args.manifest),
                    signature=cast(typ="Path", val=args.signature),
                ),
            ),
        )
    if action == "update-stage":
        return updater.stage(
            archive=cast(typ="Path", val=args.file),
            manifest=cast(typ="Path", val=args.manifest),
            signature=cast(typ="Path", val=args.signature),
        ).version
    if action == "update-activate":
        updater.activate()
        return "ok"
    return str(object=updater.rollback())


def _deploy(*, action: str, args: Namespace) -> str:
    """Prepare, health-validate, commit.

    Prepare, health-validate, commit and restore local service
    configuration.

    Args:
        action: Deployment operation.
        args: CLI options identifying staged content.

    Returns:
        Plan digest or commit outcome.

    """
    manager: Deployment = Deployment(config=cast(typ="Path", val=args.config))
    if action == "deploy-prepare":
        return dumps(
            obj={
                "digest": manager.prepare(
                    contents=cast(typ="Path", val=args.file).read_bytes(),
                ).digest,
            },
        )
    if action == "deploy-commit":
        return str(
            object=manager.commit(
                digest=cast(typ="str", val=args.digest),
                probe=lambda config: bool(config.services),
            ),
        )
    return str(object=manager.rollback())


def dispatch(*, action: str, args: Namespace, config: Config) -> str:
    """Dispatch recognized administrative commands to handlers.

    Route recognized administrative commands to their single-purpose
    handlers.

    Args:
        action: Command identifier.
        args: Parsed command-line arguments.
        config: Validated MultiTunnel configuration.

    Returns:
        Text representation of the result.

    """
    if action in {"grant", "revoke"}:
        return _grant(action=action, args=args, config=config)
    if action in {"backup", "restore", "lease"}:
        return recovery(action=action, args=args, config=config)
    if action in {"ca-create", "cert-machine", "cert-server"}:
        return certificates(action=action, args=args)
    return (
        _updates(action=action, args=args)
        if action.startswith("update-")
        else _deploy(action=action, args=args)
    )


def main() -> int:
    """Execute one administrative action, returning explicit shell status.

    Returns:
        Zero on success and nonzero on validation or operational failure.

    """
    args: Namespace = _parser().parse_args()
    try:
        result: str = dispatch(
            action=cast(typ="str", val=args.action),
            args=args,
            config=read_config(path=cast(typ="Path", val=args.config)),
        )
        _ = stdout.write(result + "\n")
    except (ValueError, OSError, TypeError, KeyError) as exc:
        _ = stderr.write(f"Error: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
