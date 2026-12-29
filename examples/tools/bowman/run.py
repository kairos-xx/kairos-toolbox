# Copyright (c) 2026 Project contributors.
"""Issue a capability-scoped delegation and record it in an audit chain.

This example shows two of Bowman's building blocks working together:

* :class:`DelegationManager` mints a temporary delegation — a strict
  subset of a principal's capabilities that expires on its own — and
  re-validates it against expiry and revocation on every check.
* :class:`HashChainAuditLog` appends tamper-evident audit records: each
  record embeds the previous record's hash, so editing history silently
  is not possible without breaking the chain.

Everything runs locally: the delegation lives in memory, the audit log
is a JSON-lines ``audit.jsonl`` beside it, and no network or signing
backend is involved.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from shutil import rmtree
from sys import stdout
from typing import Final, final

from tools.bowman.audit import AuditEvent, AuditRecord, HashChainAuditLog
from tools.bowman.delegation import (
    Delegation,
    DelegationManager,
    DelegationRequest,
)
from tools.bowman.errors import AuthorizationError
from tools.bowman.revocation import RevocationRegistry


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
        / "bowman"
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def main() -> int:
    """Run the delegation and audit-chain demonstration.

    Returns:
        Exit status.

    """
    revocations: RevocationRegistry = RevocationRegistry()
    manager: DelegationManager = DelegationManager(revocations=revocations)
    _line(text="== Bowman: capability delegation ==")
    delegation: Delegation = DelegationManager.issue(
        request=DelegationRequest(
            issuer="ci-orchestrator",
            subject="runner-07",
            issuer_capabilities=frozenset({"build", "sign", "deploy"}),
            capabilities=frozenset({"build", "sign"}),
            ttl=timedelta(minutes=15),
        ),
    )
    _line(text=f"issued {delegation.delegation_id}")
    _line(
        text=(
            f"  "
            f"{delegation.issuer}"
            f" -> "
            f"{delegation.subject}"
            f": "
            f"{sorted(delegation.capabilities)}"
            f" (expires "
            f"{delegation.expires_at:%H:%M:%S}"
            f" UTC)"
        ),
    )
    manager.validate(delegation=delegation)
    _line(text="  validate(): accepted (fresh, unrevoked)")
    audit_dir: Path = Constants.artifacts
    rmtree(path=audit_dir, ignore_errors=True)
    audit_dir.mkdir(parents=True, exist_ok=True)
    log: HashChainAuditLog = HashChainAuditLog(path=audit_dir / "audit.jsonl")
    now: str = datetime.now(tz=UTC).isoformat()
    first: AuditRecord = log.append(
        event=AuditEvent(
            timestamp=now,
            request_id="req-0001",
            trace_id="trace-example",
            principal="ci-orchestrator",
            action="delegation.issue",
            outcome="granted",
        ),
    )
    second: AuditRecord = log.append(
        event=AuditEvent(
            timestamp=now,
            request_id="req-0002",
            trace_id="trace-example",
            principal="runner-07",
            action="delegation.use",
            outcome="accepted",
        ),
    )
    _line(text="== Hash-chained audit log ==")
    for record in (first, second):
        _line(
            text=(
                f"  #"
                f"{record.sequence}"
                f" "
                f"{record.action}"
                f" hash="
                f"{record.record_hash[:16]}"
                f"… prev="
                f"{record.previous_hash[:16]}"
                f"…"
            ),
        )
    linked: bool = second.previous_hash == first.record_hash
    _line(text=f"  chain intact: {linked}")
    revocations.revoke(
        identifier=delegation.delegation_id,
        reason="example finished",
    )
    try:
        manager.validate(delegation=delegation)
    except AuthorizationError as error:
        _line(text=f"  validate() after revoke: refused ({error})")
    _ = log.append(
        event=AuditEvent(
            timestamp=datetime.now(tz=UTC).isoformat(),
            request_id="req-0003",
            trace_id="trace-example",
            principal="ci-orchestrator",
            action="delegation.revoke",
            outcome="revoked",
        ),
    )
    _line(text=f"audit log written to {audit_dir / 'audit.jsonl'}")
    return 0
