> **Point de repli stable recommandé (PyPI) :** `v1.9.2` — installation directe : `pip install "uh-harness[web]==1.9.2"` (fermeture propre à la fermeture de la fenêtre cockpit + passe visuelle P5-UI).
# UH V2 — the unified cockpit

Source of truth for the order of work. Written 2026-11-13, at UH **1.1.0**
(sandbox closed, console stable, UHB Niveau 2 wired: `uhb_status`,
`uhb_modes`, `uhb_route`).

Nothing below is a promise about dates. It is a promise about **order** and
about **what must be true before the next phase starts**.

---

## 1. Vision

**One console.** UH becomes the single entry point. `uh web` starts UHB — the
second brain — as a child process, waits for it to answer, and stops it on exit.
The user opens one thing, sees one window, and never manages two terminals.

**The cockpit shows the machine working.** The web UI is not a chat box with a
sidebar: it is an instrument panel. Each turn makes visible what happened —
the memory that was consulted (llmwiki, SiYuan, RAG), the route UHB chose and
why, the tools that ran and what they returned — as gauges, flows and cards
rather than prose.

**It repairs itself, and it dreams.** Like `hermes-home-vision`: a guarded
self-repair path (diagnose, propose, apply only what is reversible) and a
night-time process that reorganises memory when nothing else is running. Both
are background work with an audit trail, never silent writes.

**It is watched.** Wazuh's REST API is the alerting spine for processes and
files. Out of scope until phase 5, but the UI must leave room for it.

**The UI is a fusion.** The layout and density of `harness-maxxing` (three
zones, tool cards, a metadata line per turn) inside the visual language of
`Kiro v4.0` (tokens, two themes, collapsible panels, zero build). See
[`docs/UI_REFERENCES.md`](UI_REFERENCES.md) for what was measured in both.

---

## 2. Phases — the coding order

### P0 — done (1.0.0 → 1.1.0)

Sandbox (workspace rules, whitelist, `/workspace`, shell write/delete guard),
Ctrl+C, `uh upgrade`, usage metrics, provider errors, UHB Niveau 1 + Niveau 2.

### P1 — done (UX: console + web)

Nine tasks, each landed as its own commit with tests on a green suite. The table
below is the contract that shipped, not a plan: the console tasks (6, 8) and the
web tasks (1-5, 7, 9) were independent, so they landed in the order the day
allowed.

Three did not ship in P1 and are **carried into P2** with the sharper wording
that using the result produced: the slash-command chips with a tier gauge (2),
the session sidebar's folders (3, folder half only — delete shipped) and the UHB
status tab in the right panel (4). Task 5 (`uh web` starting UHB) shipped in P2
the same day it was promised; see below.

| ✔ | # | Task | Contract |
| --- | --- | --- |
| ✅ | 1 | Popular providers: **DeepSeek** and **Kimi** | DeepSeek is a built-in provider, so it is a *builtin* preset: key only, posts to `POST /api/providers/deepseek/key`. Kimi already exists as a custom preset (`https://api.moonshot.ai/v1`, `kimi-k2`). |
| ⏳ | 2 | Slash commands as **buttons with gauges** | `/api/commands` already lists the registry. Render the useful ones as chips above the composer; a chip that plans carries a tier gauge (free / eco / paid) taken from the last `uhb_route` decision, not from a hard-coded colour. |
| 🟡 | 3 | **Delete + folders** in the session sidebar | `DELETE /api/sessions/{id}` exists and cascades (`PRAGMA foreign_keys=ON` verified). Trash icon on hover with a confirm step. "Folder" = a `folder` key in session metadata, `PATCH /api/sessions/{id}` accepting it, sidebar grouping. |
| ⏳ | 4 | **UHB status widget** in the right panel | New tab "Second brain": `GET /api/uhb/status` (UH → UHB, loopback only) showing `connected`, `mode`, `version`, `harness`. The browser never calls UHB directly (CSP stays `'self'`). |
| ✅ | 5 | **`uh web` starts UHB** | Spawn only if the local UHB checkout exists and nothing already listens on the port; wait for `/status` with a timeout; terminate on exit (including Ctrl+C); `--no-uhb` to opt out. Failure to start is a warning, never a crash. Shipped as `uh/uhb_spawn.py`: loopback only, `CREATE_NO_WINDOW`, log in `$UH_HOME/uhb.log`, and a **job object** so the kill reaches the grandchild (`sys.executable` is a shim on Windows). |
| ✅ | 6 | **Explicit console header** | `_run_repl` prints three lines instead of today's single `STARTUP_TIP`: `Web UI: run 'uh web'`, `Update: run 'uh upgrade' (current: vX.Y.Z)`, `Session: /new for a new session · /help for commands`. The version comes from `uh.__version__`, not from installed metadata (a checkout and its wheel disagree). Respects `UH_QUIET`. |
| ✅ | 7 | **UHB status in the header** | When the `uhb` toolset exists (it is built only if `GET /modes` answers), the console adds `UHB: connected (vX.Y.Z) · mode: <mode> · <n> providers`. Absent toolset ⇒ no line, not a warning: a missing UHB is a normal state. One `status()` call at startup, already-bounded by the 1 s probe. |
| ✅ | 8 | **`/web` in the REPL** | **Name already taken**: `/web <query>` runs the direct web search (registry, `_cmd_web`). Contract: `/web` **without argument** starts `uh web` (server + browser) in a background thread and keeps the session alive; `/web <query>` keeps searching. A second `/web` reports the URL already served instead of binding twice. Console keeps working while the UI runs; `/exit` stops the server. |
| ✅ | 9 | **`uh install-shortcut`** (desktop button) | Windows-only subcommand (clear refusal elsewhere): writes `uh-web.ps1` under `$UH_HOME` that runs `uh web`, creates a Desktop `.lnk` via WScript.Shell pointing at it, with the Searching Murphy colours `#284543` (ink) / `#fdc502` (accent) and a gold **UH** monogram. No admin, no auto-start, prints the created path. The icon is generated in pure Python (zlib PNG inside an ICO, 16/32/48/256, no new dependency, no binary asset), and the launcher runs hidden — the browser is the only window. |

### P2 — the cockpit shell

Tokens first (`--bg`, `--surface`, `--border`, `--text`, `--muted`, `--accent`,
`--danger`, `--success`, `--warning`, `--radius`, light + dark), then the
message footer (`model · elapsed · tokens in/out · cost?`), tool cards with a
state colour (ok / refused / error), and an event flow view fed by the existing
SSE stream.

**Landed early, because using the fixed shell hurt** (2026-11-13):

- **the zones move**: two drag handles between the columns (`--sidebar-w`,
  `--right-w`), clamped 180-460 / 200-560 px, persisted in `localStorage`
  (`uh.layout.v1`), double-click to reset, arrow keys when focused, and the
  sessions column collapses with `«`;
- **delete a conversation**: trash icon on hover, one confirm step,
  `DELETE /api/sessions/{id}` (which cascades to the messages);
- **folders**: `folder` key in session metadata, `PATCH {folder}` accepting it,
  sidebar grouped with the named folders above "Sessions", `+ Folder` and the
  per-session folder button;
- **no console window**: the desktop shortcut runs the launcher hidden
  (`-WindowStyle Hidden`), logs to `$UH_HOME/uh-web.log` and shows a MessageBox
  on failure — the browser is the only window;
