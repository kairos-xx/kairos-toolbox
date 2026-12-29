# Copyright (c) 2026 MultiTunnel contributors.
"""Configuration parser and provider command tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from tools.charter.multitunnel import providers as module
from tools.charter.multitunnel.config import Config, Service, read_config
from tools.charter.multitunnel.providers import (
    ProcessSpec,
    cloudflare_config,
    configure_tailscale,
    login_command,
    prepare,
    register_commands,
    specs,
)

from .support import Constants, config, expect, service


def test_config_example(*, tmp_path: Path) -> None:
    """Parse the delivered service example and validate URL origins.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    expect(condition=(tmp_path.is_dir()), expression="tmp_path.is_dir()")
    path: Path = (
        Path(__file__).resolve().parents[4]
        / "tools"
        / "charter"
        / "multitunnel"
        / "tunnels.example.toml"
    )
    parsed: Config = read_config(path=path)
    expect(
        condition=(len(parsed.services) == Constants.expected_two),
        expression="len(parsed.services) == 2",
    )
    expect(
        condition=(parsed.services[0].public_url == "https://api.example.com"),
        expression=(
            'parsed.services[0].public_url == "https://api.example.com"'
        ),
    )
    expect(
        condition=(
            parsed.services[1].allow_emails == frozenset({"you@example.com"})
        ),
        expression=(
            'parsed.services[1].allow_emails == frozenset({"you@exampl...'
        ),
    )
    expect(
        condition=(len(parsed.identities) == Constants.expected_four),
        expression="len(parsed.identities) == 4",
    )
    expect(
        condition=(parsed.state_dir.is_absolute()),
        expression="parsed.state_dir.is_absolute()",
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("port", '"8000"'),
        ("port", "true"),
        ("port", "0"),
        ("gateway_port", "70000"),
        ("gateway_port", "8000"),
        ("policy", '"unknown"'),
        ("provider", '"example"'),
        ("hostname", '"https://host.example.com"'),
        ("hostname", '"UPPER.example.com"'),
        ("policy", '"restricted"'),
    ],
)
def test_config_rejects_invalid_values(
    *,
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    """Reject invalid and unsafe fields instead of coercing them.

    Args:
        field: Configuration field under test.
        tmp_path: Temporary directory supplied by pytest.
        value: Input value to validate or convert.

    """
    base: dict[str, str] = {
        "port": "8000",
        "gateway_port": "8100",
        "hostname": '"api.example.com"',
        "provider": '"ngrok"',
        "policy": '"public"',
    }
    base[field] = value
    content: str = "[services.api]\n" + "\n".join(
        f"{key} = {entry}" for key, entry in base.items()
    )
    path: Path = tmp_path / "config.toml"
    _ = path.write_text(data=content, encoding="utf-8")
    with pytest.raises(expected_exception=(ValueError, TypeError)):
        _ = read_config(path=path)


@pytest.mark.parametrize(
    "suffix",
    [
        'identities = ["github"]\npolicy = "authenticated"',
        "max_body_bytes = 0",
        "max_body_bytes = 1073741825",
        'reserve_ngrok = "yes"',
        'allow_emails = "email@example.com"',
        'identities = ["missing"]',
    ],
)
def test_config_rejects_invalid_additions(
    *,
    tmp_path: Path,
    suffix: str,
) -> None:
    """Reject malformed arrays, booleans and invalid identity requirements.

    Args:
        suffix: Invalid value suffix under test.
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "config.toml"
    _ = path.write_text(
        data=(
            f"""[services.api]
provider = "ngrok"
hostname = "api.example.com"
port = 8000
gateway_port = 8100
policy = "public"
{suffix}
"""
        ),
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=(ValueError, TypeError)):
        _ = read_config(path=path)


def test_toml_missing_and_duplicate_routes(*, tmp_path: Path) -> None:
    """Fail closed when service declarations are absent or collide.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "config.toml"
    _ = path.write_text(
        data='[manager]\nstate_dir = "/tmp"\n',
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=ValueError, match="At least one"):
        _ = read_config(path=path)
    _ = path.write_text(
        data=(
            '[services.a]\nprovider="ngrok"\n'
            'hostname="a.example.com"\nport=1000\n'
            'gateway_port=8000\npolicy="public"\n'
            '[services.b]\nprovider="ngrok"\n'
            'hostname="b.example.com"\nport=1001\n'
            'gateway_port=8000\npolicy="public"\n'
        ),
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=ValueError, match="unique gateway"):
        _ = read_config(path=path)
    _ = path.write_text(
        data=(
            '[services.a]\nprovider="ngrok"\n'
            'hostname="a.example.com"\nport=1000\n'
            'gateway_port=8000\npolicy="public"\n'
            '[services.b]\nprovider="ngrok"\n'
            'hostname="a.example.com"\nport=1001\n'
            'gateway_port=8001\npolicy="public"\n'
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Duplicate public",
    ):
        _ = read_config(path=path)


def test_identity_configuration_rejected(*, tmp_path: Path) -> None:
    """Require trusted IdP names and concrete Microsoft tenant IDs.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "invalid.toml"
    for snippet in (
        "[identity.invalid]\n",
        '[identity.microsoft]\ntenant="common"\n',
        "[identity.google]\nclient_id_env=123\n",
    ):
        _ = path.write_text(
            data=(
                f'{snippet}[services.api]\nprovider="ngrok"\n'
                'hostname="a.example.com"\nport=1000\n'
                'gateway_port=8000\npolicy="public"\n'
            ),
            encoding="utf-8",
        )
        with pytest.raises(expected_exception=(ValueError, TypeError)):
            _ = read_config(path=path)


def test_provider_plan(*, tmp_path: Path) -> None:
    """Each CLI uses its supported current syntax, deduplicating Cloudflare.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    processes: tuple[ProcessSpec, ...]
    routes: tuple[tuple[str, ...], ...]
    cf_creds: Path = tmp_path / "credentials.json"
    _ = cf_creds.write_text(data="{}", encoding="utf-8")
    s1: Service = service(
        provider="cloudflare",
        hostname="api.example.com",
        credentials_file=str(object=cf_creds),
        name="api",
    )
    s2: Service = replace(
        s1,
        name="dash",
        hostname="dashboard.example.com",
        gateway_port=8101,
    )
    ngrok: Service = service(
        name="ng",
        policy="public",
        provider="ngrok",
        hostname="id.ngrok-free.app",
        gateway_port=8102,
        reserve_ngrok=True,
    )
    zrok: Service = service(
        name="zk",
        provider="zrok",
        hostname="custom.shares.zrok.io",
        gateway_port=8103,
        reserved_name="custom",
        namespace="public",
    )
    ts: Service = service(
        name="ts",
        provider="tailscale",
        hostname="device.tailnet.ts.net",
        gateway_port=8104,
        public_port=8443,
    )
    settings: Config = config(
        tmp_path=tmp_path,
        services=(s1, s2, ngrok, zrok, ts),
    )
    processes = specs(config=settings)
    expect(
        condition=(len(processes) == Constants.expected_three),
        expression="len(processes) == 3",
    )
    expect(
        condition=(processes[0].name.startswith("cloudflare:")),
        expression='processes[0].name.startswith("cloudflare:")',
    )
    expect(
        condition=(processes[1].command[:2] == ("ngrok", "http")),
        expression='processes[1].command[:2] == ("ngrok", "http")',
    )
    expect(
        condition=(processes[2].command[-1] == "public:custom"),
        expression='processes[2].command[-1] == "public:custom"',
    )
    routes = register_commands(config=settings)
    expect(
        condition=(len(routes) == Constants.expected_four),
        expression="len(routes) == 4",
    )
    expect(
        condition=(
            routes[-1] == ("zrok2", "create", "name", "-n", "public", "custom")
        ),
        expression='routes[-1] == ("zrok2", "create", "name", "-n", "pu...',
    )
    expect(
        condition=(
            any(
                command[:3] == ("ngrok", "api", "reserved-domains")
                for command in routes
            )
        ),
        expression=(
            'any(command[:3] == ("ngrok", "api", "reserved-domains") f...'
        ),
    )
    yaml: str = cloudflare_config(config=settings, tunnel=s1.tunnel)
    expect(
        condition=(yaml.count("hostname:") == Constants.expected_two),
        expression='yaml.count("hostname:") == 2',
    )
    expect(
        condition=("http_status:404" in yaml),
        expression='"http_status:404" in yaml',
    )
    prepare(config=settings)
    output: Path = settings.state_dir / f"cloudflare-{s1.tunnel}.yml"
    expect(condition=(output.is_file()), expression="output.is_file()")
    expect(
        condition=(output.read_text(encoding="utf-8") == yaml),
        expression='output.read_text(encoding="utf-8") == yaml',
    )
    expect(
        condition=(
            output.stat().st_mode & 0o777 == Constants.private_permissions
        ),
        expression="output.stat().st_mode & 0o777 == 0o600",
    )


def test_provider_errors(*, tmp_path: Path) -> None:
    """Report absent cloudflared credentials.

    Report absent cloudflared credentials, invalid tunnel IDs and
    unsupported logins.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    settings: Config = config(
        tmp_path=tmp_path,
        services=(
            service(
                provider="cloudflare",
                hostname="api.example.com",
                credentials_file="/missing",
            ),
        ),
    )
    with pytest.raises(expected_exception=ValueError, match="credentials"):
        prepare(config=settings)
    with pytest.raises(
        expected_exception=ValueError,
        match=r"Configure ngrok|Configure zrok|Unknown",
    ):
        _ = cloudflare_config(config=settings, tunnel="missing")
    invalid: Config = replace(
        settings,
        services=(replace(settings.services[0], tunnel="not-a-uuid"),),
    )
    with pytest.raises(expected_exception=ValueError, match="UUID"):
        prepare(config=invalid)
    for provider in ("ngrok", "zrok", "invalid"):
        with pytest.raises(
            expected_exception=ValueError,
            match=r"Configure ngrok|Configure zrok|Unknown",
        ):
            _ = login_command(provider=provider)
    expect(
        condition=(
            login_command(provider="cloudflare")
            == ("cloudflared", "tunnel", "login")
        ),
        expression=(
            'login_command(provider="cloudflare") == ("cloudflared", "...'
        ),
    )
    expect(
        condition=(
            login_command(provider="tailscale") == ("tailscale", "login")
        ),
        expression=(
            'login_command(provider="tailscale") == ("tailscale", "log...'
        ),
    )


def test_tailscale_commands(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enable and disable persistent daemon-backed Tailscale funnels.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    expect(condition=(tmp_path.is_dir()), expression="tmp_path.is_dir()")
    recorded: list[list[str]] = []

    async def fake_run(command: list[str]) -> CompletedProcess[str]:
        """Capture Tailscale commands without opening an external tunnel.

        Args:
            command: Provider command vector.

        Returns:
            Synthetic successful process result.

        """
        recorded.append(command)
        return CompletedProcess(
            args=command,
            returncode=0,
            stdout="",
            stderr="",
        )

    monkeypatch.setattr(
        target=module,
        name="_execute_tailscale",
        value=fake_run,
    )
    s: Service = service(
        provider="tailscale",
        hostname="node.my-tailnet.ts.net",
    )
    expect(
        condition=(configure_tailscale(service=s).returncode == 0),
        expression="configure_tailscale(service=s).returncode == 0",
    )
    expect(
        condition=(
            recorded[0][-3:] == ["--bg", "--yes", "http://127.0.0.1:8100"]
        ),
        expression=(
            'recorded[0][-3:] == ["--bg", "--yes", "http://127.0.0.1:8...'
        ),
    )
    expect(
        condition=(configure_tailscale(service=s, off=True).returncode == 0),
        expression="configure_tailscale(service=s, off=True).returncode == 0",
    )
    expect(
        condition=(recorded[1][-1] == "off"),
        expression='recorded[1][-1] == "off"',
    )
