[![PyPI version](https://img.shields.io/pypi/v/uh-harness.svg)](https://pypi.org/project/uh-harness/)
[![CI](https://github.com/Antoine-Thomas/UH-Universal-Harness/actions/workflows/ci.yml/badge.svg)](https://github.com/Antoine-Thomas/UH-Universal-Harness/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-284543.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-fdc502.svg)](https://pypi.org/project/uh-harness/)

# UH — Universal Harness

A local-first agent harness for your desktop: a conversation with tools, a cockpit in its own
window, sessions that survive, and a model you choose — local, free, or paid. One runtime
dependency (`httpx`), no account, and no API key required on first launch.

![The UH cockpit: sessions on the left, a real turn in the middle with its tool card, the context gauge and model selector on top, the configuration column on the right](https://raw.githubusercontent.com/Antoine-Thomas/UH-Universal-Harness/main/docs/assets/cockpit.png)

*A real turn, not a mock-up: `qwen3:8b`, asked to look at a notes folder, called a tool through a
filesystem MCP server, read the files it returned, and answered in French. Nothing is staged.*

UH is two programs, and it matters which one you install:

| | What it is | Needs |
|---|---|---|
| **UH** — `uh-harness` | The harness: agent loop, tools, memory, sessions, cockpit, CLI | Python ≥ 3.10 |
| **UHB** — `uhb-harness` | The backend: model routing, tool catalogue, approval gate, local brain (RAG, SiYuan) | Python ≥ 3.10 |

UH runs on its own; UHB is optional and adds routing across providers, a single place where
approvals are minted and checked, and the second brain. They talk over loopback HTTP, and UH
refuses a call it cannot account for — see [Permissions](#permissions-and-modes).

- **A real agent loop, not a chat wrapper.** `run_turn` executes the tools the model asks for,
  feeds the results back, and stops at a hard `max_iterations` budget.
- **A contract, not a framework.** Toolsets declare a JSON schema, refuse unknown arguments and
  return errors the model can read; the dangerous toolset is off unless you enable it.
- **A traced fallback.** Ollama first, then Cloudflare, DeepSeek, the local gateway and the free
  router — and every switch is printed, never silent.
- **Sessions and a UI that stay local.** SQLite with full-text search; the cockpit is served from
  `127.0.0.1` behind a per-process token.

## Install

### The published release

```bash
pip install uh-harness            # Python 3.10+
uh                                # console: picks a local model, starts chatting
pip install "uh-harness[web]" && uh web    # the cockpit
```

This installs the latest **release on PyPI**, which is not always `main`. If you are trying a
change merged yesterday, use the source install below and check `uh --version` afterwards: both
paths succeed while giving you different code.

### From source (what `main` contains)

```bash
git clone https://github.com/Antoine-Thomas/UH-Universal-Harness.git
cd UH-Universal-Harness
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # Linux, macOS
uh --version && uh doctor
```

Windows, step by step with every command marked `[verified]` or `[not run]`:
[docs/INSTALL_POWERSHELL.md](docs/INSTALL_POWERSHELL.md). It covers the failure nobody
diagnoses: two Pythons on `PATH`, where `python -m pip` installs for a different interpreter
than the one `uh` runs on. Where a connection lives (and where it does not), and the pip ceilings
that keep a shared interpreter quiet, are in
[docs/INSTALL.md](docs/INSTALL.md#where-to-connect-things).

### Upgrading or reinstalling (Windows)

`uh upgrade` does the whole pass: it stops the other UH processes (they hold `uh.exe`, which is
why `pip` answers `WinError 32`), purges the pip cache, reinstalls with `--force-reinstall
--no-cache-dir`, refreshes the Desktop shortcut, and — when it *is* `uh.exe` — hands the install
to a detached console and leaves first. It runs on the interpreter behind `uh`; check `uh doctor`
first, because `python -m pip` installs for the `python` on `PATH` and the two can differ.

```powershell
uh doctor            # shows the interpreter that runs uh
uh upgrade --dry-run # prints the exact pip command, changes nothing
uh upgrade           # stops UH, purges the cache, reinstalls, refreshes the shortcut
```

When `uh upgrade` cannot run, the manual sequence and the "if it is still wrong" cases are in
[docs/INSTALL.md](docs/INSTALL.md#clean-manual-upgrade-windows). To uninstall, remove `uh-harness`
with that same interpreter ([docs/INSTALL.md](docs/INSTALL.md#uninstall)); your data in `~/.uh`
is kept.

## First run

Nothing configured, in order: an installed Ollama model; else UH asks before downloading
`qwen2.5:0.5b` (~400 MB, smallest tool-capable) — answer `o` to download, `N` to refuse and
remember that refusal; `uh --pull-default-model` allows the download without asking, and a
non-interactive run never downloads without that flag; else a local OmniRouter gateway; else a
provider you added; else a guided setup that explains where to get a free key and stores it in
`$UH_HOME/keys.toml` (mode 0600). UH ships **no key**: a published key is a stolen key.

```bash
uh providers list             # registered providers and whether they are usable
uh keys add <name>            # stored in $UH_HOME/keys.toml, never printed back
uh model list|pull <name>     # local models, with progress on stderr
uh chat [prompt]              # streamed, saved; --once for one line
uh sessions search <query>    # FTS5 across every message
```

### Optional backend: UH + UHB

Your first turn needs only UH. Once it works, add UHB when you want the optional backend
(routing across providers, unified approvals, the second brain):

```bash
uh setup --full        # checks Python/UH/UHB compatibility, then asks before installing UHB
uh doctor              # UHB row shows the detected version and the supported range
```

`uh setup --full` installs `uhb-harness` in the environment that actually runs UH — through
`pipx inject` when UH was installed with `pipx`, otherwise `python -m pip install` — and never
installs without explicit consent (`--yes` for non-interactive use). The supported matrix is
UH 1.11.x × UHB >=0.4.0,<1.0.0 × Python 3.10–3.13: see
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md). UH looks for UHB on `http://127.0.0.1:8101`;
point elsewhere with `UH_UHB_URL` (loopback only — a remote URL is refused, never contacted).
`uh web` starts UHB itself when it finds a checkout (`UH_UHB_PATH` for an unusual folder), waits
5 s on `GET /status`, and kills it with the UI; if it fails, one warning line and the `uhb` tools
are simply absent. `uh web --no-uhb` is the honest way to see UH alone.

For a source checkout instead of the installed package:

```bash
# POSIX
git clone https://github.com/Antoine-Thomas/UHB-Universal-Harness-Backend.git
cd UHB-Universal-Harness-Backend
python -m venv .venv && .venv/bin/python -m pip install -e .
.venv/bin/uhb run --port 8101 --mode dev     # terminal 1
```

```powershell
# Windows (PowerShell)
git clone https://github.com/Antoine-Thomas/UHB-Universal-Harness-Backend.git
Set-Location UHB-Universal-Harness-Backend
python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\uhb.exe run --port 8101 --mode dev     # terminal 1
```

`uhb` lives in the virtualenv, so invoke it by that path or activate the environment
first (`source .venv/bin/activate`, or `.\.venv\Scripts\Activate.ps1` on Windows):
activating also puts `uhb` on `PATH`.

## What it contains

- **Cockpit.** `uh web` is a three-column window with dockable panels — API keys, providers,
  models, second brain, memory graph, decision trace, telemetry, data hub — plus a command
  palette, light/dark themes, and a stop button that stops the stream. `uh web --app` opens it
  chromeless with its own profile; `uh install-shortcut` puts it on the Desktop (Windows).
- **MCP client.** `[[mcp.servers]]` attaches external servers over stdio; their tools reach the
  loop: `mcp__<server>__<tool>`, with a per-server allowlist and every failure returned as a

![The Connexions panel: sub-tabs (tools, MCP, UHB, infra, tasks, extensions), the cloud storage template on top, the MCP servers section below](https://raw.githubusercontent.com/Antoine-Thomas/UH-Universal-Harness/main/docs/assets/connections.png)

  tool result instead of a crashed turn ([docs/MCP.md](docs/MCP.md)). Cloud connections (AWS S3,
  Google Drive) are written from the same panel, secrets kept out of `config.toml`.
- **Machine panel.** UH does not guess what your machine can run: it asks UHB for the measured
  profile and offers the largest catalogue entry that fits with a 0.8 GB margin. Nothing
  downloads without a click on a button that names the size.

![The Machine panel: the measured profile (RTX 3070 Ti, 5.6 GB of VRAM free out of 8), the recommended model with its download button, and an alternative with its « à vérifier » badge](https://raw.githubusercontent.com/Antoine-Thomas/UH-Universal-Harness/main/docs/assets/machine.png)

- **Night pass.** `uh dream --now` (or the idle daemon, or the 03:00 task) reads SiYuan, the RAG,
  the installed skills and the configured MCP servers, then proposes ideas *and* workflows that
  name real tools. It never calls one: a 03:00 job that can write through somebody else's server
  with nobody awake is a data-loss story with a cron entry.
- **Self-repair with a brake.** `uh fix` asks for a unified diff, proves it with
  `git apply --check`, applies it on `fix/auto-<stamp>`, runs your `--check` commands and
  **reverts** if one fails. It never commits and never pushes.

![The diff modal: « Le patch s'applique (git apply --check) », the unified diff, and two buttons](https://raw.githubusercontent.com/Antoine-Thomas/UH-Universal-Harness/main/docs/assets/self-repair.png)

## Architecture

![UH and UHB: the cockpit on the left, the backend and what leaves the machine on the right](https://raw.githubusercontent.com/Antoine-Thomas/UH-Universal-Harness/main/docs/assets/uh-architecture.png)

UH owns the conversation and the transcript; UHB owns the decision — which model, which tool,
whether an action is allowed. Two rules the code keeps: a provider whose key is absent is
**skipped, never called**, and UHB is only reachable over loopback — the `uhb` toolset is not
built at all when `GET /modes` does not answer within a second.

The whole picture, modules and data flow: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Permissions and modes

Modes: `chat`, `dev`, `review`, `observe`. `chat` is read-only, and the tools offered in a
read-only mode are **derived from each tool's declared effects**, not from a list somebody must
remember to update.

When an action needs approval, UHB mints a single-use nonce covering the action *and* the state
of the file it names (SHA-256 of the content, or `absent`). UH declares the target path at mint
time, refuses a relative path, and refuses to execute when the echo is missing; if the file
changed in between, UHB answers `409 target_state_changed` and nothing runs. The codes reach you
translated: `target_state_changed`, `target_unreadable`, `target_outside_workspace`,
`approval_capacity`, `canonical_payload_drift`.

`execute_code` is the exception: off unless `UH_UHB_EXECUTE=1`, and gated twice — a nonce UHB
mints for *that* snippet, and the operator's secret, which UH reads (`UHB_OPERATOR_TOKEN`, else
`~/.uhb/operator-token`) and never creates. It is distinct from the shutdown token on purpose:
being allowed to stop the stack is not being allowed to run code in it.

**Nothing is silent.** A provider whose key is missing is skipped, never attempted, and every
switch is printed (`fallback: ollama -> cloudflare (reason: no local model installed)`). A `429`
parks the key for its `Retry-After`, three failures open a circuit breaker, and the provider that
really answered is shown by `uh router status`. Remote access is off by default and asks for
explicit consent — free tiers routinely keep requests. Catalogue entries carry the date they were
checked; `UNVERIFIED` ones stay out of the automatic chain ([docs/ROUTER.md](docs/ROUTER.md)).

**The cockpit is a server, even on loopback.** It binds `127.0.0.1`; a 43-character token is
accepted once as `?token=` then kept in an `HttpOnly; SameSite=Strict` cookie; every `/api` route
answers 401 without it; `Host` and `Origin` are checked (no CORS); strict CSP without
`unsafe-inline`; `X-Frame-Options: DENY`; the terminal toolset is disabled unless
`--allow-terminal` (in the cockpit and in `uh chat`); the bare `uh` console offers no
terminal — use `uh chat --allow-terminal`; no provider key is ever returned by the API.

## Tools

| Toolset | Tools | Notes |
| --- | --- | --- |
| `file` | `read_file`, `write_file`, `patch`, `search_files`, `read_pdf` | confined to the workspace. `read_pdf` appears only when `pypdf` is installed |
| `terminal` | `run_command` | blacklist plus timeout, **not** a sandbox; off in the cockpit and in `uh chat` unless `--allow-terminal`; never offered in an unknown or read-only mode (the bare `uh` console never offers it) |
| `memory` | `memory_read`, `memory_write` | one flat file, sections |
| `web_search` | `web_search(query, max_results)` | DuckDuckGo HTML, no key, up to 5 results |
| `uhb` | `uhb_status`, `uhb_modes`, `uhb_route` | control plane, loopback only; none of them spends a token (`uhb_route` returns the plan without running it) |
| `mcp:<server>` | whatever that server publishes | one toolset per entry, built only after the stdio handshake ([docs/MCP.md](docs/MCP.md)) |

`/web <query>` runs the search directly from the console, without a model call; `/web` alone
serves the cockpit in a background thread and the console keeps answering.

## Where UH writes

The workspace is the root: `--workspace`, then `UH_WORKSPACE`, then the current directory —
**unless** it is a system directory (`C:\Windows`, `/etc`, `/usr`…), in which case UH uses
`~/uh-workspace` and says so. Writes may leave the workspace only into declared paths:
`~/Desktop`, `~/Documents`, `~/Downloads`, `~/uh-workspace`, plus `UH_ALLOWED_PATHS`. System
directories are never writable, whatever the list says.

Refusals say what to do (`refused: '~/secret.txt' is outside the workspace … (hint: /workspace
<path>)`). The shell guard checks the obvious write shapes (`>`, `mkdir`, `tee`, the destination
of `cp`/`mv`…); a program that writes on its own still goes through. The file toolset is the
enforced path; the shell stops accidents, not a determined author. Full rules:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and `uh map`.

## CLI surface

```
uh                      console (piped: help, unchanged; no terminal — use `uh chat --allow-terminal`)
uh doctor               environment report (python, httpx, git, ollama, store, disk, keys)
uh chat [prompt]        agent loop with file/terminal/memory tools (--once, --session, --no-stream, --allow-terminal)
uh web [--app]          cockpit on 127.0.0.1:8765 (--port, --allow-terminal, --no-uhb)
uh sessions list|show|search|resume|delete
uh model list|pull      local models          uh providers list|add|test|remove
uh keys list|add|remove keys, values never shown
uh router status|serve|token      OpenAI-compatible endpoint on 127.0.0.1:8780
uh --local-only chat ...         forbid every remote call, whatever the config says
uh fix "<problem>" [--apply --check <cmd>]   a diff that must apply
uh dream --now          one read-only night pass: sources, findings, ideas, workflows
uh config show|get|set|path      uh memory show|migrate      uh docs [--open]
uh upgrade [--restart]  uh install-shortcut      uh schedule run      uh map      uh skills
```

`uh config` layers `defaults < ~/.uh/config.toml < ./uh.toml < UH_* environment < CLI flags`, and
`uh config show` prints the source of every value. The store is `$UH_HOME/uh.db` (`~/.uh`),
schema v1, WAL, FTS5; a database written by a newer build is refused, never downgraded.

## Documentation

| Document | What it answers |
| --- | --- |
| [docs/INSTALL.md](docs/INSTALL.md) | every install path, the Windows traps, clean manual upgrade |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | modules, data flow, where state lives |
| [docs/API.md](docs/API.md) | the HTTP surface, guarded by a drift test |
| [docs/MODELS.md](docs/MODELS.md) | local models, what fits in your VRAM, and their licences |
| [docs/MCP.md](docs/MCP.md) | connecting an MCP server, cloud storage |
| [docs/ROUTER.md](docs/ROUTER.md) | the free-provider router, what is verified and what is not |
| [docs/PROVIDERS.md](docs/PROVIDERS.md) | transport, endpoints, fallback order, Hugging Face, remote access |
| [docs/ROUTER_SERVE.md](docs/ROUTER_SERVE.md) | `uh router serve`, from another app |
| [docs/SLASH_COMMANDS.md](docs/SLASH_COMMANDS.md) | the console inventory |
| [docs/RELEASING.md](docs/RELEASING.md) | how a version is cut, tested and published |
| [docs/ROADMAP_UH_V2.md](docs/ROADMAP_UH_V2.md) | what is planned, and what is deliberately not |

`uh docs` opens the embedded manual with no network access. The console's `/help` lists every
slash command; a command it does not know is refused with the closest match, never sent to the
model.

## Status

Version `1.11.3` in `pyproject.toml` and `uh/__init__.py`. A merge to `main` is **not** a release:
publishing needs a version bump, a finished changelog, a tag and a GitHub Release
([docs/RELEASING.md](docs/RELEASING.md)), so PyPI can lag `main` and the two are not
interchangeable.

The suite is the measurement, not a number in this file: `pytest` (unit) and `pytest -o
addopts="" -m e2e` (end-to-end, a real server and a real browser), on Linux, macOS and Windows,
Python 3.10 to 3.13. Screenshots in this README come from the running application and are
replaced when the interface changes — never from a mock-up.

**Known gaps.** A browser session binds one provider, while the automatic chain applies to
`uh chat` and the console: the fallback parity between the two is still open. Model choices, their
memory footprint and their licences are in [docs/MODELS.md](docs/MODELS.md) — one of them is not
MIT, so read it before building a product on top.

## License and name

MIT — see [LICENSE](LICENSE). `uh-harness` is **not** the `universal-harness` package on PyPI
(different project, different author, AGPL-3.0): nothing here shares code, data or
infrastructure with it. Import name `uh`, command `uh`, repository
`Antoine-Thomas/UH-Universal-Harness`, backend `UHB-Universal-Harness-Backend`.
