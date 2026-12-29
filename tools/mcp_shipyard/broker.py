"""Expose owned environment operations independently of application tools."""

from __future__ import annotations

from base64 import b64decode
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, final

from .environments import EnvironmentPolicyError
from .features import ExtendedEnvironment
from .pipelines import PipelineTool
from .tools import ToolSpec

if TYPE_CHECKING:
    from _hashlib import HASH
    from collections.abc import Generator, Mapping

    from .environments import EnvironmentCommandResult, EnvironmentProfile
    from .features import TerminalChannel
    from .lease_store import Lease
    from .leases import EnvironmentLeases
    from .models import JsonObject, JsonValue
    from .pipelines import PipelineRequest
    from .tools import ToolRegistry


@final
class Constants:
    """Bound broker-controlled operation payloads.

    Attributes:
        arguments: Maximum guest argv entries.
        packages: Maximum wheel artifacts per install.
        encoded_body: Maximum encoded resource request bytes.

    """

    arguments: Final[int] = 256
    packages: Final[int] = 64
    encoded_body: Final[int] = 699052


@dataclass(frozen=True, slots=True, kw_only=True)
class WheelArtifact:
    """Bind a package catalog entry to approved local artifact bytes.

    Attributes:
        path: Operator-selected regular wheel file.
        digest: Expected SHA-256 from the operator's trusted manifest.

    """

    path: Path
    digest: str


