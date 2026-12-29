# `examples/`

Runnable end-to-end examples for the repository's tools, organized in
groups — currently a single group, `tools/`, holding one example package
per tool.

## Running everything

Run every example in every group, each in its own interpreter:

```bash
python examples
```

`python -m examples` is equivalent.

## Filtering

The first argument selects the group; remaining arguments select named
examples inside that group. Groups are discovered from subdirectories
holding a `__main__.py`, so a future `examples/<other-group>/` joins the
listing automatically:

```bash
python examples tools            # every example in the tools group
python examples tools arach bowman   # only those two examples
```

Examples can also be filtered or run directly at the group level:

```bash
python examples/tools arach      # same selection, one level down
python -m examples.tools.arach   # a single example by module path
```

Unknown group or example names exit with status 2 and print the
available choices; a failing example leaves status 1 after everything
selected has run.

## Outputs

Every example writes any generated files under
`artifacts/examples/tools/<tool>/` at the repository root — never into
the caller's working directory — and that tree is git-ignored.

## Running an example from its tool

Each tool also exposes its example through its own module entry point:

```bash
python -m tools.arach --demo     # run examples/tools/arach/run.py
```

A sole `--demo` argument looks up `examples/tools/<tool>/run.py` and
calls its `main()` in the same process — no subprocess is spawned. When
the flag is combined with other arguments it falls through to the
tool's normal CLI, so tools that define their own `--demo` (persienne's
built-in popup) keep their native behavior.

`qrpen` and `local_access` are imported under their bare package names,
so their entry points run as `python -m qrpen --demo` and
`python -m local_access --demo` (with `tools/` on `sys.path`, as their
own CLIs already require) or `python tools/<name> --demo` directly.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Runnable examples for the repository's tools.
- [`__main__.py`](__main__.py) — Run all (or a selected group of) examples as ``python examples``.

### Subdirectories

- [`tools/`](tools/README.md) — One runnable example per tool. Each subdirectory is an importable package whose `run.py` exercises the real `tools.<name>` API end to end with commented, self-contained code.

<!-- exactus:inventory:end -->
