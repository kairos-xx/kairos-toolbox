# Copyright (c) 2026 Project contributors.
"""Reversible install actions, their runner and the targets they act on."""

from __future__ import annotations

from tools.maire.actions.alias import CreateAlias
from tools.maire.actions.base import Action, ActionError, Context, Target
from tools.maire.actions.host import HostTarget
from tools.maire.actions.install import install, standard_actions, uninstall
from tools.maire.actions.place_payload import PlacePayload
from tools.maire.actions.runner import Runner

__all__: list[str] = [
    "Action",
    "ActionError",
    "Context",
    "CreateAlias",
    "HostTarget",
    "PlacePayload",
    "Runner",
    "Target",
    "install",
    "standard_actions",
    "uninstall",
]
