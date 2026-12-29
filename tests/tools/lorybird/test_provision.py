# Copyright (c) 2026
"""Exercise offline manifest, archive and command boundaries without a VM."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from json import dumps
from tarfile import SYMTYPE, TarInfo
from tarfile import open as tar_open
from typing import TYPE_CHECKING, Final

import pytest

from tools.lorybird.native.provision import provision

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

PAYLOAD: Final[bytes] = b"fixture"
DIGEST: Final[str] = sha256(data=PAYLOAD).hexdigest()
EXPANSION: Final[int] = 64


def fixture_manifest(
    *,
    root: Path,
    artifact_row: dict[str, object] | None = None,
) -> dict[str, object]:
    """Write one minimal synthetic artifact and return its manifest.

    Args:
        root: Isolated test directory.
        artifact_row: Optional field overrides for negative controls.

    Returns:
        Synthetic manifest, not vendor provenance.

    """
    (root / "wheels.tar").write_bytes(data=PAYLOAD)
    artifact: dict[str, object] = {
        "kind": "wheels",
        "file": "wheels.tar",
        "source": "https://example.invalid/fixture",
        "sha256": DIGEST,
        "bytes": len(PAYLOAD),
        "expanded_bytes": EXPANSION,
        "license": "synthetic fixture only",
        "license_reviewed": True,
    }
    artifact.update(artifact_row or {})
    return {
        "schema": "lorybird-provision/v1",
        "target": "macos-arm64",
        "profile": "minimal",
        "versions": {"python": "3.13.9", "uv": "0.1.0"},
        "artifacts": [artifact],
    }


def write_manifest(*, root: Path, payload: dict[str, object]) -> str:
    """Write the exact synthetic manifest and calculate its identity.

    Args:
        root: Isolated cache.
        payload: Fixture data.

    Returns:
        Expected manifest SHA256.

    """
    raw: bytes = dumps(obj=payload, sort_keys=True).encode()
    (root / "manifest.json").write_bytes(data=raw)
    return sha256(data=raw).hexdigest()


def test_valid_manifest(tmp_path: Path) -> None:
    """Accept an exact synthetic pin, preserving its digest and byte budget.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve()
    expected: str = write_manifest(
        root=root,
        payload=fixture_manifest(root=root),
    )
    manifest: provision.Manifest = provision.load(root=root, profile="minimal")
    if (
        manifest.digest != expected
        or manifest.profile != "minimal"
        or manifest.versions != {"python": "3.13.9", "uv": "0.1.0"}
        or manifest.expansion != EXPANSION
        or manifest.artifacts["wheels"].digest != DIGEST
    ):
        pytest.fail(reason="Manifest identity or budget changed.")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"bytes": True}, "byte count"),
        ({"bytes": 99}, "size/hash"),
        ({"sha256": "z" * 64}, "size/hash"),
        ({"license_reviewed": False}, "license"),
        ({"source": "http://example.invalid"}, "HTTPS"),
        ({"source": "https://user:pass@example.invalid"}, "HTTPS"),
        ({"file": "../escape"}, "artifact name"),
        ({"kind": "node"}, "Unexpected"),
    ],
)
def test_invalid_manifest(
    tmp_path: Path,
    overrides: dict[str, object],
    message: str,
) -> None:
    """Reject malformed or unauthorized artifact fields before installation.

    Args:
        message: Expected diagnostic or response text.
        overrides: Field replacements for the fixture.
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve()
    payload: dict[str, object] = fixture_manifest(
        root=root,
        artifact_row=overrides,
    )
    write_manifest(root=root, payload=payload)
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match=message,
    ):
        provision.load(root=root, profile="minimal")


def test_mutated_archive_hash(tmp_path: Path) -> None:
    """Reject a changed archive whose byte count remains identical.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve()
    write_manifest(root=root, payload=fixture_manifest(root=root))
    (root / "wheels.tar").write_bytes(data=b"corrupt")
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="size/hash",
    ):
        provision.load(root=root, profile="minimal")


def test_manifest_duplicate_kind(tmp_path: Path) -> None:
    """Reject duplicate artifact entries rather than overriding pins.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve()
    payload: dict[str, object] = fixture_manifest(root=root)
    artifact: dict[str, object] = {
        "kind": "wheels",
        "file": "wheels.tar",
        "source": "https://example.invalid",
        "sha256": DIGEST,
        "bytes": len(PAYLOAD),
        "expanded_bytes": 8,
        "license": "fixture",
        "license_reviewed": True,
    }
    payload["artifacts"] = [artifact, artifact]
    write_manifest(root=root, payload=payload)
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="duplicate",
    ):
        provision.load(root=root, profile="minimal")


def tar_fixture(*, path: Path, names: Sequence[str]) -> provision.Artifact:
    """Create one harmless synthetic tar and its actual archive digest.

    Args:
        path: New fixture tar location.
        names: Member paths to exercise.

    Returns:
        Exact synthetic archive descriptor.

    """
    with tar_open(name=path, mode="w") as archive:
        for name in names:
            member: TarInfo = TarInfo(name=name)
            member.size = len(PAYLOAD)
            archive.addfile(
                tarinfo=member,
                fileobj=BytesIO(initial_bytes=PAYLOAD),
            )
    return provision.Artifact(
        kind="wheels",
        path=path,
        digest=provision.sha(path=path),
        size=path.stat().st_size,
        expansion=64,
    )


def test_tar_exact_extraction(tmp_path: Path) -> None:
    """Extract actual pinned bytes into a new isolated directory.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    item: provision.Artifact = tar_fixture(
        path=tmp_path / "source.tar",
        names=["payload"],
    )
    output: Path = tmp_path / "output"
    provision.expand(item=item, destination=output)
    if (output / "payload").read_bytes() != PAYLOAD:
        pytest.fail(reason="Archive extraction altered the payload.")


