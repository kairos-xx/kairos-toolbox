"""Stationer portable-backend exceptions."""


class PortableError(Exception):
    """Base portable-backend failure."""


class ContainerError(PortableError):
    """Container format or integrity failure."""


class ToolchainError(PortableError):
    """Required native toolchain is unavailable."""
