# maire

`maire` is the installer engine for this repository's tools and plugins.
It performs install, configure and uninstall as small reversible steps and
records each one in a receipt, so removal restores the machine exactly.

## Status

Core model and declarative wizard trees (version 0.1.0). Implemented today:
the package and entry styles, typed install requests and atomic versioned
receipts, portable wizard conditions, the three wizard flows, and injected
interpreter/editor discovery. Actions, renderers and exporters remain
planned; see the design and plan below.

## Layout

| Path | Role |
|---|---|
| `tools/maire/product.py` | product identity; the single source of the version |
| `tools/maire/cli.py` | command-line interface |
| `tools/maire/__main__.py` | `python -m tools.maire` and `python ./tools/maire` |
| `tools/maire/maire_entry.py` | script stationer freezes into native installers |
| `tools/maire/pyproject.toml` | distribution `maire` (package directory mapped like `district`) |
| `tools/maire/templates/stationer.toml` | stationer manifest (native builds) |
| `tools/maire/discovery/` | immutable environment boundary and interpreter/editor discovery |
| `tools/maire/model/` | answers, install requests and versioned receipts |
| `tools/maire/tree/` | portable conditions, fields, pages and three wizard trees |

## CLI

```bash
python -m tools.maire --help
python -m tools.maire --version
python ./tools/maire --version
```

## Imports

Modules inside `tools/maire` use relative imports, so the same code runs
as `tools.maire` in the repository and as `maire` when installed or
frozen, exactly as `district` does.

## Design

- Design: `docs/superpowers/specs/2026-10-24-maire-design.md`
- Plan: `docs/superpowers/plans/2026-10-24-maire-evocator-partition.md`
  (Tasks 6 to 19 cover `maire`).

## Coverage

`tests/tools/maire/` covers the CLI, entry styles, frozen entry script,
product metadata, request and receipt boundaries, expression serialization,
wizard traversal, progressive disclosure, validation and discovery layouts.
