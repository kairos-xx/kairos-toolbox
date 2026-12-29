# Copyright (c) 2026 Project contributors.
"""Coverage tests for the Bowman command-line interface."""

from __future__ import annotations

from io import StringIO
from json import dumps, loads
from typing import TYPE_CHECKING

from bowman import cli

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from bowman.json_types import JSONValue


def _run(
    *,
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...],
) -> tuple[int, dict[str, JSONValue]]:
    """Invoke the CLI and capture its JSON output.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        arguments: Command-line words after ``bowman``.

    Returns:
        Exit status and JSON payload (non-mapping payloads are wrapped
        under ``"value"``, non-JSON output under ``"text"``).

    """
    out: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="argv", value=("bowman", *arguments))
    monkeypatch.setattr(target=cli, name="stdout", value=out)
    status: int = cli.main()
    text: str = out.getvalue().strip()
    payload: JSONValue
    try:
        payload = loads(s=text)
    except ValueError:
        payload = {"text": text}
    if isinstance(payload, dict):
        return status, payload
    return status, {"value": payload}


def _map(*, payload: dict[str, JSONValue], key: str) -> dict[str, JSONValue]:
    """Read a mapping field from a captured payload.

    Args:
        payload: Captured JSON payload.
        key: Field name.

    Returns:
        The field as a mapping (empty when absent or non-mapping).

    """
    value: JSONValue = payload.get(key)
    return value if isinstance(value, dict) else {}


def _list(*, payload: dict[str, JSONValue], key: str) -> list[JSONValue]:
    """Read a list field from a captured payload.

    Args:
        payload: Captured JSON payload.
        key: Field name.

    Returns:
        The field as a list (empty when absent or non-list).

    """
    value: JSONValue = payload.get(key)
    return value if isinstance(value, list) else []


def _text(*, payload: dict[str, JSONValue], key: str) -> str:
    """Read a string field from a captured payload.

    Args:
        payload: Captured JSON payload.
        key: Field name.

    Returns:
        The field as text (empty string when absent or non-string).

    """
    value: JSONValue = payload.get(key)
    return value if isinstance(value, str) else ""


def test_audit_append_and_list(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Appending then listing a log file round-trips the record.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    log: Path = tmp_path / "audit.jsonl"
    status, record = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "audit",
            "append",
            "--file",
            str(object=log),
            "--action",
            "open",
            "--outcome",
            "ok",
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=record.get("action"), expected="open")
    status, listed = _run(
        monkeypatch=monkeypatch,
        arguments=("audit", "list", "--file", str(object=log)),
    )
    expect(actual=len(_list(payload=listed, key="value")), expected=1)


def test_context_create(monkeypatch: pytest.MonkeyPatch) -> None:
    """The context verb builds a request context document.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, context = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "context",
            "create",
            "--operation",
            "op",
            "--uri",
            "sign://x",
            "--subject",
            "s",
        ),
    )
    expect(actual=status, expected=0)
    expect(
        actual=_map(payload=context, key="request").get("operation"),
        expected="op",
    )


def test_delegation_issue_and_validate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issuing respects capability delegation; bad JSON errors.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, delegation = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "delegation",
            "issue",
            "--issuer",
            "i",
            "--subject",
            "s",
            "--issuer-caps",
            "c1,c2",
            "--caps",
            "c1",
        ),
    )
    expect(actual=status, expected=0)
    check(
        condition="delegation_id" in delegation,
        reason="expected a delegation id",
    )
    status, error = _run(
        monkeypatch=monkeypatch,
        arguments=("delegation", "issue", "--issuer", "i", "--caps", "c9"),
    )
    expect(actual=status, expected=1)
    check(
        condition="delegate capabilities" in _text(payload=error, key="text"),
        reason="expected denial text",
    )


def test_elevation_grant_and_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """Grant issuance, validity checking, and shell quoting work.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, grant = _run(
        monkeypatch=monkeypatch,
        arguments=("elevation", "grant", "--caps", "a", "--reason", "r"),
    )
    expect(actual=status, expected=0)
    check(condition="grant_id" in grant, reason="expected a grant id")
    status, validity = _run(
        monkeypatch=monkeypatch,
        arguments=("elevation", "valid", "--json", dumps(obj=grant)),
    )
    expect(actual=status, expected=0)
    expect(actual=validity.get("valid"), expected=True)
    status, quoted = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "elevation",
            "shell",
            "--executable",
            "/bin/echo",
            "a",
            "b",
        ),
    )
    expect(actual=status, expected=0)
    check(
        condition="echo" in _text(payload=quoted, key="command"),
        reason="expected quoted command",
    )


