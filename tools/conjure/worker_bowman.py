"""Bowman-signed machine references and Conjure worker actions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from tools.bowman.security import NonceStore
from tools.bowman.uri import (
    SignedURIManager,
    SignedURIRequest,
    URIValue,
    URIValues,
)
from tools.conjure.qemu_workers import (
    WorkerRunOptions,
    worker_command,
    worker_download,
    worker_restore,
    worker_snapshot,
    worker_start,
    worker_stop,
    worker_upload,
    worker_use,
)

if TYPE_CHECKING:
    from tools.conjure.models import CommandResult
    from tools.conjure.qemu_images import Json
type WorkerBackend = Literal["qemu", "docker"]


class MachineAction(StrEnum):
    """Name signed actions exposed by the Conjure Bowman adapter.

    Attributes:
        use: Create, start or reuse a stable machine reference.
        start: Start an existing stopped worker.
        execute: Execute a command and capture its result.
        upload: Copy a host path into a worker.
        download: Copy a worker path to the host.
        snapshot: Save mutable worker state.
        restore: Restore a QEMU snapshot.
        stop: Stop or remove a worker.

    """

    use = "machine.use"
    start = "machine.start"
    execute = "machine.exec"
    upload = "machine.upload"
    download = "machine.download"
    snapshot = "machine.snapshot"
    restore = "machine.restore"
    stop = "machine.stop"


@dataclass(frozen=True, slots=True, kw_only=True)
class MachineRef:
    """Refer to one saved image and its stable worker name.

    Attributes:
        image: Saved image name.
        name: Stable managed-worker name.
        backend: QEMU or Docker runtime.

    """

    image: str
    name: str
    backend: WorkerBackend


@dataclass(frozen=True, slots=True, kw_only=True)
class BowmanActionResult:
    """Report one validated and executed machine action.

    Attributes:
        request: Validated replay-protected Bowman request.
        machine: Machine reference selected by the request.
        data: Serializable action result.

    """

    request: SignedURIRequest
    machine: MachineRef
    data: Json


class ConjureBowman:
    """Issue and execute signed, expiring Conjure machine actions."""

    _manager: SignedURIManager
    _images: Path

    def __init__(
        self,
        *,
        images: Path,
        key: bytes,
        audience: str,
        default_ttl: timedelta = timedelta(minutes=2),
    ) -> None:
        """Create the signed machine-action boundary.

        Args:
            images: Conjure images and worker-state workspace.
            key: HMAC signing key supplied by the caller.
            audience: Host or agent identifier authorized to execute actions.
            default_ttl: Default action-URI lifetime.

        Raises:
            ValueError: When the signing key or audience is empty.

        """
        if not key or not audience:
            msg: str = "Bowman key and audience must not be empty"
            raise ValueError(msg)
        self._images = images.expanduser().resolve()
        self._manager = SignedURIManager(
            scheme="conjure",
            issuer="conjure",
            audience=audience,
            key=key,
            nonces=NonceStore(),
            default_ttl=default_ttl,
        )

    def create_uri(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        arguments: URIValues | None = None,
        subject: str = "local-user",
        ttl: timedelta | None = None,
    ) -> str:
        """Create one signed machine reference and call to action.

        Args:
            machine: Saved image and stable worker identity.
            action: Worker action to authorize.
            arguments: Scalar action-specific operands.
            subject: Authenticated/local subject label.
            ttl: Optional validity duration.

        Returns:
            Signed, expiring and replay-protected ``conjure://`` URI.

        Raises:
            ValueError: When action arguments overwrite reference fields.

        """
        values: URIValues = {
            "image": machine.image,
            "name": machine.name,
            "backend": machine.backend,
        }
        for key, value in (arguments or {}).items():
            if key in values:
                msg: str = f"Reserved machine argument: {key}"
                raise ValueError(msg)
            values[key] = value
        return self._manager.create(
            operation=action.value,
            values=values,
            subject=subject,
            ttl=ttl,
        )

    def execute_uri(self, *, uri: str) -> BowmanActionResult:
        """Validate, consume and execute one signed machine action.

        Args:
            uri: Signed Bowman URI.

        Returns:
            Trusted request context and serialized action result.

        Raises:
            ValueError: When the operation or required operands are invalid.

        """
        request: SignedURIRequest = self._manager.validate(uri=uri)
        machine: MachineRef = self._machine(values=request.values)
        try:
            action: MachineAction = MachineAction(request.operation)
        except ValueError as error:
            msg: str = f"Unsupported Conjure action: {request.operation}"
            raise ValueError(msg) from error
        data: Json = self._execute(
            machine=machine,
            action=action,
            values=request.values,
        )
        return BowmanActionResult(request=request, machine=machine, data=data)

    @classmethod
    def _machine(cls, *, values: URIValues) -> MachineRef:
        """Decode a machine reference from Bowman values.

        Args:
            values: Validated scalar request values.

        Returns:
            Typed machine reference.

        Raises:
            ValueError: When a reference field is missing or invalid.

        """
        image: str = cls._required_text(values=values, name="image")
        name: str = cls._required_text(values=values, name="name")
        backend_text: str = cls._required_text(values=values, name="backend")
        if backend_text not in ("qemu", "docker"):
            msg: str = f"Unsupported worker backend: {backend_text}"
            raise ValueError(msg)
        backend: WorkerBackend = backend_text
        return MachineRef(image=image, name=name, backend=backend)

    @staticmethod
    def _required_text(*, values: URIValues, name: str) -> str:
        """Read one required non-empty string operand.

        Args:
            values: Bowman scalar values.
            name: Operand name.

        Returns:
            Non-empty string value.

        Raises:
            ValueError: When the operand is absent or not text.

        """
        value: URIValue = values.get(name)
        if not isinstance(value, str) or not value:
            msg: str = f"Missing Bowman action value: {name}"
            raise ValueError(msg)
        return value

    @staticmethod
    def _optional_text(*, values: URIValues, name: str) -> str | None:
        """Read one optional string operand.

        Args:
            values: Bowman scalar values.
            name: Operand name.

        Returns:
            String value or ``None``.

        Raises:
            TypeError: When a present operand is not text.

        """
        value: URIValue = values.get(name)
        if value is None:
            return None
        if not isinstance(value, str):
            msg: str = f"Bowman action value must be text: {name}"
            raise TypeError(msg)
        return value

    @staticmethod
    def _boolean(*, values: URIValues, name: str) -> bool:
        """Read an optional boolean operand, defaulting to false.

        Args:
            values: Bowman scalar values.
            name: Operand name.

        Returns:
            Boolean value.

        Raises:
            TypeError: When a present operand is not boolean.

        """
        value: URIValue = values.get(name, False)
        if not isinstance(value, bool):
            msg: str = f"Bowman action value must be boolean: {name}"
            raise TypeError(msg)
        return value

    def _execute(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        values: URIValues,
    ) -> Json:
        """Dispatch one validated machine action.

        Args:
            machine: Validated machine reference.
            action: Validated action.
            values: Validated scalar operands.

        Returns:
            Serializable action result.

        """
        if action in (MachineAction.use, MachineAction.start):
            return self._activation(
                machine=machine,
                action=action,
                values=values,
            )
        if action in (MachineAction.execute, MachineAction.upload):
            return self._command_or_upload(
                machine=machine,
                action=action,
                values=values,
            )
        if action in (MachineAction.download, MachineAction.snapshot):
            return self._download_or_snapshot(
                machine=machine,
                action=action,
                values=values,
            )
        if action is MachineAction.restore:
            return worker_restore(
                images=self._images,
                name=machine.name,
                snapshot=self._required_text(values=values, name="snapshot"),
            )
        remove: bool = self._boolean(values=values, name="remove")
        worker_stop(images=self._images, name=machine.name, remove=remove)
        return {"status": "removed" if remove else "stopped"}

    def _activation(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        values: URIValues,
    ) -> Json:
        """Create/reuse or start one worker.

        Args:
            machine: Validated machine reference.
            action: Activation action.
            values: Optional SSH key operand.

        Returns:
            Running worker state.

        """
        key_text: str | None = self._optional_text(values=values, name="key")
        key: Path | None = Path(key_text) if key_text is not None else None
        return (
            worker_use(
                images=self._images,
                image=machine.image,
                name=machine.name,
                backend=machine.backend,
                options=WorkerRunOptions(key=key),
            )
            if action is MachineAction.use
            else worker_start(images=self._images, name=machine.name, key=key)
        )

    def _command_or_upload(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        values: URIValues,
    ) -> Json:
        """Execute a command or upload a host path.

        Args:
            machine: Validated machine reference.
            action: Command or upload action.
            values: Required operation operands.

        Returns:
            Serialized command result or transfer status.

        """
        if action is MachineAction.execute:
            result: CommandResult = worker_command(
                images=self._images,
                name=machine.name,
                command=self._required_text(values=values, name="command"),
                check=self._boolean(values=values, name="check"),
            )
            return {
                "command": list(result.command),
                "return_code": result.return_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        worker_upload(
            images=self._images,
            name=machine.name,
            source=Path(self._required_text(values=values, name="source")),
            destination=self._required_text(values=values, name="destination"),
            recursive=self._boolean(values=values, name="recursive"),
        )
        return {"status": "uploaded"}

    def _download_or_snapshot(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        values: URIValues,
    ) -> Json:
        """Download a path or create one snapshot.

        Args:
            machine: Validated machine reference.
            action: Download or snapshot action.
            values: Required operation operands.

        Returns:
            Transfer status or snapshot metadata.

        """
        if action is MachineAction.snapshot:
            return worker_snapshot(
                images=self._images,
                name=machine.name,
                snapshot=self._required_text(values=values, name="snapshot"),
                replace=self._boolean(values=values, name="replace"),
            )
        worker_download(
            images=self._images,
            name=machine.name,
            source=self._required_text(values=values, name="source"),
            destination=Path(
                self._required_text(values=values, name="destination"),
            ),
            recursive=self._boolean(values=values, name="recursive"),
        )
        return {"status": "downloaded"}
