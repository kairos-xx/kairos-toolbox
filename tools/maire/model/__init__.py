# Copyright (c) 2026 Project contributors.
"""The data model shared by every layer of maire."""

from __future__ import annotations

from .answers import Answers, AnswerValue
from .receipt import Effect, Receipt, ReceiptSchemaError
from .request import (
    DependencySpec,
    InstallManifestError,
    InstallRequest,
    Scope,
)

__all__: list[str] = [
    "AnswerValue",
    "Answers",
    "DependencySpec",
    "Effect",
    "InstallManifestError",
    "InstallRequest",
    "Receipt",
    "ReceiptSchemaError",
    "Scope",
]
