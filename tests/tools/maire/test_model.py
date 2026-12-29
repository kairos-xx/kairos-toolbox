# Copyright (c) 2026 Project contributors.
"""Tests for the maire data model: answers, install request, receipt."""

from __future__ import annotations

from json import dumps, loads
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from maire.model import (
    Answers,
    DependencySpec,
    Effect,
    InstallManifestError,
    InstallRequest,
    Receipt,
    ReceiptSchemaError,
)
from maire.model.receipt import Constants

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from tools.stationer.partition.json_types import JsonObject, JsonValue


def _receipt() -> Receipt:
    """Build a receipt with two effects and one pending step.

    Returns:
        The receipt.

    """
    return Receipt(
        schema=Constants.schema_version,
        name="district",
        version="1.0.1",
        scope="user",
        effects=(
            Effect(action="PlacePayload", data={"path": "/p/district.pyz"}),
            Effect(action="CreateAlias", data={"path": "/b/district"}),
        ),
        pending=("RegisterModules",),
    )


def test_answers_return_typed_values_and_none_when_absent() -> None:
    """``get`` returns what was answered and ``None`` otherwise."""
    answers: Answers = Answers(
        values={"alias": True, "editors": ("code", "cursor"), "scope": "user"},
    )
    expect(actual=answers.get(field_id="alias"), expected=True)
    expect(actual=answers.get(field_id="editors"), expected=("code", "cursor"))
    expect(actual=answers.get(field_id="scope"), expected="user")
    expect(actual=answers.get(field_id="missing"), expected=None)


def test_answers_do_not_follow_later_changes_to_the_source() -> None:
    """Answers are a snapshot, not a view of the caller's dictionary."""
    source: dict[str, str] = {"scope": "user"}
    answers: Answers = Answers(values=source)
    source["scope"] = "system"
    expect(actual=answers.get(field_id="scope"), expected="user")


def test_receipt_round_trips(tmp_path: Path) -> None:
    """Saving then loading returns an equal receipt.

    Args:
        tmp_path: Pytest temporary directory.

    """
    path: Path = tmp_path / "state" / "district.json"
    _receipt().save(path=path)
    expect(actual=Receipt.load(path=path), expected=_receipt())


def test_receipt_is_plain_json_with_a_schema_version(tmp_path: Path) -> None:
    """The file is readable JSON that names its schema.

    Args:
        tmp_path: Pytest temporary directory.

    """
    path: Path = tmp_path / "r.json"
    _receipt().save(path=path)
    document: JsonObject = loads(s=path.read_text(encoding="utf-8"))
    expect(actual=document["schema"], expected=Constants.schema_version)
    expect(actual=document["pending"], expected=["RegisterModules"])


