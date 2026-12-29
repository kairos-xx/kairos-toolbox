"""Blob storage for job payloads and artifacts, local or S3-compatible.

An API and its workers on different hosts share no filesystem, so payload and
artifact archives travel through a blob store. The S3 implementation takes an
injected client (``boto3.client("s3")`` fits), so this module imports no
cloud library.
"""

from __future__ import annotations

from re import fullmatch
from typing import TYPE_CHECKING, Final, Protocol, final, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class BlobError(ValueError):
    """Raised for an invalid key or a missing blob."""


@final
class Constants:
    """Fixed values of blob storage.

    Attributes:
        key_pattern: Shape of a permitted blob key.

    """

    key_pattern: Final[str] = (
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(/[A-Za-z0-9_.-]{1,64}){0,3}"
    )


def check_key(*, key: str) -> None:
    """Reject keys that could address anything but a plain object name.

    Args:
        key: Candidate blob key.

    Raises:
        BlobError: When the key is empty, absolute, climbs with ``..`` or
            uses characters outside the permitted set.

    """
    if fullmatch(pattern=Constants.key_pattern, string=key) is None or any(
        part in {".", ".."} for part in key.split(sep="/")
    ):
        msg: str = "Invalid blob key"
        raise BlobError(msg)


class BlobStore(Protocol):
    """Operations every blob backend offers."""

    def put(self, *, key: str, data: bytes) -> None:
        """Store bytes under a key.

        Args:
            key: Blob key.
            data: Content.

        """
        ...

    def get(self, *, key: str) -> bytes:
        """Read the bytes stored under a key.

        Args:
            key: Blob key.

        Returns:
            The content.

        """
        ...

    def delete(self, *, key: str) -> None:
        """Remove a key; removing a missing key is not an error.

        Args:
            key: Blob key.

        """
        ...


class LocalBlobStore:
    """Blob store backed by a directory."""

    def __init__(self, *, root: Path) -> None:
        """Create the store.

        Args:
            root: Directory that holds every blob.

        """
        self._root: Path = root

    def put(self, *, key: str, data: bytes) -> None:
        """Store bytes under a key.

        Args:
            key: Blob key.
            data: Content.

        """
        target: Path = self._path(key=key)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_bytes(data=data)

    def get(self, *, key: str) -> bytes:
        """Read the bytes stored under a key.

        Args:
            key: Blob key.

        Returns:
            The content.

        Raises:
            BlobError: When the key is invalid or absent.

        """
        target: Path = self._path(key=key)
        if not target.is_file():
            msg: str = "Blob not found"
            raise BlobError(msg)
        return target.read_bytes()

    def delete(self, *, key: str) -> None:
        """Remove a key.

        Args:
            key: Blob key.

        """
        self._path(key=key).unlink(missing_ok=True)

    def _path(self, *, key: str) -> Path:
        """Resolve a validated key inside the root.

        Args:
            key: Blob key.

        Returns:
            The file path.

        """
        check_key(key=key)
        return self._root.joinpath(*key.split(sep="/"))


@runtime_checkable
class Readable(Protocol):
    """A streaming body that can be read to the end."""

    def read(self) -> bytes:
        """Return all remaining bytes.

        Returns:
            The rest of the body.

        """
        ...


type S3Field = (
    str | int | Readable | Mapping[str, str | int | Mapping[str, str]]
)


class S3Client(Protocol):
    """The slice of an S3 client the blob store uses.

    Parameters are passed as keywords (``Bucket``, ``Key``, ``Body``), the
    spelling ``boto3`` expects.
    """

    def put_object(self, **parameters: str | bytes) -> Mapping[str, S3Field]:
        """Upload an object.

        Args:
            **parameters: ``Bucket``, ``Key`` and ``Body``.

        Returns:
            The service response.

        """
        ...

    def get_object(self, **parameters: str) -> Mapping[str, S3Field]:
        """Download an object.

        Args:
            **parameters: ``Bucket`` and ``Key``.

        Returns:
            The response, whose ``Body`` is readable when the key exists.

        """
        ...

    def delete_object(self, **parameters: str) -> Mapping[str, S3Field]:
        """Delete an object.

        Args:
            **parameters: ``Bucket`` and ``Key``.

        Returns:
            The service response.

        """
        ...


class S3BlobStore:
    """Blob store on an S3-compatible bucket."""

    def __init__(
        self,
        *,
        client: S3Client,
        bucket: str,
        prefix: str = "",
    ) -> None:
        """Create the store.

        Args:
            client: S3 client, for example ``boto3.client("s3")``.
            bucket: Bucket that holds the blobs.
            prefix: Key prefix that namespaces this deployment.

        """
        self._client: S3Client = client
        self._bucket: str = bucket
        self._prefix: str = prefix

    def put(self, *, key: str, data: bytes) -> None:
        """Store bytes under a key.

        Args:
            key: Blob key.
            data: Content.

        """
        _ = self._client.put_object(
            Bucket=self._bucket,
            Key=self._name(key=key),
            Body=data,
        )

    def get(self, *, key: str) -> bytes:
        """Read the bytes stored under a key.

        Args:
            key: Blob key.

        Returns:
            The content.

        Raises:
            BlobError: When the response carries no readable body.

        """
        response: Mapping[str, S3Field] = self._client.get_object(
            Bucket=self._bucket,
            Key=self._name(key=key),
        )
        body: S3Field | None = response.get("Body")
        if not isinstance(body, Readable):
            msg: str = "Blob not found"
            raise BlobError(msg)
        return body.read()

    def delete(self, *, key: str) -> None:
        """Remove a key.

        Args:
            key: Blob key.

        """
        _ = self._client.delete_object(
            Bucket=self._bucket,
            Key=self._name(key=key),
        )

    def _name(self, *, key: str) -> str:
        """Validate a key and apply the prefix.

        Args:
            key: Blob key.

        Returns:
            The full object name.

        """
        check_key(key=key)
        return f"{self._prefix}{key}"
