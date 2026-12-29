# Copyright (c) 2026 Project contributors.
"""Six-digit host approval for phones outside the host's local network."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from json import JSONDecodeError, dumps, loads
from pathlib import Path
from secrets import randbelow, token_urlsafe
from subprocess import DEVNULL, Popen
from sys import argv, executable
from typing import Final, TypedDict, cast, final

from .pairing import PairingKey
from .product import state_directory


class ApprovalDocument(TypedDict):
    """Persist one pending approval without storing its clear-text code.

    Attributes:
        digest: Keyed hash of the code and request identity.
        session_id: District session the approval unlocks.
        expires_at: ISO timestamp after which the request is invalid.
        approved: Whether the host has entered the matching code.

    """

    digest: str
    session_id: str
    expires_at: str
    approved: bool


@final
class Constants:
    """Group remote pairing limits and launcher arguments.

    Attributes:
        directory_name: State directory holding pending approvals.
        code_modulus: Exclusive upper bound for generated codes.
        code_length: Displayed length of zero-padded codes.
        lifetime: How long a pending request remains valid.
        maximum_pending: Maximum simultaneously pending approvals.
        argument_prefix: CLI argument launching the host approval window.

    """

    directory_name: Final[str] = "remote-pairing"
    code_modulus: Final[int] = 1_000_000
    code_length: Final[int] = 6
    lifetime: Final[timedelta] = timedelta(minutes=5)
    maximum_pending: Final[int] = 5
    argument_prefix: Final[str] = "--pair-approve="


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class PendingApproval:
    """Public values returned to the waiting mobile browser.

    Attributes:
        request_id: Opaque request identity.
        code: Six-digit code to enter on the host.

    """

    request_id: str
    code: str


@final
class RemotePairing:
    """Create, approve, and consume short-lived reverse pairing requests."""

    def __init__(self, *, home: Path) -> None:
        """Bind the approval store to one District home.

        Args:
            home: Home directory owning District state.

        """
        self._home: Path = home
        self._directory: Path = (
            state_directory(home=home) / Constants.directory_name
        )

    def create(self, *, session_id: str) -> PendingApproval:
        """Create a pending code and open the host approval window.

        Args:
            session_id: District session requested by the phone.

        Returns:
            Public request identity and six-digit code.

        Raises:
            RuntimeError: When too many approvals are already pending.

        """
        self._prune()
        pending: list[Path] = list(self._directory.glob(pattern="*.json"))
        if len(pending) >= Constants.maximum_pending:
            msg: str = "too many remote pairing requests are pending"
            raise RuntimeError(msg)
        request_id: str = token_urlsafe(nbytes=12)
        code: str = f"{
            randbelow(exclusive_upper_bound=Constants.code_modulus):0{
                Constants.code_length
            }d}"
        document: ApprovalDocument = {
            "digest": self._digest(request_id=request_id, code=code),
            "session_id": session_id,
            "expires_at": (
                datetime.now(tz=UTC) + Constants.lifetime
            ).isoformat(),
            "approved": False,
        }
        self._save(request_id=request_id, document=document)
        self._open_window(request_id=request_id)
        return PendingApproval(request_id=request_id, code=code)

    def approve(self, *, request_id: str, code: str) -> bool:
        """Approve a pending request when the host enters its mobile code.

        Args:
            request_id: Pending request identity.
            code: Six-digit code read from the mobile page.

        Returns:
            Whether the code matched an unexpired request.

        """
        document: ApprovalDocument | None = self._load(request_id=request_id)
        if document is None or self._expired(document=document):
            return False
        if not compare_digest(
            document["digest"],
            self._digest(request_id=request_id, code=code),
        ):
            return False
        document["approved"] = True
        self._save(request_id=request_id, document=document)
        return True

    def consume(self, *, request_id: str, session_id: str) -> bool:
        """Consume one approved request from its waiting mobile page.

        Args:
            request_id: Pending request identity.
            session_id: Session the mobile page is attempting to open.

        Returns:
            Whether a matching approval was consumed.

        """
        document: ApprovalDocument | None = self._load(request_id=request_id)
        if (
            document is None
            or self._expired(document=document)
            or not document["approved"]
            or document["session_id"] != session_id
        ):
            return False
        self._path(request_id=request_id).unlink(missing_ok=True)
        return True

    @staticmethod
    def _expired(*, document: ApprovalDocument) -> bool:
        """Return whether a request has passed its expiry.

        Args:
            document: Approval document to inspect.

        Returns:
            Whether the request expired or its timestamp is malformed.

        """
        try:
            return datetime.fromisoformat(
                document["expires_at"],
            ) <= datetime.now(tz=UTC)
        except (KeyError, ValueError):
            return True

    @staticmethod
    def _open_window(*, request_id: str) -> None:
        """Start the native host approval prompt without blocking HTTP.

        Args:
            request_id: Pending request the window should approve.

        """
        _ = Popen(
            args=(
                executable,
                str(object=Path(argv[0]).resolve()),
                f"{Constants.argument_prefix}{request_id}",
            ),
            stdin=DEVNULL,
            stdout=DEVNULL,
            stderr=DEVNULL,
            start_new_session=True,
        )

    def _digest(self, *, request_id: str, code: str) -> str:
        """Hash a code with the host key and request identity.

        Args:
            request_id: Pending request identity.
            code: Clear-text six-digit code to hash.

        Returns:
            Hex digest binding the code to the host key and request.

        """
        return sha256(
            data=(
                PairingKey.load(home=self._home)
                + request_id.encode(encoding="utf-8")
                + code.encode(encoding="ascii")
            ),
        ).hexdigest()

    def _load(self, *, request_id: str) -> ApprovalDocument | None:
        """Read one typed approval document when it exists.

        Args:
            request_id: Pending request identity.

        Returns:
            The approval document, or ``None`` when missing or malformed.

        """
        try:
            return cast(
                typ="ApprovalDocument",
                val=loads(
                    s=self._path(request_id=request_id).read_text(
                        encoding="utf-8",
                    ),
                ),
            )
        except (OSError, JSONDecodeError, ValueError):
            return None

    def _save(self, *, request_id: str, document: ApprovalDocument) -> None:
        """Atomically persist one approval document.

        Args:
            request_id: Pending request identity.
            document: Approval document to persist.

        """
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path: Path = self._path(request_id=request_id)
        temporary: Path = path.with_suffix(suffix=".tmp")
        _ = temporary.write_text(
            data=dumps(obj=document, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.chmod(mode=0o600)
        _ = temporary.replace(target=path)

    def _prune(self) -> None:
        """Delete expired approval requests."""
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in self._directory.glob(pattern="*.json"):
            document: ApprovalDocument | None = self._load(
                request_id=path.stem,
            )
            if document is None or self._expired(document=document):
                path.unlink(missing_ok=True)

    def _path(self, *, request_id: str) -> Path:
        """Return a path for an opaque request identity.

        Args:
            request_id: Pending request identity.

        Returns:
            Path to the approval document for the request.

        Raises:
            ValueError: If the request identity is empty or not URL-safe.

        """
        safe: str = "".join(
            character
            for character in request_id
            if character.isalnum() or character in "-_"
        )
        if not safe or safe != request_id:
            msg: str = "invalid remote pairing request identity"
            raise ValueError(msg)
        return self._directory / f"{safe}.json"
