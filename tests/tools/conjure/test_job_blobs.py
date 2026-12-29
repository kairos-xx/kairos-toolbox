"""Tests for local and S3-compatible blob storage."""

from __future__ import annotations

from io import BytesIO
from typing import TYPE_CHECKING

import pytest

from tools.conjure.job_blobs import (
    BlobError,
    BlobStore,
    LocalBlobStore,
    S3BlobStore,
)

from .helpers import expect

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from tools.conjure.job_blobs import S3Field


class FakeS3:
    """In-memory stand-in for an S3 client."""

    def __init__(self) -> None:
        """Start empty."""
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, **parameters: str | bytes) -> Mapping[str, S3Field]:
        """Store an object.

        Args:
            **parameters: ``Bucket``, ``Key`` and ``Body``.

        Returns:
            An empty response.

        """
        body: str | bytes = parameters["Body"]
        self.objects[
            (str(object=parameters["Bucket"]), str(object=parameters["Key"]))
        ] = body if isinstance(body, bytes) else b""
        return {}

    def get_object(self, **parameters: str) -> Mapping[str, S3Field]:
        """Fetch an object.

        Args:
            **parameters: ``Bucket`` and ``Key``.

        Returns:
            A response with a readable ``Body``, or none when absent.

        """
        found: bytes | None = self.objects.get(
            (parameters["Bucket"], parameters["Key"]),
        )
        return {} if found is None else {"Body": BytesIO(initial_bytes=found)}

    def delete_object(self, **parameters: str) -> Mapping[str, S3Field]:
        """Remove an object.

        Args:
            **parameters: ``Bucket`` and ``Key``.

        Returns:
            An empty response.

        """
        _ = self.objects.pop((parameters["Bucket"], parameters["Key"]), None)
        return {}


@pytest.fixture(params=["local", "s3"])
def blobs(request: pytest.FixtureRequest, tmp_path: Path) -> BlobStore:
    """Provide each backend through the common protocol.

    Args:
        request: Fixture parameter.
        tmp_path: Isolated workspace.

    Returns:
        The backend under test.

    """
    if request.param == "local":
        return LocalBlobStore(root=tmp_path / "blobs")
    return S3BlobStore(client=FakeS3(), bucket="b", prefix="conjure/")


def test_round_trip_and_delete(blobs: BlobStore) -> None:
    """Stored bytes come back until deleted.

    Args:
        blobs: Backend under test.

    """
    blobs.put(key="job1/payload.zip", data=b"abc")
    expect(actual=blobs.get(key="job1/payload.zip"), expected=b"abc")
    blobs.delete(key="job1/payload.zip")
    blobs.delete(key="job1/payload.zip")
    with pytest.raises(expected_exception=BlobError, match="not found"):
        _ = blobs.get(key="job1/payload.zip")


@pytest.mark.parametrize(
    argnames="key",
    argvalues=["", "/abs", "../x", "a/../b", "a b", "a//b", "a/./b", "x" * 80],
)
def test_hostile_keys_are_rejected(blobs: BlobStore, key: str) -> None:
    """Keys cannot address anything outside the store.

    Args:
        blobs: Backend under test.
        key: Hostile key.

    """
    with pytest.raises(expected_exception=BlobError, match="Invalid"):
        blobs.put(key=key, data=b"x")


def test_s3_objects_are_namespaced_by_prefix() -> None:
    """The prefix and bucket are applied to every object name."""
    client: FakeS3 = FakeS3()
    S3BlobStore(client=client, bucket="b", prefix="p/").put(key="k", data=b"1")
    expect(actual=list(client.objects), expected=[("b", "p/k")])
