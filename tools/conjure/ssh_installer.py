"""Provision OpenSSH through any existing Conjure execution channel."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from re import fullmatch
from tempfile import TemporaryDirectory
from threading import Event, Thread
from typing import TYPE_CHECKING, Final, Protocol, Self, final
from urllib.parse import urlparse

from tools.charter import Charter, open_charter, shorten_url
from tools.conjure.http_control import ControlHandler

if TYPE_CHECKING:
    from socketserver import BaseServer
    from types import TracebackType

    from tools.conjure.models import CommandResult


@final
class Constants:
    """Group module-level constants.

    Attributes:
        max_port: Grouped module constant.

    """

    max_port: Final[int] = 65535


class SshTarget(StrEnum):
    """Operating systems supported by the SSH provisioner.

    Attributes:
        LINUX: Linux hosts and containers.
        MACOS: macOS guests using Remote Login.
        WINDOWS: Windows guests using the OpenSSH Server capability.

    """

    LINUX = "linux"
    MACOS = "macos"
    WINDOWS = "windows"


class BootstrapRunner(Protocol):
    """Execution channel available before SSH has been configured.

    Implementations include local, Docker, UTM guest-agent, and QEMU
    guest-agent runners. QMP itself is a machine monitor and does not execute
    guest programs; a QEMU guest-agent runner can satisfy this same protocol.
    """

    def run(
        self,
        *,
        command: tuple[str, ...],
        check: bool = False,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Execute a command through the bootstrap channel.

        Args:
            command: Argv tuple executed without a shell.
            check: Raise when the command exits with a non-zero status.
            timeout_seconds: Optional execution deadline in seconds.

        Returns:
            Captured exit status and output streams.

        """
        ...

    def upload(
        self,
        *,
        source: Path,
        destination: str,
        recursive: bool | None = None,
    ) -> None:
        """Upload a provisioning script through the bootstrap channel.

        Args:
            source: Local file sent to the guest.
            destination: Remote path that receives the file.
            recursive: Upload directories recursively when supported.

        """
        ...


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class SshInstallRequest:
    """Describe one idempotent OpenSSH installation.

    Attributes:
        target: Guest or host operating system.
        username: Existing account authorized for SSH; current user when unset.
        public_key: Complete OpenSSH public key line.
        host: Address clients use after provisioning.
        port: TCP port exposed by the host, VM, or container.
        container: Use a daemon strategy that does not require an init system.
        elevated: Commands already execute with administrator/root privileges.

    """

    target: SshTarget
    public_key: str
    host: str
    username: str | None = None
    port: int = 22
    container: bool = False
    elevated: bool = False

    def __post_init__(self) -> None:
        """Validate values interpolated into privileged scripts.

        Raises:
            ValueError: When a value is unsafe or out of range.

        """
        if (
            self.username is not None
            and fullmatch(pattern="[A-Za-z0-9._-]+", string=self.username)
            is None
        ):
            msg: str = "SSH username contains unsupported characters."
            raise ValueError(msg)
        if not self.host.strip():
            msg = "SSH host must not be empty."
            raise ValueError(msg)
        if not 1 <= self.port <= Constants.max_port:
            msg = "SSH port must be between 1 and 65535."
            raise ValueError(msg)
        key: str = self.public_key.strip()
        if "\n" in key or not key.startswith(("ssh-", "ecdsa-", "sk-")):
            msg = "SSH public key must be one OpenSSH public-key line."
            raise ValueError(msg)
        if self.target is not SshTarget.LINUX and self.container:
            msg = "Container SSH provisioning currently requires Linux."
            raise ValueError(msg)


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class SshInstallResult:
    """Describe the SSH endpoint produced by provisioning.

    Attributes:
        target: Operating system that was provisioned.
        username: Account authorized for SSH access.
        host: Address clients use after provisioning.
        port: TCP port exposed by the host, VM, or container.
        output: Installer output captured during provisioning.

    """

    target: SshTarget
    username: str | None
    host: str
    port: int
    output: str


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class SshBootstrapInstruction:
    """Describe a Brew-style manual bootstrap fallback.

    Attributes:
        url: URL serving the generated installer script.
        command: Copy-paste command that verifies and runs the script.
        sha256: Lowercase hex digest of the served script.
        prompt: User-facing instruction shown above the command.

    """

    url: str
    command: str
    sha256: str
    prompt: str


@final
class _BootstrapHttpServer(ThreadingHTTPServer):
    """HTTP server carrying target readiness state.

    Attributes:
        ready: Set when the target posts its readiness report.
        payload: Readiness report body posted by the target.
        script: Generated installer script served to the target.
        script_path: URL path the installer script is served from.

    """

    ready: Event
    payload: bytes
    script: bytes
    script_path: str