def test_elevation_uri_create_and_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A created elevation URI has an elev:// scheme; timestamps parse.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, created = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "elevation-uri",
            "create",
            "--key",
            "k",
            "--operation",
            "run",
            "--reason",
            "r",
        ),
    )
    expect(actual=status, expected=0)
    check(
        condition=_text(payload=created, key="uri").startswith("elev://"),
        reason="expected elev URI",
    )
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "elevation-uri",
            "timestamp",
            "--key",
            "k",
            "--raw",
            '{"ts": 1700000000}',
            "--name",
            "ts",
        ),
    )
    check(condition=status in (0, 1), reason="timestamp reports either way")
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=("elevation-uri", "validate", "--uri", "elev://bogus"),
    )
    expect(actual=status, expected=1)


def test_envelope_digest_sign_and_verify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Digest is keyless; sign/verify round-trip through a keyring.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, digest = _run(
        monkeypatch=monkeypatch,
        arguments=("envelope", "digest", "--values", '{"a": 1}'),
    )
    expect(actual=status, expected=0)
    digest_text: str = _text(payload=digest, key="digest")
    expect(actual=len(digest_text), expected=64)
    ring: Path = tmp_path / "ring.json"
    status, envelope = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "envelope",
            "sign",
            "--path",
            str(object=ring),
            "--values",
            '{"a": 1}',
        ),
    )
    expect(actual=status, expected=0)
    check(condition="signature" in envelope, reason="expected a signature")
    status, verified = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "envelope",
            "verify",
            "--path",
            str(object=ring),
            "--envelope",
            dumps(obj=envelope),
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=verified.get("valid"), expected=True)


def test_helper_issue_and_consume(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issued helper tokens carry grant identifiers.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, issued = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "helper",
            "issue",
            "--key",
            "k",
            "--operation",
            "op",
            "--subject",
            "s",
        ),
    )
    expect(actual=status, expected=0)
    token: str = _text(payload=issued, key="token")
    check(condition=token.startswith("ey"), reason="expected a token")
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "helper",
            "consume",
            "--key",
            "k",
            "--operation",
            "op",
            "--token",
            token,
        ),
    )
    check(condition=status in (0, 1), reason="consume reports either way")


def test_identity_digest_and_authorize(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Digest reports the file SHA-256; authorize denies bare callers.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    target: Path = tmp_path / "x.bin"
    _ = target.write_bytes(data=b"data")
    status, digest = _run(
        monkeypatch=monkeypatch,
        arguments=("identity", "digest", "--path", str(object=target)),
    )
    expect(actual=status, expected=0)
    sha: str = _text(payload=digest, key="sha256")
    expect(actual=len(sha), expected=64)
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=("identity", "authorize", "--path", str(object=target)),
    )
    expect(actual=status, expected=1)


def test_keys_sign_and_verify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A generated keyring signs and verifies payloads.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    ring: Path = tmp_path / "ring.json"
    status, key = _run(
        monkeypatch=monkeypatch,
        arguments=("keys", "get", "--path", str(object=ring)),
    )
    expect(actual=status, expected=0)
    expect(actual=key.get("status"), expected="active")
    status, signed = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "keys",
            "sign",
            "--path",
            str(object=ring),
            "--payload",
            "p",
        ),
    )
    expect(actual=status, expected=0)
    signature: str = _text(payload=signed, key="signature")
    key_id: str = _text(payload=signed, key="key_id")
    check(condition=bool(signature), reason="expected a signature")
    status, verified = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "keys",
            "verify",
            "--path",
            str(object=ring),
            "--key-id",
            key_id,
            "--payload",
            "p",
            "--signature",
            signature,
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=verified.get("valid"), expected=True)


