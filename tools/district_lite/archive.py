# Copyright (c) 2026 Project contributors.
"""Build the ``district-lite.pyz`` zipapp environments run jobs through.

The lite shell is standard-library only, so its archive is the package
sources plus an entry point, built with deterministic ZIP metadata. Building
is atomic: the archive appears at its destination complete or not at all.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from shutil import copy2
from tempfile import TemporaryDirectory
from textwrap import dedent
from typing import TYPE_CHECKING, Final, final
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from tools import district_lite

if TYPE_CHECKING:
    from collections.abc import Mapping


@final
class Constants:
    """Fixed values of the archive builder.

    Attributes:
        entry: Source of the archive's ``__main__`` module.
        package: Package path of the lite sources inside the archive.
        zip_epoch: Stable archive timestamp for deterministic builds.

    """

    entry: Final[str] = dedent(
        text="""\
    from sys import exit as leave
    from tools.district_lite.__main__ import main
    leave(main())
    """,
    )
    package: Final[str] = "tools/district_lite"
    zip_epoch: Final[tuple[int, int, int, int, int, int]] = (
        1980,
        1,
        1,
        0,
        0,
        0,
    )


def build_lite_archive(
    *,
    destination: Path,
    entry: str = Constants.entry,
    extras: Mapping[str, bytes] | None = None,
) -> Path:
    """Build the archive from the repository's lite sources.

    Args:
        destination: Where the finished ``.pyz`` is placed.
        entry: Source of the archive's ``__main__`` module.
        extras: Additional files, by relative path, placed at the archive
            root, for example a preset the entry point reads.

    Returns:
        The destination path.

    Raises:
        ValueError: When an extra path escapes the archive root.

    """
    sources: Path = Path(district_lite.__file__).parent
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as scratch:
        stage: Path = Path(scratch) / "stage"
        package: Path = stage / Constants.package
        package.mkdir(parents=True)
        _ = (stage / "tools" / "__init__.py").write_text(
            data="",
            encoding="utf-8",
        )
        for module in sorted(sources.glob(pattern="*.py")):
            _ = copy2(src=module, dst=package / module.name)
        _ = (stage / "__main__.py").write_text(data=entry, encoding="utf-8")
        for relative, content in (extras or {}).items():
            member: PurePosixPath = PurePosixPath(relative)
            if (
                member.is_absolute()
                or ".." in member.parts
                or "\\" in relative
                or ":" in relative
                or not member.parts
            ):
                msg: str = "Archive extras must stay below the archive root"
                raise ValueError(msg)
            target: Path = stage / relative
            if target.exists():
                msg = "Archive extras cannot replace executable sources"
                raise ValueError(msg)
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = target.write_bytes(data=content)
        built: Path = Path(scratch) / "lite.pyz"
        with ZipFile(
            file=built,
            mode="w",
            compression=ZIP_DEFLATED,
        ) as archive:
            member_path: Path
            for member_path in sorted(stage.rglob(pattern="*")):
                if not member_path.is_file():
                    continue
                info: ZipInfo = ZipInfo(
                    filename=member_path.relative_to(stage).as_posix(),
                    date_time=Constants.zip_epoch,
                )
                info.compress_type = ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o644 << 16
                archive.writestr(
                    zinfo_or_arcname=info,
                    data=member_path.read_bytes(),
                )
        _ = built.replace(target=destination)
    return destination
