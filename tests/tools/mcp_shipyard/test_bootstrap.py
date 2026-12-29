"""Verify scoped bootstrap integrity and reject unsafe download targets."""

from hashlib import sha256

import pytest

from tests.tools.stationer.helpers import check, expect
from tools.district_lite.bootstrap import (
    build_client,
    build_script,
    client_digest,
)


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/client.pyz",
        "--config=/tmp/options",
        "http://remote.example/client.pyz",
        "https://user:password@example.com/client.pyz",
        "https://example.com/client.pyz#fragment",
        "https://example.com/client.pyz\n--insecure",
    ],
)
def test_bootstrap_rejects_unsafe_targets(url: str) -> None:
    """An installer never accepts options, credentials, or remote HTTP.

    Args:
        url: Adversarial download location.

    """
    with pytest.raises(expected_exception=ValueError, match="Bootstrap URL"):
        _ = build_script(env_id="sample", archive_url=url)


def test_client_hash_matches_reproducible_archive() -> None:
    """Independent endpoint builds produce exactly the signed digest bytes."""
    archive: bytes = build_client(preset={"env_id": "sample"})
    expect(actual=build_client(preset={"env_id": "sample"}), expected=archive)
    digest: str = client_digest(preset={"env_id": "sample"})
    expect(actual=digest, expected=sha256(data=archive).hexdigest())
    script: str = build_script(
        env_id="sample",
        archive_url="https://example.com/client.pyz",
        digest=digest,
    )
    check(condition=digest in script, reason="integrity check missing")
    check(condition=" -- https://" in script, reason="URL option injection")
    check(
        condition=script.index("sha256") < script.index('python3 "$dir/'),
        reason="client executed before integrity verification",
    )


def test_bootstrap_rejects_malformed_digest() -> None:
    """Shell syntax cannot enter the expected artifact checksum."""
    with pytest.raises(expected_exception=ValueError, match="SHA-256"):
        _ = build_script(
            env_id="sample",
            archive_url="https://example.com",
            digest=";id",
        )