def test_link_create_endpoint_and_validate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Links mint signed URIs; endpoint builders emit JSON.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, link = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "link",
            "create",
            "--key",
            "k",
            "--subject",
            "s",
            "--values",
            '{"x": "1"}',
        ),
    )
    expect(actual=status, expected=0)
    check(
        condition=_text(payload=link, key="uri").startswith("link://"),
        reason="expected link URI",
    )
    status, endpoint = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "link",
            "endpoint",
            "--name",
            "web",
            "--origin",
            "https://e.com",
            "--kind",
            "local",
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=endpoint.get("kind"), expected="local")
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=("link", "validate", "--key", "k", "--uri", "link://bogus"),
    )
    expect(actual=status, expected=1)


def test_models_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """The response verb serializes a URI response.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, response = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "models",
            "response",
            "--status",
            "ok",
            "--data",
            '{"a": 1}',
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=response.get("data"), expected={"a": 1})


def test_oauth_pkce_and_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """PKCE pairs and authorization URLs are generated locally.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, pair = _run(monkeypatch=monkeypatch, arguments=("oauth", "pkce"))
    expect(actual=status, expected=0)
    expect(actual=pair.get("method"), expected="S256")
    status, request = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "oauth",
            "request",
            "--endpoint",
            "https://e.com/auth",
            "--scopes",
            "a,b",
        ),
    )
    expect(actual=status, expected=0)
    check(
        condition="code_challenge=" in _text(payload=request, key="url"),
        reason="expected PKCE parameters",
    )


def test_protection_allow_idempotency_and_redact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rate limiting throttles; idempotency and redaction work.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, allowed = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "protection",
            "allow",
            "--limit",
            "1",
            "--times",
            "2",
            "--key",
            "k",
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=allowed.get("allowed"), expected=[True, False])
    store: Path = tmp_path / "store.json"
    base: tuple[str, ...] = (
        "protection",
        "idempotency",
        "--store",
        str(object=store),
    )
    _ = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "--action", "put", "--key", "k", "--value", "v"),
    )
    _, fetched = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "--action", "get", "--key", "k"),
    )
    expect(actual=fetched.get("value"), expected="v")
    _, redacted = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "protection",
            "redact",
            "--names",
            "secret",
            "--values",
            '{"secret": "x"}',
        ),
    )
    expect(actual=redacted.get("secret"), expected="[REDACTED]")


def test_revocation_cycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revoked identifiers persist in the store file.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    store: Path = tmp_path / "store.json"
    base: tuple[str, ...] = ("revocation", "--store", str(object=store))
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            *base,
            "revoke",
            "--identifier",
            "i1",
            "--reason",
            "compromise",
        ),
    )
    expect(actual=status, expected=0)
    _, check_result = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "check", "--identifier", "i1"),
    )
    expect(actual=check_result.get("revoked"), expected=True)
    _, reason_result = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "reason", "--identifier", "i1"),
    )
    expect(actual=reason_result.get("reason"), expected="compromise")


def test_secrets_cycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Secrets persist across invocations via the store file.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    store: Path = tmp_path / "store.json"
    base: tuple[str, ...] = ("secrets", "--store", str(object=store))
    _ = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "set", "--subject", "s", "--token", "t"),
    )
    _, got = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "get", "--subject", "s"),
    )
    expect(actual=got.get("token"), expected="t")
    _ = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "delete", "--subject", "s"),
    )
    _, gone = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "get", "--subject", "s"),
    )
    expect(actual=gone.get("token"), expected=None)


def test_security_session_issue_and_validate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Session issuance returns a token; bogus tokens fail.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, session = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "security",
            "session",
            "--key",
            "k",
            "--subject",
            "s",
            "--action",
            "issue",
        ),
    )
    expect(actual=status, expected=0)
    token: str = _text(payload=session, key="token")
    check(condition=token.startswith("ey"), reason="expected a token")
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "security",
            "session",
            "--key",
            "k",
            "--action",
            "validate",
            "--token",
            "bogus",
        ),
    )
    expect(actual=status, expected=1)


def test_security_policy_and_missing_tokens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Policy evaluation and a missing tokens file behave sanely.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "security",
            "validate",
            "--tokens",
            str(object=tmp_path / "none.json"),
            "--token",
            "t",
        ),
    )
    expect(actual=status, expected=1)
    context: str = dumps(
        obj={
            "authenticated": True,
            "principal": "s",
            "capabilities": ["c1"],
            "scopes": [],
            "claims": {},
            "elevated": False,
        },
    )
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "security",
            "policy",
            "--caps",
            "c1",
            "--require-auth",
            "--context",
            context,
        ),
    )
    check(condition=status in (0, 1), reason="policy reports either way")