class EnvironmentBroker:
    """Authorize ownership and optional grants before backend operations."""

    def __init__(
        self,
        *,
        leases: EnvironmentLeases,
        profiles: Mapping[str, EnvironmentProfile],
        wheels: Mapping[str, WheelArtifact] | None = None,
        resources: Mapping[str, frozenset[int]] | None = None,
    ) -> None:
        """Freeze catalogs that agents may select but cannot modify.

        Args:
            leases: Durable worker owner and lifecycle manager.
            profiles: Approved public profile names.
            wheels: Named integrity-pinned offline wheel artifacts.
            resources: Approved guest ports per profile name.

        """
        self._leases: EnvironmentLeases = leases
        self._profiles: dict[str, EnvironmentProfile] = dict(profiles)
        self._wheels: dict[str, WheelArtifact] = dict(wheels or {})
        self._resources: dict[str, frozenset[int]] = dict(resources or {})
        self._terminals: set[str] = set()

    @staticmethod
    def specifications() -> tuple[ToolSpec, ...]:
        """Describe reusable operations without constructing any application.

        Returns:
            Stable tool metadata and explicit operation scopes.

        """
        fields: dict[str, JsonObject] = {
            "profiles": {},
            "create": {
                "profile": {"type": "string"},
                "seconds": {"type": "number"},
            },
            "run": {
                "id": {"type": "string"},
                "argv": {"type": "array", "items": {"type": "string"}},
            },
            "install": {
                "id": {"type": "string"},
                "packages": {
                    "type": "array",
                    "items": {
                        "type": "string",
                    },
                },
                "system": {"type": "boolean"},
            },
            "resource": {
                "id": {"type": "string"},
                "port": {"type": "integer"},
                "method": {"type": "string"},
                "path": {"type": "string"},
                "body": {"type": "string"},
                "content_type": {"type": "string"},
            },
            "destroy": {"id": {"type": "string"}},
        }
        required: dict[str, tuple[str, ...]] = {
            "profiles": (),
            "create": ("profile",),
            "run": ("id", "argv"),
            "install": ("id", "packages"),
            "resource": ("id", "port", "method", "path"),
            "destroy": ("id",),
        }
        return tuple(
            ToolSpec(
                name=f"environment_{operation}",
                description=f"{operation.title()} an owned environment",
                scope=f"environment:{operation}",
                properties=properties,
                required=required[operation],
            )
            for operation, properties in fields.items()
        )

    def register(self, *, registry: ToolRegistry[str]) -> None:
        """Compose these pipelines into any application's authenticated host.

        Args:
            registry: Application registry with explicit scope authorization.

        """
        for specification in self.specifications():
            registry.register(
                spec=specification,
                handler=PipelineTool(
                    pipeline=specification.name.removeprefix("environment_"),
                    executor=self,
                ),
            )

    def prewarm(self, *, profile: str, seconds: float = 900) -> str:
        """Prepare one bounded standby from trusted operator configuration.

        This operation is deliberately absent from the agent tool catalog.

        Args:
            profile: Approved profile to prepare before a tenant arrives.
            seconds: Maximum idle standby lifetime.

        Returns:
            Standby worker identifier, without an access capability.

        """
        return self._leases.prewarm(profile=profile, seconds=seconds)

    def reap(self) -> tuple[str, ...]:
        """Destroy expired or incomplete workers during host maintenance.

        Returns:
            Identifiers whose backend destruction was confirmed.

        """
        return self._leases.reap()

    def close(self) -> None:
        """Destroy owned environments and close their durable registry."""
        self._leases.close()

    def execute(self, *, request: PipelineRequest[str]) -> JsonObject:
        """Dispatch a fixed operation using the transport-authenticated owner.

        Args:
            request: Authorized operation, owner and data-only payload.

        Returns:
            Structured operation outcome.

        Raises:
            EnvironmentPolicyError: When operation or arguments are invalid.

        """
        arguments: JsonObject = request.payload
        owner: str = request.principal
        operation: str = request.pipeline
        if operation == "profiles":
            return {
                "profiles": {
                    name: asdict(obj=profile)
                    for name, profile in self._profiles.items()
                },
            }
        if operation == "create":
            require_keys(arguments=arguments, allowed={"profile", "seconds"})
            seconds: JsonValue = arguments.get("seconds", 900)
            if isinstance(seconds, bool) or not isinstance(
                seconds,
                (int, float),
            ):
                msg: str = "Lease lifetime must be a bounded number"
                raise EnvironmentPolicyError(msg)
            lease: Lease = self._leases.create(
                owner=owner,
                profile=text(arguments=arguments, key="profile"),
                seconds=seconds,
            )
            return {
                "id": lease.id,
                "expires": lease.expires,
                "profile": lease.profile,
            }
        identifier: str = text(arguments=arguments, key="id")
        if operation == "destroy":
            require_keys(arguments=arguments, allowed={"id"})
            self._leases.destroy(owner=owner, identifier=identifier)
            return {"id": identifier, "state": "destroyed"}
        with self._leases.worker(owner=owner, identifier=identifier) as worker:
            if operation == "run":
                require_keys(arguments=arguments, allowed={"id", "argv"})
                vector: JsonValue = arguments.get("argv")
                if (
                    not isinstance(vector, list)
                    or not vector
                    or (
                        len(vector) > Constants.arguments
                        or any(
                            not isinstance(arg, str) or "\x00" in arg
                            for arg in vector
                        )
                    )
                ):
                    msg = "Expected a bounded argv list without NUL bytes"
                    raise EnvironmentPolicyError(msg)
                argv: tuple[str, ...] = tuple(
                    arg for arg in vector if isinstance(arg, str)
                )
                result: EnvironmentCommandResult = worker.run(
                    argv=argv,
                    timeout_seconds=self._leases.timeout(
                        owner=owner,
                        identifier=identifier,
                    ),
                )
                return {
                    "exit_code": result.exit_code,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }
            if not isinstance(worker, ExtendedEnvironment):
                msg = "This backend does not support optional guest operations"
                raise EnvironmentPolicyError(msg)
            lease = self._leases.get(owner=owner, identifier=identifier)
            profile: EnvironmentProfile = self._leases.profile(lease=lease)
            if operation == "install":
                return self._install(
                    worker=worker,
                    arguments=arguments,
                    profile=profile,
                )
            if operation == "resource":
                return self._resource(
                    worker=worker,
                    arguments=arguments,
                    profile_name=lease.profile,
                    profile=profile,
                )
        msg = "Unknown environment operation"
        raise EnvironmentPolicyError(msg)

    @contextmanager
    def terminal(
        self,
        *,
        owner: str,
        identifier: str,
    ) -> Generator[TerminalChannel]:
        """Own an interactive stream and destroy its lease on disconnect.

        Args:
            owner: Transport-authenticated lease owner.
            identifier: Persistent worker identifier.

        Yields:
            Bounded guest terminal; callers must enforce the lease deadline.

        Raises:
            EnvironmentPolicyError: When interactive access is unavailable.

        """
        with self._leases.worker(owner=owner, identifier=identifier) as worker:
            lease: Lease = self._leases.get(owner=owner, identifier=identifier)
            if not self._leases.profile(lease=lease).district_shell:
                msg: str = "Interactive shell access is not granted"
                raise EnvironmentPolicyError(msg)
            if identifier in self._terminals:
                msg = "An interactive terminal already owns this lease"
                raise EnvironmentPolicyError(msg)
            if not isinstance(worker, ExtendedEnvironment):
                msg = "This backend does not support interactive shells"
                raise EnvironmentPolicyError(msg)
            channel: TerminalChannel = worker.open_terminal()
            self._terminals.add(identifier)
        try:
            yield channel
        finally:
            try:
                self._leases.destroy(owner=owner, identifier=identifier)
            finally:
                try:
                    channel.close()
                finally:
                    self._terminals.discard(identifier)

    def _install(
        self,
        *,
        worker: ExtendedEnvironment,
        arguments: JsonObject,
        profile: EnvironmentProfile,
    ) -> JsonObject:
        """Snapshot and verify named wheels before exposing them to a guest.

        Args:
            worker: Owned backend under its approved policy.
            arguments: Named packages and explicit installation scope.
            profile: Immutable policy whose package grant is enforced here.

        Returns:
            Actual bounded installer outcome.

        Raises:
            EnvironmentPolicyError: When the package catalog is bypassed.

        """
        require_keys(arguments=arguments, allowed={"id", "packages", "system"})
        names: JsonValue = arguments.get("packages")
        system: JsonValue = arguments.get("system", False)
        if profile.policy.packages == "disabled" or (
            system is True
            and (
                profile.policy.packages != "system"
                or not profile.policy.elevation
            )
        ):
            msg: str = "Package installation scope is not granted"
            raise EnvironmentPolicyError(msg)
        if (
            type(system) is not bool
            or not isinstance(names, list)
            or (
                not 0 < len(names) <= Constants.packages
                or any(
                    not isinstance(name, str) or name not in self._wheels
                    for name in names
                )
            )
        ):
            msg = "Expected approved package names and a boolean scope"
            raise EnvironmentPolicyError(msg)
        with TemporaryDirectory(prefix="shipyard-wheels-") as directory:
            paths: list[Path] = []
            for name in names:
                if isinstance(name, str):
                    artifact: WheelArtifact = self._wheels[name]
                    target: Path = Path(directory) / artifact.path.name
                    snapshot(artifact=artifact, destination=target)
                    paths.append(target)
            result: EnvironmentCommandResult = worker.install_packages(
                wheels=tuple(paths),
                system=system,
            )
            return {
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }

    def _resource(
        self,
        *,
        worker: ExtendedEnvironment,
        arguments: JsonObject,
        profile_name: str,
        profile: EnvironmentProfile,
    ) -> JsonObject:
        """Require an operator-registered loopback port before relaying.

        Args:
            worker: Owned backend.
            arguments: Bounded HTTP request data.
            profile_name: Immutable selected profile name.
            profile: Approved resource exposure grant.

        Returns:
            Bounded loopback service response.

        Raises:
            EnvironmentPolicyError: When the service is not approved.

        """
        if not profile.policy.expose_resources:
            msg: str = "Resource exposure is not granted for this profile"
            raise EnvironmentPolicyError(msg)
        require_keys(
            arguments=arguments,
            allowed={
                "id",
                "port",
                "method",
                "path",
                "body",
                "content_type",
            },
        )
        port: JsonValue = arguments.get("port")
        if (
            isinstance(port, bool)
            or not isinstance(port, int)
            or (port not in self._resources.get(profile_name, frozenset()))
        ):
            msg = "Guest resource port is not registered for this profile"
            raise EnvironmentPolicyError(msg)
        body: str = text(arguments=arguments, key="body", default="")
        if len(body) > Constants.encoded_body:
            msg = "Resource request exceeds its byte limit"
            raise EnvironmentPolicyError(msg)
        return worker.request_resource(
            port=port,
            method=text(arguments=arguments, key="method"),
            path=text(arguments=arguments, key="path"),
            body=b64decode(s=body, validate=True),
            content_type=text(
                arguments=arguments,
                key="content_type",
                default="application/octet-stream",
            ),
        )


