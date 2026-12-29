"""Environment diagnostics."""

from __future__ import annotations

from dataclasses import asdict
from platform import platform
from sys import version
from typing import TYPE_CHECKING, final

from tools.stationer.portable.toolchains import Toolchains

if TYPE_CHECKING:
    from tools.stationer.portable.json_types import JSONObject


@final
class Doctor:
    """Report runtime and toolchain readiness."""

    @staticmethod
    def report() -> JSONObject:
        """Return machine-readable diagnostic information.

        Returns:
            Runtime, platform, and toolchain diagnostics.

        """
        return {
            "python": version.split()[0],
            "platform": platform(),
            "toolchains": [asdict(obj=item) for item in Toolchains.statuses()],
        }
