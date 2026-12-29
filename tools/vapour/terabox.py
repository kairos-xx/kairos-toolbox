"""TeraBox backend for Vapour using the unofficial rclone-extra build.

Requires an rclone-extra build containing the ``terabox`` backend. The regular
rclone binary may not contain this backend. Authentication uses a browser
session cookie supplied through :attr:`ProviderConfig.credential` or the
``TERABOX_COOKIE`` environment variable.

Provider-specific ``parameters``:

- ``upload_threads``: parallel upload chunks per file; keep modest to reduce
  the risk of provider rate limiting (default ``2``).
- ``domain``: optional backend domain override.
"""

from __future__ import annotations

from json import JSONDecodeError, loads
from os import close, devnull, environ, fdopen, pipe
from pathlib import Path, PurePosixPath
from shutil import which
from subprocess import PIPE, CompletedProcess, TimeoutExpired, run
from threading import Thread
from typing import TYPE_CHECKING, ClassVar

from .provider import (
    FileTransfer,
    ProviderConfig,
    RemoteEntry,
    StorageError,
    StorageProvider,
    TransferProgress,
    register_provider,
)

if TYPE_CHECKING:
    from collections.abc import Callable
type Json = None | bool | int | float | str | list["Json"] | dict[str, "Json"]


class TeraBoxError(StorageError):
    """Indicate a failed TeraBox operation."""


