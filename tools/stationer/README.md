# `stationer/`

Cross-platform release builder and publishing control plane.

Stationer has one build contract and four execution backends: `auto`,
`docker`, `vm`, and `portable`. The portable backend is the embedded-launcher
embedded-launcher implementation; it now has no separate CLI or
configuration surface.

```console
$ python -m tools.stationer --project tools/district \
    --manifest tools/district/templates/stationer.toml \
    --output dist --format pyz          # build artifacts
$ python -m tools.stationer --project tools/district \
    --manifest tools/district/templates/stationer.toml \
    --output dist --backend portable     # embedded launcher
$ python -m tools.stationer --config release.toml plan \
    --project district --bump minor     # release control plane
$ python -m tools.stationer               # pipeline from [tool.stationer.builder]
```

The public Python API is `Stationer.build(request=BuildRequest(...))`; select
the environment with `Backend.DOCKER`, `Backend.VM`, or `Backend.PORTABLE`.
Optional `[hooks]` scripts use the same lifecycle contract on every backend.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Cross-platform release builder and publishing control plane.
- [`__main__.py`](__main__.py) — Build and publish releases: ``python -m tools.stationer``.
- [`api.py`](api.py) — Uniform Python API for Stationer build backends.
- [`architecture_allowlist.toml`](architecture_allowlist.toml) — Provide architecture allowlist toml content.
- [`artifacts.py`](artifacts.py) — Artifact post-processing commands.
- [`build_report.py`](build_report.py) — Maintain the merged artifact manifest and the generated ``BUILD.md``.
- [`builder.py`](builder.py) — Build native Python installers for macOS, Linux, and Windows ARM64.
- [`cli.py`](cli.py) — Command-line interface.
- [`config.py`](config.py) — TOML configuration loading and validation.
- [`conjure.py`](conjure.py) — Job types and result verification for remote pull-worker builds.
- [`engine.py`](engine.py) — Release execution engine with dry-run and journaling.
- [`git.py`](git.py) — Git repository adapter.
- [`installer_support.py`](installer_support.py) — Shared installer-payload helpers for every native builder.
- [`layout.py`](layout.py) — The single owner of every path below the build output root.
- [`models.py`](models.py) — Immutable domain models.
- [`naming.py`](naming.py) — Release asset and tag naming for kairos-toolbox projects.
- [`planner.py`](planner.py) — Release planning and dependency ordering.
- [`portable_backend.py`](portable_backend.py) — Build Stationer artifacts with the embedded-launcher backend.
- [`progress.py`](progress.py) — Track and display build progress reported by VM and container guests.
- [`providers.py`](providers.py) — Repository and package-registry adapters.
- [`publisher.py`](publisher.py) — Publish built artifacts to a hosted release through ``stationer``.
- [`pypi_builder.py`](pypi_builder.py) — Build PyPI distributions (sdist + wheel) for a project and its siblings.
- [`pyz_builder.py`](pyz_builder.py) — Build a self-contained, platform-specific ``.pyz`` archive.
- [`remote_builder.py`](remote_builder.py) — Build on a remote native worker that pulls the job from this host.
- [`remote_exposure.py`](remote_exposure.py) — Public exposure and URL shortening for the build host.
- [`remote_server.py`](remote_server.py) — Authenticated one-job HTTP control plane for remote build workers.
- [`remote_workers.py`](remote_workers.py) — Render the Windows and POSIX remote build workers.
- [`runner.py`](runner.py) — Run release commands through ``conjure`` host sessions.
- [`sessions.py`](sessions.py) — Open the ``conjure`` runners the platform builders execute in.
- [`snapshot.py`](snapshot.py) — Freeze one release of one project into ``lib/<kind>/<name>/<version>``.
- [`source_packs.py`](source_packs.py) — Content-addressed packaging of project source for remote builds.
- [`upload.py`](upload.py) — Safe package-registry upload helper.
- [`versioning.py`](versioning.py) — Strict semantic-version operations.
- [`vsix.py`](vsix.py) — Build deterministic editor extension archives without installing them.
- [`wiki.py`](wiki.py) — Synchronize a local ``wiki/`` directory with the repository's GitHub Wiki.

### Subdirectories

- [`build_cache/`](build_cache/README.md) — Cache the pieces a build guest downloads (interpreter, pip cache, Inno Setup) in the partition store on the first run, then preload only what the guest lacks on the next run. Design: Task 22C of `docs/superpowers/plans/2026-10-24-maire-evocator-partition.md`.
- [`guest/`](guest/README.md) — One-time SSH bootstrap scripts for stationer build guests.
- [`partition/`](partition/README.md) — Content-addressed partition engine for stationer.
- [`portable/`](portable/README.md) — This package is an implementation detail of `tools.stationer`. It compiles a small Windows PE, Linux ELF, or macOS application launcher and appends the platform-specific `.pyz` plus optional runtime resources.
- [`templates/`](templates/README.md) — Rendered ``@@NAME@@`` templates consumed by the builders and workers.

<!-- exactus:inventory:end -->
