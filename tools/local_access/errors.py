# Copyright (c) 2026 Project contributors.
"""Typed errors shared by every local-access component."""

from __future__ import annotations


class LocalAccessError(ValueError):
    """Report an invalid policy, listener address or guarded endpoint."""
