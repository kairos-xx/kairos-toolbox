"""Keep optional environment tools fail-closed on an unconfigured host."""

from __future__ import annotations

from json import dumps
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.hosting.mcp_server import PipelineMcp
from mcp_shipyard.hosting.monitor import MonitorStore
from mcp_shipyard.hosting.service import RunService
from mcp_shipyard.hosting.settings import HostingSettings
from mcp_shipyard.hosting.submitter import RunSubmitter
from mcp_shipyard.models import ServerIdentity

from tests.tools.stationer.helpers import expect
from tools.conjure.job_security import Principal

if TYPE_CHECKING:
    from mcp_shipyard.models import JsonObject, JsonValue


@pytest.mark.parametrize(
    "tool",
    [
        "environment_ensure",
        "environment_list",
        "environment_get",
        "environment_destroy",
        "environment_set_policy",
        "job_start",
        "job_status",
        "job_stop",
        "job_log",
        "job_result",
        "job_artifacts",
        "environment_routes",
        "environment_invite",
        "environment_access",
        "invitation_revoke",
        "invitation_redeem",
    ],
)
def test_optional_tools_require_configuration(tool: str) -> None:
    """Return a protocol tool error without invoking an unconfigured backend.

    Args:
        tool: Optional environment operation exposed by the host catalog.

    """
    service: MagicMock = MagicMock(spec=RunService)
    service.application = MagicMock()
    service.application.identity = ServerIdentity(name="example", version="1")
    host: PipelineMcp = PipelineMcp(
        service=service,
        submitter=MagicMock(spec=RunSubmitter),
        monitor=MagicMock(spec=MonitorStore),
        settings=HostingSettings(),
    )
    host.set_environments(
        manager=None,
        jobs=None,
        routes=None,
        invitations=None,
    )
    reply: JsonObject | None
    status: int
    reply, status = host.handle(
        body=dumps(
            obj={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": {}},
            },
        ).encode(),
        principal=Principal(name="operator", scopes=frozenset({"admin"})),
    )
    expect(actual=status, expected=200)
    result: JsonValue = reply.get("result") if reply else None
    expect(
        actual=isinstance(result, dict) and result.get("isError"),
        expected=True,
    )
