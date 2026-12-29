# Copyright (c) 2026 Project contributors.
"""Install, configure and uninstall tools and plugins with reversible steps."""

from __future__ import annotations

from typing import Final

from .product import Product

__version__: Final[str] = Product.version
__all__: tuple[str, ...] = ("Product", "__version__")
