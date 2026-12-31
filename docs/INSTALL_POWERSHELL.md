# Installing UH on Windows, from PowerShell

The short version is three commands (§2). This page exists for the machine where those
three commands are not enough: a second Python, an Ollama that is not running, a UHB that
never answers, a port already taken.

Every command is marked:

- **`[verified]`** — run on the reference machine on 2026-11-30, and the text after it is the
  output it returned, trimmed.
- **`[not run]`** — not executed in that session. It is a procedure to follow, not a
  measurement: if it fails, the message is the diagnosis, not this page.

Two rules come before any command. `uh doctor` reads its checks from the interpreter it is
running on, so a `python` that is not that interpreter is the first thing to rule out. And
`uh web` serves a tokenised loopback URL — never bind it to a public interface.

## 1. Which Python is which

```powershell
python --version
uh --version
uh doctor
```

**`[verified]`** `python --version` → `Python 3.11.16`, while `uh doctor` reported
`python: ...\Python310\python.exe` and `3.10.11 (>= 3.10)`. Two interpreters, one command
name: `python -m pip install` installs for the first, `uh` runs on the second. That is the
single most common "I installed it but the version did not change".

**`[verified]`** `uh --version` → `uh 1.9.2`.

**`[verified]`** `uh doctor` → ten `[OK]` lines and `doctor: healthy, no warnings`. What it
checks, in order: python (`>= 3.10`), the installed package path, `httpx`, `git`, Ollama's
`/api/tags`, OmniRouter's config, the workspace (cwd, writable), `$UH_HOME`, the SQLite store
(schema, size, fts5), free disk, then the config and key files as `[INFO]`. Nothing is
written, nothing is started.

## 2. Install

```powershell
python -m pip install uh-harness
uh --version
uh doctor
```

**`[not run]`** the `pip install` line. If it succeeds and `uh --version` still prints the old
number, read §1 again before reinstalling.

From a checkout, for development:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uh --version
```

**`[not run]`** the four lines above. Activation is a policy decision on some machines
(`Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` for the current shell
only, not a machine-wide change).

## 3. Upgrade, when the install is damaged

```powershell
uh upgrade --dry-run   # prints the command, changes nothing
uh upgrade             # stops UH processes, purges the pip cache, reinstalls, refreshes the shortcut
uh upgrade --no-clean  # plain pip install --upgrade
```

**`[not run]`** all three. `uh upgrade` stops the processes that hold `uh.exe` and the web
port (otherwise Windows answers `WinError 32`), then reinstalls with
`--force-reinstall --no-cache-dir`, then rebuilds the Desktop shortcut.

## 4. A local model (optional but recommended)

```powershell
ollama list
ollama pull qwen3:8b
```

**`[verified]`** `ollama list` → five tags on the reference machine
(`qwen3.5:9b`, `qwen3:8b`, `qwen2.5:7b`, `lfm3:latest`, `qwen2.5:0.5b`).

**`[not run]`** the `pull` (a multi-gigabyte download). UH picks a local model of **3B or
more**: with only small tags installed, `uh doctor` stays `[OK]` on Ollama while every turn
falls back to a cloud provider, and says so in its reasons.

No Ollama at all is a supported configuration: the provider chain skips the local link and
starts at Cloudflare, then DeepSeek, then OmniRoute, then the free router. A provider whose
key is absent is skipped, never called.

## 5. The cockpit

```powershell
uh web
```

**`[not run]`** — this starts a server, so it was left to the reader. It prints a tokenised
`http://127.0.0.1:8765/#token=...` URL; opening the bare host without the token is refused.
Closing the browser tab does **not** stop the server.

```powershell
uh web --quit-existing
```

**`[not run]`** — stops the instance that owns the UH ports (8765-8775) and nothing else. In
the web UI, *Quitter UH* (the power button in the Configuration header) does the same. A
`uhb.exe` spawned by an earlier instance survives both; `docs/INSTALL.md` has the narrow
PowerShell script that also handles it, and it deliberately skips anything whose path
mentions `wazuh`/`ossec`.

## 6. The control plane (UHB), if you want policy

```powershell
# terminal 1 - from the UHB checkout, with its .venv active (or .\.venv\Scripts\uhb.exe)
uhb run --port 8101 --mode dev

# terminal 2 - UH, in the project you want to work on
uh
```

**`[not run]`** both. UH looks for UHB on `http://127.0.0.1:8101` and nowhere else. For
another port:

```powershell
$env:UH_UHB_URL = "http://127.0.0.1:8188"
uh
```

**`[not run]`** — a remote URL is refused, never contacted. If `GET /modes` does not answer
within one second, the `uhb` toolset is simply not built: the three read-only tools
(`uhb_status`, `uhb_modes`, `uhb_route`) are absent from the turn, and no token was spent
finding that out.

## 7. Keys

Keys are never passed on a command line and never written in a file this repository tracks.
`uh` stores them in `$UH_HOME\keys.toml` (best-effort `0600`; NTFS ACLs do the real work —
`uh doctor` reports `keys present (best-effort 0600 on Windows)`). **`[verified]`** on that
line only; the write itself was not exercised.

## 8. What "installed correctly" looks like

Four facts, all cheap:

```powershell
uh --version                     # the number you expect
uh doctor                        # "doctor: healthy, no warnings"
uh web                           # a tokenised loopback URL, not a 403
Invoke-RestMethod http://127.0.0.1:8101/modes   # only if UHB is running
```

**`[verified]`** the first two. **`[not run]`** the last two.

## 9. Troubleshooting, by symptom

| Symptom | First check |
|---|---|
| `uh: command not found` after `pip install` | §1 — the `python` on `PATH` is not the one `pip` installed into |
| `WinError 32` on upgrade | UH is running: close the console and the web UI, or `uh upgrade` (it stops them) |
| `uh web` shows a 403 | the URL needs its `#token=` fragment |
| every turn is slow and cloud-based | `ollama list` — no tag ≥ 3B, so the chain starts at Cloudflare |
| UHB tools missing from `/tools` | `GET /modes` on 8101: nothing answering, or slower than a second |
| the model is not the one you asked for | `--provider` means one provider and no fallback; without it, the chain decides |