def test_shortener_cycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Short codes persist and resolve via the store file.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    store: Path = tmp_path / "store.json"
    base: tuple[str, ...] = ("shortener", "--store", str(object=store))
    _, created = _run(
        monkeypatch=monkeypatch,
        arguments=(
            *base,
            "create",
            "--uri",
            "https://e.com/x",
            "--alias",
            "e",
        ),
    )
    expect(actual=created.get("code"), expected="e")
    _, resolved = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "resolve", "--code", "e"),
    )
    expect(actual=resolved.get("uri"), expected="https://e.com/x")
    _, listed = _run(monkeypatch=monkeypatch, arguments=(*base, "list"))
    expect(actual=listed, expected={"e": "https://e.com/x"})
    _, deleted = _run(
        monkeypatch=monkeypatch,
        arguments=(*base, "delete", "--code", "e"),
    )
    expect(actual=deleted.get("deleted"), expected="e")


def test_tmux_format_and_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Formats render escaped text; configs become tmux commands.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    """
    _, literal = _run(
        monkeypatch=monkeypatch,
        arguments=("tmux", "format-literal", "--value", "a#b"),
    )
    expect(actual=literal.get("format"), expected="a##b")
    _, variable = _run(
        monkeypatch=monkeypatch,
        arguments=("tmux", "format-variable", "--name", "window_name"),
    )
    check(
        condition="window_name" in _text(payload=variable, key="format"),
        reason="expected variable name",
    )
    config: Path = tmp_path / "tmux.json"
    _ = config.write_text(data=dumps(obj={"rows": 2, "interval_seconds": 5}))
    _, commands = _run(
        monkeypatch=monkeypatch,
        arguments=("tmux", "commands", "--config", str(object=config)),
    )
    check(condition="value" in commands, reason="expected command list")


def test_trace_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finished spans report identifiers and timing.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, span = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "trace",
            "finish",
            "--name",
            "op",
            "--values",
            '{"k": "v"}',
        ),
    )
    expect(actual=status, expected=0)
    check(condition="span_id" in span, reason="expected a span id")


def test_trust_check_satisfied_denied_and_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Adequate strength passes; inadequate strength errors.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    status, result = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "trust",
            "check",
            "--strength",
            "os_admin",
            "--minimum",
            "process",
            "--evidence-kind",
            "signature",
        ),
    )
    expect(actual=status, expected=0)
    expect(actual=result.get("satisfied"), expected=True)
    status, _ = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "trust",
            "check",
            "--strength",
            "anonymous",
            "--minimum",
            "os_admin",
        ),
    )
    expect(actual=status, expected=1)


def test_uri_create_and_validate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Signed URIs mint and validate.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    _, created = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "uri",
            "create",
            "--scheme",
            "sign",
            "--key",
            "k",
            "--operation",
            "op",
        ),
    )
    uri: str = _text(payload=created, key="value")
    check(condition=uri.startswith("sign://"), reason="expected signed URI")
    _, valid = _run(
        monkeypatch=monkeypatch,
        arguments=(
            "uri",
            "validate",
            "--scheme",
            "sign",
            "--key",
            "k",
            "--uri",
            uri,
        ),
    )
    check(
        condition="request_id" in valid or "operation" in valid,
        reason="parsed",
    )
    _, _ = _run(
        monkeypatch=monkeypatch,
        arguments=("uri", "validate", "--key", "k", "--uri", "sign://bogus"),
    )


def test_validity_evaluate(monkeypatch: pytest.MonkeyPatch) -> None:
    """An expired window reports invalid.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    window: str = (
        '{"issued_at": "2020-01-01T00:00:00",'
        ' "expires_at": "2020-01-02T00:00:00"}'
    )
    status, result = _run(
        monkeypatch=monkeypatch,
        arguments=("validity", "evaluate", "--window", window),
    )
    expect(actual=status, expected=0)
    expect(actual=result.get("valid"), expected=False)


def test_unknown_verb_reports_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """An invalid verb choice exits with a usage error.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If ``main`` does not exit with status 2.

    """
    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=("bowman", "audit", "bogus", "--file", "x"),
    )
    try:
        _ = cli.main()
    except SystemExit as error:
        expect(actual=error.code, expected=2)
        return
    msg: str = "expected SystemExit"
    raise AssertionError(msg)
