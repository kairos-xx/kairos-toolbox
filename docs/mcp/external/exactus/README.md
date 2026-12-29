# `exactus_mcp/`

Architecture decisions for the Exactus MCP service.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`ADR-0001-SESSION-ENVIRONMENTS.md`](ADR-0001-SESSION-ENVIRONMENTS.md) — Status: proposed; the job, progress, result, cancel and monitor layer it builds on is implemented but untested (see Verification)

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->

Select native clients using either `--target` or `--targets`. Both accept
multiple space-separated names, can be repeated, and deduplicate selections.
The same selection applies to installation and removal:

```sh
python mcp/external/exactus/install.py --targets cursor claude-code --url http://127.0.0.1:8730/mcp
python mcp/external/exactus/install.py --uninstall --target cursor claude-code
python mcp/external/exactus/install.py --list-targets
```
