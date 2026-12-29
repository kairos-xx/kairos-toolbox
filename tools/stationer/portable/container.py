"""Inspect, verify, and extract Stationer portable backend containers."""

from __future__ import annotations

from hashlib import sha256
from typing import TYPE_CHECKING, final

from tools.stationer.portable.errors import ContainerError
from tools.stationer.portable.format import Format

if TYPE_CHECKING:
    from _hashlib import HASH
    from pathlib import Path

    from tools.stationer.portable.models import ContainerResource


@final
class Container:
    """Represent an existing Stationer portable backend native container."""

    def __init__(
        self,
        *,
        path: Path,
        resources: tuple[ContainerResource, ...],
    ) -> None:
        """Initialize an authenticated container index.

        Args:
            path: Container path.
            resources: Validated resource index.

        """
        self.path: Path = path
        self.resources: tuple[ContainerResource, ...] = resources

    @classmethod
    def open(cls, *, path: Path) -> Container:
        """Open a Stationer portable backend container.

        Args:
            path: Native artifact carrying a container.

        Returns:
            The opened container.

        """
        resources, _, _ = Format.read(path=path)
        return cls(path=path, resources=resources)

    def verify(self) -> None:
        """Verify every embedded resource against its SHA-256.

        Raises:
            ContainerError: When a payload is truncated or its digest
                mismatches.

        """
        with self.path.open(mode="rb") as stream:
            for resource in self.resources:
                stream.seek(resource.offset)
                digest: HASH = sha256()
                remaining: int = resource.size
                while remaining:
                    chunk: bytes = stream.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        msg: str = f"Unexpected EOF: {resource.name}"
                        raise ContainerError(msg)
                    digest.update(chunk)
                    remaining -= len(chunk)
                if digest.hexdigest() != resource.sha256:
                    msg = f"SHA-256 mismatch: {resource.name}"
                    raise ContainerError(msg)

    def extract(
        self,
        *,
        destination: Path,
        name: str | None = None,
    ) -> tuple[Path, ...]:
        """Extract one resource or every resource.

        Args:
            destination: Output directory.
            name: Optional single resource name.

        Returns:
            The generated paths.

        Raises:
            ContainerError: When ``name`` is not embedded.

        """
        selected: tuple[ContainerResource, ...] = tuple(
            resource
            for resource in self.resources
            if name is None or resource.name == name
        )
        if name is not None and not selected:
            msg: str = f"Unknown resource: {name}"
            raise ContainerError(msg)
        destination.mkdir(parents=True, exist_ok=True)
        generated: list[Path] = []
        with self.path.open(mode="rb") as stream:
            for resource in selected:
                target: Path = destination / resource.name
                target.parent.mkdir(parents=True, exist_ok=True)
                stream.seek(resource.offset)
                target.write_bytes(data=stream.read(resource.size))
                if resource.executable:
                    target.chmod(mode=0o755)
                generated.append(target)
        return tuple(generated)
