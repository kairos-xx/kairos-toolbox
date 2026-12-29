# Copyright (c) 2026 MultiTunnel contributors.
"""Durable scoped operator credentials.

Durable scoped operator credentials and mutually authenticated TLS
identities.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from re import fullmatch
from secrets import token_urlsafe
from sqlite3 import Cursor, connect
from textwrap import dedent
from time import time
from typing import TYPE_CHECKING, Final, final

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from cryptography.hazmat.primitives.asymmetric.types import PrivateKeyTypes


@final
class Constants:
    """Cryptographic and authorization constraints.

    Attributes:
        min_secret_length: Minimum bearer-token length.
        max_ttl_seconds: Maximum credential validity.
        max_cert_days: Maximum allowable certificate lifetime.
        roles: Valid permissions for operator credentials.

    """

    min_secret_length: Final[int] = 32
    max_ttl_seconds: Final[int] = 365 * 86400
    max_cert_days: Final[int] = 90
    roles: Final[frozenset[str]] = frozenset(
        {"admin", "operator", "auditor", "viewer"},
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Grant:
    """Validated identity and scoped control-plane permission.

    Attributes:
        name: Credential label.
        role: Authorization role.
        machines: Allowed machine IDs, empty for all.
        services: Allowed service IDs, empty for all.
        expires: Expiration timestamp.

    """

    name: str
    role: str
    machines: tuple[str, ...]
    services: tuple[str, ...]
    expires: float

    def permits(
        self,
        *,
        action: str,
        machine: str = "",
        service: str = "",
    ) -> bool:
        """Authorize a named operation and optional resource scopes.

        Args:
            action: One of read, operate, enroll, admin.
            machine: Optional machine resource ID.
            service: Optional service resource ID.

        Returns:
            True when both the role and resource scope permit the action.

        """
        permissions: dict[str, frozenset[str]] = {
            "viewer": frozenset({"read"}),
            "auditor": frozenset({"read", "audit"}),
            "operator": frozenset({"read", "audit", "operate"}),
            "admin": frozenset(
                {"read", "audit", "operate", "enroll", "admin"},
            ),
        }
        return (
            action in permissions.get(self.role, frozenset())
            and (not machine or not self.machines or machine in self.machines)
            and (not service or not self.services or service in self.services)
        )


@final
class GrantStore:
    """Persist SHA-256 fingerprints of high-entropy operator credentials."""

    def __init__(self, *, path: Path) -> None:
        """Create a private authorization database.

        Args:
            path: SQLite database location.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path: Path = path
        with connect(database=path, timeout=10) as db:
            _ = db.execute(
                dedent(
                    text=(
                        "    CREATE TABLE IF NOT EXISTS grants (\n"
                        "                    fingerprint TEXT PRIMARY KEY,"
                        " name TEXT NOT NULL, role TEXT NOT NULL,\n"
                        "                    machines TEXT NOT NULL, services"
                        " TEXT NOT NULL, expires REAL NOT NULL,\n"
                        "                    revoked INTEGER NOT NULL DEFAULT"
                        " 0)"
                    ),
                ),
            )
        path.chmod(mode=0o600)

    def issue(
        self,
        *,
        name: str,
        role: str,
        expires: float,
        machines: Sequence[str] = (),
        services: Sequence[str] = (),
    ) -> str:
        """Issue a new expiring credential, never persisting its cleartext.

        Args:
            name: Human-readable operator identifier.
            role: Authorization role.
            expires: Unix expiration timestamp.
            machines: Optional machine restrictions.
            services: Optional service restrictions.

        Returns:
            Newly generated bearer credential, shown only once.

        Raises:
            ValueError: A credential setting is invalid.

        """
        if (
            role not in Constants.roles
            or not name
            or not time() < expires <= time() + Constants.max_ttl_seconds
        ):
            msg: str = "Invalid credential role, name, or expiry"
            raise ValueError(msg)
        if any(
            "\n" in entry or "," in entry or not entry
            for entry in (*machines, *services)
        ):
            msg = "Invalid credential scope"
            raise ValueError(msg)
        secret: str = token_urlsafe(nbytes=48)
        with connect(database=self.path, timeout=10) as db:
            _ = db.execute(
                "INSERT INTO grants VALUES (?, ?, ?, ?, ?, ?, 0)",
                (
                    sha256(data=secret.encode()).hexdigest(),
                    name,
                    role,
                    ",".join(machines),
                    ",".join(services),
                    expires,
                ),
            )
        return secret

    def resolve(self, *, token: str, now: float) -> Grant | None:
        """Resolve only valid nonrevoked credentials.

        Args:
            token: Supplied high-entropy bearer token.
            now: Injected UTC Unix timestamp.

        Returns:
            Authorized grant or none.

        """
        if len(token) < Constants.min_secret_length:
            return None
        fingerprint: str = sha256(data=token.encode()).hexdigest()
        with connect(database=self.path, timeout=10) as db:
            rows: list[tuple[str, str, str, str, str, float, int]] = (
                db.execute(
                    (
                        "SELECT fingerprint, name, role, machines, "
                        "services, expires, revoked "
                        "FROM grants WHERE fingerprint=?"
                    ),
                    (fingerprint,),
                ).fetchall()
            )
        if (
            not rows
            or rows[0][6]
            or rows[0][5] <= now
            or not compare_digest(rows[0][0], fingerprint)
        ):
            return None
        return Grant(
            name=rows[0][1],
            role=rows[0][2],
            machines=tuple(filter(None, rows[0][3].split(sep=","))),
            services=tuple(filter(None, rows[0][4].split(sep=","))),
            expires=rows[0][5],
        )

    def revoke(self, *, token: str) -> bool:
        """Revoke a credential immediately.

        Args:
            token: Credential to revoke.

        Returns:
            Whether an active record was revoked.

        """
        with connect(database=self.path, timeout=10) as db:
            cursor: Cursor = db.execute(
                (
                    "UPDATE grants SET revoked=1 "
                    "WHERE fingerprint=? AND revoked=0"
                ),
                (sha256(data=token.encode()).hexdigest(),),
            )
            return cursor.rowcount == 1


