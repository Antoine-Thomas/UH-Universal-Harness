// Lot 4 (P2) — panneau WebMIDI : un contrôleur matériel pilote des gestes
// réversibles du cockpit, dans le navigateur seulement.
//
// Contrat (gardé par tests/test_midi_source.py) :
// - aucune dépendance, aucun réseau, aucun accès à l'état de l'application : le
//   module reçoit `actions` (app.js) et n'appelle que les clés de ALLOWED_ACTIONS ;
// - `navigator.requestMIDIAccess({ sysex: false })` seulement sur le clic
//   « Autoriser MIDI », jamais au chargement ;
// - jamais une approbation, un consentement, un changement de mode ni un envoi
//   à un outil : ces gestes ne figurent pas dans la liste blanche ;
// - dégradation gracieuse si l'API manque ou si l'accès est refusé (texte clair,
//   zéro erreur console) ; hot-plug via `onstatechange`.
// - mapping et périphérique choisi vivent dans localStorage (validés à la lecture).

const STORAGE_INPUT_KEY = "uh.midi.input.v1";
const STORAGE_MAPPING_KEY = "uh.midi.mapping.v1";
const DEBOUNCE_MS = 120;
const MAX_INSERT_LEN = 500;
const ALL_INPUTS = "all";

export const ALLOWED_ACTIONS = [
  { id: "voice:talk", label: "Parler (micro on/off)" },
  { id: "voice:dock", label: "Ancrer / détacher le dock vocal" },
  { id: "chat:stop", label: "Arrêter le flux (Stop)" },
  { id: "composer:insert", label: "Insérer un texte prédéfini", hasText: true },
  { id: "workspace:lock-toggle", label: "Verrouiller / déverrouiller le workspace" },
];

const ACTION_IDS = new Set(ALLOWED_ACTIONS.map((action) => action.id));

/**
 * Parseur binaire pur : Note On (vélocité > 0), Note Off, Control Change (0xB0).
 * Tout le reste (SysEx 0xF0, temps réel, aftertouch…) rend `null` et est ignoré.
 */
export function parseMidiMessage(data) {
  if (!data || data.length < 2) return null;
  const status = data[0] & 0xf0;
  const channel = (data[0] & 0x0f) + 1;
  const number = data[1] & 0x7f;
  const value = data.length > 2 ? data[2] & 0x7f : 0;
  if (status === 0x90) {
    return {
      type: "note",
      state: value > 0 ? "on" : "off",
      channel,
      number,
      value,
    };
  }
  if (status === 0x80) {
    return { type: "note", state: "off", channel, number, value: 0 };
  }
  if (status === 0xb0) {
    return { type: "cc", state: value >= 64 ? "on" : "off", channel, number, value };
  }
  return null;
}

function bindingKey(msg) {
  return `${msg.type}:${msg.channel}:${msg.number}`;
}

function formatBinding(bound) {
  if (!bound) return "Non attribué";
  const kind = bound.type === "note" ? `Note ${bound.number}` : `CC ${bound.number}`;
  return `Canal ${bound.channel} · ${kind}`;
}

function readStorage(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (error) {
    return fallback;
  }
}

function writeStorage(key, value) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch (error) {
    // Stockage plein ou bloqué : on continue sans mémoire, l'interface reste vraie.
  }
}

function sanitizeMapping(raw) {
  const clean = {};
  if (!raw || typeof raw !== "object") return clean;
  for (const [actionId, entry] of Object.entries(raw)) {
    if (!ACTION_IDS.has(actionId) || !entry || typeof entry !== "object") continue;
    const type = entry.type === "note" || entry.type === "cc" ? entry.type : null;
    const channel = Number(entry.channel);
    const number = Number(entry.number);
    if (!type) continue;
    if (!Number.isInteger(channel) || channel < 1 || channel > 16) continue;
    if (!Number.isInteger(number) || number < 0 || number > 127) continue;
    clean[actionId] = {
      type,
      channel,
      number,
      text: typeof entry.text === "string" ? entry.text.slice(0, MAX_INSERT_LEN) : "",
    };
  }
  return clean;
}

