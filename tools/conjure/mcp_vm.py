"""Run disposable MCP workers over prepared Conjure QEMU overlays."""

from __future__ import annotations

from dataclasses import dataclass
from json import dumps, loads
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mcp_shipyard.environments import (
    EnvironmentCommandResult,
    EnvironmentPolicyError,
    RuntimeCapabilities,
)
from mcp_shipyard.leases import fingerprint
from psutil import NoSuchProcess, Process, TimeoutExpired

from .bounded_output import capture
from .mcp_environments import validate_name
from .mcp_guest import Programs as GuestPrograms
from .mcp_guest import payload
from .mcp_guest_ops import GuestLayout, GuestOperations, stage_file
from .mcp_terminal import ProcessTerminal
from .mcp_vm_guest import Programs, remote_command
from .qemu_workers import (
    QemuStartup,
    find_worker,
    spawn_qemu_with_settings,
    ssh_argv,
    worker_dir,
    worker_root,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mcp_shipyard.broker import WheelArtifact
    from mcp_shipyard.environments import EnvironmentProfile
    from mcp_shipyard.models import JsonObject, JsonValue

    from .models import CommandResult


@dataclass(frozen=True, slots=True, kw_only=True)
class VmTemplate:
    """Select a prepared image with an operator-audited guest identity.

    Attributes:
        image: Immutable Conjure catalog identifier.
        platform: Guest OS family.
        python: Provisioned Python executable.
        workspace: Guest-private workspace path.
        startup_timeout_seconds: Optional bounded guest-emulation deadline.

    """

    image: str
    platform: str
    python: str = "python3"
    workspace: str = "/opt/mcp-workspace"
    startup_timeout_seconds: int | None = None


class VmEnvironment:
    """Own an overlay VM and execute under its selected guest identity."""

    def __init__(
        self,
        *,
        provider: VmEnvironmentProvider,
        name: str,
        profile: EnvironmentProfile,
        state: JsonObject,
    ) -> None:
        """Bind a verified VM to its immutable policy.

        Args:
            provider: Owner responsible for safe VM destruction.
            name: Persistent lease identifier.
            profile: Approved execution policy.
            state: Verified connection metadata.

        """
        self._provider: VmEnvironmentProvider = provider
        self._name: str = name
        self._profile: EnvironmentProfile = profile
        self._state: JsonObject = state
        self._template: VmTemplate = provider.template(profile=profile)
        self._terminals: list[ProcessTerminal] = []
        self._operations: GuestOperations = GuestOperations(
            execute=self.run,
            stage=self.stage,
            profile=profile,
            layout=GuestLayout(
                workspace=self._template.workspace,
                python=self._template.python,
                shell_archive=provider.shell_archive,
                pip_seed=provider.pip_seed,
            ),
        )

    def run(
        self,
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Execute exact argv with a guest and control-channel deadline.

        Args:
            argv: Guest command vector.
            timeout_seconds: Requested deadline, capped by policy.

        Returns:
            Guest exit status and bounded combined output.

        """
        deadline: float = min(
            timeout_seconds,
            self._profile.policy.timeout_seconds,
        )
        arguments: tuple[str, ...] = (
            self._template.python,
            "-c",
            Programs.run,
        )
        vector: list[JsonValue] = []
        vector.extend(argv)
        result: CommandResult = capture(
            argv=self.command(argv=arguments),
            timeout_seconds=deadline + 15,
            max_bytes=1024 * 1024,
            input_bytes=payload(
                value={
                    "argv": vector,
                    "workspace": self._template.workspace,
                    "timeout": deadline,
                },
            ).encode(),
        )
        return EnvironmentCommandResult(
            exit_code=result.return_code,
            stdout=result.stdout,
            stderr=result.stderr,
        )

    def command(
        self,
        *,
        argv: tuple[str, ...],
        terminal: bool = False,
    ) -> tuple[str, ...]:
        """Build SSH argv under the approved guest account only.

        Args:
            argv: Exact guest argv.
            terminal: Request the guest's native SSH PTY or ConPTY.

        Returns:
            Trusted host SSH control command.

        """
        selected: tuple[str, ...] = argv
        windows: bool = self._template.platform == "windows"
        if self._profile.policy.elevation and not windows:
            selected = ("sudo", "-n", "--", *argv)
        command: list[str] = ssh_argv(
            state=self._state,
            command=remote_command(argv=selected, windows=windows),
        )
        pty: tuple[str, ...] = ("-tt",) if terminal else ()
        return (
            command[0],
            *pty,
            "-o",
            "LogLevel=ERROR",
            *command[1:],
        )

    def stage(self, *, source: Path, destination: str) -> None:
        """Transfer bounded chunks through the isolated control channel.

        Args:
            source: Broker-approved regular file.
            destination: Broker-generated guest artifact path.

        Raises:
            EnvironmentPolicyError: When staging fails or escapes workspace.

        """
        if not destination.startswith(self._template.workspace + "/") or (
            ".." in Path(destination).parts or source.is_symlink()
        ):
            msg: str = "Invalid guest staging path"
            raise EnvironmentPolicyError(msg)
        if self._profile.policy.elevation and (
            self._template.platform != "windows"
        ):
            stage_file(
                execute=self.run,
                layout=GuestLayout(
                    workspace=self._template.workspace,
                    python=self._template.python,
                ),
                source=source,
                destination=destination,
            )
            return
        copied: CommandResult = capture(
            argv=(
                "scp",
                "-q",
                "-i",
                str(object=self._state["key"]),
                "-P",
                str(object=self._state["port"]),
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "UserKnownHostsFile=/dev/null",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=8",
                str(object=source.resolve()),
                f"{self._state['user']}@127.0.0.1:{destination}",
            ),
            timeout_seconds=60,
            max_bytes=65536,
        )
        require_prepared(result=copied)

    def install_shell(self) -> None:
        """Stage the independent District shell through the control plane."""
        self._operations.install_shell()

    def open_terminal(self) -> ProcessTerminal:
        """Open an owned guest PTY without granting guest egress.

        Returns:
            Bounded terminal control stream.

        Raises:
            EnvironmentPolicyError: When shell access was not granted.

        """
        if not self._profile.district_shell:
            msg: str = "Interactive shell access is not granted"
            raise EnvironmentPolicyError(msg)
        channel: ProcessTerminal = ProcessTerminal(
            argv=self.command(
                argv=(
                    self._template.python,
                    "-c",
                    Programs.windows_terminal
                    if self._template.platform == "windows"
                    else GuestPrograms.terminal,
                    self._template.workspace,
                ),
                terminal=self._template.platform == "windows",
            ),
        )
        self._terminals.append(channel)
        return channel

    def install_packages(
        self,
        *,
        wheels: tuple[Path, ...],
        system: bool,
    ) -> EnvironmentCommandResult:
        """Install approved artifacts through the common grant enforcement.

        Args:
            wheels: Broker-verified local wheels.
            system: Whether the explicit system grant applies.

        Returns:
            Actual offline pip outcome.

        """
        return self._operations.install_packages(wheels=wheels, system=system)

    def request_resource(
        self,
        *,
        port: int,
        method: str,
        path: str,
        body: bytes,
        content_type: str,
    ) -> JsonObject:
        """Relay bounded HTTP to guest loopback without host port publication.

        Args:
            port: Broker-approved port.
            method: HTTP method.
            path: Relative target.
            body: Request bytes.
            content_type: Request media type.

        Returns:
            Bounded service response.

        """
        return self._operations.request_resource(
            port=port,
            method=method,
            path=path,
            body=body,
            content_type=content_type,
        )

    def pause(self) -> None:
        """Suspend only the verified owned VM before its first tenant use.

        Raises:
            EnvironmentPolicyError: When the owned VM has already exited.

        """
        process: Process | None = self._provider.verified_process(
            state=self._state,
        )
        if process is None:
            msg: str = "Owned VM is unavailable for standby"
            raise EnvironmentPolicyError(msg)
        process.suspend()

    def resume(self) -> None:
        """Resume the verified owned VM without a cold guest boot.

        Raises:
            EnvironmentPolicyError: When the owned VM has already exited.

        """
        process: Process | None = self._provider.verified_process(
            state=self._state,
        )
        if process is None:
            msg: str = "Owned VM is unavailable for resume"
            raise EnvironmentPolicyError(msg)
        process.resume()

    def close(self) -> None:
        """Destroy the VM before reaping its terminal control channels."""
        self._provider.destroy(name=self._name)
        for channel in self._terminals:
            channel.close()
        self._terminals.clear()


class VmEnvironmentProvider:
    """Use fast overlays and verified process identity for prepared VMs."""

    def __init__(
        self,
        *,
        images: Path,
        templates: Mapping[str, VmTemplate],
        shell_archive: Path | None = None,
        pip_seed: WheelArtifact | None = None,
    ) -> None:
        """Freeze the image catalog; never accept a caller's VM path.

        Args:
            images: Provisioned Conjure image catalog.
            templates: Audited prepared Linux templates.
            shell_archive: Optional independent shell artifact.
            pip_seed: Integrity-pinned offline pip wheel for managed installs.

        """
        self._images: Path = images.resolve()
        self._templates: dict[str, VmTemplate] = dict(templates)
        self.shell_archive: Path | None = shell_archive
        self.pip_seed: WheelArtifact | None = pip_seed

    @property
    def capabilities(self) -> RuntimeCapabilities:
        """Advertise only enforceable guest privilege and egress contracts.

        Returns:
            Linux VM capabilities; unsupported templates fail before boot.

        """
        return RuntimeCapabilities(
            isolated=True,
            platforms=frozenset({"linux", "windows"}),
            network_modes=frozenset({"none", "internet"}),
            elevation_modes=frozenset({False, True}),
            package_modes=(
                frozenset({"disabled", "environment", "system"})
                if self.pip_seed is not None
                else frozenset({"disabled"})
            ),
            exposure_modes=frozenset({False, True}),
            supports_district_shell=self.shell_archive is not None,
        )

    def template(self, *, profile: EnvironmentProfile) -> VmTemplate:
        """Resolve only an approved and policy-compatible prepared template.

        Args:
            profile: Operator-approved execution profile.

        Returns:
            Audited VM template.

        Raises:
            EnvironmentPolicyError: When template metadata is unsupported.

        """
        self.capabilities.require(profile=profile)
        template: VmTemplate | None = self._templates.get(profile.template)
        if template is None or template.platform != profile.platform:
            msg: str = "VM template is unavailable or incompatible"
            raise EnvironmentPolicyError(msg)
        return template

    def create(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> VmEnvironment:
        """Boot a private overlay and deny known guest password escalation.

        Args:
            name: Host-generated worker name.
            profile: Operator-approved policy.

        Returns:
            Hardened, disposable VM environment.

        Raises:
            EnvironmentPolicyError: When preparation cannot enforce policy.
            BaseExceptionGroup: When startup and owned cleanup both fail.

        """
        validate_name(name=name)
        template: VmTemplate = self.template(profile=profile)
        state: JsonObject = spawn_qemu_with_settings(
            images=self._images,
            image=template.image,
            name=name,
            startup=QemuStartup(
                restricted_network=profile.policy.network == "none",
                timeout_seconds=template.startup_timeout_seconds,
            ),
        )
        process: Process = Process(pid=int(str(object=state["pid"])))
        state["created"] = process.create_time()
        state["policy"] = fingerprint(profile=profile)
        state["template"] = {
            "image": template.image,
            "platform": template.platform,
            "python": template.python,
            "workspace": template.workspace,
        }
        try:
            self._save(name=name, template=template, state=state)
            self._prepare(state=state, template=template)
            if not profile.policy.elevation:
                state["user"] = "mcpagent"
            self._save(name=name, template=template, state=state)
        except BaseException as primary:
            try:
                self._discard(name=name, state=state)
            except (
                OSError,
                EnvironmentPolicyError,
                TimeoutExpired,
            ) as cleanup:
                msg: str = "VM startup and cleanup both failed"
                raise BaseExceptionGroup(msg, [primary, cleanup]) from None
            raise
        return VmEnvironment(
            provider=self,
            name=name,
            profile=profile,
            state=state,
        )

    def attach(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> VmEnvironment:
        """Recover only an unchanged profile and matching live QEMU process.

        Args:
            name: Persisted worker identifier.
            profile: Unchanged operator configuration.

        Returns:
            Verified owning environment.

        Raises:
            EnvironmentPolicyError: When policy or process ownership differs.

        """
        template: VmTemplate = self.template(profile=profile)
        state: JsonObject | None = self._load(name=name)
        if (
            state is None
            or state.get("template")
            != {
                "image": template.image,
                "platform": template.platform,
                "python": template.python,
                "workspace": template.workspace,
            }
            or state.get("policy")
            != fingerprint(
                profile=profile,
            )
            or self.verified_process(state=state) is None
        ):
            msg: str = "Owned VM is unavailable or its policy changed"
            raise EnvironmentPolicyError(msg)
        return VmEnvironment(
            provider=self,
            name=name,
            profile=profile,
            state=state,
        )

    def destroy(self, *, name: str) -> None:
        """Terminate only the exact recorded process and delete owned overlays.

        Args:
            name: Persisted worker identifier.

        Raises:
            EnvironmentPolicyError: When cleanup encounters an unowned path.

        """
        state: JsonObject | None = self._load(name=name)
        if state is None:
            return
        self._discard(name=name, state=state)

    def _discard(self, *, name: str, state: JsonObject) -> None:
        """Clean exact ownership state even when its first save failed.

        Args:
            name: Host-generated worker identifier.
            state: Validated process and overlay ownership state.

        Raises:
            EnvironmentPolicyError: When runtime paths are no longer owned.

        """
        process: Process | None = self.verified_process(state=state)
        if process is not None:
            process.resume()
            process.terminate()
            try:
                _ = process.wait(timeout=5)
            except TimeoutExpired:
                process.kill()
                _ = process.wait(timeout=5)
        _, image_dir = find_worker(
            root=worker_root(destination=self._images),
            name=name,
        )
        if image_dir is None:
            msg: str = "Owned VM runtime directory is unavailable"
            raise EnvironmentPolicyError(msg)
        for path in owned_paths(
            directory=image_dir / "instances",
            name=name,
            state=state,
        ):
            path.unlink(missing_ok=True)

    @staticmethod
    def _prepare(*, state: JsonObject, template: VmTemplate) -> None:
        """Prepare a private SSH principal without guest Internet access.

        Args:
            state: Bootstrap connection metadata.
            template: Operator-selected guest layout.

        """
        public: CommandResult = capture(
            argv=("ssh-keygen", "-y", "-f", str(object=state["key"])),
            timeout_seconds=15,
            max_bytes=4096,
        )
        require_prepared(result=public)
        windows: bool = template.platform == "windows"
        argv: tuple[str, ...] = (
            template.python,
            "-c",
            Programs.bootstrap,
        )
        if not windows:
            argv = ("sudo", "-n", "--", *argv)
        prepared: CommandResult = capture(
            argv=tuple(
                ssh_argv(
                    state=state,
                    command=remote_command(argv=argv, windows=windows),
                ),
            ),
            timeout_seconds=120,
            max_bytes=65536,
            input_bytes=dumps(
                obj={
                    "program": Programs.windows_prepare
                    if windows
                    else Programs.prepare,
                    "argv": [
                        template.workspace,
                        public.stdout.strip()
                        if windows
                        else str(object=state["user"]),
                        *([] if windows else [public.stdout.strip()]),
                    ],
                },
            ).encode(),
        )
        require_prepared(result=prepared)

    @staticmethod
    def verified_process(*, state: JsonObject) -> Process | None:
        """Refuse PID reuse by checking birth time and exact overlay argument.

        Args:
            state: Private ownership record.

        Returns:
            Verified live process or None after confirmed process exit.

        Raises:
            EnvironmentPolicyError: When the PID belongs to another process.

        """
        try:
            process: Process = Process(pid=int(str(object=state["pid"])))
            if process.create_time() != state["created"] or not any(
                str(object=state["overlay"]) in argument
                for argument in process.cmdline()
            ):
                msg: str = "Refusing an unrelated VM process"
                raise EnvironmentPolicyError(msg)
        except NoSuchProcess:
            return None
        return process

    def _save(
        self,
        *,
        name: str,
        template: VmTemplate,
        state: JsonObject,
    ) -> None:
        """Persist private process identity beside the owned overlay.

        Args:
            name: Worker identifier.
            template: Selected immutable image.
            state: Process and connection metadata.

        """
        path: Path = (
            worker_dir(
                images=self._images,
                image=template.image,
                backend="qemu",
            )
            / "instances"
            / f"{name}.shipyard.json"
        )
        temporary: Path = path.with_suffix(suffix=".tmp")
        with temporary.open(mode="x", encoding="utf-8") as stream:
            temporary.chmod(mode=0o600)
            _ = stream.write(dumps(obj=state))
        _ = temporary.replace(target=path)

    def _load(self, *, name: str) -> JsonObject | None:
        """Locate ownership metadata without adopting a native Conjure worker.

        Args:
            name: Exact persistent identifier.

        Returns:
            Owned VM state or None when absent.

        Raises:
            EnvironmentPolicyError: When private metadata is malformed.

        """
        validate_name(name=name)
        _, image_dir = find_worker(
            root=worker_root(destination=self._images),
            name=name,
        )
        if image_dir is None:
            return None
        path: Path = image_dir / "instances" / f"{name}.shipyard.json"
        if not path.exists():
            return None
        if path.is_symlink() or path.stat().st_mode & 0o077:
            msg: str = "VM ownership metadata must be private"
            raise EnvironmentPolicyError(msg)
        state: JsonValue = cast(typ="JsonValue", val=loads(s=path.read_text()))
        if not isinstance(state, dict):
            msg = "Malformed VM ownership metadata"
            raise EnvironmentPolicyError(msg)
        return state


def require_prepared(*, result: CommandResult) -> None:
    """Reject a VM whose guest preparation failed.

    Args:
        result: Bounded guest account preparation result.

    Raises:
        EnvironmentPolicyError: When guest policy cannot be enforced.

    """
    if result.return_code:
        msg: str = "VM template cannot enforce guest account policy"
        raise EnvironmentPolicyError(msg)


def owned_paths(
    *,
    directory: Path,
    name: str,
    state: JsonObject,
) -> tuple[Path, ...]:
    """Validate every cleanup path before deleting any owned runtime file.

    Args:
        directory: Exact VM instance directory.
        name: Host-generated lease identifier.
        state: Private ownership record.

    Returns:
        Validated overlay, firmware and runtime metadata paths.

    Raises:
        EnvironmentPolicyError: When any path escapes its ownership boundary.

    """
    directory = directory.resolve()
    paths: list[Path] = [directory / f"{name}.json"]
    raw: JsonValue = state.get("overlays", [])
    if isinstance(raw, list):
        paths.extend(Path(item) for item in raw if isinstance(item, str))
    for key in ("firmware_vars", "log", "pidfile"):
        value: JsonValue = state.get(key)
        if isinstance(value, str) and value:
            paths.append(Path(value))
    paths.extend(
        (
            directory / f"{name}.shipyard.json",
            directory / f"{name}.shipyard.tmp",
        ),
    )
    for path in paths:
        if (
            path.parent.resolve() != directory
            or (
                not path.name.startswith(name + ".")
                and not path.name.startswith(name + "-")
            )
            or path.is_symlink()
        ):
            msg: str = "Refusing cleanup outside the owned VM directory"
            raise EnvironmentPolicyError(msg)
    return tuple(paths)
