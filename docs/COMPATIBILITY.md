# Compatibility matrix — UH × UHB × Python

`uh setup --full` and `uh doctor` enforce this matrix fail-closed, and the
runtime enforces it too on the UHB **actually used**, in this order:
1. If a UHB server already answers on the configured loopback URL
   (`UH_UHB_URL`, default `http://127.0.0.1:8101`), UH reads its `GET /status`
   (the only UHB request sent before the verdict) and judges the version it
   announces: in range → allowed; out of range, missing/unreadable version,
   non-200 or silent `GET /status` → refused fail-closed with the cause named.
2. Otherwise, UH judges what `uhb_spawn` would launch: a checkout found by
   `find_checkout()` first when present — a compatible checkout is used even
   if an older `uhb` package is installed in UH's venv — and only without a
   checkout the installed package in the interpreter `uhb_spawn` would choose.
   An unreadable version (missing `uhb/__init__.py`, bad metadata or failing
   probe) is refused fail-closed; absent everywhere leaves UH usable without UHB.

The runtime verdict is cached for `uh.setup.RUNTIME_CACHE_TTL` = **5 seconds**
(short-lived); any successful installation or update performed by
`uh setup --full` calls `invalidate_runtime_cache()` immediately before and
after the pip/pipx command, so a stale refusal never survives an update. The
same gate closes `uhb_spawn` (launch and `/shutdown`), `Uhbtoolset`, the machine
panel, runs, RAG/SiYuan proxies and the dream pass before any other HTTP call.
A cache miss can spawn a short Python subprocess (bounded by the probe timeout of
10 seconds) to read the installed package version; async web routes invoke the
gate and their synchronous UHB clients through `asyncio.to_thread`, so that probe
never blocks the ASGI event loop.

| UH | UHB (`uhb-harness`) | Python | Status |
| --- | --- | --- | --- |
| 1.11.x (`main`) | `>=0.4.0,<1.0.0` | 3.10–3.13 | tested |
| 1.11.x | `<0.4.0` or unreadable | any | refused (incompatible) |
| 1.11.x | any | `<3.10` | refused (Python too old) |

## Sources of truth

- UH floor: `pyproject.toml` (`requires-python = ">=3.10"`) and `uh.setup.MIN_PYTHON`.
- UHB floor: `pyproject.toml` of UHB (`requires-python = ">=3.10"`), its CI matrix
  `3.10`–`3.13`, and `install.sh` / `install_services.sh` / `install_services.ps1`
  which all enforce `>=3.10` (tested in UHB's `uhb/tests/test_python_floor.py`).
- UH/UHB version range: `uh.setup.MIN_UHB_VERSION` and `MAX_UHB_VERSION`; the
  minimum 0.4.0 is the UHB release whose `/status` publishes the approval policy
  and contract UH relies on.

## CI evidence

The UH CI workflow runs the `integration-uhb` job against the pinned UHB checkout
(`9d13a71`, UHB 0.4.0) on Python `3.10`, `3.11`, `3.12` and `3.13`, and the main
`test`/`web`/`e2e` matrices run UH on Linux, macOS and Windows across the same
four Python versions. A compatibility change updates this table, the constants in
`uh/setup.py`, and the UHB installer test together.