def test_tar_escape_and_duplicate(tmp_path: Path) -> None:
    """Reject parent traversal and normalized duplicate member paths.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    for index, names in enumerate(
        iterable=(["../escape"], ["file", "./file"]),
    ):
        item: provision.Artifact = tar_fixture(
            path=tmp_path / f"source{index}.tar",
            names=names,
        )
        with pytest.raises(
            expected_exception=provision.ProvisionError,
            match="Unsafe",
        ):
            provision.expand(item=item, destination=tmp_path / f"out{index}")
    if (tmp_path / "escape").exists():
        pytest.fail(reason="Archive traversal escaped the destination.")


def test_symlink_ancestor() -> None:
    """Reject writes through an internal symlink ancestor."""
    link: TarInfo = TarInfo(name="alias")
    link.type = SYMTYPE
    link.linkname = "real"
    child: TarInfo = TarInfo(name="alias/payload")
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="symbolic link",
    ):
        provision.validate_members(members=[link, child], limit=64)


def test_expansion_budget() -> None:
    """Reject a member whose expansion exceeds the reviewed budget."""
    member: TarInfo = TarInfo(name="payload")
    member.size = 65
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="expansion budget",
    ):
        provision.validate_members(members=[member], limit=64)


@pytest.mark.parametrize(
    "contents",
    [
        "uv==0.1.0",
        "-r external.txt",
        "uv @ https://example.invalid/uv.whl",
        "-e ./local",
        "",
    ],
)
def test_offline_lock_rejects_network_and_unpinned(
    tmp_path: Path,
    contents: str,
) -> None:
    """Reject network and editable dependencies, options and missing hashes.

    Args:
        contents: Fixture content bytes or text.
        tmp_path: Pytest private temporary directory.

    """
    path: Path = tmp_path / "requirements.lock"
    path.write_text(data=contents, encoding="utf-8")
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="wheel pins",
    ):
        provision.validate_lock(path=path)


def test_offline_lock_accepts_exact_hash(tmp_path: Path) -> None:
    """Accept one explicit local wheel dependency with an exact checksum.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    path: Path = tmp_path / "requirements.lock"
    path.write_text(
        data=f"uv==0.1.0 --hash=sha256:{DIGEST}\n",
        encoding="utf-8",
    )
    provision.validate_lock(path=path)


def test_command_policy(tmp_path: Path) -> None:
    """Accept only exact recipe argv, never arbitrary shell or executable.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path / "edition"
    approved: tuple[str, ...] = (
        str(object=root / "venv/bin/python"),
        "-m",
        "pip",
        "--isolated",
        "check",
    )
    rejected: tuple[tuple[str, ...], ...] = (
        ("/usr/bin/git", "-c", "alias.x=!sh", "x"),
        ("/bin/sh", "-c", "false"),
        (str(object=root / "venv/bin/python"), "-c", "print('arbitrary')"),
    )
    if not provision.allowed_command(argv=approved, root=root):
        pytest.fail(reason="Exact pip check operation was rejected.")
    if any(
        provision.allowed_command(argv=argv, root=root) for argv in rejected
    ):
        pytest.fail(reason="Unexpected arbitrary guest executable accepted.")
    if not provision.allowed_command(
        argv=("/usr/bin/git", "--version"),
        root=None,
    ):
        pytest.fail(reason="Exact Git version operation was rejected.")


def test_duplicate_json_key(tmp_path: Path) -> None:
    """Reject ambiguous duplicate top-level keys, even identical values.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve()
    data: dict[str, object] = fixture_manifest(root=root)
    payload: str = dumps(obj=data)
    duplicate: str = '{"schema":"lorybird-provision/v1",' + payload[1:]
    (root / "manifest.json").write_text(data=duplicate, encoding="utf-8")
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="Duplicate JSON key",
    ):
        provision.load(root=root, profile="minimal")


def test_unknown_manifest_field(tmp_path: Path) -> None:
    """Reject unsupported manifest fields instead of silently ignoring them.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve()
    data: dict[str, object] = fixture_manifest(root=root)
    data["execute"] = "/bin/sh"
    write_manifest(root=root, payload=data)
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="schema",
    ):
        provision.load(root=root, profile="minimal")


def test_command_rejects_before_process_creation() -> None:
    """Reject arbitrary argv without touching a host process."""
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="not permitted",
    ):
        provision.command(argv=("/bin/sh", "-c", "false"))


def test_platform_guard_before_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse an unsupported OS without attempting any system probe.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    monkeypatch.setattr(target=provision, name="system", value=lambda: "Linux")
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="macOS guest",
    ):
        provision.require_guest()


def test_plan_has_no_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A synthetic authorized guest plan does not create an edition store.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """

    def allowed() -> None:
        """Represent a preapproved guest platform check in the fixture."""

    home: Path = tmp_path.resolve() / "home"
    home.mkdir()
    cache: Path = tmp_path.resolve() / "cache"
    cache.mkdir()
    write_manifest(root=cache, payload=fixture_manifest(root=cache))
    monkeypatch.setattr(target=provision, name="require_guest", value=allowed)
    monkeypatch.setattr(target=provision.Path, name="home", value=lambda: home)
    result: dict[str, provision.ManifestValue] = provision.provision(
        root=cache,
        profile="minimal",
        operation="plan",
    )
    if result["status"] != "PLAN" or (home / ".lorybird-toolchains").exists():
        pytest.fail(reason="Plan unexpectedly created an edition.")
