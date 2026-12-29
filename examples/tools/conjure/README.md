# `conjure/`

Runs the real ``JobApi`` on a loopback ``http.server``: ``Credentials`` authenticates an API key to a principal with ``submit``/``read`` scopes, ``SqlJobStore`` keeps the queue in in-memory SQLite, and ``serve`` binds it to an OS-chosen port. The example then submits a pinned-image job, reads it back, fetches metrics, and shows the 401/403 refusals the API returns for missing or under-scoped keys.

Output: request/response transcript on stdout only — no files.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for conjure.
- [`__main__.py`](__main__.py) — Execute the conjure example.
- [`run.py`](run.py) — Run the conjure job service on loopback and submit a job over HTTP.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
