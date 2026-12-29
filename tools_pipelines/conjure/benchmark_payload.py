"""Generate one portable text result inside a benchmark worker."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from platform import platform, python_version


def _parser() -> ArgumentParser:
    """Create the payload argument parser.

    Returns:
        Configured payload parser.

    """
    parser: ArgumentParser = ArgumentParser(
        description="Write a Conjure worker benchmark result.",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--label", required=True)
    return parser


def main(arguments: list[str] | None = None) -> int:
    """Write environment evidence to the requested worker path.

    Args:
        arguments: Command arguments excluding the executable name.

    Returns:
        Process exit status.

    """
    parsed: Namespace = _parser().parse_args(args=arguments)
    output: Path = parsed.output
    label: str = parsed.label
    output.write_text(
        data=(
            f"target={label}\n"
            f"python={python_version()}\n"
            f"platform={platform()}\n"
            "status=ok\n"
        ),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
