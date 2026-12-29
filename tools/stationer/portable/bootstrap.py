"""Build the dependency-light handoff into a PySide installer."""

from __future__ import annotations

from dataclasses import dataclass
from textwrap import dedent
from typing import TYPE_CHECKING, Final, Literal, final

from tools.stationer.installer_support import InstallConstants

if TYPE_CHECKING:
    from pathlib import Path
type BootstrapPlatform = Literal["linux", "macos", "windows"]


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class BootstrapAssets:
    """Files embedded in one portable installer artifact.

    Attributes:
        hook: Platform shell script preparing the private runtime.
        requirements: Pinned requirements installed into the venv.
        python_version: Python version provided by the private runtime.

    """

    hook: Path
    requirements: Path
    python_version: str


@final
class BootstrapBuilder:
    """Generate the shell-only preinstaller for Python and PySide6.

    The native Stationer launcher runs this hook before the Maire zipapp.
    The hook reuses an acceptable interpreter or provisions a private one,
    installs PySide into an isolated virtual environment, and publishes the
    selected executable through ``STATIONER_TEMP_DIR/python.path``.

    Attributes:
        pyside_requirement: Version range installed into the private venv.

    """

    pyside_requirement: Final[str] = "PySide6>=6.8,<7"

    @classmethod
    def generate(
        cls,
        *,
        platform: BootstrapPlatform,
        output: Path,
    ) -> BootstrapAssets:
        """Write the platform hook and pinned requirements file.

        Args:
            platform: Target operating system for the hook script.
            output: Directory receiving the generated files.

        Returns:
            Paths and the runtime version embedded in the artifact.

        """
        output.mkdir(parents=True, exist_ok=True)
        requirements: Path = output / "installer-requirements.txt"
        requirements.write_text(
            data=f"{cls.pyside_requirement}\n",
            encoding="utf-8",
        )
        windows: bool = platform == "windows"
        hook: Path = output / (
            "bootstrap-installer.cmd" if windows else "bootstrap-installer.sh"
        )
        hook.write_text(
            data=cls.windows_script() if windows else cls.posix_script(),
            encoding="utf-8",
        )
        if not windows:
            hook.chmod(mode=0o700)
        return BootstrapAssets(
            hook=hook,
            requirements=requirements,
            python_version=InstallConstants.pbs_python,
        )

    @staticmethod
    def posix_script() -> str:
        """Return the macOS/Linux runtime bootstrap script.

        Returns:
            The POSIX shell script text.

        """
        return dedent(
            text=r"""
            #!/bin/sh
            set -eu
            DATA_ROOT="${STATIONER_APP_DATA_DIR:?}"
            TEMP_ROOT="${STATIONER_TEMP_DIR:?}"
            REQUIREMENTS="${STATIONER_RESOURCE_INSTALLER_REQUIREMENTS_TXT:?}"
            RUNTIME="$DATA_ROOT/installer-runtime"
            VENV="$RUNTIME/venv"
            if [ -x "${STATIONER_RESOURCE_PROGRESS_WINDOW:-}" ]; then
                "$STATIONER_RESOURCE_PROGRESS_WINDOW" \
                    --id "$STATIONER_BOOTSTRAP_ID" serve &
                sleep 1
            fi
            report() {
                if [ -x "${STATIONER_RESOURCE_PROGRESS_WINDOW:-}" ]; then
                    "${STATIONER_RESOURCE_PROGRESS_WINDOW}" \
                        --id "$STATIONER_BOOTSTRAP_ID" "$@" || true
                fi
            }
            report status "Checking Python"
            report progress 10
            PYTHON=""
            for candidate in python3 python; do
                if command -v "$candidate" >/dev/null 2>&1 && \
                    "$candidate" -c \
                    'import sys;raise SystemExit('\
                    'sys.version_info[:2] < (3, 13))'; then
                    PYTHON=$(command -v "$candidate")
                    break
                fi
            done
            if [ -z "$PYTHON" ]; then
                report status "Installing a private Python runtime"
                report progress 25
                "$STATIONER_RESOURCE_ENSURE_PYTHON_SH" "$RUNTIME"
                PYTHON="$RUNTIME/python/bin/python3"
            fi
            if [ ! -x "$PYTHON" ]; then
                report error "Python 3.13+ could not be installed"
                exit 72
            fi
            report status "Preparing the installer interface"
            report progress 55
            if [ ! -x "$VENV/bin/python" ]; then
                "$PYTHON" -m venv "$VENV"
            fi
            "$VENV/bin/python" -m pip install --disable-pip-version-check \
                --requirement "$REQUIREMENTS"
            "$VENV/bin/python" -c 'import PySide6'
            printf '%s\n' "$VENV/bin/python" > "$TEMP_ROOT/python.path"
            report status "Opening the installer"
            report progress 90
            report close
            """,
        ).lstrip()

    @staticmethod
    def windows_script() -> str:
        """Return the Windows runtime bootstrap script.

        Returns:
            The Windows batch script text.

        """
        return dedent(
            text=r"""
            @echo off
            setlocal EnableExtensions
            set "DATA_ROOT=%STATIONER_APP_DATA_DIR%"
            set "TEMP_ROOT=%STATIONER_TEMP_DIR%"
            set "RUNTIME=%DATA_ROOT%\\installer-runtime"
            set "VENV=%RUNTIME%\\venv"
            if defined STATIONER_RESOURCE_PROGRESS_WINDOW (
                start "" /B "%STATIONER_RESOURCE_PROGRESS_WINDOW%" --id ^
                    "%STATIONER_BOOTSTRAP_ID%" serve
                powershell.exe -NoProfile -Command ^
                    "Start-Sleep -Milliseconds 700"
            )
            call :report status "Checking Python"
            call :report progress 10
            set "PYTHON="
            set "PYTHON_ARGS="
            python.exe -c ^
                "import sys;sys.exit(sys.version_info[:2] < (3,13))" ^
                >nul 2>nul && set "PYTHON=python.exe"
            if not defined PYTHON python3.exe -c ^
                "import sys;sys.exit(sys.version_info[:2] < (3,13))" ^
                >nul 2>nul && set "PYTHON=python3.exe"
            if not defined PYTHON py.exe -3.13 -c ^
                "import sys;sys.exit(sys.version_info[:2] < (3,13))" ^
                >nul 2>nul && set "PYTHON=py.exe" && set "PYTHON_ARGS=-3.13"
            if not defined PYTHON (
                call :report status "Installing a private Python runtime"
                call :report progress 25
                powershell.exe -NoProfile -ExecutionPolicy Bypass -File ^
                    "%STATIONER_RESOURCE_ENSURE_PYTHON_PS1%" "%RUNTIME%"
                set "PYTHON=%RUNTIME%\\python\\tools\\python.exe"
            )
            if not exist "%PYTHON%" (
                call :report error "Python 3.13+ could not be installed"
                exit /b 72
            )
            call :report status "Preparing the installer interface"
            call :report progress 55
            if not exist "%VENV%\\Scripts\\python.exe" ^
                "%PYTHON%" %PYTHON_ARGS% -m venv "%VENV%"
            "%VENV%\\Scripts\\python.exe" -m pip install ^
                --disable-pip-version-check ^
                --requirement "%STATIONER_RESOURCE_INSTALLER_REQUIREMENTS_TXT%"
            if errorlevel 1 exit /b %errorlevel%
            "%VENV%\\Scripts\\python.exe" -c "import PySide6"
            if errorlevel 1 exit /b %errorlevel%
            >"%TEMP_ROOT%\\python.path" echo %VENV%\\Scripts\\python.exe
            call :report status "Opening the installer"
            call :report progress 90
            call :report close
            exit /b 0
            :report
            if defined STATIONER_RESOURCE_PROGRESS_WINDOW (
                "%STATIONER_RESOURCE_PROGRESS_WINDOW%" --id ^
                    "%STATIONER_BOOTSTRAP_ID%" %* >nul 2>nul
            )
            exit /b 0
            """,
        ).lstrip()
