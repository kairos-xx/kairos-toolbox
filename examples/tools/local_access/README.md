# `local_access/`

Exercises the deterministic core of the local-access policy: ``LanPolicy.from_values`` parses CIDR networks, vouched listeners and excluded peers, then ``classify`` decides each request from two untrusted facts alone — the socket peer and the listener an adapter vouched for. Forwarding headers are deliberately never consulted; every case prints its ``LanDecision`` and machine-readable reason.

Output: decision table on stdout only.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for local_access.
- [`__main__.py`](__main__.py) — Execute the local_access example.
- [`run.py`](run.py) — Classify request peers against a local-access policy.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
