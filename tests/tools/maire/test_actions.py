# Copyright (c) 2026 Project contributors.
"""Tests for maire's reversible install actions and journaled runner."""

from __future__ import annotations

from pathlib import Path
from subprocess import run
from sys import executable
from typing import TYPE_CHECKING, final

import pytest

from tests.tools.stationer.helpers import check, expect
from tools.maire.actions import (
    ActionError,
    Context,
    CreateAlias,
    HostTarget,
    PlacePayload,
    Runner,
    install,
    standard_actions,
    uninstall,
)
from tools.maire.model import Effect, InstallRequest, Receipt

if TYPE_CHECKING:
    from tools.maire.actions import Action


@final
class Killed(BaseException):
    """Stand in for a process killed in the middle of a run."""


@final
class Explode:
    """An action that fails, to prove earlier steps are rolled back."""

    @property
    def name(self) -> str:
        """Return the action name.

        Returns:
            ``Explode``.

        """
        return "Explode"

    @staticmethod
    def apply(*, context: Context) -> Effect:
        """Fail.

        Args:
            context: Unused.

        Raises:
            ActionError: Always.

        Returns:
            An effect (unreachable).

        """
        del context
        msg: str = "boom"
        raise ActionError(msg)

    @staticmethod
    def invert(*, effect: Effect, context: Context) -> None:
        """Do nothing.

        Args:
            effect: Unused.
            context: Unused.

        """
        del effect, context


@final
class Die:
    """An action that simulates a kill by raising a non-Exception."""

    @property
    def name(self) -> str:
        """Return the action name.

        Returns:
            ``Die``.

        """
        return "Die"

    @staticmethod
    def apply(*, context: Context) -> Effect:
        """Die.

        Args:
            context: Unused.

        Raises:
            Killed: Always.

        Returns:
            An effect (unreachable).

        """
        del context
        if True:
            raise Killed
        return Effect(action="", data={})

    @staticmethod
    def invert(*, effect: Effect, context: Context) -> None:
        """Do nothing.

        Args:
            effect: Unused.
            context: Unused.

        """
        del effect, context


def _context(
    *,
    home: Path,
    commands: tuple[str, ...] = ("hello",),
    module: str | None = None,
) -> Context:
    """Build an install of a one-file payload under a temp home.

    Args:
        home: Temporary home directory.
        commands: Command names to alias.
        module: Importable module path, for a library install.

    Returns:
        The install context over the host target.

    """
    payload: Path = home / "staged"
    payload.mkdir(exist_ok=True)
    _ = (payload / "hello.py").write_text(
        data="print('hello from payload')\n",
        encoding="utf-8",
    )
    request: InstallRequest = InstallRequest(
        name="hello",
        version="1.0.0",
        kind="tool",
        scope="user",
        payload_dir=payload,
        commands=commands,
        module_path=module,
        extension_dir=None,
        interpreter=None,
        editors=(),
        create_aliases=True,
        download_python=False,
        dependencies=(),
    )
    return Context(
        request=request,
        target=HostTarget(),
        root=str(object=home / "share"),
        bin_dir=str(object=home / "bin"),
        interpreter=executable,
    )


def _tree(*, base: Path) -> set[str]:
    """List every path below a directory.

    Args:
        base: Directory to walk.

    Returns:
        Paths relative to the base.

    """
    return {str(object=p.relative_to(base)) for p in base.rglob(pattern="*")}


def test_install_places_the_payload_and_a_working_launcher(
    tmp_path: Path,
) -> None:
    """A library install runs through its alias and saves a receipt.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path, module="hello")
    receipt: Path = tmp_path / "receipts" / "hello.receipt.json"
    saved: Receipt = install(context=context, receipt=receipt)
    expect(
        actual=[e.action for e in saved.effects],
        expected=["PlacePayload", "CreateAlias"],
    )
    expect(actual=Receipt.load(path=receipt), expected=saved)
    check(
        condition=not receipt.with_suffix(suffix=".journal").exists(),
        reason="journal left behind",
    )
    output: str = run(
        args=[str(object=tmp_path / "bin" / "hello")],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    expect(actual=output.strip(), expected="hello from payload")


def test_uninstall_restores_the_machine_exactly(tmp_path: Path) -> None:
    """Install then uninstall leaves only the staged inputs.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path, module="hello")
    before: set[str] = _tree(base=tmp_path)
    receipt: Path = tmp_path / "receipts" / "hello.receipt.json"
    _ = install(context=context, receipt=receipt)
    undone: Receipt = uninstall(context=context, receipt=receipt)
    expect(actual=undone.name, expected="hello")
    after: set[str] = {
        p
        for p in _tree(base=tmp_path)
        if not p.startswith(("share", "bin", "receipts"))
    }
    expect(actual=after, expected=before)
    check(condition=not receipt.exists(), reason="receipt not removed")
    check(
        condition=not (tmp_path / "share" / "hello").exists(),
        reason="payload not removed",
    )


