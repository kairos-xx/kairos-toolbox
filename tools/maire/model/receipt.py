# Copyright (c) 2026 Project contributors.
"""The record of everything an install did, so it can be undone."""

from __future__ import annotations

from dataclasses import dataclass
from json import JSONDecodeError, dumps, loads
from os import fsync as os_fsync
from typing import TYPE_CHECKING, Final, Self, cast, final

from .jsonfields import (
    FieldError,
    as_object,
    object_list,
    require_text,
    text_list,
    text_mapping,
)
from .request import Constants as RequestConstants
from .request import Scope

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path
type JsonValue = (
    bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
    | None
)
type JsonObject = dict[str, JsonValue]


@final
class Constants:
    """Group the receipt format constants.

    Attributes:
        schema_version: Version this maire writes and fully understands.
        oldest_schema: Oldest version this maire can still upgrade.
        default_scope: Scope assumed by receipts that predate scopes.

    """

    schema_version: Final[int] = 1
    oldest_schema: Final[int] = 0
    default_scope: Final[Scope] = "user"


class ReceiptSchemaError(ValueError):
    """Raised when a receipt cannot be read by this maire."""


def sync_file(*, fd: int) -> None:
    """Synchronize one receipt file descriptor.

    Args:
        fd: Open file descriptor.

    """
    os_fsync(fd=fd)


@dataclass(frozen=True, slots=True, kw_only=True)
class Effect:
    """One thing an action did to the machine.

    Attributes:
        action: Action name, for example ``PlacePayload``.
        data: What the inverse needs, as text.

    """

    action: str
    data: Mapping[str, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class Receipt:
    """Ordered, invertible record of an install.

    Attributes:
        schema: Format version of this record.
        name: Project name.
        version: Installed version.
        scope: ``user`` or ``system``.
        effects: Effects in the order they were applied.
        pending: Steps still to do, for example after a silent install
            without Python.

    """

    schema: int
    name: str
    version: str
    scope: Scope
    effects: tuple[Effect, ...]
    pending: tuple[str, ...]

    @classmethod
    def load(cls, *, path: Path) -> Self:
        """Read a receipt, upgrading older schemas.

        Args:
            path: Receipt file.

        Returns:
            The receipt at the current schema.

        Raises:
            ReceiptSchemaError: When the file is unreadable, damaged, or
                written by a newer maire.

        """
        try:
            decoded: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=path.read_text(encoding="utf-8")),
            )
        except (OSError, JSONDecodeError) as error:
            msg: str = f"{path}: cannot read receipt ({error})"
            raise ReceiptSchemaError(msg) from error
        document: JsonObject | None = as_object(value=decoded)
        if document is None:
            msg = f"{path}: a receipt is a JSON object"
            raise ReceiptSchemaError(msg)
        schema: object = document.get("schema")
        if (
            not isinstance(schema, int)
            or isinstance(schema, bool)
            or schema < Constants.oldest_schema
        ):
            msg = f"{path}: unknown receipt schema {schema!r}"
            raise ReceiptSchemaError(msg)
        if schema > Constants.schema_version:
            msg = (
                f"{path}: receipt schema {schema} is newer than this maire "
                f"understands ({Constants.schema_version}); upgrade maire"
            )
            raise ReceiptSchemaError(msg)
        try:
            return cls._from_document(document=document)
        except FieldError as error:
            msg = f"{path}: {error}"
            raise ReceiptSchemaError(msg) from error

    def save(self, *, path: Path) -> None:
        """Write the receipt atomically.

        Args:
            path: Destination file; parents are created.

        """
        document: JsonObject = {
            "schema": self.schema,
            "name": self.name,
            "version": self.version,
            "scope": self.scope,
            "effects": [
                {"action": effect.action, "data": dict(effect.data)}
                for effect in self.effects
            ],
            "pending": cast(typ="list[JsonValue]", val=list(self.pending)),
        }
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary: Path = path.with_suffix(suffix=f"{path.suffix}.tmp")
        data: bytes = (
            dumps(obj=document, indent=2, sort_keys=True) + "\n"
        ).encode(encoding="utf-8")
        try:
            with temporary.open(mode="wb") as stream:
                _ = stream.write(data)
                stream.flush()
                sync_file(fd=stream.fileno())
        except OSError:
            temporary.unlink(missing_ok=True)
            raise
        _ = temporary.replace(target=path)

    @classmethod
    def _from_document(cls, *, document: JsonObject) -> Self:
        """Build a receipt, applying defaults for older schemas.

        Args:
            document: Decoded receipt of schema 0 or 1.

        Returns:
            The receipt at the current schema.

        Raises:
            FieldError: When a field is missing or malformed.

        """
        scope_text: str = (
            require_text(document=document, field="scope")
            if "scope" in document
            else Constants.default_scope
        )
        scope: Scope | None = next(
            (
                known
                for known in RequestConstants.scopes
                if known == scope_text
            ),
            None,
        )
        if scope is None:
            msg: str = (
                "scope: expected one of "
                f"{list(RequestConstants.scopes)}, got {scope_text!r}"
            )
            raise FieldError(msg)
        return cls(
            schema=Constants.schema_version,
            name=require_text(document=document, field="name"),
            version=require_text(document=document, field="version"),
            scope=scope,
            effects=tuple(
                Effect(
                    action=require_text(document=entry, field="action"),
                    data=text_mapping(document=entry, field="data"),
                )
                for entry in object_list(document=document, field="effects")
            ),
            pending=text_list(document=document, field="pending"),
        )
