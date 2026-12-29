# District integration artifacts

Distribution and build outputs for this integration belong here.

- `build/` holds temporary build staging, cleaned after each build.
- `dist/` holds verified distribution archives.

From the repository root:

```shell
uv build --wheel --sdist \
  --out-dir artifacts/hook/tools/district/dist tools/district
```

The archives are the existing District distribution with its canonical
`hook.tools.district` implementation. There is no separate District-Hook Shipyard
distribution. Generated outputs are excluded from source archives.

<!-- exactus:inventory:start -->
## Directory contents

### Files

No direct files besides this README.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