def test_installing_twice_is_idempotent(tmp_path: Path) -> None:
    """A repeat install replaces the payload instead of failing.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path, module="hello")
    receipt: Path = tmp_path / "r.json"
    _ = install(context=context, receipt=receipt)
    _ = install(context=context, receipt=receipt)
    check(
        condition=(tmp_path / "share" / "hello" / "hello.py").is_file(),
        reason="payload missing after reinstall",
    )


def test_a_failing_step_rolls_everything_back(tmp_path: Path) -> None:
    """Steps applied before a failure are inverted in reverse.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path)
    runner: Runner = Runner(journal=tmp_path / "j.journal")
    actions: list[Action] = [*standard_actions(), Explode()]
    with pytest.raises(expected_exception=ActionError, match="boom"):
        _ = runner.run(actions=actions, context=context)
    check(
        condition=not (tmp_path / "share" / "hello").exists(),
        reason="payload survived rollback",
    )
    check(
        condition=not (tmp_path / "bin" / "hello").exists(),
        reason="alias survived rollback",
    )
    check(
        condition=not (tmp_path / "j.journal").exists(),
        reason="journal left after rollback",
    )


def test_a_killed_run_is_recovered_from_its_journal(tmp_path: Path) -> None:
    """A run killed after two steps is undone by ``recover``.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path)
    journal: Path = tmp_path / "j.journal"
    runner: Runner = Runner(journal=journal)
    with pytest.raises(expected_exception=Killed):
        _ = runner.run(actions=[*standard_actions(), Die()], context=context)
    check(condition=journal.exists(), reason="no journal after a kill")
    expect(
        actual=runner.recover(
            actions={a.name: a for a in standard_actions()},
            context=context,
        ),
        expected=True,
    )
    check(
        condition=not (tmp_path / "share" / "hello").exists(),
        reason="payload survived recovery",
    )
    expect(actual=runner.recover(actions={}, context=context), expected=False)


def test_a_pending_journal_blocks_a_new_run(tmp_path: Path) -> None:
    """An interrupted run must be recovered before another starts.

    Args:
        tmp_path: Per-test temporary home.

    """
    journal: Path = tmp_path / "j.journal"
    _ = journal.write_text(data="", encoding="utf-8")
    with pytest.raises(expected_exception=ActionError, match="recover"):
        _ = Runner(journal=journal).run(
            actions=standard_actions(),
            context=_context(home=tmp_path),
        )


def test_dry_run_changes_nothing(tmp_path: Path) -> None:
    """A dry run plans the receipt without touching the target.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path)
    before: set[str] = _tree(base=tmp_path)
    planned: Receipt = install(
        context=context,
        receipt=tmp_path / "r.json",
        dry_run=True,
    )
    expect(actual=len(planned.effects), expected=2)
    expect(actual=_tree(base=tmp_path), expected=before)


def test_zipapp_launchers_run_the_payload_archive(tmp_path: Path) -> None:
    """Without a module path the alias runs ``<command>.pyz``.

    Args:
        tmp_path: Per-test temporary home.

    """
    context: Context = _context(home=tmp_path)
    shim: Effect = CreateAlias().apply(context=context)
    path: Path = Path(shim.data["paths"])
    check(
        condition=".pyz" in path.read_text(encoding="utf-8"),
        reason="launcher does not run the zipapp",
    )
    check(condition=path.stat().st_mode & 0o111 > 0, reason="not executable")


def test_unsafe_names_and_paths_are_refused(tmp_path: Path) -> None:
    """Bad command names fail, and a tampered receipt cannot escape.

    Args:
        tmp_path: Per-test temporary home.

    """
    with pytest.raises(expected_exception=ActionError, match="command"):
        _ = CreateAlias().apply(
            context=_context(home=tmp_path, commands=("../evil",)),
        )
    context: Context = _context(home=tmp_path)
    victim: Path = tmp_path / "keep.txt"
    _ = victim.write_text(data="data", encoding="utf-8")
    for hostile in (str(object=victim), f"{context.root}/../keep.txt", "rel"):
        with pytest.raises(expected_exception=ActionError, match="outside"):
            PlacePayload().invert(
                effect=Effect(action="PlacePayload", data={"path": hostile}),
                context=context,
            )
    check(condition=victim.exists(), reason="a hostile receipt deleted data")


def test_unknown_receipt_actions_are_refused(tmp_path: Path) -> None:
    """Uninstall refuses a receipt naming an action it cannot undo.

    Args:
        tmp_path: Per-test temporary home.

    """
    receipt: Receipt = Receipt(
        schema=1,
        name="hello",
        version="1.0.0",
        scope="user",
        effects=(Effect(action="Mystery", data={}),),
        pending=(),
    )
    with pytest.raises(expected_exception=ActionError, match="Mystery"):
        Runner(journal=tmp_path / "j").uninstall(
            receipt=receipt,
            actions={},
            context=_context(home=tmp_path),
        )
