"""Thin QRpen command-line adapter."""

from argparse import ArgumentParser, Namespace, RawDescriptionHelpFormatter
from dataclasses import asdict
from json import dumps
from pathlib import Path
from sys import argv
from sys import stdout as sys_stdout
from textwrap import dedent
from typing import TYPE_CHECKING, cast

from qrpen.api import QrApi
from qrpen.config import QrpenConfig, QrpenValue
from qrpen.engine import ErrorCorrection
from qrpen.models import (
    Constants,
    ExportOptions,
    OutputFormat,
    QrRequest,
    TerminalOptions,
)

if TYPE_CHECKING:
    from qrpen import QrArtifact, QrSize


def _print(*args: str) -> None:
    """Print arguments joined by commas and a newline.

    Args:
        args: Text fragments to print.

    """
    sys_stdout.write(",".join(args) + "\n")


class Cli:
    """Translate command-line arguments into public API calls."""

    @classmethod
    def run(cls, *, arguments: list[str] | None = None) -> int:
        """Parse arguments and produce the requested QR artifact.

        Args:
            arguments: Command-line arguments; defaults to
                ``argv``.

        Returns:
            Process exit status.

        Raises:
            SystemExit: If arguments are invalid or binary output lacks
                ``--output-file``.

        """
        parser: ArgumentParser = cls.parser()
        args: Namespace = parser.parse_args(args=arguments)
        if args.settings:
            _print(
                dumps(
                    obj={
                        "shared": QrpenConfig.load().shared,
                        "modes": QrpenConfig.load().modes,
                    },
                    indent=2,
                ),
            )
            return 0
        if args.content is None:
            parser.error(
                message="the following arguments are required: content",
            )
        args, request_defaults = cls._config(
            parser=parser,
            args=args,
            arguments=arguments,
        )
        request: QrRequest = QrRequest(
            content=args.content,
            instruction=args.instruction,
            error_correction=ErrorCorrection[
                str(object=request_defaults.get("error_correction", "medium"))
            ],
        )
        fmt: OutputFormat = OutputFormat(args.output_format)
        options: ExportOptions = ExportOptions(
            border=args.border,
            invert=args.invert,
            ratio=args.ratio,
            scale=args.scale,
            foreground=str(object=request_defaults.get("foreground", "black")),
            background=str(object=request_defaults.get("background", "white")),
        )
        if args.size:
            size: QrSize = QrApi.measure(
                request=request,
                output_format=fmt,
                options=options,
            )
            _print(f"{size.width}x{size.height} {size.unit.value}")
            return 0
        if args.output_file is None and fmt is OutputFormat.txt:
            rendered: str = QrApi.render_terminal(
                request=request,
                options=TerminalOptions(
                    border=args.border,
                    compact=not args.full,
                    invert=args.invert,
                    ansi=not args.no_color,
                    frame=args.frame,
                    frame_color=args.frame_color,
                    qr_foreground=args.qr_foreground,
                    qr_background=args.qr_background,
                ),
            )
            _print(rendered)
            return 0
        artifact: QrArtifact = QrApi.render_artifact(
            request=request,
            output_format=fmt,
            options=options,
        )
        if args.output_file is None:
            if isinstance(artifact.content, bytes):
                msg: str = "binary output requires --output-file"
                raise SystemExit(msg)
            _print(artifact.content)
            return 0
        output_file: Path = cast(typ="Path", val=args.output_file)
        if isinstance(artifact.content, bytes):
            output_file.write_bytes(data=artifact.content)
        else:
            output_file.write_text(data=artifact.content, encoding="utf-8")
        return 0

    @staticmethod
    def parser() -> ArgumentParser:
        """Build the command-line argument parser.

        Returns:
            Parser configured with every QRpen option.

        """
        parser: ArgumentParser = ArgumentParser(
            prog="qrpen",
            formatter_class=RawDescriptionHelpFormatter,
            description=(
                "Generate dependency-free QR codes for terminals, "
                "files, and agent sessions."
            ),
            epilog=dedent(
                text="""
                modes:
                  terminal  terminal QR (default when txt has no file)
                  txt, md   UTF-8 text | fenced Markdown
                  svg       viewBox-only SVG
                  png       lossless PNG
                  hook      framed QR + session instruction

                examples:
                  qrpen "https://example.com" --frame
                  qrpen "otpauth://x" --mode png > mfa.png
                  qrpen "arrow://pair" --mode hook

                settings: every flag is a [tool.qrpen] key;
                  [tool.qrpen.<mode>] overrides per mode.
                """,
            ),
        )
        parser.add_argument("content", nargs="?")
        parser.add_argument(
            "--settings",
            action="store_true",
            help="Print the resolved [tool.qrpen] settings and exit.",
        )
        parser.add_argument("--instruction")
        parser.add_argument(
            "--mode",
            dest="output_format",
            metavar="MODE",
            choices=[item.value for item in OutputFormat],
            default="txt",
            help=(
                "output mode: txt, md, svg, png, or hook "
                "(default: txt; txt without --output-file renders "
                "in the terminal)"
            ),
        )
        parser.add_argument("--output-file", type=Path)
        parser.add_argument(
            "--size",
            action="store_true",
            help="Print produced dimensions and exit.",
        )
        parser.add_argument("--ratio", type=float, default=2.6)
        parser.add_argument(
            "--scale",
            type=int,
            default=8,
            help="PNG pixels per QR module.",
        )
        parser.add_argument("--border", type=int, default=2)
        parser.add_argument("--invert", action="store_true")
        parser.add_argument("--frame", action="store_true")
        parser.add_argument("--full", action="store_true")
        parser.add_argument("--no-color", action="store_true")
        parser.add_argument("--frame-color", default="blue")
        parser.add_argument("--qr-foreground", default="black")
        parser.add_argument("--qr-background", default="white")
        return parser

    @staticmethod
    def _config(
        *,
        parser: ArgumentParser,
        args: Namespace,
        arguments: list[str] | None,
    ) -> tuple[Namespace, dict[str, QrpenValue]]:
        """Apply ``[tool.qrpen]`` defaults for the resolved mode.

        Args:
            parser: Argument parser to receive the new defaults.
            args: First-pass parsed namespace used to pick the mode.
            arguments: Raw argument list to re-parse.

        Returns:
            The re-parsed namespace plus non-argument request defaults.

        """
        config: QrpenConfig = QrpenConfig.load()
        if not (config.shared or config.modes):
            return args, {}
        raw_args: list[str] = (
            list(arguments) if arguments is not None else argv[1:]
        )
        cli_mode: str | None = (
            raw_args[raw_args.index("--mode") + 1]
            if "--mode" in raw_args
            else next(
                (
                    arg.split(sep="=", maxsplit=1)[1]
                    for arg in raw_args
                    if arg.startswith("--mode=")
                ),
                None,
            )
        )
        configured_mode: object = config.shared.get("mode")
        mode: str = cli_mode or str(
            object=configured_mode
            or (
                "terminal"
                if args.output_format == "txt" and args.output_file is None
                else args.output_format
            ),
        )
        defaults_source: ExportOptions | TerminalOptions = (
            Constants.mode_defaults["terminal"].terminal
            if mode == "terminal"
            else Constants.mode_defaults[mode].export
        )
        base: dict[str, QrpenValue] = asdict(obj=defaults_source)
        merged: dict[str, QrpenValue] = {
            **base,
            **config.shared,
            **config.modes.get(mode, {}),
        }
        inverted: dict[str, str] = {"compact": "full", "ansi": "no_color"}
        renamed: dict[str, str] = {"mode": "output_format"}
        extras: set[str] = {"error_correction", "foreground", "background"}
        path_keys: set[str] = {"output_file"}
        defaults: dict[str, object] = {
            renamed.get(key, inverted.get(key, key)): (
                not value
                if key in inverted
                else Path(str(object=value))
                if key in path_keys
                else value
            )
            for key, value in merged.items()
            if key not in extras
        }
        request_defaults: dict[str, QrpenValue] = {
            key: value for key, value in merged.items() if key in extras
        }
        parser.set_defaults(**defaults)
        return parser.parse_args(args=arguments), request_defaults


def main() -> int:
    """Run QRpen CLI.

    Returns:
        Process exit status.

    """
    return Cli.run()
