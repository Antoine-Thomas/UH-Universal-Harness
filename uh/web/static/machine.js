// Le panneau Machine (G19), sorti de `app.js` (P2-11).
//
// Frontière : ce module ne connaît que ce qu'on lui passe — `apiResult` et `$`.
// Il ne lit pas l'état global de l'application, ne décide de rien et ne mesure
// rien : il affiche ce que `/api/machine/scan` a répondu et n'envoie un
// téléchargement que sur un clic (le corps porte `accept: true`).

// --- moteur local (U6) ----------------------------------------------------- #
// Le produit ne demande plus d'ouvrir un PowerShell : ces trois boutons sont la
// seule porte vers `llama-server` et vers une VRAM récupérable. Chaque action
// envoie `confirm: true` (le clic EST le consentement) et se termine par une
// relecture de l'état : le bouton ne prétend jamais qu'une action a marché.
// Depuis U6b, le binaire et le .gguf se choisissent ici même (`picker`) : le
// bouton « Démarrer » n'est plus un cadenas qui renvoie à une variable
// d'environnement.
export function createEnginePanel({ apiResult }) {
  let busy = false;
  let stopping = false;
  //: Jeton de génération monotone : un seul rendu en vol, le dernier gagne (U6f).
  let renderToken = 0;
  let hintSeq = 0;
  //: Erreur d'action persistante (409 carte pleine, 504…) : elle survit au
  //: re-rendu et ne s'efface qu'à l'action suivante ou par « Fermer ».
  let lastError = null;
  //: Dernier succès mesuré (« lfm3 » chargé en 0,1 s), lisible jusqu'à l'action suivante.
  let lastNote = "";
  //: Dernier état lu par `render` : le budget, le journal et « trop gros » du
  //: démarrage en vol (T3) viennent de là, pas d'une seconde requête.
  let lastStatus = null;
  //: Un « Arrêter » cliqué pendant un démarrage en vol : le 504 qui suit n'est
  //: pas une panne, c'est l'arrêt demandé.
  let stopRequested = false;

  //: Mêmes paliers que `STEPS` dans `uh/wait_notice.py` : le silence d'un
  //: démarrage est nommé aux mêmes seuils que le silence d'un tour.
  const WAIT_STEPS = [10, 30, 60, 120, 300];
  const LOG_FALLBACK = "~/.uh/engine.log";

  function elapsedLabel(seconds) {
    const whole = Math.max(0, Math.floor(seconds));
    if (whole < 60) return `${whole} s`;
    return `${Math.floor(whole / 60)} min ${String(whole % 60).padStart(2, "0")} s`;
  }

  // T3 — pendant `POST /api/engine/start` (llama-server peut mettre plusieurs
  // minutes pour 20 Go), un chrono, les paliers d'attente, le chemin du journal,
  // l'avertissement de débordement et un « Arrêter » cliquable à tout moment.
  function progressNode(container) {
    const llama = (lastStatus && lastStatus.llama) || {};
    const vram = (lastStatus && lastStatus.vram) || {};
    const budget = Number(llama.budget_s);
    const hasBudget = Number.isFinite(budget) && budget > 0;
    const started = performance.now();
    const row = document.createElement("div");
    row.className = "engine-progress";
    row.setAttribute("role", "status");
    row.setAttribute("aria-live", "polite");
    const clock = line(
      "Démarrage du moteur local — 0 s écoulées",
      "machine-entry-meta engine-clock",
    );
    row.appendChild(clock);
    const stage = line("", "machine-reason engine-stage");
    stage.hidden = true;
    row.appendChild(stage);
    row.appendChild(
      line(`Journal du moteur : ${llama.log || LOG_FALLBACK}`, "machine-entry-meta engine-log-path"),
    );
    if (llama.oversized) {
      const size = llama.size_gb ? `${llama.size_gb} Go` : "le modèle";
      row.appendChild(
        line(
          `Modèle de ${size} pour ${vram.total_gb || "?"} Go de VRAM — débordement RAM ` +
            "inévitable : le démarrage peut être lent, ce n'est pas une panne.",
          "machine-warning engine-start-oversized",
        ),
      );
    }
    const stop = action("Arrêter", "ghost engine-start-stop", (event) => {
      stopRequested = true;
      call("/api/engine/stop", container, event.currentTarget);
    });
    stop.dataset.keepEnabled = "1";
    stop.title = "Arrêter le moteur pendant son démarrage";
    row.appendChild(stop);
    const section = sectionOf(container);
    if (section) section.appendChild(row);

    const update = () => {
      if (!row.isConnected) return;
      const seconds = (performance.now() - started) / 1000;
      const budgetText = hasBudget ? ` (budget ${Math.round(budget)} s)` : "";
      clock.textContent =
        `Démarrage du moteur local — ${elapsedLabel(seconds)} écoulées` +
        (hasBudget ? ` / budget ${Math.round(budget)} s` : "");
      let step = 0;
      for (const candidate of WAIT_STEPS) if (seconds >= candidate) step = candidate;
      if (step) {
        stage.hidden = false;
        stage.textContent =
          `Aucun signe depuis ${step} s : le moteur charge le modèle${budgetText}. ` +
          "Ce n'est pas une erreur — le démarrage continue.";
      }
    };
    update();
    const timer = setInterval(update, 250);
    return {
      row,
      dispose() {
        clearInterval(timer);
      },
    };
  }

  function line(text, className) {
    const node = document.createElement("div");
    if (className) node.className = className;
    node.textContent = text;
    return node;
  }

  function action(label, className, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = label;
    button.addEventListener("click", onClick);
    return button;
  }

  function detailOf(result, fallback = "action refusée") {
    const body = (result && result.body) || {};
    return typeof body.detail === "string" && body.detail.trim() ? body.detail : fallback;
  }

  function sectionOf(container) {
    return container ? container.querySelector(".engine-section") : null;
  }

  // Verrou global : pendant une action, tous les boutons du panneau sont grisés
  // sauf ceux marqués `data-keep-enabled` (« Arrêter »). Les boutons déjà
  // désactivés par l'état (Démarrer sans .gguf) le restent après déverrouillage.
  function setLock(container, locked) {
    const section = sectionOf(container);
    if (!section) return;
    for (const button of section.querySelectorAll("button")) {
      if (button.dataset.keepEnabled === "1") continue;
      if (locked) {
        if (!button.disabled) button.dataset.unlockOnRelease = "1";
        button.disabled = true;
      } else if (button.dataset.unlockOnRelease === "1") {
        button.disabled = false;
        delete button.dataset.unlockOnRelease;
      }
    }
    section.classList.toggle("engine-busy", Boolean(locked));
    section.setAttribute("aria-busy", locked ? "true" : "false");
  }

  function clearOutcome() {
    lastError = null;
    lastNote = "";
  }

  function outcomeFor(result) {
    const text = detailOf(result);
    return {
      text,
      suggestFreeVram:
        Number(result && result.status) === 409 && /carte est pleine/i.test(text),
    };
  }

  function errorNode(container) {
    const row = document.createElement("div");
    row.className = "machine-warning engine-error";
    row.setAttribute("role", "alert");
    const text = document.createElement("span");
    text.textContent = lastError.text;
    row.appendChild(text);
    const close = action("Fermer", "ghost engine-error-close", () => {
      lastError = null;
      row.remove();
    });
    close.title = "Effacer ce message";
    row.appendChild(close);
    if (lastError.suggestFreeVram) {
      const free = action("Libérer la VRAM", "ghost engine-error-free", (event) =>
        call("/api/engine/free-vram", container, event.currentTarget),
      );
      free.title = "Décharge Ollama par son API (keep_alive: 0), sans arrêter le service";
      row.appendChild(free);
    }
    return row;
  }

  async function call(path, container, button) {
    const isStop = path === "/api/engine/stop";
    const isStart = path === "/api/engine/start";
    if (isStop) {
      if (stopping) return;
      stopping = true;
    } else {
      if (busy) return;
      busy = true;
      clearOutcome();
      setLock(container, true);
    }
    let progress = null;
    const startedAt = performance.now();
    if (button) {
      button.dataset.label = button.textContent;
      button.disabled = true;
      button.textContent = isStart ? "Démarrage…" : "…";
    }
    if (isStart) {
      stopRequested = false;
      progress = progressNode(container);
    }
    let interrupted = false;
    try {
      const result = await apiResult(path, {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      });
      interrupted = isStart && stopRequested;
      if (!result.ok) {
        if (interrupted) {
          // Le 504 est la conséquence de l'arrêt demandé, pas une panne à afficher.
          lastNote = "Démarrage interrompu — le moteur a été arrêté.";
        } else {
          lastError = outcomeFor(result);
        }
      } else if (isStart) {
        const seconds = ((performance.now() - startedAt) / 1000).toFixed(1);
        lastNote = `Moteur local démarré en ${seconds} s (temps mesuré dans l'interface).`;
      }
    } finally {
      if (progress) {
        progress.dispose();
        if (progress.row.isConnected) progress.row.remove();
      }
      if (isStop) {
        stopping = false;
      } else {
        busy = false;
      }
      if (isStart) stopRequested = false;
      if (button) {
        button.textContent = button.dataset.label || button.textContent;
        delete button.dataset.label;
        button.disabled = false;
      }
      if (!isStop) setLock(container, false);
      // Pendant qu'un autre appel est encore en vol (démarrage long), ne pas
      // reconstruire le panneau : ce serait effacer son chrono.
      if (!isStop || !busy) await render(container);
    }
  }

  // « Charger <tag> » (U6f) : le même verrou et les mêmes messages qu'une action
  // de moteur, avec la durée mesurée côté interface.
  async function loadTag(tag, container, button) {
    if (busy) return;
    busy = true;
    clearOutcome();
    setLock(container, true);
    const label = button.textContent;
    button.disabled = true;
    button.textContent = "Chargement…";
    const started = performance.now();
    try {
      const answer = await apiResult("/api/engine/start", {
        method: "POST",
        body: JSON.stringify({ model: tag, provider: "ollama", confirm: true }),
      });
      const seconds = ((performance.now() - started) / 1000).toFixed(1);
      if (answer.ok) {
        // Durée mesurée côté interface : la route ne rend pas encore le
        // `load_duration` d'Ollama, et annoncer un chiffre venu d'ailleurs
        // serait pire que de nommer celui qu'on a.
        lastNote =
          `« ${tag} » chargé en ${seconds} s — temps mesuré dans l'interface, ` +
          "du clic au retour du moteur.";
      } else {
        lastError = outcomeFor(answer);
      }
    } finally {
      busy = false;
      button.textContent = label;
      button.disabled = false;
      setLock(container, false);
    }
    await render(container);
  }

  function block(data, container) {
    const box = document.createElement("div");
    box.className = "machine-entry engine-box";
    const llama = data.llama || {};
    const ollama = data.ollama || {};
    const vram = data.vram || {};
    box.appendChild(line("Moteur local", "machine-title"));
    box.appendChild(line(data.sentence || "état inconnu", llama.running ? "machine-reason" : "machine-warning"));
    if (vram.measured) {
      box.appendChild(
        line(
          `VRAM : ${vram.used_gb} Go utilisés sur ${vram.total_gb} Go · ${vram.free_gb} Go libres`,
          "machine-entry-meta",
        ),
      );
    }
    // Qui tient la carte, quand Ollama le sait : la liste des processus du bureau
    // (explorer.exe, NVIDIA Overlay…) ne dit rien de la VRAM sous WDDM et faisait
    // chercher au mauvais endroit (mesuré le 13/12 : 7,3 Go pris, occupant muet).
    if (data.holder_note) box.appendChild(line(data.holder_note, "machine-reason"));
    if (ollama.running) {
      // Un tag Ollama n'a pas besoin de llama-server : le panneau le dit, sinon
      // « moteur local » laisse croire que le binaire configuré tourne.
      box.appendChild(line(`Ollama répond sur ${ollama.url || "127.0.0.1:11434"}`, "machine-entry-meta"));
    }
    // T5 — un modèle Ollama résident plus gros que la carte déborde sur la RAM :
    // le panneau le nomme avec sa taille réelle (`/api/ps` `size`), pas seulement
    // avec sa part de VRAM.
    for (const entry of Array.isArray(ollama.loaded) ? ollama.loaded : []) {
      if (entry && entry.oversized) {
        box.appendChild(
          line(
            `Modèle Ollama « ${entry.name} » trop gros pour la carte ` +
              `(${entry.size_gb || "?"} Go pour ${vram.total_gb || "?"} Go de VRAM) — ` +
              "débordement RAM inévitable.",
            "machine-warning engine-oversized",
          ),
        );
      }
    }
    if (data.oversized_loaded_note) {
      box.appendChild(line(data.oversized_loaded_note, "machine-warning engine-oversized-note"));
    }
    const actions = document.createElement("div");
    actions.className = "machine-actions";
    let startHint = null;
    if (llama.running) {
      const stop = action("Arrêter", "ghost", (event) =>
        call("/api/engine/stop", container, event.currentTarget),
      );
      // « Arrêter » reste cliquable pendant qu'une autre action est en vol.
      stop.dataset.keepEnabled = "1";
      actions.appendChild(stop);
    } else {
      const start = action("Démarrer le moteur local", "primary", (event) =>
        call("/api/engine/start", container, event.currentTarget),
      );
      // Le bouton démarre **llama-server**, donc il exige les deux fichiers — c'est
      // l'invariant que ce panneau protège depuis le lot U6b, et le test e2e le
      // vérifie. U6c ne le contredit pas : quand un `.gguf` est configuré, le bouton
      // suit le modèle choisi dans le sélecteur (un tag Ollama démarre Ollama). Sans
      // configuration, un tag n'a pas besoin de ce bouton : Ollama le charge au
      // premier message, et la phrase au-dessus le dit déjà.
      start.disabled = !llama.configured;
      if (start.disabled) {
        // Plus de renvoi vers UH_LLAMA_BINARY : le choix se fait ici (U6b).
        // La raison est AUSSI écrite à l'écran : une infobulle seule est
        // invisible au clavier, au tactile et au lecteur d'écran.
        start.title = "Choisissez d'abord le binaire et le modèle ci-dessous.";
        startHint = line(
          "Choisissez d'abord le binaire et le modèle ci-dessous.",
          "machine-entry-meta engine-hint",
        );
        startHint.id = `engine-start-hint-${++hintSeq}`;
        start.setAttribute("aria-describedby", startHint.id);
      } else {
        start.title = "Démarre le moteur qui sert le modèle choisi dans le sélecteur.";
      }
      actions.appendChild(start);
    }
    actions.appendChild(
      action("Libérer la VRAM", "ghost", (event) =>
        call("/api/engine/free-vram", container, event.currentTarget),
      ),
    );
    // « Charger le modèle choisi » : un tag Ollama n'a pas besoin de llama-server,
    // mais il a besoin d'une place en VRAM *avant* le premier message. Ce bouton
    // n'existe que dans ce cas précis (Ollama répond, aucun .gguf configuré, un tag
    // local sélectionné) pour ne pas concurrencer « Démarrer le moteur local », qui
    // reste réservé à llama-server.
    const select = document.getElementById("model-select");
    const chosenValue = (select && select.value) || "";
    const slash = chosenValue.indexOf("/");
    const chosenProvider = slash > 0 ? chosenValue.slice(0, slash) : "";
    if (ollama.running && !llama.configured && chosenProvider === "ollama") {
      const tag = chosenValue.slice(slash + 1);
      const load = action(`Charger ${tag}`, "ghost", (event) =>
        loadTag(tag, container, event.currentTarget),
      );
      load.classList.add("engine-load");
      load.dataset.engineLoad = tag;
      load.title = `Précharge ${tag} en VRAM (aucun .gguf n'est configuré)`;
      actions.appendChild(load);
    }
    box.appendChild(actions);
    if (startHint) box.appendChild(startHint);
    if (llama.configured) {
      box.appendChild(line(`Binaire : ${short(llama.binary)}`, "machine-entry-meta"));
      // « Configuration » et non « ce qui tourne » : le 13/12, l'opérateur a lu
      // « Modèle : Qwen4…gguf » et en a conclu que Qwen4 occupait la carte, alors
      // que `llama-server` ne tournait pas — c'était `qwen3:8b` via Ollama.
      const state = llama.running ? "chargé" : "configuré, non chargé";
      box.appendChild(line(`Modèle : ${short(llama.model)} (${state})`, "machine-entry-meta"));
      // T3 — le budget que `start()` appliquera, affiché AVANT le clic : un
      // chargement de 20 Go ne doit surprendre personne.
      const budget = Number(llama.budget_s);
      if (Number.isFinite(budget) && budget > 0) {
        const sizeText = llama.size_gb ? ` pour ${llama.size_gb} Go de modèle` : "";
        box.appendChild(
          line(
            `Démarrage : budget ${Math.round(budget)} s${sizeText} avant de déclarer un échec ` +
              "— UH_LLAMA_START_TIMEOUT pour forcer.",
            "machine-entry-meta engine-budget",
          ),
        );
      }
      if (llama.oversized && llama.oversized_note) {
        // Un 35B sur 8 Go n'est pas un bug : c'est une démonstration. Le dire avant
        // que l'utilisateur croie que son application est cassée.
        box.appendChild(line(llama.oversized_note, "machine-warning"));
      }
    } else {
      box.appendChild(picker(container, llama));
    }
    return box;
  }

  // Dernier dossier + nom : un chemin complet de 90 caractères ne tient pas dans
  // une ligne de cette colonne, et c'est le nom du .gguf qu'on veut lire.
  function short(path) {
    const text = String(path || "");
    const parts = text.split(/[\\/]/);
    return parts.length > 1 ? `…\\${parts.slice(-2).join("\\")}` : text;
  }

  function post(path, body, container, button) {
    if (busy) return Promise.resolve(null);
    busy = true;
    clearOutcome();
    setLock(container, true);
    if (button) button.disabled = true;
    return apiResult(path, { method: "POST", body: JSON.stringify(body) })
      .then(async (result) => {
        if (!result.ok) {
          lastError = outcomeFor(result);
          await render(container);
        }
        return result;
      })
      .finally(() => {
        busy = false;
        if (button) button.disabled = false;
        setLock(container, false);
      });
  }

  // --- choisir le binaire et le .gguf (U6b) --------------------------------- #
  // Deux champs + un vrai « Parcourir » : le dialogue s'ouvre côté serveur, sur
  // le bureau de la machine qui fait tourner `uh web` — un navigateur ne peut pas
  // lire un chemin local. Choisir n'enregistre rien : c'est le clic sur
  // « Enregistrer » qui écrit, après vérification du fichier.
  function picker(container, llama) {
    const form = document.createElement("div");
    form.className = "engine-picker";
    form.appendChild(
      line(
        "Choisissez le binaire llama-server et le fichier .gguf : UH les enregistre, " +
          "plus besoin de variables d'environnement.",
        "machine-entry-meta",
      ),
    );
    const inputs = {};
    const rows = [
      { key: "binary", label: "Binaire llama-server", value: llama.binary, hint: "llama-server.exe" },
      { key: "model", label: "Modèle (.gguf)", value: llama.model, hint: "…qwen.gguf" },
    ];
    for (const row of rows) {
      const field = document.createElement("label");
      field.className = "engine-field";
      field.appendChild(line(row.label, "machine-entry-meta"));
      const input = document.createElement("input");
      input.type = "text";
      input.value = row.value || "";
      input.placeholder = row.hint;
      input.spellcheck = false;
      inputs[row.key] = input;
      const browse = action("Parcourir…", "ghost", async (event) => {
        const button = event.currentTarget;
        const result = await post("/api/engine/browse", { kind: row.key }, container, button);
        if (result && result.ok && result.body && result.body.path) {
          input.value = result.body.path;
        }
      });
      const pair = document.createElement("div");
      pair.className = "engine-field-row";
      pair.appendChild(input);
      pair.appendChild(browse);
      field.appendChild(pair);
      form.appendChild(field);
    }
    const save = action("Enregistrer", "primary", async (event) => {
      const button = event.currentTarget;
      const result = await post(
        "/api/engine/configure",
        { binary: inputs.binary.value.trim(), model: inputs.model.value.trim(), confirm: true },
        container,
        button,
      );
      if (result && result.ok) await render(container);
    });
    form.appendChild(save);
    return form;
  }

  async function render(container) {
    if (!container) return;
    const token = ++renderToken;
    // Ne jamais retirer la section avant la réponse de `/api/engine/status` :
    // son contenu précédent reste lisible pendant la relecture. Une section vide
    // se lisait « cassé » (U6f, mesuré le 13/12 : vide 20 s de suite).
    let section = sectionOf(container);
    if (!section) {
      section = document.createElement("div");
      section.className = "engine-section";
      container.appendChild(section);
    }
    const result = await apiResult("/api/engine/status");
    if (token !== renderToken) return; // réponse dépassée par un rendu plus récent
    if (!section.isConnected) return; // le panneau a été reconstruit entre-temps
    section.textContent = "";
    if (!result.ok) {
      section.appendChild(line("Moteur local : état indisponible.", "machine-warning"));
    } else {
      lastStatus = result.body || {};
      try {
        section.appendChild(block(result.body || {}, container));
      } catch (error) {
        // Un défaut d'affichage ne doit jamais laisser une section vide et muette.
        section.appendChild(
          line(`Moteur local : ${(error && error.message) || error}`, "machine-warning"),
        );
      }
    }
    if (lastError) section.appendChild(errorNode(container));
    if (lastNote) section.appendChild(line(lastNote, "machine-reason engine-note"));
  }

  return { render };
}

