# Standalone MCP application

`echo.py` defines a safe example application using `mcp_shipyard` only.
`__init__.py` identifies the example package.

From the repository root, run:

```sh
python -m mcp_shipyard serve \
  --application examples.tools.mcp_shipyard.echo:create --principal example-user
```

Send newline-delimited MCP requests on stdin. The launcher, not an MCP
request, selects the trusted factory and establishes the local identity.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples of independent MCP applications using the shared toolbox host.
- [`echo.py`](echo.py) — Create a small MCP application with no Exactus or District dependency.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
