"""Manage native agent hooks independently of their consumers."""

from .manager import HookManager
from .models import HookSpec, JsonObject, JsonValue, Provider
from .providers import event_name, provider

__version__: str = "0.1.0"
__all__: list[str] = [
    "HookManager",
    "HookSpec",
    "JsonObject",
    "JsonValue",
    "Provider",
    "__version__",
    "event_name",
    "provider",
]