def test_receipt_save_is_atomic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure while writing leaves the previous file intact.

    Args:
        tmp_path: Pytest temporary directory.
        monkeypatch: Monkeypatch.

    """
    path: Path = tmp_path / "r.json"
    _receipt().save(path=path)
    before: bytes = path.read_bytes()

    def fail(*, fd: int) -> None:
        """Simulate a full disk at the flush step.

        Args:
            fd: File descriptor being flushed.

        Raises:
            OSError: Always.

        """
        msg: str = f"disk full on descriptor {fd}"
        raise OSError(msg)

    monkeypatch.setattr(target="maire.model.receipt.sync_file", name=fail)
    changed: Receipt = Receipt(
        schema=Constants.schema_version,
        name="district",
        version="2.0.0",
        scope="user",
        effects=(),
        pending=(),
    )
    with pytest.raises(expected_exception=OSError, match="disk full"):
        changed.save(path=path)
    expect(actual=path.read_bytes(), expected=before)
    expect(
        actual=sorted(p.name for p in tmp_path.iterdir()),
        expected=["r.json"],
    )


def test_newer_maire_reads_older_schema(tmp_path: Path) -> None:
    """A schema 0 file upgrades on load.

    Args:
        tmp_path: Pytest temporary directory.

    """
    path: Path = tmp_path / "old.json"
    path.write_text(
        data=dumps(
            obj={
                "schema": 0,
                "name": "demo",
                "version": "0.9",
                "effects": [
                    {"action": "PlacePayload", "data": {"path": "/x"}},
                ],
            },
        ),
        encoding="utf-8",
    )
    receipt: Receipt = Receipt.load(path=path)
    expect(actual=receipt.schema, expected=Constants.schema_version)
    expect(actual=receipt.scope, expected="user")
    expect(actual=receipt.pending, expected=())
    expect(actual=receipt.effects[0].action, expected="PlacePayload")


def test_older_maire_refuses_newer_schema(tmp_path: Path) -> None:
    """A schema this maire does not know is refused with advice.

    Args:
        tmp_path: Pytest temporary directory.

    """
    path: Path = tmp_path / "new.json"
    path.write_text(data=dumps(obj={"schema": 99}), encoding="utf-8")
    with pytest.raises(expected_exception=ReceiptSchemaError) as raised:
        _ = Receipt.load(path=path)
    check(
        condition="upgrade maire" in str(object=raised.value),
        reason=str(object=raised.value),
    )


@pytest.mark.parametrize(
    argnames="text",
    argvalues=["not json", "[]", '{"schema": 1}', '{"schema": "one"}'],
)
def test_damaged_receipts_are_schema_errors(tmp_path: Path, text: str) -> None:
    """Unreadable or incomplete files never become half-built receipts.

    Args:
        tmp_path: Pytest temporary directory.
        text: File content under test.

    """
    path: Path = tmp_path / "bad.json"
    path.write_text(data=text, encoding="utf-8")
    with pytest.raises(expected_exception=ReceiptSchemaError):
        _ = Receipt.load(path=path)


def _install_json() -> JsonObject:
    """Build the manifest stationer generates for a tool.

    Returns:
        The ``install.json`` document.

    """
    return {
        "name": "district",
        "version": "1.0.1",
        "kind": "tool",
        "commands": ["district", "dst"],
        "module_path": "district",
        "extension_dir": None,
        "dependencies": [
            {
                "kind": "python",
                "name": "python",
                "constraint": "3.13.x",
                "source": "python-build-standalone",
            },
        ],
    }


def test_install_request_from_install_json(tmp_path: Path) -> None:
    """The manifest and the answers together form the request.

    Args:
        tmp_path: Pytest temporary directory.

    """
    request: InstallRequest = InstallRequest.from_install_json(
        document=_install_json(),
        answers=Answers(
            values={
                "scope": "user",
                "interpreter": "/usr/bin/python3",
                "editors": ("code",),
                "aliases": True,
                "download_python": False,
            },
        ),
        payload_dir=tmp_path,
    )
    expect(actual=request.name, expected="district")
    expect(actual=request.kind, expected="tool")
    expect(actual=request.scope, expected="user")
    expect(actual=request.payload_dir, expected=tmp_path)
    expect(actual=request.commands, expected=("district", "dst"))
    expect(actual=request.module_path, expected="district")
    expect(actual=request.extension_dir, expected=None)
    expect(actual=request.interpreter, expected=Path("/usr/bin/python3"))
    expect(actual=request.editors, expected=("code",))
    expect(actual=request.create_aliases, expected=True)
    expect(actual=request.download_python, expected=False)
    expect(
        actual=request.dependencies,
        expected=(
            DependencySpec(
                kind="python",
                name="python",
                constraint="3.13.x",
                source="python-build-standalone",
            ),
        ),
    )


def test_answers_have_sensible_defaults(tmp_path: Path) -> None:
    """Unanswered questions mean: user scope, aliases on, no downloads.

    Args:
        tmp_path: Pytest temporary directory.

    """
    request: InstallRequest = InstallRequest.from_install_json(
        document=_install_json(),
        answers=Answers(values={}),
        payload_dir=tmp_path,
    )
    expect(actual=request.scope, expected="user")
    expect(actual=request.interpreter, expected=None)
    expect(actual=request.editors, expected=())
    expect(actual=request.create_aliases, expected=True)
    expect(actual=request.download_python, expected=False)


@pytest.mark.parametrize(
    argnames=("values", "interpreter", "download_python"),
    argvalues=[
        ({"interpreter_choice": "auto"}, None, False),
        ({"interpreter_choice": "download"}, None, True),
        (
            {"interpreter_choice": "browse", "interpreter": "/custom/python"},
            Path("/custom/python"),
            False,
        ),
        (
            {"interpreter_choice": "/detected/python"},
            Path("/detected/python"),
            False,
        ),
    ],
)
def test_interpreter_choice_forms_a_request(
    tmp_path: Path,
    values: dict[str, str],
    interpreter: Path | None,
    download_python: object,
) -> None:
    """Every wizard interpreter choice maps to install behavior.

    Args:
        tmp_path: Pytest temporary directory.
        values: Wizard answers.
        interpreter: Expected interpreter path.
        download_python: Expected provisioning choice.

    """
    request: InstallRequest = InstallRequest.from_install_json(
        document=_install_json(),
        answers=Answers(values=values),
        payload_dir=tmp_path,
    )
    expect(actual=request.interpreter, expected=interpreter)
    expect(actual=request.download_python, expected=download_python)


@pytest.mark.parametrize(
    argnames=("change", "field"),
    argvalues=[
        ({"name": None}, "name"),
        ({"kind": "daemon"}, "kind"),
        ({"commands": "district"}, "commands"),
        ({"dependencies": [{"kind": "npm"}]}, "dependencies"),
        ({"version": ""}, "version"),
    ],
)
def test_bad_manifests_name_the_field(
    tmp_path: Path,
    change: dict[str, JsonValue],
    field: str,
) -> None:
    """A malformed manifest raises an error that says which field.

    Args:
        tmp_path: Pytest temporary directory.
        change: Replacement values applied to a good manifest.
        field: Field the error must mention.

    """
    document: JsonObject = {**_install_json(), **change}
    with pytest.raises(expected_exception=InstallManifestError) as raised:
        _ = InstallRequest.from_install_json(
            document=document,
            answers=Answers(values={}),
            payload_dir=tmp_path,
        )
    check(
        condition=field in str(object=raised.value),
        reason=str(object=raised.value),
    )


def test_an_unknown_scope_answer_is_rejected(tmp_path: Path) -> None:
    """Only ``user`` and ``system`` are scopes.

    Args:
        tmp_path: Pytest temporary directory.

    """
    with pytest.raises(expected_exception=InstallManifestError):
        _ = InstallRequest.from_install_json(
            document=_install_json(),
            answers=Answers(values={"scope": "galaxy"}),
            payload_dir=tmp_path,
        )
