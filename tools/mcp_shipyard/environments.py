"""Define one fail-closed disposable-environment workflow for every backend.

Profiles and providers are registered by the operator, never constructed from
agent-supplied capability claims. A provider must implement every requested
grant and denial. Merely running a command on a host is not sandboxing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from secrets import token_hex
from typing import TYPE_CHECKING, Final, Literal, Protocol, final

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .models import JsonObject, JsonValue
    from .pipelines import PipelineRequest
type NetworkMode = Literal["none", "internet", "allowlist"]
type PackageMode = Literal["disabled", "environment", "system"]


@final
class Constants:
    """Bound agent-controlled command vectors.

    Attributes:
        max_arguments: Maximum command argument count.

    """

    max_arguments: Final[int] = 256


class EnvironmentPolicyError(ValueError):
    """Reject an unenforceable policy before starting any worker."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourcePolicy:
    """Express grants and denials independently of host and guest OS.

    Package policy applies to the broker's managed installation operation.
    It does not claim that arbitrary writable code cannot import local files.

    Attributes:
        network: Egress mode enforced outside agent control.
        allowed_hosts: Egress destinations when an allow-list is selected.
        elevation: Whether guest elevation may be offered, never host sudo.
        packages: Managed package installation scope.
        expose_resources: Whether authenticated resources may be published.
        timeout_seconds: Maximum pipeline command lifetime.

    """

    network: NetworkMode = "none"
    allowed_hosts: tuple[str, ...] = ()
    elevation: bool = False
    packages: PackageMode = "disabled"
    expose_resources: bool = False
    timeout_seconds: float = 300.0

    def __post_init__(self) -> None:
        """Reject ambiguous and unbounded security requests.

        Raises:
            EnvironmentPolicyError: When policy dimensions are inconsistent.

        """
        if (
            type(self.elevation) is not bool
            or type(self.expose_resources) is not bool
            or isinstance(self.timeout_seconds, bool)
            or self.network not in ("none", "internet", "allowlist")
            or self.packages not in ("disabled", "environment", "system")
            or not isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
            or bool(self.allowed_hosts) != (self.network == "allowlist")
            or any(not host or "\x00" in host for host in self.allowed_hosts)
        ):
            msg: str = "Invalid disposable environment policy"
            raise EnvironmentPolicyError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeCapabilities:
    """Declare policy combinations a trusted provider can enforce.

    These declarations belong to audited provider implementations, not to
    clients or unverified image metadata. Denying a capability is itself a
    capability: a VM with default administrator credentials cannot claim
    ``elevation_modes={False}``.

    Attributes:
        isolated: Whether this is a real disposable isolation boundary.
        platforms: Supported guest OS identifiers.
        network_modes: Egress modes this provider enforces.
        elevation_modes: Guest privilege modes this provider enforces.
        package_modes: Managed package installation modes.
        exposure_modes: Whether resources may be published.
        supports_district_shell: Whether a scoped shell can be installed.

    """

    isolated: bool
    platforms: frozenset[str]
    network_modes: frozenset[NetworkMode]
    elevation_modes: frozenset[bool]
    package_modes: frozenset[PackageMode]
    exposure_modes: frozenset[bool]
    supports_district_shell: bool = False

    def require(self, *, profile: EnvironmentProfile) -> None:
        """Refuse unsupported grants and denials before worker creation.

        Args:
            profile: Operator-approved environment configuration.

        Raises:
            EnvironmentPolicyError: When any requested dimension is missing.

        """
        policy: ResourcePolicy = profile.policy
        if not (
            self.isolated
            and profile.platform in self.platforms
            and policy.network in self.network_modes
            and policy.elevation in self.elevation_modes
            and policy.packages in self.package_modes
            and policy.expose_resources in self.exposure_modes
            and (not profile.district_shell or self.supports_district_shell)
        ):
            msg: str = "Provider cannot enforce the complete requested policy"
            raise EnvironmentPolicyError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentProfile:
    """Select one operator-approved template and security policy.

    Attributes:
        provider: Registered driver identifier.
        template: Immutable prepared image or snapshot identifier.
        platform: Guest OS identifier understood by the driver.
        policy: Explicit resource policy.
        district_shell: Whether to install an environment-scoped shell.

    """

    provider: str
    template: str
    platform: str
    policy: ResourcePolicy = field(default_factory=ResourcePolicy)
    district_shell: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentCommandResult:
    """Return a command result without prescribing a transport.

    Attributes:
        exit_code: Actual guest command exit status.
        stdout: Bounded command output.
        stderr: Bounded diagnostic output.

    """

    exit_code: int
    stdout: str
    stderr: str