def issue_machine_certificate(
    *,
    ca_cert: Path,
    ca_key: Path,
    machine: str,
    certificate: Path,
    key: Path,
) -> int:
    """Issue a CA-signed machine client certificate.

    Issue a machine-bound client-auth certificate signed by the supplied
    private CA.

    Args:
        ca_cert: Existing trusted private CA certificate.
        ca_key: Existing private CA key.
        machine: Validated machine identifier.
        certificate: Output certificate PEM.
        key: Output private key PEM.

    Returns:
        Issued X.509 serial number.

    Raises:
        ValueError: Invalid lifetime or machine identity.
        TypeError: Certificate-authority key has an unsupported type.

    """
    if fullmatch(pattern=r"[a-z][a-z0-9_-]{0,49}", string=machine) is None:
        msg: str = "Invalid machine certificate identity or lifetime"
        raise ValueError(msg)
    issuer: x509.Certificate = x509.load_pem_x509_certificate(
        data=ca_cert.read_bytes(),
    )
    private_key: PrivateKeyTypes = serialization.load_pem_private_key(
        data=ca_key.read_bytes(),
        password=None,
    )
    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        msg = "Expected an elliptic-curve certificate authority key"
        raise TypeError(msg)
    new_key: ec.EllipticCurvePrivateKey = ec.generate_private_key(
        curve=ec.SECP256R1(),
    )
    now: datetime = datetime.now(tz=UTC)
    issued: x509.Certificate = (
        x509.CertificateBuilder()
        .subject_name(
            name=x509.Name(
                attributes=[
                    x509.NameAttribute(oid=NameOID.COMMON_NAME, value=machine),
                ],
            ),
        )
        .issuer_name(name=issuer.subject)
        .public_key(key=new_key.public_key())
        .serial_number(number=x509.random_serial_number())
        .not_valid_before(time=now - timedelta(minutes=1))
        .not_valid_after(time=now + timedelta(days=30))
        .add_extension(
            extval=x509.ExtendedKeyUsage(
                usages=[ExtendedKeyUsageOID.CLIENT_AUTH],
            ),
            critical=True,
        )
        .sign(private_key=private_key, algorithm=hashes.SHA256())
    )
    for target, payload in (
        (
            key,
            new_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            ),
        ),
        (
            certificate,
            issued.public_bytes(encoding=serialization.Encoding.PEM),
        ),
    ):
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _ = target.write_bytes(data=payload)
        target.chmod(mode=0o600)
    return issued.serial_number


