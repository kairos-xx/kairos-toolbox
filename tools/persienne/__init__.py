"""Persienne native QR popup package.

Runtime entry point:
    python -m tools.persienne

Implementation:
    tools/persienne/core.py

Native backend resources:
    tools/persienne/templates/windows.tps1
    tools/persienne/templates/macos.tjs
    tools/persienne/templates/linux.tsh

Full documentation:
    docs/tools/persienne/DOCS.md

Tests:
    tests/tools/persienne/test_persienne.py
"""

from tools.persienne.core import Corner, Link, PopupConfig, main

__all__: tuple[str, ...] = ("Corner", "Link", "PopupConfig", "main")
