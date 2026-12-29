# `local_access/`

Documentation for `tools/local_access`: fail-closed LAN detection so tunnelled services can send local clients to a private `ip:port`.

See [DOCS.md](DOCS.md).

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`DOCS.md`](DOCS.md) — `local_access` decides, fail-closed, whether an HTTP request came from a client on the same local network, so a service that is also published through a tunnel can send those clients to its private `ip:port` instead.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