def create_certificate_authority(
    *,
    certificate: Path,
    key: Path,
    common_name: str,
) -> None:
    """Generate a private X.509 certificate authority.

    Generate a private X.509 certificate authority with restrictive file
    permissions.

    Args:
        certificate: PEM CA certificate output path.
        key: PEM CA private-key output path.
        common_name: Certificate authority identity.

    Raises:
        FileExistsError: Refuses to overwrite existing CA credentials.

    """
    if certificate.exists() or key.exists():
        msg: str = "Cannot overwrite existing certificate authority"
        raise FileExistsError(msg)
    private: ec.EllipticCurvePrivateKey = ec.generate_private_key(
        curve=ec.SECP256R1(),
    )
    now: datetime = datetime.now(tz=UTC)
    subject: x509.Name = x509.Name(
        attributes=[
            x509.NameAttribute(oid=NameOID.COMMON_NAME, value=common_name),
        ],
    )
    signed: x509.Certificate = (
        x509.CertificateBuilder()
        .subject_name(name=subject)
        .issuer_name(name=subject)
        .public_key(key=private.public_key())
        .serial_number(number=x509.random_serial_number())
        .not_valid_before(time=now - timedelta(minutes=1))
        .not_valid_after(time=now + timedelta(days=3650))
        .add_extension(
            extval=x509.BasicConstraints(ca=True, path_length=0),
            critical=True,
        )
        .add_extension(
            extval=x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(private_key=private, algorithm=hashes.SHA256())
    )
    certificate.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _ = certificate.write_bytes(
        data=signed.public_bytes(encoding=serialization.Encoding.PEM),
    )
    _ = key.write_bytes(
        data=private.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
    )
    certificate.chmod(mode=0o644)
    key.chmod(mode=0o600)


def issue_server_certificate(
    *,
    ca_cert: Path,
    ca_key: Path,
    hostname: str,
    certificate: Path,
    key: Path,
) -> None:
    """Issue an mTLS HTTPS server certificate.

    Issue an mTLS HTTPS server certificate with DNS SAN verification
    support.

    Args:
        ca_cert: Trusted private CA PEM certificate.
        ca_key: Trusted private CA PEM key.
        hostname: DNS hostname of the controller.
        certificate: Signed certificate output.
        key: Private key output.

    Raises:
        TypeError: Certificate-authority key has an unsupported type.

    """
    issuer: x509.Certificate = x509.load_pem_x509_certificate(
        data=ca_cert.read_bytes(),
    )
    signing: PrivateKeyTypes = serialization.load_pem_private_key(
        data=ca_key.read_bytes(),
        password=None,
    )
    if not isinstance(signing, ec.EllipticCurvePrivateKey):
        msg: str = "CA must have an elliptic-curve signing key"
        raise TypeError(msg)
    private: ec.EllipticCurvePrivateKey = ec.generate_private_key(
        curve=ec.SECP256R1(),
    )
    now: datetime = datetime.now(tz=UTC)
    issued: x509.Certificate = (
        x509.CertificateBuilder()
        .subject_name(
            name=x509.Name(
                attributes=[
                    x509.NameAttribute(
                        oid=NameOID.COMMON_NAME,
                        value=hostname,
                    ),
                ],
            ),
        )
        .issuer_name(name=issuer.subject)
        .public_key(key=private.public_key())
        .serial_number(number=x509.random_serial_number())
        .not_valid_before(time=now - timedelta(minutes=1))
        .not_valid_after(time=now + timedelta(days=30))
        .add_extension(
            extval=x509.SubjectAlternativeName(
                general_names=[x509.DNSName(value=hostname)],
            ),
            critical=False,
        )
        .add_extension(
            extval=x509.ExtendedKeyUsage(
                usages=[ExtendedKeyUsageOID.SERVER_AUTH],
            ),
            critical=True,
        )
        .sign(private_key=signing, algorithm=hashes.SHA256())
    )
    certificate.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _ = certificate.write_bytes(
        data=issued.public_bytes(encoding=serialization.Encoding.PEM),
    )
    _ = key.write_bytes(
        data=private.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
    )
    certificate.chmod(mode=0o644)
    key.chmod(mode=0o600)
