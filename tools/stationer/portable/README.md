# Stationer portable backend internals

This package is an implementation detail of `tools.stationer`. It compiles a
small Windows PE, Linux ELF, or macOS application launcher and appends the
platform-specific `.pyz` plus optional runtime resources.

The same backend can produce a graphical installer by setting
`installer=True` on `BuildRequest`. The artifact first displays a small native
progress window that requires no Python. It provisions a private Python 3.13
and PySide6 environment only when needed, then opens the PySide-controlled
Maire wizard. Install, repair, and uninstall are selected inside that wizard,
which traverses the complete tool or extension option graph before effects run.

There is deliberately no separate command, Python API, configuration table,
or release identity. Use Stationer's uniform surfaces instead:

```bash
python -m tools.stationer \
  --project tools/example \
  --manifest tools/example/stationer.toml \
  --format native \
  --backend portable
```

```python
from tools.stationer.api import Backend, BuildRequest, Stationer

results = Stationer.build(
    request=BuildRequest(
        project=project,
        manifest=manifest,
        output=output,
        backend=Backend.PORTABLE,
        installer=True,
    ),
)
```

The internal launcher supports embedded pre/post runtime scripts, SQLite seed
databases, icons, resources, integrity metadata, and signing. Stationer maps
the manifest's POSIX lifecycle hooks into the portable launcher's pre/post
slots. Docker and VM backends inject those hooks into their shell or
PowerShell build workers.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Internal embedded-launcher primitives for Stationer.
- [`bootstrap.py`](bootstrap.py) — Build the dependency-light handoff into a PySide installer.
- [`builder.py`](builder.py) — Native artifact builder.
- [`cache.py`](cache.py) — Stationer portable backend cache management.
- [`container.py`](container.py) — Inspect, verify, and extract Stationer portable backend containers.
- [`doctor.py`](doctor.py) — Environment diagnostics.
- [`errors.py`](errors.py) — Stationer portable-backend exceptions.
- [`format.py`](format.py) — Authenticated Stationer portable backend v2 binary container format.
- [`icons.py`](icons.py) — PNG conversion for native application icons.
- [`json_types.py`](json_types.py) — Strict JSON values used by the Stationer portable backend.
- [`models.py`](models.py) — Public immutable models used by Stationer portable backend.
- [`native_progress.py`](native_progress.py) — Generate the dependency-free bootstrap progress application.
- [`signing.py`](signing.py) — Optional post-build platform signing.
- [`toolchains.py`](toolchains.py) — Discover native compiler toolchains.

### Subdirectories

- [`native/`](native/README.md) — Provide launcher c content.

<!-- exactus:inventory:end -->
