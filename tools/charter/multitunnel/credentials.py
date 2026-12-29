# Copyright (c) 2026 MultiTunnel contributors.
"""Fail-closed OS credential storage with an environment-variable fallback."""

from __future__ import annotations

from dataclasses import dataclass
from getpass import getpass
from importlib import import_module
from os import environ
from typing import TYPE_CHECKING, Protocol, cast, final

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType


class CredentialBackend(Protocol):
    """Minimum contract implemented by OS keyring adapters."""

    def get_password(self, service_name: str, username: str, /) -> str | None:
        """Retrieve a secret from the selected native credential store.

        Args:
            service_name: Logical credential application.
            username: Logical secret name.

        Returns:
            Stored secret value or None when absent.

        """
        ...

    def set_password(
        self,
        service_name: str,
        username: str,
        password: str,
        /,
    ) -> None:
        """Write a secret to native protected credential storage.

        Args:
            service_name: Logical credential application.
            username: Logical secret name.
            password: Secret to persist.

        """
        ...

    def delete_password(self, service_name: str, username: str, /) -> None:
        """Delete a native protected credential.

        Args:
            service_name: Logical credential application.
            username: Logical secret name.

        """
        ...


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class NativeKeyring:
    """Explicit typed adapter around dynamically installed keyring functions.

    Attributes:
        reader: Read a keyring credential.
        writer: Persist a keyring credential.
        deleter: Delete a keyring credential.

    """

    reader: Callable[[str, str], str | None]
    writer: Callable[[str, str, str], None]
    deleter: Callable[[str, str], None]

    def get_password(self, service_name: str, username: str, /) -> str | None:
        """Read a native credential.

        Args:
            service_name: Service identifier.
            username: Credential identifier.

        Returns:
            Credential or none when absent.

        """
        return self.reader(service_name, username)

    def set_password(
        self,
        service_name: str,
        username: str,
        password: str,
        /,
    ) -> None:
        """Write a native credential.

        Args:
            service_name: Service identifier.
            username: Credential identifier.
            password: Credential value.

        """
        self.writer(service_name, username, password)

    def delete_password(self, service_name: str, username: str, /) -> None:
        """Delete a native credential.

        Args:
            service_name: Service identifier.
            username: Credential identifier.

        """
        self.deleter(service_name, username)


def _unavailable_backend(*, message: str) -> CredentialBackend:
    """Raise a contextual backend error outside optional-import handling.

    Args:
        message: Helpful configuration error.

    Returns:
        Never returns because no backend can be created.

    Raises:
        RuntimeError: OS credential backend is nonfunctional.

    """
    raise RuntimeError(message)


def backend() -> CredentialBackend:
    """Load the optional native keyring adapter; reject unavailable backends.

    Returns:
        OS keyring adapter with the required operations.

    Raises:
        RuntimeError: No native keyring backend is available.

    """
    msg: str = (
        "A working OS keyring is required: install "
        "multi-tunnel-auth[credentials] and configure the native secret store"
    )
    try:
        module: ModuleType = import_module(name="keyring")
        get_keyring: Callable[[], CredentialBackend] = cast(
            typ="Callable[[], CredentialBackend]",
            val=module.__dict__["get_keyring"],
        )
        chosen: CredentialBackend = get_keyring()
        if "fail" in type(chosen).__module__.lower():
            return _unavailable_backend(message=msg)
        selected: NativeKeyring = NativeKeyring(
            reader=cast(
                typ="Callable[[str, str], str | None]",
                val=module.__dict__["get_password"],
            ),
            writer=cast(
                typ="Callable[[str, str, str], None]",
                val=module.__dict__["set_password"],
            ),
            deleter=cast(
                typ="Callable[[str, str], None]",
                val=module.__dict__["delete_password"],
            ),
        )
        _ = selected.get_password("multitunnel", "__backend_probe__")
    except (ImportError, RuntimeError, KeyError) as exc:
        raise RuntimeError(msg) from exc
    return selected


def resolve(*, reference: str) -> str:
    """Resolve an environment variable or a keyring reference.

    Resolve an environment variable or a keyring reference without
    exposing values.

    Args:
        reference: Environment variable name or `keyring:name`.

    Returns:
        Credential value, or empty text when unavailable.

    """
    if reference.startswith("keyring:"):
        return (
            backend().get_password(
                "multitunnel",
                reference.removeprefix("keyring:"),
            )
            or ""
        )
    return environ.get(reference, "")


def set_secret(*, name: str) -> None:
    """Read a secret without echo and persist it to the configured OS keyring.

    Args:
        name: Unique logical secret name.

    """
    backend().set_password(
        "multitunnel",
        name,
        getpass(prompt=f"Secret for {name}: "),
    )


def delete_secret(*, name: str) -> None:
    """Delete a secret without showing its previous value.

    Args:
        name: Unique logical secret name.

    """
    backend().delete_password("multitunnel", name)
