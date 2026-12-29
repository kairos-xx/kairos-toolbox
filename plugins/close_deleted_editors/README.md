# Close Deleted Editors

> Keep your tab strip clean by closing editors whose files no longer exist on disk.

## Why this exists

This extension removes a small but persistent IDE workflow cost and is designed to work in VS Code and compatible editors. It is dependency-light, local-first, and ships with a cross-platform installer.

## Features

- VS Code-compatible extension implementation under `src/`.
- Automated tests under `tests/` with a 90% minimum coverage target for owned core logic.
- Full technical documentation in [`DOCS.md`](../../docs/plugins/close_deleted_editors/DOCS.md).
- Cross-platform `install.py` that discovers compatible editors and supports interactive installation and `--uninstall`.
- No marketplace account is required for local installation.

## Install

```bash
python3 install.py
```

The installer discovers compatible editors and asks where to install. To remove it:

```bash
python3 install.py --uninstall
```

Use `python3 install.py --list` to inspect detected targets and `--editor <id>` for non-interactive selection.

## Development

The extension manifest is `src/package.json`. Run the JavaScript tests from the project root with the command documented in `docs/plugins/close_deleted_editors/DOCS.md`.

## Compatibility

The installer recognizes Visual Studio Code and common VS Code-family editors on macOS, Linux, and Windows when their CLI or extension directory is discoverable.


Build without installing with `python3 install.py --package-only`. Archives
are written to `artifacts/plugins/close_deleted_editors/` at repository root.


## Package selection and freshness

`python3 install.py --package-only` builds without installing. Archives live in
`artifacts/plugins/close_deleted_editors/` at repository root. Installation
automatically selects an existing VSIX there; use `--package /path/file.vsix`
to select one explicitly. When source is available, the installer compares
content hashes, builder identity and packaged runtime bytes. Automatically
selected stale packages are rebuilt; an explicitly selected stale package is
refused. Without source, freshness is reported as unverified. Installing a
VSIX requires the selected editor CLI. Source-directory installation remains
available when no package exists. Package building requires Python 3.13+.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Runnable wrapper exposing the extension installer entry point.
- [`__main__.py`](__main__.py) — Execute the extension installer as a module or directory.
- [`install.py`](install.py) — Install or uninstall the extension in VS Code-compatible editors.

### Subdirectories

- [`src/`](src/README.md) — Provide core js content.

<!-- exactus:inventory:end -->
