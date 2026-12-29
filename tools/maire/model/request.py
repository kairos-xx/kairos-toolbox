# Copyright (c) 2026 Project contributors.
"""What to install, assembled from the package manifest and the answers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Self, final

from .jsonfields import (
    FieldError,
    object_list,
    optional_text,
    require_text,
    text_list,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tools.stationer.partition.json_types import JsonValue

    from .answers import Answers
type Scope = Literal["user", "system"]
type Kind = Literal["tool", "extension"]
type DependencyKind = Literal["python", "release"]


@final
class Constants:
    """Group the accepted install-manifest choices.

    Attributes:
        scopes: Supported installation scopes.
        kinds: Supported package kinds.
        dependency_kinds: Supported dependency kinds.

    """

    scopes: Final[tuple[Scope, ...]] = ("user", "system")
    kinds: Final[tuple[Kind, ...]] = ("tool", "extension")
    dependency_kinds: Final[tuple[DependencyKind, ...]] = ("python", "release")


class InstallManifestError(ValueError):
    """Raised when ``install.json`` or the answers cannot form a request."""


@dataclass(frozen=True, slots=True, kw_only=True)
class DependencySpec:
    """Something an install fetches that is not in the release.

    Attributes:
        kind: ``python`` (an interpreter) or ``release`` (a shared copy).
        name: Dependency name.
        constraint: Version constraint, for example ``3.13.x``.
        source: Where updates come from.

    """

    kind: DependencyKind
    name: str
    constraint: str
    source: str


@dataclass(frozen=True, slots=True, kw_only=True)
class InstallRequest:
    """Everything an install needs to know.

    Attributes:
        name: Project name.
        version: Release version.
        kind: ``tool`` or ``extension``.
        scope: ``user`` or ``system``.
        payload_dir: Directory holding the staged payload.
        commands: CLI command names that get an alias.
        module_path: Importable module path, when the tool is a library.
        extension_dir: Extension folder inside the payload, if any.
        interpreter: Chosen Python interpreter, if any.
        editors: Editor identifiers chosen for an extension.
        create_aliases: Whether to create command aliases.
        download_python: Whether a private Python may be downloaded.
        dependencies: Things fetched that are not in the release.

    """

    name: str
    version: str
    kind: Kind
    scope: Scope
    payload_dir: Path
    commands: tuple[str, ...]
    module_path: str | None
    extension_dir: str | None
    interpreter: Path | None
    editors: tuple[str, ...]
    create_aliases: bool
    download_python: bool
    dependencies: tuple[DependencySpec, ...]

    @classmethod
    def from_install_json(
        cls,
        *,
        document: Mapping[str, JsonValue],
        answers: Answers,
        payload_dir: Path,
    ) -> Self:
        """Build a request from the package manifest and the answers.

        Args:
            document: Decoded ``install.json``.
            answers: What the user chose, or an answers file supplied.
            payload_dir: Directory holding the staged payload.

        Returns:
            The request. Unanswered questions mean user scope, aliases on,
            no chosen interpreter, no editors and no Python download.

        Raises:
            InstallManifestError: When a field is missing or malformed; the
                message names the field.

        """
        try:
            return cls(
                name=require_text(document=document, field="name"),
                version=require_text(document=document, field="version"),
                kind=_choice(
                    value=require_text(document=document, field="kind"),
                    allowed=Constants.kinds,
                    field="kind",
                ),
                scope=_choice(
                    value=_text_answer(answers=answers, field_id="scope")
                    or "user",
                    allowed=Constants.scopes,
                    field="scope",
                ),
                payload_dir=payload_dir,
                commands=text_list(document=document, field="commands"),
                module_path=optional_text(
                    document=document,
                    field="module_path",
                ),
                extension_dir=optional_text(
                    document=document,
                    field="extension_dir",
                ),
                interpreter=_interpreter(answers=answers),
                editors=_editors(answers=answers),
                create_aliases=_flag(
                    answers=answers,
                    field_id="aliases",
                    default=True,
                ),
                download_python=_download_python(answers=answers),
                dependencies=_dependencies(document=document),
            )
        except FieldError as error:
            raise InstallManifestError(str(object=error)) from error


def _choice[T: str](*, value: str, allowed: tuple[T, ...], field: str) -> T:
    """Return ``value`` when it is one of the allowed choices.

    Args:
        value: Candidate text.
        allowed: Accepted values.
        field: Field name used in the error.

    Returns:
        The same value, narrowed to the choice type.

    Raises:
        FieldError: When the value is not allowed.

    """
    for choice in allowed:
        if choice == value:
            return choice
    msg: str = f"{field}: expected one of {list(allowed)}, got {value!r}"
    raise FieldError(msg)


def _text_answer(*, answers: Answers, field_id: str) -> str | None:
    """Return a text answer, or ``None`` when absent or not text.

    Args:
        answers: Answers under inspection.
        field_id: Field identifier.

    Returns:
        The text answer.

    """
    value: bool | str | tuple[str, ...] | None = answers.get(field_id=field_id)
    return value if isinstance(value, str) else None


def _flag(*, answers: Answers, field_id: str, default: bool) -> bool:
    """Return a yes/no answer.

    Args:
        answers: Answers under inspection.
        field_id: Field identifier.
        default: Value when unanswered.

    Returns:
        The answer.

    """
    value: bool | str | tuple[str, ...] | None = answers.get(field_id=field_id)
    return value if isinstance(value, bool) else default


def _interpreter(*, answers: Answers) -> Path | None:
    """Return the chosen interpreter path.

    Args:
        answers: Answers under inspection.

    Returns:
        The path, or ``None``.

    """
    choice: str | None = _text_answer(
        answers=answers,
        field_id="interpreter_choice",
    )
    if choice in ("auto", "download"):
        return None
    text: str | None = (
        _text_answer(answers=answers, field_id="interpreter")
        if choice in (None, "browse")
        else choice
    )
    return Path(text) if text else None


def _download_python(*, answers: Answers) -> bool:
    """Return whether the wizard selected private Python provisioning.

    An explicit silent-install flag takes precedence. Interactive renderers
    express the same decision through the interpreter choice.

    Args:
        answers: Answers under inspection.

    Returns:
        Whether a private interpreter may be downloaded.

    """
    value: bool | str | tuple[str, ...] | None = answers.get(
        field_id="download_python",
    )
    return (
        value
        if isinstance(value, bool)
        else _text_answer(answers=answers, field_id="interpreter_choice")
        == "download"
    )


def _editors(*, answers: Answers) -> tuple[str, ...]:
    """Return the chosen editors.

    Args:
        answers: Answers under inspection.

    Returns:
        Editor identifiers, possibly empty.

    """
    value: bool | str | tuple[str, ...] | None = answers.get(
        field_id="editors",
    )
    return value if isinstance(value, tuple) else ()


def _dependencies(
    *,
    document: Mapping[str, JsonValue],
) -> tuple[DependencySpec, ...]:
    """Parse the ``dependencies`` list.

    Args:
        document: Decoded ``install.json``.

    Returns:
        The dependencies, in order.

    Raises:
        FieldError: When an entry is malformed.

    """
    return tuple(
        DependencySpec(
            kind=_choice(
                value=require_text(document=entry, field="kind"),
                allowed=Constants.dependency_kinds,
                field="dependencies.kind",
            ),
            name=require_text(document=entry, field="name"),
            constraint=require_text(document=entry, field="constraint"),
            source=require_text(document=entry, field="source"),
        )
        for entry in object_list(document=document, field="dependencies")
    )
