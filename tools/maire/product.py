# Copyright (c) 2026 Project contributors.
"""Central maire product identity."""

from __future__ import annotations

from typing import Final, final


@final
class Product:
    """Define stable maire product identity.

    Attributes:
        name: Human-readable product name.
        version: Product release version.
        command: Public command name.
        module: Python module used by launchers.

    """

    name: Final[str] = "maire"
    version: Final[str] = "0.1.0"
    command: Final[str] = "maire"
    module: Final[str] = "maire"
