"""Tests for the UTM guest-agent SSH provisioner."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING, Self

from tools.conjure.models import CommandResult
from tools.conjure.ssh_installer import SshInstallResult, SshTarget
from tools_pipelines.conjure import provision_utm_worker

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tools.conjure.config import UtmConfig
    from tools.conjure.ssh_installer import SshInstallRequest


def expect(*, actual: object, expected: object) -> None:
    """Require equality.

    Args:
        actual: Observed value.
        expected: Required value.

    Raises:
        AssertionError: When values differ.

    """
    if actual != expected:
        msg: str = f"expected {expected!r}, got {actual!r}"
        raise AssertionError(msg)


def check(*, condition: object, reason: str) -> None:
    """Require one truthy condition.

    Args:
        condition: Predicate under test.
        reason: Failure explanation.

    Raises:
        AssertionError: When the predicate is falsy.

    """
    if not condition:
        raise AssertionError(reason)


class FakeRunner:
    """Stand-in UTM guest-agent channel recording its calls.

    Attributes:
        config: UTM configuration supplied at construction.
        commands: Guest commands executed through ``run``.
        entered: Whether the runner context was entered.
        exited: Whether the runner context was exited.

    """

    def __init__(self, *, config: UtmConfig) -> None:
        """Store the supplied UTM configuration.

        Args:
            config: Guest-agent channel settings.

        """
        self.config: UtmConfig = config
        self.commands: list[tuple[str, ...]] = []
        self.entered: bool = False
        self.exited: bool = False

    @staticmethod
    def ip_address() -> str:
        """Return the guest's fixed address.

        Returns:
            The stub guest address.

        """
        return "10.0.0.9"

    def run(
        self,
        *,
        command: tuple[str, ...],
        check: bool = False,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Record a guest command and answer a fixed user name.

        Args:
            command: Program and arguments.
            check: Whether a non-zero exit should raise.
            timeout_seconds: Ignored wait bound.

        Returns:
            A successful guest command result.

        """
        del check, timeout_seconds
        self.commands.append(command)
        return CommandResult(
            command=command,
            return_code=0,
            stdout="admin\n",
            stderr="",
        )

    def __enter__(self) -> Self:
        """Enter the runner context.

        Returns:
            The runner itself.

        """
        self.entered = True
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        """Exit the runner context without suppressing errors.

        Args:
            exc_type: Exception type, if any.
            exc: Exception value, if any.
            tb: Traceback, if any.

        Returns:
            Always False.

        """
        del exc_type, exc, tb
        self.exited = True
        return False


def _stub_installer(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[FakeRunner, SshInstallRequest]]:
    """Replace ``SshInstaller`` with a call recorder.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        Journal of ``(runner, request)`` pairs passed to ``install``.

    """
    journal: list[tuple[FakeRunner, SshInstallRequest]] = []

    class Installer:
        """Record each install request."""

        @staticmethod
        def install(
            *,
            runner: FakeRunner,
            request: SshInstallRequest,
        ) -> SshInstallResult:
            """Journal the request and return a fixed endpoint.

            Args:
                runner: Guest-agent channel.
                request: Installation request.

            Returns:
                A fixed install result.

            """
            journal.append((runner, request))
            return SshInstallResult(
                target=request.target,
                username=request.username,
                host=request.host,
                port=22,
                output="installed",
            )

    monkeypatch.setattr(
        target=provision_utm_worker,
        name="SshInstaller",
        value=Installer,
    )
    return journal


def _stub_runner(monkeypatch: pytest.MonkeyPatch) -> list[FakeRunner]:
    """Replace ``UtmRunner`` with the recording stand-in.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        Journal of constructed runners.

    """
    built: list[FakeRunner] = []

    def factory(*, config: UtmConfig) -> FakeRunner:
        """Construct and journal one fake runner.

        Args:
            config: UTM configuration.

        Returns:
            The fake runner.

        """
        runner: FakeRunner = FakeRunner(config=config)
        built.append(runner)
        return runner

    monkeypatch.setattr(
        target=provision_utm_worker,
        name="UtmRunner",
        value=factory,
    )
    return built


def _key_file(tmp_path: Path, *, content: str = "ssh-ed25519 KEY\n") -> Path:
    """Write a public-key fixture file.

    Args:
        tmp_path: Pytest temporary directory.
        content: Key material to store.

    Returns:
        The written key path.

    """
    public_key: Path = tmp_path / "id.pub"
    public_key.write_text(data=content, encoding="utf-8")
    return public_key


