# `local_access/`

Fail-closed LAN detection. A service that is also reachable through a public
tunnel (see `tools.charter`) can tell which clients sit on the same network
and send them to the private `ip:port` instead.

```python
from fastapi import FastAPI
from local_access import LanPolicy, inject_local, lan_urls

policy = LanPolicy.discover()          # private interface addresses
print(lan_urls(policy=policy, port=8765))   # ('http://192.168.1.23:8765',)

app = FastAPI()

@app.get("/private")
@inject_local(required=True, policy=policy)
async def private(local_accessed: bool) -> dict[str, bool]:
    return {"local_accessed": local_accessed}
```

`[tool.local_access]` in `pyproject.toml` (`networks`, `destinations`,
`excluded_peers`) is read by `LanPolicy.from_pyproject(path=...)`.

## Security model

Not production certified. A request is local only when its socket peer is in
`networks`, is not an `excluded_peers` entry (the router, the tunnel agent,
this host) and a listener adapter vouched for the destination
(`local_access.transport`). `Host`, `Forwarded` and `X-Forwarded-For`
are never trusted. The private TCP adapter declares that ingress is already
isolated by the firewall; it cannot verify that. Direct calls to a
`required=True` endpoint raise `PermissionError`. The Unix-socket adapter is
POSIX-only and checks ownership and permission bits only.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Fail-closed LAN detection so local clients can skip the public tunnel.
- [`__main__.py`](__main__.py) — Module entry point for ``python -m tools.local_access``.
- [`errors.py`](errors.py) — Typed errors shared by every local-access component.
- [`guard.py`](guard.py) — FastAPI integration: inject and enforce the LAN classification.
- [`policy.py`](policy.py) — LAN policy and fail-closed classification of transport metadata.
- [`pyproject.toml`](pyproject.toml) — Provide pyproject toml content.
- [`transport.py`](transport.py) — Listener isolation adapters with conservative transport classification.
- [`urls.py`](urls.py) — Pick the direct LAN address a client should use instead of a tunnel.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