class DisposableEnvironment(Protocol):
    """Own one disposable worker and its full cleanup lifecycle."""

    def run(
        self,
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Execute argv without implicit shell interpolation.

        Args:
            argv: Guest command vector.
            timeout_seconds: Command deadline enforced by the provider.

        Returns:
            Real command status and bounded output.

        """
        ...

    def install_shell(self) -> None:
        """Install the approved shell using scoped bootstrap credentials."""
        ...

    def close(self) -> None:
        """Destroy only this disposable worker and its owned scratch data.

        Providers must make this idempotent and preserve immutable templates.
        """
        ...


class EnvironmentProvider(Protocol):
    """Provide OS-specific isolation behind the same lifecycle contract."""

    @property
    def capabilities(self) -> RuntimeCapabilities:
        """Describe policy combinations this driver actually enforces.

        Returns:
            Trusted runtime capabilities.

        """
        ...

    def create(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> DisposableEnvironment:
        """Create a disposable clone, cleaning up partial failures itself.

        Args:
            name: Unique name generated by the host, never supplied by agents.
            profile: Validated operator-approved template and policy.

        Returns:
            Started worker whose lifecycle belongs to the caller.

        """
        ...


class EnvironmentPipeline[Identity]:
    """Use one workflow for Docker and every registered VM guest OS."""

    def __init__(
        self,
        *,
        profiles: Mapping[str, EnvironmentProfile],
        providers: Mapping[str, EnvironmentProvider],
    ) -> None:
        """Freeze the operator's approved environment catalog.

        Args:
            profiles: Agent-selectable names mapped to approved policies.
            providers: Trusted implementations, such as Conjure adapters.

        """
        self._profiles: dict[str, EnvironmentProfile] = dict(profiles)
        self._providers: dict[str, EnvironmentProvider] = dict(providers)

    def execute(self, *, request: PipelineRequest[Identity]) -> JsonObject:
        """Validate, clone, optionally install a shell, execute, and destroy.

        Args:
            request: Authorized tool payload with ``profile`` and ``argv``.
                Client-supplied policy overrides are rejected.

        Returns:
            Command outcome after required cleanup has completed.

        Raises:
            EnvironmentPolicyError: When the request or policy is unsafe.
            BaseExceptionGroup: When both execution and cleanup fail.

        """
        name: JsonValue = request.payload.get("profile")
        raw: JsonValue = request.payload.get("argv")
        if (
            not isinstance(name, str)
            or name not in self._profiles
            or not isinstance(raw, list)
            or not raw
            or len(raw) > Constants.max_arguments
            or any(not isinstance(arg, str) or "\x00" in arg for arg in raw)
            or set(request.payload) - {"profile", "argv"}
        ):
            msg: str = "Expected an approved profile and a safe argv vector"
            raise EnvironmentPolicyError(msg)
        argv: tuple[str, ...] = tuple(
            arg for arg in raw if isinstance(arg, str)
        )
        profile: EnvironmentProfile = self._profiles[name]
        provider: EnvironmentProvider | None = self._providers.get(
            profile.provider,
        )
        if provider is None:
            msg = "Environment provider is not registered"
            raise EnvironmentPolicyError(msg)
        provider.capabilities.require(profile=profile)
        environment: DisposableEnvironment = provider.create(
            name=f"mcp-{token_hex(nbytes=12)}",
            profile=profile,
        )
        result: EnvironmentCommandResult
        try:
            if profile.district_shell:
                environment.install_shell()
            result = environment.run(
                argv=argv,
                timeout_seconds=profile.policy.timeout_seconds,
            )
        except BaseException as primary:
            try:
                environment.close()
            except (OSError, RuntimeError, ValueError) as cleanup:
                msg = "Environment execution and cleanup failed"
                raise BaseExceptionGroup(
                    msg,
                    [primary, cleanup],
                ) from None
            raise
        environment.close()
        return {
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "provider": profile.provider,
            "platform": profile.platform,
        }
