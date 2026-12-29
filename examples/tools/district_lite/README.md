# `district_lite/`

Builds a self-contained ``client.pyz`` archive embedding a ``preset.json`` (environment id, bearer token, broker routes, expiry), then runs the real ``client_main`` against a scripted broker transport — no network. It submits a ``run -- echo example`` job, streams its logs, propagates the job exit status, and finally calls ``info`` to print the preset the archive actually carried.

Output: ``artifacts/examples/tools/district_lite/client.pyz`` plus the job transcript.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for district_lite.
- [`__main__.py`](__main__.py) — Execute the district_lite example.
- [`run.py`](run.py) — Run the District-lite client against a scripted loopback broker.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