function sanitizeInputId(raw) {
  return typeof raw === "string" && raw ? raw.slice(0, 120) : ALL_INPUTS;
}

export function createMidiPanel({ actions = {}, $, el }) {
  let midiAccess = null;
  let selectedInputId = sanitizeInputId(readStorage(STORAGE_INPUT_KEY, ALL_INPUTS));
  let mapping = sanitizeMapping(readStorage(STORAGE_MAPPING_KEY, {}));
  let learningActionId = null;
  const pendingText = new Map();
  const lastTriggerAt = new Map();
  const ccHigh = new Map();

  function setStatus(text, isError = false) {
    const node = $("midi-status");
    if (!node) return;
    node.textContent = text;
    node.classList.toggle("midi-status-error", Boolean(isError));
  }

  function setActivity(text) {
    const node = $("midi-activity");
    if (node) node.textContent = text;
  }

  function persistMapping() {
    writeStorage(STORAGE_MAPPING_KEY, mapping);
  }

  // Anti-rebond par (type, canal, numéro) + front montant pour les CC : un
  // potentiomètre ou une pédale qui envoie 0..127 ne déclenche qu'au passage
  // à >= 64, une fois.
  function shouldTrigger(msg) {
    const key = bindingKey(msg);
    if (msg.type === "cc") {
      const wasHigh = ccHigh.get(key) === true;
      const isHigh = msg.value >= 64;
      ccHigh.set(key, isHigh);
      if (!isHigh || wasHigh) return false;
    } else if (msg.state !== "on") {
      return false;
    }
    const now = performance.now();
    const previous = lastTriggerAt.get(key) || 0;
    if (now - previous < DEBOUNCE_MS) return false;
    lastTriggerAt.set(key, now);
    return true;
  }

  function handleMidiEvent(inputId, event) {
    if (selectedInputId !== ALL_INPUTS && selectedInputId !== inputId) return;
    const msg = parseMidiMessage(event && event.data);
    if (!msg) return;
    setActivity(`${formatBinding(msg)} : ${msg.value}`);

    if (learningActionId) {
      if (msg.state !== "on") return;
      const text = mapping[learningActionId]?.text ?? pendingText.get(learningActionId) ?? "";
      mapping[learningActionId] = {
        type: msg.type,
        channel: msg.channel,
        number: msg.number,
        text: text.slice(0, MAX_INSERT_LEN),
      };
      pendingText.delete(learningActionId);
      learningActionId = null;
      persistMapping();
      renderLearnList();
      return;
    }

    if (!shouldTrigger(msg)) return;

    for (const [actionId, bound] of Object.entries(mapping)) {
      if (bound.type !== msg.type || bound.channel !== msg.channel) continue;
      if (bound.number !== msg.number) continue;
      const run = actions[actionId];
      if (typeof run === "function") run(bound.text);
    }
  }

  function attachInputs() {
    if (!midiAccess) return;
    const inputs = Array.from(midiAccess.inputs.values());
    const select = $("midi-input");
    if (select) {
      select.textContent = "";
      const all = el("option", null, "Tous les périphériques");
      all.value = ALL_INPUTS;
      select.appendChild(all);
      for (const input of inputs) {
        const option = el("option", null, input.name || `Périphérique ${input.id}`);
        option.value = input.id;
        select.appendChild(option);
      }
      if (!inputs.some((input) => input.id === selectedInputId)) {
        // Le périphérique choisi a disparu : repli sur « Tous », jamais un id fantôme.
        selectedInputId = ALL_INPUTS;
        writeStorage(STORAGE_INPUT_KEY, selectedInputId);
      }
      select.value = selectedInputId;
    }
    for (const input of inputs) {
      input.onmidimessage = (event) => handleMidiEvent(input.id, event);
    }
    setStatus(
      inputs.length
        ? `${inputs.length} périphérique(s) MIDI actif(s)`
        : "MIDI autorisé · aucun périphérique détecté"
    );
  }

  async function requestAccess() {
    if (!navigator.requestMIDIAccess) {
      setStatus("WebMIDI non disponible ou refusé", true);
      return;
    }
    try {
      midiAccess = await navigator.requestMIDIAccess({ sysex: false });
    } catch (error) {
      midiAccess = null;
      setStatus("WebMIDI non disponible ou refusé", true);
      return;
    }
    if (midiAccess && "onstatechange" in midiAccess) {
      midiAccess.onstatechange = () => attachInputs();
    }
    attachInputs();
  }

  function captureBinding(actionId, bound) {
    const wrap = el("div", "midi-row");
    wrap.appendChild(el("span", "midi-action-label", ALLOWED_ACTIONS.find((a) => a.id === actionId).label));
    const controls = el("div", "midi-row-controls");
    controls.appendChild(el("span", "midi-binding", formatBinding(bound)));

    const learning = learningActionId === actionId;
    const learn = el("button", learning ? "midi-btn midi-btn-learning" : "midi-btn", learning ? "Appuyez sur un pad…" : "Apprendre");
    learn.type = "button";
    learn.addEventListener("click", () => {
      learningActionId = learning ? null : actionId;
      renderLearnList();
    });
    controls.appendChild(learn);

    const clear = el("button", "midi-btn", "Effacer");
    clear.type = "button";
    clear.disabled = !bound;
    clear.addEventListener("click", () => {
      delete mapping[actionId];
      pendingText.delete(actionId);
      if (learningActionId === actionId) learningActionId = null;
      persistMapping();
      renderLearnList();
    });
    controls.appendChild(clear);
    wrap.appendChild(controls);

    const action = ALLOWED_ACTIONS.find((a) => a.id === actionId);
    if (action.hasText) {
      const textInput = el("input", "midi-insert-input");
      textInput.type = "text";
      textInput.name = `midi-insert-${actionId.replace(/[^a-z0-9]+/gi, "-")}`;
      textInput.setAttribute("aria-label", `${action.label} : texte à insérer`);
      textInput.placeholder = "Texte à insérer…";
      textInput.maxLength = MAX_INSERT_LEN;
      textInput.value = bound?.text || pendingText.get(actionId) || "";
      textInput.addEventListener("input", () => {
        const value = textInput.value.slice(0, MAX_INSERT_LEN);
        if (mapping[actionId]) {
          mapping[actionId].text = value;
          persistMapping();
        } else {
          // Pas encore de liaison : le texte attend la touche, sans fabriquer
          // une liaison fantôme sur une note arbitraire.
          pendingText.set(actionId, value);
        }
      });
      wrap.appendChild(textInput);
    }
    return wrap;
  }

  function renderLearnList() {
    const container = $("midi-learn-list");
    if (!container) return;
    container.textContent = "";
    for (const action of ALLOWED_ACTIONS) {
      container.appendChild(captureBinding(action.id, mapping[action.id]));
    }
  }

  function exportMapping() {
    const blob = new Blob([JSON.stringify(mapping, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = el("a", null, "");
    link.href = url;
    link.download = "uh-midi-mapping.json";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function wire() {
    const enable = $("midi-enable");
    if (enable) enable.addEventListener("click", requestAccess);
    const select = $("midi-input");
    if (select) {
      select.addEventListener("change", (event) => {
        selectedInputId = sanitizeInputId(event.target.value);
        writeStorage(STORAGE_INPUT_KEY, selectedInputId);
      });
    }
    const exporter = $("midi-export");
    if (exporter) exporter.addEventListener("click", exportMapping);
    renderLearnList();
  }

  function load() {
    renderLearnList();
    if (midiAccess) attachInputs();
  }

  return { wire, load };
}
