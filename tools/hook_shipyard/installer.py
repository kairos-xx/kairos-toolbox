"""Select native targets for any consumer's hook integration installer."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from sys import stdin, stdout
from typing import TYPE_CHECKING

from .templates import render_template

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .native import ConsumerHooks


@dataclass(frozen=True, slots=True, kw_only=True)
class Integration:
    """Describe application bindings without owning installation mechanics.

    Attributes:
        name: Consumer name shown in help.
        targets: Supported native target identifiers and thin bindings.
        launcher: Default trusted consumer executable.

    """

    name: str
    targets: Mapping[str, type[ConsumerHooks]]
    launcher: str


def main(
    *,
    integration: Integration,
    arguments: Sequence[str] | None = None,
) -> int:
    """Install or remove an integration from explicitly selected targets.

    Args:
        integration: Consumer-supplied declarative target bindings.
        arguments: Explicit arguments, or process arguments by default.

    Returns:
        Zero after success; parser errors use exit status two.

    """
    parser: ArgumentParser = ArgumentParser(
        prog=f"{integration.name}-hook-install",
        description=__doc__,
    )
    _ = parser.add_argument(
        "--target",
        "--targets",
        dest="target",
        nargs="+",
        action="extend",
        help="Client targets; accepts multiple names and repeated options.",
        default=[],
        choices=tuple(integration.targets),
    )
    _ = parser.add_argument("--all", action="store_true")
    _ = parser.add_argument("--list-targets", action="store_true")
    _ = parser.add_argument("--uninstall", action="store_true")
    _ = parser.add_argument("--root", type=Path, default=Path.home())
    _ = parser.add_argument("--launcher", default=integration.launcher)
    parsed: Namespace = parser.parse_args(args=arguments)
    if parsed.list_targets:
        for name in integration.targets:
            _ = stdout.write(name + "\n")
        return 0
    targets: tuple[str, ...] = tuple(
        dict.fromkeys(
            integration.targets if parsed.all else parsed.target,
        ),
    )
    if not targets:
        if not stdin.isatty():
            parser.error(
                message="Select --target/--targets, --all or --list-targets",
            )
        _ = stdout.write(
            render_template(
                package="hook_shipyard",
                name="installer-targets.tmd",
                values={"targets": ", ".join(integration.targets)},
            )
            + "\n",
        )
        answer: str = input()
        targets = tuple(name.strip() for name in answer.split(sep=","))
        if not targets or any(
            name not in integration.targets for name in targets
        ):
            parser.error(message="Unknown integration target")
    try:
        launcher: Path = Path(
            which(cmd=str(object=parsed.launcher)) or parsed.launcher,
        )
        if not parsed.uninstall and not launcher.is_file():
            parser.error(
                message="Install the consumer launcher or use --launcher",
            )
        for target in targets:
            binding: type[ConsumerHooks] = integration.targets[target]
            if parsed.uninstall:
                binding.uninstall(home=parsed.root)
            else:
                _ = binding.install(
                    home=parsed.root,
                    launcher=launcher.resolve(),
                )
            status: str = "removed" if parsed.uninstall else "installed"
            _ = stdout.write(f"{target}: {status}\n")
    except (OSError, TypeError, ValueError) as error:
        parser.error(message=str(object=error))
    return 0
