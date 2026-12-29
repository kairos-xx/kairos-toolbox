# Copyright (c) 2026 Project contributors.
"""Persistent WebAuthn passkeys for previously approved District phones."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import JSONDecodeError, dumps, loads
from secrets import token_bytes, token_urlsafe
from typing import TYPE_CHECKING, Final, TypedDict, cast, final

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    options_to_json,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .pairing import PairingKey
from .product import state_directory

if TYPE_CHECKING:
    from pathlib import Path

    from webauthn.authentication.verify_authentication_response import (
        VerifiedAuthentication,
    )
    from webauthn.helpers.structs import (
        PublicKeyCredentialCreationOptions,
        PublicKeyCredentialRequestOptions,
    )
    from webauthn.registration.verify_registration_response import (
        VerifiedRegistration,
    )

    from .json_config import JsonObject, JsonValue


class ChallengeDocument(TypedDict):
    """Persist one short-lived registration or authentication ceremony.

    Attributes:
        kind: Ceremony kind, registration or authentication.
        challenge: Base64url-encoded WebAuthn challenge.
        session_id: District session owning the ceremony.
        rp_id: Relying party identifier the challenge is bound to.
        origin: Origin the challenge is bound to.
        expires_at: ISO timestamp after which the challenge is invalid.

    """

    kind: str
    challenge: str
    session_id: str
    rp_id: str
    origin: str
    expires_at: str


class CredentialDocument(TypedDict):
    """Persist one verified credential without private key material.

    Attributes:
        credential_id: Base64url-encoded credential identifier.
        public_key: Base64url-encoded credential public key.
        sign_count: Authenticator signature counter.
        session_id: District session the credential is bound to.
        rp_id: Relying party identifier the credential is bound to.

    """

    credential_id: str
    public_key: str
    sign_count: int
    session_id: str
    rp_id: str


@final
class Constants:
    """Group passkey state names and ceremony limits.

    Attributes:
        directory_name: State directory holding passkey data.
        challenges_name: Subdirectory for pending ceremony challenges.
        credentials_name: Subdirectory for verified credentials.
        registration_kind: Challenge kind for enrollment ceremonies.
        authentication_kind: Challenge kind for login ceremonies.
        challenge_bytes: Length in bytes of generated challenges.
        user_handle_bytes: Length in bytes of derived user handles.
        maximum_challenges: Maximum simultaneously pending ceremonies.
        lifetime: How long a challenge remains valid.
        rp_name: Relying party display name shown by authenticators.

    """

    directory_name: Final[str] = "passkeys"
    challenges_name: Final[str] = "challenges"
    credentials_name: Final[str] = "credentials"
    registration_kind: Final[str] = "registration"
    authentication_kind: Final[str] = "authentication"
    challenge_bytes: Final[int] = 32
    user_handle_bytes: Final[int] = 32
    maximum_challenges: Final[int] = 64
    lifetime: Final[timedelta] = timedelta(minutes=5)
    rp_name: Final[str] = "District"


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Ceremony:
    """Browser-ready WebAuthn options and their opaque request identity.

    Attributes:
        request_id: Opaque identifier of the persisted challenge.
        options: WebAuthn options JSON for the browser.

    """

    request_id: str
    options: JsonObject


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ChallengeContext:
    """Inputs persisted for one WebAuthn ceremony.

    Attributes:
        kind: Ceremony kind, registration or authentication.
        challenge: Raw WebAuthn challenge bytes.
        session_id: District session owning the ceremony.
        rp_id: Relying party identifier.
        origin: Origin the ceremony is bound to.

    """

    kind: str
    challenge: bytes
    session_id: str
    rp_id: str
    origin: str


@final
class Passkeys:
    """Register and authenticate passkeys after District pairing."""

    def __init__(self, *, home: Path) -> None:
        """Bind passkey state to one District home.

        Args:
            home: Home directory owning District state.

        """
        root: Path = state_directory(home=home) / Constants.directory_name
        self._home: Path = home
        self._challenges: Path = root / Constants.challenges_name
        self._credentials: Path = root / Constants.credentials_name

    def available(self, *, session_id: str, rp_id: str) -> bool:
        """Return whether a passkey can authenticate this public Arrow.

        Args:
            session_id: District session to check credentials for.
            rp_id: Relying party identifier to match.

        Returns:
            Whether at least one matching credential exists.

        """
        return bool(self._matching(session_id=session_id, rp_id=rp_id))

    def begin_registration(
        self,
        *,
        session_id: str,
        rp_id: str,
        origin: str,
    ) -> Ceremony:
        """Create passkey enrollment options for an approved phone.

        Args:
            session_id: District session enrolling the passkey.
            rp_id: Relying party identifier for the ceremony.
            origin: Origin the ceremony is bound to.

        Returns:
            Browser-ready ceremony with its opaque request identity.

        """
        challenge: bytes = token_bytes(nbytes=Constants.challenge_bytes)
        user_handle: bytes = self._user_handle(
            session_id=session_id,
            rp_id=rp_id,
        )
        options: PublicKeyCredentialCreationOptions = (
            generate_registration_options(
                rp_id=rp_id,
                rp_name=Constants.rp_name,
                user_name=f"District {session_id}",
                user_id=user_handle,
                challenge=challenge,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED,
                    require_resident_key=True,
                    user_verification=UserVerificationRequirement.REQUIRED,
                ),
                exclude_credentials=[
                    PublicKeyCredentialDescriptor(
                        id=base64url_to_bytes(val=document["credential_id"]),
                    )
                    for document in self._matching(
                        session_id=session_id,
                        rp_id=rp_id,
                    )
                ],
            )
        )
        return self._ceremony(
            context=ChallengeContext(
                kind=Constants.registration_kind,
                challenge=challenge,
                session_id=session_id,
                rp_id=rp_id,
                origin=origin,
            ),
            options_json=options_to_json(options=options),
        )

    def finish_registration(
        self,
        *,
        request_id: str,
        credential: JsonObject,
        rp_id: str,
        origin: str,
    ) -> str | None:
        """Verify and store a passkey created by an approved browser.

        Args:
            request_id: Opaque identity of the pending ceremony.
            credential: Browser attestation response JSON.
            rp_id: Expected relying party identifier.
            origin: Expected ceremony origin.

        Returns:
            The owning session identifier, or ``None`` when verification
            fails or the challenge is unknown or expired.

        """
        challenge: ChallengeDocument | None = self._load_challenge(
            request_id=request_id,
            kind=Constants.registration_kind,
            rp_id=rp_id,
            origin=origin,
        )
        if challenge is None:
            return None
        try:
            verification: VerifiedRegistration = verify_registration_response(
                credential=dumps(obj=credential),
                expected_challenge=base64url_to_bytes(
                    val=challenge["challenge"],
                ),
                expected_rp_id=rp_id,
                expected_origin=origin,
                require_user_verification=True,
            )
        except (ValueError, WebAuthnException):
            return None
        document: CredentialDocument = {
            "credential_id": bytes_to_base64url(
                val=verification.credential_id,
            ),
            "public_key": bytes_to_base64url(
                val=verification.credential_public_key,
            ),
            "sign_count": verification.sign_count,
            "session_id": challenge["session_id"],
            "rp_id": rp_id,
        }
        self._save_credential(document=document)
        self._challenge_path(request_id=request_id).unlink(missing_ok=True)
        return challenge["session_id"]

    def begin_authentication(
        self,
        *,
        session_id: str,
        rp_id: str,
        origin: str,
    ) -> Ceremony | None:
        """Create user-verifying authentication options for one Arrow.

        Args:
            session_id: District session to authenticate.
            rp_id: Relying party identifier for the ceremony.
            origin: Origin the ceremony is bound to.

        Returns:
            Browser-ready ceremony, or ``None`` when no credential matches.

        """
        credentials: list[CredentialDocument] = self._matching(
            session_id=session_id,
            rp_id=rp_id,
        )
        if not credentials:
            return None
        challenge: bytes = token_bytes(nbytes=Constants.challenge_bytes)
        options: PublicKeyCredentialRequestOptions = (
            generate_authentication_options(
                rp_id=rp_id,
                challenge=challenge,
                allow_credentials=[
                    PublicKeyCredentialDescriptor(
                        id=base64url_to_bytes(val=document["credential_id"]),
                    )
                    for document in credentials
                ],
                user_verification=UserVerificationRequirement.REQUIRED,
            )
        )
        return self._ceremony(
            context=ChallengeContext(
                kind=Constants.authentication_kind,
                challenge=challenge,
                session_id=session_id,
                rp_id=rp_id,
                origin=origin,
            ),
            options_json=options_to_json(options=options),
        )

    def finish_authentication(
        self,
        *,
        request_id: str,
        credential: JsonObject,
        rp_id: str,
        origin: str,
    ) -> str | None:
        """Verify a passkey assertion and advance its signature counter.

        Args:
            request_id: Opaque identity of the pending ceremony.
            credential: Browser assertion response JSON.
            rp_id: Expected relying party identifier.
            origin: Expected ceremony origin.

        Returns:
            The owning session identifier, or ``None`` when verification
            fails or the challenge is unknown or expired.

        """
        challenge: ChallengeDocument | None = self._load_challenge(
            request_id=request_id,
            kind=Constants.authentication_kind,
            rp_id=rp_id,
            origin=origin,
        )
        identifier: JsonValue | None = credential.get("id")
        if challenge is None or not isinstance(identifier, str):
            return None
        document: CredentialDocument | None = self._credential(
            credential_id=identifier,
        )
        if (
            document is None
            or document["session_id"] != challenge["session_id"]
            or document["rp_id"] != rp_id
        ):
            return None
        try:
            verification: VerifiedAuthentication = (
                verify_authentication_response(
                    credential=dumps(obj=credential),
                    expected_challenge=base64url_to_bytes(
                        val=challenge["challenge"],
                    ),
                    expected_rp_id=rp_id,
                    expected_origin=origin,
                    credential_public_key=base64url_to_bytes(
                        val=document["public_key"],
                    ),
                    credential_current_sign_count=document["sign_count"],
                    require_user_verification=True,
                )
            )
        except (ValueError, WebAuthnException):
            return None
        document["sign_count"] = verification.new_sign_count
        self._save_credential(document=document)
        self._challenge_path(request_id=request_id).unlink(missing_ok=True)
        return challenge["session_id"]

    @staticmethod
    def _safe_path(*, directory: Path, value: str) -> Path:
        """Build a path only for an unmodified URL-safe identity.

        Args:
            directory: Directory the document path must live in.
            value: Identity to use as the file name.

        Returns:
            Path to the JSON document for the identity.

        Raises:
            ValueError: If the identity is empty or not URL-safe.

        """
        safe: str = "".join(
            character
            for character in value
            if character.isalnum() or character in "-_"
        )
        if not safe or safe != value:
            msg: str = "invalid passkey state identity"
            raise ValueError(msg)
        return directory / f"{safe}.json"

    @staticmethod
    def _write(*, path: Path, value: JsonObject) -> None:
        """Atomically write one private JSON document.

        Args:
            path: Destination path for the document.
            value: JSON object to persist.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary: Path = path.with_suffix(suffix=".tmp")
        _ = temporary.write_text(
            data=dumps(obj=value, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.chmod(mode=0o600)
        _ = temporary.replace(target=path)

    def _ceremony(
        self,
        *,
        context: ChallengeContext,
        options_json: str,
    ) -> Ceremony:
        """Persist a challenge and return its browser options.

        Args:
            context: Ceremony inputs to persist.
            options_json: Serialized WebAuthn options for the browser.

        Returns:
            Browser-ready ceremony with a fresh request identity.

        Raises:
            RuntimeError: If too many ceremonies are already pending.

        """
        self._prune_challenges()
        pending: list[Path] = list(self._challenges.glob(pattern="*.json"))
        if len(pending) >= Constants.maximum_challenges:
            msg: str = "too many passkey ceremonies are pending"
            raise RuntimeError(msg)
        request_id: str = token_urlsafe(nbytes=16)
        document: ChallengeDocument = {
            "kind": context.kind,
            "challenge": bytes_to_base64url(val=context.challenge),
            "session_id": context.session_id,
            "rp_id": context.rp_id,
            "origin": context.origin,
            "expires_at": (
                datetime.now(tz=UTC) + Constants.lifetime
            ).isoformat(),
        }
        self._write(
            path=self._challenge_path(request_id=request_id),
            value=cast(typ="JsonObject", val=document),
        )
        return Ceremony(
            request_id=request_id,
            options=cast(typ="JsonObject", val=loads(s=options_json)),
        )

    def _load_challenge(
        self,
        *,
        request_id: str,
        kind: str,
        rp_id: str,
        origin: str,
    ) -> ChallengeDocument | None:
        """Load a matching unexpired challenge.

        Args:
            request_id: Opaque identity of the pending ceremony.
            kind: Expected ceremony kind.
            rp_id: Expected relying party identifier.
            origin: Expected ceremony origin.

        Returns:
            The persisted challenge document, or ``None`` when missing,
            malformed, expired, or not matching.

        """
        try:
            document: ChallengeDocument = cast(
                typ="ChallengeDocument",
                val=loads(
                    s=self._challenge_path(request_id=request_id).read_text(
                        encoding="utf-8",
                    ),
                ),
            )
            expired: bool = datetime.fromisoformat(
                document["expires_at"],
            ) <= datetime.now(tz=UTC)
        except (OSError, JSONDecodeError, KeyError, ValueError):
            return None
        if (
            expired
            or document["kind"] != kind
            or document["rp_id"] != rp_id
            or document["origin"] != origin
        ):
            return None
        return document

    def _prune_challenges(self) -> None:
        """Remove expired or malformed WebAuthn challenge documents."""
        self._challenges.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in self._challenges.glob(pattern="*.json"):
            try:
                document: ChallengeDocument = cast(
                    typ="ChallengeDocument",
                    val=loads(s=path.read_text(encoding="utf-8")),
                )
                expired: bool = datetime.fromisoformat(
                    document["expires_at"],
                ) <= datetime.now(tz=UTC)
            except (OSError, JSONDecodeError, KeyError, ValueError):
                expired = True
            if expired:
                path.unlink(missing_ok=True)

    def _matching(
        self,
        *,
        session_id: str,
        rp_id: str,
    ) -> list[CredentialDocument]:
        """Return credentials authorized for one session and RP.

        Args:
            session_id: District session to match.
            rp_id: Relying party identifier to match.

        Returns:
            Credential documents bound to the session and RP.

        """
        documents: list[CredentialDocument] = []
        for path in self._credentials.glob(pattern="*.json"):
            try:
                document: CredentialDocument = cast(
                    typ="CredentialDocument",
                    val=loads(s=path.read_text(encoding="utf-8")),
                )
            except (OSError, JSONDecodeError):
                continue
            if (
                document.get("session_id") == session_id
                and document.get("rp_id") == rp_id
            ):
                documents.append(document)
        return documents

    def _credential(self, *, credential_id: str) -> CredentialDocument | None:
        """Load one credential by browser identifier.

        Args:
            credential_id: Base64url credential identifier.

        Returns:
            The credential document, or ``None`` when missing or malformed.

        """
        try:
            return cast(
                typ="CredentialDocument",
                val=loads(
                    s=self._credential_path(
                        credential_id=credential_id,
                    ).read_text(encoding="utf-8"),
                ),
            )
        except (OSError, JSONDecodeError, ValueError):
            return None

    def _save_credential(self, *, document: CredentialDocument) -> None:
        """Atomically persist a verified passkey.

        Args:
            document: Credential document to persist.

        """
        self._write(
            path=self._credential_path(
                credential_id=document["credential_id"],
            ),
            value=cast(typ="JsonObject", val=document),
        )

    def _challenge_path(self, *, request_id: str) -> Path:
        """Return the private path for one opaque challenge request.

        Args:
            request_id: Opaque ceremony request identifier.

        Returns:
            Path to the challenge document.

        """
        return self._safe_path(directory=self._challenges, value=request_id)

    def _credential_path(self, *, credential_id: str) -> Path:
        """Return the private path for one base64url credential identity.

        Args:
            credential_id: Base64url credential identifier.

        Returns:
            Path to the credential document.

        """
        return self._safe_path(
            directory=self._credentials,
            value=credential_id,
        )

    def _user_handle(self, *, session_id: str, rp_id: str) -> bytes:
        """Derive an opaque stable user handle for one session and RP.

        Args:
            session_id: District session the handle is bound to.
            rp_id: Relying party identifier the handle is bound to.

        Returns:
            Deterministic opaque user handle bytes.

        """
        return sha256(
            data=PairingKey.load(home=self._home)
            + rp_id.encode(encoding="utf-8")
            + session_id.encode(encoding="utf-8"),
        ).digest()[: Constants.user_handle_bytes]
