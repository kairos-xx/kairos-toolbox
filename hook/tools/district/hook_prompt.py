# Copyright (c) 2026 Project contributors.
"""Generate the session-start identity prompt through QRpen."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, final

from district.product import state_directory
from district.public_link import PublicSessionLink, session_link
from hook_shipyard.templates import render_template
from qrpen import ExportOptions, OutputFormat, QrApi, QrArtifact, QrRequest
from qrpen.config import QrpenConfig, QrpenValue

if TYPE_CHECKING:
    from district.models import SessionEntry


@final
class HookPrompt:
    """Render the compact District identity shown when an agent starts."""

    @classmethod
    def render(cls, *, home: Path, entry: SessionEntry) -> str:
        """Return QRpen hook output carrying the reserved District identity.

        Args:
            home: Home directory owning District's private state.
            entry: Hook-backed session reserved before a shell exists.

        Returns:
            Agent instruction containing a scannable identity block.

        """
        config: QrpenConfig = QrpenConfig.load(
            start=Path(entry.workspace or entry.cwd),
        )
        surface: str = entry.surface or "agent"
        settings: dict[str, QrpenValue] = config.calibrated(
            mode=OutputFormat.hook.value,
            agent=entry.agent,
            context=(
                surface
                if f"{entry.agent}.{surface}" in config.calibrations
                else "agent"
            ),
        )
        raw_ratio: QrpenValue = settings.get("ratio", 2.6)
        ratio: float = (
            float(raw_ratio) if isinstance(raw_ratio, int | float) else 2.6
        )
        address: str = entry.address
        uri: str = f"district://session/v1/{address}"
        public: PublicSessionLink | None = session_link(
            home=home,
            session_id=address,
        )
        qr_content: str = public.url if public is not None else uri
        public_instruction: str = ""
        if public is not None:
            public_instruction = (
                render_template(
                    package="hook.tools.district",
                    name="public-link.tmd",
                    values={"url": public.url},
                )
                + "\n"
            )
            if public.short_url != public.url:
                public_instruction += (
                    render_template(
                        package="hook.tools.district",
                        name="short-link.tmd",
                        values={"url": public.short_url},
                    )
                    + "\n"
                )
        request: QrRequest = QrRequest(
            content=qr_content,
            instruction=render_template(
                package="hook.tools.district",
                name="session.tmd",
                values={
                    "uri": uri,
                    "address": address,
                    "public_instruction": public_instruction,
                },
            ),
        )
        if settings.get("presentation") == "image":
            return cls._image(home=home, entry=entry, request=request)
        artifact: QrArtifact = QrApi.render_artifact(
            request=request,
            output_format=OutputFormat.hook,
            options=ExportOptions(ratio=ratio),
        )
        return str(object=artifact.content)

    @staticmethod
    def _image(*, home: Path, entry: SessionEntry, request: QrRequest) -> str:
        """Write a PNG and return an instruction to attach it inline.

        Args:
            home: Home directory owning District's private state.
            entry: Session whose QR image is being generated.
            request: QRpen request containing the session address.

        Returns:
            Session-start instruction naming the private PNG path.

        Raises:
            TypeError: When QRpen does not return PNG bytes.

        """
        artifact: QrArtifact = QrApi.render_artifact(
            request=request,
            output_format=OutputFormat.png,
            options=ExportOptions(border=4, scale=12),
        )
        if not isinstance(artifact.content, bytes):
            msg: str = "QRpen PNG rendering did not return bytes"
            raise TypeError(msg)
        directory: Path = state_directory(home=home) / "qr"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path: Path = directory / f"session-{entry.id}.png"
        temporary: Path = path.with_suffix(suffix=".tmp")
        _ = temporary.write_bytes(data=artifact.content)
        temporary.chmod(mode=0o600)
        _ = temporary.replace(target=path)
        return render_template(
            package="hook.tools.district",
            name="session-image.tmd",
            values={
                "path": str(object=path),
                "instruction": request.instruction or "",
            },
        )
