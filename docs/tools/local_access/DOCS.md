# local_access — Extended Documentation and API Reference

`local_access` decides, fail-closed, whether an HTTP request came from a
client on the same local network, so a service that is also published through
a tunnel can send those clients to its private `ip:port` instead.

## Why a destination proof

A peer address alone is not enough: a tunnel agent on the host connects from
loopback or the host's own LAN address, and `Host`, `Forwarded` and
`X-Forwarded-For` are caller-controlled. A request is local only when all of
these hold:

1. the socket peer is inside `LanPolicy.networks`;
2. the peer is not in `excluded_peers` (router, tunnel agent, this host);
3. a listener adapter vouched for the destination (`server` address of the
   accepted socket) and it is one of `LanPolicy.destinations`.

## Modules

| Module | Responsibility |
| --- | --- |
| `policy.py` | `LanPolicy` (`from_values`, `discover`, `from_pyproject`), `classify()` returning a `LanDecision` with a reason such as `direct_lan`, `peer_not_allowed` or `destination_unverified`. |
| `transport.py` | ASGI adapters: `private_listener` (vouches for its own private address; ingress isolation is the operator's responsibility), `public_listener` (strips claims, adds none), `UnixSocketProof` (POSIX, ownership and mode checks). |
| `guard.py` | `inject_local` injects a leading `local_accessed: bool` into FastAPI endpoints; `required=True` answers `404` to non-LAN clients and raises `PermissionError` for direct calls. `add_local_route` registers decorated endpoints. |
| `urls.py` | `lan_urls(policy=..., port=...)` lists the direct URLs, IPv4 first. |

Configuration: `[tool.local_access]` with `networks`, `destinations` and
`excluded_peers`, read by `LanPolicy.from_pyproject(path=...)`.

## District integration

District binds a dedicated socket on the host's LAN address. It wraps its
application with `private_listener` and builds a `LanPolicy` from
`LanNetwork.addresses()` (`tools/district/lan_access.py`). A `lan` pairing
token is then redeemable only by a peer that is on the network *and* arrived
on that socket. Requests reaching the loopback socket, such as those relayed
by a tunnel agent, never qualify.

## Limits

Not production certified. The private TCP adapter cannot verify firewall or
router rules, and the original destination before NAT cannot be recovered
from ASGI metadata. The Unix-socket adapter does not prove the request used
that socket.
