# Copyright (c) 2026
"""One-request local CLI, with no secrets in command-line arguments."""

from json import dumps, loads
from pathlib import Path
from sys import argv, stdin, stdout
from typing import Final, TextIO, cast, final

from tools.agentbridge.mailbox import Receipt, checked_text
from tools.agentbridge.store import JSON, PersistentMailbox


@final
class Constants:
    """Group module-level constants.

    Attributes:
        max_input: Grouped module constant.
        arg_count: Grouped module constant.

    """

    max_input: Final[int] = 128 * 1024
    arg_count: Final[int] = 3


def _text(*, row: dict[str, JSON], key: str) -> str:
    """Return exact required text, rejecting other types.

    Args:
        row: Request fields.
        key: Required field name.

    Returns:
        Validated bounded text.

    """
    value: JSON = row[key]
    return checked_text(text=value if isinstance(value, str) else None)


def _receipt(*, receipt: Receipt) -> dict[str, JSON]:
    """Project a scoped receipt without capability material.

    Args:
        receipt: Authorized local result.

    Returns:
        JSON-safe receipt fields.

    """
    return {
        "request": receipt.request_id,
        "session": receipt.session_id,
        "message": receipt.message,
        "state": receipt.state.value,
        "response": receipt.response,
        "updated": receipt.updated_at.isoformat(),
    }


def _sender(
    *,
    store: PersistentMailbox,
    command: str,
    row: dict[str, JSON],
) -> dict[str, JSON]:
    """Send an exact proposal, read a receipt or use a fixed routine.

    Args:
        store: Private explicitly selected mailbox.
        command: Fixed sender operation.
        row: Exact input fields.

    Returns:
        Authorized receipt.

    Raises:
        ValueError: If fields do not match the operation.

    """
    base: set[str] = {"capability", "session", "request"}
    extra: dict[str, set[str]] = {
        "send": {"message"},
        "routine": {"grant"},
        "read": set(),
    }
    if set(row) != base | extra[command]:
        msg: str = "Invalid sender fields"
        raise ValueError(msg)
    capability: str = _text(row=row, key="capability")
    session: str = _text(row=row, key="session")
    request: str = _text(row=row, key="request")
    if command == "send":
        result: Receipt = store.submit(
            session_id=session,
            sender=capability,
            request_id=request,
            message=_text(row=row, key="message"),
        )
    elif command == "routine":
        result = store.submit_routine(
            session_id=session,
            sender=capability,
            request_id=request,
            grant_id=_text(row=row, key="grant"),
        )
    else:
        result = store.read(
            session_id=session,
            sender=capability,
            request_id=request,
        )
    return _receipt(receipt=result)


def _owner(
    *,
    store: PersistentMailbox,
    command: str,
    row: dict[str, JSON],
) -> JSON:
    """Review, decide or revoke without granting provider permissions.

    Args:
        store: Private explicitly selected mailbox.
        command: Fixed owner operation.
        row: Exact input fields.

    Returns:
        Scoped result without capability material.

    Raises:
        ValueError: If input fields do not match the operation.

    """
    extras: dict[str, set[str]] = {
        "review": set(),
        "approve": {"request"},
        "reject": {"request"},
        "revoke": {"session"},
    }
    if set(row) != {"capability"} | extras[command]:
        msg: str = "Invalid owner fields"
        raise ValueError(msg)
    owner: str = _text(row=row, key="capability")
    if command == "review":
        return [_receipt(receipt=item) for item in store.review(owner=owner)]
    if command == "revoke":
        store.revoke(owner=owner, session_id=_text(row=row, key="session"))
        return {"revoked": True}
    return _receipt(
        receipt=store.decide(
            owner=owner,
            request_id=_text(row=row, key="request"),
            approve=command == "approve",
        ),
    )


def _dispatch(*, directory: Path, command: str, source: TextIO) -> JSON:
    """Parse and scope a single local request.

    Args:
        directory: Explicit mailbox.
        command: Fixed operation.
        source: Bounded local input.

    Returns:
        Authorized result.

    Raises:
        ValueError: If input is too large or operation unknown.
        TypeError: If request is not an object.

    """
    raw: str = source.read(Constants.max_input + 1)
    if len(raw.encode(encoding="utf-8")) > Constants.max_input:
        msg: str = "Input too large"
        raise ValueError(msg)
    parsed: JSON = cast(typ="JSON", val=loads(s=raw))
    if not isinstance(parsed, dict):
        msg = "Expected request object"
        raise TypeError(msg)
    store: PersistentMailbox = PersistentMailbox(directory=directory)
    if command in {"send", "routine", "read"}:
        return _sender(store=store, command=command, row=parsed)
    if command in {"review", "approve", "reject", "revoke"}:
        return _owner(store=store, command=command, row=parsed)
    msg = "Unknown operation"
    raise ValueError(msg)


def run(
    *,
    directory: Path,
    command: str,
    source: TextIO,
    output: TextIO,
) -> int:
    """Execute one scoped operation using private stdin, not argv secrets.

    Args:
        directory: Owner-selected private local mailbox.
        command: Fixed approved CLI operation.
        source: One bounded JSON input.
        output: Trusted local output.

    Returns:
        Zero on success, one on refusal.

    """
    try:
        result: JSON = _dispatch(
            directory=directory,
            command=command,
            source=source,
        )
    except (OSError, KeyError, TypeError, ValueError):
        _ = output.write("""\
{"ok":false,"error":"Request refused"}
""")
        return 1
    _ = output.write(
        dumps(obj={"ok": True, "result": result})
        + """\

""",
    )
    return 0


def main() -> int:
    """Read an explicit mailbox path and fixed operation only.

    Returns:
        Process status.

    """
    if len(argv) != Constants.arg_count:
        _ = stdout.write("""\
Usage: agentbridge.cli MAILBOX OPERATION
""")
        return 2
    return run(
        directory=Path(argv[1]),
        command=argv[2],
        source=stdin,
        output=stdout,
    )


if __name__ == "__main__":
    raise SystemExit(main())