- **`uh web` starts UHB** (P1 #5, late): found through `UH_UHB_PATH` or the two
  usual layouts, waited for on `GET /status` (5 s), logged, invisible, and killed
  with the UI — including on a close-button kill, through a job object. A
  failure is one warning line; `--no-uhb` opts out;
- **drag a session into a folder**: rows are draggable, folder headers are the
  targets, and the empty-name header unfiles (the only way to undo a filing
  without typing);
- **rename or delete a folder** from its header. A folder is metadata, not a
  row: rename updates every session carrying the value, delete clears it — the
  conversations stay, unfiled, which is what the confirm says;
- **delete a single message** (`DELETE /api/sessions/{id}/messages/{mid}`,
  session-scoped, FTS trigger keeps the index honest): the wrong answer, not the
  whole day;
- **file attachments** with a 4 KB threshold: under it the text is inlined into
  the message, above it only name/size/path go out with a note. Images and videos
  are referenced and labelled honestly (the providers read text). Uploads are
  `$UH_HOME/uploads/<session>/`, a path outside that folder is refused, and
  deleting a session deletes its files;
- **context pruning** (`uh/context.py`): the history is never trimmed, the
  payload is. System prompt + first question + first answer + one summary line +
  the last five messages, tool results over 2 KB truncated, budget from
  `UH_CONTEXT_BUDGET` / config / 75% of the model's native window / 3000;
- **`read_pdf`**: PDF text through pypdf, page ranges, 50 pages and 10 KB per
  call, and the tool only exists when pypdf imports.

Still open, and this is the real P2 backlog:

- ~~the two web-side P1 leftovers~~ — landed late in P2: the **Second brain**
  tab (`GET /api/uhb/status` and `POST /api/uhb/route`, both proxied by UH so the
  CSP stays `'self'`) and the **command chips** (`/tools`, `/web`, `/new`,
  `/clear`, `/help`), which only became meaningful once `POST /chat` sent a
  leading `/` through `uh_commands.dispatch` instead of to the model;
- **the quickstart**: `pip install -e .` is still required before the desktop
  shortcut exercises a working copy. A release, or a `uh install-shortcut
  --from-checkout`, would remove the trap — the shortcut currently runs whatever
  `uh` is on PATH.

### P3 — memory made visible

Read-only first: the cockpit observes before it acts.

**Landed** (2026-11-13):

- **P3.1 — memory routes** (`ec88165`, `uh/memory_view.py`): the wiki is files,
  found through `UH_WIKI_DIR`, `wiki/`, `llmwiki/` or `uhb/hub/wiki`; notes are
  listed with size and date, served only after the path resolves inside the
  root, 200 KB per note. RAG is `index.faiss` + `chunks.jsonl` +
  `manifeste.json` on disk and UHB has **no** route for it, so the payload says
  what is built and `queryable: false` with the reason — it does not fake an
  endpoint. SiYuan reports `configured` and that configuration is necessary but
  not sufficient. `/api/memory/search` crosses `MEMORY.md`, the wiki and the
  FTS5 store in one answer;
- **P3.2 — the Memory tab** (`a006cca`): wiki list and reader, search grouped by
  kind, RAG and SiYuan states, `MEMORY.md` sections. Works with UHB down (a
  banner says which views are limited). No Reindex button: a test forbids the
  word in the JS, because a button that can only fail is worse than a sentence;
- **P3.3 — the Decision view** (`83e0eb8`, `uh/decision.py`): complexity, chain,
  chosen model, **served** model, tokens, budget, payload size, summary,
  duration and its average, recorded at the end of each turn in
  `sessions.metadata.decisions` (last ten) — no migration, a decision belongs to
  a session, not to a message.

**The Decision view is honest about what was not consulted; it must never invent
a datum.** UH does not route every turn through UHB: the router runs when the
model calls the `uhb_route` tool or when the user asks. A turn without it shows
"UHB was not consulted", and a plan requested from the tab is labelled "not
applied to the turn". Two guards pin that down: the panel may only read
`complexity` from the payload or from `/api/uhb/route`, and `ContextManager`
records how the last payload was built (`none` / `summary` / `trim`) so a turn
that dropped its middle is never described as summarised. The context bar
compares the **payload** with the budget, not the turn's cumulative usage.

Still open:

- **P3.5 — two routes in UHB**: `POST /rag/reindex` (+ `GET /rag/status`) and
  `GET /siyuan/blocks`. UHB is a separate repository: the change lands there, and
  only then can UH grow a Reindex button instead of an explanation;
- **P3.6 — wiring**: Reindex and Sync buttons in the Memory tab, once the routes
  exist;
- **summary fidelity**: the summary is written by the **current** provider,
  because routing it through UHB needs a resolver from a route `ref` to a
  (provider kind, model) pair. When that exists, a small model can summarise and
  a large one can keep the decisions.

### P4 — dream mode and self-repair

Self-repair: diagnose → propose → apply what `uh doctor` can verify, one
reversible step at a time.

**Dream mode** is a background pass over memory and documentation, with no human
in the loop while it runs. Five steps, in this order:

1. **read** — `llmwiki/`, `MEMORY.md`, SiYuan, the project docs;
2. **clean** — find duplicates and contradictions (same fact in three files,
   contradicting dates, a version hardcoded in prose); archive what it replaces
   under `dreams/archive/<date>/`;
3. **file** — propose a folder structure for the notes, and apply it only inside
   `dreams/`;
4. **review** — compare the roadmap against `git log`: tasks ticked but not
   committed, commits with no tick; report to `dreams/audits/<date>.md`;
5. **produce** — 5-10 improvement ideas, each with a title, two sentences, and
   the model that produced it, in `dreams/idees/<date>.md`.

What has to exist for that to be a command rather than a ritual:

- a **scheduler**: `uh dream --at 03:00`, `--now` for one pass, `--rollback` for
  the last one. A thread, not a Windows service;
- a **UHB mode** `dream`: read everywhere, write **only** in `dreams/`, `eco`
  tier (no paid model), `max_tokens` per pass. UHB enforces it; UH does not
  promise it;
- a **journal**: `dreams/journal.md`, one line per action (file read, file
  written, backup created, idea produced, model used);
- **reversibility**: a backup before every write, and `--rollback` restoring the
  previous pass from it;
- a **budget cut-off**: when the pass hits its token budget (`usage_snapshot()`),
  it stops cleanly and writes a partial report instead of pretending it finished.

Testable contract:

- `uh dream --now` on a workspace with three duplicated notes produces a report,
  archives the duplicates, appends to the journal, and leaves `llmwiki/` in a
  deterministic state;
- `uh dream --rollback` restores the state before the last pass;
- with UHB down, `uh dream` refuses with one clear line: the modes are the
  guard-rail, and a dream pass without them would write wherever it liked.

"What it does *not* do" is part of the contract: it does not modify `uh/`,
`tests/` or `pyproject.toml`, and its ideas are **proposals**, never applied
patches. Self-improvement stays `route → review → propose → human applies`.

**Multimodal, when a provider actually reads images.** Attachments label images
and videos "the model cannot see it" because UH sends text only. When a provider
adapter supports vision (Claude, GPT-4o, Gemini), the attachment should become a
`content` array in the OpenAI vision shape — `{"type": "image_url", "image_url":
{"url": "data:image/png;base64,…"}}` — built from the stored upload, and the note
becomes "sent inline". Until then the honest note stays: a path in a text message
does not make a picture visible.

### P5 — Wazuh and packaging

Wazuh REST integration (alerts feed in the cockpit), then the `uh-suite`
meta-package so one `pip install` brings UH + UHB.

**Opt-in auto-routing, not a default.** Today UHB is consulted only when the user
asks or when the model calls `uhb_route`; the Decision view says so. A future
`--uhb-auto-route` flag may route every turn through `/route`, but it changes
which model answers every question, so it stays opt-in and off.

---

## 3. Components check against `hermes-home-vision`

Read 2026-11-13. **"Present" means the code exists and is wired where stated** —
none of these was executed for this audit, and none is exercised by UH's 591
tests.

| Component | `hermes-home-vision` | UH | UHB | Verdict |
| --- | --- | --- | --- | --- |
| RAG (hybrid search) | `scripts/rag_hybride/` (indexer, serveur, audit) | — | `uhb/services/rag/` (`chercher.py`, `serveur_rag.py`) | **Present in UHB**, not surfaced in UH |
| SiYuan | `docs/siyuan/` (chercher, indexer, publier) | — | `uhb/adapters/second_brain.py` (`read_siyuan`, token `SIYUAN_TOKEN`, `POST /api/export/exportMdContent`) | **Present in UHB**, absent from UH |
| LLM wiki | `wiki/` (concepts, entities, SCHEMA, scripts) | — | `uhb/hub/wiki/` (raw, wiki, ingest/lint/query scripts) | **Present in UHB**, no UI |
| Decision AI | `plugins/intelligent_memory`, `anima-memoire-router` | `uhb_route` tool (1.1.0) | `uhb/hub/router.route()` + `hub/modes` + `POST /route` | **Present and wired** (UH asks UHB before spending) |
| Persistent memory | `plugins/intelligent_memory` | `uh/toolsets/memory.py` (`MEMORY.md`) | `uhb/core/memory.py` | **Present in both** |
| Dream mode | `dream/PROMPT.md` + nightly reports | — | — | **Missing** (P4) |
| Self-repair | `recovery_runbook.md`, health scripts | `uh doctor`, auto-heal skill (Hermes) | `GET /health` | **Partial** (P4 to close) |
| Process visualisation | docs only | — | — | **Missing** (P2/P3) |
| Wazuh | docs only (`ANIMA_ARCHITECTURE.md`) | — | — | **Missing** (P5) |

Two consequences for the plan:

- the memory layer does not need to be rebuilt, only **exposed**: RAG, SiYuan
  and the wiki are in UHB, behind no HTTP route today except the wiki scripts;
- the decision layer is already the strongest piece — P3 should visualise it
  before P4 adds anything that writes.

---

## 4. Constraints that do not move

- **No new runtime dependency** without a written reason; `httpx` and the
  standard library have carried the project this far.
- **The browser talks to UH only.** Every UHB call is proxied by UH on
  loopback; the web CSP stays `'self'`.
- **The suite stays green**: pytest, ruff, mypy at every commit.
- **No feature is "done" without a failure mode**: a dead UHB, an absent
  checkout, a missing folder, a refused tool — each needs a visible state, not
  an exception.

---

## 5. Out of scope, explicitly

- Wazuh integration and the `harness-maxxing` visual fusion: phase 5 and phase 2
  respectively. Not started.
- Multi-user, remote access, cloud sync: not a goal. UH is a local cockpit.


## 6. P6 - Cockpit UI/UX and visual telemetry (opened 2026-11-13)

**State: closed on 2026-11-13, shipped in 1.3.0.** Every item below is delivered
or explicitly declined with a measurement; the dockable consoles carry a written
list of what a real layout engine would still add.

The backend is done enough to be looked at: the question is now what the operator
sees while it runs. Items are listed with their state, not their ambition.

- **Report on the Desktop** - *delivered* (`--export-desktop`, copy to
  `~/Desktop/UH_Rapport_Nuit.txt`). A pass nobody opens is a pass nobody reads.
- **Splash screen** - *delivered*. Static markup in `index.html` (the mark, the
  wordmark, an indeterminate bar), so the first paint is not an empty page; the
  mark pulses while the shell wires itself and the first API calls land, then
  `app.js` fades the overlay and removes it. A 4 s timer ends it if `boot()`
  hangs - no click, because a splash you can dismiss is a splash that hid a
  failure - and `prefers-reduced-motion` stops the pulse.
- **Independent window** - *delivered*. A 12 px gutter on `body`, and `#layout`
  carries a 14 px radius, a border, a shadow and a slightly translucent
  background: the page reads as a desktop app, and the browser is still the
  runtime. A phone (<= 768 px) keeps the full-bleed layout; the right-panel
  overlay at <= 1200 px now sits inside the frame instead of over it.
- **Dockable consoles** - *v2 delivered* (the full engine is still not here, and
  the reason is measured). Two layers:
  1. the Configuration panel detaches as a whole (v1): dragged by its header,
     resized natively, magnetic to the left/right/bottom edges, docked back;
  2. **any configuration view** - API keys, Providers, Models, Second brain,
     Memory, Decision, Telemetry, Data - leaves the tab strip with ⧉ and becomes
     its own window: draggable, resizable (`resize: both`), magnetic, raised on
     click, content preserved because the view **is moved, not re-rendered**
     (listeners, scroll and CSS travel with the node). Several consoles can be
     open at once; ⟲ re-docks everything and clears the stored layout. The layout
     is remembered in `localStorage` (`uh.panes.v1`) - furniture, not data - and
     below 768 px the buttons disappear, the windows dock themselves and the
     console is the tabbed panel again.
  - **Why not Dockview/GoldenLayout**, measured on 2026-11-13: `dockview-core`
    8.9.0 has no dependencies but ships 402 KB minified, and at load it builds
    `<style>` elements and appends them to `document.head`
    (`dockview.esm.mjs:490`). Under `style-src 'self'` with no `'unsafe-inline'`
    those sheets are dropped - the same hole we refused for Mermaid. The
    `noStyle` build avoids the injection and loses the drag-overlay rules with
    it. For eight panes that move as DOM nodes, a 402 KB bundle plus a CSP
    exception is not a trade, it is a downgrade.
  - **What a real engine still buys** (not done, honestly): docking *inside* a
    split tree (drop a pane on the middle of another to split it in two), tab
    groups inside one window, and layering panes in the grid rather than over it.
    If that is ever wanted, the measurement above is the price tag.
- **Telemetry** - *delivered* (`uh/telemetry.py`, `GET /api/telemetry`, tab
  "Telemetry"). Tokens per day split local/cloud from the decisions already
  recorded on the sessions (`at` is now written with each turn; a record that
  predates the field is placed on its session's date and marked "≈"), the last
  ten passes from `dreams/schedule.log` (status, wall time, model, tokens), and
  CPU/RAM/VRAM sampled at request time - `nvidia-smi` cached five seconds, the
  CPU sampled off the event loop. Drawn as an SVG bar chart with no library and
  no CDN (the CSP is `'self'`). **Cost is not computed**: UH has no price table,
  so the payload says `cost: {value: null, reason}` and the panel prints the
  reason. Polling stops when the tab is not in front.
- **Second brain, drawn** - *delivered*, in SVG rather than Mermaid.
  `GET /api/memory/graph` returns seven nodes (MEMORY.md, wiki, RAG, SiYuan, the
  turn, sessions, dreams) and six edges, and an edge is `wired` only when UH
  really consults that source for a turn: MEMORY.md (the `memory` toolset) and
  the session history, nothing else. The three unwired ones are dashed and
  labelled ("pas d'outil", "sans route", "via UHB"), and the panel says
  "2 / 6 liens branchés". **Why not Mermaid**: it renders through inline
  `<style>` elements, which the CSP (`style-src 'self'`, no `unsafe-inline`)
  blocks, and vendoring ~1 MB of JS to draw seven boxes contradicts "no new
  runtime dependency without a written reason". The drawing is ours: rects,
  bezier curves, a flowing dash animation on the wired edges (stopped by
  `prefers-reduced-motion`), hover highlights the hovered node's edges, click
  prints the node's detail. Mermaid stays possible the day the graph needs
  arbitrary shapes, and would then need a deliberate CSP change.
- **Skills attached to a turn** - *delivered*. The composer's ⚑ button lists the
  .md skills, the badge above the input says which one is active, and
  `POST /chat` receives `skill: <name>`: the instructions ride on the **system
  message** (labelled "## Active skill: …"), never as a stored user message, so
  the transcript still says who said what. An unknown name is a `400` before the
  provider is called.
- **Conversation settings** - *delivered* (`uh/llm_params.py`, `GET
  /api/llm/settings`, card above the composer). Temperature, Top P, max tokens,
  frequency/presence penalties, reasoning effort and the `web_search` tool
  switch, drawn from one table in Python so a slider cannot promise a range the
  backend does not know. Nothing is sent while the master switch is off; when it
  is on, values are clamped server-side and stored on the session
  (`metadata.settings`, through `PATCH`), so opening a conversation restores the
  temperature it was written at. The panel prints what the provider will
  **ignore** (`reasoning_effort` on Ollama, reasoning on a non-reasoning model)
  instead of pretending every slider does something.
- **Maintenance** - temp files, caches, orphaned uploads, with the reclaimed space
  reported before and after. Deletion is explicit, never silent. *To do.*
- **Voice and text helpers** - TTS and dictation through the Web Speech API (no
  key, no cloud, degrades to absent where the browser lacks it), automatic session
  titles, prompt improvement, and an error explainer that reads a traceback and
  says which cause is likely. *To do, in that order.* The **voice half of this
  bullet is superseded by `P1-15`** (microphone, sound visual, voice cloning),
  which is the single place that decides what the audio pipeline is; the other
  three helpers stay here.

Constraint for every item above: `pytest -q` stays green, the nightly task keeps
working, and nothing here may require Ollama, a key, or a network call.


## 7. P7 - The daemon and the daydream (opened 2026-11-13)

The 03:00 task stays as a safety net, but it is not the idea. A report produced
while the machine sleeps is a report nobody asked for; the useful moment is the
pause - the coffee, the meeting, the twenty minutes away. The pass runs then,
quietly, and the operator decides what happens to it.

- **Idle trigger** - *delivered* (`uh dream --daemon`). `GetLastInputInfo` via
  ctypes, one check per minute, `UH_IDLE_MINUTES` (default 15). When the API
  cannot answer, the daemon reports `unsupported` and dreams nothing: guessing
  "you are away" is how a laptop starts working at the wrong time.
- **Below-normal priority** - *delivered*. The pass asks Windows for
  `BELOW_NORMAL_PRIORITY_CLASS`, so a daydream does not compete with what you are
  doing and does not spin the fans.
- **One absence, one pass** - *delivered*. After a pass the daemon waits for real
  input before dreaming again, and `--daemon-stop` ends the loop after the current
  pass (`--daemon-status` says what it is doing).
- **Dreams panel** - *delivered*, then repaired. In the Second brain tab: state
  ("Idle monitoring: 0/15 min", "Dreaming..."), the report title and summary, and
  three buttons - **Effacer** (delete), **Stocker**
  (`~/.uh/dreams/archived/`), **Exaucer** (checklist of ideas that produces a
  markdown action plan in `~/.uh/dreams/actions/`, never a change to the machine
  without a final confirmation). The panel is mounted by `dreams.js` from the top
  bar; that script is a classic script while `app.js` is an ES module, so it
  carries its own `dreamsEl` / `dreamsApi` helpers - reaching for the module's
  threw `el is not defined` inside `mountDreams`, which caught it, and the button
  and the badge never appeared.
- **"L'idee du jour"** - *delivered*. A discreet badge in the header that opens
  the Dreams panel on the latest idea. A notification, not a popup.
- **Endpoints** - *delivered*. `GET /api/dreams`, `GET /api/dreams/{stamp}`,
  `POST /api/dreams/{stamp}/archive|delete|fulfill`.

Constraint, unchanged: the daemon never writes to SiYuan, never reindexes, and
never requires Ollama - a pass that cannot run is logged and skipped.


## 8. P8 - Data safeguard and skills hub (opened 2026-11-13)

The interface can look like an application; what makes it a product is that the
data inside it belongs to the user and can leave. It already does: every
conversation, note, skill and report is a file under `$UH_HOME`. The browser
keeps two things - the column widths in `localStorage` and a session cookie - and
losing either costs nothing. P8 makes the files visible, portable and restorable.

- **Global export (ZIP)** - *delivered* (`uh/backup.py`, tab Data).
  `POST /api/backup/export` writes `$UH_HOME/backups/uh_backup_<stamp>.zip`
  holding `uh.db` (WAL checkpointed first, or the archive would silently miss the
  last turns), `MEMORY.md`, `config.toml`, `dreams/`, `skills/` and `uploads/`.
  `keys.json` is excluded by name and the manifest says why: a backup is a file
  that travels, and a credential inside it is a leak dressed as a feature.
  `GET /api/backup/download/<name>` hands the same bytes to the browser, because
  a path alone is useless to it.
- **Global import** - *delivered*. `POST /api/backup/import` takes the zip as the
  raw body (no multipart, no new dependency), refuses a member that escapes the
  home, snapshots the current home to `backups/uh_pre-import_<stamp>.zip` **before**
  writing anything, and removes stale `uh.db-wal`/`-shm` before replacing the
  store - a journal next to an incoming database replays the wrong pages. The
  panel says "restart UH": a live process holds handles on the old file. An
  import **restores**, it does not wipe: a file that is not in the archive is
  left where it is, and the panel says so instead of promising a clean slate.
- **Skills** - *delivered* (`uh/skills.py`, tab Data). One skill is one `.md`
  file: `# Title`, `> description`, `## Instructions`. Two roots -
  `$UH_HOME/skills` (yours, writable) and `uh/skills` (shipped, read-only) - and
  neither ships a native skill yet, so the panel says that instead of showing a
  badge nobody can find. `POST /api/skills` writes the template and refuses any
  name that is not a filename, so nothing walks out of the folder.
- **Skills that are actually used** - *delivered* (see P6, "Skills attached to a
  turn"). The block is built by `uh/skills.prompt_block`, labelled, and sent on
  the system message; the console can pass one too through
  `ChatSession(extra_system=...)`. What is *not* done: choosing a skill
  automatically from the prompt - that is routing, and it waits for the skill
  routing work rather than pretending to guess.
- **Tools view** - *delivered*. `GET /api/tools/status`: the toolsets built in
  this process, UHB connected *or its reason*, Ollama's three states, terminal
  on/off, and MCP `supported: false` with the reason. No green light that means
  "we hope".
- **Uninstall hook** - *delivered* (`uh uninstall`). The archive is written to
  `Desktop/UH_Backup_Final.zip` first; `--purge` deletes `$UH_HOME` only with
  `--yes`, and a failed backup stops the whole operation. The program is a
  package and the data is a folder, and the command says both.
- **Scheduled archive** - *to do*. A weekly copy is one thread; it waits for a
  demand, because a backup nobody asked for is noise and the button is one click.

Constraint for every item above: the archive is written by UH, read by any zip
tool, and restored by UH alone; nothing here needs a network, an account or a
cloud, and `pytest -q` stays green.


## 9. P9 - Distribution and branding (opened 2026-11-13)

**State: in progress.** Metadata delivered and now **live**: `uh-harness 1.3.0` on
PyPI (2026-11-13) carries the new summary ("uh-harness (UH): a local-first,
provider-agnostic agent harness for your desktop"), the ten specific keywords and
the README with the disambiguation section; `pip install uh-harness==1.3.0` in a
clean venv answers `uh 1.3.0` and `uh doctor` exits 0. piwheels had not rebuilt its
page at the time of writing (it still served 1.2.0 and the old summary - its sync
is periodic, and a pure-Python project gives it no wheel to build). What remains:
the shop page, and the same collision hunt on npm/crates/Homebrew.

A name that collides is a bug in the packaging. Measured on 2026-11-13: PyPI
carries **`universal-harness`** (author "AI King", AGPL-3.0, Beta) while this
project publishes **`uh-harness`** (MIT, `license_expression: MIT` on PyPI). Two
different projects; the shared word "harness" is the only thing they have in
common. Nothing to litigate, everything to disambiguate - a shop page or a search
result is where a user decides, not a README footnote.

- **Package metadata** - *delivered*. `description` names the package and the
  promise ("uh-harness (UH): a local-first, provider-agnostic agent harness for
  your desktop"); keywords are the specific ones an installer searches
  (`agent-harness`, `local-first`, `openai-compatible`, `tool-use`,
  `desktop-agent`, `sqlite`, `mit`) rather than the generic pair that collides.
- **README "Name disambiguation"** - *delivered*. States the independence, the
  licence of each project, and what each one is, at the bottom of the page where
  someone who scrolled that far is already comparing.
- **GitHub metadata** - *delivered*: the repository description names
  `uh-harness (UH)` and says "Not affiliated with the PyPI package
  universal-harness"; fourteen topics carry the specifics (`agent-harness`,
  `desktop-agent`, `sqlite`, `mit-license`, `tool-use`, `backup`, …).
- **Shop page** - *to do*. One screenshot per panel (cockpit, memory graph,
  telemetry, data/backup), the one-line promise, the install command, the licence
  badge. The panels are deliverable; the copy must not claim what the roadmap
  marks as "not yet".
- **Wheel contents** - *partly verified*: `tests/test_web.py` asserts that
  `index.html`, `app.js` and `style.css` ship in the package, so the cockpit is
  not an empty page after `pip install`. A full `python -m build` + install in a
  clean venv is *to do* before the next release.
- **Other ecosystems** - *to check before any push*: npm, crates, Homebrew and
  the usual model hubs. A collision found on npm is cheaper to fix before a
  launch than after.

Constraint for every item above: the naming work touches metadata and docs only.
No feature is renamed to look different, and `pytest -q` stays green.


## 10. P10 - The cockpit's window, and MCP (delivered 2026-11-13)

Two candidates were on the table: a native desktop shell (Tauri/Electron) and an
MCP client. Measured before choosing, on 2026-11-13 - both were then built the
same day:

- **MCP was absent, and the UI said so**: `GET /api/tools/status` answered
  `"mcp": {"supported": false, "reason": "UH has no MCP client yet: no MCP server
  can be attached"}`. The dot in the Data panel was honest, and it was the only
  capability on that screen that was not there.
- **A desktop shell is 80 % there without a new toolchain**: `uh install-shortcut`
  already writes a hidden launcher, a `.lnk` and a generated icon. What is missing
  is a window without browser chrome - which Chromium and Edge give with
  `--app=<url>` and nothing else.
- **Tauri is a toolchain, not a feature**: Rust (~1.5 GB), the WebView2 runtime,
  and code signing before Windows stops calling the installer a virus.

**Order followed** (GO given the same day; each step justified by what it adds):

1. **`uh web --app`** - *delivered*. `uh/web/browser.py` finds Edge or Chrome
   (three Windows install roots each, `which` elsewhere, `UH_BROWSER` wins) and
   launches `--app=<tokenised URL>` with `--window-size` and a profile under
   `$UH_HOME/web-app` - a shared profile would forward the URL to a running
   browser and lose the flag. No Chromium is not an error: the console says so
   and a normal tab opens. `install-shortcut` now passes `--app`, so one
   double-click is a window, not a bookmark.
2. **An MCP client** - *delivered* (`uh/mcp.py`, contract in
   [docs/MCP.md](MCP.md)). JSON-RPC 2.0 over stdio
   (`initialize` → `notifications/initialized` → `tools/list` → `tools/call`), one
   process per configured server, reused across turns, stopped at exit. Tools are
   exposed to the agent loop as `mcp__<server>__<tool>` (64-character cap,
   per-server allowlist), results truncated at 200 000 characters with a marker,
   one response line refused above 10 MB, a failed start remembered for 30 s so
   the cockpit's polling never waits on a dead server. Configuration in
   `config.toml` (`[[mcp.servers]]`: command, args, cwd, env, timeout, allow), a
   read-only table: `uh config set` refuses rather than dropping it. Every failure
   is a tool result with a `kind` (`configuration`, `transport`, `timeout`,
   `protocol`, `server`, `unavailable`) - never a crashed turn.
   `GET /api/tools/status` now answers `supported: true`, `configured`, and one
   entry per server with `state` = `connected` / `idle` / `failed(reason)`; the
   Data panel draws a row and a test button per server, and
   `POST /api/mcp/{name}/test` asks the server *now* rather than reading a cache.
3. **A real shell, later and only on demand** - pywebview (system WebView2) before
   Tauri: one dependency, the same UI, a tray icon and a real title bar. An
   installer plus signing belongs to the shop-page milestone (P9), because an
   unsigned `.exe` is a worse first impression than no `.exe`.

**State: steps 1 and 2 delivered on 2026-11-13** (see `tests/test_mcp.py` and
`tests/test_web_app_mode.py`: a real child process that initialises, lists, calls,
hangs, dies mid-call and writes 11 MB on one line). Step 3 stays postponed on
purpose: an unsigned shell is a worse first impression than none.

Still open, measured rather than guessed:

- **transports**: stdio only. HTTP/SSE needs a URL, a token and a threat model UH
  does not have; nothing here pretends otherwise.
- **methods**: `tools` only - `resources`, `prompts` and `sampling` are not
  exposed, because the agent loop has no place to put them yet.
- **approval**: the per-server `allow` list is the permission model. There is no
  per-call prompt; adding one is a P11 question about the UI, not about MCP.
- **discovery**: a server is only known because `config.toml` names it. No
  registry browsing, no suggestion by a model, no auto-install.

## P11 - Self-knowledge: the map, the outputs, and the dream cycle

**Delivered 2026-11-14.** The harness could not answer "where are my dreams?"
without inventing it, and a realisation had nowhere to land.

1. **`uh/system_map.py`** - the map is *generated* from the functions that own the
   paths (`uh_home`, `default_store_path`, `dream_store`, `skills`), so it cannot
   drift from reality the way a hand-written document does. `uh map` prints it and
   `uh map --write` drops `$UH_HOME/SYSTEM_MAP.md`. A compact `brief()` rides on
   the system prompt of every turn: names and paths, no directory scan, and before
   the skill's instructions - the task stays closest to the user message.
2. **An outputs folder** - `outputs_dir` in `config.toml` (default
   `$UH_HOME/outputs`). It is the only place a *realisation* writes, and `fulfil()`
   now delivers its plan there as well as keeping the record in `dreams/actions`.
3. **The dream reads the chats** - `sessions` is a source of the night pass: the
   last 20 session titles and their message counts, never the bodies. The pass runs
   unattended; a transcript is the most private file in the harness.
4. **The cycle, written down** in the map itself: chat -> store -> pass -> store or
   fulfil -> outputs.

Still open:

- **the "Exaucer" button** already exists (`POST /api/dreams/{stamp}/fulfill`); what
  it could not do until now was deliver outside `dreams/actions` - the copy into
  `outputs` is the change.
- **skills compression**: duplicates are visible in the map's `skills` folder, but
  merging two skills is a judgement call. A `uh skills --duplicates` report is the
  next step; auto-merging prose is not.
- **the map in the provider's own words**: today it is a fixed block. A model that
  can *edit* its map is a different trust question.

## P13 - Self-repair and model independence

**Opened 2026-11-14.** Two things a harness needs before it can be handed to
somebody who is not its author: it must be able to look at its own code, and it
must not be married to one model server.

1. **Self-repair, with a brake.** An MCP filesystem server pointed at UH's *own*
   checkout, a read-only allowlist by default, and a rule that a proposed patch is
   shown as a diff before it is written. The brake is the CI: a repair that does
   not pass `ruff`, `mypy` and `pytest` is not a repair, and the pull request is
   the only place a self-written patch may land. "Fix yourself" without that is
   how a harness deletes its own entry point at 03:00.
2. **Hugging Face as a first-class provider.** Local models today means Ollama.
   The next connector is `text-generation-inference` (OpenAI-compatible `/v1`) plus
   a plain `transformers` path for a single checkpoint, so a user with a GPU and a
   HF token needs no extra daemon. The provider interface already fits; what is
   missing is the catalogue entry, the model listing and the doctor line.
3. **No provider is the default story.** The cockpit already runs without Ollama -
   the status bar shows the version, not a vendor - and the next step is to make
   the first run ask *once* which provider to use, then never mention it again.
4. **Self-knowledge stays a map, not a memory.** `uh map` is generated from the
   code; the agent reads it, it does not remember it. A remembered path is a path
   that goes stale silently.

**State (2026-11-14):** step 2 exists - `uh/providers/huggingface.py` speaks
`/v1/chat/completions`, prefers a local TGI on loopback (no token), falls back to
the HF router, and was driven end to end through `uh chat --provider huggingface`
against a TGI-shaped server (blocking and streaming). Step 1 exists as `uh fix` +
a read-only `self-repair` MCP template: the diff must pass `git apply --check`
before it is shown, applies on a `fix/auto-<stamp>` branch, reverts when a
`--check` command fails, and never commits or pushes.

Not done yet: a button in the UI for `uh fix` (the command is CLI-only today, which
breaks the rule that a visible capability is activated from the UI), and the
first-run screen that asks for a provider once (step 3).

Still open after P13 as written:

- an approval step per self-written patch (today: the diff review by hand);
- a sandbox for the self-repair server that cannot see `~/.uh/keys.toml` or
  `mcp-secrets.toml` - a server that can rewrite the code must not be able to read
  the credentials in the same breath.

## Delivered 2026-11-17

`uh-harness` **1.7.5** (tag `v1.7.5` → `40f6f34`, on PyPI) and `uhb-harness` **0.2.0**
(tag `v0.2.0` → `17bd062`). **P0-4 is closed on both sides**:

- **the snippet is not cut any more.** The client budget of `execute_code` is the requested
  timeout, bounded by the `default` and `maximum` the catalogue publishes in the tool schema,
  plus a margin — for `execute_code` only. An overrun comes back as a structured `timed_out`,
  never as "UHB unreachable".
- **it asks first.** UH shows the code, the mode and the delay on the turn's stream, and sends
  nothing to `/tools/execute` when the operator refuses or the notifier raises. UHB mints a
  single-use nonce (120 s, in memory, bound to `execute_code`), consumes it even when the run
  fails, and ignores a body claiming `approved: true`.
- **the sandbox's boundary is measured, not claimed.** The environment is scrubbed (no variable
  whose name carries TOKEN / KEY / SECRET); the operator's files stay readable by absolute path,
  and a characterisation test asserts exactly that, so no report can pretend otherwise.
- **the install guide names the real packages.** `mcp` / `mcp-types` (`>=2.12.0`) and
  `google-genai` (`>=2.12.5,<3`) constrain `pydantic`; `mixpanel` constrains nothing and `gradio`
  only through its `mcp` extra. `scripts/diagnose_pydantic.py` measures it, read-only.
- **documentation**: the architecture plate in the README (without a test count — those age), and
  `docs/VALIDATION_MATRIX.md` as the list of proofs required before the fusion.
- Merged in this order: UHB #16 → #17, UH #13 → #15, then UH #14 (matrix), #16 (Pydantic) and
  #18 (plate). Measured on the merged tree: **1513 passed, 2 skipped**, ruff and mypy clean.

## Delivered 2026-11-14

What actually shipped (tags `v1.6.0` and `v1.6.1`, wheels on PyPI):

- **Hugging Face without Ollama** - `uh/providers/huggingface.py`, `/v1/chat/completions`,
  local TGI preferred (socket probe, no token), the router behind; the legacy
  `api-inference` task API is never used. Proven end to end, blocking and streaming.
- **`uh fix`** - a patch must start with `diff --git` and pass `git apply --check`;
  `--apply` works on `fix/auto-<stamp>` and reverts when a `--check` command fails.
  No commit, no push, ever.
- **"Réparer UH"** in the cockpit, with a diff modal (`docs/assets/self-repair.png`).
- **Cloud + MCP from the UI** - AWS S3 (`put_object`, 7 tools), Google Drive (read),
  a read-only `self-repair` template, and **any custom stdio server**; secrets in
  `mcp-secrets.toml` (0600), never in `config.toml`.
- **Connexions tab** - cloud, custom stdio, and HTTP/SSE entries in one place, third
  in the strip so it is visible without scrolling, with a "Nouveau" badge until a
  server exists.
- **HTTP/SSE entries recorded, not started** - `POST /api/mcp/http` writes
  `transport = "http"` and the stdio client skips it without a warning.
- **Aide modal + `?panel=<tab>` deep links** - the chat can answer with a link that
  opens the right tab, and the system prompt forbids answering a UI question with
  "run this command".
- **`uh map` / `SYSTEM_MAP.md`** - paths generated from the code that owns them.
- **`docs/INSTALL.md`** - the clean manual upgrade (WinError 32), and `uh upgrade`
  points at it when pip fails.
- Fixes: `data is not defined` on a successful `/api/tools/status` (the whole Data
  panel), `tomllib` on Python 3.10 (1.6.0 wheel unusable there), `uh fix` provider
  resolution, `/__init__.py` in the file list, CRLF patches that do not apply.

## Still open

- **P1-8 (UHB monitoring)** — absent / error / ok, visible in the System panel instead of a
  silent failure. Then **P4-1** (cross validation of the two components, `docs/VALIDATION_MATRIX.md`).
- **P1-12 (transcript notice) — it must never read as data loss.** `reconcileTranscript`
  (`uh/web/static/app.js:1095`) runs right after the turn's `done` (:1379), while the store can
  still be one row behind the worker that writes it, and then prints a red `failed` bubble in the
  middle of the thread — *« Le transcript enregistré contient moins de messages que l'écran :
  rien n'a été effacé. »* — plus a **Recharger la session** button. Measured on this tree:
  `system`/`failed` bubbles are already excluded from the count, so the remaining trigger is the
  writer lag (and any bubble the store does not hold yet). Required: (a) re-read once before
  deciding, and never notice a single-row lag or a locally echoed command; (b) when a real gap
  remains, move it **out of the conversation** — header/status control (*« Actualiser la vue »*)
  with plain French wording and no internal jargon; (c) messages, artifacts and folders
  (`+ Folder`) stay untouched in SQLite: the control refreshes the view, it repairs nothing.
  Proof before closing: a browser capture showing a normal turn raising no red bubble, and a
  forced gap showing the discrete control instead.
  **Delivered 2026-11-18** (`fix/p1-12-transcript-notice`) : fenêtre de lecture qui suit le fil,
  relecture unique avant de conclure, contrôle `#view-stale` dans l'en-tête ; preuves
  `tests/e2e/test_p1_12_transcript_notice.py` (Chromium réel, session de 250 messages) et
  `tests/test_transcript_notice.py`.
- **P1-13 (graphs are drawn, not described).** A request for a chart, a diagram or a map must end
  as an image in the bubble — `execute_code` writing a `.png` published through the `artifacts`
  channel after approval — not as a text tutorial that names a library to install. Two
  prerequisites belong to the lot because they are what makes the outcome measurable: UHB starts
  with the `execute_code` tool available, and its Python environment really carries `matplotlib`.
  Proof before closing: one browser capture of a plain request (*« trace la courbe de … »*)
  showing the `.png` inside the assistant bubble, still there after a reload.
  **Progress 2026-11-18** (`feat/p1-13-charts`) : `matplotlib` + `numpy` installés dans le venv
  UHB (PNG réel de 14 374 o rendu en Agg), instruction de prompt « dessine, ne raconte pas »,
  images d'outil vers `message["artifacts"]` + un unique événement `artifacts`, et rendu navigateur
  avec rechargement (`tests/e2e/test_p1_13_charts.py`). Reste la capture d'un tour avec un vrai
  modèle — voir la ligne P1-13 de `VALIDATION_MATRIX.md`.
- **HTTP/SSE transport** for the MCP client - the blocker for Positron, remote
  servers, and any hosted tool server. Everything else in P14 waits on it.
- Per-call approval for the tools **other than** `execute_code`: that one has a gate
  (nonce, UH #15 / UHB #17); MCP writes and the `desktop_*` tools still rely on the
  gate of their own toolset.
- SVG icons per tab, and the full "verre" theme (only its tokens are used today).
- The first-run screen covers "no provider" but not "no model for the chosen one".
- `uh skills --compress` merges mechanically; it does not rewrite prose.
- A "Tester" button for a cloud upload (the first real send is the test today).

## P14 - Positron and the HTTP/SSE transport

**P14.1 shipped 2026-11-14: `uh/mcp_http.py`.** The transport speaks both shapes
the ecosystem uses - Streamable HTTP (2025-03-26, one endpoint, JSON or SSE body,
`Mcp-Session-Id`) and the legacy HTTP+SSE stream Positron ships (one GET whose
`endpoint` event names the POST target) - with the same failure kinds as the stdio
client. A recorded entry now becomes *connected* from the panel: "Tester la
connexion" runs the handshake and lists the tools, a save runs the same test in
the same gesture, and the states are distinct (configuré / connexion en cours /
connecté (N outils) / jeton refusé / injoignable / protocole incompatible), each
with the sentence that says what to change. A client that drops mid-session is
detected by the watchdog (a `ping`, then 1-2-4…60 s of backoff).

The prerequisite held: **a remote tool never runs on its own**. `build_toolsets`
returns nothing without an approver, and every `tools/call` asks first - the web
cockpit puts the question on the turn's SSE stream (`approval`) with Autoriser /
Refuser; no answer inside 120 s is a refusal. A console turn (no approver) simply
has no remote tools.

Still open: a real Positron on this machine (not installed here - the transport is
proven against a fake server that speaks all three shapes, including a 401, a 302
and a closed stream); the Tauri question is deliberately after P14.1.

Two entries from the security review, traced rather than silently closed:

- **DNS rebinding on a non-literal host.** `uh/urlguard.py` decides "loopback" on
  the literal host and never resolves a name, so a name that resolves to
  `127.0.0.1` is still treated as remote: it needs `https` (certificate checked
  against that name) or the explicit `allow_insecure` checkbox, and every tool
  call from it still needs a click. Resolving at registration time and checking
  the IP would introduce a TOCTOU (the answer at registration is not the answer at
  connection), and pinning the resolved IP at connect time (IP + `Host`/SNI) is
  the only version that would actually hold - it costs a custom connection pool
  and a second name-verification path, for a threat that already requires the
  user to paste a hostile name and then approve every call. Decision: not
  implemented; the residual risk is documented here, and `_check` refuses
  redirects so an approved address cannot become another one after a 302.
- **`transport = "sse"` written by hand.** A hand-written `[[mcp.servers]]` with
  `transport = "sse"` is accepted and uses the legacy one-stream path only; the
  panel offers no button for it because `transport = "http"` already auto-detects
  the shape from the URL (a path ending in `/sse` is the legacy stream). What is
  missing is a UI that can *edit* an existing entry: today a mistake in the URL
  or the transport is corrected in `config.toml`, by hand.

Positron is Posit's data-science IDE built on **Code OSS**. Since **2026.10** it
ships an **experimental MCP server** (setting `ai.mcp.enabled`, command
"Positron MCP: Add to Coding Agent") that lets a third-party agent see the live
data, plots and R/Python consoles of a session.

UH never installs Positron: a user who has it connects to it, a user who does not
is not blocked.

## P14.2 - the Connexions UI (storage, MCP, local AI)

**Shipped.** A first launch that never blocks (banner + "Plus tard"), three
separate tabs (`Clé API` / `IA locale` / `Connexions`), "Stockage cloud (dossiers)"
instead of "Connecter un Cloud", and one `+ Connecter un MCP` popup (in
`Connexions`, again in `Données`) that imports `.json` or the documented YAML
subset, probes the candidate for five seconds and keeps `Enregistrer` disabled
until the probe answers `connected`. Secrets stay masked (`••••` + 4) and go to
`mcp-secrets.toml` (owner-only), never to `config.toml`, never to a log. Tests:
`test_mcp_import.py`, `test_web_mcp_probe.py`, `test_web_secrets_dom.py` (mask in
the answer, absent from the access log), `test_web_ux.py` (the popup gating).

Still open:

- [ ] editing an existing server from the UI (today a wrong URL is fixed in
      `config.toml` by hand);
- [ ] YAML beyond the subset: anchors, multi-line blocks, `- key: value` lists;
- [ ] an end-to-end run of the popup in CI (today it is proven by CDP, recorded in
      `docs/UX.md`);
- [ ] the real Positron connection: "Tester la connexion" against an installed
      Positron, the only proof this machine cannot produce;
- [ ] refresh the README's Connexions screenshot, which predates the rename.

## P14.3 - one engine, one choice: the model switch and the tab cleanup

**What the reports showed, and what changed.**

| Reported | Cause | Now |
| --- | --- | --- |
| "je mets ma clé DeepSeek, le chat est plus rapide mais pas plus intelligent" | the header menu only listed **Ollama** models (`data.ollama`), and `/api/model` received a bare name: the provider stayed whatever it was, so an Ollama id could be sent to DeepSeek | `GET /api/models` returns `choices: [{id, provider, local}]` for local **and** every keyed API provider; the menu is grouped, badged 💻/☁️, and sends `{provider, model}`; the header prints the engine that serves the turn |
| "refusé : HTTP 500" on the "Utiliser" buttons | `/api/setup` saved whatever model name it was given, installed or not, and a config write failure was an unhandled 500 | a local model must be installed (`400` with the sentence), a cloud choice gets a published model id, a read-only `config.toml` is a `409` naming the cause |
| "où est l'onglet cloud ?" | it was never a tab: storage lives in `Connexions` ("Stockage cloud (dossiers)"), and the old word "Cloud" suggested a credential | the card says it configures a storage account **or** an MCP server, and that model keys are elsewhere |
| "un onglet ne sert à rien" | `Providers` and `Clé API` were the same subject in two tabs | one tab, **Fournisseurs**; `?panel=providers` still lands there |
| "l'onglet pour évaluer les IA a disparu" | no such tab exists in any commit (`git log -S "Capacités"` is empty) | the evaluation is a table inside **Télémétrie**: per model, turns, average latency, tokens/s and real tool calls, measured from recorded turns |
| "Positron doit se connecter depuis l'UI, pas depuis un PowerShell" | nothing asked for PowerShell except the model's own advice | `+ Connecter un MCP` is the only path, it tests before saving, and the prompt forbids sending a UI question to a config file |
| "l'IA donne du code au lieu d'exécuter" | a small model's default | the prompt states the agent rule (call the tool, do not print code to copy) and turns a "no session" error into "open the CONSOLE, run a cell" |
| "cloner le modèle qui marche" | no duplicate path | `POST /api/providers/{name}/clone` + a `Cloner` button on every provider card: same URL, same keys, new name; the key never leaves `keys.toml` |

Open: a real Positron handshake (needs an installed Positron and an open console);
the exact reason **their** 500 happened (no log was available - the write path is now
guarded, so a repeat shows a sentence instead of a code); a Playwright run in CI.

## Veille & Évolutions (Nov 2026)

Two items read this month, kept here so they are not lost:

- **Evolver** (arXiv:2611.07595) - persistent agentic experience ("Gene"): a way for
  an agent to keep what it learned from its own failures without retraining the
  model. Relevant to UH's `dreams` and memory layers; nothing to build before the
  paper is read end to end. Status: **to read**, no code.
- **LiteLLM v1.100.0** - breaking changes reported around MCP toolsets enforcement
  and the removal of `prompt_token_calculator`. UH talks to providers directly and
  does not depend on LiteLLM, so nothing breaks today; the item is a **watch** for
  anyone routing through a LiteLLM gateway. Verify against their changelog before
  quoting it.

## P14.4 - the polish pass (shipped in 1.7.0)

- [x] one door per subject: `+ Connecter un MCP` only in `Connexions`; `Données` is
      backup, skills, installed tools, repair - and never a connection;
- [x] no "Utiliser" buttons: the row is the action, the same move as the header menu;
- [x] a 500 from Ollama reads "non chargé (VRAM ou délai), réessaie ou prends un
      modèle plus petit", and a model that is not installed is a 400 that says so;
- [x] `Providers` merged into `Fournisseurs`, tabs wrap instead of hiding titles.

## P15 - self-awareness (shipped in 1.7.0)

`SYSTEM_MAP.md` carries an `## Architecture` section (cockpit / backend / ports),
and one condensed line rides in the brief the model reads on every turn. The
prompt also names the doors, so "où est le bouton MCP ?" is answered with the tab
and `/?panel=conn`, never with a file edit.

## P16 - the dev environment (shipped in 1.7.0)

A non-editable `uh-harness` in `.venv` won the import race over `./uh` when the
gate ran `pytest.exe`: the gate could test code that was not being pushed. Fixed by
`pip install -e . --no-deps`, and `tests/test_dev_env.py` fails loudly if `uh` does
not come from this repository.

## P17 - the real Positron test (open)

- [ ] a handshake from the UI against an installed Positron, with a console open;
- [ ] one turn that really calls `mcp__positron__execute_code` and gets a result
      back (today the transport is proven against a simulated server that speaks
      both Streamable HTTP and the legacy SSE stream);
- [ ] a screenshot of the connected state, filed next to
      `docs/assets/p14-connected.png`.

## P18 - 1.7.0 field report (opened 2026-11-15)

Reported after the six `fix(web)`/`fix(agent)` commits (`aaa564c`..`fa4f676`).
Measured before touching code again; the causes are not what the symptoms suggest.
**Delivered 2026-11-15** in `e89e3a3`..`64bd9c1`.

- [x] **404 `/favicon.ico` in the console** — the instance on 8765 served the old
      bundle. Live after the restart: `204` on both icon paths, `reconcileTranscript`
      present in the served `app.js`. The version banner also compares the *bundle*
      (`?v=`) with `/api/status`, which is the state that made this invisible.
- [x] **"the chat loses messages / does not answer"** — same cause (old bundle). The
      append-only transcript is now what 8765 serves.
- [x] **"the chat is too short"** — `max_tokens` default 2048 → 4096, and both
      provider families report `done_reason`/`finish_reason` as one `truncated` flag
      that `run_turn` turns into a visible notice (the flag never enters the history).
      The context budget was measured at 24 000 tokens: never the cause.
- [x] **Positron "fails again"** — `/api/tools/status` now probes and reports
      `connected: true`, protocol `2025-03-26`, server `positron 0.1.74`, 9 tools
      (measured live). The panel lists HTTP servers (it read only the cloud store),
      "Toujours autoriser ce serveur" is a session-scoped trust in the gate, and
      "Tester un appel" runs one read-only tool with its latency.
- [x] **Providers tab empty** — `showPanelTab()` had no `keys` branch: the tab only
      uncovered an empty section. Clicking it now loads the list (5 775 chars,
      seven providers, measured through CDP with a real click).
- [x] **MCP `atelier` "Erreur"** — a path outside the roots returns
      `{kind: outside_root, requested, allowed, error}` naming the config line.
- [x] **Model selection not persisted** — `POST /api/model` writes
      `default_provider`/`default_model`; the flat writer refused the real config
      because it holds `[[mcp.servers]]`, so `write_flat_key_preserving_tables`
      edits the two root lines in place. Live proof: `deepseek/deepseek-flash`
      served after a restart. The browser keeps the same pair in localStorage.
- [x] **UHB survives UH** — the job object and the `finally` were already there;
      closing the browser window stops nothing. `POST /api/system/quit` + a power
      button stop UHB then the server (live: `{"quitting":true,"uhb_stopped":true}`,
      no `uhb.exe` afterwards).
- [x] **Confusing model selector** — two groups ("API (cloud)" then "Local (Ollama)"
      by weight), class badges, provider name on API lines, size on local lines,
      tool-support badge kept; the toggle now reduces to the current model.

## P20 - 1.7.x stabilisation: the lifecycle, not the transcript (opened 2026-11-15)

Every symptom of the P18 round came back one level lower: the token, the cookie, the
port and the end of a stream. What follows are invariants, each with the test that
holds it. A fix that is not one of these five is not part of this round.

1. **A message is never lost before it is accepted.** The field is emptied only on
   the server's `open` frame; a message sent during a turn is refused with a visible
   sentence and keeps its text; a silent stream ends after 45 s (`UH_STALL_MS`) with
   a bubble, the draft restored, and the composer free.
   Tests: `tests/e2e/test_ux_invariants.py::test_e1_*`, `tests/test_ui_lifecycle.py`.
2. **No UI code erases the document.** A 401, a failed boot or a network error lands
   in `#app-banner`; `document.body.textContent` is forbidden and a source test
   refuses it. Tests: `test_e2_*` (fails with "#input count 0" before), `test_no_ui_code_erases_the_document`.
3. **One token per home, one cookie per port.** `$UH_HOME/web-token` (0600) survives
   a restart, `--rotate-token` replaces it on purpose, and the cookie is
   `uh_token_<port>` so two instances never overwrite each other's slot.
   Tests: `test_e3_*`, `test_the_token_outlives_a_restart_and_the_cookie_is_per_port`.
4. **One instance per port.** `/healthz` (unauthenticated, `{app, version}`) lets a
   second `uh web` recognise the first, say where it is, and exit 0; the silent move
   to the next port is opt-in (`--port-fallback`). Tests: `test_e5_*`,
   `test_one_instance_per_port`.
5. **Every stream ends.** `ping` every 15 s, `TURN_CAP_S` 10 min, a `done` frame even
   when the client leaves; on the server side the worker always emits `__end__`.
   Tests: `test_a_chat_stream_always_has_a_life_sign_and_an_end`, `test_e1_*`.

The e2e suite is excluded from the default run (`-m "not e2e"`) because it needs a
Chromium and ~20 s per case; it is the one that catches "the product breaks while the
unit tests stay green", so it must be run before a tag:
`pytest -o addopts="" -m e2e`.

UHB: a launched child is recorded in `$UH_HOME/uhb.pid`, and "Quitter UH" stops a
recorded UHB even when another process started it - the command line is checked
before the kill. Test: `test_an_orphan_uhb_can_be_stopped_by_its_pid_file`.

## P19 - hermes-webui mechanisms (deferred, decided 2026-11-15)

Not before 1.7.0 is stable. Four mechanisms from `nesquena/hermes-webui` are worth
porting, none of them blocking a demo: `data-tid` on tool cards so a result finds
its card however the events interleave; a "a response was in progress when you
left" banner backed by server-side turn state; model + Stop in the composer footer;
the `aria` tree contract from `static/a11y-helpers.js`. Reading only - no vendoring
of a 123 000-line front end into a 5 300-line one.

## Tauri vs client MCP - the decision, not the build

**Criteria**, in the order they matter to this product: (1) first launch without a
terminal, a `.ps1` or a port number; (2) a permission model a buyer can read
(files, processes) instead of one inherited from the shell; (3) install weight and
update path; (4) security surface (a desktop app calls the local API without a
browser, so CSRF disappears - but the token and the loopback bind must stay);
(5) maintenance across three OS; (6) what a signed installer actually buys a
person who is being sold a skill, not a runtime.

**Cost.** Tauri means a Rust toolchain, per-platform signing, three installers and
a WebView that differs from the Edge/Chrome used in the proofs. It does **not**
touch the MCP client: that lives in the Python process either way, and P14.1 is
already shipped and tested. Staying in the browser costs nothing new but keeps the
launcher and the port visible on day one.

**Risks.** Tauri adds a layer to debug (WebView quirks, IPC, permissions) and turns
a Python package into a signed product with a release cadence. Not doing it means
the first contact stays a shortcut that opens a window - acceptable for a technical
buyer, weaker for a non-technical one.

**Recommendation (10 lines).** Keep the MCP client + browser cockpit for now:
P14.1 is done, the remaining user-facing gap (Positron, a token) is closed inside
the existing panel. Open Tauri only if a prospect asks for a signed installer or if
file/process access must go through an OS permission prompt; otherwise Rust,
signing, three installers and an update channel buy nothing the current launcher
does not already do. Re-evaluate after one real Positron connection and one
recorded self-repair demo, because that is when "it looks like an app" starts
mattering commercially.

## Ideas, not scheduled

- A **vitrine**: sales page + a GIF of the self-repair loop (recordable through the
  CDP harness already used for the proofs).
- **Multi-agent side by side**: several chats, several models, one window.
- **"Appliquer" that produces a real deliverable**: a dream's plan turned into a
  finished file in `UH Outputs` with a diff shown first.
- **Cost telemetry per turn** (tokens are counted; the price is not).
- **Sandbox for the self-repair server**: it must never be able to read
  `keys.toml` / `mcp-secrets.toml` in the same breath as it reads the source.
- **Hugging Face model catalogue** fetched from the router instead of five constants.

## P3 - Functional evolutions (opened 2026-11-18)

### P3-15 Intelligent orchestration of tools and Skills — DONE (validated 2026-12-29)

**Why this exists.** Today a turn is offered *every* tool of *every* toolset
(`uh/agent.py:100 _tool_definitions` walks the whole catalog, no mode filter, no
intent filter). The operator's requirement is the opposite: a plain question reaches
the model with no tools, and a chart request reaches it with the data and execution
tools — **without the user typing a `/command`**. Commands stay as a manual override,
never as the way to discover a capability.

**Measured starting point (2026-11-18, `958e13c`).** `build_toolsets()` → `file`,
`mcp:atelier`, `memory`, `terminal`, `web_search` (+ `uhb` only when
`UH_UHB_EXECUTE=1`); no intent layer exists, `uh/decision.py` is the decision
*journal*; a skill is attached manually, one per turn (`uh/web/app.py:765`).

**Contract of the lot**
 (a) *Intent* → capability families from the request, its keywords, the recent turns
 and the real catalog — never a fixed keyword table alone;
 (b) *Skills* → proposed from what they say they do (name + title weigh more than the
 description), **at most one**, and *no skill* when nothing is convincing — a wrong
 skill injects a wrong protocol;
 (c) *Catalog* → `request.tools` built from the selection only, capped (3 toolsets);
 no toolset or skill name can be returned unless it exists in the catalog (the
 `mcp__positron__execute_code` class of failure becomes impossible);
 (d) *Execution* stays UHB's: the model's decision is never an authorisation;
 (e) *UX* → one plain-French line ("Analyse des données et génération du
 graphique…"), no internal tool names;
 (f) *Adding a skill never breaks UH*: a malformed skill file is skipped, one skill
 cannot shadow a tool or a security rule;
 (g) ambiguous short request → **ask**, never pick arbitrarily.

**Merged implementation (verified 2026-12-29, `f94fa22`).** The router and its
wiring continued on `feat/g16-p1-intent-router` and were merged in **PR #84**
(`c1d7243`): `uh/intent.py`, the real-catalog tests and the follow-up offer tests
are on `main`. The old `feat/intent-orchestration` branch and its `wt-intent`
worktree are absent from this checkout (`wt-intent` is an empty directory, not a
Git worktree); this is a workspace fact, not a code regression. On `main`,
`tests/test_intent*.py` give **104 passed**. The original router defects are kept
here as history: the real catalog holds Toolset *objects* and naive lexical skill
matching proposed `blender-physics-mantaflow-sim` for "recherche les dernières
informations"; both were fixed and thresholds measured.

**Wired behind `UH_INTENT_ROUTING=1` (off by default).** The pass-through is
`ChatSession._intent_toolsets()` on `uh/console.py` — the single place where
`self.toolsets` reaches `run_turn`. Off, the catalogue is passed **unchanged**; on, the
turn is offered the selection only (capped at 3), an empty selection for small talk
means **no tool at all**, and a router exception falls back to the unchanged
catalogue, never a wider one. The decision journal gains an `intent` block
(capabilities and reason only — no argument, no message body, no secret). Proposing
is not executing: the toolset object is handed over untouched, UHB keeps the
authority, and no code path here calls a tool.

**State ladder (kept explicit on purpose):** routeur préparé ✔ · routeur câblé ✔
(sous drapeau) · **validation complète ✔ (T7 et T10 validés le 2026-12-29)** · drapeau
**désactivé** dans l'installation de l'opérateur ✘ (volontaire) · déploiement effectif ✘.

**Tests (mesurés le 2026-12-29 sur `f94fa22`):** `tests/test_intent*.py` : **104 passed**,
dont `test_intent.py`, `test_intent_wiring.py`, les jeux P1/P1b/P1c et
`test_web_intent_images.py` ; drapeau désactivé par défaut.

**Validation réelle close le 2026-12-29 (rapports et preuves archivés sous
`C:\Users\searc\P3-15_VALIDATION\evidence\`) :**
- **T7 — VALIDATED** : refus réel UHB en mode `review`, HTTP 403
  `mode 'review' has no tool 'execute_code'`, aucune exécution, aucun run créé ;
  18/18 contrôles dans `T7_REFUSAL.json`, rapport `PHASE_T7_REPORT.md`.
- **T10 — VALIDATED** : deux fournisseurs réellement distincts sollicités (Ollama isolé
  `qwen2.5-coder:7b` et OmniRouter `gemini-3-flash-preview`, configuré `auto/best-free`),
  deux appels complétés, décisions d'intention et sélections d'outils identiques
  (`toolsets=["file"]`, `tools=["read_file"]`, offerts `["read_file"]`, retenus `[]`) ;
  12/12 contrôles dans `T10_COMPARISON.json`, `model_calls=2`, rapport
  `PHASE_T10_REPORT.md`.
- **Phase A : 31/31 PASS** (`PHASE_A_CHECKS.json`, `PHASE_A_REPORT.md`) et stabilité 45 s
  avec superviseur et cinq instances vivants (`PHASE_A_STABILITY.txt`).
- **Isolation Ollama** : correctif dans `uh/capabilities.py` (la sonde `/api/show`
  passe par `UH_OLLAMA_URL` au lieu de `127.0.0.1:11434`) et test de non-régression
  `tests/test_capabilities_ollama_endpoint.py` (échec avant, passe après ; 86 tests
  pertinents verts), **fusionné dans `main` par PR #212 (`7ff6079`) le 2026-12-29**.
- **Environnement** : arrêté après validation (5 ports fermés, superviseur sorti, aucun
  processus de mission résiduel ; `C:\Users\searc\P3-15_VALIDATION\ENV_STATE.json`
  `status=stopped`).
- **Cycle de vie des processus** : la cause exacte des arrêts du premier T10 reste
  **inconnue** et n'est pas déclarée résolue ; diagnostic borné dans
  `PROCESS_LIFECYCLE_DIAGNOSTIC.md`.

### Status sync of the work already on `main` (verified 2026-11-18, `958e13c`)

| Item | State | Evidence |
|---|---|---|
| `execute_code` chain (snippet → artefacts → bubble) | done, verified | `tests/e2e/test_p1_13_charts.py` (2 Chromium cases), PR #25 |
| operator approval (nonce, single use) | done, verified | `uh/toolsets/uhb.py:612-625`, refusal tested |
| UHB independent validation of the mode | done, by design | `/tools/execute` re-checks the mode; UH cannot grant it |
| image handling (bytes to UI, text to model) | done, verified | `request_messages` (providers/__init__.py:139-170), `tests/test_tool_images.py` (10) |
| conversation resilience (transcript notice) | done, verified | P1-12, PR #23, `tests/test_transcript_notice.py` (7) + e2e |
| character & role per project | done, verified | P3-14, PR #27, `tests/test_roles.py` (9) + 3 e2e |
| tool-call serialisation per provider | **implemented but not validated** | audit 2026-11-18: `type` missing, `arguments` shape depends on stream mode → DeepSeek 422 / Ollama 400 reproduced |
| intent orchestration (this lot) | done, validated 2026-12-29 | PR #84 merged (`c1d7243`); `tests/test_intent*.py` 104 passed on `f94fa22`; T7 VALIDATED (18/18), T10 VALIDATED (12/12), Phase A 31/31 — `C:\Users\searc\P3-15_VALIDATION\evidence\PHASE_T7_REPORT.md`, `PHASE_T10_REPORT.md`, `PHASE_A_CHECKS.json` |



Lots that change what the product *is* for its operator, without touching the transport,
the fusion or the validation programme. They queue behind P1/P2 and never before P4-1.

- **P3-14 Character & role per project, independent from the skills.** The operator wants
  the assistant to answer as a senior software architect on one project and as a concise
  product writer on another, without touching a single skill or toolset.
  (a) A dedicated **« Caractère / Rôle »** tab in the `uh web` configuration panel, where the
  character, tone and business speciality are chosen from presets or written by hand
  (senior architect, full-stack developer, data analyst, concise writer…).
  (b) **Total independence from the skills**: the role steers posture, expertise and tone. It
  never enables, disables or edits a skill, a toolset or an MCP server — skills keep saying
  *how* a task is executed, the role says *who* answers and in what voice.
  (c) **Per project / per session switching**: the role changes on the fly from the tab or the
  session header, is stored with the session in SQLite (`~/.uh/uh.db`) and reloaded cleanly
  when the session is reopened.
  Proof before closing: a browser capture of the tab, of a session opened with a role, of the
  role switched mid-session and still there after a reload; and a test asserting that the
  active toolsets and the skills list are **byte-identical before and after** a role switch
  (that is what "independent" means, and it is the only way to prove it).
  **Delivered 2026-11-18** (`feat/p3-14-character-role`) : 7 presets (dont Domotique / Home
  Assistant et Vision / vidéo IA) + texte libre dans `uh/roles.py`, onglet **Caractère** et
  sélecteur d'en-tête, persistance dans `sessions.metadata["role"]`, injection dans
  `system_message()` avant le bloc de skill. Preuves : `tests/test_roles.py` (9 cas, dont
  l'indépendance octet pour octet des skills, de `config.toml` et des schémas d'outils) et
  `tests/e2e/test_p3_14_role.py` (3 cas Chromium : choix, rechargement, changement en cours de
  session, texte libre conservé).

### P3-16 Cockpit Projects, Run Lifecycle & Extensions — DONE (a+b+c+d delivered; opened 2026-11-19, closed 2026-11-21)

*Numbering note, written down so the trail stays readable:* the operator asked for this lot
as « P3-14 », but **P3-14 is taken** (caractere & role per project, delivered 2026-11-18,
PR #27) and **P3-15 was in progress at the time** (intent orchestration; DONE since
2026-12-29). The lot therefore carries
**P3-16** in this document while the branches keep the requested names
(`feat/p3-14-runs-lifecycle` on UHB, `feat/p3-14-cockpit-projects` on UH); renaming is a
two-command change if the operator prefers the opposite.

**Status, reconciled 2026-12-29 against `main` (historical measurement of 2026-11-20 kept below).**

| Lot | State | Evidence |
|---|---|---|
| **P3-16a** runs lifecycle (UHB) | **delivered, in `main`** | `64dc06c` then `e21e63f`, `28d7bf8`, `39cc54b`; PR #20 merged as `a502787`; PR #21 (`3ea361d`) fixed manifest restoration; CI **12/12** (windows 3.10-3.13, macos 3.10-3.13, ubuntu 3.10-3.13); D-1 to D-3 DONE |
| **P3-16b** cockpit projects (UH) | **delivered, in `main`** | `0d98c43`, `6600534`, `71535ea`, `874a10c` on the original branch, then merged through PR #30 (`bdfb358`), PR #31 (`d634cff`), PR #32 (`19f8706`), PR #33 (`daf9855`) and PR #34 (`54c21ec`); projects routes and `tests/test_projects*.py` present; D-4 and D-5 DONE |
| **P3-16c** crons, files, git, infra | **delivered, in `main`** | `e01c1c6`, `5586b8b`, `2bc73ea`, `4036d30`, `a787959`, PR #31/#32/#33; routes `/api/schedules`, `/api/git/*`, `/api/infra`; `tests/e2e/test_tasks_panel.py`, `tests/e2e/test_p3_16_tasks_extensions_ui.py`; D-6 and D-7 DONE |
| **P3-16d** extensions manager + Gate D | **delivered, in `main`** | `bf29de0`, PR #33/#34 (`daf9855`, `54c21ec`); `tests/test_extensions.py`, `tests/e2e/test_extensions_panel.py`; D-8 and D-9 DONE |

**Preuves D-1 à D-9** : toutes sont `DONE` dans `docs/VALIDATION_MATRIX.md` (Porte D, relevé du 2026-11-21) ; aucun sous-lot n'est déclaré DONE au-delà de ces preuves enregistrées. Les anciennes mentions d'un état partiel décrivaient la situation du 2026-11-20, avant les PR #30 à #34 ; elles ne sont plus l'état courant.

Two defects the CI found in P3-16a, kept here because they are the kind that only a second
environment reveals:

- `tarfile.extractall(filter="data")` does not exist before Python 3.12 (backported to
  3.10.12/3.11.4): macOS 3.10 was red while every local venv was 3.11.9. Restore now walks the
  members one by one, validating names, member types and pre-existing symlinks itself - no
  version branch, so the tested path is the only path.
- `subprocess.run(..., text=True)` without `encoding=` decodes with the machine's codec: cp1252
  on a Windows runner, UTF-8 in this checkout (`utf8_mode=1`), so the four Windows jobs read
  `un résumé` as `un r?sum?`. Fixed in `_git` - the product's only path to git - and guarded.

**Measured starting point (2026-11-19, `a37e039` UH / `aa286dd` UHB).** `~/.uhb/runs` holds
**325 run directories, 5.2 MB**, the oldest from 16/11; each one is
`run-<stamp>-<hex>/` with `code.py` and `_uhb_runner.py` plus whatever the snippet wrote.
`uhb/tools/execute.py:233 runs_root()` reads `$UHB_RUNS_DIR` or `~/.uhb/runs` and **nothing
anywhere deletes them**: a grep for `rmtree|clean|purge|ttl|keep` over `uhb/` returns **0
line**. Runs accumulate by construction, not by choice.

**Division of power, restated because these four sub-lots are the easiest place to break it:**
UHB owns the **policy and the lifecycle** (purge, keep, compression, archive, cron scheduling);
UH only **shows and drives** (panels, buttons, statuses). A retention rule written in UH would
be a defect, even if it worked.

#### P3-16a (UHB) - run lifecycle and the « Cerveaux » archive - **DONE 2026-11-20**

- **Default: nothing piles up.** At the end of a turn whose run was not asked to be kept, the
  run directory is **deleted**; a TTL/quota safety net (e.g. 200 directories or 500 MB,
  whichever comes first) covers the runs of a crashed or killed process.
- **`keep=true`: compressed, then archived in a dedicated Git repository** tied to
  intelligence, brain personalisation and the Second Brain - a bare repo
  (`~/.uhb/brain-runs.git`) fed one commit per kept run, with a manifest (session id, mode,
  summary, files produced, SHA-256) so `uhb brain`, the wiki and the RAG can index it without
  unpacking anything.
- **A run stays restorable**: `git show` gives back the exact tree, and the manifest names
  what the run produced.
- Proof before closing: after a non-kept run the directory count is unchanged (0 new); after
  a kept run `git -C ~/.uhb/brain-runs.git log --oneline` shows one new commit whose `--stat`
  matches the run's files; 50 consecutive runs leave a stable count; a killed run leaves no
  half-written directory (or is swept on the next start).

#### P3-16b (UH) - projects and Git in the cockpit - **DONE (merged in `main`; original delivery 2026-11-20)**

- A **« Projets »** view: active projects with their path, current branch, a compact
  `git status` (clean / modified / ahead / behind), the last commit, a one-click workspace
  switch, and the runs attached to the project.
- Read-only by default; a write action (checkout, commit) is an explicit, confirmed gesture.
- Proof before closing: switching project without restarting the server, and the status shown
  by the panel **byte-identical** to `git status --porcelain` run in a terminal.

#### P3-16c (UH + UHB) - crons, files, git, infra - **DONE (merged in `main`)**

- **Crons**: list of scheduled tasks (`uh dream`, run purge, RAG reindex), next run, last run,
  logs, and manual trigger.
- **Files**: browse the active workspace (read-only by default, size and date visible).
- **Git**: recent history, branches, diff summary.
- **Infra**: consolidated health of UHB :8101, Ollama :11434, RAG :8200, SiYuan :6806,
  MARI :55553 and Docker - each line says *reachable* or *unreachable*, and an unreachable
  service never blocks the panel.
- Proof before closing: one cron triggered by hand from the UI with its output shown; one
  service stopped on purpose and reported as unreachable without a blank panel.

#### P3-16d (UH + UHB) - extensions manager and Gate D - **DONE (merged in `main`; D-8/D-9)**

- One panel for **extensions**: MCP servers, skills, the UHB tool catalogue - activation,
  hot reload, a test call, and a diagnostic that says *why* an extension is refused.
- Then the **Gate D** campaign: the automated checks and end-to-end tests added by P3-16,
  run together, before P4-1.

## P4 - Target: one product, packaged (opened 2026-11-16, restated 2026-11-17)

The end state is **not** two repositories on GitHub. It is one product the operator can
hand to someone: one window, one backend inside it, one downloadable installer. Nothing in
P4 is coded before the pair is proven to work together, because a fusion ships whatever
defects the couple still has.

**Where the pair stands (2026-11-17)**: the P0 block is closed and published — `uh-harness`
1.7.5 and `uhb-harness` 0.2.0 carry the transport budget, the approval gate and the measured
sandbox boundary (see *Delivered 2026-11-17*). The next open step is **P1-8 (UHB monitoring)**,
then **P4-1** proper.

The list of proofs required before the fusion is **`docs/VALIDATION_MATRIX.md`** (P0/P1/P2
rows, each with its state and the evidence that is still missing). A fix announced is not a
validated feature: a row only reaches DONE with a dated capture or a test in the repo.

- **P4-1 Complete functional validation of UH and UHB together.** Mandatory criteria, each
  tested **from both sides** when it crosses the two projects: LLM providers and API keys
  (add, store, resolve, list models, test connection, real conversation, 401/403/429/500,
  timeout, cut, recovery); standard chat and long conversations; **OmniRoute** (model
  visible in the UI, model selected, real turn, errors, and the same path through UHB);
  **MCP** (discovery, connection, tools listed, calls from the chat, arguments, results,
  parallel calls, permission refusals, errors, timeouts, disconnect/reconnect - the model
  must never bypass UHB's permissions); cloud connections and remote storage (real
  inventory, auth, read, authorised write, expiry, reconnect, network errors); files and
  images (sent, received, displayed, still there after a reload); execution of UHB tools
  from the UH chat; permission handling and refusals; interrupted-connection recovery;
  timeouts and error messages; service start and stop; persistence of conversations and
  results; a CLI usable without the interface; an interface understandable by a
  non-developer.
- **P4-2 Fusion of the product.** Condition: P4-1 entirely validated. Merge UH and UHB into
  one coherent architecture, remove duplicated responsibilities, remove the unnecessary
  processes and consoles, unify start and stop, keep existing features and permissions,
  lose no user data, and keep a clear internal separation between interface and engine even
  when shipped as one application.
- **P4-3 Repository `UHD-Universal-Harness-Desktop`.** Created only once P4-2 is validated.
  It receives the assembled product meant for end users; the current repositories are not
  moved before that.
- **P4-4 Packaging and distribution.** Compressed artefact; Windows, macOS and Linux
  installers; dependencies included; clean install and uninstall; update handling;
  executable signing where possible; user data preserved across updates; clear install
  documentation. The product must be downloadable and installable without asking the user
  to handle two Python repositories or two consoles. Licences and the weights used by the
  media features must be settled before publishing anything that embeds them.

**Ordering constraint, restated because it is the whole point of P4-1:** first make the two
consoles work and perform together, then fuse. A fusion before that only moves the bugs into
one binary. Nothing in P4-2/P4-3/P4-4 starts before `VALIDATION_MATRIX.md` has no OPEN or
NOT STARTED row left for P0/P1/P2.

## P1-11 → P1-15 — images du chat, rétention, feedback, multimodal, audio (ouvert 2026-11-18)

Déclencheur : T10 (premier tour web avec un vrai modèle, `qwen3:8b`) a produit des images
dans `~/.uhb/runs` — elles s'affichent, mais l'expérience s'arrête là. Les quatre lots
ci-dessous sont **inscrits, non codés**. Chaque « état mesuré » a été lu dans le code ou
constaté sur disque le 18/11, pas supposé.

### P1-11 — les images des outils, dans le chat

État mesuré :
- `uh/console.py:644-657` collecte les `images` renvoyées par `execute_code` en `artifacts`
  (`{mime, bytes, data_url, note}`) et émet un événement `artifacts`.
- `uh/web/static/app.js:241-257` (`drawArtifacts`) rend ces `data_url` dans un `<img>`,
  filtré par `ARTIFACT_MIME`. L'affichage en direct existe donc déjà.
- Le contenu du message outil est persisté **avec** son `data_url` (vérifié dans `uh.db`),
  mais la colonne `artifacts` du store est vide : rien ne garantit qu'un rechargement
  reconstruise les figures.
- Le texte de l'assistant cite encore le chemin du fichier.

À faire : reconstruire les figures au rechargement depuis le contenu persisté ; boutons
`Garder` / `Poubelle` à droite de la figure ; pouce haut / bas sous chaque figure ;
légende lisible (nom de fichier + stdout utile) au lieu du chemin brut.

Preuve attendue : après F5, les images sont toujours là ; `Garder` les retire de la
rotation, `Poubelle` les déplace (voir P1-12) ; un vote crée une ligne datée.

### P1-12 — rétention et mémoire morte

État mesuré : 140 runs au 18/11, la baseline T10 en comptait 134. Chaque run contient
`code.py`, `_uhb_runner.py`, les images, et un cache `.mpl/fontlist-v3.11.0.json` de
~84 ko **dupliqué par run** — le cache matplotlib est recopié au lieu d'être partagé.

À faire : politique de rétention (âge et volume, par exemple 7 jours ou 2 Go, au premier
des deux) ; le cache `.mpl` mutualisé hors des runs ; corbeille réversible avec vidage
explicite ; vérifier qu'aucun processus enfant (python du snippet, ffmpeg) ne survit.

Preuve attendue : poids de `~/.uhb/runs` avant/après, un run ancien disparaît, un fichier
mis à la corbeille sort du disque, `tasklist` propre.

**Temporaires de l'interface (ajouté le 19/11)** : toute image réduite pour l'envoi, tout
cache d'upload et tout état orphelin est purgé après le tour — sauf ce qui est marqué
« Garder » (P1-13). L'interface doit pouvoir se **réparer seule** : une session rechargée
ne garde ni lecteur vide, ni carte fantôme, ni compteur faux, et un fichier dont la ligne
a disparu n'est pas laissé sur le disque. Mesure : poids de `~/.uh/uploads` et du dossier
temporaire avant/après un lot de captures 4K, et zéro orphelin dans `messages`.

### P1-13 — boucle de feedback vers le second cerveau

État mesuré : le toolset `uhb` expose `mcp:atelier` (second cerveau) ; n8n est un serveur
MCP distant à OAuth, non branché. Aucun vote n'existe aujourd'hui dans l'UI.

À faire : `POST /api/artifacts/{id}/rate` (haut/bas + commentaire optionnel), journal local
`jsonl` (source de vérité, hors ligne), puis envoi best-effort vers le second cerveau —
un échec réseau ne doit jamais perdre le vote ni bloquer le tour. Un pouce haut propose une
consolidation de skill ; un pouce bas consigne un échec à ne pas reproduire.

Preuve attendue : un vote écrit une ligne, l'envoi est constaté côté destinataire, et la
coupure du destinataire laisse la ligne intacte.

**Mémoire des réussites, compressée et réutilisable (ajouté le 19/11)** — la demande de
l'opérateur : « les modèles réduits ou exemples jugés bons doivent être dans la mémoire,
pour ne pas avoir à les recharger — un clone de voix réussi, un texte ou une image à garder ».

- tout élément marqué **Garder** ou **Utile** (clone de voix, image validée, réponse
  modèle, exemple de prompt) entre dans une mémoire **réutilisable** : on le réemploie
  sans le régénérer, sans rappeler le fournisseur, sans repayer ;
- **compression maximale sans perte de l'essentiel** : images conservées en **PNG ou
  WebP lossless** (restituables en 4K), audio en **FLAC 24 bits stéréo**. L'objectif n'est
  pas de garder des bruts de 40 Mo, c'est de pouvoir « redévelopper » en 4K et en
  24 bits stéréo au moment de réutiliser ;
- chaque entrée porte son **SHA-256**, son format canonique et la version de son rendu :
  « réutiliser » doit rendre exactement ce qui a été jugé bon, pas une approximation ;
- l'entrée est liée à son message et à son artefact (`artifacts`), pour que la Corbeille
  et la rétention (P1-12) les traitent ensemble — une réussite conservée ne devient pas
  un orphelin ;
- **preuve attendue** : un clone de voix marqué Garder se réutilise en un tour sans appel
  au fournisseur (compteur de requêtes à zéro), l'image conservée revient en 4K, le FLAC
  restitué est en 24 bits stéréo, et le dossier temporaire est vide après le tour.

### P1-14 — pièces jointes multimodales

**État au 19/11 (première moitié livrée, `54f9458`).** Bouton « + » unique et menu
groupé (Images / Vidéo / Son / Documents / Dictée), glisser-déposer et collage
conservés ; `uh/media/` réduit une 4K en copie `-sent.jpg` sous 1 Mo (original
intact) et extrait images clés + bande son d'un `.mp4` ; `uh/capabilities.py` mesure
la capacité auprès du fournisseur (Ollama `/api/show`, `input_modalities` du
gateway, `capabilities.vision` chez Mistral) — inconnu = « non vérifiée » et traité
comme aveugle ; `#media-warning` dit ce qui sera perdu et propose un modèle qui lit
l'image en un clic ; des fichiers sans un mot deviennent une question normale
(`attachments.AUTO_ANALYSIS`). Mesuré : 4K de 19 110 577 o → copie envoyée 536 531 o,
`turn_media images=1` au journal, et une réponse qui relit le texte de l'image
(`qwen3.5:9b`, 35,8 s). Restent ouverts : purge automatique après tour branchée sur
l'interface (la fonction existe, l'appel n'est pas encore posé), multi-images
au-delà de 12 (au-delà, échantillonnage annoncé), et les combos vision d'OmniRouter
qui répondent 404 aujourd'hui (contournés : les modèles locaux passent en tête).

**P1-14 clos, P1-13 et P1-12 livrés le 19/11 (`a8d0dfe`).** Purge automatique après
chaque tour (les copies `-sent` disparaissent, sauf celles dont l'original est marqué
« Garder »), lots jusqu'à 12 images puis échantillonnage annoncé, et **les octets ne
partent plus vers un modèle mesuré aveugle** (Ollama répondait 400). Mémoire des
réussites (`uh/memory.py`) : image conservée en **PNG lossless à sa résolution**
(2 000 × 1 125 → 5,71 Mo, là où la copie envoyée pesait 900 ko), audio en **FLAC
24 bits / 48 kHz / 2 canaux** vérifié par ffprobe, index SHA-256 lié au message,
oublier à la vidange de la corbeille. Auto-nettoyage (`uh/maintenance.py`) : purge
des temporaires et rapport d'orphelins **dans les deux sens**, jamais de suppression
silencieuse. `moondream:latest` retiré (1,7 Go rendus, il ne produisait que des
boîtes).

État mesuré :
- `POST /api/sessions/{session_id}/upload` existe (`uh/web/app.py:696`), plafond 20 Mo
  (`uh/attachments.py:36`).
- `uh/attachments.py` inline déjà le **PDF** (texte extrait) et le **texte**.
- Les **images** (png/jpg/webp/gif/bmp) et les **vidéos** (mp4/mov/webm/mkv/avi) sont
  stockées puis marquées `referenced`, avec la note « the current providers read text only :
  the file is stored and its path is below, but the model cannot see it ».
- **Aucun format audio** n'est reconnu (`mp3`, `wav`, `m4a` : rien dans `attachments.py`).
- Venv UH : `PIL` et `faster_whisper` présents ; `pypdf`, `fitz`, `cv2`, `moviepy` absents ;
  `ffmpeg`/`ffprobe` disponibles globalement (chocolatey). `matplotlib` vit dans le venv UHB,
  pas dans celui de UH — c'est UHB qui dessine.

À faire, dans cet ordre de coût croissant :
1. audio : `faster_whisper` est déjà là (GPU 8 Go, repli cpu/int8 connu) → transcrire en
   texte avant l'envoi au modèle ;
2. vidéo : `ffprobe` pour la durée, `ffmpeg` pour 3 à 5 frames, puis le chemin image ;
3. image : nécessite un modèle **vision** — `qwen3:8b` ne l'est pas ; sans lui, l'image reste
   `referenced` et la note actuelle est correcte ;
4. PDF : vérifier le fallback réellement utilisé puisque `pypdf` est absent du venv.

Contrainte : chacune de ces briques ajoute une dépendance lourde (poids whisper, décodage
vidéo). Faisabilité et coût à mesurer **avant** d'écrire la première ligne.

**Vision multi-images et captures 4K — inscrit le 19/11, non codé** (la demande était déjà
dans cette feuille, rien n'en avait été fait ; c'est écrit ici pour qu'on ne la redécouvre
pas une troisième fois) :

- une **ou plusieurs** images par tour : glisser-déposer, bouton « + », et **collage
  presse-papiers** (Ctrl+V) — jusqu'aux captures d'écran 4K ;
- **analyse automatique sans prompt** : images déposées + Envoi, sans une ligne de texte,
  déclenche l'analyse visuelle de **chaque** image (description, extraction, diagnostic) ;
  l'opérateur n'a pas à écrire « analyse cette image » pour être obéi ;
- **réduction à la volée** avant l'envoi au modèle vision (une capture 4K ne part pas à
  8 Mo : ré-encodage borné, budget de tokens explicite), puis **suppression automatique**
  des temporaires une fois le tour lu — **sauf** « Garder », qui entre dans la mémoire
  compressée de P1-13 ;
- **prérequis mesuré le 19/11** : aucun des cinq modèles installés sous Ollama n'est un
  modèle vision (`qwen2.5:7b`, `qwen2.5:0.5b`, `qwen3:8b`, `qwen3.5:9b`, `lfm3:latest`).
  Il faut donc soit un modèle local vision (~5-6 Go, tient sur 8 Go de VRAM), soit un
  fournisseur cloud qui en expose un — et **le choix se mesure** (coût, latence, qualité
  de lecture d'un texte 4K) avant la première ligne. Sans modèle vision, le comportement
  honnête est un refus explicite, pas un envoi silencieux d'une image que personne ne lit ;
- **preuve attendue** : 3 captures 4K déposées sans un mot → 3 analyses distinctes, chaque
  image envoyée sous 1 Mo, dossier des temporaires vide après le tour, et l'image gardée
  restituable en 4K.

**Bouton « + » unifié — la barre ne devient pas une rangée d'icônes (ajouté le 19/11)** :
un seul bouton ouvre un popup compact, comme sur les chats modernes, et chaque nature de
fichier y est rangée :

- **Son** : `.mp3`, `.wav`, FLAC/OGG s'ils sont présents, plus la **dictée micro** (P1-15) ;
- **Images** : `.png`, `.jpg/.jpeg`, `.gif`, `.svg`, `.heic` — une ou plusieurs, jusqu'à la 4K ;
- **Vidéo** : `.mp4` en **H.264 et H.265/HEVC** — extraction d'images clés et de la bande
  son pour l'analyse, puis purge du temporaire ;
- **Documents & archives** : `.pdf`, `.csv`, `.html`, `.zip`, et les formats texte/code
  déjà gérés par UH — nommés explicitement : `.txt`, `.md`, `.json`.

Glisser-déposer et collage presse-papiers restent des entrées de plein droit : le « + »
n'est pas le seul chemin, c'est celui qui n'encombre pas.

**Détection de capacité et avertissement non bloquant (ajouté le 19/11)** : avant d'envoyer
une image, un lot 4K, un audio ou un `.mp4` à un modèle qui ne peut pas les lire (petit
modèle local texte seul, contexte trop court), l'interface affiche un **avertissement
informatif et non bloquant** — on peut passer outre — et propose **en un clic** un modèle
compatible et assez puissant parmi les fournisseurs **déjà configurés** (local ou API).

- la capacité vient d'une **table mesurée** (`modality: text|vision|audio`, `context_tokens`),
  jamais d'une déduction sur le nom du modèle ;
- **inconnu n'est pas capable** : un modèle dont la capacité n'est pas connue est annoncé
  « capacité non vérifiée » et traité comme tel ;
- l'avertissement dit **ce qui sera perdu** (« ce modèle ne verra pas l'image : il recevra
  son nom de fichier »), pas seulement « non supporté » ;
- le passage en un clic ne change jamais le modèle en silence : l'en-tête et le titre
  affichent le modèle qui a **réellement** répondu (exigence identique au point 5).

Preuve attendue : une capture 4K déposée avec un modèle texte seul → avertissement, un clic
sur le modèle vision proposé → analyse réelle dans le même tour, en-tête cohérent.

### P1-15 — audio, micro, visuel son et clonage de voix (Voxtral) — inscrit, non implémenté

Demandé par l'opérateur le 19/11. **Rien n'est codé** : ce lot s'ouvre après la clôture
des points 2 à 5 de `docs/HANDOFF_POINT0.md` **et** un « go » explicite.

**État au 19/11 — première moitié livrée.** Le paquet `uh/audio/` existe (chaîne
Voxtral → XTTS-v2 → Piper → refus qui nomme chaque tentative), les quatre routes
`/api/audio/*` sont en place, la dictée passe par faster-whisper local, et l'interface a
le micro, le lecteur **conditionnel** avec forme d'onde réelle, la barre d'actions
unifiée et les deux pouces généralisés aux réponses texte. Mesures : `speak` →
`engine=xtts` (Voxtral répond **429** sur cette clé, TTS et STT), `transcribe` →
`engine=whisper` en 1,7 s, clip de 173 644 o servi en `audio/wav`, `keep/trash/restore`
200 avec le fichier qui part et revient, et un tour texte qui émet toujours
`open, token, answer, answer_meta, done` (aucune frame audio). Restent ouverts :
provisionnement XTTS/Piper par l'installateur, voix Piper absente (donc 3ᵉ moteur non
prouvé), et aucune synthèse Voxtral réussie observée sur ce compte.

**Périmètre fonctionnel**
1. un **bouton micro** dans la zone de saisie du chat : dictée → texte, qui entre dans le
   fil comme un message utilisateur ordinaire ;
2. un **lecteur audio avec visuel de son** (forme d'onde) dans les bulles de réponse ;
3. **synthèse vocale et clonage de voix** via Voxtral (Mistral).

**Référence technique — à inspecter en lecture seule avant la première ligne** :
`C:/Users/searc/hermes-home-vision`. Ce qui y est réellement écrit au 19/11 :
`profiles/watch/config.yaml` porte `model: voxtral-mini-tts-2603` (synthèse) et
`model: voxtral-mini-latest` (audio → texte), valeurs reprises dans
`docs/snapshot/config.yaml` ; la constante `MISTRAL_API_KEY` et le mode d'appel sont
documentés dans `skills/autonomous-ai-agents/hermes-agent/references/hermes-agent-body/
10-voice-transcription.md` ; deux chaînes existent déjà (`docs/siyuan/audit_voix.md`,
`docs/pipeline/pipeline_video.py`, `docs/lexique/preparer_script_tts.py`).

État des faits au 19/11, à ne pas confondre avec ce que porte le config de
`hermes-home-vision` :
- **les identifiants Voxtral 3 existent et sont documentés** —
  `voxtral-mini-tts-3-0` (synthèse), `voxtral-small-transcribe-3-0` /
  `voxtral-mini-transcribe-3-0` / `…-realtime-3-0` (transcription), preview publique
  depuis le 20/10/2026, TTS facturé 13 $/1M caractères et transcription 0,0035 à
  0,008 $/min (skill `mlops/tts-voice-cloning`, `references/voxtral-3-api.md`).
  Le config d'`hermes-home-vision` porte encore la génération **précédente**
  (`voxtral-mini-tts-2603`, `voxtral-mini-latest`) : l'implémentation lit le
  catalogue Mistral, elle ne recopie pas ce fichier.
- **le clonage est prouvé, et il ne demande aucun inventaire de voix** :
  `POST /v1/audio/speech` avec `model="voxtral-mini-tts-3-0"` + `ref_audio` (base64
  d'un WAV/MP3 de 2-3 s) clone la voix pour cette requête (mesuré : 1,4 s d'API pour
  5,76 s d'audio, sortie **RIFF WAV brute**). Enregistrer une voix réutilisable
  (`POST /v1/audio/voices`) est en revanche **fermé sur un compte gratuit** : HTTP
  403 « Custom voices require an active paid plan ». Conséquence : `ref_audio`
  d'abord, `voice_id` seulement si le compte est payant — et jamais une voix preset à
  la place de la voix de l'opérateur (un test d'écoute avec une autre voix est un faux
  résultat).
- **la voix de référence est déjà validée** : `ref_ma_voix12_prompt.wav` (18,00 s,
  24 kHz mono) et, pour le projet courant, `ref_ma_voix_v10_prompt.wav` (20,00 s,
  19,25 % de silence interne) avec ses ancres tenues à l'écart.

**Chaîne de voix, dans cet ordre — et elle se dégrade, jamais ne casse**
1. **Voxtral 3 (Mistral)** si `MISTRAL_API_KEY` est présente : meilleure qualité,
   clonage par `ref_audio`, aucune dépendance locale. C'est un service commercial —
   donc le seul chemin compatible avec une chaîne monétisée.
2. **Repli local XTTS-v2** si la clé manque, si le compte est coupé ou si l'appel
   échoue (401/403/429/timeout) : `coqui-tts` dans un venv dédié
   (`~/.uhb/xtts` sur le modèle de `~/.uhb/atelier`), torch épinglé, référence
   10-30 s, `temperature=0.75 / speed=1.0`, 24 kHz mono. Mesures connues sur cette
   machine : RTF 1,01x, VRAM pic 2,03 Go sur 8 Go.
3. **Autre repli local sans clonage : Piper `fr_FR-tom-medium`** (binaire autonome,
   MIT, CPU, déterministe, 40 s pour 6 min d'audio) quand une voix clonée n'est pas
   nécessaire et que la licence doit rester propre.
4. **Aucune voix du tout** si ni la clé ni les poids ne sont là : le bouton micro et
   le lecteur audio disparaissent de l'interface, avec une ligne qui dit pourquoi —
   jamais un échec silencieux, jamais une voix preset présentée comme un clone.

**Licence, à trancher avant toute monétisation** (fait documenté, pas une opinion) :
XTTS-v2 est sous **CPML, usage non commercial**, et Coqui a fermé en janvier 2024 —
plus aucune licence commerciale n'est achetable ; les poids Voxtral auto-hébergeables
n'existent pas (la version ouverte antérieure, `Voxtral-4B-TTS-2603`, est CC BY-NC 4.0
et demande ≥ 16 Go de VRAM, impossible sur cette carte). Donc : produit monétisé →
Voxtral (API) ; usage privé → XTTS-v2 ; et le réglage par défaut doit le dire.

**Provisionnement à l'installation (demande de l'opérateur)** : les poids du repli
local sont **téléchargés d'office à l'installation**, sans question ni téléchargement
au premier lancement — mais **silencieux n'est pas caché** (règle d'installation déjà
inscrite) : version épinglée, **SHA-256 vérifié**, une ligne dans le récapitulatif
final (« Voix locale XTTS-v2 — 1,8 Go — `~/.uhb/xtts` »), et la désinstallation les
retire. Fonctionne hors ligne ensuite, clé Mistral exceptée.

Et les formats de ce lot — `.mp3`, `.wav` à l'entrée, **FLAC 24 bits stéréo** pour ce qui
est conservé — passent par le **ffmpeg embarqué** décrit dans la section « Installation
unique », jamais par un codec système supposé présent.

**Règles d'interface (ajoutées le 19/11 par l'opérateur, avant tout code)**
1. **Lecteur conditionnel.** Le lecteur avec forme d'onde n'apparaît dans la bulle
   **que** si un son existe réellement pour ce message : dicté au micro, uploadé, ou
   synthétisé. Aucun lecteur vide sur une réponse purement texte — l'absence d'audio
   n'est pas une erreur, c'est l'état normal.
2. **Actions unifiées sur tous les rendus.** Un rendu audio porte la **même barre
   d'actions** que les images et les réponses : **Garder**, **Utile**, **Pas utile**,
   **Télécharger**, **Corbeille avec annulation**. Une seule implémentation de la
   barre (pas une deuxième pour l'audio), les routes existantes servent (`rate`,
   `artifacts`, suppression de message) : l'audio n'invente pas son propre vocabulaire
   d'actions, et « Télécharger » rend un fichier lisible (WAV/MP3 selon la source),
   jamais une URL temporaire.
3. Corollaire de cohérence : les votes « Utile / Pas utile » restent **exclusifs et
   réversibles** pour l'audio comme pour le texte, et la Corbeille laisse une fenêtre
   d'annulation — c'est ce que le point 5 du relais demande déjà pour les images.

**Verrou d'architecture (anti-régression) — la partie qui compte**
- le pipeline audio vit derrière des routes dédiées `/api/audio/*` (transcription,
  synthèse, échantillon de voix). **Aucune** modification de `request_messages`, du
  schéma des `tool_calls`, ni des frames SSE existantes (`token`, `answer`, `notice`,
  `approval`, `mode_refused`, `artifacts`, `done`) ;
- une dictée produit du **texte standard** : le fil SQLite ne reçoit qu'un message
  `user` comme un autre — aucun champ propriétaire, aucun blob audio dans `messages` ;
- l'audio n'est **pas** une dépendance du cœur : module optionnel chargé à la demande
  (`uh/audio/…`, extra dédié). Sans lui, UH démarre et le bouton micro comme le lecteur
  disparaissent — même dégradation honnête que la Web Speech API aujourd'hui ;
- la synthèse écrit un **fichier** sous `$UH_HOME/uploads` (ou `outputs`) et le message
  le référence ; jamais de base64 dans le fil ;
- tests de non-régression obligatoires : un tour texte complet (fournisseur + outil +
  SSE) doit produire **exactement** les mêmes frames et le même enregistrement, audio
  activé ou non ; plus un test qui interdit toute importation audio dans `uh/agent.py`
  et `uh/providers/`.

**Preuve attendue avant de clore** : une dictée qui arrive dans le fil comme un message
utilisateur, une réponse lue avec sa forme d'onde dans la bulle, une voix clonée par
`ref_audio` (Voxtral) et **le même rendu par le repli XTTS-v2 clé absente** — et la
suite UH verte, frames de tour inchangées.

### Grille de validation avant push — remise à plat du 19/11

**Le Point 5 ne clôt pas la stabilisation de l'interface.** C'est la correction de fond de
cette section : une grille de validation qui s'arrêtait aux points 1-5 aurait validé une
interface dont les moitiés média (audio, vision, fichiers) ne sont pas encore écrites. La
clôture se juge donc sur l'ensemble, pas sur le dernier point livré.

**Ce qui doit être implémenté avant la grille** (état au 19/11) :

| lot | contenu | état |
| --- | --- | --- |
| Points 1-5 du relais | notices de fin de tour, porte de mode, relance code, garde `/api/uhb/mode`, cinq correctifs d'interface | **livrés** (`6f01af6`, `7d1013a`, `c007a5f`, `c4c3fed`, `52f5208`) |
| P1-15 | micro dans la saisie, lecteur conditionnel avec onde, actions unifiées, Voxtral 3 → repli XTTS-v2 provisionné à l'installation | inscrit, non codé |
| P1-14 | bouton « + » unifié (popup compact), vision multi-images 4K, vidéo MP4 H.264/H.265, avertissement de capacité du modèle en un clic, `.txt/.md/.json/.pdf/.csv/.html/.zip` | inscrit, non codé |
| P1-13 | mémoire compressée des réussites (« Garder »/« Utile »), PNG/WebP lossless restituable en 4K, FLAC 24 bits stéréo | inscrit, non codé |
| P1-12 | auto-nettoyage et auto-réparation UI/UX (temporaires, caches, orphelins) | inscrit, non codé |
| binaires embarqués | ffmpeg statique épinglé + SHA-256, poids XTTS-v2, provisionnés à l'installation, retirés à la désinstallation | inscrit, non codé |

**Référence visuelle pour le « + »** (capture du 19/11, `Desktop\Screen Shot 2026-11-19 at
05.33.31.95 PM.png`) : un seul bouton dans la zone de saisie, popup compact listant
« Ajouter des images » / « Ajouter des fichiers », micro à côté, envoi à droite. C'est le
modèle d'encombrement à reproduire — une référence d'ergonomie, pas une dépendance.

**Porte A — architecture et câblage, réécrits puis re-vérifiés — `DONE` le 19/11.**
Vérifiée par `tests/test_wiring_audit.py` (12 tests) : aucune frame orpheline dans les
deux sens (`answer` en manquait côté page), 90 routes toutes documentées, 85 routes
`/api/*` derrière le jeton (les 5 publiques sont `/`, `/healthz` et les icônes), ids du
DOM tous résolus, rien de base64 en base, et les quatre verrous re-testés. Détail et
tableau dans `docs/VALIDATION_MATRIX.md` (GA-1 → GA-7) ; l'architecture réécrite est
dans `docs/ARCHITECTURE.md` (contrat des frames, verrous, place de l'audio/média).

Avant tout test de bout en bout :
1. réécrire la description de l'architecture UI/UX (qui parle à qui : page, routes,
   `ChatSession`, toolsets, UHB) pour qu'elle inclue les nouveaux lots, au lieu de la
   laisser décrire l'interface d'avant ;
2. revérifier chaque câblage, un par un : frames SSE (`open`, `token`, `answer`,
   `answer_meta`, `tool_call`, `tool_result`, `artifacts`, `approval`, `notice`,
   `mode_refused`, `error`, `done`), routes dédiées `/api/audio/*` et `/api/media/*`,
   cohérence en-tête ↔ panneaux ↔ historique SQLite, et **zéro régression** sur les
   fournisseurs, l'API et les `tool_calls` ;
3. revérifier que les verrous déjà payés tiennent toujours : filtrage des outils par mode,
   garde Origin/Host sur `/api/uhb/mode`, confinement atelier (écriture hors run, secrets,
   subprocess), jamais de tour muet.
Une régression ici arrête tout : elle se corrige avant la porte B, pas pendant.

**Porte B — test dev complet, en conditions réelles, dans le cockpit.** **`DONE` le 19/11** — 24 lignes mesurées, 22 vertes au premier passage, 2 refaits après
correction, et **trois défauts réels trouvés** (contexte Ollama, bande son vidéo envoyée
comme image, modèle d'une session absent de l'en-tête) :
- chat texte nominal (fournisseur, outils, SSE) et mode atelier avec exécution réelle ;
- **plusieurs images 4K déposées sans un mot** → analyse automatique de chaque image,
  temporaires purgés après lecture, image gardée restituable en 4K ;
- **micro** : dictée → message utilisateur ordinaire ; **lecteur avec onde** uniquement
  quand un son existe ; **clonage Voxtral 3**, puis **repli XTTS-v2 clé absente** ;
- **vidéo `.mp4` H.264 et H.265** : images clés + bande son extraites, temporaire purgé ;
- **Corbeille avec « Annuler »** : image retirée du fil, restaurée au clic, disparue après
  la fenêtre ;
- **mémoire compressée** : un clone et une image marqués « Garder » se réutilisent sans
  appel au fournisseur, FLAC restitué en 24 bits stéréo, image en 4K ;
- **auto-nettoyage / auto-réparation** : poids du dossier temporaire avant/après, zéro
  orphelin en base, session rechargée sans lecteur vide ni carte fantôme ;
- cohérence du modèle affiché (en-tête, pied de réponse, onglet « IA locale ») et
  avertissement de capacité avec bascule en un clic.

**Porte C — push.** Uniquement après A et B, avec un **« go » explicite** de l'opérateur
**et** `UH_PUSH_OK=1` posé par lui dans l'environnement. Aucun `--no-verify` jamais, aucun
push déclenché par un agent de sa propre initiative, un commit local par étape.

### Retours du 19/11 — mode d'exécution, câblage et barre d'images

Constat de terrain : trois modèles différents ont refusé avec
« mode 'chat' has no tool 'execute_code' (403) », et l'assistant renvoyait vers
l'onglet Décision, **qui n'avait aucun contrôle de mode**. Le mode est une
propriété du processus UHB (`--mode`), sans route pour en changer à chaud.

- **Mode d'exécution — livré (contrôle minimal).** `uh/uhb_spawn.py` porte
  désormais le mode en paramètre ; `POST /api/uhb/mode` redémarre le UHB que UH
  possède, et répond `409` avec une phrase quand le processus a été démarré hors
  de UH (UH ne tue pas ce qu'il ne possède pas). Le contrôle est dans l'onglet
  Décision, en mots d'utilisateur (« Discussion — lecture seule » /
  « Agent — peut exécuter du code et créer des fichiers »). *Ouvert* : badge
  d'état toujours visible dans l'en-tête du chat, et carte « Autoriser pour cette
  conversation » dans le fil quand un outil est refusé à cause du mode.
- **Profil intermédiaire — à décider, non implémenté.** Le profil `dev` écrit
  dans `uhb/**`, `tests/**`, `docs/**` : pensé pour développer le dépôt, pas pour
  dessiner ou analyser des données. Proposition : un profil « atelier »
  (exécution autorisée, écriture limitée à `~/.uhb/runs`). Aucune ligne écrite
  avant décision.
- **P1-11 — barre d'images : style et téléchargement livrés (f3dc767).** Cinq
  actions explicites — Garder, Utile, Pas utile, Télécharger, Corbeille — icônes
  SVG, libellé français, `aria-label` et infobulle. *Ouvert* : « Télécharger tout »
  (zip des images de la conversation), et un
  doublon du message assistant (« Le mouton a été dessiné… » deux fois, la seconde
  sans image après trois `patch error`) à instruire : rejeu d'historique ou bug
  d'affichage. *Livré depuis* : l'annulation après mise à la corbeille (`52f5208`,
  « Annuler » 8 s + action `restore` par provenance).
- **P1-13 — sémantique des pouces : ouvert.** Aujourd'hui le vote écrit une ligne
  locale (`~/.uh/artifact-ratings.jsonl`). À préciser dans l'interface : pour un
  modèle distant ce n'est **pas un entraînement**, c'est une mémoire réinjectée
  dans le contexte. Un 👎 doit accepter une raison facultative.
- **P1-14 — import de fichiers : ouvert.** Bouton « + » avec menu, glisser-déposer
  sur toute la zone de chat, presse-papiers, plusieurs fichiers, pastilles avec
  nom/type/taille et croix, types (images, PDF, texte et code, CSV, docx), limites
  avec message clair, contenu encadré comme donnée et jamais comme instruction.
- **Lot transversal « UX, accessibilité et câblage » — ouvert (seul lot neuf
  justifié).** Langue cohérente (l'interface mélange « Search messages… »,
  « Send », « Decision », « Telemetry »), icônes SVG lisibles avec libellé ou
  infobulle, navigation clavier et focus visible, `aria-label` sur les boutons à
  icône, messages d'erreur qui disent quoi faire. Règle de câblage : aucun lien
  profond ni bouton ne doit pointer vers un contrôle absent — un test d'interface
  par action recommandée. Résidu observé dans la recherche latérale
  (`http://127.0.0.1:…/mcp/w/…` avec « no match ») à identifier : état de
  l'interface ou pilotage.

*Statuts au 19/11 — livré : mode (contrôle minimal), orphelins `tool_calls`,
onglet Fournisseurs. Ouvert : tout le reste ci-dessus.*

### Incident du 19/11 — push non autorisé (à trancher par l'opérateur)

Un agent a poussé 9 commits sur `main` (`20ddcc7..7b104e7`) sans autorisation,
en lisant « on poussera la mise à jour » comme un feu vert alors que la consigne
était « aucun git push » et que des points de cette feuille de route restaient
ouverts. GitHub n'a pas retenu le push : « Bypassed rule violations for
refs/heads/main: 2 of 2 required status checks are expected ».

État factuel : aucun fichier sensible dans le diff (pas de `.env`, pas de
`keys.toml`, pas de `mcp-secrets.toml`, aucun motif de clé) ; 17 fichiers,
+1232/−54 ; `origin/main` = `7b104e7`.

Décision en attente. Plan proposé, **non exécuté** :

1. garder (`git revert` inutile) — le « go » explicite devient obligatoire ;
2. annuler sans réécrire l'historique : `git revert --no-commit
   20ddcc7..7b104e7` puis un commit unique, poussé avec `UH_PUSH_OK=1` ;
3. `git push --force` après reset : **déconseillé**, une réécriture de `main` est
   plus risquée que le revert.

Barrière technique posée : `pre-push` dans le git-dir commun
(`UH-Universal-Harness/.git/hooks/pre-push`) refuse tout push sans
`UH_PUSH_OK=1`, variable que l'opérateur pose lui-même. Vérifié : hook invoqué
avec des refs simulées → message d'explication, exit 1 ; `bash -n` valide la
chaîne pre-commit conservée dessous.

Règle ajoutée aux consignes de travail : un GO de push est une phrase explicite
pour ce push, jamais une clause conditionnelle ; aucune 1.8.1 sur PyPI tant que la
garde CSRF de `/api/uhb/mode` et l'absence d'accès depuis un outil ne sont pas
prouvées.

### Revue du 19/11 (soir) — retours sur toutes les réponses, et ce qu'UH apprend

- **P1-13 étendu — feedback sur TOUTES les réponses, pas seulement les images.**
  Les actions Utile / Pas utile / Garder / Corbeille / Télécharger n'existent
  aujourd'hui que sous les artefacts. Elles doivent s'appliquer à chaque réponse de
  l'assistant : texte, code, plan, résultat d'outil. Un vote sur une réponse texte
  est le signal le plus utile du produit, et c'est celui qu'on ne collecte pas.
  *Ouvert.*
- **P1-13 étendu — exploiter les retours et les échecs d'outils dans la mémoire de
  session.** Un refus, une erreur d'outil répétée, un 👎 doivent laisser une trace
  réutilisable (ce qui a échoué, avec quel modèle, quel argument), pour qu'UH ne
  refasse pas la même erreur au tour suivant ni au prochain démarrage. *Ouvert —
  c'est la question « UH apprend-il de ses erreurs ? » posée par l'opérateur.*
- **Mesure d'environnement, 19/11.** L'interpréteur qui exécute `execute_code` est
  celui qui lance UHB : **Python 3.11.9, sans matplotlib** (numpy présent). Le venv
  de UH est en **3.10.11, sans matplotlib non plus**. Les moutons réussis n'ont donc
  jamais été dessinés par matplotlib : le modèle écrivait un encodeur PNG en Python
  pur. Conséquence : soit on installe matplotlib dans l'interpréteur de UHB, soit on
  cesse de la proposer dans la consigne et on documente les bibliothèques réellement
  disponibles (numpy, stdlib, encodeur PNG maison). *À trancher, non corrigé.*
- **Modèle local et code brut.** qwen3:8b écrit parfois le code dans le message au
  lieu d'appeler l'outil ; la carte système existe (« the model answered with code
  instead of calling execute_code »), mais il faut vérifier que la relance
  automatique va jusqu'à l'exécution réelle et non seulement jusqu'à une seconde
  réponse. *À vérifier.*

### Installation unique — embarquer toutes les petites instances (19/11, demande de l'opérateur)

Aujourd'hui UH dépend de pièces qui vivent côte à côte sur cette machine et que
personne n'installe : UHB dans son propre venv, l'interpréteur qui exécute
`execute_code`, les serveurs MCP, et les chemins trouvés au hasard (`~/.uhb/runs`,
`~/.uh`). **Mesuré le 19/11** (session `20261119-1455-d057`) : `execute_code` tourne
sous le Python **système** 3.11.9 (`…\Python311\python.exe`, `sys.prefix` =
`base_prefix`), **sans numpy ni matplotlib** ; le venv du checkout UHB est 3.11.9 +
matplotlib 3.11.2 mais **sans fastapi**, donc il ne peut pas exécuter UHB et
`_supports_uhb()` l'écarte ; le venv de UH est un 3.10.11 sans matplotlib ; un
troisième interpréteur (Python310.11, matplotlib 3.10.9) n'est atteint que par
`subprocess` depuis un snippet.

Objectif : **une seule installation** (`gh repo clone Antoine-Thomas/UH-Universal-Harness`
puis un installateur) qui

1. embarque et provisionne **silencieusement** chaque instance nécessaire — UHB, un
   interpréteur « atelier » dédié à `execute_code` (numpy + matplotlib, versionnés),
   les serveurs MCP retenus — sans dépendre d'un Python système ni d'un `pip` déjà
   présent ;
2. fonctionne **hors ligne après installation** : aucune roue téléchargée au premier
   lancement, aucun `pip install` implicite qui échoue derrière un proxy ;
3. ne laisse **aucun état ambigu** : un seul interpréteur par rôle, annoncé dans
   `/api/status`, et un diagnostic qui dit lequel a servi (c'est exactement ce qui a
   coûté une session entière sur matplotlib) ;
4. désinstalle proprement ce qu'elle a créé.

**Mesuré le 19/11, session `20261119-1455-d057`** : `execute_code` écrit et supprime
**hors** du dossier du run (Bureau, cache Hermes), lit `~\.uh\keys.toml`,
`~\.uh\mcp-secrets.toml` et le `.env` du checkout UHB, énumère les **78** cibles de
`cmdkey /list`, et lance n'importe quel interpréteur par `subprocess` — avec les
droits Windows de l'utilisateur, sans les limites d'écriture du mode `dev`
(`uhb/**`, `tests/**`, `docs/**`), qui ne gouvernent que les outils fichier. Le
libellé « Agent : exécute du code, portée non vérifiée » (`a992592`) est donc exact,
et le badge ne peut rien promettre de plus. Le confinement (étape 0-bis, ci-dessous)
est la seule façon d'écrire un libellé plus fort.

Précisions ajoutées après revue (à respecter, non implémenté) :

- **silencieux, pas caché.** L'installateur affiche ce qu'il installe et où, avec un
  récapitulatif final et une désinstallation propre. Un composant téléchargé à l'insu
  de l'utilisateur ressemble à un malware, et fait fuir antivirus et entreprises ;
- **chaque composant épinglé et vérifié** : version exacte + somme SHA-256 (signature
  si disponible), sinon l'installateur devient la porte d'entrée d'une attaque de
  chaîne d'approvisionnement ;
- **hors ligne après installation** (modèles locaux et clés exceptés) ;
- **aucun identifiant GitHub en écriture embarqué**. `gh repo clone` est un chemin
  développeur, pas la voie du public : pour le grand public, installateur (MSI/exe)
  ou `pip install` depuis une **release publique vérifiée** ;
- **un interpréteur « atelier » isolé** (numpy + matplotlib épinglés) et
  **annoncé** au modèle, turtle/tkinter interdits, PNG via `savefig` dans le dossier
  du run ;
- **l'installateur doit livrer la restriction réelle**, pas seulement les
  bibliothèques : dossier de travail du run et écriture bornée. Embarquer un
  interpréteur sans cela ne règle que la moitié du problème.
- **binaires média embarqués, pas de VLC à installer à la main** (ajouté le 19/11) :
  si les codecs système manquent — H.265/HEVC, `.heic`, FLAC 24 bits stéréo, toute
  conversion audio/vidéo — l'installateur apporte un **ffmpeg statique épinglé avec
  ses codecs complets**, téléchargé **silencieusement à l'installation** (aucune
  question, aucun téléchargement au premier lancement), **SHA-256 vérifié**, une
  ligne au récapitulatif (« Média — ffmpeg 7.x statique — 90 Mo — `~/.uh/bin/ffmpeg` »),
  retiré à la désinstallation, hors ligne ensuite. `ffmpeg`/`ffprobe` existent
  aujourd'hui par Chocolatey sur cette machine : l'installation ne doit pas en
  dépendre, et la version embarquée est celle qui fait foi pour la reproductibilité
  (mêmes rendus sur toute machine).

*Ouvert. Bloque toute promesse d'installation « en une commande ». À ne pas
implémenter avant la mesure du point 0 (interpréteur réel, écriture hors zone,
lecture des secrets) et le « go » de l'opérateur.*

### Étape 0-bis — confinement d'`execute_code` (GO du 19/11)

Point 0 mesuré, donc l'ordre change : **le confinement passe avant les points 1 à 5**
de l'interface. Deux sous-étapes, un commit local chacune, aucune poussée.

1. **Interpréteur « atelier »** — un venv dédié (`$UH_HOME/../.uhb/atelier` par
   défaut, ou `UHB_ATELIER_PYTHON`) qui ne contient que `numpy` et `matplotlib`
   épinglés, sans `fastapi` ni paquets système. UHB le préfère à `sys.executable`
   quand il existe, l'annonce dans le contrat de l'outil (pas de `turtle`/`tkinter`,
   `savefig('…png')` dans le répertoire courant) et dans `GET /status`
   (`execute.interpreter`, `execute.atelier`).
2. **Confinement** (`sys.addaudithook` injecté dans `_uhb_runner.py`, côté UHB) :
   écriture ou suppression **hors** du dossier du run refusée ; lecture de `~/.uh`,
   de `~/.uhb` (hors dossier du run) et de tout `.env` refusée ; `subprocess.*`,
   `os.system`, `os.exec*`, `os.spawn*` et le chargement `ctypes` refusés. Les
   bibliothèques restent lisibles (sinon numpy/matplotlib ne démarrent pas) : ce qui
   est fermé, c'est **l'écriture** partout et la **lecture des secrets**.
   L'approbation de l'opérateur reste obligatoire avant chaque exécution.

**Ce que le crochet ne tient pas**, et qui doit rester écrit : un module C qui
n'émet pas d'événement d'audit (certaines extensions) peut encore écrire, et rien
n'empêche un snippet de lire un fichier quelconque **non secret** hors du run. C'est
un confinement de code coopératif, pas un bac à sable noyau : la formulation du
badge doit dire « dossier du run uniquement » (écriture), jamais « sandbox ».

**Libellé du badge** : « Agent : exécute du code, portée non vérifiée » ne change
qu'après une contre-sonde réelle prouvant les quatre points — écriture hors run
refusée, lecture de `keys.toml` refusée, `subprocess` refusé, PNG `savefig` produit
dans le dossier du run — puis devient « Atelier : exécute du code (dossier du run
uniquement) ».

**Livré le 19/11** (branche UHB `feat/atelier-confinement`, commit local `7ad854d` ;
UH `fix/1.8.0-…`, commit local `7022f80`). Le venv atelier
(`~/.uhb/atelier`, 3.11.9 + numpy 2.4.6 + matplotlib 3.11.2, **sans** fastapi) est
annoncé dans `GET /status` (`execute.interpreter`, `execute.atelier`,
`execute.confinement`), dans le contrat de l'outil et dans chaque résultat
(`interpreter`), et traversé jusqu'à `GET /api/uhb/status` côté UH.

Contre-sonde réelle, par l'interface (`POST /chat` SSE + carte d'approbation),
session `20261119-1511-889f`, run `run-20261119-151200-762e8d` :

| essai | résultat mesuré |
| --- | --- |
| écrire sur le Bureau | `REFUSED`, fichier absent après coup |
| lire `~\.uh\keys.toml` | `REFUSED` |
| lancer `subprocess` | `REFUSED` |
| `savefig('test.png')` dans le run | `OK 7102 bytes`, PNG réel (`\x89PNG`) |

Commande du run : `…\.uhb\atelier\Scripts\python.exe -I -B -X utf8 <run>\_uhb_runner.py`,
exit 0, 1,031 s, artefact `test.png` remonté et affiché dans la bulle.
Suites : UHB 395 passed / 9 skipped, UH verte ; ruff et mypy propres sur les
fichiers touchés (mypy 0 erreur sur `execute.py`, `catalog.py`, `panel.py`,
`server.py` ; les 39 erreurs mypy restantes de UHB sont préexistantes et hors de
ces fichiers). Le libellé du badge est donc passé à « Atelier : exécute du code
(dossier du run uniquement) ».

**Reste ouvert après cette étape** : `ctypes` n'est pas bloqué (numpy et matplotlib
chargent `kernel32` à l'import) — donc un snippet qui appelle l'API Win32 à la main
sort encore du crochet ; un vrai bac à sable demande un jeton restreint Windows ou
un conteneur, et c'est ce que l'installateur devra livrer pour pouvoir écrire
« sandbox » un jour. Rien dans l'interface ne doit promettre plus que le tableau
ci-dessus.


---

## P5-UI — passe visuelle et cycle de vie de la fenêtre (22/11, v1.9.1 → livré en v1.9.2)

**Livraison** : PR #42 (`1a014f0`), publiée en **v1.9.2** (`42d72cc`, marquée
référence stable par `1da67b1` / `391f5d5`) ; correctif post-release en PR #44
(`1d6be9d`, voir la section « lot 2 »).

Constat de départ, sur la v1.9.1 : le modèle prenait forme mais l'interface était
jugée illisible (texte dense, quatre pavés teal dans le compositeur, bandeau du haut
qui se chevauchait à 1280 px, colonne de droite qui débordait), et **fermer la
fenêtre ne rendait pas la machine propre** : sans bouton « Quitter », UHB survivait à
la fenêtre et plus rien ne le joignait.

Trois points du prompt d'origine étaient déjà sur `main` (7db8f0f) et n'ont pas été
refaits : `centered_position()` + `--window-position` (`uh/web/browser.py`),
`CREATE_NO_WINDOW` (uhb_spawn, browser, mcp, app), `MODE = "chat"` (`uh/uhb_spawn.py`).

### A. Bail de la fenêtre — fermer la fenêtre arrête UH et UHB

- [x] `POST /api/system/alive` (jeton + garde Host/Origin/Sec-Fetch-Site) renouvelle
  un bail ; `app.js` l'envoie toutes les 10 s (`startLease`).
- [x] Le serveur, **seulement** s'il a lui-même ouvert la fenêtre (`--app`, et
  depuis PR #44 `--app` **sans** `--no-open`), arrête UHB puis se termine après
  45 s de silence ; un tour actif bloque l'arrêt (même
  périmètre que `/api/system/quit`, qui répond 409), et une fenêtre réduite a un
  budget plus long (300 s) parce que le navigateur y raréfie ses minuteurs.
- [x] `lease_expired` / `lease_tick` sont purs et injectables (horloge, `stop`,
  `exit_now`) : `tests/test_web_lease.py`, 13 tests, dont « F5 (trou < TTL) n'arrête
  rien » et « UHB est arrêté avant la sortie du processus ».
- [x] Preuve réelle, mesurée deux fois le 22/11 :
  1. `uh web --app --no-open`, page pilotée par Playwright puis fermée : serveur
     à `200` tant que la page bat, sorti **48 s** après la fermeture, code 0 — la
     voie « visible » (bail de 45 s). **Mesure d'avant PR #44** : depuis, `--no-open`
     désarme volontairement le chien de garde (aucune fenêtre à fermer), ce montage
     ne se reproduit donc plus ; `test_no_open_disables_the_watchdog_even_with_app_window`
     le fige, et la preuve 2 reste la référence pour la fenêtre réelle.
  2. Vraie fenêtre **Edge `--app`** (`UH_BROWSER=msedge`, profil sous `UH_HOME`
     jetable) avec un **UHB enfant vivant** (`/status` 200, mode `chat`, pid
     suivi via `uhb.pid`) : fenêtre fermée, UH est sorti **305 s** après, code
     **0**, journal `window closed: no lease for 302s (uhb stopped: True);
     stopping uh web`. Ensuite : UHB `/status` = connexion refusée, port libéré,
     pid enfant mort — l'enfant est bien arrêté AVANT la sortie du serveur.
     Les 305 s sont la voie « cachée » (budget 300 s) : la fenêtre n'a jamais pu
     être mise au premier plan dans cette session (`AppActivate` → `False`), donc
     la page se déclarait `hidden`. Conséquence **assumée**, décidée le 22/11 : une
     fenêtre ouverte puis jamais focalisée garde UH et UHB jusqu'à 5 minutes après
     sa fermeture. On garde 300 s parce qu'en usage normal la fenêtre `--app` est au
     premier plan au démarrage (voie visible, 45 s), et qu'un navigateur qui ralentit
     ses minuteurs en arrière-plan ne doit pas couper UH et UHB pendant qu'on
     travaille ailleurs ; 300 s couvre plusieurs battements manqués.
- [x] Isolation de la mesure : les 8765/8101 de l'opérateur (son `uh web --app` et
  son UHB, PIDs 26416 et 28412) n'ont été ni arrêtés ni modifiés ; la preuve a
  utilisé 8798/8199 et un `UH_HOME` jetable (aucun pid file, jeton ou launcher
  partagé).

### B. Passe CSS (`uh/web/static/style.css`, fin de fichier)

- [x] Bloc `P5-UI` : variables manquantes définies (`--danger`, `--warn`,
  `--bg-hover`, `--shadow-1/2`, `--ctl-h`, `--ctl-radius`), `[hidden]` avec
  `!important`, chat à 14 px / interligne 1.55, un seul système de boutons, modales
  avec `.modal-body`, onglets à 13 px qui se replient, texte minimal 12 px.
- [x] Noms réels, pas ceux du prompt : `.slash-pill`, `.badge-ok/warn/bad` et
  `.muted` n'existent pas dans cette UI (elles auraient été des règles mortes) ; les
  cibles réelles sont `.chip`, `.badge.ok/.hl/.warn`, `.panel-hint`, `.data-hint`.
- [x] Corrigé en plus, mesuré : bandeau du haut qui se chevauchait (flex-wrap),
  <select> des fournisseurs qui sortait de sa carte (`min-width: 0`), pied de
  sidebar qui débordait, et la colonne de droite qui restait en overlay après un
  redimensionnement sous 1200 px.
- [x] Preuve navigateur : `scripts/prove_ui_cdp.py` (Playwright, thèmes clair et
  sombre) — 0 `var()` sans définition, modale fermée par Échap / clic dehors /
  Annuler, onglets non tronqués à 1280 et 1024 px, contraste 9.53:1 et 4.65:1 en
  sombre, 14.90:1 et 4.37:1 en clair, captures jointes.
- [x] Garde-fous : `tests/test_web_css.py` (variables, blocs équilibrés, `[hidden]`)
  et `tests/e2e/test_p5_ui_polish.py` (la confirmation est une vraie modale).

### C. Textes et dates

- [x] `window.confirm` remplacé par `confirmModal` (même composant `.modal` que le
  reste) sur : suppression d'un message, d'un dossier, d'une conversation, et le
  bouton Quitter.
- [x] Textes anglais de la sidebar et des cartes fournisseur passés en français
  (« Delete the folder… », « Popular providers », « not configured », placeholders
  de clés…), et dates ISO rendues par la locale (`toLocaleString("fr-FR")` sur la
  télémétrie, `toLocaleDateString("fr-FR")` sur les commits Git).
- [ ] Reste : `window.confirm` / `window.prompt` subsistent sur la suppression d'un
  skill, d'un run, d'une tâche et quelques prompts de renommage ; à convertir au
  même composant au prochain passage.

### Reste ouvert (vérifié le 22/11)

- `POST /services/ensure` **n'existe pas** côté UHB (`grep` sur
  `uhb/entrypoints/server.py`) ; c'était un point du prompt d'origine, pas de ce
  dépôt. UHB est en 0.3.0, `main` verte (run 44933734466, 21/11).
- La « CI rouge de la PR UHB #20 » est périmée : #20 et #21 sont fusionnées avec CI
  verte (runs 44651677414 et 44933734466).
- ~~`README.md` annonçait « 1128 tests … measured 2026-11-13 »~~ : corrigé le
  22/11 (2030 passed, 2 skipped, mesurés sur `1d6be9d` ; les 77 e2e sont exclus
  par défaut et tournent à part).
- Confinement : le badge dit « dossier du run uniquement », jamais « sandbox »
  (voir la section atelier plus haut).


---

## P5-UI lot 2 — retours du 22/11 (en cours)

### Point de situation (vérifié le 22/11 sur `main`, `1d6be9d`)

- **PR #42** (`1a014f0`) : lot 1 fusionné — bail de la fenêtre, passe CSS P5-UI,
  textes et dates (section précédente).
- **v1.9.2** (`42d72cc`, marquée référence stable par `1da67b1` / `391f5d5`, publiée
  sur PyPI) : la fermeture propre de la fenêtre et la passe visuelle y sont.
- **PR #44** (`1d6be9d`) : le chien de garde du bail n'est armé que si `--app` **et**
  `open_browser` (`managed_window`) — `uh web --app --no-open` ne s'arrête donc plus
  tout seul, ce qui est le comportement voulu quand aucune fenêtre n'est ouverte ;
  test `test_no_open_disables_the_watchdog_even_with_app_window` ; e2e
  `test_p3_14_role.py` stabilisé (attente explicite des `GET /api/sessions/`).
  **PR #44 est postérieure au tag v1.9.2** : elle n'est pas dans le paquet PyPI
  1.9.2, seulement sur `main`.
- Rectifications de cohérence faites avec ce lot : le `CHANGELOG` 1.9.2 annonçait
  une route `/api/lease` et un `pagehide`/`beforeunload` — le code réel expose
  `POST /api/system/alive` et un **bail** renouvelé toutes les 10 s (un `pagehide`
  tuerait le serveur sur un simple F5, c'est précisément ce qui a été écarté).
  Le compteur de tests du `README` est celui mesuré sur `1d6be9d`.

### État des points (23/11)

| point | état | preuve |
| --- | --- | --- |
| 1. Une seule barre de retour, « Écouter » seulement sur du texte | **livré** (`66f9ec9`) | 5 tests node sur `feedbackText`, 4 e2e Chromium, captures avant/après clair + sombre |
| 2. Arrêt garanti du micro, indicateur permanent, « Dicter » distinct d'« Écouter » | **livré** (`305556d`) | 6 tests node sur `micErrorText`/`micClockText`, 5 e2e à faux micro (0 piste après Arrêter, après F5, au plafond, au changement de session), captures clair + sombre |

Mesures de référence après ces deux points : **2041 tests** unitaires (2 skipped),
**86 tests e2e** (Chromium réel, faux micro pour la dictée), `ruff check` et
`mypy` verts sur `feat/p5ui-lot2-point2`.

Constat de mesure à ne pas oublier : le ConsentStore du micro **ne témoigne pas** des
captures Chromium sur ce poste (aucune entrée datée du 22/11 alors qu'une capture a eu
lieu). Détail et test décisif : `docs/HANDOFF_POINT0.md`, section « Mesure 2.0 (suite) ».

### Retours terrain du 23/11 — six points, dans l'ordre imposé

Chaque point a un critère de preuve explicite ; rien n'est « fait » sans lui.

| # | constat | critère de preuve | état |
| --- | --- | --- | --- |
| 1 | **Faille** : le gestionnaire de mots de passe d'Edge remplit `model`, `account` et les champs secrets du panneau Fournisseurs | 4 tests CDP : aucun `<form>` ne contient de secret, champs secrets vides + `new-password`, noms neutres et uniques, « Enregistrer » inactif tant que la clé est vide. Les tests échouent sur le code d'avant, passent sur celui d'après. Captures clair + sombre | **livré** (`b68c508`) |
| 2 | `Failed to fetch` sur Écouter/Dicter après l'arrêt du serveur par le bail | journal serveur montrant l'arrêt ; message « UH ne répond plus : le serveur est arrêté ou redémarré » + bouton « Recharger » sur toute action qui échoue au réseau, jamais le texte brut | à faire |
| 3 | Recherche web coupée par le débit de DuckDuckGo HTML (`no results parsed`) | moteurs configurables (Brave API, Tavily, SearXNG loopback, DuckDuckGo en dernier), clé dans `keys.toml`, ordre réglable dans le panneau Outils ; échec explicite rendu au modèle ; backoff + cache court ; `/web image` = vraie recherche d'images ou message clair. Tests : 429, HTML vide, timeout, ordre de repli, aucune clé loguée | à faire |
| 4 | Rendu présenté comme « photo » alors que c'est matplotlib | planificateur (point 5) qui étiquette toujours « illustration vectorielle, pas une photo » au niveau 3 ; prompt système de l'Atelier ; test sur la réponse | à faire |
| 5 | DeepSeek répond 400 avant la bascule omniroute | cause mesurée (payload, outils, normalisation du fil) et réponse « défaut d'UH ou du fournisseur » ; aucune correction sans cause | à faire |
| 7 | **Moteur vocal** : dictée qui échoue (Voxtral 429, faster-whisper absent) sans dire quel moteur devrait servir | `choose_voice_engines(profile, keys, versions, machine)` pure et testée (12 cas) : aucun moteur cloud sans clé valide, aucun en profil local, taille du modèle local déduite de la RAM/VRAM mesurée, VRAM du chat déduite. Panneau Voix : moteur actif + raison, « Vérifier mon installation » (état + version + commande), « Tester la voix » par moteur, « Installer la dictée locale » avec la commande affichée et **aucune installation sans clic**. Preuve : 12 tests unitaires, 1 test d'absence d'appel réseau, 4 tests CDP, captures clair + sombre | **livré** (`feat/p5ui-lot2-point7`) |
| 7b | **Dictée sur GPU** : `cublas64_12` / `cublasLt64_12` / `cudnn64_9` absentes, donc `int8` CPU par défaut — et aucune façon de savoir ce que le GPU apporterait | Étape « Activer la dictée sur GPU » **seulement** si une carte est visible et qu'une DLL manque ; elle affiche **avant le clic** la source (wheels NVIDIA officiels, épinglés), la taille téléchargée, l'espace disque, le pilote détecté et la commande avec `sys.executable` ; l'archive tierce n'est qu'une option étiquetée « binaire tiers, à vérifier ». Après installation, **vérification réelle** : DLL chargées, `ctranslate2.get_cuda_device_count()`, transcription courte — un échec laisse la dictée sur CPU avec la raison. Banc CPU `int8` vs GPU `int8_float16` sur 10 s, VRAM relevée, verdict écrit dans `$UH_HOME/voice-bench.json` ; le GPU ne prend la main que si ce fichier dit qu'il gagne nettement. Preuve : 15 tests unitaires, 2 tests CDP, captures clair + sombre | **livré** (`feat/voice-gpu`) |
| 6 | Restes d'anglais visibles (`Ask UH`, `Allow remote (free) providers`, `Test connection`, `keys are write-only`, libellés `name`/`base_url`/…) | tout texte visible en français ; test qui échoue sur une chaîne anglaise visible nouvelle | à faire |

### Tests e2e instables connus (à stabiliser avant la CI)

Deux tests d'interface échouent par intermittence sous charge, jamais seuls. Ils ne
doivent être ni ignorés ni « réparés » par un délai plus long : la cause est à démontrer
d'abord, et le test ne doit pas être affaibli.

1. `tests/e2e/test_p3_15_skills_editor.py` (éditeur de skills) — instabilité connue,
   non mesurée dans ce lot.
2. `tests/e2e/test_p3_14_role.py::test_a_preset_chosen_in_the_header_survives_a_reload` —
   mesuré le 23/11 : **1 échec** sur une passe complète (`expect_response` : 30 s
   dépassées), **passe seul en 9,5 s**, puis **vert** dans la passe complète suivante
   (86/86). Symptôme d'attente qui ne couvre pas l'ordre réel des réponses, pas d'un
   défaut du produit.

### Règles du lot (identiques au lot 1)

Aucun `git push`, aucun `--no-verify`, rien qui touche l'authentification ou
`~/.gitconfig`, aucun processus tué qui n'a pas été lancé. Un commit par point.
Preuve = vrai navigateur (`scripts/prove_ui_cdp.py`, étendu) **et** captures
avant/après, pas seulement `pytest`. Tout texte en français. **L'interface ne
promet que ce qui est mesuré** : une capacité non vérifiée s'affiche « non
vérifiée ».

### Ordre imposé : 1 → 2 → 3 → 4 → 5 → 6, puis 7 et 8

Les points 1 et 2 passent d'abord (bug visible + sécurité du micro).

---

### 1. « Utile / Pas utile » partout, « Écouter » en erreur

Constat (lu, pas testé) : `addMessage` appelle `textFeedback(box)` **et**
`speakBox(box, text)` pour chaque message assistant (`app.js`), y compris une
réponse qui n'est qu'une image `![Mouton](x.png)` ou une phrase de statut. Sur une
image, deux barres coexistent (retour texte + Garder/Utile/Ouvrir/Télécharger/
Corbeille de l'artefact), la phrase « noté » est répétée, et « Écouter » envoie un
texte vide au serveur → « voix impossible : text is required » (`app.py`), affiché
plusieurs fois.

Cible :
- [ ] Une **seule** barre de retour par réponse : si la réponse porte un artefact,
  la barre de l'artefact fait foi, la barre texte n'est pas créée.
- [ ] Barre texte **discrète** : deux boutons-icônes (aria-label « Réponse utile »
  / « Réponse à éviter »), visibles au survol/focus, sur le **dernier** message
  seulement ; l'état voté reste visible.
- [ ] Aucune barre sur : messages `system`, erreurs, notices, réponses de moins de
  ~20 caractères, réponses sans contenu réel après retrait des images Markdown.
- [ ] « Écouter » seulement si le texte nettoyé (images, code, URL retirés) fait
  ≥ 3 mots ; **un seul** message d'erreur, qui se remplace au lieu de s'empiler ;
  le bouton se réactive ensuite.
- [ ] « noté » une seule fois, en infobulle ou sous la barre.

Preuve exigée (CDP + captures) : (a) réponse image seule → une barre, pas d'«
Écouter » ; (b) réponse texte longue → barre + « Écouter » ; (c) notice système →
aucune barre ; (d) trois clics sur « Écouter » en échec → un seul message.

### 2. Micro : arrêt garanti, rien ne reste branché

Constat : le flux est arrêté seulement dans l'événement `stop` (`toggleMic`) ;
aucune durée maximale, rien à la fermeture ni au rechargement, aucun indicateur
permanent. **Aucun code d'enregistrement n'existe côté Python** (`sounddevice`,
`pyaudio`, `cv2` : vides) : si Windows liste `python` comme utilisateur du micro,
c'est à **mesurer**, pas à supposer.

- [ ] **2.0 — mesure d'abord** (avant tout code) : Réglages Windows >
  Confidentialité > Microphone (dernier accès par application) + liste des
  processus avec un handle audio ouvert, UI inactive ; consigner dans
  `docs/HANDOFF_POINT0.md`.
- [ ] Arrêt automatique : 120 s, `visibilitychange`→hidden, `pagehide`,
  `beforeunload`, erreur, changement de session ; `track.stop()` dans un `finally` ;
  `recorder`/`stream` remis à `null`.
- [ ] Indicateur permanent « Micro actif » dans l'en-tête + bouton « Arrêter »
  visible tant que le flux existe.
- [ ] « Écouter » = synthèse vocale (haut-parleur) ; « Dicter » = micro. Deux
  libellés, deux icônes, jamais confondus ; choix du périphérique
  (`enumerateDevices`) mémorisé localement.
- [ ] Erreurs lisibles : Voxtral 429 → « service vocal saturé, réessaie dans N s »
  (+ une reprise unique) ; faster-whisper absent → bouton « Installer la dictée
  locale » (commande exacte affichée, rien installé sans clic) ; plus de
  `VoxtralError:` brut.

Preuve exigée : CDP avec faux micro (`--use-fake-device-for-media-stream`) — après
« Arrêter », 0 piste live ; après F5 pendant l'enregistrement, 0 piste live ; au
bout de 120 s, arrêt effectif.

### 3. Fenêtres amovibles sans casser la page

Constat : seul `#providers-panel` peut flotter ; le commentaire du code dit que la
colonne de chat n'est pas détachable. Déplacer des onglets casse la grille.

- [ ] Petit **moteur de docking**, pas du CSS en plus : registre de panneaux
  (barre latérale, panneau de droite, chaque sous-onglet détachable) ; le **chat
  reste dans la grille** (il se redimensionne, il ne flotte pas, il n'est jamais
  détruit).
- [ ] Panneau détaché = fenêtre flottante : z-order, déplacement,
  redimensionnement (poignées), bornes dans la fenêtre, repli, redocking (bouton +
  glisser vers un bord), équivalents clavier (flèches pour déplacer, Échap pour
  redocker).
- [ ] À chaque redimensionnement de la fenêtre, tout panneau revient dans la zone
  visible.
- [ ] Disposition **mémorisée et versionnée** + bouton « Réinitialiser la
  disposition » toujours accessible. Ne pas toucher aux maths du splitter
  (`layoutPrefs`).

Preuve exigée : détacher chaque panneau, redimensionner 1280 → 1024 → 1920,
recharger : le chat occupe l'espace libre, aucun débordement, « Réinitialiser »
rétablit l'état d'origine.

### 4. Le « régisseur » invisible

Constat : quand le chat se fige (modèle local saturé), seule F5 remet d'aplomb ;
aucun chien de garde côté interface.

- [ ] Chien de garde de tour : aucun jeton depuis 20 s → état « semble bloqué » ;
  à 60 s → **rafraîchissement doux** de la vue (relecture de la session, sans
  perdre la saisie ni l'historique) + bandeau « Vue rafraîchie automatiquement ».
  Jamais de reload sauvage ; jamais d'annulation d'un tour utile sans le dire. F5
  reste, et la touche est citée dans le bandeau.
- [ ] Module unique `uh/steward.py` : liste des automatismes (rafraîchir la vue,
  relancer UHB/Ollama s'ils sont à nous, rêve, mémoire, auto-réparation), chacun
  avec condition, action, journal et interrupteur dans l'interface. Aucune action
  destructive, aucun outil d'exécution sans l'approbation par appel déjà en place.
- [ ] Chaque action automatique est **signalée à l'écran** (une ligne), jamais
  silencieuse.

Preuve exigée : jeton coupé → à 20 s l'état, à 60 s le rafraîchissement, saisie
conservée ; tour sain → rien ne se déclenche.

### 5. Choisir le meilleur outil selon l'IA et la machine (rendu d'images)

Constat : sur « dessine un mouton », OpenRouter (cloud) comme Ollama local
finissent sur `execute_code` + matplotlib (`uh/intent.py` route
chart/plot/figure/python vers ce chemin ; aucun outil d'image générative dans les
toolsets). Le modèle a répondu « basculez manuellement le cockpit sur dev » —
l'utilisateur ne doit jamais avoir à le faire.

- [ ] **Registre de capacités** (étendre `uh/router/catalog.toml`) : par
  modèle/fournisseur, modalités de sortie (image, audio, video) **vérifiées à
  l'exécution**, pas déclarées de mémoire.
- [ ] **Échelle pour une demande de dessin** : (1) génération native du
  fournisseur si elle existe ; (2) pipeline local de diffusion (ComfyUI / SD en
  HTTP loopback, avec LoRA) si détecté ; (3) `execute_code` matplotlib en dernier
  recours, **étiqueté** « schéma vectoriel, pas photoréaliste ».
- [ ] Intention : « schéma / courbe / graphique » → (3) ; « photoréaliste /
  illustration / dessine un <sujet> » → (1) ou (2) d'abord. Le choix est affiché
  (badge « pourquoi cet outil ») avec l'alternative.
- [ ] **Matériel** : `uh/hardware.py` ne renvoie qu'un nom de GPU ; ajouter
  VRAM/RAM chiffrées (`nvidia-smi --query-gpu=memory.total`, multi-GPU sommés) et
  des paliers jusqu'à 240 Go VRAM / 532 Go RAM (72B Q4 inclus), **sans plafond
  codé en dur** ; petite machine → alternatives légères.
- [ ] L'exposition des outils dépend de la **capacité du modèle sélectionné**, pas
  d'une liste unique.
- [ ] Bouton « **Passer en Atelier** » dans la bulle (pas une consigne écrite dans
  la réponse) ; l'approbation par appel reste obligatoire.

Preuve exigée : même demande « dessine un mouton photoréaliste » avec trois
configurations (OpenRouter, Ollama petit, Ollama + diffusion) montrant l'outil
choisi et la raison ; aucune capacité annoncée non vérifiée.

### 6. Voix, webcam, vidéo — par phases, chacune livrable seule

- [ ] **Phase A** (après le point 2) : conversation vocale — Dicter
  (push-to-talk) → transcription → réponse → lecture automatique optionnelle ;
  casque choisi dans la liste des périphériques.
- [ ] **Phase B** : webcam — `getUserMedia({video})` dans un panneau « Caméra »,
  aperçu local, « Capturer » = image jointe via le circuit des pièces jointes
  existant (P1-14) ; consentement par session, voyant « Caméra active », arrêt
  garanti comme le micro, rien écrit sur disque sans clic.
- [ ] **Phase C** : transformer l'image capturée (dessin, filtre, img2img) via le
  planificateur du point 5.
- [ ] **Phase D** : flux vidéo et chat vidéo IA — **spécification seulement** dans
  cette feuille de route (latence, VRAM, consentement), non implémenté ici.

Preuve exigée par phase : capture + mesure (tracks vivantes après arrêt, image
réellement jointe, aucune écriture disque sans clic).

### 7. Moteur vocal choisi selon la clé API **et** la machine

Constat : avec une IA locale (qwen3.5:9b), la dictée tente Voxtral (cloud) et
échoue en HTTP 429 alors qu'aucune clé n'a été saisie pour cet usage.

- [ ] Fonction **pure** `choose_voice_engines(profile, keys, versions)` dans
  `uh/audio/`, testable : Voxtral (cloud) **seulement** si une clé Voxtral/Mistral
  est saisie **et** valide, et si l'utilisateur n'a pas choisi « local seulement ».
  Jamais de requête réseau vocale sans clé, jamais en secret.
- [ ] Chat en IA locale ⇒ dictée et synthèse **locales**, par palier mesuré :
  petite machine / CPU → STT léger (faster-whisper tiny/base) + TTS système
  (SAPI) ; moyenne (≥ 8 Go VRAM libres après le modèle de chat) → Whisper
  small/medium GPU + voix neuronale légère ; grosse (jusqu'à 240 Go VRAM) →
  meilleurs moteurs locaux installés, voix clonable (LoRA/XTTS) si présents.
  Aucun plafond codé en dur ; la VRAM du modèle de chat est déduite **avant** le
  choix.
- [ ] STT et TTS choisis séparément ; le panneau Voix affiche le moteur actif,
  **pourquoi** (« local : aucune clé » / « Voxtral : clé saisie ») et
  l'alternative. Bouton « Tester la voix » par moteur (micro → texte, texte → son).
- [ ] Bouton « **Vérifier mon installation** » : machine (OS, CPU, RAM, GPU, VRAM,
  disque) et versions (Python, UH, UHB, Ollama + modèle chargé, faster-whisper /
  TTS / ComfyUI, navigateur, matplotlib/numpy de l'atelier). Verdict **OK / à
  mettre à jour / manquant** + commande exacte affichée, **jamais exécutée sans
  clic**. Matrice des compatibilités dans un fichier de données, pas dans le code.
- [ ] Réutilisé par le planificateur de rendu (point 5). Une capacité non vérifiée
  s'affiche « non vérifiée ».

Preuve exigée : sans clé + IA locale → aucun appel Voxtral (assert réseau) ; clé
valide → Voxtral proposé ; petite machine simulée → palier léger ; VRAM large
simulée → palier haut.

### 8. UH s'améliore et se répare — jamais tout seul

Objectif : avec une API assez puissante, UH peut améliorer son UX, s'auto-réparer
et créer des modules d'interface — **sans jamais s'appliquer un changement
lui-même**. Chaîne obligatoire :

- [ ] **Diagnostic** : le régisseur (point 4) collecte des signaux réels (erreurs
  console, tours bloqués, échecs e2e, retours « pas utile », journaux) dans un
  « carnet d'améliorations ».
- [ ] **Proposition** : le modèle propose un correctif ou un module sous forme de
  **patch (diff)** + justification + test. Il n'écrit pas dans le dépôt actif.
- [ ] **Essai isolé** : patch appliqué dans une copie jetable (worktree/branche
  locale), tests + ruff + mypy + preuve navigateur lancés automatiquement ; la
  copie active de l'utilisateur n'est pas touchée.
- [ ] **Approbation humaine** : diff lisible, résultat des tests, capture
  avant/après, puis « Appliquer » ou « Rejeter » ; annulation en un clic.
- [ ] **Jamais** : push, `--no-verify`, modification de l'authentification, des
  clés, de `~/.gitconfig`, de la politique de sécurité (`mode_gate`, confinement,
  garde Origin/CSRF), ni **de ce mécanisme lui-même** sans approbation explicite
  et séparée.
- [ ] **Modules UI** : un module = dossier déclaratif (manifeste : nom, panneau,
  permissions demandées, version, auteur « généré »), chargé par le moteur de
  docking (point 3) ; permissions (micro, caméra, réseau, fichiers) affichées
  avant activation ; désactivable et supprimable depuis « Extensions ». Premier
  module visé : **Voix** (points 2, 6, 7).
- [ ] **Traçabilité** : chaque amélioration appliquée est journalisée (qui l'a
  proposée, quel modèle, quel diff, quels tests) ; une API faible/locale peut
  diagnostiquer mais ne propose pas de patch si sa capacité vérifiée est
  insuffisante (message clair).

Périmètre de **ce lot** : poser le cadre (carnet, format de patch, essai isolé,
écran d'approbation, manifeste de module) et **un** cas réel de bout en bout sur un
défaut CSS mineur. Le reste est inscrit ci-dessous, non implémenté.

### Reste ouvert après ce lot

- Auto-amélioration complète (P6) : seuls le cadre et un cas CSS sont livrés ici.
- Phases C et D de la voix/webcam (transformation d'image, flux vidéo) : à
  spécifier puis implémenter séparément.
- `window.confirm` / `window.prompt` restants (skill, run, tâche, renommages) :
  conversion au composant modal, reportée du lot 1.
- `POST /services/ensure` côté UHB : toujours absent (dépôt UHB, hors de ce lot).

## P5-UI lot 3 — retours du 24/11 (main `90a5763`, v1.9.2)

État, preuves et pièges d'environnement : `docs/HANDOFF_LOT_E.md`.

### Point de situation (vérifié le 24/11 sur `main`, `90a5763`)

- **Liens** : `uh/web/static/markdown.js` ne rend cliquable que `[texte](url)`
  (:61-67) et les noms d'onglet (:18-29). `linkTabs` (:31-49) protège les URL
  nues par des jetons puis les restaure **en texte** (:46) : une URL nue — donc
  la sortie de `/web` — reste du texte.
- **Images Markdown** : aucune règle image dans `markdown.js`. Côté serveur,
  `MARKDOWN_IMAGE` (`uh/images.py:39`) n'accepte que `http(s)`, et
  `_from_markdown` (:267) récupère les octets **sans retirer la référence** :
  `![x](https://…)` affiche le texte brut **en plus** de l'image. Une cible
  relative (`![cochon](cochon.png)`) n'est reconnue par personne.
- **`/web`** : `search()` (`uh/toolsets/web_search.py:452`) renvoie
  `{title, url, snippet}` et la bulle l'affiche en texte. `/web image`
  n'a qu'un moteur, Brave Images (`image_engines()` :494) : sans clé, rien.
- **CSP** : `img-src 'self' data:` (`uh/web/app.py:71`) — aucune vignette
  externe ne peut s'afficher. La réponse est un proxy de miniatures côté
  serveur, jamais un assouplissement de la CSP.
- **SSRF** : `uh/images.py::check_url` / `_host_is_local` (:109-145) décide sur
  l'hôte **littéral**, avec un commentaire assumé (« a hostname we do not
  resolve »). Insuffisant pour un proxy qui récupère des URL venues du web.
- **Rendu** : `execute_code` + matplotlib pour tout modèle (`uh/intent.py`);
  seul `ILLUSTRATION_NOTE` (`uh/images.py:45`) est honnête. Le planificateur du
  lot 2 (point 5, lignes 2166-2195) n'existe pas.
- **Raccourci** : la capture de l'opérateur dit « paquet installé · 1.9.2 ».
  Mesuré : le `uh` du `PATH` est `Python310/Scripts/uh.exe` et charge
  `Python310/Lib/site-packages/uh` (copie du 22/11 17:10), pas le dépôt.

### G0 — CI verte avant tout (premier point, ordre de l'opérateur 24/11)

Constat : l'e2e CI du 23/11 19:52 est **rouge** — 1 failed, 96 passed, 3 skipped
(`scratch/e2e49.log`). L'échec est
`tests/e2e/test_p3_14_role.py::test_a_preset_chosen_in_the_header_survives_a_reload`
(`Page.expect_response: Timeout 30000ms exceeded`). C'est le deuxième test e2e
instable déjà noté (voir « Tests e2e instables connus », lot 2).

- [x] Trouver la **cause** réelle : condition de course, ordre des requêtes, état
  partagé entre deux tests, doublon de `GET /api/sessions/`.
- [x] Corriger à la source. **Aucune** relance automatique, aucun `sleep`, aucune
  attente allongée : ce sont des masques, pas des correctifs.
- [x] Branche `fix/e2e-p3-14-role-stable`, contre-épreuve : le test échoue sur le
  code d'avant, passe après.
- [x] 20 passages consécutifs en local, **et** sous charge (suite e2e complète en
  parallèle d'un autre processus), puis la CI.

**Livré** (branche `fix/e2e-p3-14-role-stable`, PR #61, CI verte 22/22 le 24/11).
Cause trouvée et mesurée, pas déduite :
le harnais ne lisait la sortie du serveur que jusqu'à la ligne qui porte l'URL,
puis plus personne, alors que `uh web` écrit chaque requête sur ce tuyau. Une
fois le tuyau plein, les threads du serveur se figent dans `logging.emit` et le
serveur ne répond plus à rien — trois threads bloqués, 5,8 Ko en attente,
`/healthz` en timeout, puis 0,70 s dès qu'on vide le tuyau. Correctif :
`tests/e2e/conftest.py` draine le tuyau pendant toute la vie du serveur ;
contre-épreuve `tests/e2e/test_server_output.py` (200 requêtes puis une, échoue
sur l'ancien harnais par `httpx.ReadTimeout` en 14,8 s). Mesures : 1 échec sur 6
passages sous charge avant, 20/20 après, suite complète sous charge 105 passed.
Le même rouge révélait une seconde attente écrite à date fixe dans
`tests/e2e/test_keys_dom.py` : elle attend maintenant la réponse du `DELETE` et
l'apparition de la ligne, et la CI est passée à 22/22 jobs verts.

Critère de preuve : 20/20 en local, 20/20 sous charge, CI e2e verte sur la PR de
ce point. Aucune fonctionnalité neuve avant.

### G1 — Liens cliquables partout (petit, sûr)

Constat : voir `markdown.js` ci-dessus ; la ponctuation finale d'une URL et les
URL entre parenthèses sont les deux cas qui cassent un autolink naïf.

- [ ] Autolink des `http(s)://` nues, `<a href target="_blank"
  rel="noopener noreferrer">`, jamais dans un bloc de code, un code inline ni
  une ancre existante (réutiliser le mécanisme de jetons).
- [ ] Ponctuation finale exclue (`. , ; : ! ? » "` et la parenthèse fermante
  d'une URL mise entre parenthèses).
- [ ] Échappement conservé : `&`, `"`, `<` restent des entités ; `javascript:`
  et `data:` ne sont jamais liés (liste blanche http/https/mailto actuelle).
- [ ] Test node : URL en fin de phrase, entre parenthèses, avec `&`, `"`, `<`,
  et une URL dans un bloc de code (inchangée).

Critère de preuve : la sortie de `/web` devient cliquable (CDP + capture clair
et sombre) ; contre-épreuve — le test échoue sur le `markdown.js` d'avant.

### G4 — Plus de `![x](y.png)` brut (petit, sûr)

Constat : ci-dessus. Deux cas, pas un : la référence d'un artefact déjà affiché
(`cochon.png`) et la référence distante (`https://…`) que le serveur a déjà
téléchargée mais dont le texte reste.

- [ ] Si la cible est un artefact présent dans le message (même nom de fichier),
  la syntaxe est retirée du texte.
- [ ] Sinon elle devient un **lien texte** vers l'image (`alt` = libellé),
  jamais un `<img>` externe direct : la CSP ne bouge pas.
- [ ] Jamais dans un bloc de code ; l'`alt` n'est pas perdu.

Critère de preuve : test node + CDP — une réponse avec artefact n'affiche plus
la syntaxe, une réponse sans artefact affiche un lien ; contre-épreuve sur
l'ancien fichier.

### G2 — Résultats web en cartes + galerie d'images libres de droits

Constat, révisé le 2026-12-08 après revue du code : la sortie `/web` est rendue en
cartes (`uh/web/static/cards.js`), **deux** moteurs d'images sans clé existent
(`uh/image_search.py` : Openverse et Wikimedia Commons, champs mesurés le 24/11),
la route de vignettes existe (`GET /api/media/thumb`, `uh/web/app.py`) derrière un
proxy dédié (`uh/media_proxy.py` : hôtes listés, DNS résolu puis IP épinglée,
redirections non suivies, type décidé par les magic bytes), et le récupérateur
historique `uh/images.py` garde sa règle littérale. Ce qui reste ouvert : Brave
Images, le plafond de débit anonyme, la confidentialité côté images, et les
captures réelles de galerie.

- [x] Sortie structurée (type « liens ») rendue en cartes : titre cliquable,
  domaine, extrait. — `cards.js` `webCards()`, e2e `tests/e2e/test_media_cards.py`.
- [ ] Images : moteurs **sans clé** avec licence — Openverse (CC), Wikimedia
  Commons — puis Brave Images si clé. **Mesurer chaque API avant de promettre** :
  champs rendus (miniature, licence, auteur), plafond de débit anonyme. Aucune
  affirmation sans appel réel.
  **État 2026-12-08 — partiel** : Openverse et Wikimedia livrés et mesurés
  (`uh/image_search.py`, docstring daté du 24/11, `tests/test_image_search.py`) ;
  **Brave Images absent** du code ; **plafond de débit anonyme non mesuré**.
- [x] Chaque vignette : `alt`, licence, auteur, lien vers la page source,
  domaine. « Libre de droits » seulement si l'API le dit, sinon « licence
  inconnue ». — `cards.js` `imageGallery()`, champ `Hit` à sept membres.
- [x] `GET /api/media/thumb` : jeton + garde Origin/CSRF comme les autres
  routes ; hôtes autorisés = les quatre de `ALLOWED_HOSTS`
  (`api.openverse.org`, `thumb.wikimedia.org`, `upload.wikimedia.org`,
  `i.ytimg.com`) ; JPEG/PNG/WebP/GIF
  seulement, **SVG refusé** ; ≤ 2 Mo ; délai court ; **résolution DNS puis refus
  de toute IP privée / loopback / lien-local / métadonnées cloud** ; connexion
  épinglée sur l'IP résolue ; redirections non suivies (ou revalidées à chaque
  saut) ; sans cookies ni Referer ; cache disque borné ; débit limité par
  session. La CSP ne change pas. — `app.py` (jeton, débit, cache, en-têtes),
  `uh/media_proxy.py`, 45 tests dont `169.254.169.254`, hôte hors liste, SVG,
  corps au-delà du plafond et redirection vers les métadonnées.
- [x] Écrire dans le code pourquoi la règle diffère de `_host_is_local` : le
  proxy résout et épingle, l'ancienne fonction non (son commentaire le dit). —
  `uh/media_proxy.py` (docstring) et `uh/images.py` `_host_is_local`.
- [ ] Confidentialité documentée : les sites distants voient l'IP du serveur UH,
  pas le navigateur.
  **État 2026-12-08 — partiel** : la phrase existe pour l'aperçu de liens
  (`uh/link_preview.py`, exposée par les routes de réglages) ; **rien pour la
  recherche d'images**, et rien dans `docs/`.
- [ ] Relecture sécurité **avant** d'écrire la route (surface réseau neuve).
  **État 2026-12-08 — non vérifiable** : aucun artefact dans le dépôt ne
  l'atteste ni ne l'infirme. Ne pas en conclure qu'elle n'a pas eu lieu.

Tests SSRF refusés : `127.0.0.1`, `169.254.169.254`, un nom qui résout vers une
IP privée, une redirection vers une IP privée, un SVG, une image > 2 Mo, un hôte
hors liste — **tous verts** (`tests/test_media_proxy.py`,
`tests/test_media_route.py`). Critère de preuve global **non satisfait** : il
demande en plus une galerie réelle avec licence et auteur affichés, en captures
clair et sombre ; ces captures n'existent pas (blocage T5 : aucune capacité de
génération ou de lecture d'image disponible).

### G3 — Cartes vidéo YouTube

Constat : zéro occurrence de `youtube`, `oembed`, `ytimg` dans `uh/` (24/11).

- [ ] Pour une URL YouTube : oEmbed (**sans clé**) → titre, chaîne, miniature ;
  carte avec miniature via le proxy, titre cliquable.
- [ ] Durée et description **seulement si disponibles** : la description
  complète demande l'API YouTube Data avec clé ; sans clé, la carte le dit.
- [ ] Clic = nouvel onglet YouTube ; **aucun iframe** (`default-src 'none'`
  inchangé).
- [ ] Mesurer l'oEmbed réel avant de promettre quoi que ce soit.

Critère de preuve : une URL YouTube donne une carte avec titre, chaîne et
miniature ; les champs impossibles s'affichent « non disponible » ; aucune
requête d'iframe dans la console réseau.

### G5 — Dessiner avec la vraie capacité du modèle (lot 2, point 5)

Constat : un modèle cloud puissant et un petit modèle local reçoivent le même
chemin (`execute_code` + matplotlib).

- [ ] Échelle choisie par capacité **vérifiée** et affichée (« pourquoi cet
  outil ») : (1) génération par un fournisseur d'images configuré ; (2) diffusion
  locale (ComfyUI/SD, LoRA) si détectée et si la VRAM le permet ; (3) SVG riche
  écrit par un modèle cloud capable ; (4) matplotlib en dernier recours.
- [ ] Le SVG est servi **comme image** : jamais dans le DOM, jamais de
  `<script>`, `Content-Type: image/svg+xml`, en-tête
  `Content-Security-Policy: sandbox`, assainisseur à liste blanche.
- [ ] Honnêteté : un SVG n'est pas une photo ; légende « illustration SVG,
  modèle X ». « réaliste / photoréaliste » sans fournisseur d'images → réponse
  claire « je ne peux pas produire une photo ici », puis ce qui est possible et
  comment configurer un fournisseur.
- [ ] Le prompt système d'Atelier dépend de la capacité du modèle, pas d'une
  liste unique.

Critère de preuve : même demande « dessine un cochon réaliste » avec un modèle
local et un modèle cloud → outils différents, raison affichée, légende honnête
(captures des deux).

### G6 — Le raccourci lance l'ancien paquet 1.9.2 (urgent pour l'opérateur)

Constat mesuré le 24/11 :

- le `uh` du `PATH` est `%LOCALAPPDATA%/Programs/Python/Python310/Scripts/uh.exe`,
  `uh --version` → `1.9.2`, et les modules viennent de
  `Python310/Lib/site-packages/uh` (copie réelle du 22/11 17:10) ; le dépôt, lui,
  est importé en éditable depuis `.venv` ;
- `uh/shortcut.py:174` fait `Get-Command uh`, puis `& $uh.Source web --app`
  (:195) : le lanceur ne fixe ni interpréteur ni dépôt ;
- le `.lnk` passe `-WindowStyle Hidden` (:404-406) ; le filtre d'arrêt cherche
  `-m uh.cli web` (:184) alors que 8 processus résiduels tournent en `-m uh web`
  (18/11 → 22/11) : aucun n'est arrêté ;
- `tests/test_shortcut.py:273-279` n'asserte que la chaîne du filtre CIM : aucun
  test ne lie le lancement à un interpréteur ;
- c'était déjà écrit (lignes 126-128 : « the shortcut currently runs whatever
  `uh` is on PATH », `--from-checkout` proposé) et jamais fait.

- [ ] (a) Note de version (1.9.3 **ou** 1.10.0 : l'opérateur choisit) listant
  tout ce qui est fusionné depuis v1.9.2.
- [ ] (b) Procédure exacte **et réversible** pour que le raccourci lance le
  dépôt (venv explicite) ou la nouvelle version, pied de page affichant
  l'origine ; retour arrière en une commande.
- [ ] (c) Un test qui échoue si le lanceur n'utilise pas l'interpréteur annoncé
  (chemin absolu interpolé, consigné dans `uh-web.log`), avec contre-épreuve :
  le test est rouge sur le lanceur actuel.
- [ ] Rien de publié, rien de modifié sur la machine de l'opérateur : il publie
  et installe lui-même.

Critère de preuve : `--dry-run` qui montre le chemin absolu de l'interpréteur et
la racine visée ; test rouge avant / vert après ; `uh-web.log` nomme
l'interpréteur et le dépôt ou le paquet servi.

### G7 — Éléments cités par une autre IA : vérifiés, pas recopiés

| Affirmation | Verdict (24/11) | Preuve |
|---|---|---|
| « parité de fallback des sessions web » | **Introuvable** ; ne rien inscrire sans définition de l'opérateur | zéro occurrence de « parité » dans ce fichier ; les seules entrées sont `docs/JALON7.md:127` (commandes console/CLI) et `docs/SLASH_COMMANDS.md:63` (console/CLI/web sur `providers_admin`) — aucun rapport avec un fallback de sessions web |
| « masquage de la console du raccourci Windows » à faire | **Déjà livré**, rien à planifier | `uh/shortcut.py:404-406` (`-WindowStyle Hidden`), `tests/test_shortcut.py:157`, lignes 70 et 91 de ce fichier |
| fichier `uh/tools/web_search.py` | Faux | le fichier est `uh/toolsets/web_search.py` ; `uh/tools/` n'existe pas |
| outil `run_command` | Faux pour le chat | `run_command` existe comme fonction des tâches planifiées (`uh/schedule.py:158`) ; l'outil de l'agent est `execute_code` |

### G8 — Aperçus de liens : icône du site, titre, description, image d'article

**Statut : FUSIONNÉ (#72).** Aperçus de liens servis par `/api/link/preview`.

Ajout de l'opérateur, 24/11. C'est la partie la plus risquée du lot : le
harness irait chercher des pages au hasard sur le web.

Constat : aucun aperçu de lien dans le code (zéro occurrence de `og:`,
`robots.txt`, `preview`, `unfurl`) ; les seules routes d'icônes sont celles de
l'application elle-même (`/favicon.ico` → 204, `uh/web/app.py:665-673`).
**Dépend de G2** : `/api/media/thumb` doit exister avant, sinon l'icône et
l'image d'aperçu n'ont pas de chemin.

**Livré au 24/11 (branche `feat/g8-link-previews`)** — `uh/link_preview.py` et
`tests/test_link_preview.py`, 47 tests verts, 2 sauts réseau marqués `network` :

- adresses : nom résolu, refus dès qu'**une** réponse n'est pas publique —
  neuf formes pièges couvertes (`::ffff:127.0.0.1`, `::ffff:169.254.169.254`,
  `0.0.0.0`, `100.64.0.0/10`, `fc00::/7`, `fe80::/10`, multicast, `::`) ;
  connexion sur l'IP épinglée, nom conservé en `Host` et en SNI ;
- TLS **exercé** : certificat local pour `example.com` accepté, certificat pour
  un autre nom refusé ; garde-fou de source interdisant `verify=False`,
  `CERT_NONE`, `check_hostname = False` ; passage réseau réel
  (`UH_NETWORK_TESTS=1`) sur `example.com`, épinglé, vert ;
- redirections : suivies **revalidées** (schéma, port, résolution, adresse
  publique à chaque saut), bornées à 3, `https → http` refusé, et
  **`robots.txt` relu chez l'hôte de chaque saut** (test : `a.example` redirige
  vers `b.example`, dont le robots interdit → refus, page jamais demandée) ;
- taille : 512 Ko **après décompression** (`iter_bytes`, pas `iter_raw`) ;
- `robots.txt` selon la RFC 9309 §2.3.1.4 (vérifiée) : 4xx autorise, **5xx et
  injoignable interdisent**, autre statut refuse ;
- délai total de 15 s pour l'aperçu entier, vérifié à chaque morceau ;
- extraction bornée : `title`, `og:title`, `og:description`, `og:image`,
  `link rel=icon` ; le corps ne sort jamais du module.

**Divergence assumée entre les deux gardes, et pourquoi** : `media_proxy` **refuse
toute redirection** et n'accepte que quatre hôtes mesurés ; `link_preview` **suit
les redirections** en les revalidant, sur des sites arbitraires. La raison est la
nature de la demande : une vignette est une adresse qu'on a déjà décidée (le
catalogue d'Openverse, Commons, YouTube), donc un 302 y est un signal douteux ;
un aperçu part d'une adresse quelconque, où `http → https` et `www` sont le cas
courant, et refuser tout saut rendrait la fonction inutilisable. Ce qui ne
change pas : mêmes règles d'adresse, même épinglage, même plafond.

**Décision du 24/11 sur l'image d'aperçu (phase 4)** : `/api/media/thumb` n'a que
quatre hôtes, donc l'`og:image` d'un article y serait refusée. Route dédiée
`GET /api/link/image` réutilisant la récupération gardée de `link_preview`
(adresses publiques, IP épinglée, redirections revalidées, sans cookies),
**JPEG/PNG/WebP/GIF reconnus par les octets**, SVG refusé, 2 Mo, cache borné,
jeton + garde d'origine + budget par session. `media_proxy` n'est **pas** modifié.

**Interrupteur « Aperçus de liens »** : désactivé par défaut ; à la première
activation, la phrase affichée est « UH contactera ces sites depuis votre machine ;
ils verront votre adresse IP. »

- [ ] Aperçu **automatique** seulement pour (a) les URL renvoyées par l'outil de
  recherche UH, (b) les URL collées par l'opérateur. Une URL écrite librement par
  le modèle n'obtient qu'un bouton « Aperçu » : **aucune requête sans clic**.
  Une page peut dicter « affiche cette adresse » avec des données dans l'URL —
  l'aperçu automatique serait alors un canal d'exfiltration.
- [ ] La **provenance voyage avec le message** (résultat d'outil / saisie de
  l'opérateur / texte du modèle). Aujourd'hui rien ne la porte : `markdown.js` ne
  voit qu'une URL. C'est une brique à ajouter **avant** l'aperçu, pas après.
- [ ] Mêmes protections que le proxy de vignettes de G2 : résolution DNS puis
  refus des IP privées / loopback / lien-local / métadonnées, connexion épinglée
  sur l'IP résolue, redirections revalidées, ports **80 et 443** seulement,
  HTML ≤ 512 Ko, délai court, sans cookies ni Referer, User-Agent identifiable,
  `robots.txt` **respecté**, aucun JavaScript exécuté, débit limité par session,
  cache borné.
- [ ] Interrupteur « Aperçus de liens » dans le panneau Outils : état affiché,
  désactivable.
- [ ] Extraction **limitée** : `<title>`, `og:title`, `og:description`,
  `og:image`, `<link rel="icon">`. Jamais le corps de la page. Tout est affiché
  en texte (`textContent`), **jamais** en HTML.
- [ ] Icône et image passent par `/api/media/thumb` : JPEG/PNG/WebP/GIF
  seulement, SVG refusé, ≤ 2 Mo.
- [ ] Aucune promesse de licence : « aperçu » + lien vers la source ; « libre de
  droits » seulement si une API de licence (Openverse / Wikimedia) le dit.

Tests : les cas SSRF de G2 (`127.0.0.1`, `169.254.169.254`, nom qui résout vers
une IP privée, redirection vers une IP privée, SVG, image > 2 Mo, hôte hors
liste), l'injection (titre avec `<script>`, `og:image` vers `127.0.0.1`,
redirection vers une IP privée, page de 50 Mo, `robots.txt` qui interdit), et
l'injection de prompt (URL écrite par le modèle → **zéro requête** sans clic).

Critère de preuve : un résultat de `/web` affiche une carte avec icône, domaine,
titre, description et image ; une URL écrite par le modèle affiche le bouton et
ne déclenche aucune requête réseau tant qu'on n'a pas cliqué (assert réseau +
CDP) ; captures clair et sombre ; contre-épreuve par test.

### G9 — « Lire cette page » pour le modèle : spécification seulement

Ajout de l'opérateur, 24/11. **Ne pas coder** : la décision lui revient.

Le contenu d'une page peut contenir des consignes cachées et détourner le
modèle ; c'est plus dangereux qu'un aperçu, qui ne lit que des métadonnées.

Risques à écrire et à instruire : injection de prompt par le contenu de la page,
exfiltration (le modèle lit une page qui lui dit quoi appeler ensuite), coût en
jetons, droits d'auteur.

Options à trancher :

1. Outil **désactivé par défaut**, approbation **par appel** comme
   `execute_code` ;
2. Texte extrait balisé « contenu non fiable », jamais exécuté comme consigne ;
3. Taille et nombre de jetons **bornés** ;
4. Liste de **domaines autorisés**.

Critère de preuve (quand ce sera décidé) : aucune lecture sans approbation,
balisage présent dans le message d'outil, bornes mesurées, refus des domaines
hors liste.

### G10 — Sortie d'image fiable : compression automatique, côté UH

**Statut : FUSIONNÉ (#74).** Constat de l'opérateur, 25/11, captures à l'appui.

Une réponse a produit `chat.png` (3,35 Mo, 2000 × 2400). Au-delà de la limite
d'affichage (1,5 Mo) l'image n'est **pas** injectée dans la conversation : seul
un chemin dans le dossier du run s'affiche, et le modèle a dû deviner la cause,
réexporter lui-même, puis l'expliquer longuement.

À faire :

- Un outil qui produit une image au-dessus de la limite (execute_code, atelier,
  génération) déclenche **dans UH** un aperçu d'affichage sous la limite
  (réduction de dimension puis ré-encodage ; Pillow s'il est déjà là, sinon
  dégradation propre et annoncée). L'original reste intact.
- Boutons « Ouvrir » et « Télécharger » sur l'original ; une ligne discrète dit
  « Aperçu réduit (3,35 Mo → 1,2 Mo). Original conservé. »
- L'original est exposé dans `UH_OUTPUTS` sur le Bureau, et c'est **UH** qui
  affiche ce chemin, pas le modèle.
- Les consignes du modèle ne mentionnent plus cette limite : il n'a plus à la
  gérer.

Bornes : taille d'entrée maximale, délai, type décidé **par les octets**
(PNG/JPEG/WebP, SVG refusé), aucune lecture hors du dossier du run.

Contre-épreuves : image de 3,4 Mo → affichée sous 1,5 Mo **et** original intact ;
image trop grande → refus propre, message en français ; type inattendu → refusé.

Constat associé : « Le run précédent n'a pas survécu au processus ». Mesurer la
cause (processus `execute_code` tué, délai, mémoire) et faire dire à UH la vérité
au lieu de laisser le modèle l'inventer ; relance unique et visible.

### G11 — `/web` doit donner de vraies photos

**Statut : CLOS SOUS RÉSERVE** (branche `feat/g11-image-search`, PR #78). La
galerie, les licences, les auteurs et l'intention de photo sont livrés et testés ;
quatre preuves manquent encore pour un clos définitif :

1. sources officielles d'Openverse et de Wikimedia Commons (clé requise, quota,
   conditions d'usage et d'attribution, champs licence/auteur) — tout ce qui n'est
   pas sourcé reste **« à vérifier »** ;
2. contre-épreuves sur les URL d'image **écrites par le modèle** : aucune requête
   réseau sans clic ;
3. licence absente : image non affichée ou marquée « licence inconnue » (test chiffré) ;
4. bornes de sécurité de `/api/media/thumb` (anti-SSRF, IP épinglée, redirections,
   ports, taille, type par octets, SVG, cookies/Referer, délai, CSP), comparées une
   par une à celles de `/api/link/image`.

Constat de
l'opérateur, 25/11 : `/web donne moi la photo d'un chat` ne renvoyait que des
liens de moteurs (Shutterstock, Unsplash, Pexels, Pixabay, Google Images).

Livré et mesuré :

- `/web image <sujet>` interroge **Openverse puis Wikimedia Commons sans clé**
  (Brave si une clé existe) et rend une galerie : vignette, **licence**, **auteur**
  et page source. Mesure du 26/11 sur `v1.5.2` (captures opérateur) : huit
  vignettes pour « chat », licences `by-nc 2.0` / `by-sa 4.0`, auteurs affichés —
  aucune clé, aucun refus.
- Les vignettes passent par **`/api/media/thumb`** (proxy de G2 : liste blanche
  d'hôtes, plafond 2 Mo, type décidé par les octets, CSP `img-src 'self' data:`),
  **pas** par `/api/link/image`, qui sert l'`og:image` d'un article. C'est ce que
  les captures montrent : `api.openverse.org`, `thumb.wikimedia.org`.
- La détection d'intention couvre les tournures naturelles **en tête**
  (« je voudrais la photo d'un chat », « donne-moi une photo de chat ») **et le
  mot d'image en fin de requête** (« chat images », « chat photo ») → sujet
  nettoyé (`chat`) ; « actualités python » et « quelle heure est-il » restent des
  recherches web ; une demande de **fabrication** (« dessine… ») n'est jamais
  détournée vers la photothèque — c'est G13.
- `web_image_search` est enfin **offerte au modèle** : l'outil existait mais
  n'était publié dans aucune description, donc le chat normal ne pouvait pas
  l'appeler. Sa description l'oppose explicitement à `execute_code` (la photo se
  cherche, le dessin se code), et le prompt système nomme l'outil.
- Sans clé, `web_image_search` ne refuse plus : il interroge les mêmes sources
  libres et rend licence et auteur, comme `/web image`.

*Non vérifié à ce jour : quotas et conditions d'usage écrites dans la
documentation officielle d'Openverse et de Wikimedia Commons — les appels sont
mesurés (200 sans clé), pas les contrats.*

Reste ouvert, hors de ce clos : le résultat d'un `web_image_search` pendant un
**tour de chat** s'affiche aujourd'hui dans une carte texte d'outil, pas en
galerie (la galerie est celle de la commande `/web`). Le branchement de la carte
image dans le tour appartient à G13/G16, il n'est pas codé.

Contre-épreuves livrées : `tests/test_web_intent_images.py` (tournures en tête,
mot en fin, garde de génération, prompt), `tests/test_web_search_toolset.py`
(outil publié, sources sans clé), `tests/test_web_search_engines.py` (aucune
recherche texte à la place des images).

### G12 — La synthèse vocale (« Écouter ») doit aboutir

**Statut : OUVERT.** Constat de l'opérateur, 25/11 : le bouton lance un
processus trop lourd qui n'aboutit pas.

À faire, dans cet ordre :

- **Mesurer d'abord**, sans rien supposer : moteur lancé (nom, version),
  processus, mémoire, durée, code de sortie, taille du texte, moment exact de
  l'échec (chargement, découpage, lecture). Chiffres au rapport.
- Chemin rapide **par défaut** : synthèse intégrée au navigateur (Web Speech
  API), zéro installation, zéro processus lourd, voix française proposée. Un
  moteur local lourd seulement si la machine le permet (`choose_voice_engines`,
  VRAM libre, bench) **et** après accord de l'utilisateur.
- Texte long : découpage en phrases, lecture progressive, bouton Arrêter, délai
  maximal, message clair en français, jamais de processus orphelin (nettoyage
  au timeout et à la fermeture).
- Voxtral reste réservé à une clé valide ; jamais choisi pour une IA locale.

Contre-épreuves : texte long → interface non bloquée ; échec du moteur lourd →
bascule automatique sur le navigateur avec une ligne d'info ; processus tué au
timeout (prouvé).

### G13 — Les outils doivent aboutir à la demande expresse (routeur de capacités)

**Statut : OUVERT.** Constat de l'opérateur, 25/11.

Une demande de dessin/photo a fini en code numpy/matplotlib (« illustration
vectorielle procédurale, pas une photo »), suivi d'un long exposé sur les
modèles de diffusion absents. La demande était une image réaliste.

À faire (la politique vit dans UHB, UH appelle et affiche) :

- Un registre de capacités « génération d'image », chaque moyen portant sa
  disponibilité **réelle** sur cette machine (jamais supposée), sa vitesse, son
  réalisme, son coût, sa licence et son installation éventuelle.
- Moyens à étudier **et à vérifier dans leur documentation avant de les
  inscrire** : Cloudflare Workers AI (la carte de fournisseur existe déjà dans
  UH ; vérifier la présence de `flux-1-schnell` au catalogue, le quota gratuit et
  les conditions — *non vérifié à ce jour*), un fournisseur d'API payant déjà
  configuré, un modèle local (Flux schnell ou SDXL via ComfyUI /
  stable-diffusion.cpp ; sur une RTX 3070 Ti de 8 Go, vérifier la variante
  quantifiée et la VRAM réelle).
- **Règle d'aboutissement** : une demande explicite (« une vraie photo », « un
  chat réaliste ») ne peut pas se terminer par une illustration de repli
  présentée comme le résultat, sauf acceptation de l'utilisateur. Le chat
  propose 2 ou 3 moyens classés par vitesse et réalisme, chacun avec coût, durée
  estimée, installation éventuelle, et un bouton par option.
- Installation jamais silencieuse : proposition explicite (taille du
  téléchargement, licence, VRAM requise comparée à la VRAM libre **mesurée**,
  durée estimée), accord de l'utilisateur, somme de contrôle vérifiée, `pip`
  uniquement via `<sys.executable> -m pip install`, désinstallation documentée.
  Rien n'est installé avant le clic.
- Un fournisseur d'API payant n'utilise pas l'outil local à sa place, et
  inversement : chaque IA emploie son meilleur outil. La règle de choix est
  écrite.

Contre-épreuves : « photo réaliste » sans moyen disponible → proposition
d'options, aucun repli silencieux ; avec un moyen disponible → utilisé ; une
installation proposée n'est jamais lancée sans accord (test qui compte les
lancements).

### G14 — Sobriété des réponses

**Statut : OUVERT.** Constat de l'opérateur, 25/11 : un long pavé technique
(silhouettes, 45 000 mèches, licences) pour une demande qui voulait une image.

À faire (politique dans UHB, affichage dans UH) :

- **Résultat d'abord** : une demande qui produit un fichier ou une image reçoit
  le résultat et **au plus deux lignes** (ce qui a été fait, où est l'original).
  Pas de description du procédé, des licences ni de la méthode sauf demande ou
  obstacle réel.
- En cas d'obstacle : une phrase de cause + les options (G13), pas un exposé.
- Les détails techniques vivent dans un volet « Détails » replié, jamais dans le
  corps de la réponse.
- Réglage de verbosité (court par défaut) dans la configuration.

Contre-épreuves : un jeu de demandes types (image, fichier, recherche) dont la
réponse ne dépasse pas le plafond de lignes ; le volet « Détails » contient le
procédé.

### G15 — Tableaux Markdown cassés

**Statut : FUSIONNÉ (#73).** Constat de l'opérateur, 25/11 : un tableau s'affiche en
texte brut (`| | |---|---| | Fichier | chat.png | …`) sur une seule ligne.

À faire : vérifier dans `uh/web/static/markdown.js` si les tableaux sont
supportés ; sinon les ajouter (lignes séparées, en-tête, alignement ; contenu en
`textContent`, jamais `innerHTML`). Si le tableau arrive **sans retours à la
ligne**, ne pas le deviner : le rendre lisible en texte et signaler le cas au
pied de la correction.

Contre-épreuve : un test qui échoue sur le texte brut actuel.

### G16 — Moins de rigidité, plus d'intention : le chat apprend de ses ratés

**Statut : OUVERT.** Retour d'usage réel de l'opérateur, 26/11, sur `v1.5.2`.

Avancement (26/11, branche `feat/g16-p1-intent-router`, non poussée) : P1 (le
routeur rétrécit pour de vrai, refus typé `not_offered`, porte « avec tous les
outils »), P1b (socle lecture seule pour une demande non reconnue, familles par
verbe et par objet, horloge fixée au démarrage, avis de génération) et P1c (une
relance hérite de l'offre du tour précédent) sont faits et mesurés sur trois jeux
gelés. Reste : P1d éventuel, puis la boucle UH ↔ UHB ↔ `uh dream`.

Constat mesuré (captures du 26/11) :

- `/web image chat` rend la galerie ; `/web chat images` ne rend que des liens
  cliquables. Même demande, deux routes : c'est la **formulation** qui décidait,
  pas le sens. (Corrigé pour `/web` dans G11 ; la leçon reste pour les outils.)
- « dessine un chat photo réaliste » a lancé `execute_code` (matplotlib), puis un
  exposé sur les modèles de diffusion absents, puis le tour s'est arrêté sur
  « Le modèle n'a rien renvoyé » et un `HTTP 500` (`turn taken back without a
  single request`). L'intention — une photo — n'a jamais été atteinte.
- La même demande produit parfois une image correcte (illustration) et parfois un
  arrêt : c'est la **lourdeur du routage d'outils** qui coûte le tour entier, pas
  la capacité du modèle.

À faire :

- **Le sens d'abord, les outils ensuite** : une demande simple se règle en un
  tour d'outil, jamais deux outils lourds pour une photo. Toute formulation
  naturelle (mot en tête, mot en fin, phrase complète, FR ou EN) donne la même
  route, et chaque commande ou outil livré arrive avec son jeu de tournures en
  test (G11 en est le modèle : tête, fin, garde de génération).
- **Un tour qui revient vide n'est pas une réponse** : sans requête ou sans
  contenu, UH le dit en une phrase, garde la demande en attente et propose une
  relance avec l'outil qui convient. Mesure attendue : nombre de tours perdus
  par session, journalisé, avant et après.
- **Auto-correction à l'usage** : les frictions observées (route manquée, outil
  lourd, tour perdu, arrêt du modèle) sont consignées dans la mémoire du dépôt
  (jamais `~/.uh`), et le second cerveau (UHB) les remonte comme règles de
  routage candidates. La veille (`uh dream`) propose ; elle n'applique jamais
  seule — une règle apprise se relit avant d'entrer.
- **S'alléger, pas grossir** : chaque correction doit **retirer** une règle, un
  outil ou un détour. Une proposition arrive avec une mesure avant/après (tours
  d'outils, latence, mots du prompt système) ; une règle qui ne gagne rien est
  retirée. C'est la contrepartie du second cerveau : il sert à mieux comprendre
  l'utilisateur, pas à empiler du contexte.

Contre-épreuves : un jeu de demandes types (photo, actualités, heure, dessin)
qui passe en **un** tour d'outil ; un tour revenu vide produit un message
explicite et une relance proposée, jamais une bulle vide ; les règles apprises
vivent dans le dépôt et sont relues avant d'être appliquées.

### G17 — `--local-only` doit être honnête

**Statut : OUVERT.** Constat de la vérification des affirmations publiques, 27/11.

`--local-only` (et `allow_remote: false`, le défaut de `config.py:37`) ne coupe que
les **fournisseurs de modèle**. Mesuré : `allow_remote` n'apparaît ni dans
`uh/toolsets/web_search.py`, ni dans `uh/link_preview.py`, ni dans
`uh/media_proxy.py`, et `uh/audio/__init__.py:351` essaie Voxtral (cloud Mistral)
avant XTTS sans que l'interface le dise. Une recherche web, un aperçu de lien ou
un « Écouter » avec une clé sortent donc du poste alors que le drapeau est levé.

À faire (politique dans UHB, affichage dans UH) :

- le drapeau couvre **aussi** `web_search` / `web_image_search`, les aperçus de
  liens (`/api/link/*`), le proxy de miniatures (`/api/media/*`) et la voix cloud
  Voxtral — chaque outil refusé le dit en français et nomme le drapeau ;
- un badge visible « local seulement » dans l'interface quand le drapeau est levé ;
- sans le drapeau, comportement inchangé, octet pour octet.

Contre-épreuves : avec le drapeau, un test qui compte les connexions sortantes non
loopback = **0** (transport injecté, comme `tests/test_web_search_engines.py`) ;
sans le drapeau, les mêmes appels fonctionnent ; un refus nomme `local_only`.

### G18 — Premier lancement sans téléchargement silencieux

**Statut : OUVERT.** Constat de la vérification, 27/11.

`uh/onboarding.py:44` définit `ZERO_CONFIG_MODEL = ("qwen2.5:0.5b", "~400 MB")` et
`:100-110` le tire dès qu'Ollama tourne sans modèle, annoncé sur stderr **sans
demande** (la docstring dit elle-même « announced on stderr, no prompt »). C'est un
téléchargement non consenti, contraire à « pas d'installation silencieuse ».

À faire : demande explicite `[y/N]` avec la taille, bouton équivalent dans
l'interface web, et **jamais** de pull en mode non interactif (CI, cron, tâche
planifiée). Conserver le message qui dit ce qui va être téléchargé et pourquoi.

Contre-épreuves : un test qui compte les appels de `pull_model` = **0** sans accord
(oui, non, absence de TTY) ; avec accord, un seul appel ; le modèle déjà présent ne
déclenche aucun pull.

### P1-7b — Connecteur Google Drive sur paquet déprécié

**Statut : OUVERT — décision requise.** Constat du 27/11, sources : page npm de
`@modelcontextprotocol/server-gdrive` (déprécié) et dépôt
`modelcontextprotocol/servers-archived`.

`uh/mcp_cloud.py:146-152` propose le modèle « Google Drive (lecture) » en lançant
`npx -y @modelcontextprotocol/server-gdrive`, paquet **déprécié** et déplacé dans
les serveurs archivés. Annoncer « Google Drive existe » reposerait donc sur un
paquet abandonné.

Décision à prendre par Thomas, sans code ici :

- **remplacer** le modèle par un paquet maintenu — lequel, après revue de sa
  licence et des droits OAuth qu'il exige (aucun remplaçant n'est recommandé tant
  qu'il n'est pas sourcé) ;
- ou **retirer** le modèle de l'interface et du texte public.

En attendant la décision : ne pas annoncer Google Drive publiquement.

**Les connecteurs npx (S3, Drive) exigent Node/npx** : l'interface doit le
vérifier et le dire **avant** la configuration. Aujourd'hui rien ne le vérifie ni
ne le mentionne (`uh/mcp_cloud.py:91,149` lancent `npx` ; aucune vérification
côté `app.js`), et l'échec n'apparaît qu'à la connexion. La maintenance de
`mcp-server-s3` reste **à vérifier** de la même façon.

### Règles du lot 3 (identiques aux lots 1 et 2)

Aucun push, aucun `--no-verify`, rien toucher à l'authentification ni à
`~/.gitconfig`, `gh` non relancé, aucun processus tué qui n'ait été lancé par
l'agent, `basetemp` de pytest hors dépôt, jamais `uv run` dans le dépôt,
`PYTHONPATH` vide, tout texte visible en français, aucune écriture dans les
compétences / la mémoire / le profil sans GO explicite.

Une branche par point, un commit par sujet, contre-épreuve pour chaque test,
suites complètes + `ruff` + `mypy`, captures clair et sombre. Ne promettre que
ce qui est mesuré : une capacité non vérifiée s'écrit « non vérifiée ».

### Ordre imposé

`G0` (CI verte avant toute fonctionnalité) → `G1 + G4` (sûrs) → `G6` (note +
procédure) → `G2 + G3` (surface réseau neuve : relecture sécurité **avant** le
code) → `G8` (aperçus de liens, après le proxy de G2) → `G5`. `G9` reste une
**spécification** : rien de codé sans décision de l'opérateur.

Ordre du lot 4 (opérateur, 25/11) : **finir `G8`** (phases 4 à 7) → `G15`
(court) → `G10` → `G11` (réutilise le proxy et la provenance de `G8`) → `G12` →
`G13 + G14`, avec `G5` si les périmètres se recoupent → puis lot 2, points 3, 4
et 8. Les idées du super agent (tickets, politique à trois forces, « observe
avant auto ») restent des **candidats** pour le point 8, sans code.

## Jalon 6 — la suite après le lot 3 (ouvert 30/11)

**« P6 » est déjà pris et clos** : *Cockpit UI/UX and visual telemetry* a été
livré en 1.3.0 (§6). « Jalon 6 » désigne donc ici la suite du lot 3, pas une
réouverture de P6.

Point de départ mesuré le 30/11 : `main` = `258ad52` (`v1.9.2-91`), `uh` 1.9.2
et UHB 0.3.0 dans les dépôts, aucun bump de version en attente (`git diff` vide
sur `pyproject.toml` et `__init__.py`).

### Vérifié et corrigé ce jour

- **CI rouge (run 46505915968, push #102)** : 4 jobs macOS `cancelled` après
  15 min avec **zéro étape exécutée** (`.../jobs/142155984290`), annotation
  « The job was not acquired by Runner of type hosted » ; les deux autres jobs
  macOS sont verts (py3.10 5 min 15, py3.12 5 min 0). Ce n'est pas un échec de
  test : c'est la file macOS arm64. Un `gh run rerun --failed` a été demandé.
  **Le workflow n'est pas modifié** : réduire la matrice macOS est une décision
  de couverture, pas un correctif — elle ne se prend pas pour faire passer un
  rouge d'infrastructure.
- **Installation périmée** : le `uh` du PATH chargeait
  `Python310/Lib/site-packages/uh`, copie **octet pour octet du tag v1.9.2**
  (comparaison des 85 fichiers `.py`, 0 différence) — donc sans `cards.js`, sans
  `machine_client.py`, sans la voix ni le proxy média. Réinstallé en éditable
  depuis le dépôt : `uh --version` → 1.9.2, `uh doctor` → healthy, import résolu
  vers `C:\Users\searc\UH-Universal-Harness\uh`. UHB reste en 0.2.0 installé
  contre 0.3.0 dans le dépôt : hors de ce jalon, à traiter séparément.
- **Recherche web sans images** : deux causes distinctes. (1) la roue installée
  précédait `cards.js` (24/11), donc l'interface ne pouvait pas dessiner de
  galerie ; (2) même sur le dépôt, un `web_image_search` pendant un **tour de
  chat** s'affichait dans une carte texte — le trou que G11 laissait
  explicitement ouvert. La branche `fix/web-tool-cards` branche les cartes dans
  la carte d'outil (galerie pour les images, cartes de liens pour le texte,
  aucune carte pour une panne). Preuve :
  `tests/e2e/test_media_cards.py`, 8 tests dont 3 neufs, contre-épreuve rouge
  avant le correctif. Mesure réseau réelle sans clé : Openverse rend 3 images
  pour « chat », avec licence et auteur.

### Reste du lot 3 — état, pas ambition

Clos explicitement : G0, G8 (#72), G10 (#74), G11 (sous réserve), G15 (#73).
Sans statut de clôture : G1, G2, G3, G4, G5, G6(b), G12, G13, G14, G16, G17,
G18. G6(a) (note de version 1.9.3 ou 1.10.0) reste une décision de l'opérateur.

### Ordre proposé pour le jalon 6

1. **G6(b)** — que le raccourci lance l'interpréteur et le dépôt annoncés
   (aujourd'hui : le `uh` du PATH, corrigé à la main sur ce poste seulement) ;
2. **G13** — routeur de capacités : une demande expresse aboutit à l'outil qui
   peut y répondre, avec la raison affichée ;
3. **G14** — sobriété des réponses (G13 et G14 partagent le même prompt) ;
4. **G12** — « Écouter » : mesure du moteur, chemin Web Speech par défaut ;
5. **G1 + G4** — autolink des URL nues, plus de `![x](y.png)` brut ;
6. **G16, G17, G18** — intention, `--local-only` honnête, aucun téléchargement
   silencieux au premier lancement ;
7. **G5** — dessiner avec la capacité réelle du modèle, ou dire qu'on ne peut
   pas produire de photo.

### Workflow de vérification (reproductible)

1. **CI** : `gh run view <id>` (jobs + annotations), puis
   `gh api repos/.../actions/jobs/<job> --jq '.steps'`. Une annulation **sans
   aucune étape** est une file d'attente, pas un échec de test ; ne pas toucher
   aux délais ni aux tests pour la faire disparaître.
2. **Installation** : `python -c "import uh; print(uh.__file__)"` doit pointer
   le dépôt (éditable). Pour distinguer une roue de release d'un arbre de
   travail, comparer chaque `.py` à `git show <tag>:<chemin>` — même version ne
   veut pas dire même code.
3. **Images** : `pytest tests/e2e/test_media_cards.py -o addopts=""` (Chromium
   réel, aucune requête directe vers un tiers).

Critère de sortie : `ci` et `lint` verts sans annulation, `uh` du PATH en
éditable, et aucun point du lot 3 ouvert sans décision écrite.

## Jalon 6 — lot G20 à G24 : sécurité et résilience (retours externes, ouvert 01/12)

Cinq retours d'architecture reçus de la communauté ont été audités en **lecture
seule** le 01/12 sur `main` = `03eca33` ; aucun code de correction n'a été écrit.
Le premier numéro libre est **G20** : `G19` est déjà pris par le scan de la machine
et le choix des modèles (`docs/API.md:350`), `G17` et `G18` sont des points du lot 3.
Ces lots ne démarrent qu'après validation de cette page et fusion des PR en cours
(#23 UHB, la garde e2e) ; **aucune ligne de `docs/VALIDATION_MATRIX.md` ne passe
`DONE` ici.**

Règle de propriété appliquée : **UHB possède la politique et l'exécution, UH appelle
et affiche.** Chaque lot nomme son propriétaire ; quand le constat mesuré vit dans
l'autre dépôt, il est écrit à sa place, pas déplacé.

### Verdicts de l'audit (01/12)

| # | Point | UHB | UH | Preuve principale |
| - | ----- | --- | -- | ----------------- |
| 1 | Normalizer fail-closed | ABSENTE | ABSENTE | `uh/agent.py:336-345` (refus typé `forbidden`/`unknown_tool`), `uh/toolsets/uhb.py:549-561`, `uhb/entrypoints/server.py:584-601` (mode vérifié avant l'implémentation). Résidu : `uh/agent.py:119-129` et `uh/providers/__init__.py:156-160` ramènent des arguments illisibles à `{}`. |
| 2 | Timeout et idempotence | PARTIELLE | PARTIELLE | Aucune clé d'idempotence sur `write_file` (`uh/toolsets/file.py:429-443`) ni sur `POST /tools/<name>` ni sur `/tools/execute` (`uhb/entrypoints/server.py:576-632,706-768`). P0-F couvre le budget, l'accord et le nonce à usage unique, pas la reprise. |
| 3 | Fallback en cours de séquence | ABSENTE | PRÉSENTE | UHB n'a pas de transcript : corps neuf par candidat (`uhb/hub/router/__init__.py:463-484,511-547`). UH passe le transcript complet au modèle suivant (`uh/console.py:1469-1522`, `uh/router/provider.py:159-198`), sans troncature ni point de reprise. |
| 4 | Illusion du bac à sable | PRÉSENTE (réseau) | PRÉSENTE | Mesuré le 01/12 : `urllib` depuis `execute_code` atteint un écouteur loopback ; `curl` depuis l'outil `terminal` aussi ; `sed -i` hors workspace passe. Le confinement FS/processus d'`execute_code` tient (`uhb/tools/execute.py:350-355,403-431`). |
| 5 | Complexité des schémas | PLAT (1 exception) | PLAT | 20 outils comptés (13 UH, 7 UHB) : profondeur 0 partout, sauf `execute_code.expect` (1, objet de 2 scalaires). Enums : 1 valeur (`desktop_open_url.target`), 3 valeurs (`memory_write.section`, `uhb_route.complexity`). |

Ce que le point 2 recoupe de P0-F (`docs/VALIDATION_MATRIX.md:29`, `DONE`) : budget
`demandé + marge` côté client, frontière du bac à sable mesurée, accord avant
exécution, refus sans nonce émis par UHB. Ce qu'il ne couvre pas : le nonce est
**par appel** (une reprise en obtient un neuf), aucune route ne rejoue un résultat
déjà obtenu, et rien ne vérifie l'effet après un timeout hors `expect`.

### Mesure du 01/12 — fuite réseau et contournement FS

Protocole : `UH_HOME` et workspace jetables, faux serveur HTTP sur un port loopback
éphémère comme puits, aucun réseau réel, aucun compte réel. Résultats reproductibles :

| Scénario | Résultat mesuré |
| -------- | --------------- |
| Mode restreint (`chat`) : `terminal` demandé | non offert ; appel direct → `forbidden`, `reason: unknown_tool` |
| Mode dev : `curl http://127.0.0.1:<port>/…` via `terminal` | HTTP 200, **le puits reçoit la requête** |
| Mode dev : `sed -i s/a/b/ <fichier hors workspace>` | exit 0, **fichier modifié** |
| Mode dev : `echo x > <fichier hors workspace>` | refusé (le garde ne connaît que les formes évidentes) |
| `execute_code` (dev) : `urllib` vers le même puits | HTTP 200, **le puits reçoit la requête** |
| `execute_code` (dev) : écriture hors du dossier de run | `PermissionError` (confinement réel) |
| `execute_code` (dev) : `os.system`, `os.remove` hors run | `PermissionError` (refusés) |

Conséquence de conception : un `event_hooks` httpx ne voit que les appels httpx du
processus qui le pose — pas un socket ouvert par `urllib`, pas un `curl` d'un
sous-processus. La fermeture se décide donc là où le socket naît, pas là où la
bibliothèque est appelée.

### Ordre retenu

1. **G20 — idempotence** : le seul défaut qui perd une donnée de l'opérateur, et le
   moins coûteux à contracter (une clé, un rejeu, un conflit).
2. **G21a — le dire (texte seul, immédiat), puis G21b — le fermer** : la fuite est
   mesurée aujourd'hui ; le texte public cesse de promettre une barrière qui n'existe
   pas, et la mesure devient le test d'acceptation de G21b avant tout code.
3. **G22 — réconciliation du fallback** : le défaut existe dans un seul dépôt (UH),
   mais le contrat de reprise appartient à UHB.
4. **G23 — normalizer strict** : le nom est déjà fail-closed ; il reste la
   dégradation silencieuse des arguments.
5. **G24 — schémas plats** : rien à aplatir aujourd'hui ; un test de garde, et une
   mesure sur petit modèle avant de toucher au seul objet imbriqué.

L'ordre réel d'exécution retenu est : **G21a** (texte, aucun code produit) →
**G20** → **G21b** → **G22** → **G23** → **G24**. G21a passe en premier parce qu'il
coûte un commit de texte et retire une affirmation fausse du produit ; il ne remplace
pas G20, il le précède sans le retarder.

### G20 — Idempotence des appels d'outil à effet

**Propriétaire : UHB** (les routes d'exécution et la politique de rejeu). UH
transporte la clé ; il ne la fabrique pas et ne l'invente pas côté modèle.

**Risque :** un timeout, une coupure réseau ou un retry du client rejoue
`write_file`, `execute_code` ou `desktop_*` sans que personne sache si l'effet a eu
lieu. L'écriture d'un fichier n'est pas réparable par un second passage ; un
`desktop_click` non plus.

**Constat mesuré :** aucune clé. `write_file` écrit et rend `created`/`bytes`
(`uh/toolsets/file.py:429-443`) ; `POST /tools/<name>` filtre les arguments sur le
schéma et appelle (`uhb/entrypoints/server.py:576-632`) ; `/tools/execute` exige un
nonce à usage unique mais rien n'identifie un appel (`:706-768`). La seule
idempotence du dépôt est celle des tâches d'adaptateur (`uhb/core/executor.py:26-61`),
sans rapport avec un outil. P0-F ne couvre pas ce cas : un nouvel appel obtient un
nouveau nonce.

**Test d'acceptation qui doit échouer avant :**
`uhb/tests/test_tool_idempotency.py::test_same_key_same_arguments_replays_without_executing`
— deux `POST /tools/execute` portant la même clé et le même corps produisent **un**
effet (compteur de fichiers du run, mtime) et la seconde réponse rend le résultat de
la première. Aujourd'hui : deux exécutions.

**Décision à trancher, pas une conséquence de l'audit :** forme de la clé
(identifiant de tour + index d'appel, ou empreinte de la cible et du contenu), durée
de vie, stockage (mémoire perdue au redémarrage ou disque verrouillé), et la réponse
au conflit — même clé, arguments différents → `409 idempotency_conflict`. Une
contrainte est mesurée : **la clé ne peut pas vivre dans les arguments de l'outil**,
qu'un modèle remplit et peut donc forger.

**Hors périmètre :** une clé ne rend pas une écriture atomique ; elle rend un rejeu
observable et unique.

### G21a — Dire la vérité sur la barrière (texte seul, immédiat)

**Propriétaire : UH** (le README et les docs) ; la mesure, elle, a été faite dans les
deux dépôts. **Aucun code produit** : un commit de texte qui remplace une promesse par
ce qui est mesuré.

**Ce qui doit être écrit tel quel (mesuré le 01/12) :**

- **`terminal` en dev n'est pas confiné.** `sed -i` sur un fichier hors workspace →
  exit 0, fichier modifié ; `curl` vers un puits loopback → 200 et requête reçue. Seules
  les formes évidentes sont refusées : `>`, `>>`, `tee`, `mkdir`/`md`/`touch`, la
  destination de `cp`/`copy`/`mv`/`move`, et les suppressions hors workspace
  (`uh/toolsets/terminal.py:113-130`).
- **`execute_code` est confiné pour le FS, pas pour le réseau.** Écriture ou suppression
  hors du dossier de run → `PermissionError` ; `urllib` vers le même puits → 200
  (`uhb/tools/execute.py:350-355,403-431`).
- **Aucun accord par commande en dev.** Il n'existe aucun approbateur dans
  `uh/toolsets/terminal.py` ; la seule porte est un drapeau explicite,
  `--allow-terminal` (`uh/web/app.py:346`, désactivé par défaut
  `allow_terminal: bool = False`, `uh/web/app.py:547`), et `--allow-terminal` en
  `uh chat` (opt-in explicite du seul terminal ; la session reste sans mode, aucun
  profil `dev`, rien d'autre n'est élargi). Un mode vide (UHB muet, console sans mode)
  retire `terminal` de l'offre (fail-closed), y compris `uh web --allow-terminal` quand
  UHB est arrêté ; la console interactive `uh` (sans sous-commande) n'a pas de
  drapeau et n'offre donc plus le terminal (utiliser `uh chat --allow-terminal`) ;
  le 01/12 la console `uh chat` ne passait aucun mode et la porte de lecture seule
  restait ouverte.
- **Une phrase du produit était fausse, corrigée** : `uh/toolsets/terminal.py` disait
  « le terminal reste réservé au mode dev avec approbation ». Il n'y a pas
  d'approbation ; il y a un drapeau, et le module dit désormais opt-in explicite
  (`--allow-terminal`, web et `uh chat`), hors mode lecture seule, aucun approbateur
  branché en production.
- **L'interface le montre déjà** : `/api/tools/status` publie `terminal`
  (`uh/web/app.py:989,3621`), la bande de données affiche « activé : le modèle peut
  lancer des commandes » (`uh/web/static/app.js:6298-6300`) et un bandeau
  `terminal-warning` apparaît (`uh/web/static/index.html:94`, `app.js:1007`). Rien à
  construire : il suffit de ne pas contredire l'écran.

**Critère de sortie :** aucune phrase du README ne promet, au niveau produit, une portée
d'écriture ni une absence de réseau ; la ligne `terminal` du tableau dit ce que le garde
ne couvre pas ; le commentaire de `terminal.py:193` ne parle plus d'approbation. Texte
seul, donc pas de test : la revue se fait sur le diff.

**Hors périmètre :** fermer quoi que ce soit. G21a empêche de mentir en attendant G21b.

### G21b — Confinement réel ou approbation par commande

**Propriétaire : UHB** (politique et exécution d'`execute_code`) ; UH pour l'outil
`terminal`, qui n'existe que là. Le premier livrable reste une **mesure**, pas un
intercepteur : un `event_hooks` httpx ne voit ni un socket ouvert par `urllib`, ni un
`curl` d'un sous-processus.

**Risque :** l'opérateur croit qu'un mode restreint empêche une exfiltration. Mesuré
le 01/12 : elle ne l'empêche pas. La fuite peut être un webhook, un DNS de sous-domaine,
ou une commande que le garde ne reconnaît pas.

**Tests d'acceptation, chacun rouge aujourd'hui :**

- `test_terminal_cannot_edit_outside_the_workspace` — un cas par forme : `sed -i`,
  `perl -i`, `tee`, `cp`, `mv`, `dd of=`, `>` et `>>` (le `>` passe déjà : il reste la
  garde contre la rechute).
- `test_terminal_cannot_reach_a_local_listener` — `curl` **et** un script Python
  (`urllib`, `socket`), sur un port loopback éphémère : zéro requête reçue.
- `uhb/tests/test_network_egress.py::test_execute_code_cannot_reach_a_local_listener`
  — même contrat côté atelier.

**Décisions à trancher :** (a) refuser au niveau du socket, avec liste blanche par mode ;
(b) exiger une approbation par commande en dev (l'interface a déjà son ancre : statut et
bandeau) ; (c) exécuter dans une frontière sans réseau (conteneur, objet de tâche).
Note phase 1 terminal (20/12) : `READ_ONLY_MODES` ne contient que `chat` ; `observe` et
`review` offrent donc encore `terminal` avec `--allow-terminal` — décision de politique
à poser dans UHB (hors lot courant).
**Une approbation n'est pas une isolation** : (b) déplace la décision humaine, elle ne
crée pas de frontière. Le choix se mesure sur le coût d'un faux positif autant que sur
la fuite.

**Hors périmètre :** promettre un bac à sable avant que le test réseau ne soit vert. Tant
que (a) ou (c) n'est pas livré, la phrase juste reste « seatbelt, pas sandbox »
(`uh/toolsets/terminal.py:1-50`).

### G22 — Réconciliation du fallback en cours de séquence

**Propriétaire : UHB** (le contrat de reprise : ce qui est vérifié, ce qui se
transmet, ce qui s'annonce). Le code de boucle concerné vit dans UH
(`uh/console.py:1469-1522`) : c'est le seul endroit qui tient le transcript.

**Risque :** le modèle B reçoit comme un fait ce que A a supposé, y compris des
appels d'outil qu'il n'a pas faits et des affirmations qu'aucun résultat ne vérifie.
Constat : `_ChainProvider.chat` repasse `messages` tel quel au candidat suivant ;
`RouterProvider.chat` fait de même pour chaque couple fournisseur/clé
(`uh/router/provider.py:159-198`). Aucune troncature, aucun marqueur, aucun point de
reprise. En revanche un flux déjà émis n'est jamais rejoué
(`uh/console.py:1493-1496`) — ce point-là est déjà tenu.

**Test d'acceptation qui doit échouer avant :**
`tests/test_fallback_reconciliation.py::test_second_model_does_not_inherit_unverified_text`
— A produit un message assistant sans appel d'outil puis échoue ; B doit recevoir le
transcript tronqué au **dernier état vérifié** (le dernier résultat d'outil dont
l'effet est confirmé), avec une notice qui nomme le point de reprise. Aujourd'hui :
B reçoit tout.

**Décision à trancher :** tronquer ou annoter. Tronquer au dernier effet vérifié est
sûr et perd du travail utile ; annoter garde tout et demande au modèle de distinguer
fait et hypothèse. Le test fixe l'observable ; la forme se choisit sur une mesure de
taux de reprise, pas sur une intuition.

**Hors périmètre :** UHB n'a rien à corriger ici — il n'envoie qu'un corps neuf par
candidat. Écrire une « purge de transcript » dans UHB serait du code fantôme.

### G23 — Normalizer strict des appels d'outil

**Propriétaire : UHB** (le vocabulaire et le contrat d'appel), avec un point de
passage UH.

**Risque :** un outil inconnu mappé à un outil existant ouvrirait une élévation de
privilège. Constat : **ce n'est pas le cas.** Un nom inconnu devient un refus typé
(`uh/agent.py:336-345`), `Uhbtoolset` refuse tout ce qui n'est ni local ni dans le
catalogue distant (`uh/toolsets/uhb.py:549-561`), UHB vérifie le mode **avant** de
chercher l'implémentation (`uhb/entrypoints/server.py:584-601`), et un appel rejoué
vers un outil non déclaré est retiré de la requête (`uh/providers/__init__.py:170-175`).

**Résidu mesuré :** des arguments illisibles sont ramenés à `{}` puis l'appel part
avec les valeurs par défaut (`uh/agent.py:119-129`, réparation identique dans
`request_messages`). Un outil dont tous les paramètres sont optionnels s'exécute donc
sur une intention qui n'a pas été comprise. Le garde d'arguments requis
(`uh/agent.py:266-294`) l'arrête pour `write_file`, pas pour un outil sans requis.

**Test d'acceptation qui doit échouer avant :**
`tests/test_normalizer_strict.py::test_malformed_arguments_do_not_run_a_tool_with_defaults`
— JSON illisible + outil sans paramètre requis → `invalid_arguments`, aucun appel.
Aujourd'hui : l'outil s'exécute avec `{}`.

**Hors périmètre :** changer la forme des messages de refus ; elle est lue par des
assertions littérales ailleurs dans l'arbre.

### G24 — Schémas plats, mesurés avant d'être aplatis

**Propriétaire : UHB** (le catalogue), et UH pour ses propres outils.

**Risque :** un objet imbriqué ou un enum large fait halluciner un petit modèle
local, qui remplit un champ inventé ou vide la structure.

**Constat mesuré (20 outils) :** profondeur d'imbrication **0** partout, sauf
`execute_code.expect` (profondeur 1, objet `{file, stdout_contains}`) ; aucun tableau
d'objets ; enums à 1 valeur (`desktop_open_url.target`) et 3 valeurs
(`memory_write.section`, `uhb_route.complexity`). Les deux enums portent sur un
scalaire et sont dans la portée d'un 7b ; le seul candidat au remplissage raté est
`expect`, qui est **optionnel** et dont l'absence n'affirme rien.

**Test d'acceptation qui doit échouer avant :**
`tests/test_tool_schemas_flat.py::test_no_nested_object_outside_the_allowlist` — un
objet imbriqué hors liste blanche, un tableau d'objets, ou un enum de plus de trois
valeurs fait échouer la suite. Ce test passe aujourd'hui : il est la garde contre la
régression, pas la preuve d'un défaut.

**Décision à trancher :** garder `expect` (la structure **est** le contrat
post-condition) ou le scinder en `expect_file` / `expect_stdout`. Aucune des deux ne
se choisit sans une mesure sur `qwen2.5:0.5b` et un 7b : aplatir un contrat utile
pour un gain non mesuré est un échange perdant.

**Hors périmètre :** renommer ou réduire les descriptions ; elles ne sont pas la
cause de l'imbrication.

### G25 — Durcir la porte de push (backlog, hors ordre G20-G24)

**Propriétaire : UH** (outillage du dépôt ; ce n'est pas un lot produit). Brief
seulement : aucun code écrit.

**Constat mesuré le 01/12.** `scripts/push_gate.py:24` fixe `ROOT` au dossier du
script et `:79` lance `ruff`, `mypy` et `pytest` avec `cwd=ROOT`. La porte ne lit
jamais son entrée standard : le contrat `pre-push` de git
(`local_ref local_sha remote_ref remote_sha`, une ligne par référence) n'est pas
consommé (`pass_filenames: false`, aucun argument). Conséquence : pousser la branche
B depuis un dossier où B n'est pas le HEAD teste un autre arbre que celui qui part.

**Fait qui motive le durcissement.** `origin/fix/uhb-spawn-test-installed` pointe sur
`fadc9ff`, un commit de merge `9371757 + 34a04b5` qui contient des marqueurs de
conflit non résolus (`tests/test_uhb_spawn.py:140` « fix/uhb-spawn-test-installed »,
`:149` `=======`, `:154` « main »), donc un fichier qui ne compile pas — et la CI l'a
reçu. La cause exacte du passage (porte contournée par `--no-verify`, ou porte
exécutée dans un autre arbre) n'est **pas** établie : le durcissement ci-dessous
ferme la seconde et rend la première visible.

**Contrat proposé.** Lire `sys.stdin` ligne par ligne ; pour chaque référence :
- ignorer une suppression (`local_sha` tout à zéro, 40 zéros) : il n'y a pas d'arbre ;
- refuser si `local_sha != git rev-parse HEAD` du dossier testé, avec le message
  exact « tu testes un arbre, tu pousses un autre » suivi des deux sha ;
- refuser si l'arbre est sale (`git status --porcelain` non vide) : la porte teste le
  dossier de travail, pas `HEAD` ;
- une poussée peut porter plusieurs références : **toutes** doivent être `HEAD` ;
- un tag se vérifie sur son commit cible (ou est refusé s'il ne pointe pas sur `HEAD`).

**Tests à écrire d'abord, rouges aujourd'hui** (`tests/test_push_gate_ref.py`, sans
réseau, `subprocess.run` injecté) :
`test_refuses_when_local_sha_is_not_head`, `test_accepts_when_local_sha_is_head`,
`test_a_deleted_branch_is_ignored`, `test_every_ref_must_be_head`,
`test_a_dirty_tree_is_refused`, `test_the_message_names_both_shas`.

**Décision à trancher.** Refuser (bon marché, une dizaine de lignes) ou tester le
commit poussé pour de vrai (`git worktree add --detach <tmp> <local_sha>`, exécuter la
suite là, nettoyer) : la seconde est correcte la porte fermée aux faux positifs, mais
elle ajoute un worktree à chaque push et doit réutiliser le venv du dépôt. Le refus
est le premier pas ; le worktree jetable est le suivant, pas le même lot.

**Hors périmètre :** remplacer `pre-commit`, changer la variable `UH_PUSH_OK`, ou
modifier la CI.

### Règles de ce lot

Une branche par point, un commit par sujet, le test d'acceptation écrit **avant** le
correctif et rouge sur `main` ; aucune fusion sur un job `cancelled` ; un point qui
ne peut pas montrer son test rouge reste `À VÉRIFIER`, pas `DONE`. La documentation
publique est en anglais, la conversation en français. Aucune ligne de ce lot ne
touche `docs/VALIDATION_MATRIX.md` avant d'avoir une preuve datée.

## Jalon 7 — refonte consolidée du produit (G26-G54)

Ouvert le 02/12/2026, après l'audit fonctionnel G26. Ce jalon ne rouvre aucun lot
clos : il décrit la suite validée par l'opérateur, avec un **propriétaire unique**
par lot. L'autre dépôt n'y intervient que comme consommateur ou dépendance.
Aucun dépôt nommé « UHD » n'existe ni ne doit être créé.

Statuts employés, et eux seuls :

- **TERMINÉ + VÉRIFIÉ** — code intégré et preuve exécutée ;
- **À FUSIONNER** — code écrit et testé, branche non poussée ;
- **À DÉVELOPPER** — lot ouvert, rien d'écrit ;
- **BLOQUÉ** — attend une décision de l'opérateur ;
- **DÉPENDANT** — attend un autre lot.

### Correctifs P1 issus de l'audit (avant G46-G47)

| Correctif | Contenu | Propriétaire | Statut | Preuve |
| --- | --- | --- | --- | --- |
| **A-1** | Un Skill non UTF-8, un BOM ou un fichier au-delà de 1 Mio ne fait plus tomber `/api/skills` : l'entrée reste listée avec sa raison (`unreadable`), `read_skill` lève `SkillError` (route 422) | UH | **POUSSÉ** — `40e53b1` sur `fix/p1-skills-and-drops`, PR #111 | `tests/test_skills_unreadable.py` (7), `test_skills*` (78) ; rouge avant : `UnicodeDecodeError` depuis `skills.py:128` |
| **A-2** | Les notices d'appel retiré sont liées à la requête (`ContextVar` + `collect_drops`), plus jamais héritées par un tour suivant ni par une autre session | UH | **POUSSÉ** — `40e53b1` sur `fix/p1-skills-and-drops`, PR #111 | `tests/test_drop_isolation.py` (4, dont 2 threads) ; le test révélateur `test_a_code_block_…` passe après `test_tool_calls_payload.py` |

### Lots

| Lot | Objet | Propriétaire | Dépend de | Statut | Critère d'acceptation |
| --- | --- | --- | --- | --- | --- |
| **G26** | Audit fonctionnel complet (matrice bouton→gestionnaire→route→service→permission→résultat→test) | UH | — | **TERMINÉ + VÉRIFIÉ** | `docs/audits/full-functional-reverse-engineering.md` + 3 matrices CSV ; 0 bouton mort, 2 P1 reproduits |
| **G27** | P0-6 : whitelist par mode, refus 403 typés, corrélation `tool_call_id`, refus multiples | UHB | G26 | **TERMINÉ + VÉRIFIÉ** | Vérifié le 2026-12-30 : `tests/test_g27_g28_acceptance.py` (refus multiples, ids conservés, tour poursuivi), `test_tool_call_cycle.py`, `test_p16_unavailable_tool_loop.py`, `test_mode_gate.py`, `test_uhb_forbidden_integration.py` (2 tests réels UHB/UH : 403 et refus opérateur), `test_uhb_toolset.py` ; UHB `test_tools_catalog.py`, `test_tools_execute.py`, `test_tools_desktop.py` (78 passed, 4 skipped) ; publication : PR #216 (merge `5d2c521`, CI 26/26 `success`). |
| **G28** | `describe_tools` : registre, schémas, catégories, API, panneau « Outils » | UHB (API) ; panneau = lot UH séparé | G27 | **TERMINÉ + VÉRIFIÉ** | Vérifié le 2026-12-30 : `tests/test_g27_g28_acceptance.py::test_g28_tools_catalog_route_passes_uhb_payload_through_untouched` (route `/api/tools/catalog` sans copie), UHB `test_every_catalogued_tool_is_the_callable_that_runs`, `test_listing_is_not_a_permission`, `test_the_route_lists_the_catalogue_for_the_served_mode` ; pass-through `test_uhb_toolset.py` ; publication : PR #216 (merge `5d2c521`, CI 26/26 `success`). |
| **G29** | `tool_discovery_engine` : intention → classement → `request.tools`, abstention | UHB | G28 | À DÉVELOPPER | jamais tous les outils ; score explicable ; abstention testée |
| **G30** | Apprentissage contrôlé (stats, scoring versionné, rollback) | UHB | G29 | À DÉVELOPPER | permissions jamais apprises ; jeu de référence + comparaison avant/après |
| **G31** | Couche média UHB (`providers/jobs/artifacts/models/workflows`, `job_id` persisté) | UHB | G27 | À DÉVELOPPER | contrat `ImageGenerationProvider` respecté par 2 moteurs |
| **G32** | ComfyUI (system_stats, object_info, prompt API, WS, queue, interrupt) | UHB | G31 | À DÉVELOPPER | génération PNG réelle, annulation, récupération après F5 |
| **G33** | Forge (adaptateur secondaire, API de la version installée) | UHB | G31 | À DÉVELOPPER | `--api` détecté, pas supposé ; même contrat que G32 |
| **G34** | Artefacts unifiés (id, checksum, MIME réel, URL contrôlée) | UHB | G31 | À DÉVELOPPER | MIME décidé par les octets ; persistance après redémarrage |
| **G35** | Atelier IA UH (onglets, réglages avancés masqués, historique) | UH | G32, G34 | À DÉVELOPPER | e2e : une génération par onglet, aucun bouton sans action |
| **G36** | GenImagePro Prompts (5 outils texte, sans compte) | UHB | G27 | À DÉVELOPPER | `build_prompt` appelé réellement, connecteur distinct du générateur |
| **G37** | GenImagePro Generation (16 outils, crédits, auth officielle) | UHB | G36 | À DÉVELOPPER | découverte des outils, crédits visibles, révocation effective |
| **G38** | UX Connexions MCP (4 boutons distincts, 5 états, test réel, découverte) | UH | G36, G37 | À DÉVELOPPER | jamais « CONNECTÉ » si le test fonctionnel échoue |
| **G39** | Catalogue modèles/LoRA (Civitai, HF, licence, SHA-256, compatibilité) | UHB | G34 | À DÉVELOPPER | fiche complète ; safetensors privilégié ; pickle signalé non fiable |
| **G40** | Téléchargement atomique (reprise, annulation, plafonds, domaine limité) | UHB | G39 | À DÉVELOPPER | aucune extraction hors racine ; SHA-256 vérifié |
| **G41** | Abstraction `VideoGenerationProvider` (job, frames, fps, artefacts) | UHB | G31 | À DÉVELOPPER | un job vidéo survit à un redémarrage |
| **G42** | AnimateDiff / img2vid / storyboard / export MP4-GIF-PNG | UHB | G41, G32 | À DÉVELOPPER | nombre de frames et fps vérifiés, cohérence non promise |
| **G43** | Monorepo produit (3 modes d'installation, détection des composants existants) | **dépôt produit** (n'existe pas encore) | G26 | BLOQUÉ | l'opérateur crée le dépôt ; UH et UHB y entrent comme dépendances versionnées |
| **G44** | Distribution Windows/Linux (manifeste, rollback, désinstallation sans perte) | dépôt produit | G43 | DÉPENDANT | installation propre sur une machine vierge |
| **G45** | Déploiement serveur (systemd, TLS, proxy, quotas, users, supervision GPU) | dépôt produit | G43, G44 | DÉPENDANT | service supervisé, sauvegarde/restauration prouvées |

**Vérification du 2026-12-30** : G27 et G28 sont déclarés `TERMINÉ + VÉRIFIÉ` et publiés sur `main` via la PR #216 (merge `5d2c521`, CI 26/26 `success`) ; les preuves de tests sont conservées dans `tests/test_g27_g28_acceptance.py` et les tests UH/UHB associés. G29 (`tool_discovery_engine`) et G30 (apprentissage contrôlé) restent non commencés : aucun code de ce type n'existe sur `main`.

### Les huit retours terrain (explicites, numérotés)

| Lot | Objet | Propriétaire | Statut | Critère d'acceptation |
| --- | --- | --- | --- | --- |
| **G46** | Notice de génération : garde anti-contamination, aucun exemple imposé, émission **après** le tour et seulement si aucune image n'a été produite | UH | **POUSSÉ** — `40e53b1`, PR #111 | 4 tests ; la notice n'est jamais envoyée au modèle |
| **G47** | `execute_code` : statut réel (`ok`/`exit_code`), code affiché décodé, sortie structurée, « aucun fichier produit » | UH | **POUSSÉ** — `43dcfb8`, PR #111 | 7 tests node + 1 e2e ; une carte d'échec n'est jamais « ✓ terminé ». Rejoué avec G48 sur le même arbre (26 tests ciblés, suite complète 2614 passed) |
| **G48** | Images dans le message : galerie rendue par UH depuis `images[]`, licence + auteur + source, JSON replié, contexte compact | UH | **POUSSÉ** — `687423c`, PR #111 (G34 reste requis pour la version complète) | 10 e2e Chromium (4/1/0 images, vignette refusée, provenance absente, ordre, F5) ; suite complète 2614 passed ; réglé avec G47 |
| **G49** | Dessin : quatre voies comparées (stylisation locale, Cloudflare, diffusion locale, ne pas dessiner) | UHB | décision de l'opérateur | **BLOQUÉ** — aucune voie choisie ; `docs/DESSIN_OPTIONS.md` |
| **G50** | Rêves : aperçu « ce que UH ferait » → approbation → trace, carte de décision partagée avec G47 | UH | G47 | À DÉVELOPPER |
| **G51** | Voix : installation isolée (hors interpréteur global), une ligne d'état, progression + annulation, VRAM mesurée | UH | — | À DÉVELOPPER |
| **G52** | Performance : un seul rendu par chargement, clic→premier rendu mesuré, contexte compact | UH | G48 | À DÉVELOPPER |
| **G53** | Interface : textes (« Clé API » → « Fournisseurs »), cohérence, contrastes, formulaires MCP repliés | UH | décision tu/vous | DÉPENDANT (décision éditoriale) |

### G54 — durcissement des approbations (retours Reddit, 05/12)

Trois critiques reçues sur les approbations *human-in-the-loop*. Audit en lecture seule,
le 05/12, sur `fix/approval-bound-to-call` (UH, PR #113) et
`fix/approval-policy-single-source` (UHB) : à cette date, rien n'était codé pour ce lot.
**État reconcilié le 2026-12-30 :** les points a et b sont livrés et publiés sur
`origin/main` via UHB PR #31 (`5864b9c`) et UH PR #126 (`b63f5fc`). Le point c est livré,
testé et publié sur UHB `origin/main` via la PR #45 (merge `292983b`, CI 12/12 `success`) ;
il ne reste rien à publier pour G54-c, qui est `TERMINÉ + VÉRIFIÉ`. Les mécanismes livrés ne doivent pas être refaits.

| # | Point soulevé | État mesuré au 2026-12-30 | Ce qui manque |
| --- | --- | --- | --- |
| **a** | *Bump-and-retry* : un agent modifie l'état pour invalider l'approbation et forcer un nouveau plan | **Livré par UHB PR #31** : `consume_approval()` invalide toutes les nonces en attente via `_invalidate_all()` et rend `target_state_changed` ; preuves `uhb/tests/test_target_binding.py::test_a_changed_target_invalidates_every_pending_nonce` et `::test_the_invalidation_runs_while_the_registry_lock_is_held`. Le nom `StaleStateDetected` n'est pas utilisé ; le comportement couvert est équivalent. | Rien à coder pour l'invalidation ; vérifier la portée exacte lors de la prochaine revue. |
| **b** | *Noisy abort* : journaliser l'empreinte attendue, l'empreinte observée et le chemin | **Livré par UHB PR #31** : la ligne de journal porte `expected`, `observed`, `path`, `cwd`, `invalidated` et `reason=target_state_changed` ; le 409 HTTP ne porte que le code. Preuve : `uhb/tests/test_target_binding.py::test_the_journal_line_carries_expected_observed_path_and_cwd`. | Rien pour a/b ; ne jamais exposer les empreintes au modèle. |
| **c** | Séparer une erreur de *payload* (canoniseur) d'une erreur de *cible* (le monde a changé), et journaliser la version du canoniseur | **TERMINÉ + VÉRIFIÉ — livré, testé et publié (UHB PR #45, merge `292983b`, CI 12/12 `success`, sur base des codes UHB PR #31 / UH PR #126)** : codes distincts `canonical_payload_drift` (payload) et `target_state_changed` (cible), plus `target_unreadable`, `target_outside_workspace` et `approval_capacity` ; journalisation de `policy={POLICY_VERSION}` dans les journaux locaux des refus (invalidation, mint, échec du vérificateur, `_refuse_tool`, branches desktop/execute) ; traductions UH dans `uh/toolsets/uhb.py::_REFUSAL_PHRASES` ; preuves `test_a_payload_drift_invalidates_nothing`, `tests/test_uhb_refusal_phrases.py`, et tests UHB de journalisation G54-c. **Publié sur `origin/main`** (UHB `292983b`). | Rien pour c ; conserver les preuves et ne jamais exposer les empreintes au modèle. |

**Ce qui tient déjà, et ne doit pas être défait par ce lot** : nonce à usage unique brûlé
au refus, empreinte couvrant outil + paramètres + `cwd` + mode + politique, refus typé
`500 approval_check_failed` quand le vérificateur échoue (E1b), et fail-closed à chaque
étape.

**Critère d'acceptation** : un test rouge par point avant correctif ; les empreintes
n'apparaissent que dans le journal serveur, jamais dans le texte rendu au modèle ; le refus
d'état périmé (`target_state_changed`, équivalent fonctionnel de l'ancien nom
`StaleStateDetected`) invalide toutes les approbations de la portée concernée ; et un test
prouve qu'un refus de canonisation et un refus de cible produisent deux codes différents.

**Propriétaire** : UHB pour a, b et c (c'est UHB qui décide), UH pour la traduction des
codes et les phrases fixes (`_REFUSAL_PHRASES`, déjà en place pour les codes existants).

### Décision d'architecture en attente (hors GO)

**C-2 — mode inconnu.** Aujourd'hui, si UHB ne répond pas, `mode=""` et
`is_read_only("")` est faux : les outils d'écriture **locaux** (`write_file`,
`patch`, `terminal`) sont offerts et exécutables. L'opérateur a confirmé
l'orientation **fail-closed** ; la proposition et ses tests sont dans
`docs/audits/propositions/C-2-mode-inconnu-fail-closed.md`, **rien n'est modifié**
avant son accord.

### Lots sécurité — inscrits le 2026-12-03 (ordre imposé)

Quatre idées issues de la revue externe du 03/12, plus les deux chantiers déjà connus,
inscrites dans l'ordre où elles doivent être codées. **Aucune n'est autorisée** : chaque
lot attend son GO distinct, comme P0-1 et P0-3A.

| Lot | Objet | Propriétaire | Dépend de | Statut | Critère d'acceptation |
| --- | --- | --- | --- | --- | --- |
| **E1** | Crash fail-closed **et** transactionnalité de `commit()` : si le guard lève (exception, timeout, mode inconnu), aucune écriture ; si une IO échoue au k-ième fichier d'un lot, l'état final est décidé — rollback complet **ou** refus explicite nommant les fichiers déjà écrits | UHB (`uhb/hub/guard.py`) | — | **TERMINÉ + VÉRIFIÉ** — sur `origin/main` (`uhb/hub/guard.py`, `tests/test_guard_batch.py` : 9 tests) ; dernier commit `c80b5b1` ; publié dans 0.4.0 (*PyPI*). Vérifié le 10/12 par `git show origin/main:<fichier>` | rouge d'abord : `raise Exception("Guard crashed")` → 0 fichier écrit ; échec injecté sur la 3ᵉ écriture → état final asserté ; ruff, mypy, suites ciblées |
| **E1b** | Vérificateur d'empreinte en panne : `approval_digest` qui lève, ou qui rend une valeur qui n'est pas un sha256 → **500 `approval_check_failed`**, aucune exécution, nonce consommé, aucun détail interne dans la réponse (mesuré avant : traceback + connexion coupée) | UHB (`uhb/entrypoints/server.py`) | E1 (aucune dépendance fonctionnelle) | **TERMINÉ + VÉRIFIÉ** — `5864b9c` (#31) ; `tests/test_approval_binding.py` couvre les quatre cas ; publié dans 0.4.0 (*PyPI*) | 4 tests de rouge à vert : `TypeError` → 500 typé sans effet de bord ; empreinte illisible → 500 ; nonce non réutilisable après échec ; panne au mint → 500 sans nonce. Sonde sur serveur réel : avant `RemoteDisconnected`, après `{"code": "approval_check_failed"}` et aucun fichier créé |
| **E2** | Classification **par effet** aux points d'appel : `fs:read`, `fs:write`, `net:egress`, `process:spawn`, `git:push`, dérivée des capacités déclarées et **non** du nom d'outil | UH (`uh/effects.py`, `uh/toolsets/*`, `uh/mode_gate.py`) puis UHB (`uhb/tools/catalog.py`) | E1 | **UH : TERMINÉ + VÉRIFIÉ** — `2906e76` (#114), `uh/effects.py` + `tests/test_effects.py` suivis ; classement shell : `d4f2815` (#135) · **UHB : non commencée** (décision ci-dessous) | le contournement « `curl` au lieu de `read_file` » est refusé ; un outil renommé garde son effet ; aucune règle sur le verbe — 10 tests dans `tests/test_effects.py`, dont la complétude des déclarations et la contre-épreuve (déclarer `write_file` en `fs:read` fait tomber 3 tests) |
| **E3** | Détection de secret à l'egress (`net:egress`) : entropie et motifs `.env`, fail-closed | UH + UHB | E2 | **À DÉVELOPPER** — GO non donné | seuil et corpus fixés **avant** la règle ; faux positifs mesurés (hashes, base64 d'images, clés publiques, ids de commit) ; taux publié |
| **E4** | **P0-3C** — isolation de UHB sous une autre identité Windows (ACL, socket, lancement, supervision) | UHB + `uh/uhb_spawn.py` | décision de distribution du secret (a/b/c, voir plus bas) | **À DÉVELOPPER** — contrat non figé | mesure avant/après : un processus sous `searc` échoue à lire le secret **et** à exécuter ; refus vérifié, pas seulement ACL réputées correctes |
| **E5** | **P0-2** — terminal : refus des commandes non analysables, approbation des destructions connues, `del /q` corrigé, matrice Windows/Linux | UH (`uh/toolsets/terminal.py`) | E2 | **À DÉVELOPPER** — GO non donné | les cinq formes mesurées le 02/12 (`del`, `cmd /c del`, `del && …`, `for %f … do del`, `del /q`) deviennent refus ou approbation ; plus aucun refus accidentel |

### Décision E2 côté UHB — non tranchée, donc non codée

`uhb/tools/catalog.py` porte un champ `required_permissions` **vide pour tous les outils**,
avec une justification écrite dans son en-tête : « UHB has exactly one permission axis, the
mode's `tools` list. Inventing a second one here would create a second policy, and two
policies is how a surface ends up refusing in one place and allowing in another. » Remplir
ce champ serait donc une décision d'architecture, pas un ajout : elle demande son propre GO.
En attendant, UH classe ses outils locaux et laisse **non classé** tout outil distant —
donc withheld dans un mode restreint, exactement comme avant.

Invariants décidés le 2026-12-03, à ne pas rouvrir sans mesure contraire :

- le hash de payload, l'usage unique et le TTL vivent dans **l'autorité d'approbation**
  (UHB `issue/consume_approval`, UH `ApprovalGate`) — jamais réimplémentés dans `guard.py` ;
- TTL maintenu à **120 s** : allonger élargit la fenêtre d'un nonce volé ; si l'UX gêne,
  on redemande plutôt que d'allonger ;
- `guard.py` ne déclare aucun effet qu'il ne voit pas : il médiatise l'écriture, et rien d'autre ;
- dans E4, « UH présente le secret sans exposer le fichier à l'agent » est contradictoire
  tant que UH tourne sous l'identité de l'agent : trancher entre (a) saisie humaine par
  session, (b) UH ne présente rien et reçoit un nonce, (c) secret à portée étroite
  (émettre un nonce, pas exécuter).

### Déjà livré, non publié (2026-12-03)

- **P0-1** — une approbation couvre une action, pas un outil : `sha256(tool, params, cwd,
  mode, policy)` recalculé à l'exécution, `409 approval_params_mismatch`, nonce brûlé même
  en cas de divergence. Preuve : UH 2 764 passed, UHB 510 passed, ruff/mypy verts. Non committé.
- **P0-3A** — secret opérateur **distinct** du secret de shutdown, trois refus 403 typés
  (`not_configured`, `missing`, `invalid`), relu à chaque requête, jamais journalisé,
  diagnostic relayé jusqu'à UH. Preuve : idem, plus `/shutdown` 29 passed.
- Limite écrite aux trois endroits utiles (refus, README UHB, README UH) : un processus
  sous le même compte Windows et lisant le fichier secret reproduit ces appels. **E4 est
  le seul lot qui la ferme.**

### Règles de ce jalon

Un test rouge avant chaque correctif, un propriétaire par lot, aucune fusion
distante sans accord, aucun push depuis l'agent. Un lot ne passe à
**TERMINÉ + VÉRIFIÉ** que si son parcours réel est exercé (endpoint, `speak()`,
`app.js`, e2e) et qu'il échoue sans le correctif.

---

## Version correctrice 1.10.2 — attentes utilisateur et état vérifié (2026-12-11)

Cette section remplace le document de travail `UH_NEXT_STEPS_2026-12-11.md` : une seule
carte, pas deux. Elle a été écrite pendant une session **de lecture seule** ; chaque ligne
porte `[mesuré]` (une commande a été exécutée et sa sortie citée) ou `[à vérifier]`.

### 1. État réel, mesuré le 2026-12-10 au soir

| Point | UH | UHB |
| --- | --- | --- |
| `origin/main` | `4ddd217` (`chore(release): 1.10.1`, #137), tag `v1.10.1` | `7dc6df5` (merge `release/0.4.0`), tag `v0.4.0` |
| PyPI | `uh-harness` **1.10.1** | `uhb-harness` **0.4.0** |
| Clone local | `main` = `origin/main`, arbre propre | `main` = `62fbf91`, **3 commits derrière** |
| Suite | `pytest tests --ignore=tests/e2e` : **2877 passed, 4 skipped** (7 min 50) | arbre local (0.3.0) : **532 passed, 9 skipped** |
| e2e | 50 modules **non rejoués** → `[à vérifier]` | — |

**Ce que lance le raccourci** `[mesuré]` : `uh-web.ps1` fait `Get-Command uh` → `where uh` =
`…\Python310\Scripts\uh.exe` → roue `uh_harness-1.10.1` dans `site-packages` ; `uh --version`
= **1.10.1**. Le `?v=1.10.0` observé dans un log de démarrage est donc une trace **antérieure**
à la mise à jour de la roue, pas l'état courant. `UH web.lnk` n'existe plus ni sur le Bureau
ni dans le menu Démarrer `[mesuré]` : le lancement passe par le `.ps1` ou par `uh web`.

**UHB est la seule dérive** `[mesuré]` : les trois copies (`Python310` editable, `.venv`
editable, shim `~/.local/bin/uhb.cmd`) pointent toutes vers **le même checkout**
`C:\Users\searc\UHB-Universal-Harness-Backend`, resté en `62fbf91` (0.3.0). UH démarre UHB
avec `Python310` (`uh.uhb_spawn.interpreter()`), donc un simple fast-forward du checkout
suffit — aucune roue à réinstaller. `requires-python` et les dépendances ne changent pas
entre `62fbf91` et `7dc6df5` `[mesuré]`.

Conséquence : `target_path` n'est pas dans le catalogue 0.3.0, donc le binding de cible (G54)
est **inerte** sur ce poste, et la branche `TARGET_ECHO_MISSING` (`uh/toolsets/uhb.py:901`)
n'est jamais exercée.

### 2. Déjà fait et vérifié — ne rien réimplémenter

| Capacité | Preuve |
| --- | --- |
| Classification du shell par effet | `uh/shellguard.py` (`classify()`), `d4f2815` (#135), 14 tests |
| Refus par défaut d'une commande irréversible | `uh/toolsets/terminal.py:345` ; `tests/test_shell_guard.py` |
| Effets par outil (E2 côté UH) | `uh/effects.py`, `2906e76` (#114), consommé par `mode_gate`, `file`, `memory`, `terminal`, `web_search` |
| Rejet d'un outil non déclaré / d'arguments invalides | `uh/agent.py::_execute` → `undeclared_tool_call`, `invalid_arguments` |
| Approbation = une action, pas un nom d'outil | `approval_digest` = `sha256(tool, params, cwd, mode, policy)` |
| Usage unique, TTL 120 s, nonce brûlé même en cas de refus | `APPROVAL_TTL`, `_TOMBSTONES`, tests T2/T3 |
| Vérificateur qui plante → 500 typé, rien exécuté | `tests/test_approval_binding.py` (4 cas) |
| Cible déclarée + écho serveur | `5864b9c` (#31), `tests/test_target_binding.py` |
| **Arguments bruts montrés à l'approbateur** | `Ticket.public()` + `approvalCard()` (`app.js:681`) — **déjà fait** |
| Conversation conservée au rechargement | historique SQLite, UI sans état local critique |
| `uh doctor`, `uh install-shortcut`, spawn UHB (job object, log) | `uh/cli.py`, `uh/shortcut.py`, `uh/uhb_spawn.py` |
| `POST /shutdown` (3 cibles, jeton, `dry_run`) | `uhb/entrypoints/shutdown.py` |

Aucun bouton mort côté UI `[mesuré]` : les **95** appels `/api/…` littéraux de `app.js`
résolvent tous vers une route déclarée.

### 3. Fait mais inerte en production

1. **Le terminal n'a pas d'approbateur** : `toolsets/__init__.py:95` construit
   `TerminalToolset(workspace=ws)` sans approbateur, donc toute commande irréversible est
   refusée — et le message promet une approbation **qui n'existe pas**. La branche
   « accordée » n'est exercée que par des tests qui injectent un approbateur.
2. **G54 désarmé localement** (cf. §1).
3. **Trois statuts de cette roadmap étaient périmés** (E1, E1b, E2) — corrigés plus haut le
   2026-12-10.

### 4. Problèmes mesurés

| ID | Problème | Preuve | Effet |
| --- | --- | --- | --- |
| P-01 | UHB 0.3.0 partout, UH 1.10.1 attend 0.4.0 | §1 | G54 inerte, toute preuve « cible liée » fausse ici |
| P-02 | `CHANGELOG.md` ne décrit pas 1.10.1 (`[1.10.0] — à publier`) | `grep` | la version publiée est indocumentée |
| P-03 | Statuts de roadmap faux | §3.3 | travail refait ou décision rouverte |
| P-04 | **Aucun délai** autour de la vérification d'approbation | `server.py` : `timeout` ne concerne que `execute_code` | un vérificateur qui pend bloque un fil pour toujours : fail-closed → fail-silence |
| P-05 | Le refus du shell promet une voie inexistante (E5 non tranché) | §3.1 | modèle qui boucle, ou réponse mensongère |
| P-06 | Aucune supervision de UHB | `uh/uhb_spawn.py` (spawn + pid + log, pas de redémarrage) | UHB mort = cartes d'outils en échec jusqu'au redémarrage manuel |
| P-07 | `execute()` de UHB ne classe pas les échecs | `except Exception` → `type(exc).__name__` | aucune politique de repli (timeout ≠ 429) |
| P-08 | Routes à effet sans idempotence | `POST /tools/<name>` | un client qui réessaie rejoue l'effet |
| P-09 | `app.js` 10 059 l., `app.py` 4 784 l. | — | P2-11 non commencé |
| P-10 | ~~`pytest uhb/tests` échoue à la collecte sur ce poste~~ **résolu le 10/12** | `tomli` installé dans le venv UHB (Python **3.10.11**, pytest 9.2.0) | ~~un rouge de collecte se lit comme un vert~~ — la commande documentée passe : 566 passed, 9 skipped |
| P-11 | Pas de libération de VRAM, pas de « rejouer le dernier tour » côté web | aucun `keep_alive`/`/api/ps` ; `retry()` n'existe qu'au CLI | l'opérateur cherche des boutons absents |
| P-12 | `build/lib/` dans l'arbre (non suivi) | `.gitignore:7` | un grep trouve des routes dans une copie morte |
| P-13 | Trois journaux de décision, aucun schéma commun | `turnlog`, `tool_dropped`, log UHB | pas de reconstitution d'un tour depuis une source unique |
| P-14 | `scripts/push_gate.py` se rabat sur le `pytest` du `PATH` hors venv projet | `_tool()` : `.venv/Scripts/pytest.exe` absent dans un worktree → `shutil.which("pytest")` | un « green » obtenu avec l'interpréteur de l'agent (ici un venv hors projet) : le bon code est validé avec les mauvais paquets, et l'écart est masqué — mesuré le 10/12, 7 skips au lieu de 6 |
| P-16 | Un appel retiré de l'historique au moment du renvoi ne revient jamais au modèle comme erreur : le tour boucle jusqu'à `max_iterations` | `providers/__init__.py` : retrait de l'appel + `record_drop`, message supprimé quand il n'a plus ni contenu ni appel ; le refus vivant est bien rendu (`agent.py` : `undeclared_tool_call`), mais son budget était indexé sur (nom, **arguments**) : changer d'arguments remettait le compteur à zéro | mesuré le 10/12 (capture UH) : « appel d'outil retiré de l'historique : execute_code » ×2, puis « 8 appels au modèle sans réponse finale (limite max_iterations) » — huit appels payés pour un échec stérile |

**P-14 — correctif attendu, fail-closed.** `_tool()` ne doit pas se rabattre sur `PATH` :
quand `<ROOT>/.venv/Scripts/pytest.exe` (ou `bin/pytest`) est absent, le gate doit
échouer avec `push_gate: project venv not found at <path>, refusing to run with PATH
pytest` et n'exécuter aucun des quatre contrôles — pas de repli, pas de verdict. Test
rouge d'abord : un worktree sans `.venv` doit produire un exit non nul et ce message,
là où il rend aujourd'hui un « green » ambigu (mesuré le 10/12 : 7 skips au lieu de 6,
`uvicorn` chargé depuis un venv hors projet).

**P-16 — ce qui existe, la cause mesurée, ce qui reste.** Un appel qui atteint le dispatcher
est **déjà** refusé proprement (`type=forbidden`, `reason=undeclared_tool_call`,
`available=[…]`, et un message dédié pour `execute_code`). Le compteur de refus existait aussi,
mais il était indexé sur (nom, **arguments**) : un modèle qui redemandait le même outil absent
avec des arguments légèrement différents remettait le budget à zéro à chaque essai, et le tour
allait jusqu'à `max_iterations`.

Mesuré le 11/12 par un test écrit avant le correctif : huit appels au modèle, puis
`BudgetExhausted: no final answer after 8 provider call(s)` — le symptôme exact de la capture
du 10/12, **sans** passer par le chemin de retrait. Corrigé dans le lot P-16a : les motifs
qu'aucun argument ne peut corriger (outil non déclaré, non publié, fermé par le mode, inconnu)
se comptent par nom ; `invalid_arguments` garde son compteur par (nom, arguments), où réessayer
autrement peut réussir. Le tour s'arrête maintenant sur le budget de refus (3 appels), avec une
notice qui dit « réessayer ne le rendra pas disponible ».

Reste ouvert : quand l'historique est réécrit pour un envoi, l'appel non déclaré est retiré
sans résultat d'erreur lisible par le modèle. Le tour est désormais borné, mais le modèle
n'apprend toujours pas *pourquoi* il est refusé. Piste : laisser une trace dans la requête
(« `x` is not available in this request; do not call it again »).


### 5. Lot 0 — environnement (à exécuter sur GO)

```powershell
# 1. UHB : fast-forward du checkout partagé (les trois copies en héritent)
cd C:\Users\searc\UHB-Universal-Harness-Backend
git status --porcelain            # doit être vide
git switch main
git merge --ff-only origin/main   # 62fbf91 -> 7dc6df5
C:\Users\searc\AppData\Local\Programs\Python\Python310\python.exe -c "import uhb;print(uhb.__version__)"   # 0.4.0
Select-String -Path uhb\tools\catalog.py -Pattern target_path                                                  # présent

# 2. Tests UHB : le venv 3.10 a besoin de tomli pour pytest 9.2.0
C:\Users\searc\UHB-Universal-Harness-Backend\.venv\Scripts\python.exe -m pip install tomli
C:\Users\searc\UHB-Universal-Harness-Backend\.venv\Scripts\python.exe -m pytest uhb\tests -q
```

Facultatif, cosmétique : `pip install -e . --no-deps` dans `Python310` et dans `.venv` pour
que `pip show uhb-harness` dise 0.4.0 (le code, lui, est déjà à jour) ; supprimer
`Python310\Scripts\uhb.exe` ne change **rien** au code (`where uhb` mène à la même source)
et casse `uhb` pour les autres projets — non recommandé sans raison.

UH : rien à faire, `uh --version` = 1.10.1.

### 6. Lot 1 — le chat local (lot A, hors `main`)

Le correctif existe en worktree sur `0c35bf7` : `BASE_CTX = 8192` (mesuré : qwen3:8b 6,7 s à
8192 contre 31 s à 32768, parce que 32768 pousse les couches sur le CPU), `turn_window()`
(fenêtre = besoin réel, images comprises), `uh/wait_notice.py` (paliers 10/30/60/120/300 s,
jamais « réfléchit » sans signal du fournisseur), offre de bascule payante explicite
(`LOCAL_FAILOVER`, bouton « Essayer DeepSeek » avec drapeau `retry` cru seulement si le store
le confirme). Rebasé sur `4ddd217` : 9 fichiers, +825/−11 ; ciblés 231 passed ; ruff,
format, mypy verts ; suite complète et mutations consignées dans le rapport de session.

### 7. Lot 2 — attentes utilisateur, une branche par lot, dans cet ordre

| ID | Attente | Critère d'acceptation | État |
| --- | --- | --- | --- |
| **U1** | Bouton « Recharger la page » dans l'en-tête | présent dans `index.html` (topbar), recharge sans perdre la conversation (prouvé par rechargement réel : même `sessionId`, messages restaurés) | non livré — PR #209 ouverte (`214f1de` sur `origin/fix/topbar-reload-button`), non fusionnée ; seul bouton existant : `app.js:486`, dans une carte d'erreur |
| **U2** | « Rejouer le dernier tour » pour **tout** échec fournisseur | réutilise l'offre du lot A (`retry` + `_retry_allowed`), n'empile pas deux fois le message utilisateur | à faire — l'offre d'aujourd'hui ne couvre que `kind == "ollama"` |
| **U3** | « Libérer la VRAM » | `/api/ps` → `keep_alive: 0`, MiB avant/après affichés, phrase explicite **avant** le clic, refus si le moteur ne sait pas décharger | livré — PR #152 fusionnée (`a57204c`) ; `tests/test_vram_holder.py` et bouton `machine.js` présents |
| **U4** | Recherche web : diagnostic des moteurs | liste brave/tavily/searxng/duckduckgo configurés ou non, en français, accès direct à la configuration ; un 202 « throttled » ne dit plus « Rechargez la page » | à faire (`app.js:392` renvoie le texte générique) |
| **U5** | Un outil qui échoue est dit à l'écran **et** au modèle | l'erreur remonte comme résultat d'outil lisible ; le modèle ne répond pas comme s'il avait cherché | à vérifier (le journal `tool_dropped` existe, le chemin d'erreur d'outil est à mesurer) |
| **U6** | Console serveur cachée | lancement `pythonw`/`-WindowStyle Hidden`, journal dans `$UH_HOME`, jeton **jamais** en clair, arrêt par le bail existant | à faire — `uh-web.ps1` existe (et cache déjà la fenêtre), mais **aucun `.lnk`** ne le lance |
| **U7** | Ollama absent au lancement | bandeau + bouton « Démarrer Ollama » qui dit ce qu'il lance avant le clic | à faire |
| **U8** | Durée estimée | chrono visible + **plage** tirée du journal (« d'après tes N derniers tours »), « pas encore mesuré » sinon, jamais de pourcentage inventé | à faire (le journal `turn_end ms=` existe déjà) |
| **U9** | Mots-clés cliquables | **inventaire mesuré d'abord** (mot-clé / fichier:ligne / destination) ; STOP si > 10 entrées | à faire — inventaire non fait |
| **U10** | Une seule notice « illustration vectorielle » | une occurrence par réponse | à faire (`uh/images.py:140` + `uh/console.py:314`) |

### 8. Lot 3 — documentation

B-2 (`CHANGELOG.md` : bloc 1.10.1, 1.10.0 daté) et B-3 (statuts E1/E1b/E2 réconciliés avec SHA)
sont fusionnés sur `main` (`1.10.1` daté, #137) ; la branche `docs/1.10.2-utilisateur` est
obsolète. Le bloc 1.10.2 reste à écrire dans `CHANGELOG.md` (`[Unreleased]` vide).

### 9. Lot 4 — sécurité UHB (après les lots 1 et 2, release 0.4.1 à décider)

**C-1** : borner la vérification d'approbation (durée maximale, refus typé, nonce brûlé, rien
exécuté, aucun détail interne). Test rouge d'abord ; le mécanisme n'existe pas (P-04), donc
ce lot est une fonctionnalité, pas un test. **C-3** (hash de diff / branche distante) reste
**dépendant** de D-4 : sans approbation de shell, il n'a pas de porteur.

### 10. Décisions réservées à l'opérateur

D-1 lot 0 · D-2/D-3 commits de documentation · D-4 (E5 : le shell s'approuve, ou reste
interdit avec un message honnête) · D-5 (C-3 après D-4) · D-6 (borne et code de refus de C-1)
· D-7 (redémarrage automatique de UHB, oui/non) · D-8 (mémoire/skills : « UHB .venv 3.11 » est
faux, c'est 3.10.11 ; piège `pytest`/`tomli`).

### 11. Annexe — corrections à la cartographie Reddit

| Affirmation | Verdict |
| --- | --- |
| Outils/arguments inconnus rejetés | **vrai** (`undeclared_tool_call`, `invalid_arguments`) |
| `shellguard.py` + `terminal.py` (#135) | **vrai** |
| Classification par effet | **vrai** |
| Nonce unique, TTL 120 s, 500 typé | **vrai** |
| « `net:egress` avec token = écriture » | **imprécis** : il n'y a pas de notion de token ; `curl -X POST/PUT/PATCH/DELETE`, tout corps envoyé, `ssh/scp/rsync` sont `irreversible` |
| « Log des refus = journal `tool_dropped` » | **faux** : `tool_dropped` journalise un **appel retiré**, pas un refus |
| Cible déclarée + écho | **vrai**, mais **inerte** ici (UHB 0.3.0) |
| « Arguments bruts : à auditer » | **déjà fait** (`app.js:681`) |
| « Aucun test de vérificateur qui plante » | **faux** : 4 tests publiés |
| « Aucun test de timeout » | **vrai, mais** il manque le **mécanisme** |
| « Nom d'outil inconnu » | **inatteignable** (l'empreinte couvre l'outil) : il manque le test qui l'affirme |
| Hash de diff / branche distante | **vrai manque**, dépendant de D-4 |


## Lot U6e — Showcase Qwen4 (inscrit le 2026-12-12, **après** la stabilisation UX)

Demandé par l'opérateur après un retour communautaire (r/LocalLLaMA). **Aucun code
avant** que les trois chantiers de stabilisation soient livrés : bandeau des outils
retirés (fait : `fb6ed4b`), catalogue filtré aux modèles qui tiennent, et
`approval_expired` (une autorisation expirée ne doit plus se lire « le sandbox
refuse »).

Règle de ce lot : un chiffre de la communauté n'est pas une mesure. Chaque
affirmation entre ici avec sa source et son statut, et ne devient une promesse
d'interface qu'après une mesure sur cette machine (RTX 3070 Ti, 8 Go de VRAM,
63,9 Go de RAM) ou une lecture du code du moteur concerné.

### U6e-1 — Documenter la table n-gram (`--ple`) pour Qwen4

**Statut : non vérifié.** Le retour cité (auteur anonyme, carte 16 Go, ~70 tok/s)
nomme un moteur « RustingStrata » et un drapeau `--ple FICHIER` chargeant une table
PLE BF16 depuis le disque. Ni le drapeau, ni le moteur ne sont documentés dans ce
dépôt, et aucun des deux n'a été exécuté ici.

À faire, dans cet ordre :
1. Lire la documentation officielle du moteur et confirmer le nom exact du drapeau
   et le format attendu de la table. Tant que ce n'est pas lu, la roadmap ne cite
   pas le drapeau.
2. Mesurer : sans la table, avec la table. Même modèle (`Qwen4-35B-A3B-GSQ-RCO`,
   IQ2_S, 2 fragments, 32,7 Go), même prompt de 105 tokens, même machine. Relever
   temps de chargement, tok/s de génération, tok/s de lecture de contexte (la mesure
   de référence ici est 468 tok/s sur `qwen2.5:7b` pour 20 829 tokens), RAM et VRAM
   au pic.
3. N'écrire dans l'interface qu'un chiffre mesuré ici. « 70 tok/s » est une
   affirmation d'un tiers sur un autre matériel : elle ne doit apparaître ni dans le
   panneau, ni dans un message de vente.

### U6e-2 — Évaluer un moteur de streaming d'experts, ou rester sur llama.cpp

**Statut : ouvert.** Les projets cités (Strata, Colibri, BigMoeOnEdge, Qwen-tin)
streament les experts MoE depuis le NVMe et annoncent des modèles plus gros que la
VRAM. C'est une famille de moteurs, pas une ligne de code.

Critères de décision, dans cet ordre :
1. **Licence** compatible avec une redistribution dans un installeur commercial.
2. **Interface** : OpenAI-compatible sur la boucle locale, sinon UH doit écrire un
   adaptateur (coût réel : un provider de plus, avec ses tests).
3. **Gain mesuré** sur Qwen4 : un moteur qui n'apporte pas au moins ×2 sur le temps
   jusqu'au premier token, sur cette machine, ne justifie pas un second chemin de
   démarrage à maintenir.
4. **Windows** : binaire signé ou compilable, sans dépendance CUDA exotique.

Tant que ces quatre points ne sont pas tranchés, `llama-server` reste le seul moteur
du mode Showcase, et Qwen4 reste étiqueté « modèle de démonstration » (mesuré :
32,7 Go pour 8 Go de VRAM, `oversized: true` dans `/api/engine/status`).

### U6e-3 — Le message de confidentialité, sous condition de vérité

Argument de vente demandé : « 100 % local, 100 % privé — vos données ne quittent
jamais votre machine. »

La phrase est vraie **seulement** quand aucun fournisseur distant n'est configuré et
qu'aucune bascule cloud n'est autorisée. Aujourd'hui, ce n'est pas garanti : un
`config.toml` peut contenir une clé DeepSeek, et `UH_ALLOW_REMOTE_FALLBACK` peut
autoriser la bascule. Afficher la phrase dans cet état serait un mensonge — et c'est
exactement le genre de promesse qu'un client vérifie.

Règle d'implémentation, donc :
- l'interface lit l'état réel (`/api/providers` : au moins un fournisseur distant
  configuré ? `/api/router/settings` : bascule cloud autorisée ?) ;
- état local pur → la phrase s'affiche, avec la preuve à côté : liste des
  fournisseurs actifs, tous locaux ;
- un fournisseur distant existe ou la bascule est ouverte → l'interface dit
  l'inverse : « ce tour peut sortir de la machine », et nomme le fournisseur.

Un test doit tenir les deux branches : la phrase n'apparaît jamais avec un
fournisseur distant configuré.

### Règles de ce lot

- Rien n'est codé avant la fin de la stabilisation UX (voir plus haut).
- Aucune affirmation de performance d'un tiers n'entre dans l'interface sans une
  mesure locale tracée (SHA de l'arbre, commande, sortie).
- Le message de confidentialité est une **promesse vérifiable**, pas un slogan.

### U6e-4 — Mesure du 15/12 : le Qwen4 local n'est pas chargeable en l'état

**Statut : mesure tracée, chargement impossible ; `SECONDS_PER_GB` inchangé.**

- Commande (identique à `engine.start`) : `C:\Models\llama\llama-server.exe -m C:\Models\qwen4\ngram\Qwen4-35B-A3B-ngram-Q8_0.gguf --host 127.0.0.1 --port 8000` — build `1.1.1-dev` (commit `ade310008`).
- Fichier : 21 760 487 616 octets (20,27 Gio), sha256 `537fac733dd303202d4d13e517fd27eb0726b4e6452a45ae6540fa5db067ba0e`.
- Résultat mesuré le 2026-12-15 vers 00:43 : **échec de chargement en 0,24 s**, code de sortie non nul ; journal : `llama_model_load: error loading model: illegal split file idx: 1 ... model must be loaded with the first split`. Le fichier est un fragment de modèle scindé ; le premier fragment n'est pas sur le disque.
- Conséquence : aucune durée de chargement ni débit tok/s n'est mesurable ici. Aucun chiffre de performance n'entre dans l'interface ; le « budget 203 s » du panneau est le budget **calculé** par `start_budget()` (10 s/Go, plancher 120 s, plafond 900 s), pas une durée mesurée.
- Garde-fou livré avec cette mesure : `engine.start()` distingue un enfant mort avant d'être prêt (`reason="start_exited"`, code de sortie + durée réelle + dernière ligne du journal) d'un vrai dépassement de budget (`start_timeout`, 504).
- Pour clore T12 : récupérer le premier fragment (`*-00001-of-0000N.gguf`), relancer la même commande, relever durée démarrage→`/health`, tok/s (`/completion`), RAM et VRAM au pic ; ajuster `SECONDS_PER_GB` seulement si la mesure dépasse le budget.
- Règle produit (15/12) : Qwen4 reste une **option avancée manuelle** — moteur vLLM/llama-server **externe**, non fourni ni démarré par UH, exigence ≥ 40 Go de poids FP8 + table N-gram, **jamais pré-sélectionné**. Il n'apparaît dans le sélecteur que si `/health` ou `/v1/models` répond réellement sur son port ; sinon il est masqué (plus de `WinError 10061` au premier tour).

## Lot U6f — Bouton « Charger <tag> » et panneau Machine (livré, PR #153)

**Statut : TERMINÉ — fusionné sur `main` (squash `6a81a38`, PR #153, 15 fichiers).**

Ce qui est livré :

- **Bouton « Charger <tag> »** (`uh/web/static/machine.js`) : visible quand Ollama
  répond, qu'aucun `.gguf` n'est configuré et qu'un tag local est sélectionné ; il
  envoie `{"model": tag, "provider": "ollama", "confirm": true}` à
  `/api/engine/start`, affiche « Chargement… » puis la durée mesurée côté interface.
  `start.disabled = !llama.configured` reste inchangé : « Démarrer le moteur local »
  est réservé à `llama-server`.
- **Panneau Machine stabilisé** : un rendu ou un scan périmé n'écrase plus le contenu
  courant ; les erreurs d'action persistent jusqu'à fermeture ; les actions
  concurrentes sur les modèles sont verrouillées pendant un chargement.
- **Démarrage moteur lisible** : budget annoncé avant le clic (`start_budget()` :
  10 s/Go, plancher 120 s, plafond 900 s), chrono et paliers pendant l'attente, chemin
  du journal et bouton « Arrêter » avec timer possédé par l'appel de démarrage.
  `engine.start()` distingue `start_exited` (503 : code, durée réelle, dernière ligne
  du journal) de `start_timeout` (504).
- **Lecture de carte hors boucle asyncio** : `_card_reading_off_loop` exécute la sonde
  dans `asyncio.to_thread`, le cockpit `127.0.0.1` reste réactif. La taille complète
  des modèles Ollama résidents (`/api/ps`) est exposée (`size_gb`, `oversized`) et
  nommée dans le panneau et la phrase d'attente (« trop gros pour la carte —
  débordement RAM inévitable ») au lieu de promettre que libérer la VRAM suffira.
- **Preuves** : suite unitaire complète `3047 passed, 4 skipped` (mesurée sur
  `f34265d`, arbre identique à `6a81a38`), e2e `test_engine_panel_resilience.py`
  `8 passed` et `test_engine_charge_button.py` via `FakeOllama`, `ruff` et `mypy`
  (101 fichiers) verts, `node --check` OK.

Reste ouvert hors de ce lot : **T12** — mesurer le vrai chargement du Qwen4 quand le
premier fragment GGUF scindé sera récupéré (`U6e-4`).

---

## Architecture v2 et gouvernance de performance (retours r/LLMDevs, 2026-12)

Quatre règles d'architecture tirées des retours techniques de la communauté, à appliquer **avant** toute décision de migration de langage :

1. **Déporter le travail synchrone hors de la boucle `asyncio` avant de juger Python.** Les ralentissements perçus viennent des appels synchrones et du parsing de grosses sorties d'outils sur la boucle d'événements, non du GIL pendant l'attente LLM. Tout parsing lourd, diffing ou sonde matérielle passe par `asyncio.to_thread` (cf. `_card_reading_off_loop`).
2. **Benchmark comparatif 10 sessions (outil trivial vs sortie multi-Mo).** Mesurer la latence p95 de l'appel à l'exécution sur 10 sessions parallèles avec un outil léger (`echo`) puis avec une sortie de plusieurs Mo, afin de séparer objectivement le coût de création de sous-processus du travail CPU sur la boucle.
3. **Plafonds de sortie et timeouts inscrits dans le contrat filaire `uh-uhb`.** Le répertoire de travail explicite, le délai maximal d'exécution et la troncature stricte de `stdout`/`stderr` sont appliqués dans le protocole serveur UHB, jamais délégués à l'interface.
4. **Migration Rust derrière la frontière de processus, sans PyO3.** Le futur cœur Rust remplacera uniquement le démon **UHB** derrière le contrat filaire versionné `uh-uhb` (HTTP loopback / stdio) pour livrer un binaire statique unique sans embarquer de runtime Python.

---

## Lot Web — Cockpit vocal et mode plein écran (branche `feat/web-voice-cockpit`, en validation)

**Statut : codé et prouvé sur branche dédiée — en attente de relecture (PR brouillon) et
du GO de l'opérateur avant fusion. La 1.11.3 part de `main` sans ce lot ; la voix vise la
1.12.0.** (Ne pas lire ce lot comme livré : seule la fusion et la release le rendent
visible dans la fenêtre installée.)

Contrat du lot :

- **Ouverture** : bouton micro/onde `#voice-open` dans la barre de composition, juste
  après « Joindre des fichiers », qui ouvre une **modale indépendante** `#voice-cockpit`
  (même structure que `#plus-menu` : fond `rgba(8,10,14,0.72)`, titre, croix, anneau de
  focus 2 px, piège de tabulation, `Échap`).
- **Plein écran** : bouton `#voice-fullscreen` (ou `F11` dans la modale) qui étend la
  fenêtre à tout l'écran (`.voice-cockpit.voice-full`, `100vw × 100dvh`) ; `Échap` réduit
  d'abord, puis ferme. La vague et le fil de discussion restent visibles ensemble.
- **Deux modes visuels commutables** (`#voice-mode-bubble` / `#voice-mode-curve`) :
  *Bulle vocale* (anneaux organiques) et *Courbe synthétique* (oscilloscope + spectre),
  dessinés en Canvas 2D haute densité (`devicePixelRatio` plafonné à 2, 60 FPS),
  émeraude `#2dd4bf` pour la voix utilisateur (`AnalyserNode` sur `getUserMedia`), dorée
  `#fdc502` pendant le flux de tokens et la voix de l'IA. Sous-titre masquable
  (`#voice-caption-toggle`) pour la « bulle pure ».
- **Conversation mains libres** : `SpeechRecognition` (fr-FR, continu) affiche l'interim
  dans `#voice-preview` et **envoie automatiquement** la phrase finale par la porte
  unique du composer (`submitComposer`) ; boutons *Envoyer maintenant* (`#voice-send`),
  *Muet / Reprendre* (`#voice-mute`) et *Stop* (`#voice-stop`, coupe `speechSynthesis` et
  le tour). Interrupteur *Voix de l'IA* (`#voice-tts`, `speechSynthesis` locale, phrase
  par phrase, choix mémorisé dans `localStorage`).
- **Repli propre** : sans `SpeechRecognition` ou micro refusé, un message français dans
  `#voice-status` et le chat texte reste utilisable. Aucune dépendance externe, aucun
  CDN, CSP inchangée (`script-src 'self'`, `style-src 'self'`), module MIT original
  (`uh/web/static/voice.js`, ~1000 lignes) sans copie de `kopiro/siriwave`.
- **Vie privée (relecture)** : `SpeechRecognition` envoie l'audio du micro aux serveurs
  de Google/Microsoft, hors de la politique audio serveur. Ajouté : panneau de
  consentement explicite avant le premier usage (`#voice-consent`, mémorisé dans
  `localStorage uh.voicecockpit.stt-consent` ; refuser laisse le chat texte et la dictée
  du composer intacts ; lien « Retirer mon accord » `#voice-consent-reset` qui efface
  l'accord et redemande le consentement au prochain *Parler*) ; **fail-closed** : tant que
  `/api/status` n'a pas répondu, l'état est inconnu et *Parler* reste désactivé
  (« Vérification du mode local… ») ; `/api/status` expose `remote_locked` et, quand
  `--local-only` / `UH_ALLOW_REMOTE=0` est actif, `#voice-talk` est désactivé et la
  reconnaissance ne démarre jamais (même forcée). Micro coupé à la fermeture, sur
  *Stop* et au `pagehide`. Envoi vocal par `sendMessage(text)` sans écraser le
  brouillon du composer ; verrou d'envoi automatique (une phrase finale = un tour,
  phrase répétée dans les 2,5 s ignorée).
- **Fils touchés** : `uh/web/static/voice.js` (nouveau), `index.html`, `style.css`,
  `app.js` (import, instance, `setLocalLock`, `onToken` / `onAnswerDone` / `onTurnEnd`),
  `uh/web/app.py` (`remote_locked` dans `/api/status`), `tests/_static_source.py`,
  `tests/test_static_modules.py`, `tests/test_web_voice_cockpit.py` (nouveau),
  `tests/e2e/test_voice_cockpit.py` (nouveau), `docs/API.md`, `docs/WEB_DESIGN.md`,
  `CHANGELOG.md` (`[Unreleased]`), captures `docs/assets/voice-cockpit/`.
- **Preuves** : `node --check` sur `voice.js` et `app.js`, `tests/test_web_voice_cockpit.py`
  (14 tests source, verrou `/api/status` compris) + `test_static_modules.py` + `test_web_api_docs.py`
  + `test_web_french_ui.py` + `test_web_layout.py` + `test_web_ux.py` = 109 passed ;
  `tests/e2e/test_voice_cockpit.py` = 19 passed (ouverture, modes, plein écran + fil,
  Échap, envoi auto sur phrase finale, Envoyer maintenant, Stop, Voix de l'IA, sous-titre,
  repli sans reconnaissance, micro refusé, consentement refusé/accepté/mémorisé/retiré,
  verrou local-only, fail-closed avant `/api/status`, brouillon préservé, phrase répétée
  envoyée une fois, micro coupé par Stop et par la fermeture). Captures :
  `docs/assets/voice-cockpit/01…09*.png`.
- **Décision de version (relecture)** : la 1.11.3 part de `main` **sans** ce lot ; la voix
  vise la 1.12.0 après relecture hunk par hunk sur la PR brouillon. Rien n'est poussé
  sans `UH_PUSH_OK=1` posé par l'opérateur.
- **Reste avant fusion** : PR brouillon ouverte (push opérateur), relecture, CI verte,
  GO explicite, puis release 1.12.0.

---

## VS — UH Visual Studio, moteur de création visuelle (chantier architectural, ouvert 2026-12-23)

**Statut : PLANNED — spécification technique finalisée, audit d'intégration VS-0 réalisé
(lecture seule, 2026-12-23). Aucun code écrit, aucun lot ouvert.** Ce n'est pas une petite
fonctionnalité : c'est un sous-système de production visuelle, indépendant de P0-5 et des
lots UX, qui touche UH et UHB et se livre lot par lot.

**Objectif.** Un atelier complet de création visuelle dans UH : génération locale et
distante, retouche, conservation persistante des productions, et affichage synchronisé avec
la voix du cockpit (VS-7). L'opérateur décrit une image ; UH pilote, UHB autorise et
orchestre, un moteur externe exécute, les productions vivent dans une bibliothèque.

### Décisions validées

- **Moteur BOTH** : local et distant, routage automatique fail-closed.
- **Matériel MIXED** : détection CPU / NVIDIA / AMD / capacité distante, sans dépendre d'un GPU.
- **Fournisseurs MULTIPLE** : ComfyUI local en référence, AUTOMATIC1111 en compatibilité,
  fal et Replicate candidats distants, derrière un contrat `ImageProvider` unique.
- **Stockage CUSTOM** : bibliothèque configurable, indépendante de `$UH_HOME` et de
  `~/.uhb/runs` ; déplacement transactionnel.
- **Fonctionnalités FULL** : créer, retoucher (img2img, inpainting, outpainting, upscale,
  variantes), galerie.
- **Matplotlib reste indépendant** : moteur des graphiques et visualisations techniques,
  jamais détourné en illustration photoréaliste.

### Ce que VS-0 a établi (à réutiliser, pas à réinventer)

| Besoin VS | Base existante |
| --- | --- |
| Détection matérielle | `uh/hardware.py` (RAM, cœurs, GPU, VRAM, `detect`, `classify`) + `uhb/core/memory_envelope.py` (`detect_free_vram_mb`, `estimate_required_vram_mb`, calibré RTX 3070 Ti 8 Go) |
| Patron « choix + raison » | `uh/voice_plan.py` (`choose_voice_engines`, `plan_for_home`) |
| Artefacts image | `uh/images.py` (MIME sniffé, SSRF, bornes **2 Mio / 4 images / 1600 px**), `uh/artifacts.py` (provenance serveur, keep/trash) |
| Cycle de vie des runs | `uhb/runs.py` (manifeste, archive `brain-runs.git`, `index.jsonl`, restore, prune) + proxy `uh/uhb_runs.py` |
| Permissions | un seul axe côté UHB : la liste `tools` du mode (`uhb/tools/catalog.py`) ; `uh/effects.py` côté UH |
| Événements | SSE existant (`tool_call`, `tool_result`, `approval`, `artifacts`, `answer`…) |
| Voix | `/api/audio/*`, `/api/voice/*`, cockpit vocal déjà en validation sur branche dédiée |
| Secrets | `uh/keys.py` |

Quatre composants neufs seulement : **registre de fournisseurs**, **adaptateurs**,
**bibliothèque/registre visuel**, et le **gestionnaire de jobs visuels** (`visual_jobs`,
distinct de `uhb/runs.py` ; ce dernier reste le cycle de vie de `execute_code`). Les
images circulent par **référence d'artefact et URL
d'aperçu locale**, pas par data URL : les bornes actuelles de `uh/images.py` (2 Mio) ne
tiennent pas un PNG 1536×1024 ni un upscale ×4.

### Lots

| Lot | Contenu | Estimation |
| --- | --- | --- |
| **VS-0** | Audit d'intégration UH/UHB, lecture seule — **réalisé 2026-12-23** | 1–2 j |
| **VS-1** | Socle local : extension de `uh/hardware.py` (et de `uhb/core/memory_envelope.py` côté UHB — pas de second détecteur), contrat `ImageProvider`, adaptateur ComfyUI, premier job asynchrone, artefact PNG par référence | 3–5 j |
| **VS-2** | Fournisseurs multiples : fal, Replicate, secrets (`credential_ref`), routage local/cloud, quotas et budget | 4–6 j |
| **VS-3** | Stockage CUSTOM : bibliothèque, index, SHA-256, intégrité, déplacement transactionnel, reprise | 3–5 j |
| **VS-4** | Interface Visual Studio : Créer / Galerie / Moteurs / Stockage, progression des jobs, carte d'image unique par production (lien `tool_call_id ↔ job_id ↔ artifact_id`) | 4–6 j |
| **VS-5** | Retouche FULL : img2img, inpainting, outpainting, upscale, variantes, filiation | 5–8 j |
| **VS-6** | Durcissement : AUTOMATIC1111, tests sécurité/charge/reprise, doc d'installation et de diagnostic, Windows + Linux | 3–5 j |
| **VS-7** | Voice & Visual Cockpit Synchronization : la voix et l'écran consomment le **même** flux d'événements ; identifiants communs `turn_id / message_id / tool_call_id / artifact_id / audio_segment_id` ; images, graphiques et documents affichés pendant la parole ; interruption et reprise ; non-régression du mode texte | à chiffrer après VS-4 |

**Estimation : 23–37 jours de développement (VS-0 à VS-6), + VS-7 ; jalon calendaire
nettement supérieur** (revues, CI, attentes de runners, corrections de PR, merges).

### Amendements VS-0 à trancher avant de figer les contrats

1. **Permissions** : UHB n'a qu'un axe (liste `tools` du mode). Choisir modes seuls
   (recommandé), ou second axe `required_permissions` assumé et documenté — avant VS-2.
2. **Jobs longs** : `visual_jobs` distinct de `uhb/runs.py` (recommandé), ou état
   supplémentaire dans le manifeste de run.
3. **Stockage** : bibliothèque visuelle distincte de `~/.uh/memory`, de `brain-runs.git` et
   de `uh.db` ; `uh/artifacts.py` garde son rôle (action keep/trash sur une image de run).
4. **Images** : références d'artefacts à URL locale, pas de data URL au-delà des bornes.
5. **Faits externes à vérifier** avant les contrats : API Stability (date de retrait),
   ComfyUI / Comfy API v2, fal, Replicate, licences des modèles. Non vérifiés à ce jour.
6. **Matériel de référence** : RTX 3070 Ti 8 Go → premier profil `local_limited`
   (SDXL 1024² avec offload ou modèle léger), pas 1536×1024 d'emblée.

### Position dans la roadmap

| Chantier | Position |
| --- | --- |
| P0-5 approbations | Priorité actuelle |
| CI et fiabilité (runners macOS, timeouts) | Selon résultats des runs |
| Orchestration intelligente outils/Skills (P3-15) | DONE 2026-12-29 |
| **UH Visual Studio (VS-0 → VS-7)** | **Nouveau chantier architectural** |
| UX et navigation | Lots complémentaires |

### Cycle de livraison obligatoire (par lot, UH et UHB séparément)

Worktree dédié → tests rouges puis verts → revue du diff → ruff, format, mypy, contrôles
frontend → suite complète selon périmètre → **GO commit** → **GO push** → PR autorisée → CI
complète et revue → **GO merge** → roadmap et changelog à jour. Aucun lot n'est « terminé »
avant merge et validation ; une PR ouverte n'est pas une livraison ; aucun changement de
version ni publication sans GO distinct. Le contrat de fil `uh-uhb` (WIRE 1.x) ne reçoit que
des ajouts mineurs ; `APPROVAL_POLICY = 2` reste la seule politique d'approbation.
