"""Version private ownership state separately from native host schemas."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .storage import load, save

if TYPE_CHECKING:
    from pathlib import Path

    from .models import JsonObject, JsonValue


def read(*, path: Path) -> JsonObject:
    """Read only the supported ownership format, refusing corrupt receipts.

    Args:
        path: Private ownership receipt.

    Returns:
        Consumer registrations, or an empty map for a new receipt.

    Raises:
        ValueError: When receipt version or records are unsupported.

    """
    data: JsonObject = load(path=path)
    if not data:
        return {}
    owners: JsonValue = data.get("owners")
    if (
        type(data.get("version")) is not int
        or data["version"] != 1
        or not isinstance(owners, dict)
    ):
        msg: str = "Unsupported hook ownership receipt format"
        raise ValueError(msg)
    for records in owners.values():
        if not isinstance(records, list) or any(
            not isinstance(record, dict)
            or not isinstance(record.get("event"), str)
            or not isinstance(record.get("entry"), dict)
            for record in records
        ):
            msg = "Invalid hook ownership registration"
            raise ValueError(msg)
    return owners


def write(*, path: Path, owners: JsonObject) -> None:
    """Persist versioned ownership intent with private atomic storage.

    Args:
        path: Private ownership receipt.
        owners: Consumer registrations to preserve.

    """
    save(path=path, data={"version": 1, "owners": owners})