def test_provision_installs_with_explicit_username(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """An explicit username skips guest-account discovery.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Pytest temporary directory.

    """
    built: list[FakeRunner] = _stub_runner(monkeypatch=monkeypatch)
    journal: list[tuple[FakeRunner, SshInstallRequest]] = _stub_installer(
        monkeypatch=monkeypatch,
    )
    public_key: Path = _key_file(tmp_path=tmp_path)
    result: SshInstallResult = provision_utm_worker.provision(
        name="guest-1",
        public_key=public_key,
        target=SshTarget.WINDOWS,
        username="alice",
        timeout_seconds=30.0,
    )
    runner: FakeRunner = built[0]
    check(
        condition=runner.entered and runner.exited,
        reason="the runner context must wrap the install",
    )
    expect(actual=runner.commands, expected=[])
    expect(actual=runner.config.name, expected="guest-1")
    expect(actual=runner.config.platform, expected="windows")
    expect(actual=runner.config.stop_on_close, expected=True)
    expect(actual=runner.config.start_timeout_seconds, expected=30.0)
    request: SshInstallRequest = journal[0][1]
    expect(actual=request.target, expected=SshTarget.WINDOWS)
    expect(actual=request.public_key, expected="ssh-ed25519 KEY")
    expect(actual=request.username, expected="alice")
    expect(actual=request.host, expected="10.0.0.9")
    check(
        condition=request.elevated,
        reason="UTM provisioning must run elevated",
    )
    expect(actual=result.port, expected=22)


def test_provision_discovers_username_on_linux(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """An omitted username is discovered through the guest agent.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Pytest temporary directory.

    """
    built: list[FakeRunner] = _stub_runner(monkeypatch=monkeypatch)
    journal: list[tuple[FakeRunner, SshInstallRequest]] = _stub_installer(
        monkeypatch=monkeypatch,
    )
    public_key: Path = _key_file(tmp_path=tmp_path)
    provision_utm_worker.provision(
        name="guest-2",
        public_key=public_key,
        target=SshTarget.LINUX,
    )
    runner: FakeRunner = built[0]
    expect(actual=runner.config.platform, expected="linux")
    expect(actual=len(runner.commands), expected=1)
    check(
        condition="$env:USERNAME" in " ".join(runner.commands[0]),
        reason="discovery must ask the guest for its user name",
    )
    expect(actual=journal[0][1].username, expected="admin")


def test_main_parses_arguments_and_reports(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The CLI forwards parsed arguments to ``provision`` and prints.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Pytest temporary directory.

    """
    calls: list[dict[str, object]] = []

    def fake_provision(
        *,
        name: str,
        public_key: Path,
        target: SshTarget,
        username: str | None = None,
        timeout_seconds: float = 600.0,
    ) -> SshInstallResult:
        """Journal the forwarded arguments.

        Args:
            name: Guest name.
            public_key: Authorized key path.
            target: Guest OS family.
            username: Optional account.
            timeout_seconds: Wait bound.

        Returns:
            A fixed install result.

        """
        calls.append(
            {
                "name": name,
                "public_key": public_key,
                "target": target,
                "username": username,
                "timeout_seconds": timeout_seconds,
            },
        )
        return SshInstallResult(
            target=target,
            username="alice",
            host="10.0.0.9",
            port=22,
            output="installed",
        )

    output: StringIO = StringIO()
    monkeypatch.setattr(
        target=provision_utm_worker,
        name="provision",
        value=fake_provision,
    )
    monkeypatch.setattr(
        target=provision_utm_worker,
        name="stdout",
        value=output,
    )
    public_key: Path = _key_file(tmp_path=tmp_path)
    provision_utm_worker.main(
        arguments=[
            "guest-3",
            "--public-key",
            str(object=public_key),
            "--target",
            "linux",
            "--username",
            "alice",
            "--timeout",
            "12.5",
        ],
    )
    expect(
        actual=calls,
        expected=[
            {
                "name": "guest-3",
                "public_key": public_key,
                "target": SshTarget.LINUX,
                "username": "alice",
                "timeout_seconds": 12.5,
            },
        ],
    )
    check(
        condition="alice" in output.getvalue(),
        reason="the CLI must report the provisioned account",
    )
