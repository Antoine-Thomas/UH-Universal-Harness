# `uh web` — HTTP API contract

Read from the running code, not from memory: `tests/test_web_api_docs.py` fails
when a route exists in the app and is missing here, and when an element id used
by `uh/web/static/index.html` is missing from the id list below. Update this file
in the same commit as any route change.

## Transport and trust

| Rule | Value |
| --- | --- |
| Bind | `127.0.0.1:8765` by default; another `--host` is refused unless `--allow-remote` is given |
| Auth | token, generated per process; `/?token=…` sets a `HttpOnly; SameSite=Strict` cookie, `Authorization: Bearer <token>` is also accepted |
| Missing or wrong token | `401 {"detail": "…"}` |
| `Host` header | must be the bind host or loopback, else `400 {"detail": "host not allowed"}` |
| `Origin` header | when present, must match `http://<host>:<port>`, else `400` |
| `Sec-Fetch-Site` | `cross-site` is always `400`; a cookie-authenticated `POST`/`PUT`/`PATCH`/`DELETE` needs `same-origin` (or a matching `Origin`), else `403` |
| Headers on every response | `Content-Security-Policy: default-src 'none'; …` (no `unsafe-inline`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` |
| OpenAPI | disabled (`openapi_url=None`, `docs_url=None`) |
| Bodies | never logged; keys never appear in any response |

Error shape is always `{"detail": "<message>"}`. Messages never contain a key,
even when the failing input was one.

### Turn journal

Every chat turn appends one line per event to `$UH_HOME/uh-web.log` (rotated at
1 MB, 3 backups), keyed by a turn id:

```text
2026-11-15 16:04:11 turn turn_start turn=ab12cd34 session=1458-af7d provider=deepseek model=deepseek-flash
2026-11-15 16:04:11 turn tool_start turn=ab12cd34 tool=execute_code
2026-11-15 16:04:15 turn tool_end   turn=ab12cd34 tool=execute_code ms=4210 status=ok
2026-11-15 16:04:16 turn turn_end   turn=ab12cd34 reason=done ms=5120 tools=0
```

`reason` is `done`, `error`, `deadline` (the 10-minute cap) or `stopped`.
The journal never contains a prompt, an answer, a tool argument or a key: only
names, counts, durations and verdicts. It exists to answer "why did my turn never
come back", which nothing else in the product could.

## Routes

| Method | Path | Body / query | Response |
| --- | --- | --- | --- |
| GET | `/` | `?token=` | HTML page (sets the cookie when the token matches) |
| GET | `/static/*` | — | the three interface files (or `--static-dir`) |
| GET | `/healthz` | — | `{app: "uh", version}` — **unauthenticated on purpose**: it is how a second `uh web` recognises the instance already holding the port instead of silently serving another copy on the next one. Carries no secret |
| GET | `/favicon.ico` | — | `204`, empty. The page declares its icon as a data URI; this route answers the request a browser makes anyway (bookmark bar, "add to home screen") without a 404 in the console |
| GET | `/apple-touch-icon.png` | — | `204`, empty — same rule as `/favicon.ico` |
| GET | `/apple-touch-icon-precomposed.png` | — | `204`, empty — same rule as `/favicon.ico` |
| GET | `/api/status?session_id=` | — | `{version, provider, model, provider_error, sessions, store, schema_version, terminal, workspace, remote_locked}` — le couple `provider`/`model` est celui de la **session** quand `session_id` est fourni, sinon le défaut global (Porte B : l'en-tête annonçait le défaut pendant qu'une session tournait sur un autre modèle) ; `remote_locked` est l'interrupteur global `--local-only` / `UH_ALLOW_REMOTE=0` (relu à chaque appel) |
| GET | `/api/commands` | — | `{commands: [{name, aliases, help, help_fr, args, group}]}` |
| GET | `/api/sessions` | `?limit=` | `{sessions: [{…, short_id}]}` |
| POST | `/api/sessions` | `{title?}` | `{session: {…, short_id}}` |
| DELETE | `/api/sessions/{session_id}` | — | `{deleted, id, files_removed}` — messages cascade, uploads are removed from disk · `404` |
| PATCH | `/api/sessions/{session_id}` | `{title}` and/or `{folder}` and/or `{settings}` and/or `{role}` | `{id, title, folder, role, session}` · `400` empty body · `404`. `role` is a preset id (the posture is resolved server-side) or `{id: "custom", label, posture}`, bounded to 60 / 800 characters; `null` clears it |
| GET | `/api/roles` | — | `{presets: [{id, label}], none}` — labels only: the posture text never reaches the browser |
| GET | `/api/folders` | — | `{folders: [{name, count}]}` — folders are metadata values, so a folder with no session does not exist |
| PATCH | `/api/folders/{name}` | `{name}` | `{name, previous, moved}` · `400` empty/unchanged/contains `/` · `404` unknown folder |
| DELETE | `/api/folders/{name}` | — | `{deleted, unfiled}` — the sessions are kept, unfiled · `404` |
| POST | `/api/sessions/{session_id}/upload?name=<file>` | raw bytes as the body (no multipart) | `{attachment: {name, path, size, kind, status, note}}` · `400` empty/refused · `413` over 20 MB |
| DELETE | `/api/sessions/{session_id}/messages/{message_id}` | — | `{deleted, session_id, remaining}` · `404` (unknown session or message) |
| GET | `/api/sessions/{session_id}/messages` | `?limit=` | `{session, messages, provider, model}` · `404` |
| POST | `/api/artifacts/action` | `{source: {path \| run_dir+relative}, action: keep\|trash\|rate, vote?: up\|down, comment?, session_id?, message_id?, index?}` | `{action, kept\|trashed\|rated, …}` · `400` refusé : fichier hors du dossier `runs`, disparu, ou action inconnue. Le fichier est résolu côté serveur et doit vivre sous `~/.uhb/runs` (`uh/artifacts.py`) : le corps de la requête ne peut viser aucun autre fichier |
| GET | `/api/artifacts/trash` | — | `{files, root}` — ce que la corbeille contient avant de la vider |
| GET | `/api/media/capabilities?provider=&model=&kind=` | — | `{kinds: {image: [...], video: [...], audio: [...], document: [...]}, budget_bytes, max_side, ffmpeg, video: {supported, keyframes, reason}, model?, vision_candidates?}` — P1-14 : les extensions acceptées par nature, le budget d'image envoyée, et ce que le modèle **actif** peut réellement lire (`capable`, `loss`, `source`, `verified`) ; `video` dit si ffmpeg et ffprobe permettent d'extraire `keyframes` images clés (jamais la vidéo entière) et pourquoi sinon |
| GET | `/api/media/thumb?url=&session=` | — | octets de la vignette distante (`image/png`, `image/jpeg`, `image/webp` ou `image/gif`) · `400` refus motivé (hôte hors liste, schéma, port, redirection, format, taille) · `429` au-delà de 30 vignettes/minute ou 300/heure **par session**. Le serveur résout le nom, refuse toute adresse non publique, épingle la connexion sur l'IP résolue (`Host` + `sni_hostname`), ne suit aucune redirection, plafonne le corps à 2 Mo et décide du type par les **magic bytes** (`uh/media_proxy.py`) ; cache disque 64 Mo FIFO sous `$UH_HOME/media-cache`. La CSP reste `img-src 'self' data:` — la page ne demande jamais l'image à un tiers |
| GET | `/api/link/preview?url=&session=&origin=` | — | `{url, final_url, host, title, description, image, icon, redirects, robots, notes}` — cinq champs, coupés côté serveur (titre 200, description 400, adresses 2000, notes 4×200) · `403` si les aperçus sont désactivés, si l'origine est inconnue, ou si une provenance `tool`/`operator` n'est **pas** prouvée par un message de la session · `400` refus motivé du module (adresse non publique, robots.txt interdit, page trop lourde, délai total) · `429` au-delà de 30 aperçus/minute par session. `origin` : `click` (le consentement), `tool` (l'URL doit figurer dans un résultat d'outil de cette session), `operator` (dans un message de l'opérateur) |
| GET | `/api/link/image?url=&session=` | — | octets de l'image d'aperçu (`image/png`, `image/jpeg`, `image/webp` ou `image/gif`, décidé par les **octets**) · `400` refus motivé (SVG refusé, plus de 2 Mo, adresse non publique, redirection refusée) · `403` interrupteur fermé · `429` même budget que les aperçus. Mêmes gardes que l'aperçu : DNS résolu, IP épinglée, redirections revalidées, sans cookie ; cache borné propre (`$UH_HOME/link-image-cache`), `nosniff` + CSP `default-src 'none'; sandbox`. Pourquoi une route à part de `/api/media/thumb` : l'`og:image` d'un article vient du site de l'article, que la liste de quatre hôtes refuserait |
| GET | `/api/link/settings` | — | `{enabled, sentence}` — l'état de l'interrupteur « Aperçus de liens », **fermé par défaut**, et la phrase affichée à la première activation |
| POST | `/api/link/settings` | `{"enabled": bool}` | `{enabled, sentence}` — écrit `$UH_HOME/link-previews.toml` · `400` si `enabled` n'est pas un booléen. POST : le middleware exige la preuve d'origine |
| GET | `/api/media/video?url=&session=` | — | `{kind: "video", title, channel, channel_url, thumb, page, description, has_description}` — carte YouTube par **oEmbed**, sans clé · `400` adresse refusée (hôte exact exigé) ou vidéo non publique · `429` même budget que les vignettes. `has_description: false` : la description complète demande une clé YouTube Data, et la carte le dit ; la miniature passe par `/api/media/thumb`, **aucun iframe** (la CSP reste `default-src 'none'`) |
| GET | `/api/models/vision` | — | `{candidates: [{provider, model, modalities, context, tools}], total}` — les modèles **configurés** qui lisent une image, capacité mesurée auprès du fournisseur (jamais déduite du nom) |
| GET | `/api/audio/capabilities` | — | `{engines: [{name, label, kind, clones, stt, tts, available, reason}], tts, stt, ffmpeg}` — chaque moteur dit pourquoi il ne peut pas tourner (P1-15) |
| POST | `/api/audio/transcribe?session_id=&name=&language=` | **octets audio bruts** dans le corps (pas de multipart : pas de `python-multipart`) | `{text, engine, clip}` · `503` aucun moteur : le détail nomme chaque tentative. Le texte rendu entre dans le fil comme un message `user` ordinaire — aucun champ audio n'est stocké |
| GET | `/api/voice/plan?profile=auto\|local\|cloud` | — | Plan vocal : `{profile, stt, tts, network_allowed, install[], machine{}, installation[], versions{}, python_executable}` — `python_executable` est l'interpréteur **du serveur** : toute commande `pip` du plan le nomme (`"<exe>" -m pip install …`). Décision pure (`uh.voice_plan`) : aucun moteur cloud sans clé, aucun appel réseau, aucune installation |
| POST | `/api/voice/install-gpu` | `{confirm: true}` | `{ok, installed, output, command, verification{ok, cuda, steps[]}}` · `400` sans `confirm`. Installe les deux wheels NVIDIA **épinglés** dans l'interpréteur du serveur (`--no-deps`), puis **vérifie** par un chargement réel : DLL, `ctranslate2.get_cuda_device_count()`, transcription courte. Un échec rend `ok:false` avec l'étape fautive — la dictée reste sur CPU |
| POST | `/api/voice/bench` | `{confirm: true}` | `{ok, gpu_wins, reason, cpu{...}, gpu{...}, vram…}` · `400` sans `confirm`. Mesure le même échantillon de 10 s en CPU `int8` puis GPU `int8_float16`, relève la VRAM utilisée, et écrit le verdict dans `$UH_HOME/voice-bench.json` : le plan ne passe sur GPU que si ce fichier dit qu'il gagne nettement |
| POST | `/api/voice/install` | `{target: "faster-whisper", confirm: true}` | `{ok, output, command, version}` · `400` sans `confirm`, cible inconnue. Exécute **uniquement** l'installation de la dictée locale, après le clic ; rien ne part d'un rechargement |
| POST | `/api/audio/speak` | `{text, session_id?, voice?, reference?}` | `{kind, source: {path, root: "uploads"}, url, name, mime, bytes, seconds, sha256, engine}` · `400` texte vide ou référence hors des envois · `503` aucun moteur (détail par tentative). Les octets vont dans `$UH_HOME/uploads/<session>/audio/` : le fil ne garde qu'une référence |
| GET | `/api/audio/policy` | — | `{policy, choices, consent_line, calls}` : la politique de voix cloud (« demander » par défaut), les trois valeurs admises, la ligne d'accord à afficher avant un appel, et le compteur d'appels cloud réels |
| POST | `/api/audio/policy` | `{policy: "ask"|"never"|"always"}` | `{policy, file}` · `400` valeur inconnue. Écrit `$UH_HOME/voice.toml` (trois mots, aucun secret) ; le client ne touche jamais le fichier |
| POST | `/api/audio/plan` | `{text, limit?, max_parts?}` | `{parts, count, total_chars, part_limit, truncated, delay_seconds}` · `400` texte vide ou trop long (le détail donne le nombre de morceaux et la limite). Découpe **sans jamais tronquer** : 2 000 caractères par morceau, 12 morceaux au plus, et le délai est celui du dernier morceau (60 s + 0,06 s/car., plafonné à 300 s) |
| GET | `/api/audio/file?path=` | — | le clip (`audio/wav`), chemin résolu **sous `$UH_HOME/uploads`** uniquement · `404` hors racine ou disparu · `400` extension non audio |
| POST | `/api/artifacts/trash/empty` | — | `{action: empty_trash, removed, memory_forgotten}` — ne touche jamais un dossier de run ; vider la corbeille **oublie** aussi les entrées mémoire des fichiers qu'elle contenait (P1-13) |
| GET | `/api/projects?session_id=` | — | `{ok, current, root, projects: [{path, name, label?, branch, porcelain, dirty, ahead, behind, last_commit, ok, reason, reason_code, current}]}` — `porcelain` est la sortie **brute** de `git status --porcelain=v1 -b` : c'est elle que la Porte D (D-4) compare octet pour octet au terminal · `reason_code` vaut `not_a_repo` (dossier hors dépôt git), `git_failed` (git a refusé) ou `""` |
| POST | `/api/projects/add` | `{path, label?}` | `{ok, project}` — refusé en 400 si le dossier n'est pas un dépôt (`git rev-parse --show-toplevel`) ou sort de `projects.root` |
| POST | `/api/projects/switch` | `{path, session_id?}` | `{ok, workspace, session_id}` — le workspace est **par session** (`sessions.metadata["workspace"]`), donc aucune autre conversation ne bouge (D-5) ; 403 hors registre / `projects.root` · `409` workspace verrouillé (`POST /api/workspaces/lock`) |
| GET | `/api/workspaces?session_id=` | — | `{ok, workspaces: [{path, label, added}], locked, path, active}` — registre `$UH_HOME/allowed_workspaces.json` (écrit par le panneau Projets, jamais `config.toml`), relu avec la même politique qu'à l'écriture ; `locked`/`path` = verrou du workspace actif, `active` = workspace de la session |
| POST | `/api/workspaces/allow` | `{path}` | `{ok, path, added, covered_by?, workspaces}` — `Path.resolve(strict=True)` : `400` chemin vide, introuvable ou pas un dossier · `403` dossier protégé (système, `$UH_HOME`, `~`, `~/.ssh` et ses sous-dossiers, racine de disque, `~/Desktop`/`~/Documents`/`~/Downloads`/`~/uh-workspace` eux-mêmes) · un sous-dossier d'une racine déjà autorisée rend `added: false` avec `covered_by` · enregistré dans `$UH_HOME/allowed_workspaces.json` (écriture atomique), pris en compte par `sandbox.configured_paths()` au tour suivant, sans redémarrage |
| DELETE | `/api/workspaces/allow?path=` | — | `{ok, removed, workspaces}` — retire une entrée par son chemin enregistré (sans exiger qu'il existe encore) · `400` chemin vide |
| POST | `/api/workspaces/lock` | `{locked: bool, path?, session_id?}` | `{ok, locked, path}` — fige (ou libère) le workspace actif de la session : `locked: true` écrit `locked_path` dans `allowed_workspaces.json`, puis `POST /api/projects/switch` rend `409` et `/workspace <path>` est refusé (chat web et CLI) · `400` `locked` non booléen, ou `path` qui n'est pas le workspace actif · `500` écriture impossible |
| GET | `/api/fs/list?path=&limit=` | — | `{path, name, workspace, parent, chain: [{name, path}], entries: [{name, path, kind, size, mtime, ext}], total, truncated}` — `path` vide = le workspace. Lecture **seule**, bornée aux racines de `FileToolset` : `403` sur `~/.uh` (`refused: … inside the UH configuration folder`), sur un chemin hors workspace et sur un lien qui en sort ; `400` si ce n'est pas un dossier. `chain` vient du serveur : le fil d'Ariane ne devine aucun séparateur |
| GET | `/api/fs/stat?path=` | — | `{path, name, kind, size, mtime, ext, symlink}` · `403` refusé (mêmes règles) · `404` disparu |
| GET | `/api/fs/preview?path=&max_bytes=` | — | `{kind: text, text, bytes, truncated}` · `{kind: image, data_url, bytes}` (PNG/JPEG/GIF/WebP/BMP/SVG, `413` au-delà de 8 Mio) · `{kind: pdf, readable: true, text}` ou `readable: false, reason` quand `pypdf` manque — un PDF n'est jamais annoncé lu sans l'avoir été · `{kind: binary, reason}` · `403` refusé. Texte borné à 200 000 o par défaut, 1 Mio au maximum |
| GET | `/api/fs/raw?path=` | — | les octets, toujours `application/octet-stream` + `attachment` (un SVG servi affichable serait du script depuis notre origine) ; `413` au-delà de `attachments.MAX_BYTES` · `403` refusé. C'est la source du bouton « Attacher au tour », qui repart ensuite par l'upload normal |
| GET | `/api/git/log?path=&session_id=&limit=&offset=` | — | `{ok, commits: [{sha, short, author, date, subject}], limit, offset, has_more, path}` — paginé (une ligne de plus demandée à git pour savoir s'il en reste) ; dépôt sans commit ⇒ `commits: []` avec `reason`, pas une erreur. Lecture seule, `403` si `path` n'est pas le workspace de la session |
| GET | `/api/git/diff?path=&session_id=&file=&staged=` | — | `{ok, file, staged, diff, bytes, truncated, reason}` — sortie de `git diff --no-color --ignore-space-at-eol` (l'espaces de fin ne font pas un diff), tronquée à 200 000 caractères · `400` fichier hors dépôt |
| POST | `/api/git/stage` | `{path?, session_id?, files: [...]}` | `{ok, staged: [...], project}` — `git add` sur des chemins RELATIFS au dépôt ; `400` chemin absolu, `..` hors dépôt, fichier vide · `403` si le dépôt n'est pas le dépôt actif, ou s'il n'est ni enregistré ni sous `projects.root` |
| POST | `/api/git/unstage` | `{path?, session_id?, files: [...]}` | `{ok, unstaged: [...], project}` — `git reset HEAD --` (repli `git rm --cached` sur un dépôt sans commit) ; mêmes bornes que `stage` |
| POST | `/api/git/commit` | `{path?, session_id?, message}` | `{ok, sha, short, message, project}` — message **obligatoire** (`400` s'il est vide), les hooks du dépôt tournent (aucun `--no-verify`), et **aucune route ne pousse** |
| POST | `/api/git/init` | `{path?, session_id?}` | `{ok, path, branch: "main", created, committed: false, project}` — `git init -b main` (repli `git init` + `git symbolic-ref HEAD refs/heads/main` pour git < 2.28), **sans commit, sans remote, sans push**, puis enregistrement dans `projects.json` · seul le workspace actif de la session est accepté (`403` sinon) · `403` dossier protégé (système, `$UH_HOME`, `~`, `~/.ssh`, racine de disque, `~/Desktop`/`~/Documents`/`~/Downloads` eux-mêmes) ou hors racines autorisées · `409` déjà un dépôt ou à l'intérieur d'un dépôt · `400` chemin invalide |
| GET | `/api/infra?log_lines=` | — | **Lecture seule.** `{ok, at, version, install, services, disk, logs, vram, alerts, read_only, actions_available: []}`. `services` : UH (uptime, port), UHB (état, mode, version, raison avec port et erreur système), Ollama (idem), puis les complémentaires de la roadmap **RAG (`UH_RAG_URL`, défaut `:8200`)**, **SiYuan (`SIYUAN_URL`, défaut `:6806`)**, **MARI (`UH_MARI_URL`, défaut `:55553`)** — sondés par TCP seul, jamais par leur API — et **Docker** (moteur via `docker version`, lecture seule, `reason` = première ligne de l'erreur, `binaire introuvable` si absent). `disk` : taille RÉELLE de `~/.uh` et `~/.uhb/runs` (parcours borné à 2 s, `complete: false` + raison si dépassé), espace libre. `logs` : dernières lignes de `uh-web.log` et `uhb.log`, bornées à 64 kio lues et 200 lignes, **jetons et en-têtes masqués**. `alerts` : `ok`/`warn`/`error` (UHB arrêté, Ollama muet, disque, VRAM, paquet installé au lieu du dépôt, code modifié). Aucune action : rien à arrêter, rien à relancer |
| GET | `/api/schedules` | — | `{ok, tasks: [{id, name, command, every_minutes, enabled, mechanism, trigger_path, created, last_run, last_status, last_detail, next_run, next_reason}], catalog: [{key, label, description, mutating}], mechanism, mechanism_label, platform, system_disabled, **now**, limits}` — `now` est l'**horloge du serveur** (`AAAA-MM-JJTHH:MM:SS`, heure locale, même format que `last_run`/`next_run`) : l'interface s'en sert pour dire « Aujourd'hui » et « Hier », afin qu'un navigateur dans un autre fuseau ne lise pas un passage du jour comme « hier ». Le catalogue est la **liste blanche** : `doctor`, `dream`, `runs-prune` (simulation) |
| POST | `/api/schedules` | `{name, command, every_minutes, enabled?}` | `{ok, task, trigger: {mechanism, path, detail}}` — `command` doit être une clé du catalogue, sinon `400` (`non autorisée`) ; cadence bornée à 5–10080 min, sinon `400` ; même nom = remplacement. Le déclencheur essaie le Planificateur Windows puis replie sur un `.vbs` Startup (`registre` si `UH_SCHEDULE_DISABLE_SYSTEM=1`), sans aucune élévation |
| POST | `/api/schedules/{task_id}/toggle` | — | `{ok, task}` — activer installe le déclencheur, désactiver le retire ; `404` si l'id est inconnu |
| POST | `/api/schedules/{task_id}/run` | — | `{ok, task, detail}` — exécute la tâche MAINTENANT par la même liste blanche, puis enregistre `last_run`/`last_status` ; `404` si inconnue |
| DELETE | `/api/schedules/{task_id}` | — | `{ok, removed, triggers}` — retire le registre et **seulement** les déclencheurs `uh-schedule-<id>.vbs` que nous avons écrits ; `404` si inconnue |
| GET | `/api/extensions` | — | **Gestionnaire d'extensions (D-8).** `{ok, groups: {mcp: [...], skills: [...], uhb: [...]}, counts: {kind: {total, enabled, broken}}, kinds}`. Chaque entrée : `{kind, name, state, enabled, detail, reason, tools}`. `state` : `connected`/`idle`/`failed`/`broken` (MCP), `ready` (skills), `ready`/`unreachable` (UHB). Une extension éteinte reste listée, une extension cassée porte sa raison |
| PATCH | `/api/extensions/{kind}/{name}/enabled` | `{enabled: bool}` | `{ok, kind, name, enabled, hot: true}` — `kind` ∈ `mcp`/`skills`/`uhb` (`400` sinon), nom absent de l'inventaire → `404`, valeur non booléenne → `400`. **Effet à chaud** : la liste d'outils est reconstruite à chaque tour, un serveur MCP éteint n'est même pas démarré ; les skills passent par `skill_prefs.json` |
| POST | `/api/extensions/{kind}/{name}/test` | — | `{ok, kind, name, ok: bool, detail}` — épreuve RÉELLE : handshake MCP (ou sonde HTTP/SSE), lecture du skill, `status()` de UHB. Tester une extension éteinte est permis. Un refus est expliqué (`binaire introuvable`, `handshake échoué`, `aucune instruction`) |
| GET | `/api/runs` | — | proxy de UHB `GET /runs` : `{ok, root, count, bytes, kept, recent, policy}` ; UHB arrêté ⇒ `{ok: false, reason, runs: []}` |
| POST | `/api/runs` | `{action: close\|prune\|restore, run?, keep?, apply?, revision?}` | proxy de UHB `POST /runs` ; `prune` reste une **simulation** sans `apply: true` ; UH ne supprime jamais lui-même |
| GET | `/api/memory` | — | `{entries: [{sha256, kind, path, bytes, source, session, message_id, format, width?, height?, bits?, channels?}], weight: {root, bytes, by_kind, entries}}` — ce que l'opérateur a gardé, en PNG lossless ou FLAC 24 bits (P1-13) |
| GET | `/api/maintenance?session_id=` | — | `{ok, swept: {derived, stale, freed_bytes}, summary: {files, unmentioned, unmentioned_bytes, missing, stale_days}}` — purge des copies préparées et **rapport** des orphelins dans les deux sens (P1-12). Aucune suppression de fichier mentionné |
| POST | `/api/uhb/mode` | `{mode: chat\|dev\|review\|observe}` | `{mode, changed, owned?, connected?}` · `400` mode inconnu ou UHB désactivé · `409` UHB démarré hors de UH (UH ne tue pas un processus qu'il ne possède pas) · `503` redémarrage impossible. Le mode est une propriété du PROCESSUS : le changer redémarre UHB, en `--mode <mode>` |
| POST | `/api/sessions/{session_id}/chat` | `{message, attachments?: [path], skill?: name}` | **SSE stream** (below) · `400` empty message, refused attachment, or unknown skill · `404` · `503` provider unreachable. `skill` names a markdown file from `$UH_HOME/skills` or the shipped `uh/skills`; its instructions ride on the system message for that turn only |
| POST | `/api/sessions/{session_id}/stop` | — | `{stopped: bool, reason?}` · `404` |
| GET | `/api/sessions/{session_id}/decision` | — | `{available, turn: {duration_ms, average_ms, turns}, prompt: {complexity, mode, reason, source, note}, model: {provider, model, served, substituted, chosen}, chain, usage, context: {budget, summarised_exchanges, kept_exchanges, summary}, uhb_consulted, tool_calls, turns}` · `404` unknown session |
| GET | `/api/memory/sources` | — | `{wiki: {available, label, path, notes, reason}, memory, rag, siyuan, sessions}` |
| GET | `/api/memory/wiki` | — | `{available, label, root, notes: [{path, name, size, modified, source}]}` |
| GET | `/api/memory/wiki/{note:path}` | — | `{path, source, size, text}` · `404` unknown or outside the wiki |
| GET | `/api/memory/rag` | — | `{available, queryable, reason, path?, chunks?, documents?, index_mb?, modified?}` — never queryable from UH: UHB has no RAG route |
| GET | `/api/memory/siyuan` | — | `{available: false, configured, reason, url}` — a UHB adapter, no route |
| POST | `/api/memory/rag/reload` | — | `{reloaded, service: {fragments?}, at}` · `409 {error, hint: "start it with: python uhb/services/rag/serveur_rag.py", kind: "service_offline"}` · `502 {error: "UHB unreachable", kind: "uhb_offline"}` |
| GET | `/api/memory/siyuan/blocks` | `?path=&limit=` | `{count, path, blocks: [{id, type, hpath, content}]}` · `400 {kind: "config_missing"}` · `401 {kind: "auth"}` · `502 {kind: "transport"}` |
| GET | `/api/memory/search` | `?q=<text>&limit=` | `{query, hits: [{kind: memory\|wiki\|session, title, path, snippet}]}` · `400` empty q |
| GET | `/api/memory/graph` | — | `{nodes: [{id, label, column, count, unit, state: on\|empty\|off, detail}], edges: [{from, to, label, wired}], wired}` — `state` is about the source (`off` = unreadable), `wired` is about the edge (UH really consults it for a turn) |
| GET | `/api/llm/settings` | `?session_id=` | `{provider, model, support: {provider, model, applied, ignored: [{name, reason}], supports_reasoning}, spec: {key: {kind, min?, max?, step?, choices?, default, label, hint}}, defaults: {enabled, values}, provider_keys}` — the panel draws itself from this; `support` says what the provider will drop |
| GET | `/api/uhb/status` | — | `{connected, version, mode, harness, providers, modes}` · `{connected: false, reason, log?, checkout?}` when UHB is down or disabled |
| GET | `/api/uhb/overview` | — | `{connected, owned, status, modes, tools, errors}`: UHB's `/status`, `/modes` and `/tools` in one answer (a failing part is `null` with its error under `errors`) · `{connected: false, reason}` when UHB is down or disabled |
| POST | `/api/uhb/route` | `{prompt, mode?, complexity?}` | `{mode, complexity, chosen, chain: [{ref, tier, model_id}], reason, allow_paid}` · `400` no prompt · `503` UHB unreachable |
| GET | `/api/dreams` | — | `{dreams: [{stamp, status, tokens, summary, ideas}], daemon: {...}}` |
| GET | `/api/dreams/{stamp}` | — | one dream, including `report`; `404` if unknown |
| DELETE | `/api/dreams/{stamp}` | — | `{deleted}`; `404` if unknown |
| POST | `/api/dreams/{stamp}/archive` | — | `{archived, path}` under `~/.uh/dreams/archived/` |
| POST | `/api/dreams/{stamp}/fulfill?upload=<server>` | — | `{stamp, plan, applied: false, upload}` — writes a plan in `~/.uh/dreams/actions/` **and** in `outputs_dir`; with `upload`, also stores it through that cloud server's upload tool (`{ok, bucket, key}` or `{ok: false, error}`). Applying stays a human decision |
| POST | `/api/dreams/daemon/{action}` | `start` \| `stop` | starts the idle daemon (only on an explicit click) or ends it after the current pass |
| GET | `/api/system/ollama` | — | `{installed, running, models, boost: active\|available\|unavailable, reason, optional: true, url, savings: {local_passes, passes_logged, tokens_saved_estimate, basis}}` — always `200` |
| GET | `/api/engine/status` | — | `{llama: {url, port, running, managed, pid, configured, binary, model, log}, ollama: {url, running}, vram: {measured, total_mb, used_mb, free_mb, total_gb, used_gb, free_gb} \| {measured: false, reason}, gpu_processes, ghost, sentence}` — always `200`; `ghost` is true when no engine answers and the card still reports ≥ 2 GB used; `gpu_processes` (`[{pid, name, used_mb}]`) is filled only when free VRAM is under half the card, and `used_mb` is `null` under WDDM (the driver does not report per-process memory) |
| POST | `/api/engine/start` | `{confirm: true}` | spawns `llama-server` (binary and model from `UH_LLAMA_BINARY`/`UH_LLAMA_MODEL` when set, otherwise the choice stored by `/api/engine/configure`) as a hidden child, redirecting its output to `$UH_HOME/engine.log`; `{state: started\|already_running, ...}`; `403` without `confirm`, `409` when the path does not point to a file, `504` when the server never answers (what was started is stopped) — the wait is 10 s per GB of `.gguf`, floor 120 s, cap 900 s, `UH_LLAMA_START_TIMEOUT` to force it; loopback only |
| POST | `/api/engine/configure` | `{binary, model, confirm: true}` | validates both paths (existing file, `.gguf` for the model, no engine answering) then writes `$UH_HOME/engine.json` (not `config.toml`: the flat writer refuses a file that carries nested tables, and a broken config must not block choosing a model); answers the engine state; `400` without `confirm`, a missing file, `not_gguf`; `409` while an engine answers; loopback only |
| POST | `/api/engine/browse` | `{kind: "binary"\|"model"}` | opens the desktop file dialog **server side** (Tk) and answers `{kind, cancelled: false, path}` or `{kind, cancelled: true}`; writes nothing; `400` for another kind, `409` when a dialog is already open (`already_open`) or no dialog is available (`no_dialog` — type the path instead); loopback only |
| POST | `/api/engine/stop` | `{confirm: true}` | terminates the recorded pid after checking its command line, or a `llama-server` holding port 8000; `{stopped, port_open, ...}`; `400` without `confirm`, `409` for a recycled pid or an unidentified server (nothing is killed); loopback only |
| POST | `/api/engine/free-vram` | `{confirm: true}` | unloads Ollama models through `POST /api/generate {keep_alive: 0}` (never `taskkill` on the service) and stops a llama.cpp server UH can identify; `{unloaded, errors, before, after, ghost, sentence}`; `403` without `confirm`; loopback only |
| GET | `/api/system/capabilities` | — | `{tier, ram_gb, cpu_cores, gpu, os, arch, recommended_model, recommended_budget, local_possible, sentence}` |
| GET | `/api/telemetry` | — | `{generated_at, window_days, usage, system, dreams}` — `usage`: `{days: [{date, local, cloud, turns, estimated}], totals (same keys), outside_window, undated, turns_without_usage, cost: {value: null, reason}}`; `estimated` counts turns recorded before decisions carried an `at`, placed on their session's date; `system`: `{cpu_percent, cores, ram, vram, gpu, platform}` where each probe may be `null`; `dreams`: `{passes, lines, diagnostics}` read from `dreams/schedule.log` |
| GET | `/api/backup` | — | `{backups: [{name, bytes, modified}], dir}` — newest first |
| POST | `/api/backup/export` | — | writes `$UH_HOME/backups/uh_backup_YYYYMMDD_HHMMSS.zip`, returns `{path, name, bytes, files, includes, excludes, wal_checkpoint, created_at}`; `keys.json` is never included |
| GET | `/api/backup/download/{name}` | — | the archive as `application/zip`; `404` for any name outside `$UH_HOME/backups/` |
| POST | `/api/backup/import` | raw body: the zip | restores after snapshotting the current home, returns `{restored, skipped, safety, files, was, restart_required}`; `400` when the archive holds no UH data or a member escapes the home, `413` above 256 MB |
| GET | `/api/skills` | — | `{skills: [{name, title, description, origin, native, path, bytes, modified}], user, native, user_dir, native_dir, native_available}` |
| POST | `/api/skills` | `{title, description, instructions, name?}` | writes `$UH_HOME/skills/<name>.md`, returns `{name, path, bytes, title, description}`; `400` for a missing title/instructions, a name that could escape the folder, or an existing file |
| GET | `/api/tools/catalog` | `?mode=` | `{available: true, tools: [{name, description, parameters, category, execution_type, version, enabled, required_permissions, tags, compatible_modes, available, reason}], count, mode, catalog_version, request_id}` — the catalogue read from UHB, passed through untouched. When UHB is disabled or unreachable: `{available: false, reason: {code, hint}, tools: []}`, never a `500` and never an empty list without a reason |
| GET | `/api/tools/catalog/{name}` | `?mode=` | `{available: true, tool: {…}, count: 1, mode, request_id}` — one tool. `404` from UHB is relayed as `{available: false, reason}` like the listing |
| GET | `/api/tools/status` | — | `{toolsets: {name: [tools]}, ollama, uhb: {connected, reason}, mcp: {supported: true, configured, servers: [{name, command, connected, state, protocol, server, version, tools, reason?}], http: [{name, url, connected, state, label, tools, reason, advice}], http_reason?, problems?}, terminal, workspace}` · `state` is `connected`, `idle` (configured, not started) or `failed`; an HTTP server is never reported connected without a live client |
| GET | `/api/setup` | — | `{needed, provider, model, ollama: {running, installed, models}, default_model: {name, size, refused, pulling}, cloud: [names], huggingface_models: [ids]}` — `needed` is true only when no local model answers **and** no provider key is stored |
| POST | `/api/setup` | `{choice: ollama\|huggingface\|cloud, provider?, key?, model?}` | `{saved, provider, model}` — writes `default_provider` / `default_model` through the config writer and the key through the provider panel · `400` unknown choice or provider, a cloud choice without a key, or a local model that is not installed · `409` `config.toml` not writable (the message names the cause) |
| POST | `/api/setup/default-model/refused` | `{}` | `{remembered, path}` ou `{remembered: false, error}` — remembers in `$UH_HOME/onboarding.json` that the operator declined the default `qwen2.5:0.5b` download; never downloads anything; an unwritable home is reported without failing UH |
| POST | `/api/fix` | `{instruction}` | `{stamp, applies, error, files, path, notes, diff}` — asks a provider for a unified diff and **proves** it with `git apply --check`; nothing is written to the tree · `400` empty instruction · `502` no provider / model refusal |
| POST | `/api/fix/{stamp}/apply` | — | `{applied, branch: "fix/auto-<stamp>", reverted, changed?, failed?}` — re-reads and re-checks the stored diff, applies it on a new branch, runs `ruff` on `uh` and `tests`, and reverts the patch when that fails. Never commits, never pushes · `400` not a stamp · `404` unknown proposal · `409` the patch no longer applies |
| GET | `/api/mcp/cloud` | — | `{templates: [{id, label, what, can_upload, upload_note, docs, fields: [{key, label, secret, required, placeholder, help}]}], upload_targets: [{name, tool, label}], http_servers: [{name, url, transport, state, label, connected, tools, token, has_token, insecure, reason, advice}], http_note}` — never a stored value; `token` is the mask (`••••` + 4 characters) |
| POST | `/api/mcp/http` | `{name, url, token?, label?, allow_insecure?}` | `{name, transport: "http", url, reason, warning, insecure, token, secrets, connection: {state, label, tools, duration_ms, reason, advice}, state}` — records an HTTP/SSE MCP server (Positron, an IDE, a hosted tool server) as a `[[mcp.servers]]` block with `transport = "http"` **then asks it a handshake in the same gesture**: `state` is the result (`connected`, `auth`, `unreachable`, `incompatible`, `timeout`). The URL is checked by `uh.urlguard`: http(s) only, no credentials in the address, no fragment, and **plain HTTP to a non-loopback host is refused (`400`) unless `allow_insecure: true`** (the token would travel in clear). Token → `mcp-secrets.toml` (owner-only ACL); the answer carries its masked form only · `400` bad name / refused URL · `403` not a loopback bind |
| POST | `/api/mcp/custom` | `{name, command, args: [..], env: {KEY: value}}` | `{name, custom: true, config, secrets, parsed, problems, state}` — adds any stdio MCP server: one `[[mcp.servers]]` block, env entries whose **name** looks like a credential (`TOKEN`, `KEY`, `SECRET`, `PASSWORD`, `CREDENTIAL`) go to `mcp-secrets.toml`, the rest stay visible in `config.toml` · `400` bad name / empty command / `env` not an object · `403` not a loopback bind |
| POST | `/api/mcp/cloud` | `{template, name, fields: {KEY: value}}` | `{name, template, label, can_upload, config, secrets, parsed, problems, state}` — appends (or replaces by name) one `[[mcp.servers]]`; secrets go to `mcp-secrets.toml` (0600) and are merged into the child's environment, never written to `config.toml` · `400` unknown template / missing or unexpected field / bad name · `403` not a loopback bind |
| POST | `/api/mcp/probe` | `{name, transport, url?, token?, command?, args?, env?, allow_insecure?}` | `{state, label, connected, tools, duration_ms, reason, advice}` — handshake against a candidate **without saving it** (5 s cap). The popup keeps "Enregistrer" disabled until this answers `connected` · `400` refused URL / missing command · `403` off loopback |
| POST | `/api/mcp/import` | `{text, filename?}` | `{servers: [{name, transport, command?, args?, env?, url?, token?}]}` — reads a JSON config (`{"mcpServers": {…}}`, a single server, or a list) and the documented YAML subset (maps, scalar lists, quoted strings); normalises names, never writes · `400` unreadable file / unknown shape / empty |
| POST | `/api/mcp/{name}/test` | — | an HTTP/SSE entry: `{name, transport, url, state, label, connected, tools, protocol, server, version, duration_ms, reason, advice}` (P14.1); a stdio entry: `{name, command, connected: true, state: "connected", protocol, server, version, tools}`. Nothing is served from the cache: the answer is what the server said this second · `404` unknown name · `502` a stdio server failed (timeout, crash, JSON-RPC error) |
| GET | `/api/mcp/approvals` | `?session=` | `{pending: [{id, server, tool, arguments, digest, asked, timeout, remaining_s, session, turn}]}` — remote tool calls waiting for a click. `?session=` (identifiant de session) restreint la liste à cette session : une page ne montre jamais la carte d'une autre. The SSE stream carries the same ticket as an `approval` frame; this route covers a page that missed it (reload, second window) |
| POST | `/api/mcp/approvals/{ticket}` | `{allow: bool, always?: bool}` | `{resolved: true, ticket, allow, always, trusted}` — answers one pending call; anything but `allow: true` refuses it and nothing runs. `always: true` trusts that **exact action** (tool + canonical arguments, hashed) for the life of the process, in memory only, never written — another argument or another tool asks again; `trusted` lists the scopes already allowed. `409`/`404` : the ticket is unknown, already answered, or past its deadline — an answer arrives once and only while the question is open |
| POST | `/api/mcp/{name}/call` | `{tool, arguments?}` | `{ok: true, server, tool, result, latency_ms}` — runs **one read-only tool** for the panel's "Tester un appel" button (`list_*`, `get_*`, `search_*`, `read*` only: a write is unreachable this way and still needs a chat turn and its approval card); a failing connection answers `{ok: false, error, latency_ms}` · `400` a tool that is not read-only · `404` unknown server · `403` off loopback |
| POST | `/api/dreams/run` | `{budget?}` | one pass now, in its own process: `{started: true, pid, budget, log}` · `400` budget not an integer · `409` a pass is already running |
| POST | `/api/system/quit` | `{confirm: true}` | `{quitting: true, uhb_stopped}` — stops the UHB this process started, answers, then ends `uh web`. Closing the browser window never stops a server, which is how `uhb.exe` outlived UH · `400` without `confirm` · `403` off loopback · `409` a turn is still running |
| POST | `/api/system/alive` | `{visible?: bool}` | `{alive: true, window, ttl_s}` — renews the lease of the window this server opened: the page sends it every 10 s, and only with `uh web --app` does the server stop UHB and exit after the lease goes quiet (45 s visible, 300 s hidden so a minimised window is not killed) · `401` without the token · `403` a cross-site caller |
| POST | `/api/uhb/start` | — | starts UHB from the panel (off the event loop, 25 s budget): `{connected: true, …status}` · `{connected: false, reason, log, checkout}` when it still does not answer · `400` `UH_UHB_URL` disabled · `503` the spawn itself failed |
| POST | `/api/uhb/stop` | — | stops the UHB this process started: `{connected: false, stopped}` |
| POST | `/api/machine/pull` | `{entry_id, accept: true}` | `{started: true, id, mode, status_url, entry}` — the catalogue path: UH sends the entry and the explicit consent to UHB, which asks Ollama to pull it · `400` no `entry_id` · `403` without `accept: true` (nothing is even sent to UHB) · `409`/`502` UHB refuses or is unreachable |
| GET | `/api/search` | `?q=&limit=` | `{query, hits: [{…, short_id}]}` |
| GET | `/api/models` | — | `{provider, model, current, choices: [{id, provider, local, note}], ollama, providers, pulling, pull_progress, pull_errors}` — an API provider appears only when it holds a key; a custom local provider appears only when its server answers `/health` or `/v1/models`; `pull_progress` and `pull_errors` report the real events/errors of background downloads |
| POST | `/api/model` | `{model, provider?, session_id?}` | `{model, provider, note, persisted}` — the pair is **written to `config.toml`** (`default_provider`, `default_model`), so the next `uh web` starts on it; `persisted: false` means the file refused the write (a hand-edited config with a table) and the switch only holds for this process · `400` when the pair does not fit (a local id with an API provider, an uninstalled Ollama model, an unknown provider, or a custom local provider whose `/health`/`/v1/models` does not answer) |
| GET | `/api/providers` | — | `{providers: [{name, base_url, model, keys, verified, custom, in_chain}], key_entry_allowed, keys: {cloudflare: {configured, source, account_id, key_hints}, deepseek: {configured, key_hints}, omniroute: {detected, base_url, has_key, config_path}}}` |
| GET | `/api/providers/presets` | — | `{presets: [{name, label, base_url, model}], gateway_only: [{name, label, note}]}` · form defaults only, nothing is stored |
| POST | `/api/providers/{name}/keys` | `{key}` | `{stored: true, keys: n}` · `400` · `403` off loopback · `404` unknown |
| DELETE | `/api/providers/{name}/keys` | `{index}` | `{deleted: true, keys: n}` · `400` · `403` · `404` |
| POST | `/api/providers/cloudflare/config` | `{account_id, token}` | `{stored: true, account_id, key_hint, source}` · `400` (account id must be 32 hex) · `403` · no full key in the answer |
| POST | `/api/providers/deepseek/key` | `{key}` | `{stored: true, keys: n, key_hints: [...]}` · `400` · `403` |
| POST | `/api/providers/omniroute/import` | — | `{imported: true, name, base_url, key_hints}` · `403` · `404` no OmniRoute config |
| POST | `/api/providers/custom` | `{name, base_url, model?, key?}` | `{created: true, name, base_url, model}` · `400` · `403` |
| POST | `/api/providers/{name}/clone` | `{name}` | `{cloned: true, name, base_url, model, keys: n, cloned_from}` · `400` bad or taken name · `404` unknown · `403` off loopback · the copied key is never in the answer |
| POST | `/api/providers/{name}/test` | — | `{ok, status, error_kind}` · `404` |
| GET | `/api/router/settings` | — | `{allow_remote, allow_remote_fallback, consent, consent_date, strategy, extra_providers, warning}` |
| PUT | `/api/router/settings` | `{allow_remote, allow_remote_fallback?, consent?, strategy?}` | the same object · `400` consent (for either remote switch) or strategy · `403` off loopback · omitting `allow_remote_fallback` leaves it unchanged |

`403` on a write route comes from one of two rules. First, the server refuses to
listen beyond loopback unless it was started with `uh web --allow-remote`: the
cockpit writes configuration and runs tools, and the token in the URL is its only
credential. Second, **a state-changing request authenticated by the cookie alone
is refused (`403`) unless it proves its own origin** (`Origin` matching the bound
address, or `Sec-Fetch-Site: same-origin`). A cookie is ambient authority: a page
in another tab would otherwise be able to `POST /api/mcp/http` and register a
server of its choosing (CSRF / DNS rebinding). A request carrying
`Authorization: Bearer` has no such problem and needs no origin.

**No response ever carries a full key or MCP token.** The `keys` object of
`GET /api/providers` is the API-key panel's state: `configured`, the `source`
of the credential (`environment`, `keys.toml` or `none`), and at most a
**masked hint** per stored key (3 leading + 4 trailing characters, e.g.
`sk-…abcd`). A key that comes from the environment is reported as
`source: environment` with no hint at all: UH never wrote it and does not
echo it. Delete-by-index exists for the same reason: a key value must not
travel in a URL, which ends up in an access log. An MCP token is reported the
same way (`••••` plus its last four characters), read from
`mcp-secrets.toml` at answer time and never from `config.toml`.

`error_kind` is one of `auth`, `rate_limit`, `payment`, `server`, `timeout`,
`transport`, `redirect_refused`, `no_base_url` — the same classification the
router uses.

## SSE stream of `POST /api/sessions/{id}/chat`

Frames follow the usual `event: <name>\ndata: <json>\n\n` shape.

| Event | Data | Meaning |
| --- | --- | --- |
| `open` | `{session, model, skill}` | the turn started; `skill` is empty unless one was attached |
| `token` | `{text}` | one streamed fragment |
| `tool` | `{name, …}` | one tool call, before and after |
| `approval` | `{id, server, tool, arguments, digest, asked, timeout, remaining_s, session, turn}` | a gated tool (remote MCP or `uhb:execute_code` / `desktop_*`) is waiting for a click; answer with `POST /api/mcp/approvals/{id}`. Nothing runs before the answer; no answer by `timeout` is a refusal with reason `approval_expired` (a human refusal is `approval_refused`, a missing approver is `approval_required`); `session`/`turn` rattachent la carte à son tour |
| `message` | `{…}` | a whole assistant message when streaming is off |
| `tools_withheld` | `{tools, causes, mode}` | this turn did not offer those tools; `causes` holds `mode` (read-only profile) and/or `image` (a drawing request with no image engine). Sent once per turn |
| `error` | `{message}` | the turn failed; the message is already classified |
| `done` | `{session}` | terminal event, always sent, even after an error or a stop |

`POST …/stop` makes the stream end with `done`, not with an error.

### Approval vocabulary (shared by the route, the tool result and the page)

| Field | Values |
| --- | --- |
| `reason` | `approval_required` (no approver wired), `approval_refused` (human refusal, approver error, unreadable arguments, owner error), `approval_expired` (nobody answered within the deadline) |
| `outcome` | `denied`, `expired`, `unwired`, `approver_error`, `no_digest`, `owner_error` — describes the situation without adding a fourth reason |
| `retry`, `turn_closed` | booleans carried by the refusal; `turn_closed: true` means this tool is closed for the rest of the turn: no second question, no execution |

There is no fourth reason and no new configuration: `APPROVAL_TIMEOUT` stays 120 s, and an
expired question is always a refusal. A page that reloads rebuilds the cards still pending for
its own session from `GET /api/mcp/approvals?session=`; answering a rebuilt card unblocks the
turn worker, and the rest of the turn shows on the next refresh (the transcript is written when
the turn ends).

### Dictée : l'état du micro est un élément d'interface

`#mic` (bouton Dicter) ouvre un enregistrement ; `#mic-bar` reste visible tant que des
pistes sont vivantes, avec `#mic-clock` (temps écoulé, puis « arrêt dans … » sur les
15 dernières secondes) et `#mic-stop` (« Arrêter »). Le client ferme les pistes dans un
`finally` après un arrêt, un plafond de deux minutes, un onglet masqué, `pagehide`,
`beforeunload`, une erreur d'enregistrement ou un changement de session. « Dicter »
(enregistrer) et « Écouter » (synthèse de la réponse) sont deux commandes distinctes.

## Element ids used by the current interface

`uh/web/static/index.html` + `app.js` rely on these ids; a replacement interface
served by `--static-dir` is free to use its own, but the ones below are the
contract of the bundled one:

```
app-banner
attach  attachments  command-chips  composer  files  folder-hint  mic  mic-status
mic-bar  mic-clock  mic-stop
tab-voice  voice-panel  voice-view
tab-machine  machine-panel  machine-view
project-add  project-path  projects-hint  projects-list  projects-refresh  projects-view
runs-clean  runs-hint  runs-list  tab-projects
workspaces-box  workspace-hint  workspace-path  workspace-allow  workspace-approved
workspace-forget  workspace-lock  workspace-lock-path  workspace-lock-hint  workspace-note
midi-activity  midi-enable  midi-export  midi-input  midi-learn-list
midi-status  midi-view  tab-midi
plus-backdrop  plus-close  plus-empty  plus-filters  plus-import  plus-title
plus-menu  plus-dictate  media-warning
voice-open  voice-backdrop  voice-cockpit  voice-title  voice-dock  voice-fullscreen  voice-close
voice-canvas  voice-caption  voice-preview  voice-mode-bubble  voice-mode-curve
voice-thread  voice-talk  voice-send  voice-mute  voice-tts  voice-caption-toggle
voice-stop  voice-status  voice-consent  voice-consent-title  voice-consent-allow
voice-consent-deny  voice-consent-reset
files-view  files-crumbs  files-refresh  files-hint  files-list  tab-files
files-preview  files-preview-name  files-preview-meta  files-preview-body  files-attach
git-log  git-hint  git-more  git-status  git-changes  git-diff  git-message  git-commit
git-commit-hint
git-init  git-init-hint  git-init-label  git-init-path  git-init-row
infra-view  infra-hint  infra-refresh  infra-alerts  infra-services  infra-disk
infra-install  infra-logs  tab-infra
tasks-view  tasks-mode  tasks-refresh  tasks-hint  tasks-form  task-name  task-command
task-every  task-create  tasks-catalog  tasks-list  tab-tasks
extensions-view  extensions-mode  extensions-refresh  extensions-hint
extensions-groups  tab-extensions
gauge-fill  gauge-label
decision-panel  decision-view  hardware-card  help-open  input  keys-priority  keys-view
role-custom  role-custom-save  role-label  role-panel  role-posture  role-select  role-view
tab-role
local-panel  local-view  tab-local  setup-banner
data-open  data-panel  data-view  tab-data
tools-hint  tools-list  tools-view  tab-tools
conn-badge  conn-view  tab-conn
memory-graph  skill-badge  skill-open
llm-badge  llm-open  llm-panel
pane-detach  pane-reset  pane-&lt;name&gt;  pane-body  pane-head
panel-dock  panel-float  panel-head
panel-groups  panel-pool  panel-subtabs  group-projects  group-decision  group-tools
group-brain  group-models
memory-panel  memory-view  models-view
tab-telemetry  telemetry-panel  telemetry-view
layout  menu-toggle  messages  mode-badge  mode-badge-label  model-advanced  model-note  model-select  new-folder  new-session  palette  privacy-badge
palette-input  palette-list  panel-toggle  providers-close  providers-hint  providers-list
install-badge  providers-open  providers-panel  router-settings  search  quit-uh
remote-banner  reload-page  search-results  send  session-list  session-title  sidebar
sidebar-toggle
splash  splitter-left  splitter-right  status-provider  stop  tab-keys  tab-models
tab-conn  tab-decision  tab-memory  tab-uhb  terminal-warning  theme-toggle  uhb-panel
uhb-view  version-warning  view-stale
```

`splash` is the only element that exists before the script runs: the UH mark,
the wordmark and an indeterminate bar are static markup in `index.html`, so the
first paint is not an empty page. `app.js` adds `is-done` (a CSS fade) and then
removes the node; a 4 s timer does the same if `boot()` has not resolved, so a
hung API never leaves the operator looking at a pulsing mark.

`dreams.js` mounts its own elements on activation (`dreams-open`, `idea-badge`,
`dreams-panel`), so a failed dreams route cannot stop the chat from loading.

The layout is three CSS grid columns plus two drag handles
(`splitter-left`, `splitter-right`). The handles write `--sidebar-w` / `--right-w`
on `#layout`; the widths live in `localStorage` (`uh.layout.v1`) so a reload keeps
them, and `#sidebar-toggle` collapses the sessions column (`sidebar-collapsed`).

## Serving a replacement interface

```
uh web --static-dir ./my-ui
```

The folder is mounted at `/static` and its `index.html` is served at `/`, with
the **same** token, `Host`/`Origin` checks and CSP as the bundled interface (no
`unsafe-inline`, so the page must load its script from `/static/…`). A missing
`index.html` is a startup error, not a silent fallback.

### Skills - cycle de vie (P3-15)

| Methode | Route | Role |
| --- | --- | --- |
| GET | `/api/skills/{name}` | cycle de vie d un Skill |
| PUT | `/api/skills/{name}` | cycle de vie d un Skill |
| DELETE | `/api/skills/{name}` | cycle de vie d un Skill |
| POST | `/api/skills/{name}/duplicate` | cycle de vie d un Skill |
| POST | `/api/skills/import` | cycle de vie d un Skill |
| PATCH | `/api/skills/{name}/enabled` | cycle de vie d un Skill |
| GET | `/api/skills` | cycle de vie d un Skill |
| POST | `/api/skills` | cycle de vie d un Skill |

Elements d interface : `skills-manager`, `skills-hint`, `skills-refresh`, `skills-enable-all`, `skills-disable-all`, `skill-new`, `skill-file`, `skill-editor`, `skill-editor-title`, `skill-name`, `skill-title`, `skill-description`, `skill-instructions`, `skill-save`, `skill-cancel`, `skill-error`

## Aperçus de liens (P5-UI, G8)

Chaque trame `answer` peut porter un champ `links`, calculé par le serveur :

```json
{"type": "answer", "content": "…", "links": [{"url": "https://exemple.fr/page", "origin": "model"}]}
```

`origin` vaut `tool` (l'adresse figure dans un résultat d'outil de cette session),
`operator` (elle vient d'un message de l'opérateur), ou `model`. **Toute provenance
absente ou inconnue vaut `model`** : c'est le refus par défaut, et c'est ce qui
interdit qu'une URL écrite par le modèle soit récupérée sans un clic.

La comparaison porte sur la forme normalisée — schéma et hôte en minuscules, sans
`user:pass@`, sans fragment, ports par défaut retirés (un port n'est retiré que s'il
est le défaut de son propre schéma : `https://x:80/` garde `:80`). Une URL qui diffère
d'un caractère d'une adresse de résultat d'outil n'hérite donc pas de sa provenance.

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/api/link/preview` | paramètres `url`, `session`, `origin`. Titre, description, image, domaine **final**. `origin=tool` ou `operator` n'est accepté que si l'adresse figure vraiment dans un message de ce rôle ; `click` est le consentement. |
| GET | `/api/link/image` | paramètres `url`, `session`. L'image de l'article, servie par UH (JPEG/PNG/WebP/GIF reconnus par leurs octets, SVG refusé, 2 Mo). |
| GET | `/api/link/settings` | `{"enabled": bool}` — l'interrupteur, **coupé par défaut**. |
| POST | `/api/link/settings` | `{"enabled": bool}`. Jeton **et** origine exigés : une page étrangère ne peut pas l'activer. La carte propose le bouton, et le clic vaut consentement. |

### Machine (G19)

| Méthode | Route | Ce qu'elle fait |
| --- | --- | --- |
| POST | `/api/machine/scan` | Profil matériel, catalogue et recommandation, calculés par UHB (`POST /machine/scan`). Échec de mesure = champ `null` **et** nom dans `unknown`, jamais une valeur supposée. |
| POST | `/api/machine/pull` | Le seul chemin de téléchargement **passant par le catalogue**. Exige `{"entry_id": "...", "accept": true}` : sans `accept`, 403 et **aucune** requête vers UHB. Répond `{started, id, mode, status_url, entry}` — `id` est ce que le panneau suit. |
| GET | `/api/machine/pull/{run_id}` | Où en est ce téléchargement, lu depuis UHB : `{state: starting\|downloading\|done\|failed, completed?, total?, error?, result?}`. Le panneau l'interroge toutes les 1,2 s jusqu'à un état final, réarme le bouton, et s'arrête si le panneau disparaît. |
| POST | `/api/models/pull` | Chemin **historique**, sans catalogue : `{"name": "qwen2.5:7b", "consent": true}`. `{started, name}` · `400` sans `name` · `403` sans `consent: true` (accord explicite obligatoire, comme `accept` sur `/api/machine/pull`) · `429` deux téléchargements déjà en cours. Le panneau Machine ne l'utilise pas et les erreurs sont publiées dans `pull_errors` de `GET /api/models`. |

## Router API (`uh router serve`)

A **second, separate** application: another port (8780), another token
(`$UH_HOME/router-token`), no browser interface. Checked against the code by
`tests/test_web_api_docs.py` like the routes above.

| Method | Path | Body / query | Response |
| --- | --- | --- | --- |
| GET | `/v1/models` | — | `{object: "list", data: [{id, object, owned_by, tools}]}` |
| POST | `/v1/chat/completions` | `{model?, messages, tools?, stream?}` | `chat.completion` object, or an SSE stream |

Rules that apply to both routes: `Authorization: Bearer <router token>` only
(no cookie), `Host` must be loopback plus the bound port, no CORS header, body
≤ 1 MiB (`413`), 4 concurrent turns (`429`), and the client's `Authorization`
never reaches a provider. Errors keep the OpenAI shape:
`{"error": {"message", "type", "code", "param"}}` with `400`, `401`, `413`, `429`,
`502` or `503`.

Streaming frames:

```
data: {"id":"chatcmpl-…","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"…"},"finish_reason":null}]}

data: {"id":"chatcmpl-…","object":"chat.completion.chunk","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}

data: [DONE]
```

A failure after tokens were emitted sends `{"error": {"code": "stream_error"}}`
then `[DONE]`: the stream is never replayed to another provider.