def text(
    *,
    arguments: JsonObject,
    key: str,
    default: str | None = None,
) -> str:
    """Read a bounded string without coercing structured input.

    Args:
        arguments: Request arguments.
        key: Expected field.
        default: Optional absent-field default.

    Returns:
        Validated string value.

    Raises:
        EnvironmentPolicyError: When the value is not a bounded string.

    """
    value: JsonValue = arguments.get(key, default)
    if not isinstance(value, str) or len(value) > 1024 * 1024:
        msg: str = "Expected a bounded string argument"
        raise EnvironmentPolicyError(msg)
    return value


def require_keys(*, arguments: JsonObject, allowed: set[str]) -> None:
    """Reject unrecognized fields, including attempted policy overrides.

    Args:
        arguments: Agent-supplied payload.
        allowed: Explicit operation schema.

    Raises:
        EnvironmentPolicyError: When arguments contain unknown keys.

    """
    if arguments.keys() - allowed:
        msg: str = "Unknown environment arguments; policy overrides are denied"
        raise EnvironmentPolicyError(msg)


def snapshot(*, artifact: WheelArtifact, destination: Path) -> None:
    """Copy and hash at most 64 MiB into a private broker-owned snapshot.

    Args:
        artifact: Trusted catalog path and expected digest.
        destination: Broker-private temporary path.

    Raises:
        EnvironmentPolicyError: When artifact size, type or integrity fails.

    """
    if artifact.path.is_symlink() or not artifact.path.is_file():
        msg: str = "Approved package artifact is unavailable"
        raise EnvironmentPolicyError(msg)
    digest: HASH = sha256()
    count: int = 0
    with (
        artifact.path.open(mode="rb") as source,
        destination.open(
            mode="xb",
        ) as target,
    ):
        destination.chmod(mode=0o600)
        while chunk := source.read(65536):
            count += len(chunk)
            if count > 64 * 1024 * 1024:
                msg = "Approved package artifact exceeds its byte limit"
                raise EnvironmentPolicyError(msg)
            digest.update(chunk)
            _ = target.write(chunk)
    if digest.hexdigest() != artifact.digest:
        msg = "Approved package artifact integrity check failed"
        raise EnvironmentPolicyError(msg)