class _BootstrapHandler(ControlHandler):
    """Serve the installer and accept its readiness callback.

    Attributes:
        maximum_payload: Largest accepted readiness report in bytes.

    """

    maximum_payload: Final[int] = 16384

    def _get(self) -> None:
        """Serve the generated installer script."""
        server: BaseServer = self.server
        if (
            not isinstance(server, _BootstrapHttpServer)
            or urlparse(url=self.path).path != server.script_path
        ):
            self.send_error(code=HTTPStatus.NOT_FOUND)
            return
        self._send(body=server.script, content_type="text/plain")

    def _put(self) -> None:
        """Reject unsupported result uploads."""
        self.send_error(code=HTTPStatus.NOT_FOUND)

    def _post(self) -> None:
        """Accept one bounded readiness report."""
        server: BaseServer = self.server
        if urlparse(url=self.path).path != "/ready" or not isinstance(
            server,
            _BootstrapHttpServer,
        ):
            self.send_error(code=HTTPStatus.NOT_FOUND)
            return
        try:
            server.payload = self._body(maximum=self.maximum_payload)
        except ValueError:
            self.send_error(code=HTTPStatus.BAD_REQUEST)
            return
        server.ready.set()
        self._send(body=b"ready\n", content_type="text/plain")


@final
class SshBootstrapServer:
    """Serve one generated SSH installer for manual copy and paste."""

    _request: SshInstallRequest
    _bind_host: str
    _advertised_host: str
    _port: int
    _server: _BootstrapHttpServer | None
    _thread: Thread | None
    _instruction: SshBootstrapInstruction | None
    _charter_backend: str | None
    _short_alias: str | None
    _charter: Charter | None

    def __init__(
        self,
        *,
        request: SshInstallRequest,
        bind_host: str = "127.0.0.1",
        port: int = 0,
        charter_backend: str | None = None,
        short_alias: str | None = None,
    ) -> None:
        """Initialize a stopped local or publicly chartered HTTP server.

        Args:
            request: Installation request the served script satisfies.
            bind_host: Interface the local HTTP server binds to.
            port: TCP port to bind; ``0`` selects an ephemeral port.
            charter_backend: Optional backend exposing a public URL.
            short_alias: Optional alias requested from the URL shortener.

        """
        self._request = request
        self._bind_host = bind_host
        self._advertised_host = bind_host
        self._port = port
        self._server = None
        self._thread = None
        self._instruction = None
        self._charter_backend = charter_backend
        self._short_alias = short_alias
        self._charter = None

    @property
    def instruction(self) -> SshBootstrapInstruction:
        """Return the active endpoint and copy-paste command.

        Returns:
            Instruction describing the served installer.

        Raises:
            RuntimeError: When the server has not been started.

        """
        if self._instruction is None:
            msg: str = "SSH bootstrap server has not been started."
            raise RuntimeError(msg)
        return self._instruction

    def start(self) -> SshBootstrapInstruction:
        """Start serving the generated installer in a background thread.

        Returns:
            Instruction describing the served installer.

        """
        if self._server is not None:
            return self.instruction
        suffix: str = (
            ".ps1" if self._request.target is SshTarget.WINDOWS else ".sh"
        )
        name: str = f"install-ssh{suffix}"
        server: _BootstrapHttpServer = _BootstrapHttpServer(
            (self._bind_host, self._port),
            _BootstrapHandler,
        )
        server.ready = Event()
        server.payload = b""
        server.script = b""
        server.script_path = f"/{name}"
        thread: Thread = Thread(
            target=server.serve_forever,
            name="conjure-ssh-bootstrap",
            daemon=True,
        )
        thread.start()
        port: int = server.server_port
        local_url: str = f"http://{self._advertised_host}:{port}/{name}"
        charter: Charter | None = None
        url: str = local_url
        if self._charter_backend is not None:
            try:
                charter = open_charter(
                    port=port,
                    backend=self._charter_backend,
                )
                charter = self._require_charter(charter=charter)
                public_url: str = f"{charter.public_url}/{name}"
                url = shorten_url(url=public_url, alias=self._short_alias)
            except BaseException:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5.0)
                if charter is not None:
                    charter.close()
                raise
        origin: str = (
            charter.public_url
            if charter is not None
            else f"http://{self._advertised_host}:{port}"
        )
        payload: bytes = SshInstaller.script(
            request=self._request,
            ready_url=f"{origin}/ready",
        ).encode(encoding="utf-8")
        server.script = payload
        digest: str = sha256(data=payload).hexdigest()
        command: str = self._command(
            target=self._request.target,
            url=url,
            digest=digest,
        )
        instruction: SshBootstrapInstruction = SshBootstrapInstruction(
            url=url,
            command=command,
            sha256=digest,
            prompt=(
                "Open a terminal on the target, copy and paste this "
                "line, then press Enter:"
            ),
        )
        self._server = server
        self._thread = thread
        self._instruction = instruction
        self._charter = charter
        return instruction

    def wait_until_ready(self, *, timeout_seconds: float) -> str:
        """Wait for the target callback and return its readiness report.

        Args:
            timeout_seconds: Maximum time to wait for the callback.

        Returns:
            Decoded readiness report posted by the target.

        Raises:
            RuntimeError: When the server has not been started.
            TimeoutError: When the callback does not arrive in time.

        """
        server: _BootstrapHttpServer | None = self._server
        if server is None:
            msg: str = "SSH bootstrap server has not been started."
            raise RuntimeError(msg)
        if not server.ready.wait(timeout=timeout_seconds):
            msg = "SSH bootstrap readiness callback timed out."
            raise TimeoutError(msg)
        return server.payload.decode(encoding="utf-8", errors="replace")

    def close(self) -> None:
        """Stop the HTTP endpoint and discard its generated script."""
        server: _BootstrapHttpServer | None = self._server
        thread: Thread | None = self._thread
        charter: Charter | None = self._charter
        self._server = None
        self._thread = None
        self._instruction = None
        self._charter = None
        if charter is not None:
            charter.close()
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5.0)

    def __enter__(self) -> Self:
        """Start and return this server.

        Returns:
            This server after it starts serving.

        """
        _ = self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Stop serving regardless of the surrounding outcome.

        Args:
            exc_type: Exception type raised in the body, if any.
            exc_value: Exception instance raised in the body, if any.
            traceback: Traceback for the raised exception, if any.

        """
        del exc_type, exc_value, traceback
        self.close()

    @staticmethod
    def _require_charter(*, charter: Charter | None) -> Charter:
        """Reject a direct backend where a public URL was requested.

        Args:
            charter: Charter opened for the local server, if any.

        Returns:
            The opened charter.

        Raises:
            RuntimeError: When no charter could be opened.

        """
        if charter is None:
            msg: str = "Public SSH bootstrap requires a charter."
            raise RuntimeError(msg)
        return charter

    @staticmethod
    def _command(*, target: SshTarget, url: str, digest: str) -> str:
        """Build one download, digest verification, and execution command.

        Args:
            target: Operating system the command will run on.
            url: URL the command downloads the script from.
            digest: Expected lowercase SHA-256 hex digest of the script.

        Returns:
            Single-line command suitable for copy and paste.

        """
        if target is SshTarget.WINDOWS:
            return SshInstaller.render_template(
                name="provisioning/ssh/bootstrap/windows-command.ps1.tmpl",
                values={"URL": url, "DIGEST": digest.upper()},
            ).rstrip()
        return SshInstaller.render_template(
            name="provisioning/ssh/bootstrap/posix-command.sh.tmpl",
            values={"URL": url},
        ).rstrip()


@final
class SshInstaller:
    """Install OpenSSH without depending on SSH for initial access.

    Attributes:
        timeout_seconds: Execution deadline for remote provisioning commands.

    """

    timeout_seconds: float = 900.0

    @classmethod
    def install(
        cls,
        *,
        runner: BootstrapRunner,
        request: SshInstallRequest,
    ) -> SshInstallResult:
        """Upload and execute the platform-specific provisioning script.

        Args:
            runner: Bootstrap channel used for upload and execution.
            request: Installation request describing the endpoint.

        Returns:
            Endpoint description with captured installer output.

        """
        suffix: str = ".ps1" if request.target is SshTarget.WINDOWS else ".sh"
        remote: str = (
            f"C:\\Windows\\Temp\\conjure-install-ssh{suffix}"
            if request.target is SshTarget.WINDOWS
            else f"conjure-install-ssh{suffix}"
        )
        with TemporaryDirectory(prefix="conjure-ssh-") as raw:
            source: Path = Path(raw) / f"install{suffix}"
            source.write_text(
                data=cls.script(request=request),
                encoding="utf-8",
            )
            runner.upload(source=source, destination=remote)
        command: tuple[str, ...] = (
            (
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                remote,
            )
            if request.target is SshTarget.WINDOWS
            else ("sh", f"./{remote}")
        )
        result: CommandResult = runner.run(
            command=command,
            check=True,
            timeout_seconds=cls.timeout_seconds,
        )
        return SshInstallResult(
            target=request.target,
            username=request.username,
            host=request.host,
            port=request.port,
            output=result.stdout,
        )

    @classmethod
    def script(
        cls,
        *,
        request: SshInstallRequest,
        ready_url: str | None = None,
    ) -> str:
        """Return the deterministic provisioning script for a request.

        Args:
            request: Installation request to render as a script.
            ready_url: Optional callback receiving the readiness report.

        Returns:
            Complete installer script text for the target platform.

        """
        if request.target is SshTarget.WINDOWS:
            return cls._windows(request=request)
        if request.target is SshTarget.MACOS:
            return cls._macos(request=request)
        return cls._linux(request=request, ready_url=ready_url)

    @staticmethod
    def fallback(
        *,
        request: SshInstallRequest,
        backend: str = "runlocal",
        alias: str | None = None,
    ) -> SshBootstrapServer:
        """Start a public, shortened manual bootstrap fallback.

        Args:
            request: Installation request the served script satisfies.
            backend: Charter backend exposing the public URL.
            alias: Optional alias requested from the URL shortener.

        Returns:
            Running bootstrap server ready for copy and paste.

        """
        server: SshBootstrapServer = SshBootstrapServer(
            request=request,
            bind_host="127.0.0.1",
            charter_backend=backend,
            short_alias=alias,
        )
        _ = server.start()
        return server

    @staticmethod
    def render_template(*, name: str, values: dict[str, str]) -> str:
        """Render a checked installer template from the package directory.

        Args:
            name: Template filename inside ``tools/conjure/templates``.
            values: ``@@TOKEN@@`` replacements applied to the template.

        Returns:
            Template text with every marker replaced.

        Raises:
            ValueError: When an ``@@`` marker remains unresolved.

        """
        rendered: str = (Path(__file__).parent / "templates" / name).read_text(
            encoding="utf-8",
        )
        for key, value in values.items():
            rendered = rendered.replace(f"@@{key}@@", value)
        if "@@" in rendered:
            msg: str = f"Unresolved marker in Conjure template: {name}"
            raise ValueError(msg)
        return rendered

    @classmethod
    def _linux(
        cls,
        *,
        request: SshInstallRequest,
        ready_url: str | None,
    ) -> str:
        """Build an idempotent Linux host/container installer.

        Args:
            request: Installation request to render.
            ready_url: Optional callback receiving the readiness report.

        Returns:
            POSIX shell script that installs and starts OpenSSH.

        """
        key: str = cls._quoted(value=request.public_key.strip())
        user: str = cls._quoted(value=request.username or "")
        prefix: str = "" if request.elevated else "sudo "
        callback: str = (
            cls.render_template(
                name="provisioning/ssh/linux/ready.sh.tmpl",
                values={
                    "PORT": str(object=request.port),
                    "READY_URL": cls._quoted(value=ready_url),
                },
            )
            if ready_url is not None
            else ""
        )
        service: str = cls.render_template(
            name=(
                "provisioning/ssh/linux/service-container.sh.tmpl"
                if request.container
                else "provisioning/ssh/linux/service-host.sh.tmpl"
            ),
            values={"PORT": str(object=request.port), "PREFIX": prefix},
        )
        return cls.render_template(
            name="provisioning/ssh/linux/install.sh.tmpl",
            values={
                "CALLBACK": callback,
                "KEY": key,
                "PORT": str(object=request.port),
                "PREFIX": prefix,
                "SERVICE": service,
                "USER": user,
            },
        )

    @classmethod
    def _macos(cls, *, request: SshInstallRequest) -> str:
        """Build an idempotent macOS Remote Login installer.

        Args:
            request: Installation request to render.

        Returns:
            POSIX shell script that authorizes the key and enables
            Remote Login.

        """
        key: str = cls._quoted(value=request.public_key.strip())
        user: str = cls._quoted(value=request.username or "")
        prefix: str = "" if request.elevated else "sudo "
        return cls.render_template(
            name="provisioning/ssh/macos/install.sh.tmpl",
            values={"KEY": key, "PREFIX": prefix, "USER": user},
        )

    @classmethod
    def _windows(cls, *, request: SshInstallRequest) -> str:
        """Build an idempotent Windows OpenSSH capability installer.

        Args:
            request: Installation request to render.

        Returns:
            PowerShell script that installs and starts OpenSSH Server.

        """
        key: str = cls._powershell(value=request.public_key.strip())
        user: str = cls._powershell(value=request.username or "")
        return cls.render_template(
            name="provisioning/ssh/windows/install.ps1.tmpl",
            values={
                "KEY": key,
                "PORT": str(object=request.port),
                "USER": user,
            },
        )

    @staticmethod
    def _quoted(*, value: str) -> str:
        """Quote one value for POSIX single-quoted strings.

        Args:
            value: Raw value interpolated into the script.

        Returns:
            Single-quoted POSIX-safe representation of ``value``.

        """
        return "'" + value.replace("'", "'\"'\"'") + "'"

    @staticmethod
    def _powershell(*, value: str) -> str:
        """Quote one value for PowerShell single-quoted strings.

        Args:
            value: Raw value interpolated into the script.

        Returns:
            Single-quoted PowerShell-safe representation of ``value``.

        """
        return "'" + value.replace("'", "''") + "'"
