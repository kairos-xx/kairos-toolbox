# Copyright (c) 2026 Project contributors.
"""Test WebAuthn ceremony state used by District mobile pairing."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from district.passkeys import Passkeys
from district.product import state_directory

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from district.json_config import JsonObject, JsonValue
    from district.passkeys import Ceremony


def _mapping(*, value: JsonValue) -> JsonObject:
    """Require a JSON object from generated WebAuthn options.

    Args:
        value: JSON value to narrow to an object.

    Returns:
        The value cast to a JSON object.

    Raises:
        TypeError: If the value is not a JSON object.

    """
    if not isinstance(value, dict):
        msg: str = "expected a JSON object"
        raise TypeError(msg)
    return cast(typ="JsonObject", val=value)


def test_registration_requires_discoverable_user_verification(
    tmp_path: Path,
) -> None:
    """Enrollment requests an OS-backed discoverable passkey.

    Args:
        tmp_path: Isolated District home.

    """
    ceremony: Ceremony = Passkeys(home=tmp_path).begin_registration(
        session_id="45a264",
        rp_id="district.example",
        origin="https://district.example",
    )
    selection: JsonObject = _mapping(
        value=ceremony.options["authenticatorSelection"],
    )
    expect(actual=selection["residentKey"], expected="required")
    expect(actual=selection["userVerification"], expected="required")
    check(
        condition=bool(ceremony.request_id),
        reason="registration challenge must have an opaque request identity",
    )


def test_registration_challenge_is_bound_to_origin(tmp_path: Path) -> None:
    """Another public hostname cannot finish a stored ceremony.

    Args:
        tmp_path: Isolated District home.

    """
    passkeys: Passkeys = Passkeys(home=tmp_path)
    ceremony: Ceremony = passkeys.begin_registration(
        session_id="45a264",
        rp_id="district.example",
        origin="https://district.example",
    )
    check(
        condition=(
            passkeys.finish_registration(
                request_id=ceremony.request_id,
                credential={},
                rp_id="another.example",
                origin="https://another.example",
            )
            is None
        ),
        reason="WebAuthn ceremony must remain bound to its HTTPS origin",
    )
    check(
        condition=(
            passkeys.finish_registration(
                request_id=ceremony.request_id,
                credential={},
                rp_id="district.example",
                origin="https://district.example",
            )
            is None
        ),
        reason="malformed authenticator responses must fail closed",
    )


def test_available_reports_saved_credentials_only(tmp_path: Path) -> None:
    """``available`` reflects stored credentials for session and RP.

    Args:
        tmp_path: Isolated District home.

    """
    passkeys: Passkeys = Passkeys(home=tmp_path)
    expect(
        actual=passkeys.available(
            session_id="45a264",
            rp_id="district.example",
        ),
        expected=False,
    )
    _ = _credential_file(home=tmp_path)
    expect(
        actual=passkeys.available(
            session_id="45a264",
            rp_id="district.example",
        ),
        expected=True,
    )
    expect(
        actual=passkeys.available(
            session_id="other",
            rp_id="district.example",
        ),
        expected=False,
    )
    expect(
        actual=passkeys.begin_authentication(
            session_id="45a264",
            rp_id="district.example",
            origin="https://district.example",
        )
        is not None,
        expected=True,
    )
    expect(
        actual=passkeys.begin_authentication(
            session_id="other",
            rp_id="district.example",
            origin="https://district.example",
        ),
        expected=None,
    )


def test_authentication_flow_rejects_every_mismatch(tmp_path: Path) -> None:
    """Wrong challenges, ids and credentials fail closed.

    Args:
        tmp_path: Isolated District home.

    """
    passkeys: Passkeys = Passkeys(home=tmp_path)
    _ = _credential_file(home=tmp_path)
    ceremony: Ceremony | None = passkeys.begin_authentication(
        session_id="45a264",
        rp_id="district.example",
        origin="https://district.example",
    )
    check(condition=ceremony is not None, reason="ceremony issued")
    expect(
        actual=passkeys.finish_authentication(
            request_id="unknown",
            credential={"id": "Y3JlZA"},
            rp_id="district.example",
            origin="https://district.example",
        ),
        expected=None,
    )
    if ceremony is not None:
        expect(
            actual=passkeys.finish_authentication(
                request_id=ceremony.request_id,
                credential={},
                rp_id="district.example",
                origin="https://district.example",
            ),
            expected=None,
        )
        expect(
            actual=passkeys.finish_authentication(
                request_id=ceremony.request_id,
                credential={"id": "missing"},
                rp_id="district.example",
                origin="https://district.example",
            ),
            expected=None,
        )
        expect(
            actual=passkeys.finish_authentication(
                request_id=ceremony.request_id,
                credential={"id": "Y3JlZA"},
                rp_id="district.example",
                origin="https://district.example",
            ),
            expected=None,
        )


def _credential_file(*, home: Path, name: str = "Y3JlZA") -> Path:
    """Write one credential document into the passkeys store.

    Args:
        home: Isolated District home.
        name: Credential file name.

    Returns:
        The written credential file path.

    """
    directory: Path = state_directory(home=home) / "passkeys" / "credentials"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path: Path = directory / f"{name}.json"
    _ = path.write_text(
        data=(
            '{"credential_id": "' + name + '", "public_key": "a2V5", '
            '"sign_count": 0, "session_id": "45a264", '
            '"rp_id": "district.example"}'
        ),
        encoding="utf-8",
    )
    return path
