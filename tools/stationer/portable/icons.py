"""PNG conversion for native application icons."""

from __future__ import annotations

from shutil import which
from subprocess import run
from typing import TYPE_CHECKING, Final, Literal, final

from PIL import Image

from tools.stationer.portable.errors import ToolchainError

if TYPE_CHECKING:
    from pathlib import Path


@final
class Icons:
    """Convert a canonical PNG icon.

    Attributes:
        min_icon_px: Smallest accepted icon edge in pixels.

    """

    min_icon_px: Final[int] = 256

    @classmethod
    def validate(cls, *, source: Path) -> None:
        """Validate source artwork.

        Args:
            source: Candidate icon.

        Raises:
            ValueError: When the icon is not a square PNG of at least the
                minimum size.

        """
        if source.suffix.lower() != ".png":
            msg: str = "Stationer portable backend icons must be PNG files."
            raise ValueError(msg)
        with Image.open(fp=source) as image:
            if image.width != image.height or image.width < cls.min_icon_px:
                msg = "Icon must be square and at least 256x256."
                raise ValueError(msg)

    @classmethod
    def ico(cls, *, source: Path, destination: Path) -> Path:
        """Create a Windows ICO.

        Args:
            source: Validated PNG icon.
            destination: Output icon path.

        Returns:
            The written path.

        """
        cls.validate(source=source)
        with Image.open(fp=source) as image:
            converted: Image.Image = image.convert(mode="RGBA")
            converted.save(
                fp=destination,
                format="ICO",
                sizes=tuple(
                    (size, size)
                    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)
                ),
            )
        return destination

    @classmethod
    def icns(cls, *, source: Path, destination: Path, work: Path) -> Path:
        """Create a macOS ICNS.

        Args:
            source: Validated PNG icon.
            destination: Output icon path.
            work: Scratch directory for the intermediate iconset.

        Returns:
            The written path.

        Raises:
            ToolchainError: When ``iconutil`` is unavailable.

        """
        cls.validate(source=source)
        iconutil: str | None = which(cmd="iconutil")
        if iconutil is None:
            msg: str = "iconutil is unavailable."
            raise ToolchainError(msg)
        iconset: Path = work / "Stationer portable backend.iconset"
        iconset.mkdir(parents=True, exist_ok=True)
        sizes: tuple[
            tuple[Literal[16], Literal[1], Literal["icon_16x16.png"]],
            tuple[Literal[16], Literal[2], Literal["icon_16x16@2x.png"]],
            tuple[Literal[32], Literal[1], Literal["icon_32x32.png"]],
            tuple[Literal[32], Literal[2], Literal["icon_32x32@2x.png"]],
            tuple[Literal[128], Literal[1], Literal["icon_128x128.png"]],
            tuple[Literal[128], Literal[2], Literal["icon_128x128@2x.png"]],
            tuple[Literal[256], Literal[1], Literal["icon_256x256.png"]],
            tuple[Literal[256], Literal[2], Literal["icon_256x256@2x.png"]],
            tuple[Literal[512], Literal[1], Literal["icon_512x512.png"]],
            tuple[Literal[512], Literal[2], Literal["icon_512x512@2x.png"]],
        ] = (
            (16, 1, "icon_16x16.png"),
            (16, 2, "icon_16x16@2x.png"),
            (32, 1, "icon_32x32.png"),
            (32, 2, "icon_32x32@2x.png"),
            (128, 1, "icon_128x128.png"),
            (128, 2, "icon_128x128@2x.png"),
            (256, 1, "icon_256x256.png"),
            (256, 2, "icon_256x256@2x.png"),
            (512, 1, "icon_512x512.png"),
            (512, 2, "icon_512x512@2x.png"),
        )
        with Image.open(fp=source) as image:
            converted: Image.Image = image.convert(mode="RGBA")
            for logical, scale, filename in sizes:
                pixels: int = logical * scale
                converted.resize(
                    size=(pixels, pixels),
                    resample=Image.Resampling.LANCZOS,
                ).save(fp=iconset / filename)
        run(
            args=[
                iconutil,
                "-c",
                "icns",
                str(object=iconset),
                "-o",
                str(object=destination),
            ],
            check=True,
        )
        return destination
