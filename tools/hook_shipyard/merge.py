"""Remove only recorded commands while preserving mixed native groups."""

from __future__ import annotations

from copy import deepcopy
from shlex import split
from typing import TYPE_CHECKING

from .models import Constants

if TYPE_CHECKING:
    from .models import JsonObject, JsonValue


def hooks_of(*, document: JsonObject) -> JsonObject:
    """Validate the event map before any modification.

    Args:
        document: Provider settings document.

    Returns:
        Native event map retaining all foreign values.

    Raises:
        ValueError: For malformed event maps or groups.

    """
    hooks: JsonValue = document.get("hooks", {})
    if not isinstance(hooks, dict) or any(
        not isinstance(entries, list)
        or any(not isinstance(entry, dict) for entry in entries)
        for entries in hooks.values()
    ):
        msg: str = "Native hooks must map events to arrays of objects"
        raise ValueError(msg)
    for entries in hooks.values():
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and "hooks" in entry:
                    children: JsonValue = entry["hooks"]
                    if not isinstance(children, list) or any(
                        not isinstance(child, dict) for child in children
                    ):
                        msg = "Native matcher groups must contain hook objects"
                        raise ValueError(msg)
    return hooks


def remove(*, hooks: JsonObject, records: list[JsonValue]) -> JsonObject:
    """Remove one recorded registration at a time, never a whole mixed group.

    Args:
        hooks: Existing validated native hooks.
        records: Owned event/entry pairs from the manager's receipt.

    Returns:
        Independent native map with only owned commands removed.

    """
    result: JsonObject = deepcopy(x=hooks)
    for record in records:
        if not isinstance(record, dict):
            continue
        event: JsonValue = record.get("event")
        owned: JsonValue = record.get("entry")
        if not isinstance(event, str) or not isinstance(owned, dict):
            continue
        entries: JsonValue = result.get(event)
        if not isinstance(entries, list):
            continue
        _remove_one(entries=entries, owned=owned)
        if not entries:
            _ = result.pop(event, None)
    return result


def legacy_records(*, hooks: JsonObject, flag: str) -> list[JsonValue]:
    """Recognize an explicitly requested legacy two-argument hook launcher.

    Args:
        hooks: Validated native event map.
        flag: Exact legacy hook argument supplied by the migrating consumer.

    Returns:
        Records for matching individual commands, including mixed groups.

    """
    records: list[JsonValue] = []
    for event, entries in hooks.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            children: JsonValue = entry.get("hooks", [entry])
            if not isinstance(children, list):
                continue
            for child in children:
                if not isinstance(child, dict):
                    continue
                if not _legacy(command=child.get("command"), flag=flag):
                    continue
                owned: JsonObject = deepcopy(x=entry)
                if "hooks" in entry:
                    owned["hooks"] = [deepcopy(x=child)]
                records.append({"event": event, "entry": owned})
    return records


def _remove_one(*, entries: list[JsonValue], owned: JsonObject) -> None:
    """Remove an exact command or its member of a matching native group.

    Args:
        entries: Event entries to modify in place.
        owned: Previously recorded native command or group.

    """
    for index, entry in enumerate(iterable=entries):
        if not isinstance(entry, dict):
            continue
        if entry == owned:
            del entries[index]
            return
        children: JsonValue = entry.get("hooks")
        original: JsonValue = owned.get("hooks")
        if (
            isinstance(children, list)
            and isinstance(original, list)
            and entry.get("matcher") == owned.get("matcher")
            and len(original) == 1
            and original[0] in children
        ):
            children.remove(original[0])
            if not children:
                del entries[index]
            return


def _legacy(*, command: JsonValue, flag: str) -> bool:
    """Match only the exact legacy argument, never shell text substrings.

    Args:
        command: Untrusted native configuration field.
        flag: Explicit migration flag.

    Returns:
        Whether this is a simple two-argument legacy launcher.

    """
    if not isinstance(command, str):
        return False
    try:
        parts: list[str] = split(s=command)
    except ValueError:
        return False
    return len(parts) == Constants.legacy_arguments and parts[-1] == flag