export function createMachinePanel({ apiResult, $ }) {
  // --- Machine (G19) -------------------------------------------------------- #
  // Le profil et la recommandation viennent d'UHB par `/api/machine/scan` : cette
  // vue n'invente aucun chiffre. Un modèle ne descend que par un clic sur son
  // bouton de consentement, qui affiche la taille ; une alternative qui ne tient
  // pas en VRAM demande une case cochée à la main, jamais pré-cochée.
  let machineScan = null;
  //: Jeton de génération monotone pour `/api/machine/scan` : seul le dernier
  //: scan lancé (Rescanner, changement d'onglet) a le droit de repeindre le
  //: panneau ; une réponse plus ancienne est ignorée au lieu d'écraser l'écran.
  let scanToken = 0;
  // Le moteur local ne dépend pas d'UHB : son bloc s'affiche même quand le scan
  // échoue, parce que c'est justement le moment où l'utilisateur en a besoin.
  const enginePanel = createEnginePanel({ apiResult });

  function machineGo(value) {
    return value === null || value === undefined ? "non mesuré" : `${value} Go`;
  }

  function machineLine(text, className) {
    const line = document.createElement("div");
    if (className) line.className = className;
    line.textContent = text;
    return line;
  }

  function machineBadge(text, className) {
    const badge = document.createElement("span");
    badge.className = className || "badge";
    badge.textContent = text;
    return badge;
  }

  const HEAVY_VRAM_GB = 24;
  const HEAVY_FILE_GB = 32;
  const HEAVY_BADGE =
    "≥ 24 Go VRAM / ≥ 40 Go disque (FP8) · Moteur externe requis";

  function isHeavyEntry(entry) {
    if (!entry || typeof entry !== "object") return false;
    const id = String(entry.id || "").toLowerCase();
    const vram = Number((entry.needs && entry.needs.vram_gb) || 0);
    const file = Number(entry.file_gb || 0);
    return (
      entry.external_engine === true ||
      /qwen4|qwen-4/.test(id) ||
      vram >= HEAVY_VRAM_GB ||
      file >= HEAVY_FILE_GB
    );
  }

  function measuredVramGb(payload) {
    const gpu = (payload && payload.profile && payload.profile.gpu) || null;
    const total = Number(gpu && gpu.vram_total_gb);
    return Number.isFinite(total) && total > 0 ? total : null;
  }

  function hasEnoughVram(payload) {
    const total = measuredVramGb(payload);
    return total !== null && total >= HEAVY_VRAM_GB;
  }

  function machineEntryCard(entry, options = {}) {
    const card = document.createElement("div");
    card.className = options.alternative ? "machine-entry machine-entry-alt" : "machine-entry";
    card.dataset.entryId = entry.id;
    const heavy = isHeavyEntry(entry);
    const rawVram = options.vramTotal === undefined ? measuredVramGb(machineScan) : options.vramTotal;
    const vramTotal =
      rawVram === null || rawVram === undefined || !Number.isFinite(Number(rawVram)) || Number(rawVram) <= 0
        ? null
        : Number(rawVram);
    const insufficient = heavy && (vramTotal === null || vramTotal < HEAVY_VRAM_GB);

    const title = document.createElement("div");
    title.className = "machine-entry-title";
    const name = document.createElement("strong");
    name.textContent = entry.id;
    title.appendChild(name);
    if (entry.verified === false) title.appendChild(machineBadge("à vérifier", "badge badge-warn"));
    if (entry.mode === "offload") title.appendChild(machineBadge("experts en RAM", "badge"));
    if (heavy) title.appendChild(machineBadge(HEAVY_BADGE, "badge badge-warn machine-heavy-badge"));
    card.appendChild(title);

    card.appendChild(
      machineLine(
        `${entry.file_gb} Go sur disque · ${machineGo(entry.needs && entry.needs.vram_gb)} de VRAM ` +
          `requis · licence ${entry.license || "à vérifier"}`,
        "machine-entry-meta",
      ),
    );
    if (entry.warning) card.appendChild(machineLine(entry.warning, "machine-warning"));
    if (heavy) {
      const measured = vramTotal === null ? "VRAM non mesurée" : `${vramTotal} Go mesurés`;
      card.appendChild(
        machineLine(
          insufficient
            ? `VRAM insuffisante sur cette machine (${measured}, ≥ ${HEAVY_VRAM_GB} Go requis) — téléchargement bloqué.`
            : `Moteur externe requis : vLLM / llama-server doit être lancé séparément (≥ ${HEAVY_VRAM_GB} Go VRAM).`,
          "machine-warning machine-heavy-warning",
        ),
      );
    }

    if (options.alternative) {
      const consent = document.createElement("label");
      consent.className = "machine-consent";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = false; // jamais coché d'avance : le warning veut un geste
      box.disabled = insufficient;
      box.dataset.machineConsent = entry.id;
      consent.appendChild(box);
      consent.appendChild(document.createTextNode(" je comprends l'avertissement"));
      card.appendChild(consent);

      const button = document.createElement("button");
      button.type = "button";
      button.className = "ghost";
      button.dataset.machineDownload = entry.id;
      button.textContent = `Télécharger (${entry.file_gb} Go)`;
      button.disabled = true; // activé par la case, pas par un défaut
      if (insufficient) button.dataset.machineDownloadBlocked = "vram";
      box.addEventListener("change", () => {
        button.disabled = insufficient || !box.checked;
      });
      button.addEventListener("click", () => machineDownload(entry, button));
      card.appendChild(button);
    } else {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "primary";
      button.dataset.machineDownload = entry.id;
      button.textContent = `Télécharger (${entry.file_gb} Go)`;
      button.disabled = insufficient;
      if (insufficient) button.dataset.machineDownloadBlocked = "vram";
      button.addEventListener("click", () => machineDownload(entry, button));
      card.appendChild(button);
    }
    return card;
  }

  function renderMachinePanel(payload) {
    const host = $("machine-panel");
    if (!host) return;
    // La section du moteur local survit au re-rendu du profil : elle est
    // réattachée telle quelle, son contenu reste lisible pendant la relecture.
    const keptEngine = host.querySelector(".engine-section");
    if (keptEngine) keptEngine.remove();
    host.textContent = "";
    const profile = payload.profile || {};

    const head = document.createElement("div");
    head.className = "machine-head";
    head.appendChild(machineLine("Cette machine", "machine-title"));
    const refresh = document.createElement("button");
    refresh.type = "button";
    refresh.className = "ghost";
    refresh.id = "machine-refresh";
    refresh.textContent = "Rescanner";
    refresh.addEventListener("click", () => loadMachinePanel());
    head.appendChild(refresh);
    host.appendChild(head);

    const gpu = profile.gpu;
    const ram = profile.ram || {};
    const rows = [
      ["Système", [profile.os, profile.arch, profile.python ? `Python ${profile.python}` : ""].filter(Boolean).join(" · ")],
      ["Processeur", profile.cpu ? `${profile.cpu.cores} cœurs${profile.cpu.model ? " · " + profile.cpu.model : ""}` : "non mesuré"],
      ["Mémoire vive", ram.total_gb ? `${machineGo(ram.free_gb)} libres sur ${ram.total_gb} Go` : "non mesurée"],
      ["Carte graphique", gpu ? `${gpu.name} · ${machineGo(gpu.vram_free_gb)} libres sur ${machineGo(gpu.vram_total_gb)}` : "non mesurée"],
      ["Disque", profile.disk && profile.disk.home_free_gb !== null && profile.disk.home_free_gb !== undefined ? `${profile.disk.home_free_gb} Go libres` : "non mesuré"],
    ];
    const table = document.createElement("dl");
    table.className = "machine-profile";
    for (const [label, value] of rows) {
      const term = document.createElement("dt");
      term.textContent = label;
      const desc = document.createElement("dd");
      desc.textContent = value;
      table.appendChild(term);
      table.appendChild(desc);
    }
    host.appendChild(table);

    if (Array.isArray(profile.unknown) && profile.unknown.length) {
      host.appendChild(
        machineLine(`Non mesuré, donc jamais supposé : ${profile.unknown.join(", ")}`, "machine-unknown"),
      );
    }

    const reasons = payload.reasons || [];
    const recommended = payload.entry;
    const vramTotal = measuredVramGb(payload);
    host.appendChild(machineLine("Modèle recommandé", "machine-title"));
    if (recommended) {
      host.appendChild(machineEntryCard(recommended, { vramTotal }));
    } else {
      // « Aucun modèle ne tient sur cette machine » était faux dès qu'une
      // projection suivait (« carte libérée : qwen2.5:7b tiendrait »). Mesuré le
      // 12/12 : les deux phrases se contredisaient à trois lignes d'écart. On dit
      // l'instant, et les raisons disent le reste.
      host.appendChild(
        machineLine("Rien ne tient dans la mémoire libre à cet instant.", "machine-reason"),
      );
    }
    for (const reason of reasons) host.appendChild(machineLine(reason, "machine-reason"));

    const alternatives = payload.alternatives || [];
    if (alternatives.length) {
      host.appendChild(machineLine("Autres possibilités, avec leur prix", "machine-title"));
      for (const entry of alternatives) {
        host.appendChild(machineEntryCard(entry, { alternative: true, vramTotal }));
      }
    }
    if (keptEngine) host.appendChild(keptEngine);
    host.setAttribute("aria-busy", "false");
  }

  async function loadMachinePanel() {
    const host = $("machine-panel");
    if (!host) return;
    const token = ++scanToken;
    stopPullPolling();
    host.setAttribute("aria-busy", "true");
    // Le bloc « Moteur local » reste lisible pendant la lecture du profil.
    const keptEngine = host.querySelector(".engine-section");
    if (keptEngine) keptEngine.remove();
    host.textContent = "";
    host.appendChild(machineLine("Lecture de la machine par UHB…", "machine-reason"));
    if (keptEngine) host.appendChild(keptEngine);
    const result = await apiResult("/api/machine/scan", { method: "POST", body: "{}" });
    if (token !== scanToken) return; // un scan plus récent a pris la main
    if (!result.ok) {
      const previousEngine = host.querySelector(".engine-section");
      if (previousEngine) previousEngine.remove();
      host.textContent = "";
      const body = result.body || {};
      host.appendChild(
        machineLine(
          typeof body.detail === "string" ? body.detail : "UHB n'a pas répondu : le panneau Machine lit son API.",
          "machine-warning",
        ),
      );
      if (previousEngine) host.appendChild(previousEngine);
      await enginePanel.render(host);
      if (token === scanToken) host.setAttribute("aria-busy", "false");
      return;
    }
    machineScan = result.body;
    renderMachinePanel(result.body);
    await enginePanel.render(host);
  }

  // -- suivi d'un téléchargement ----------------------------------------- #
  // Lancer un téléchargement et n'afficher que son URL, c'est laisser
  // l'utilisateur devant un identifiant : il ne sait ni si ça avance, ni si c'est
  // fini, ni si ça a échoué. On interroge donc UH (qui interroge UHB) jusqu'à un
  // état final, et on s'arrête dès que le panneau n'est plus là.

  const PULL_POLL_MS = 1200;
  const PULL_LIMIT_MS = 30 * 60 * 1000;

  let pullToken = 0;
  let pullTimer = null;

  function stopPullPolling() {
    pullToken += 1; // invalide le tour en cours, quoi qu'il arrive ensuite
    if (pullTimer !== null) {
      clearTimeout(pullTimer);
      pullTimer = null;
    }
  }

  function percentOf(status) {
    const total = Number(status.total);
    const done = Number(status.completed);
    if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(done)) return null;
    return Math.max(0, Math.min(100, Math.round((done / total) * 100)));
  }

  function pullSentence(status) {
    const percent = percentOf(status);
    if (percent !== null) return `Téléchargement en cours — ${percent} %`;
    const step = typeof status.status === "string" ? status.status.trim() : "";
    if (step === "pulling manifest") return "Téléchargement en cours — préparation";
    return "Téléchargement en cours";
  }

  async function followPull(runId, info, button, previous) {
    const token = ++pullToken;
    const started = Date.now();

    const finish = (text, label) => {
      info.textContent = text;
      button.textContent = label;
      button.disabled = false;
      pullTimer = null;
    };

    const step = async () => {
      if (token !== pullToken) return; // arrêt demandé (autre téléchargement, panneau rouvert)
      if (!info.isConnected) {
        stopPullPolling(); // le panneau a été refermé : plus rien à suivre
        return;
      }
      const result = await apiResult(`/api/machine/pull/${encodeURIComponent(runId)}`);
      if (token !== pullToken) return;
      if (!result.ok) {
        const body = result.body || {};
        const detail = typeof body.detail === "string" ? body.detail : "suivi impossible";
        finish(`Échec du suivi : ${detail}`, previous);
        return;
      }
      const status = result.body || {};
      const state = String(status.state || "");
      if (state === "done") {
        finish(`Téléchargement terminé (${info.dataset.machineEntry || "modèle"}).`, "Téléchargé");
        return;
      }
      if (state === "failed") {
        const reason = typeof status.error === "string" && status.error ? status.error : "raison non transmise par UHB";
        finish(`Téléchargement échoué : ${reason}`, "Réessayer");
        return;
      }
      info.textContent = pullSentence(status);
      if (Date.now() - started > PULL_LIMIT_MS) {
        finish("Suivi interrompu après 30 minutes : le téléchargement continue peut-être côté UHB.", "Réessayer");
        return;
      }
      pullTimer = setTimeout(step, PULL_POLL_MS);
    };

    await step();
  }

  async function machineDownload(entry, button) {
    // Le clic EST le consentement : le corps porte `accept: true`, et le serveur
    // refuse sans lui. Rien ne part d'un chargement de page.
    if (isHeavyEntry(entry) && !hasEnoughVram(machineScan)) {
      const host = $("machine-panel");
      const total = measuredVramGb(machineScan);
      if (host) {
        host.appendChild(
          machineLine(
            `VRAM insuffisante sur cette machine (${total === null ? "non mesurée" : `${total} Go mesurés`}, ≥ ${HEAVY_VRAM_GB} Go requis) — téléchargement bloqué.`,
            "machine-warning machine-heavy-warning",
          ),
        );
      }
      button.disabled = true;
      return;
    }
    stopPullPolling();
    button.disabled = true;
    const previous = button.textContent;
    button.textContent = "Demande envoyée…";
    const result = await apiResult("/api/machine/pull", {
      method: "POST",
      body: JSON.stringify({ entry_id: entry.id, accept: true }),
    });
    const host = $("machine-panel");
    if (!result.ok) {
      button.textContent = previous;
      button.disabled = false;
      const detail = result.body && typeof result.body.detail === "string" ? result.body.detail : "téléchargement refusé";
      if (host) host.appendChild(machineLine(detail, "machine-warning"));
      return;
    }
    const info = document.createElement("div");
    info.className = "machine-progress";
    info.dataset.machineRun = result.body.id || "";
    info.dataset.machineEntry = entry.id;
    info.textContent = `Téléchargement lancé (${entry.file_gb} Go). Préparation…`;
    if (host) host.appendChild(info);
    button.textContent = "Téléchargement en cours";
    if (!result.body.id) {
      info.textContent = "Lancé, mais UHB n'a pas donné d'identifiant de suivi.";
      button.textContent = previous;
      button.disabled = false;
      return;
    }
    await followPull(result.body.id, info, button, previous);
  }

  return { loadMachinePanel, renderMachinePanel, machineEntryCard, stopPullPolling };
}
