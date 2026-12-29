# Copyright (c) 2026 Project contributors.
"""District Terminal URI handler tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from io import StringIO
from typing import Final, final
from unittest.mock import patch

from bowman.context import Deadline, RequestContext, RequestIdentity
from bowman.errors import AuthorizationError
from bowman.models import CallerInfo, SecurityContext
from bowman.trace import Trace
from bowman.trust import Principal
from bowman.validity import ValidityCode, ValidityResult
from district.bowman_api import DistrictBowmanResult
from district.url_handler import main
from district.web import WebConstants, WebPairing

from tests.tools.district.helpers import check, expect


@final
class Constants:
    """Group module-level constants.

    Attributes:
        usage_exit: Grouped module constant.
        execution_exit: Grouped module constant.

    """

    usage_exit: Final[int] = 2
    execution_exit: Final[int] = 3


def _fake_result(*, response: str) -> DistrictBowmanResult:
    """Build an Bowman result with a fabricated context.

    Args:
        response: IPC response text.

    Returns:
        The fabricated Bowman result.

    """
    return DistrictBowmanResult(
        response=response,
        context=RequestContext(
            request=RequestIdentity(
                request_id="r",
                operation="daemon.ping",
                uri="district://request/v1/token",
            ),
            caller=CallerInfo(),
            principal=Principal(),
            security=SecurityContext(authenticated=True),
            validity=ValidityResult(
                valid=True,
                code=ValidityCode.valid,
                reason="ok",
            ),
            trace=Trace(),
            deadline=Deadline(at=datetime.now(tz=UTC) + timedelta(minutes=1)),
        ),
    )


def test_main_rejects_bad_argument_count() -> None:
    """Zero or multiple URI arguments are a usage error."""
    expect(actual=main(arguments=()), expected=Constants.usage_exit)
    expect(
        actual=main(arguments=("district://request/v1/t", "extra")),
        expected=Constants.usage_exit,
    )


def test_main_rejects_foreign_scheme() -> None:
    """URIs with another scheme are a usage error."""
    expect(
        actual=main(arguments=("other://request/v1/token",)),
        expected=Constants.usage_exit,
    )


def test_copy_netloc_is_not_a_special_route() -> None:
    """The retired ``copy`` host is handled like any other Bowman URI."""
    uri: str = "district://copy/x"
    with patch(target="district.url_handler.DistrictBowman") as bowman:
        bowman.return_value.execute_uri.return_value = _fake_result(
            response="",
        )
        status: int = main(arguments=(uri,))
    expect(actual=status, expected=0)
    bowman.return_value.execute_uri.assert_called_once_with(uri=uri)


def test_session_uri_opens_focused_web_console() -> None:
    """Route a visible QR URI to the named shell in the web application."""
    with (
        patch(target="district.url_handler.default_service"),
        patch(target="district.url_handler.WebDashboard") as dashboard,
    ):
        dashboard.return_value.run.return_value = 0
        status: int = main(arguments=("district://session/v1/e53cf5",))
    expect(actual=status, expected=0)
    dashboard.return_value.run.assert_called_once_with(
        host=WebConstants.default_host,
        port=WebConstants.default_port,
        browser=True,
        pairing=WebPairing(session_id="e53cf5"),
    )


def test_session_deep_link_uses_running_receiver_and_preserves_query() -> None:
    """A receiver opens the canonical path on its local web app."""
    with (
        patch(target="district.url_handler.default_service"),
        patch(target="district.url_handler.WebDashboard") as dashboard,
        patch(target="district.url_handler.open_browser") as browser,
    ):
        dashboard.return_value.running_url.return_value = (
            "http://127.0.0.1:9002"
        )
        status: int = main(
            arguments=(
                "district://session/v1/e53cf5/history/cmd/line/2?json",
            ),
        )
    expect(actual=status, expected=0)
    browser.assert_called_once_with(
        url=(
            "http://127.0.0.1:9002/district/session/v1/e53cf5/"
            "history/cmd/line/2?json"
        ),
        new=2,
    )


def test_session_shell_link_opens_receiver_shell() -> None:
    """The installed District receiving a handoff opens its shell."""
    with patch(target="district.url_handler.SystemTerminal.open") as opener:
        opener.return_value = True
        status: int = main(arguments=("district://session/v1/e53cf5?shell",))
    expect(actual=status, expected=0)
    opener.assert_called_once_with(session_id="e53cf5")


def test_session_uri_rejects_bad_shape() -> None:
    """Reject malformed public session links."""
    expect(
        actual=main(arguments=("district://session/v2/e53cf5",)),
        expected=Constants.usage_exit,
    )


def test_main_executes_bowman_and_writes_response() -> None:
    """Valid Bowman URIs execute and print their response."""
    with patch(target="district.url_handler.DistrictBowman") as bowman:
        bowman.return_value.execute_uri.return_value = _fake_result(
            response="PONG",
        )
        stream: StringIO = StringIO()
        with patch(target="district.url_handler.stdout", new=stream):
            status: int = main(arguments=("district://request/v1/token",))
    expect(actual=status, expected=0)
    expect(actual=stream.getvalue(), expected="PONG\n")


def test_main_skips_empty_response() -> None:
    """Empty IPC responses produce no output."""
    with patch(target="district.url_handler.DistrictBowman") as bowman:
        bowman.return_value.execute_uri.return_value = _fake_result(
            response="",
        )
        with patch(target="district.url_handler.stdout") as out:
            status: int = main(arguments=("district://request/v1/token",))
    expect(actual=status, expected=0)
    check(
        condition=not out.write.called,
        reason="empty responses must not be written",
    )


def test_main_maps_handled_errors_to_exit_three() -> None:
    """Known execution failures become exit code three."""
    failures: tuple[BaseException, ...] = (
        AuthorizationError("denied"),
        KeyError("op"),
        ConnectionError("down"),
        OSError("io"),
        EOFError("closed"),
    )
    for failure in failures:
        with patch(target="district.url_handler.DistrictBowman") as bowman:
            bowman.return_value.execute_uri.side_effect = failure
            status: int = main(arguments=("district://request/v1/token",))
        expect(actual=status, expected=Constants.execution_exit)
