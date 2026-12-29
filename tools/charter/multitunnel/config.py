# Copyright (c) 2026 MultiTunnel contributors.
"""Strict immutable TOML configuration for independently protected services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from hashlib import sha256
from pathlib import Path
from re import fullmatch
from socket import AF_INET, SOCK_STREAM, socket
from tomllib import load
from typing import Final, cast, final
from urllib.parse import urlsplit

type TomlValue = (
    str
    | int
    | float
    | bool
    | datetime
    | date
    | time
    | list[TomlValue]
    | dict[str, TomlValue]
)


@final
class Constants:
    """Validated protocol and operating-system limits.

    Attributes:
        https_port: Conventional TLS port.
        hostname_max_length: Maximum DNS hostname length.
        dns_label_max_length: Maximum DNS label length.
        max_tcp_port: Maximum TCP port number.
        max_body_bytes: Upper bound of configurable request body size.

    """

    https_port: Final[int] = 443
    hostname_max_length: Final[int] = 253
    dns_label_max_length: Final[int] = 63
    max_tcp_port: Final[int] = 65_535
    max_body_bytes: Final[int] = 1_073_741_824


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Identity:
    """Identity provider with credentials stored in environment variables.

    Attributes:
        name: Provider name.
        client_id_env: Environment variable holding the OAuth client ID.
        client_secret_env: Environment variable holding the OAuth client
            secret.
        tenant: Microsoft directory tenant ID or domain, never `common` for
            strict OIDC.

    """

    name: str
    client_id_env: str
    client_secret_env: str
    tenant: str = ""


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Service:
    """A local service published through one provider.

    Attributes:
        name: Unique service identifier.
        provider: Tunnel provider identifier.
        hostname: Permanent public hostname assigned by the provider.
        upstream_port: Local upstream HTTP port.
        gateway_port: Local authentication gateway port.
        policy: `public`, `authenticated`, or `restricted`.
        allow_emails: Email allowlist for restricted services.
        allow_subjects: Provider-qualified subject allowlist.
        identities: Enabled identity provider names.
        tunnel: Cloudflare named tunnel UUID.
        credentials_file: Cloudflare named tunnel credentials JSON path.
        namespace: zrok v2 namespace name.
        reserved_name: zrok v2 name (may differ from DNS prefix).
        reserve_ngrok: Whether to create a paid ngrok reserved domain via API.
        public_port: Tailscale Funnel public HTTPS port.
        max_body_bytes: Maximum inbound HTTP body size.

    """

    name: str
    provider: str
    hostname: str
    upstream_port: int
    gateway_port: int
    policy: str
    allow_emails: frozenset[str]
    allow_subjects: frozenset[str]
    identities: tuple[str, ...]
    tunnel: str = ""
    credentials_file: str = ""
    namespace: str = "public"
    reserved_name: str = ""
    reserve_ngrok: bool = False
    public_port: int = 443
    max_body_bytes: int = 16_777_216

    @property
    def public_url(self) -> str:
        """Return the canonical HTTPS origin of the service.

        Returns:
            The resulting validated value.

        """
        suffix: str = (
            f":{self.public_port}"
            if self.provider == "tailscale"
            and self.public_port != Constants.https_port
            else ""
        )
        return f"https://{self.hostname}{suffix}"


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Config:
    """Validated application configuration.

    Attributes:
        services: All service definitions.
        identities: Identity providers available to services.
        state_dir: Private runtime directory for session and provider
            configuration.
        fleet_machine: Optional enrolled machine ID.
        fleet_endpoint: Optional verified fleet-control HTTPS origin.
        fleet_token_env: Environment or OS-keyring reference for agent
            credential.

    """

    services: tuple[Service, ...]
    identities: tuple[Identity, ...]
    state_dir: Path
    fleet_machine: str = ""
    fleet_endpoint: str = ""
    fleet_token_env: str = ""


def _section(*, value: dict[str, TomlValue], key: str) -> dict[str, TomlValue]:
    """Require a TOML table under a given key.

    Args:
        key: Configuration key to access.
        value: Input value to validate or convert.

    Returns:
        The resulting validated value.

    Raises:
        ValueError: The supplied value violates validation requirements.

    """
    msg: str
    entry: TomlValue = value.get(key, {})
    if not isinstance(entry, dict) or any(
        not isinstance(k, str)
        for k in cast(typ="dict[TomlValue, TomlValue]", val=entry)
    ):
        msg = f"Expected table for {key}"
        raise ValueError(msg)
    return cast(typ="dict[str, TomlValue]", val=entry)


def _string(
    *,
    entry: dict[str, TomlValue],
    key: str,
    default: str = "",
) -> str:
    """Read a scalar string without implicit coercion.

    Args:
        default: Value used when the key is absent.
        entry: Validated configuration table.
        key: Configuration key to access.

    Returns:
        The resulting validated value.

    Raises:
        TypeError: The supplied value violates validation requirements.

    """
    msg: str
    value: TomlValue = entry.get(key, default)
    if not isinstance(value, str):
        msg = f"{key} must be a string"
        raise TypeError(msg)
    return value.strip()


def _integer(*, entry: dict[str, TomlValue], key: str, default: int) -> int:
    """Read a scalar integer, rejecting boolean and string coercion.

    Args:
        default: Value used when the key is absent.
        entry: Validated configuration table.
        key: Configuration key to access.

    Returns:
        The resulting validated value.

    Raises:
        TypeError: The supplied value violates validation requirements.

    """
    msg: str
    value: TomlValue = entry.get(key, default)
    if type(value) is not int:
        msg = f"{key} must be an integer"
        raise TypeError(msg)
    return value


def _boolean(
    *,
    entry: dict[str, TomlValue],
    key: str,
    default: bool = False,
) -> bool:
    """Read an explicit boolean from a validated table.

    Args:
        default: Value used when the key is absent.
        entry: Validated configuration table.
        key: Configuration key to access.

    Returns:
        Whether the operation succeeded.

    Raises:
        TypeError: The supplied value violates validation requirements.

    """
    msg: str
    value: TomlValue = entry.get(key, default)
    if type(value) is not bool:
        msg = f"{key} must be a boolean"
        raise TypeError(msg)
    return value


def _strings(*, entry: dict[str, TomlValue], key: str) -> tuple[str, ...]:
    """Read an array of strings, rejecting malformed entries.

    Args:
        entry: Validated configuration table.
        key: Configuration key to access.

    Returns:
        The resulting validated value.

    Raises:
        ValueError: The supplied value violates validation requirements.

    """
    msg: str
    value: TomlValue = entry.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(part, str) for part in cast(typ="list[object]", val=value)
    ):
        msg = f"{key} must be a string array"
        raise ValueError(msg)
    return tuple(
        part.strip()
        for part in cast(typ="list[str]", val=value)
        if part.strip()
    )


def _hostname(*, hostname: str) -> bool:
    """Check DNS syntax and forbid schemes, wildcards, paths, and IP literals.

    Args:
        hostname: Candidate DNS hostname.

    Returns:
        Whether the operation succeeded.

    """
    return (
        len(hostname) <= Constants.hostname_max_length
        and all(
            0 < len(part) <= Constants.dns_label_max_length
            and fullmatch(
                pattern=r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?",
                string=part,
            )
            for part in hostname.split(sep=".")
        )
        and "." in hostname
        and hostname == hostname.lower()
    )


def _identity_definitions(*, root: dict[str, TomlValue]) -> list[Identity]:
    """Validate configured OAuth identity providers.

    Args:
        root: Parsed TOML root table.

    Returns:
        Provider definitions with environment-variable references.

    Raises:
        ValueError: Provider identifier or strict tenant is invalid.

    """
    msg: str
    identities: list[Identity] = []
    identity_table: dict[str, TomlValue] = _section(value=root, key="identity")
    for name, raw in identity_table.items():
        if name not in {
            "google",
            "microsoft",
            "github",
            "apple",
        } or not isinstance(raw, dict):
            msg = f"Unsupported identity provider: {name}"
            raise ValueError(msg)
        entry: dict[str, TomlValue] = cast(typ="dict[str, TomlValue]", val=raw)
        tenant: str = _string(entry=entry, key="tenant")
        if name == "microsoft" and (
            not tenant
            or not fullmatch(pattern=r"[0-9a-fA-F-]{36}", string=tenant)
        ):
            msg = (
                "Microsoft requires an explicit tenant for strict issuer "
                "validation"
            )
            raise ValueError(msg)
        identities.append(
            Identity(
                name=name,
                client_id_env=_string(
                    entry=entry,
                    key="client_id_env",
                    default=f"OAUTH_{name.upper()}_CLIENT_ID",
                ),
                client_secret_env=_string(
                    entry=entry,
                    key="client_secret_env",
                    default=f"OAUTH_{name.upper()}_CLIENT_SECRET",
                ),
                tenant=tenant,
            ),
        )
    return identities


def _auto_gateway_port(*, name: str, occupied: set[int]) -> int:
    """Select an unused deterministic local port for an unconfigured gateway.

    Args:
        name: Stable service identifier.
        occupied: Ports already allocated to this configuration.

    Returns:
        A locally available TCP port.

    Raises:
        RuntimeError: No port is available in the managed range.

    """
    base: int = (
        24000
        + int.from_bytes(
            bytes=sha256(data=name.encode(encoding="utf-8")).digest()[:2],
            byteorder="big",
        )
        % 20000
    )
    for offset in range(20000):
        port: int = 24000 + (base - 24000 + offset) % 20000
        if port in occupied:
            continue
        with socket(family=AF_INET, type=SOCK_STREAM) as client:
            try:
                client.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    msg: str = "No free gateway ports in range 24000-43999"
    raise RuntimeError(msg)


def _validate_service(
    *,
    service: Service,
    identities: list[Identity],
    name: str,
) -> None:
    """Reject dangerous or unsupported tunnel and authorization settings.

    Args:
        service: Proposed immutable service definition.
        identities: Configured identity-provider clients.
        name: Service configuration key for diagnostics.

    Raises:
        ValueError: Invalid provider, listener, identity or public URL
            settings.

    """
    if (
        service.provider not in {"cloudflare", "ngrok", "tailscale", "zrok"}
        or not _hostname(hostname=service.hostname)
        or service.policy not in {"public", "authenticated", "restricted"}
        or not all(
            1 <= port <= Constants.max_tcp_port
            for port in (service.upstream_port, service.gateway_port)
        )
        or service.upstream_port == service.gateway_port
        or service.max_body_bytes < 1
        or service.max_body_bytes > Constants.max_body_bytes
        or (
            service.policy == "restricted"
            and not (service.allow_emails or service.allow_subjects)
        )
        or (service.policy != "public" and not service.identities)
        or any(
            identity not in {item.name for item in identities}
            for identity in service.identities
        )
        or (
            service.provider == "cloudflare"
            and (not service.tunnel or not service.credentials_file)
        )
        or (
            service.provider == "tailscale"
            and service.public_port not in {443, 8443, 10000}
        )
        or (
            service.provider == "zrok"
            and (
                not fullmatch(
                    pattern=r"[a-z0-9][a-z0-9-]{0,62}",
                    string=service.namespace,
                )
                or (
                    service.reserved_name
                    and not fullmatch(
                        pattern=r"[a-z0-9][a-z0-9-]{0,62}",
                        string=service.reserved_name,
                    )
                )
            )
        )
    ):
        msg: str = f"Invalid or unsafe configuration for service {name}"
        raise ValueError(msg)


def read_config(*, path: Path) -> Config:
    """Load and validate a complete service configuration.

    Args:
        path: Path to the TOML source.

    Returns:
        Immutable configuration.

    Raises:
        ValueError: Invalid names, routes, credentials references or access
            policies.
        OSError: Configuration file could not be read.

    """
    msg: str
    with path.open(mode="rb") as stream:
        root: dict[str, TomlValue] = load(stream)
    settings: dict[str, TomlValue] = _section(value=root, key="manager")
    identities: list[Identity] = _identity_definitions(root=root)
    services: list[Service] = []
    allocated_ports: set[int] = set()
    service_table: dict[str, TomlValue] = _section(value=root, key="services")
    for name, raw in service_table.items():
        if not isinstance(raw, dict) or not fullmatch(
            pattern=r"[a-z][a-z0-9_-]{0,49}",
            string=name,
        ):
            msg = f"Invalid service name or table: {name}"
            raise ValueError(msg)
        service_entry: dict[str, TomlValue] = cast(
            typ="dict[str, TomlValue]",
            val=raw,
        )
        configured_port: int = _integer(
            entry=service_entry,
            key="gateway_port",
            default=0,
        )
        assigned_port: int = (
            _auto_gateway_port(name=name, occupied=allocated_ports)
            if configured_port == 0
            else configured_port
        )
        allocated_ports.add(assigned_port)
        service: Service = Service(
            name=name,
            provider=_string(entry=service_entry, key="provider"),
            hostname=_string(entry=service_entry, key="hostname"),
            upstream_port=_integer(entry=service_entry, key="port", default=0),
            gateway_port=assigned_port,
            policy=_string(
                entry=service_entry,
                key="policy",
                default="restricted",
            ),
            allow_emails=frozenset(
                email.lower()
                for email in _strings(entry=service_entry, key="allow_emails")
            ),
            allow_subjects=frozenset(
                _strings(entry=service_entry, key="allow_subjects"),
            ),
            identities=_strings(entry=service_entry, key="identities"),
            tunnel=_string(entry=service_entry, key="tunnel"),
            credentials_file=_string(
                entry=service_entry,
                key="credentials_file",
            ),
            namespace=_string(
                entry=service_entry,
                key="namespace",
                default="public",
            ),
            reserved_name=_string(entry=service_entry, key="reserved_name"),
            reserve_ngrok=_boolean(entry=service_entry, key="reserve_ngrok"),
            public_port=_integer(
                entry=service_entry,
                key="public_port",
                default=443,
            ),
            max_body_bytes=_integer(
                entry=service_entry,
                key="max_body_bytes",
                default=16_777_216,
            ),
        )
        _validate_service(service=service, identities=identities, name=name)
        services.append(service)
    if not services or len(
        {service.gateway_port for service in services},
    ) != len(services):
        msg = "At least one service and unique gateway ports are required"
        raise ValueError(msg)
    if len({service.public_url for service in services}) != len(services):
        msg = "Duplicate public URLs"
        raise ValueError(msg)
    if len(
        {
            service.public_port
            for service in services
            if service.provider == "tailscale"
        },
    ) != sum(service.provider == "tailscale" for service in services):
        msg = "Tailscale Funnel port collision (one hostname per device)"
        raise ValueError(msg)
    for service in services:
        if service.provider == "cloudflare" and any(
            other.provider == "cloudflare"
            and other.tunnel == service.tunnel
            and other.credentials_file != service.credentials_file
            for other in services
        ):
            msg = "Cloudflare tunnel credentials must agree across services"
            raise ValueError(msg)
    state_dir: Path = Path(
        _string(entry=settings, key="state_dir", default="~/.multitunnel"),
    ).expanduser()
    if urlsplit(url=str(object=state_dir)).scheme:
        msg = "Invalid state directory"
        raise ValueError(msg)
    fleet: dict[str, TomlValue] = _section(value=root, key="fleet")
    fleet_machine: str = _string(entry=fleet, key="machine")
    fleet_endpoint: str = _string(entry=fleet, key="endpoint")
    fleet_token_env: str = _string(entry=fleet, key="token_env")
    if any((fleet_machine, fleet_endpoint, fleet_token_env)) and (
        not all((fleet_machine, fleet_endpoint, fleet_token_env))
        or fullmatch(pattern=r"[a-z][a-z0-9_-]{0,49}", string=fleet_machine)
        is None
        or not fleet_endpoint.startswith("https://")
        or "/" in fleet_endpoint[8:]
        or not fullmatch(
            pattern=r"(?:keyring:)?[A-Za-z][A-Za-z0-9_-]*",
            string=fleet_token_env,
        )
    ):
        msg = "Invalid or incomplete [fleet] settings"
        raise ValueError(msg)
    return Config(
        services=tuple(services),
        identities=tuple(identities),
        state_dir=state_dir,
        fleet_machine=fleet_machine,
        fleet_endpoint=fleet_endpoint,
        fleet_token_env=fleet_token_env,
    )
