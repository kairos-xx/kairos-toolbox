"""Qualify District on the current OS through Conjure native execution."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from json import dumps
from pathlib import Path
from platform import machine, system
from sys import executable, stderr, stdout
from typing import TYPE_CHECKING

from tools.conjure.config import LocalConfig
from tools.conjure.local import LocalRunner

if TYPE_CHECKING:
    from tools.conjure.models import CommandResult


def main(arguments: list[str] | None = None) -> int:
    """Run synthetic provider qualification and persist its evidence.

    Args:
        arguments: Optional command-line arguments.

    Returns:
        District's exit status, propagated to the caller.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/district-qualification.json"),
    )
    parser.add_argument("--timeout", type=float, default=300.0)
    parsed: Namespace = parser.parse_args(args=arguments)
    if parsed.timeout <= 0:
        parser.error(message="--timeout must be positive")
    root: Path = Path(__file__).resolve().parents[2]
    result: CommandResult
    with LocalRunner(config=LocalConfig(working_directory=root)) as runner:
        result = runner.run(
            command=(
                executable,
                "-m",
                "tools.district",
                "test",
                "integration",
                "synthetic",
                "all",
            ),
            timeout_seconds=parsed.timeout,
        )
    output: Path = parsed.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path = output.with_suffix(suffix=".json.partial")
    temporary.write_text(
        data=dumps(
            obj={
                "schema_version": 1,
                "os": system(),
                "architecture": machine(),
                "backend": "conjure-local",
                "command": result.command,
                "return_code": result.return_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    _ = temporary.replace(target=output)
    _ = stdout.write(result.stdout)
    _ = stderr.write(result.stderr)
    return result.return_code


if __name__ == "__main__":
    raise SystemExit(main())