@register_provider
class TeraBoxProvider(StorageProvider):
    """Manage files in a TeraBox account using rclone-extra.

    Authentication is passed through process environment variables and is not
    persisted to an rclone configuration file. The cookie is a credential:
    never print it, commit it, or include it in logs.

    Attributes:
        FREE_MAX_FILE_SIZE: Largest per-file upload on a free account.
        REMOTE: rclone remote name configured through the environment.
        name: Registered provider name, ``terabox``.

    Raises:
        ValueError: If credentials or numeric settings are invalid.
        FileNotFoundError: If the rclone executable cannot be found.

    """

    FREE_MAX_FILE_SIZE: ClassVar[int] = 4_000_000_000
    REMOTE: ClassVar[str] = "terabox_python"
    name: ClassVar[str] = "terabox"

    def __init__(self, *, config: ProviderConfig) -> None:
        """Initialize the authenticated TeraBox provider.

        Args:
            config: Provider-neutral construction settings; the
                ``upload_threads`` and ``domain`` parameters tune the
                rclone-extra backend.

        Raises:
            ValueError: If credentials or numeric settings are invalid.
            FileNotFoundError: If the executable cannot be located.

        """
        super().__init__(config=config)
        upload_threads: int = int(config.parameters.get("upload_threads", "2"))
        credential: str = config.credential or environ.get(
            "TERABOX_COOKIE",
            default="",
        )
        if not credential.strip():
            msg: str = "Supply config.credential or set TERABOX_COOKIE"
            raise ValueError(msg)
        if min(
            config.options.retries,
            config.options.transfers,
            config.options.checkers,
            upload_threads,
        ) < 1 or (
            config.options.timeout is not None and config.options.timeout <= 0
        ):
            msg = "Retries, concurrency, and timeout must be positive"
            raise ValueError(msg)
        command: str = config.executable or "rclone-extra"
        resolved: str | None = which(cmd=command)
        if resolved is None:
            msg = f"rclone-extra executable not found: {command}"
            raise FileNotFoundError(msg)
        self.executable: str = resolved
        self.root: str = self._clean(path=config.root)
        self.env: dict[str, str] = environ.copy()
        self.env.update(
            {
                "RCLONE_CONFIG_TERABOX_PYTHON_TYPE": "terabox",
                "RCLONE_CONFIG_TERABOX_PYTHON_COOKIE": credential,
                "RCLONE_CONFIG_TERABOX_PYTHON_UPLOAD_THREADS": str(
                    object=upload_threads,
                ),
            },
        )
        if domain := config.parameters.get("domain"):
            self.env["RCLONE_CONFIG_TERABOX_PYTHON_DOMAIN"] = domain

    def check_connection(self) -> bool:
        """Check that the configured backend can access the account.

        Returns:
            True if the account is accessible.

        Raises:
            TeraBoxError: If authentication or network access fails.

        """
        self._run("lsf", self._remote(), "--max-depth", "1")
        return True

    def quota(self) -> dict[str, int]:
        """Return total, used, and available remote storage.

        Returns:
            Dictionary containing quota values in bytes.

        Raises:
            TeraBoxError: If quota retrieval fails.

        """
        raw: Json = loads(s=self._run("about", self._remote(), "--json"))
        if not isinstance(raw, dict):
            msg: str = "Unexpected TeraBox quota response"
            raise TeraBoxError(msg)
        return {
            key: value
            for key, value in raw.items()
            if key in {"total", "used", "free", "trashed", "other"}
            and type(value) is int
        }

    def ls(
        self,
        path: str = "",
        *,
        recursive: bool = False,
    ) -> list[RemoteEntry]:
        """List files and folders in a remote directory.

        Args:
            path: Remote directory to inspect.
            recursive: Whether to traverse subdirectories.

        Returns:
            Remote file and directory entries.

        Raises:
            TeraBoxError: If the listing fails or is malformed.

        """
        args: list[str] = ["lsjson", self._remote(path=path)]
        if recursive:
            args.append("--recursive")
        raw: Json = loads(s=self._run(*args))
        if not isinstance(raw, list):
            msg: str = "Unexpected TeraBox listing response"
            raise TeraBoxError(msg)
        result: list[RemoteEntry] = []
        for item in raw:
            if not isinstance(item, dict):
                msg = "Invalid TeraBox listing entry"
                raise TeraBoxError(msg)
            fields: dict[str, Json] = item
            result.append(
                RemoteEntry(
                    path=str(object=fields.get("Path", "")),
                    name=str(object=fields.get("Name", "")),
                    size=self._int(data=fields, name="Size"),
                    is_dir=bool(fields.get("IsDir", False)),
                    modified=str(object=fields["ModTime"])
                    if fields.get("ModTime") is not None
                    else None,
                ),
            )
        return result

    def stat(self, path: str) -> RemoteEntry:
        """Retrieve metadata for one remote file or directory.

        Args:
            path: Remote file or directory path.

        Returns:
            Remote entry metadata.

        Raises:
            TeraBoxError: If the remote entry cannot be inspected.

        """
        raw: Json = loads(
            s=self._run("lsjson", self._remote(path=path), "--stat"),
        )
        if not isinstance(raw, dict):
            msg: str = f"Invalid remote entry: {path}"
            raise TeraBoxError(msg)
        fields: dict[str, Json] = raw
        return RemoteEntry(
            path=self._clean(path=path),
            name=str(object=fields.get("Name", PurePosixPath(path).name)),
            size=self._int(data=fields, name="Size"),
            is_dir=bool(fields.get("IsDir", False)),
            modified=str(object=fields["ModTime"])
            if fields.get("ModTime") is not None
            else None,
        )

    def mkdir(self, path: str) -> None:
        """Create a remote directory and its missing parents.

        Args:
            path: Directory to create.

        Raises:
            TeraBoxError: If creation fails.

        """
        self._run("mkdir", self._remote(path=path))

    def upload(
        self,
        source: str | Path,
        destination: str,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> RemoteEntry:
        """Upload one local file with rclone's built-in retry behavior.

        Args:
            source: Existing local file.
            destination: Full remote file path, including filename.
            overwrite: Whether an existing destination may be replaced.
            progress: Optional transfer progress callback.

        Returns:
            Metadata of the uploaded remote file.

        Raises:
            FileNotFoundError: If the local source does not exist.
            ValueError: If the source is empty or exceeds the free-tier
                limit.
            FileExistsError: If the remote file exists and overwrite is
                false.
            TeraBoxError: If the transfer or verification fails.

        """
        local: Path = Path(source)
        if not local.is_file():
            msg: str = f"Local file not found: {local}"
            raise FileNotFoundError(msg)
        size: int = local.stat().st_size
        if not 0 < size <= self.FREE_MAX_FILE_SIZE:
            msg = (
                f"Free TeraBox uploads require 1-{self.FREE_MAX_FILE_SIZE} "
                "bytes per file"
            )
            raise ValueError(msg)
        remote: str = self._remote(path=destination)
        if not overwrite:
            try:
                self.stat(path=destination)
            except TeraBoxError as exc:
                if (
                    "not found" not in str(object=exc).lower()
                    and "directory not found" not in str(object=exc).lower()
                ):
                    raise
            else:
                msg = f"Remote destination already exists: {destination}"
                raise FileExistsError(msg)
        self._run(
            "copyto",
            str(object=local),
            remote,
            "--ignore-times",
            progress=progress,
        )
        entry: RemoteEntry = self.stat(path=destination)
        if entry.is_dir or entry.size != size:
            msg = f"Uploaded file size mismatch: {destination}"
            raise TeraBoxError(msg)
        return entry

    def download(
        self,
        source: str,
        destination: str | Path,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Download one remote file to a local path.

        Args:
            source: Remote file path.
            destination: Local output filename.
            overwrite: Whether an existing local file may be replaced.
            progress: Optional transfer progress callback.

        Returns:
            Local downloaded file path.

        Raises:
            FileExistsError: If the destination exists and overwrite is
                false.
            TeraBoxError: If transfer or size verification fails.

        """
        target: Path = Path(destination)
        if target.exists() and not overwrite:
            msg: str = f"Local destination already exists: {target}"
            raise FileExistsError(msg)
        expected: RemoteEntry = self.stat(path=source)
        if expected.is_dir:
            msg = f"Expected a remote file: {source}"
            raise TeraBoxError(msg)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            "copyto",
            self._remote(path=source),
            str(object=target),
            "--ignore-times",
            progress=progress,
        )
        if not target.is_file() or target.stat().st_size != expected.size:
            msg = f"Downloaded file size mismatch: {source}"
            raise TeraBoxError(msg)
        return target

    def upload_directory(
        self,
        source: str | Path,
        destination: str,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> None:
        """Copy a local directory to the cloud without deleting remote files.

        Args:
            source: Existing local directory.
            destination: Remote destination directory.
            progress: Optional transfer progress callback.

        Raises:
            NotADirectoryError: If the local directory does not exist.
            ValueError: If a contained file violates the free-tier limit.
            TeraBoxError: If the transfer fails.

        """
        local: Path = Path(source)
        if not local.is_dir():
            msg: str = f"Local directory not found: {local}"
            raise NotADirectoryError(msg)
        for file in local.rglob(pattern="*"):
            if (
                file.is_file()
                and not 0 < file.stat().st_size <= self.FREE_MAX_FILE_SIZE
            ):
                msg = f"Unsupported free-tier file size: {file}"
                raise ValueError(msg)
        self._run(
            "copy",
            str(object=local),
            self._remote(path=destination),
            progress=progress,
        )

    def download_directory(
        self,
        source: str,
        destination: str | Path,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Copy a remote directory locally without deleting local files.

        Args:
            source: Remote source directory.
            destination: Local destination directory.
            progress: Optional transfer progress callback.

        Returns:
            Local destination directory.

        Raises:
            TeraBoxError: If the transfer fails.

        """
        local: Path = Path(destination)
        local.mkdir(parents=True, exist_ok=True)
        self._run(
            "copy",
            self._remote(path=source),
            str(object=local),
            progress=progress,
        )
        return local

    def move(self, source: str, destination: str) -> None:
        """Move or rename a remote file.

        Args:
            source: Existing remote file.
            destination: Destination remote file path.

        Raises:
            TeraBoxError: If the move fails.

        """
        self._run(
            "moveto",
            self._remote(path=source),
            self._remote(path=destination),
        )

    def copy(self, source: str, destination: str) -> None:
        """Copy a file within the remote storage.

        Args:
            source: Existing remote file.
            destination: Destination remote file path.

        Raises:
            TeraBoxError: If the copy fails.

        """
        self._run(
            "copyto",
            self._remote(path=source),
            self._remote(path=destination),
        )

    def delete(self, path: str, *, recursive: bool = False) -> None:
        """Delete a remote file or directory.

        Args:
            path: Remote path to delete.
            recursive: Whether to delete a directory and all its contents.

        Raises:
            ValueError: If asked to delete the configured remote root.
            TeraBoxError: If deletion fails.

        """
        if not self._clean(path=path):
            msg: str = "Refusing to delete the configured remote root"
            raise ValueError(msg)
        self._run(
            "purge" if recursive else "deletefile",
            self._remote(path=path),
        )

    def version(self) -> str:
        """Return the installed rclone-extra version.

        Returns:
            Version information reported by the executable.

        """
        return self._run("version").splitlines()[0]

    @staticmethod
    def _clean(path: str) -> str:
        """Normalize a relative cloud path without allowing traversal.

        Args:
            path: Cloud path using forward slashes.

        Returns:
            Normalized relative cloud path.

        Raises:
            ValueError: If the path is absolute or traverses directories.

        """
        normalized: str = path.replace("\\", "/").strip("/")
        if (
            path.startswith(("/", "\\"))
            or any(part in {"..", "."} for part in normalized.split(sep="/"))
            or ":" in normalized
        ):
            msg: str = f"Invalid cloud path: {path}"
            raise ValueError(msg)
        return normalized

    @staticmethod
    def _fields(*, data: Json) -> dict[str, Json]:
        """Return the fields of one decoded JSON object.

        Args:
            data: Value checked for a JSON object shape.

        Returns:
            String-keyed field mapping, empty for non-objects.

        """
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _int(*, data: dict[str, Json], name: str) -> int:
        """Return one integer JSON field, or zero.

        Args:
            data: Decoded JSON object.
            name: Field name to read.

        Returns:
            Integer field value, or zero when absent or malformed.

        """
        value: Json | None = data.get(name)
        return value if type(value) is int else 0

    @staticmethod
    def _float(*, data: dict[str, Json], name: str) -> float:
        """Return one numeric JSON field as a float, or zero.

        Args:
            data: Decoded JSON object.
            name: Field name to read.

        Returns:
            Numeric field value, or zero when absent or malformed.

        """
        value: Json | None = data.get(name)
        if type(value) is int or type(value) is float:
            return float(value)
        return 0.0

    def _remote(self, path: str = "") -> str:
        """Build an rclone remote specification.

        Args:
            path: Relative cloud path.

        Returns:
            Fully qualified rclone remote specification.

        """
        parts: list[str] = [
            part for part in (self.root, self._clean(path=path)) if part
        ]
        return f"{self.REMOTE}:{'/'.join(parts)}"

    def _base(self) -> list[str]:
        """Return common rclone command arguments.

        Returns:
            Base arguments for the configured backend.

        """
        return [
            self.executable,
            "--config",
            devnull,
            "--retries",
            str(object=self.config.options.retries),
            "--low-level-retries",
            str(object=max(3, self.config.options.retries)),
            "--transfers",
            str(object=self.config.options.transfers),
            "--checkers",
            str(object=self.config.options.checkers),
            "--contimeout",
            "30s",
        ]

    def _run(
        self,
        *args: str,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> str:
        """Execute an rclone operation and optionally report progress.

        Args:
            *args: rclone subcommand and arguments.
            progress: Callback receiving transfer statistics.

        Returns:
            Standard output from the command.

        Raises:
            TeraBoxError: If the command fails or exceeds its timeout.

        """
        command: list[str] = [*self._base(), *args]
        if progress is None:
            return self._run_simple(command=command)
        return self._run_progress(command=command, progress=progress)

    def _run_simple(self, *, command: list[str]) -> str:
        """Execute one rclone command without progress reporting.

        Args:
            command: Complete rclone command line.

        Returns:
            Standard output from the command.

        Raises:
            TeraBoxError: If the command fails or exceeds its timeout.

        """
        try:
            result: CompletedProcess[str] = run(
                args=command,
                capture_output=True,
                text=True,
                env=self.env,
                timeout=self.config.options.timeout,
                check=False,
                encoding="utf-8",
                errors="replace",
            )
        except TimeoutExpired as exc:
            msg: str = (
                "TeraBox operation timed out after "
                f"{self.config.options.timeout}s"
            )
            raise TeraBoxError(msg) from exc
        if result.returncode:
            msg = (
                f"TeraBox operation failed (exit {result.returncode}): "
                f"{result.stderr[-3000:]}"
            )
            raise TeraBoxError(msg)
        return result.stdout

    def _run_progress(
        self,
        *,
        command: list[str],
        progress: Callable[[TransferProgress], None],
    ) -> str:
        """Execute one rclone command while streaming JSON statistics.

        Args:
            command: Complete rclone command line.
            progress: Callback receiving transfer statistics.

        Returns:
            Standard output from the command.

        Raises:
            TeraBoxError: If the command fails or exceeds its timeout.

        """
        command.extend(
            ["--use-json-log", "--stats", "1s", "--stats-log-level", "NOTICE"],
        )
        read_fd, write_fd = pipe()
        log_lines: list[str] = []

        def tail() -> None:
            """Relay rclone log lines to the statistics parser."""
            with fdopen(
                fd=read_fd,
                mode="r",
                encoding="utf-8",
                errors="replace",
            ) as stream:
                for line in stream:
                    log_lines.append(line)
                    self._progress_line(line=line, progress=progress)

        thread: Thread = Thread(target=tail, daemon=True)
        thread.start()
        try:
            result: CompletedProcess[str] = run(
                args=command,
                stdout=PIPE,
                stderr=write_fd,
                text=True,
                env=self.env,
                timeout=self.config.options.timeout,
                check=False,
                encoding="utf-8",
                errors="replace",
            )
        except TimeoutExpired as exc:
            msg: str = (
                "TeraBox operation timed out after "
                f"{self.config.options.timeout}s"
            )
            raise TeraBoxError(msg) from exc
        finally:
            close(fd=write_fd)
            thread.join(timeout=5)
        if result.returncode:
            msg = (
                f"TeraBox operation failed (exit {result.returncode}): "
                f"{''.join(log_lines)[-3000:]}"
            )
            raise TeraBoxError(msg)
        return result.stdout

    def _progress_line(
        self,
        *,
        line: str,
        progress: Callable[[TransferProgress], None],
    ) -> None:
        """Parse one JSON log record into a progress callback.

        Args:
            line: Single rclone ``--use-json-log`` output line.
            progress: Callback receiving transfer statistics.

        """
        try:
            parsed: Json = loads(s=line)
        except JSONDecodeError:
            return
        record: dict[str, Json] = self._fields(data=parsed)
        stats: dict[str, Json] = self._fields(data=record.get("stats"))
        if not stats:
            return
        transferring: Json | None = stats.get("transferring")
        entries: list[Json] = (
            transferring if isinstance(transferring, list) else []
        )
        files: list[FileTransfer] = []
        for item in entries:
            fields: dict[str, Json] = self._fields(data=item)
            name: Json | None = fields.get("name")
            if type(name) is not str:
                continue
            files.append(
                FileTransfer(
                    name=name,
                    size=self._int(data=fields, name="size"),
                    done=self._int(data=fields, name="bytes"),
                    speed=self._float(data=fields, name="speed"),
                ),
            )
        progress(
            TransferProgress(
                transferred=self._int(data=stats, name="bytes"),
                total=self._int(data=stats, name="totalBytes"),
                speed=self._float(data=stats, name="speed"),
                elapsed=self._float(data=stats, name="elapsedTime"),
                errors=self._int(data=stats, name="errors"),
                transferring=len(entries),
                files=tuple(files),
            ),
        )
