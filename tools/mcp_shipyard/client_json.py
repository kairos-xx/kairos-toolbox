"""Edit MCP entries while preserving native JSONC source."""

from __future__ import annotations

from dataclasses import dataclass
from json import JSONDecoder, dumps, loads
from re import Pattern
from re import compile as compile_pattern
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from .models import JsonObject, JsonValue


@final
class Constants:
    """Recognize strings before masking comments or trailing commas.

    Attributes:
        tokens: JSON strings and JSONC comments, in lexical priority order.
        trailing: Commas immediately before object or array delimiters.

    """

    tokens: Final[Pattern[str]] = compile_pattern(
        pattern=r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/',
    )
    trailing: Final[Pattern[str]] = compile_pattern(pattern=r",(?=\s*[}\]])")


@dataclass(frozen=True, slots=True, kw_only=True)
class Member:
    """Locate a native object entry without formatting its neighbors.

    Attributes:
        name: Decoded object key.
        start: Opening quote of the key.
        value: First character of its value.
        end: Character immediately after the complete value.
        previous: Separator before this entry, when present.

    """

    name: str
    start: int
    value: int
    end: int
    previous: int | None


def document(*, text: str) -> JsonObject:
    """Read JSONC without accepting duplicate keys or non-object documents.

    Args:
        text: Native UTF-8 configuration text.

    Returns:
        Parsed configuration, including every foreign field.

    Raises:
        TypeError: When the root is not an object.

    """
    clean: str = _clean(text=text)
    value: JsonValue = cast(
        typ="JsonValue",
        val=loads(
            s=clean if clean.strip() else "{}",
            object_pairs_hook=_pairs,
        ),
    )
    if not isinstance(value, dict):
        msg: str = "Native MCP configuration must contain an object"
        raise TypeError(msg)
    return value


def edit(
    *,
    text: str,
    group: str,
    name: str,
    entry: JsonObject | None,
) -> str:
    """Insert, replace or remove only one selected server entry.

    Args:
        text: Complete original configuration.
        group: Native servers table key.
        name: Explicit integration identifier.
        entry: Registration, or None to remove it.

    Returns:
        Modified source retaining unrelated source bytes and comments.

    Raises:
        TypeError: When the native servers table has an incompatible shape.

    """
    source: str = text if _clean(text=text).strip() else text + "\n{}\n"
    data: JsonObject = document(text=source)
    clean: str = _clean(text=source)
    root: int = _skip(text=clean, offset=0)
    if group not in data:
        return (
            source
            if entry is None
            else _insert(
                text=source,
                clean=clean,
                start=root,
                name=group,
                entry={name: entry},
            )
        )
    if not isinstance(data[group], dict):
        msg: str = "Native MCP servers field must contain an object"
        raise TypeError(msg)
    table: Member = next(
        member
        for member in _members(clean=clean, start=root)
        if member.name == group
    )
    members: tuple[Member, ...] = _members(clean=clean, start=table.value)
    selected: Member | None = next(
        (member for member in members if member.name == name),
        None,
    )
    if selected is None:
        return (
            source
            if entry is None
            else _insert(
                text=source,
                clean=clean,
                start=table.value,
                name=name,
                entry=entry,
            )
        )
    if entry is not None:
        return (
            source[: selected.value]
            + dumps(obj=entry)
            + source[selected.end :]
        )
    after: int = _skip(text=clean, offset=selected.end)
    separator: int | None = after if clean[after] == "," else selected.previous
    edits: list[tuple[int, int]] = [(selected.start, selected.end)]
    if separator is not None:
        edits.append((separator, separator + 1))
    for start, end in sorted(edits, reverse=True):
        source = source[:start] + source[end:]
    return source


def _clean(*, text: str) -> str:
    """Mask comments and trailing commas without changing character offsets.

    Args:
        text: Original JSONC source.

    Returns:
        Equivalent strict JSON with every original character offset retained.

    Raises:
        ValueError: When a trailing comma has no preceding value.

    """
    clean: list[str] = list(text)
    layout: list[str] = list(text)
    if text.startswith("\ufeff"):
        clean[0] = layout[0] = " "
    for token in Constants.tokens.finditer(string=text):
        for index in range(token.start(), token.end()):
            layout[index] = " " if token.group().startswith("/") else "x"
            if token.group().startswith("/") and text[index] not in "\r\n":
                clean[index] = " "
    for comma in Constants.trailing.finditer(string="".join(layout)):
        previous: str = "".join(clean[: comma.start()]).rstrip()
        if not previous or previous[-1] in "{[,:":
            msg: str = "Invalid native JSONC trailing comma"
            raise ValueError(msg)
        clean[comma.start()] = " "
    return "".join(clean)


def _pairs(pairs: list[tuple[str, JsonValue]]) -> JsonObject:
    """Refuse duplicate native keys instead of silently discarding entries.

    Args:
        pairs: Decoder-provided object fields.

    Returns:
        An unambiguous native object.

    Raises:
        ValueError: When a native configuration contains duplicate keys.

    """
    result: JsonObject = {}
    for name, value in pairs:
        if name in result:
            msg: str = "Duplicate native MCP configuration key"
            raise ValueError(msg)
        result[name] = value
    return result


def _skip(*, text: str, offset: int) -> int:
    """Find the next non-whitespace character in a validated document.

    Args:
        text: Offset-preserving strict JSON.
        offset: First character to inspect.

    Returns:
        Next token offset.

    """
    while offset < len(text) and text[offset].isspace():
        offset += 1
    return offset


def _members(*, clean: str, start: int) -> tuple[Member, ...]:
    """Locate direct members of a previously validated native object.

    Args:
        clean: Validated offset-preserving JSON.
        start: Opening object delimiter.

    Returns:
        Entry locations in original order.

    """
    decoder: JSONDecoder = JSONDecoder()
    result: list[Member] = []
    offset: int = _skip(text=clean, offset=start + 1)
    previous: int | None = None
    while clean[offset] != "}":
        raw, key_end = decoder.raw_decode(s=clean, idx=offset)
        value: int = _skip(
            text=clean,
            offset=_skip(text=clean, offset=key_end) + 1,
        )
        _, end = decoder.raw_decode(s=clean, idx=value)
        result.append(
            Member(
                name=cast(typ="str", val=raw),
                start=offset,
                value=value,
                end=end,
                previous=previous,
            ),
        )
        offset = _skip(text=clean, offset=end)
        if clean[offset] == ",":
            previous = offset
            offset = _skip(text=clean, offset=offset + 1)
    return tuple(result)


def _insert(
    *,
    text: str,
    clean: str,
    start: int,
    name: str,
    entry: JsonObject,
) -> str:
    """Append a field without rewriting any existing source member.

    Args:
        text: Original configuration source.
        clean: Equivalent strict JSON preserving offsets.
        start: Opening object delimiter.
        name: Field to append.
        entry: New field value.

    Returns:
        Source with one appended native field.

    """
    members: tuple[Member, ...] = _members(clean=clean, start=start)
    position: int = members[-1].end if members else start + 1
    prefix: str = "," if members else ""
    addition: str = prefix + "\n" + dumps(obj=name) + ": " + dumps(obj=entry)
    return text[:position] + addition + text[position:]
