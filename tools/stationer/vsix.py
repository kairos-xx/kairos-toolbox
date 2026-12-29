"""Build deterministic editor extension archives without installing them."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from re import fullmatch
from sys import stdout
from tempfile import TemporaryDirectory
from typing import Final, cast, final
from xml.etree.ElementTree import Element, tostring
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)


@final
class Constants:
    """Bound metadata reads from externally supplied archives.

    Attributes:
        marker_bytes: Maximum freshness marker byte size.

    """

    marker_bytes: Final[int] = 4096


def build(*, project: Path, output: Path) -> tuple[Path, Path]:
    """Package a plugin's source and installable VSIX with stable metadata.

    Args:
        project: Plugin directory containing src/package.json.
        output: Explicit artifact directory, separate from source.

    Returns:
        Source ZIP and VSIX paths, respectively.

    Raises:
        TypeError: When the manifest is not an object.
        ValueError: When metadata or source paths cannot be packaged safely.

    """
    source: Path = project.resolve() / "src"
    raw: JsonValue = cast(
        typ="JsonValue",
        val=loads(s=(source / "package.json").read_text(encoding="utf-8")),
    )
    if not isinstance(raw, dict):
        msg: str = "Extension manifest must be an object"
        raise TypeError(msg)
    manifest: dict[str, str] = {
        key: value for key, value in raw.items() if isinstance(value, str)
    }
    name: str = manifest.get("name", "")
    version: str = manifest.get("version", "")
    if (
        fullmatch(pattern=r"[a-z0-9][a-z0-9-]*", string=name) is None
        or fullmatch(
            pattern=r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?",
            string=version,
        )
        is None
        or not manifest.get("publisher")
    ):
        msg = "Extension requires a safe name, version and publisher"
        raise ValueError(msg)
    payload: dict[str, bytes] = _payload(source=source)
    runtime: dict[str, bytes] = _runtime(payload=payload)
    runtime["extension/.shipyard-source.json"] = dumps(
        obj={
            "schema_version": 1,
            "source_sha256": _digest(payload=payload),
            "builder_sha256": sha256(
                data=Path(__file__).read_bytes(),
            ).hexdigest(),
        },
        sort_keys=True,
    ).encode(encoding="utf-8")
    runtime["extension.vsixmanifest"] = _manifest(manifest=manifest)
    runtime["[Content_Types].xml"] = _content_types(payload=payload)
    output.mkdir(parents=True, exist_ok=True)
    archive: Path = output / f"{name}-{version}-src.zip"
    extension: Path = output / f"{name}-{version}.vsix"
    with TemporaryDirectory(prefix="vsix-build-", dir=output) as directory:
        for target, entries in ((archive, payload), (extension, runtime)):
            staged: Path = Path(directory) / target.name
            with ZipFile(file=staged, mode="w") as bundle:
                for member, data in sorted(entries.items()):
                    info: ZipInfo = ZipInfo(
                        filename=member,
                        date_time=(1980, 1, 1, 0, 0, 0),
                    )
                    info.create_system = 3
                    info.external_attr = (
                        0o100000 | _mode(source=source, member=member)
                    ) << 16
                    info.compress_type = ZIP_DEFLATED
                    bundle.writestr(zinfo_or_arcname=info, data=data)
            _ = staged.replace(target=target)
    return archive, extension


def is_current(*, project: Path, archive: Path) -> bool | None:
    """Compare source contents, builder identity and actual packaged bytes.

    Args:
        project: Plugin source root, when present.
        archive: Selected existing VSIX.

    Returns:
        True when current, False when stale, None without available source.

    """
    source: Path = project / "src"
    if not source.is_dir():
        return None
    payload: dict[str, bytes] = _payload(source=source)
    expected: dict[str, bytes] = _runtime(payload=payload)
    try:
        with ZipFile(file=archive) as bundle:
            marker: str = "extension/.shipyard-source.json"
            if bundle.getinfo(name=marker).file_size > Constants.marker_bytes:
                return False
            raw: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=bundle.read(name=marker)),
            )
            if not isinstance(raw, dict) or raw != {
                "schema_version": 1,
                "source_sha256": _digest(payload=payload),
                "builder_sha256": sha256(
                    data=Path(__file__).read_bytes(),
                ).hexdigest(),
            }:
                return False
            names: list[str] = bundle.namelist()
            if len(names) != len(set(names)) or {
                name for name in names if name.startswith("extension/")
            } != set(expected) | {marker}:
                return False
            return all(
                bundle.getinfo(name=name).file_size == len(data)
                and bundle.read(name=name) == data
                and (bundle.getinfo(name=name).external_attr >> 16) & 0o777
                == _mode(source=source, member=name)
                for name, data in expected.items()
            )
    except (KeyError, ValueError, BadZipFile):
        return False


def _payload(*, source: Path) -> dict[str, bytes]:
    """Collect deterministic source inputs without caches or private dotfiles.

    Args:
        source: Source tree to collect.

    Returns:
        Sorted archive paths mapped to literal source contents.

    Raises:
        ValueError: When symbolic links cross the source boundary.

    """
    payload: dict[str, bytes] = {}
    for path in sorted(source.rglob(pattern="*")):
        relative: Path = path.relative_to(source)
        if any(
            part.startswith(".")
            or part in {"node_modules", "__pycache__", "vsix", "artifacts"}
            for part in relative.parts
        ):
            continue
        if path.is_symlink():
            msg: str = "Extension packaging refuses symbolic links"
            raise ValueError(msg)
        if path.is_file():
            payload[relative.as_posix()] = path.read_bytes()
    return payload


def _mode(*, source: Path, member: str) -> int:
    """Preserve source file permissions without importing ownership metadata.

    Args:
        source: Plugin source tree.
        member: Source or VSIX extension member name.

    Returns:
        Source permission bits or read-only metadata defaults.

    """
    path: Path = source / member.removeprefix("extension/")
    return path.stat().st_mode & 0o777 if path.is_file() else 0o644


def _runtime(*, payload: dict[str, bytes]) -> dict[str, bytes]:
    """Select installable source members without build or test programs.

    Args:
        payload: Complete source payload.

    Returns:
        VSIX extension members.

    """
    return {
        f"extension/{name}": data
        for name, data in payload.items()
        if name.split(sep="/", maxsplit=1)[0]
        not in {"tools", "test", "tests", "test_original"}
    }


def _digest(*, payload: dict[str, bytes]) -> str:
    """Hash paths and content hashes without relying on modification times.

    Args:
        payload: Source paths and bytes.

    Returns:
        SHA-256 of the canonical source content manifest.

    """
    return sha256(
        data=dumps(
            obj={
                name: sha256(data=data).hexdigest()
                for name, data in sorted(payload.items())
            },
            sort_keys=True,
        ).encode(encoding="utf-8"),
    ).hexdigest()


def _child(
    *,
    parent: Element,
    tag: str,
    attrib: dict[str, str] | None = None,
) -> Element:
    """Append a typed XML child using the native positional-only API.

    Args:
        parent: Owning XML element.
        tag: Child tag name.
        attrib: Optional escaped XML attributes.

    Returns:
        Newly appended child.

    """
    child: Element = Element(tag, attrib=attrib or {})
    parent.append(child)
    return child


def _manifest(*, manifest: dict[str, str]) -> bytes:
    """Encode manifest text with XML escaping.

    Args:
        manifest: Validated extension metadata.

    Returns:
        VSIX metadata XML.

    """
    root: Element = Element(
        "PackageManifest",
        attrib={
            "Version": "2.0.0",
            "xmlns": "http://schemas.microsoft.com/developer/vsx-schema/2011",
        },
    )
    metadata: Element = _child(parent=root, tag="Metadata")
    _ = _child(
        parent=metadata,
        tag="Identity",
        attrib={
            "Language": "en-US",
            "Id": manifest["name"],
            "Version": manifest["version"],
            "Publisher": manifest["publisher"],
        },
    )
    _child(parent=metadata, tag="DisplayName").text = manifest.get(
        "displayName",
        manifest["name"],
    )
    _child(parent=metadata, tag="Description").text = manifest.get(
        "description",
        "",
    )
    installation: Element = _child(parent=root, tag="Installation")
    _ = _child(
        parent=installation,
        tag="InstallationTarget",
        attrib={"Id": "Microsoft.VisualStudio.Code"},
    )
    _ = _child(parent=root, tag="Dependencies")
    assets: Element = _child(parent=root, tag="Assets")
    _ = _child(
        parent=assets,
        tag="Asset",
        attrib={
            "Type": "Microsoft.VisualStudio.Code.Manifest",
            "Path": "extension/package.json",
            "Addressable": "true",
        },
    )
    return tostring(element=root, encoding="utf-8", xml_declaration=True)


def _content_types(*, payload: dict[str, bytes]) -> bytes:
    """Declare every packaged file type for the VSIX container.

    Args:
        payload: Source member names and contents.

    Returns:
        Content type XML.

    """
    root: Element = Element(
        "Types",
        attrib={
            "xmlns": "http://schemas.openxmlformats.org/package/2006/content-types",
        },
    )
    types: dict[str, str] = {
        "vsixmanifest": "text/xml",
        "json": "application/json",
        "js": "application/javascript",
        "mjs": "application/javascript",
        "css": "text/css",
        "html": "text/html",
        "svg": "image/svg+xml",
        "md": "text/markdown",
        "png": "image/png",
    }
    extensions: set[str] = {
        Path(member).suffix.removeprefix(".") for member in payload
    } | {"vsixmanifest"}
    for extension in sorted(extensions - {""}):
        _ = _child(
            parent=root,
            tag="Default",
            attrib={
                "Extension": extension,
                "ContentType": types.get(
                    extension,
                    "application/octet-stream",
                ),
            },
        )
    return tostring(element=root, encoding="utf-8", xml_declaration=True)


def main() -> int:
    """Build archives using explicit source and destination paths.

    Returns:
        Zero after building/current verification; three for a stale package.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    _ = parser.add_argument("--project", required=True, type=Path)
    _ = parser.add_argument("--output", type=Path)
    _ = parser.add_argument("--verify", type=Path)
    args: Namespace = parser.parse_args()
    if args.verify is not None:
        current: bool | None = is_current(
            project=args.project,
            archive=args.verify,
        )
        if current is None:
            _ = stdout.write(
                "Source unavailable; package freshness unverified.\n",
            )
        return 3 if current is False else 0
    if args.output is None:
        parser.error(message="--output is required when building")
    for artifact in build(project=args.project, output=args.output):
        _ = stdout.write(f"{artifact}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
