# Copyright (c) 2026 MultiTunnel contributors.
"""Start one HTTP/WebSocket gateway on the loopback interface only."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import cast

from uvicorn import run

from tools.charter.multitunnel.config import Config, Service, read_config
from tools.charter.multitunnel.gateway import create_gateway


def main() -> None:
    """Run a service-specific ASGI gateway from a validated TOML file."""
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    _ = parser.add_argument("--config", required=True, type=Path)
    _ = parser.add_argument("--service", required=True)
    args: Namespace = parser.parse_args()
    config_path: Path = cast(typ="Path", val=args.config)
    service_name: str = cast(typ="str", val=args.service)
    config: Config = read_config(path=config_path)
    service: Service = next(
        item for item in config.services if item.name == service_name
    )
    run(
        app=create_gateway(config=config, service=service),
        host="127.0.0.1",
        port=service.gateway_port,
        proxy_headers=False,
        forwarded_allow_ips="",
        log_level="warning",
        ws_max_size=service.max_body_bytes,
    )


if __name__ == "__main__":
    main()
