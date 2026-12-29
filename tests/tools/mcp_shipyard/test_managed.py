"""Prove generic managed pipelines share authenticated REST and MCP wiring."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from mcp_shipyard.broker import EnvironmentBroker
from mcp_shipyard.environments import EnvironmentProfile, ResourcePolicy
from mcp_shipyard.hosting.application import RunApplication
from mcp_shipyard.hosting.runtime import Runtime, RuntimeAdapters
from mcp_shipyard.hosting.settings import HostingSettings
from mcp_shipyard.lease_store import LeaseStore
from mcp_shipyard.leases import EnvironmentLeases
from mcp_shipyard.models import ServerIdentity

from tests.tools.mcp_shipyard.test_broker import Driver
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from mcp_shipyard.models import JsonObject


@contextmanager
def application(*, directory: Path) -> Generator[tuple[Runtime, Driver]]:
    """Compose a non-Exactus application and a provider-neutral worker catalog.

    Args:
        directory: Isolated runtime and durable lease state.

    Yields:
        Generic runtime and recording execution provider.

    """
    driver: Driver = Driver()
    profiles: dict[str, EnvironmentProfile] = {
        "sealed": EnvironmentProfile(
            provider="fake",
            template="approved",
            platform="linux",
            policy=ResourcePolicy(
                packages="environment",
                expose_resources=True,
            ),
        ),
    }
    broker: EnvironmentBroker = EnvironmentBroker(
        leases=EnvironmentLeases(
            store=LeaseStore(path=directory / "leases.db"),
            profiles=profiles,
            providers={"fake": driver},
        ),
        profiles=profiles,
        resources={"sealed": frozenset({8000})},
    )
    producer: MagicMock = MagicMock(spec=RunApplication)
    producer.identity = ServerIdentity(
        name="independent-application",
        version="1.0",
        instructions="Run tools",
    )
    scopes: str = (
        "environment:profiles,environment:create,environment:run,"
        "environment:install,environment:resource,environment:destroy"
    )
    runtime: Runtime = Runtime(
        settings=HostingSettings(
            data_root=str(object=directory / "runtime"),
            api_keys=(
                f"alice|{scopes}|{'a' * 32}",
                f"bob|{scopes}|{'b' * 32}",
                f"reader|environment:profiles|{'r' * 32}",
            ),
        ),
        adapters=RuntimeAdapters(application=producer, broker=broker),
    )
    try:
        yield runtime, driver
    finally:
        runtime.stop()


def test_managed_rest_is_scoped_owned_and_application_neutral(
    tmp_path: Path,
) -> None:
    """Use approved workers without any Exactus or District implementation.

    Args:
        tmp_path: Isolated service state.

    """
    with application(directory=tmp_path) as (runtime, driver):
        with TestClient(app=runtime.app) as client:
            alice: dict[str, str] = {"Authorization": "Bearer " + "a" * 32}
            bob: dict[str, str] = {"Authorization": "Bearer " + "b" * 32}
            reader: dict[str, str] = {"Authorization": "Bearer " + "r" * 32}
            expect(
                actual=client.get(url="/v1/workers/profiles").status_code,
                expected=401,
            )
            expect(
                actual=client.post(
                    url="/v1/workers/create",
                    headers=reader,
                    json={"profile": "sealed"},
                ).status_code,
                expected=403,
            )
            created: JsonObject = client.post(
                url="/v1/workers/create",
                headers=alice,
                json={"profile": "sealed"},
            ).json()
            identifier: str = str(object=created["id"])
            expect(
                actual=client.post(
                    url="/v1/workers/run",
                    headers=bob,
                    json={"id": identifier, "argv": ["echo", "private"]},
                ).status_code,
                expected=400,
            )
            result: JsonObject = client.post(
                url="/v1/workers/run",
                headers=alice,
                json={"id": identifier, "argv": ["echo", "$(literal)"]},
            ).json()
            expect(actual=result["stdout"], expected="echo|$(literal)")
            expect(
                actual=client.post(
                    url="/v1/workers/run",
                    headers=alice,
                    json=[],
                ).status_code,
                expected=400,
            )
            expect(
                actual=client.post(
                    url="/v1/workers/create",
                    headers=alice,
                    content=b"x" * (1024 * 1024 + 1),
                ).status_code,
                expected=400,
            )
            profiles: JsonObject = client.get(
                url="/v1/workers/profiles?operation=destroy",
                headers=reader,
            ).json()
            check(
                condition="profiles" in profiles,
                reason="GET ignored catalog",
            )
            expect(
                actual=client.post(
                    url="/v1/workers/destroy",
                    headers=alice,
                    json={"id": identifier},
                ).status_code,
                expected=200,
            )
        check(condition=driver.worker.closed, reason="Owned worker not closed")


def test_managed_mcp_discovery_and_pipeline_match_rest(tmp_path: Path) -> None:
    """Discover and invoke the same broker through the generic MCP host.

    Args:
        tmp_path: Isolated runtime state.

    """
    with (
        application(directory=tmp_path) as (runtime, _),
        TestClient(app=runtime.app) as client,
    ):
        headers: dict[str, str] = {"Authorization": "Bearer " + "a" * 32}
        response: JsonObject = client.post(
            url="/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        ).json()
        check(
            condition="worker_create" in str(object=response),
            reason="Managed tools missing from generic discovery",
        )
        response = client.post(
            url="/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "worker_create",
                    "arguments": {"profile": "sealed"},
                },
            },
        ).json()
        result: JsonObject = cast(typ="JsonObject", val=response["result"])
        check(
            condition=not result.get("isError"),
            reason="MCP create failed",
        )
        check(
            condition="sealed" in str(object=result),
            reason="MCP did not execute the registered pipeline",
        )
