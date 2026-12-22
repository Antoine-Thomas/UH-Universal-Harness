// Cockpit vocal — fenetre modale independante, plein ecran, bulle / courbe reactive.
//
// Code original (MIT), zero dependance : Canvas 2D, Web Audio (AnalyserNode),
// SpeechRecognition et speechSynthesis du navigateur, sous la meme CSP que le reste
// du front (aucun script en ligne, aucun style en ligne, aucune ressource distante).
// Frontiere du module : il possede sa fenetre, son canvas et ses moteurs de voix.
// Il ne lit pas l'etat applicatif : l'envoi d'une phrase passe par `send(text)` (la
// porte unique du composeur), l'arret du tour par `stopTurn()`, et la disponibilite
// du tour par `canSend()`.

const TAU = Math.PI * 2;
//: Palette UH du cockpit vocal : emeraude pour la voix de l'utilisateur, doree pour
//: celle de l'IA, un gris-vert calme au repos. Contraste AA sur les deux themes.
const TEAL = "#2dd4bf";
const GOLD = "#fdc502";
//: Au repos : un gris-vert lisible sur chaque theme (le trait clair se perdrait
//: sur le fond pale, le trait sombre sur le panneau sombre).
const IDLE_DARK = "#8fc3bd";
const IDLE_LIGHT = "#4a7d78";
//: En theme clair, le trait s'assombrit (meme teinte) pour rester >= 3:1 sur le
//: fond pale ; le remplissage et la lueur gardent les teintes de la specification.
const TEAL_INK = "#0b7c74";
const GOLD_INK = "#a67c00";
//: Bande basse reservee au sous-titre et a la previsualisation : le trace ne
//: doit jamais passer sous les mots ("UH lit la reponse..." sur la courbe).
const SUBTITLE_BAND = 56;

function node(id) {
  return document.getElementById(id);
}

function withAlpha(hex, alpha) {
  const value = String(hex || "").replace("#", "");
  if (value.length !== 6) return `rgba(12, 159, 147, ${alpha})`;
  const r = parseInt(value.slice(0, 2), 16);
  const g = parseInt(value.slice(2, 4), 16);
  const b = parseInt(value.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function readFlag(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) return fallback;
    return raw === "1";
  } catch (error) {
    return fallback;
  }
}

function writeFlag(key, value) {
  try {
    window.localStorage.setItem(key, value ? "1" : "0");
  } catch (error) {
    // stockage indisponible : le reglage vaut pour cette session seulement
  }
}

function reducedMotion() {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch (error) {
    return false;
  }
}

//: Decoupe une reponse en phrases : une phrase = une prise de parole, pour pouvoir
//: arreter entre deux phrases (meme regle que la voix du navigateur d'audio.js).
function sentences(text) {
  const clean = String(text || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/[#*_>|]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!clean) return [];
  const parts = clean.match(/[^.!?…]+[.!?…]*/g) || [clean];
  return parts.map((part) => part.trim()).filter(Boolean);
}

export function createVoiceCockpit({ send, stopTurn, canSend }) {
  const view = {
    open: false,
    full: false,
    //: Mode ancre : bandeau dans le flux de `.main`, au-dessus du composeur. Une
    //: preference affichee (comme tts), pas un etat du tour ; defaut = modale.
    docked: readFlag("uh.voicecockpit.docked", false),
    mode: "bubble",
    subtitle: true,
    tts: readFlag("uh.voicecockpit.tts", true),
    //: Consentement explicite avant le premier usage de SpeechRecognition : dans
    //: Chrome et Edge, cette API envoie l'audio du micro aux serveurs de Google ou
    //: de Microsoft. Rien ne part sans cet accord, et UH ne peut pas l'empecher.
    consent: readFlag("uh.voicecockpit.stt-consent", false),
    wantListen: false,
    muted: false,
  };

  //: Interrupteur global --local-only / UH_ALLOW_REMOTE=0, lu par /api/status.
  //: Actif, la reconnaissance du navigateur est coupee : elle ferait sortir la voix
  //: de la machine alors que l'operateur a verrouille le local.
  //: fail-closed : tant que /api/status n'a pas repondu, l'etat est INCONNU et vaut
  //: verrou — aucune fenetre de quelques centaines de ms ou Parler serait actif.
  let localLock = false;
  let lockKnown = false;
  const LOCAL_LOCK_TEXT =
    "Mode local strict (local-only) : la reconnaissance vocale du navigateur est coupée, " +
    "car Chrome et Edge envoient l'audio du micro aux serveurs de Google ou de Microsoft. " +
    "La dictée du composer ou le chat texte restent utilisables.";
  const LOCK_PENDING_TEXT =
    "Vérification du mode local en cours : la reconnaissance vocale reste coupée tant que " +
    "/api/status n'a pas répondu.";

  //: Verrou d'envoi automatique : une phrase finale n'ouvre qu'un seul tour, et une
  //: phrase repetee par le moteur dans la meme fenetre n'est pas renvoyee.
  let autoPending = false;
  let lastPhrase = "";
  let lastPhraseAt = 0;

  const energy = {
    mic: 0,
    ai: 0,
    pulse: 0,
    speaking: false,
    streaming: false,
  };

  // --- moteurs micro / analyse ------------------------------------------------
  let micStream = null;
  let audioCtx = null;
  let analyser = null;
  let timeData = null;
  let freqData = null;

  // --- reconnaissance vocale --------------------------------------------------
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  let restartTimer = null;
  let restarts = 0;
  let micStarting = false;

  // --- synthese vocale --------------------------------------------------------
  let speakingNow = false;
  let speechRun = 0;

  // --- boucle de dessin -------------------------------------------------------
  let raf = 0;
  let lastFrameAt = 0;

  // --- miroir du fil ----------------------------------------------------------
  let mirrorQueued = false;

  function setStatus(text) {
    const box = node("voice-status");
    if (!box) return;
    box.textContent = text || "";
    box.hidden = !text;
  }

  function setPreview(text) {
    const box = node("voice-preview");
    if (!box) return;
    const clean = String(text || "").trim();
    box.textContent = clean;
    box.hidden = !clean;
    const sendBtn = node("voice-send");
    if (sendBtn) sendBtn.disabled = !clean;
  }

  function setCaption(text) {
    const box = node("voice-caption");
    if (box) box.textContent = text;
  }

  function listeningNow() {
    return view.wantListen && !view.muted;
  }

  function syncControls() {
    const talk = node("voice-talk");
    if (talk) {
      // Fail-closed : etat inconnu = verrou, jusqu'a la reponse de /api/status.
      const blocked = !lockKnown || localLock;
      talk.textContent = view.wantListen ? "Arrêter l'écoute" : "Parler";
      talk.setAttribute("aria-pressed", view.wantListen ? "true" : "false");
      talk.disabled = blocked;
      talk.title = blocked ? (lockKnown ? LOCAL_LOCK_TEXT : LOCK_PENDING_TEXT) : "";
    }
    const mute = node("voice-mute");
    if (mute) {
      mute.textContent = view.muted ? "Reprendre" : "Muet";
      mute.setAttribute("aria-pressed", view.muted ? "true" : "false");
      mute.disabled = !lockKnown || localLock;
    }
    const reset = node("voice-consent-reset");
    if (reset) {
      // Le retrait d'accord n'existe que lorsqu'un accord a ete donne.
      reset.hidden = !view.consent;
    }
    const tts = node("voice-tts");
    if (tts) {
      tts.setAttribute("aria-checked", view.tts ? "true" : "false");
      tts.textContent = view.tts ? "Voix de l'IA : oui" : "Voix de l'IA : non";
    }
    const sub = node("voice-caption-toggle");
    if (sub) {
      sub.setAttribute("aria-checked", view.subtitle ? "true" : "false");
      sub.textContent = view.subtitle ? "Sous-titre : oui" : "Sous-titre : non";
    }
    const full = node("voice-fullscreen");
    if (full) {
      full.setAttribute("aria-pressed", view.full ? "true" : "false");
      full.textContent = view.full ? "⤡ Réduire" : "⤢ Plein écran";
    }
    const dock = node("voice-dock");
    if (dock) {
      dock.setAttribute("aria-pressed", view.docked ? "true" : "false");
      dock.textContent = view.docked ? "Détacher du chat" : "Ancrer au chat";
    }
    const bubble = node("voice-mode-bubble");
    const curve = node("voice-mode-curve");
    if (bubble && curve) {
      const isBubble = view.mode === "bubble";
      bubble.classList.toggle("active", isBubble);
      bubble.setAttribute("aria-selected", isBubble ? "true" : "false");
      curve.classList.toggle("active", !isBubble);
      curve.setAttribute("aria-selected", isBubble ? "false" : "true");
    }
    const modal = node("voice-cockpit");
    if (modal) modal.dataset.voiceMode = view.mode;
    const canvas = node("voice-canvas");
    if (canvas) canvas.dataset.mode = view.mode;
    const stage = modal ? modal.querySelector(".voice-stage") : null;
    if (stage) stage.classList.toggle("voice-no-sub", !view.subtitle);
    if (!listeningNow() && !energy.speaking && !energy.streaming) {
      setCaption(
        view.muted && view.wantListen
          ? "Micro en pause"
          : view.wantListen
            ? "À l'écoute…"
            : "Prêt — cliquez sur Parler",
      );
    }
  }

  // --- miroir du fil de discussion -------------------------------------------
  function mirrorThread() {
    const thread = node("voice-thread");
    const messages = node("messages");
    if (!thread || !messages) return;
    const rows = [...messages.children].filter((item) => item.classList.contains("msg"));
    const frag = document.createDocumentFragment();
    for (const row of rows) {
      const isUser = row.classList.contains("user");
      const isAssistant = row.classList.contains("assistant");
      const role = isUser ? "user" : isAssistant ? "assistant" : "system";
      const content = row.querySelector(".content");
      let text = (content ? content.textContent : row.textContent) || "";
      text = text.trim();
      if (!text && row.classList.contains("waiting")) text = "…";
      if (!text) continue;
      const item = document.createElement("div");
      item.className = `voice-msg voice-msg-${role}`;
      if (row.classList.contains("failed")) item.classList.add("failed");
      const who = document.createElement("span");
      who.className = "voice-msg-role";
      who.textContent = isUser ? "Vous" : isAssistant ? "UH" : "Note";
      const body = document.createElement("p");
      body.className = "voice-msg-text";
      body.textContent = text;
      item.appendChild(who);
      item.appendChild(body);
      frag.appendChild(item);
    }
    thread.replaceChildren(frag);
    thread.scrollTop = thread.scrollHeight;
  }

  function scheduleMirror() {
    if (mirrorQueued) return;
    mirrorQueued = true;
    window.requestAnimationFrame(() => {
      mirrorQueued = false;
      if (view.open) mirrorThread();
    });
  }

  // --- micro + analyseur (visuel) ---------------------------------------------
  async function startMic() {
    if (analyser) return true;
    if (micStarting) return false;
    const media = navigator.mediaDevices;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!media || typeof media.getUserMedia !== "function" || !Ctx) {
      setStatus(
        "Le micro n'est pas disponible dans ce navigateur (contexte sécurisé requis). Le chat texte reste utilisable.",
      );
      return false;
    }
    micStarting = true;
    try {
      micStream = await media.getUserMedia({ audio: true });
      // Un micro debranche (ou coupe par le systeme) termine sa piste sans erreur :
      // sans cette ecoute, l'anneau restait "a l'ecoute" sur un flux mort.
      for (const track of micStream.getTracks()) {
        track.addEventListener("ended", () => {
          if (!micStream || !micStream.getTracks().includes(track) || !view.wantListen) return;
          view.wantListen = false;
          setStatus("Micro débranché ou coupé — le chat texte reste utilisable.");
          stopCapture();
        });
      }
      audioCtx = new Ctx();
      if (audioCtx.state === "suspended" && typeof audioCtx.resume === "function") {
        audioCtx.resume().catch(() => {});
      }
      const source = audioCtx.createMediaStreamSource(micStream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.75;
      source.connect(analyser);
      timeData = new Uint8Array(analyser.fftSize);
      freqData = new Uint8Array(analyser.frequencyBinCount);
      return true;
    } catch (error) {
      const reason = (error && error.name) || "";
      setStatus(
        reason === "NotAllowedError"
          ? "Micro refusé : autorisez le micro dans le navigateur. Le chat texte reste utilisable."
          : `Micro indisponible : ${(error && error.message) || "raison inconnue"}. Le chat texte reste utilisable.`,
      );
      stopMic();
      return false;
    } finally {
      micStarting = false;
    }
  }

  function stopMic() {
    if (micStream) {
      for (const track of micStream.getTracks()) {
        try {
          track.stop();
        } catch (error) {
          // une piste deja terminee n'est pas une erreur
        }
      }
      micStream = null;
    }
    if (audioCtx && typeof audioCtx.close === "function") {
      audioCtx.close().catch(() => {});
    }
    audioCtx = null;
    analyser = null;
    timeData = null;
    freqData = null;
    energy.mic = 0;
  }

  // --- reconnaissance vocale --------------------------------------------------
  function startRecognition() {
    if (!Recognition || !view.wantListen || view.muted) return;
    if (rec) {
      try {
        rec.stop();
      } catch (error) {
        // deja arretee
      }
    }
    rec = new Recognition();
    rec.lang = "fr-FR";
    rec.continuous = true;
    rec.interimResults = true;
    rec.onresult = (event) => {
      restarts = 0;
      let interim = "";
      let settled = "";
      const results = event.results || [];
      for (let i = event.resultIndex || 0; i < results.length; i += 1) {
        const item = results[i];
        const piece = String((item && item[0] && item[0].transcript) || "");
        if (item && item.isFinal) settled += piece;
        else interim += piece;
      }
      if (settled.trim()) {
        const phrase = settled.trim();
        const nowMs = Date.now();
        if (phrase === lastPhrase && nowMs - lastPhraseAt < 2500) {
          // Le moteur peut repeter une phrase finale : elle n'est envoyee qu'une fois.
          return;
        }
        setPreview("");
        if (autoPending) {
          // Un tour issu du vocal court deja : nouvelle phrase gardee sous la main,
          // jamais un second envoi automatique.
          setPreview(phrase);
          return;
        }
        if (canSend()) {
          autoPending = true;
          lastPhrase = phrase;
          lastPhraseAt = nowMs;
          setCaption("Envoi…");
          send(phrase);
        } else {
          setPreview(phrase);
          setStatus("Un tour est déjà en cours : la phrase est gardée, envoyez-la à la main.");
        }
      } else {
        setPreview(interim);
      }
    };
    rec.onerror = (event) => {
      const code = String((event && event.error) || "");
      if (code === "not-allowed" || code === "service-not-allowed" || code === "audio-capture") {
        view.wantListen = false;
        setStatus(
          code === "audio-capture"
            ? "Aucun micro détecté : vérifiez le périphérique d'entrée. Le chat texte reste utilisable."
            : "Micro refusé : autorisez le micro dans le navigateur. Le chat texte reste utilisable.",
        );
        stopCapture();
      }
    };
    rec.onend = () => {
      if (view.wantListen && !view.muted && restarts < 20) {
        // Le navigateur coupe l'ecoute apres une pause : on reprend, borne pour ne
        // pas relancer a vide indefiniment.
        restarts += 1;
        restartTimer = window.setTimeout(() => {
          if (view.wantListen && !view.muted) startRecognition();
        }, 250);
      } else if (view.wantListen && !view.muted && restarts >= 20) {
        view.wantListen = false;
        setStatus("Écoute arrêtée après plusieurs reprises. Cliquez sur Parler pour reprendre.");
        stopCapture();
      }
      syncControls();
    };
    try {
      rec.start();
      syncControls();
    } catch (error) {
      // Une ecoute deja demarree (InvalidStateError) n'est pas une panne.
    }
  }

  async function startCapture() {
    if (!view.wantListen || view.muted) return;
    if (!Recognition) {
      view.wantListen = false;
      setStatus(
        "La reconnaissance vocale n'est pas disponible dans ce navigateur. Le chat texte reste utilisable.",
      );
      syncControls();
      return;
    }
    setStatus("");
    setCaption("À l'écoute…");
    startMic().catch(() => {});
    startRecognition();
    syncControls();
  }

  function stopCapture() {
    view.wantListen = false;
    if (restartTimer) window.clearTimeout(restartTimer);
    restartTimer = null;
    const current = rec;
    rec = null;
    if (current) {
      try {
        current.stop();
      } catch (error) {
        // deja arretee
      }
    }
    stopMic();
    setPreview("");
    syncControls();
  }

  function stopListening() {
    view.wantListen = false;
    stopCapture();
  }

  function showConsent() {
    const panel = node("voice-consent");
    if (!panel) return;
    panel.hidden = false;
    setCaption("Consentement requis");
    const allow = node("voice-consent-allow");
    if (allow) allow.focus();
  }

  function hideConsent() {
    const panel = node("voice-consent");
    if (panel) panel.hidden = true;
  }

  function beginListening() {
    view.wantListen = true;
    if (view.muted) view.muted = false;
    setStatus("");
    startCapture().catch(() => {});
  }

  function consentAllow() {
    view.consent = true;
    writeFlag("uh.voicecockpit.stt-consent", true);
    hideConsent();
    beginListening();
  }

  function consentDeny() {
    hideConsent();
    setPreview("");
    setStatus(
      "Reconnaissance refusée : aucune voix n'est envoyée à un tiers. Le chat texte reste utilisable.",
    );
    syncControls();
  }

  function toggleTalk() {
    if (!lockKnown || localLock) {
      // Meme si le bouton etait force, le verrou (ou l'etat inconnu) gagne.
      stopListening();
      setStatus(lockKnown ? LOCAL_LOCK_TEXT : LOCK_PENDING_TEXT);
      return;
    }
    if (view.wantListen) {
      stopListening();
      return;
    }
    if (!Recognition) {
      // Pas de consentement a demander : il n'y a rien a demarrer. startCapture
      // posera la phrase francaise qui garde le chat texte utilisable.
      beginListening();
      return;
    }
    if (!view.consent) {
      // Rien ne part avant un accord explicite : la voix du navigateur part chez un tiers.
      showConsent();
      return;
    }
    beginListening();
  }

  function toggleMute() {
    if (!lockKnown || localLock) return;
    view.muted = !view.muted;
    if (view.muted) {
      if (restartTimer) window.clearTimeout(restartTimer);
      restartTimer = null;
      const current = rec;
      rec = null;
      if (current) {
        try {
          current.stop();
        } catch (error) {
          // deja arretee
        }
      }
      stopMic();
      setStatus("Micro en pause.");
    } else {
      setStatus("");
      if (view.wantListen) startCapture().catch(() => {});
    }
    syncControls();
  }

  // --- synthese vocale --------------------------------------------------------
  function pickVoice(synth, callback, timeoutMs = 1500) {
    const first = typeof synth.getVoices === "function" ? synth.getVoices() || [] : [];
    if (first.length) {
      callback(first);
      return;
    }
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      if (typeof synth.removeEventListener === "function") {
        synth.removeEventListener("voiceschanged", onChange);
      }
      let list = [];
      try {
        list = typeof synth.getVoices === "function" ? synth.getVoices() || [] : [];
      } catch (error) {
        list = [];
      }
      callback(list);
    };
    function onChange() {
      finish();
    }
    if (typeof synth.addEventListener === "function") {
      synth.addEventListener("voiceschanged", onChange);
    }
    window.setTimeout(finish, timeoutMs);
  }

  function frenchVoice(voices) {
    const list = Array.isArray(voices) ? voices : [];
    const french = list.filter((voice) => /^fr([-_]|$)/i.test(String((voice && voice.lang) || "")));
    const local = french.find((voice) => voice && voice.localService !== false);
    if (local) return local;
    const anyLocal = list.find((voice) => voice && voice.localService !== false);
    return french[0] || anyLocal || null;
  }

  function cancelSpeech() {
    speechRun += 1;
    speakingNow = false;
    energy.speaking = false;
    const synth = window.speechSynthesis;
    if (synth && typeof synth.cancel === "function") {
      try {
        synth.cancel();
      } catch (error) {
        // rien a annuler
      }
    }
  }

  function speakAnswer(text) {
    const synth = window.speechSynthesis;
    if (!view.tts || !synth || typeof synth.speak !== "function") return;
    const lines = sentences(text);
    if (!lines.length) return;
    cancelSpeech();
    const run = speechRun;
    pickVoice(synth, (voices) => {
      if (run !== speechRun || !view.open) return;
      const voice = frenchVoice(voices);
      let index = 0;
      speakingNow = true;
      energy.speaking = true;
      const next = () => {
        if (run !== speechRun) return;
        if (index >= lines.length) {
          speakingNow = false;
          energy.speaking = false;
          setCaption(listeningNow() ? "À l'écoute…" : "Prêt — cliquez sur Parler");
          return;
        }
        const line = lines[index];
        index += 1;
        let utterance;
        try {
          utterance = new window.SpeechSynthesisUtterance(line);
        } catch (error) {
          speakingNow = false;
          energy.speaking = false;
          return;
        }
        utterance.lang = (voice && voice.lang) || "fr-FR";
        if (voice) utterance.voice = voice;
        utterance.onend = next;
        utterance.onerror = () => {
          speakingNow = false;
          energy.speaking = false;
        };
        try {
          synth.speak(utterance);
        } catch (error) {
          speakingNow = false;
          energy.speaking = false;
        }
      };
      next();
    });
  }

  // --- dessin : bulle vocale et courbe synthetique ---------------------------
  function drawBubble(ctx, width, height, now, amp, color, stroke) {
    const cx = width / 2;
    const cy = height / 2;
    const base = Math.min(width, height) * 0.2;
    const breathe = 0.04 * Math.sin(now * 0.0011);
    const core = base * (1 + amp * 0.55 + breathe);

    const glow = ctx.createRadialGradient(cx, cy, core * 0.15, cx, cy, core * 1.9);
    glow.addColorStop(0, withAlpha(color, 0.42 + amp * 0.25));
    glow.addColorStop(0.55, withAlpha(color, 0.14));
    glow.addColorStop(1, withAlpha(color, 0));
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, core * 1.9, 0, TAU);
    ctx.fill();

    for (let ring = 0; ring < 3; ring += 1) {
      const radius = core * (1 - ring * 0.18);
      ctx.beginPath();
      const steps = 96;
      for (let i = 0; i <= steps; i += 1) {
        const angle = (i / steps) * TAU;
        const wobble =
          Math.sin(angle * (3 + ring) + now * (0.0012 + ring * 0.0007) + ring) *
            (0.05 + amp * 0.22) +
          Math.sin(angle * (5 + ring * 2) - now * 0.0018) * (0.02 + amp * 0.08);
        const r = radius * (1 + wobble);
        const x = cx + Math.cos(angle) * r;
        const y = cy + Math.sin(angle) * r;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.strokeStyle = withAlpha(stroke, 0.85 - ring * 0.22);
      ctx.lineWidth = 2.6 - ring * 0.5;
      ctx.stroke();
    }

    ctx.fillStyle = withAlpha(color, 0.92);
    ctx.beginPath();
    ctx.arc(cx, cy, core * (0.2 + amp * 0.12), 0, TAU);
    ctx.fill();
  }

  function drawCurve(ctx, width, height, now, amp, color, stroke, source) {
    const mid = height * 0.42;
    const bars = Math.max(24, Math.min(72, Math.floor(width / 12)));
    const barTop = height * 0.7;

    if (source === "user" && analyser && freqData) {
      analyser.getByteFrequencyData(freqData);
    }

    ctx.strokeStyle = withAlpha(stroke, 0.22);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, mid);
    ctx.lineTo(width, mid);
    ctx.stroke();

    ctx.beginPath();
    const steps = Math.max(2, Math.floor(width / 2));
    for (let i = 0; i <= steps; i += 1) {
      const p = i / steps;
      let value;
      if (source === "user" && timeData) {
        value = ((timeData[Math.floor(p * (timeData.length - 1))] - 128) / 128) * 1.6;
      } else {
        const envelope = Math.sin(Math.PI * p);
        value =
          envelope *
          (0.7 * Math.sin(p * 22 + now * 0.006) + 0.3 * Math.sin(p * 41 - now * 0.009)) *
          (0.18 + amp * 1.5);
      }
      const y = mid + value * height * 0.32;
      const x = p * width;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = withAlpha(stroke, 0.95);
    ctx.lineWidth = 2.4;
    ctx.lineJoin = "round";
    ctx.stroke();

    const gap = width / bars;
    const barWidth = Math.max(2, gap * 0.52);
    ctx.fillStyle = withAlpha(stroke, 0.7);
    for (let i = 0; i < bars; i += 1) {
      const p = i / (bars - 1 || 1);
      let level;
      if (source === "user" && freqData) {
        const bin = Math.floor(p * (freqData.length - 1) * 0.6);
        level = (freqData[bin] || 0) / 255;
      } else {
        const carrier = 0.5 + 0.5 * Math.sin(i * 0.9 + now * 0.004);
        level = Math.max(0, amp * carrier * (1 - p * 0.55));
      }
      const barHeight = Math.max(2, level * height * 0.26);
      const x = i * gap + (gap - barWidth) / 2;
      ctx.fillRect(x, barTop + (height * 0.26 - barHeight), barWidth, barHeight);
    }
  }

  function frame(now) {
    raf = window.requestAnimationFrame(frame);
    const canvas = node("voice-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const width = Math.max(1, canvas.clientWidth);
    const height = Math.max(1, canvas.clientHeight);
    if (
      canvas.width !== Math.round(width * dpr) ||
      canvas.height !== Math.round(height * dpr)
    ) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    let micNow = 0;
    if (analyser && timeData) {
      analyser.getByteTimeDomainData(timeData);
      let sum = 0;
      for (let i = 0; i < timeData.length; i += 1) {
        const v = (timeData[i] - 128) / 128;
        sum += v * v;
      }
      micNow = Math.min(1, Math.sqrt(sum / timeData.length) * 3.4);
    }
    const dt = Math.min(0.06, (now - lastFrameAt) / 1000 || 0.016);
    lastFrameAt = now;
    energy.mic += (micNow - energy.mic) * (micNow > energy.mic ? 0.4 : 0.09);
    energy.pulse = Math.max(0, energy.pulse - dt * 2.2);

    let aiFloor = 0;
    if (energy.speaking) {
      aiFloor = 0.34 + 0.16 * Math.sin(now / 170) + 0.1 * Math.sin(now / 61);
    } else if (energy.streaming) {
      aiFloor = 0.16 + 0.08 * Math.sin(now / 240);
    }
    const aiNow = Math.min(1, Math.max(0, aiFloor) + energy.pulse * 0.7);
    energy.ai += (aiNow - energy.ai) * (aiNow > energy.ai ? 0.45 : 0.08);

    const listening = listeningNow();
    const userActive = listening && energy.mic > 0.045;
    const aiActive = energy.ai > 0.05;
    const source = userActive && energy.mic >= energy.ai ? "user" : aiActive ? "ai" : "idle";
    const amp = source === "user" ? energy.mic : source === "ai" ? energy.ai : 0;
    const dark = document.documentElement.getAttribute("data-theme") === "dark";
    let color;
    let stroke;
    if (source === "user") {
      color = TEAL;
      stroke = dark ? TEAL : TEAL_INK;
    } else if (source === "ai") {
      color = GOLD;
      stroke = dark ? GOLD : GOLD_INK;
    } else {
      color = dark ? IDLE_DARK : IDLE_LIGHT;
      stroke = color;
    }
    const slow = reducedMotion() ? 0.35 : 1;
    // Le trace vit au-dessus de la bande du sous-titre, jamais dessous.
    const drawable = Math.max(48, height - SUBTITLE_BAND);
    if (view.mode === "curve") {
      drawCurve(ctx, width, drawable, now * slow, amp, color, stroke, source);
    } else {
      drawBubble(ctx, width, drawable, now * slow, amp, color, stroke);
    }
  }

  function startLoop() {
    if (raf) return;
    lastFrameAt = 0;
    raf = window.requestAnimationFrame(frame);
  }

  function stopLoop() {
    if (raf) window.cancelAnimationFrame(raf);
    raf = 0;
  }

  // --- ouverture / plein ecran -------------------------------------------------
  let opener = null;

  // --- mode ancre -------------------------------------------------------------
  // Le cockpit est un seul composant a deux etats : modale (dialog, voile, piege de
  // tabulation) ou bandeau (region, dans le flux de .main, au-dessus du composer).
  function applyDock() {
    const modal = node("voice-cockpit");
    if (!modal) return;
    modal.classList.toggle("voice-docked", view.docked);
    if (view.docked) {
      modal.setAttribute("role", "region");
      modal.removeAttribute("aria-modal");
    } else {
      modal.setAttribute("role", "dialog");
      modal.setAttribute("aria-modal", "true");
    }
    const backdrop = node("voice-backdrop");
    // Le voile n'existe qu'en modale ouverte : en bandeau il n'y a rien à assombrir,
    // et repasser en plein écran depuis l'ancrage doit le retrouver.
    if (backdrop) backdrop.hidden = view.docked || !view.open;
    const openBtn = node("voice-open");
    if (openBtn) {
      // Un bandeau n'est pas un dialogue : l'annonce suit l'etat reel.
      if (view.docked) openBtn.removeAttribute("aria-haspopup");
      else openBtn.setAttribute("aria-haspopup", "dialog");
    }
  }

  function setDocked(next) {
    const wanted = Boolean(next);
    // Exclusivite : plein ecran et ancre ne sont jamais actifs ensemble.
    if (wanted && view.full) setFull(false);
    view.docked = wanted;
    writeFlag("uh.voicecockpit.docked", view.docked);
    applyDock();
    // En bandeau la page n'est pas verrouillee (pas de body.modal-open) ; en modale
    // ouverte elle l'est, comme avant.
    if (view.open) document.body.classList.toggle("modal-open", !view.docked);
    syncControls();
  }

  function toggleDock() {
    setDocked(!view.docked);
  }

  function setFull(next) {
    view.full = Boolean(next);
    if (view.full && view.docked) setDocked(false);
    const modal = node("voice-cockpit");
    if (modal) modal.classList.toggle("voice-full", view.full);
    setCaption(
      energy.speaking
        ? "UH lit la réponse…"
        : energy.streaming
          ? "UH répond…"
          : listeningNow()
            ? "À l'écoute…"
            : "Prêt — cliquez sur Parler",
    );
    syncControls();
  }

  function openCockpit(trigger) {
    const modal = node("voice-cockpit");
    if (!modal) return;
    opener = trigger || document.activeElement;
    view.open = true;
    applyDock();
    modal.hidden = false;
    // En ancre le chat reste defilable et tape : pas de verrou de page, pas de focus
    // vole au composer. En modale, rien ne change par rapport a avant.
    if (!view.docked) document.body.classList.add("modal-open");
    const button = node("voice-open");
    if (button) button.setAttribute("aria-expanded", "true");
    mirrorThread();
    syncControls();
    if (!lockKnown) setStatus(LOCK_PENDING_TEXT);
    else if (localLock) setStatus(LOCAL_LOCK_TEXT);
    startLoop();
    if (!view.docked) modal.focus({ preventScroll: true });
  }

  function closeCockpit() {
    const modal = node("voice-cockpit");
    const backdrop = node("voice-backdrop");
    if (!modal) return;
    stopListening();
    cancelSpeech();
    stopLoop();
    // Rouvrir le cockpit le retrouve calme : aucune energie residuelle du tour precedent.
    energy.mic = 0;
    energy.ai = 0;
    energy.pulse = 0;
    energy.streaming = false;
    autoPending = false;
    hideConsent();
    view.open = false;
    setFull(false);
    modal.hidden = true;
    if (backdrop) backdrop.hidden = true;
    document.body.classList.remove("modal-open");
    setPreview("");
    setStatus("");
    const button = node("voice-open");
    if (button) button.setAttribute("aria-expanded", "false");
    if (opener && typeof opener.focus === "function") opener.focus();
    opener = null;
  }

  function sendNow() {
    const preview = node("voice-preview");
    const text = (preview ? preview.textContent : "").trim();
    if (!text) return;
    if (!canSend()) {
      setStatus("Un tour est déjà en cours : attendez la fin ou cliquez sur Arrêter.");
      return;
    }
    setPreview("");
    setStatus("");
    setCaption("Envoi…");
    send(text);
  }

  function stopEverything() {
    // Stop coupe tout : la parole, le tour, et le micro (aucune piste ne reste ouverte).
    stopListening();
    cancelSpeech();
    energy.ai = 0;
    energy.pulse = 0;
    energy.streaming = false;
    autoPending = false;
    if (typeof stopTurn === "function") {
      try {
        stopTurn();
      } catch (error) {
        // un tour deja clos n'a rien a arreter
      }
    }
    setStatus("Arrêté : parole, tour et micro coupés.");
    setCaption("Arrêté");
  }

  //: Point d'entree d'app.js : le verrou local vient de /api/status (relu au chargement).
  function setLocalLock(locked) {
    lockKnown = true;
    localLock = Boolean(locked);
    if (localLock) {
      hideConsent();
      stopListening();
      if (view.open) setStatus(LOCAL_LOCK_TEXT);
    } else if (view.open && node("voice-status") && !node("voice-status").hidden) {
      setStatus("");
    }
    syncControls();
  }

  //: Retire l'accord donne : la prochaine fois, Parler redemande le consentement.
  function consentReset() {
    view.consent = false;
    writeFlag("uh.voicecockpit.stt-consent", false);
    stopListening();
    hideConsent();
    setStatus(
      "Accord retiré : la reconnaissance vocale ne se relancera pas sans un nouvel accord.",
    );
    syncControls();
  }

  function setMode(mode) {
    view.mode = mode === "curve" ? "curve" : "bubble";
    syncControls();
  }

  function toggleSubtitle() {
    view.subtitle = !view.subtitle;
    syncControls();
  }

  function toggleTts() {
    view.tts = !view.tts;
    writeFlag("uh.voicecockpit.tts", view.tts);
    if (!view.tts) cancelSpeech();
    syncControls();
  }

  // --- clavier (Echap / F11 / piege de tabulation) ---------------------------
  function focusables() {
    const modal = node("voice-cockpit");
    if (!modal) return [];
    return [...modal.querySelectorAll("button, [href], input, select, textarea")].filter(
      (item) => !item.hidden && !item.disabled && item.offsetParent !== null,
    );
  }

  function trapTab(event) {
    const modal = node("voice-cockpit");
    if (!modal || modal.hidden || event.key !== "Tab") return;
    // Un bandeau n'est pas modal : la tabulation suit l'ordre normal du document.
    if (view.docked) return;
    const nodes = focusables();
    if (!nodes.length) return;
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    const active = document.activeElement;
    if (event.shiftKey && (active === first || active === modal || !modal.contains(active))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (active === last || !modal.contains(active))) {
      event.preventDefault();
      first.focus();
    }
  }

  function onKeyDown(event) {
    const modal = node("voice-cockpit");
    if (!modal || modal.hidden) return;
    if (event.key === "Escape") {
      // En mode ancre, le cockpit est un bandeau du chat : Echap ne ferme rien,
      // la croix seule ferme. En modale, Echap est au cockpit (reduit puis ferme).
      if (view.docked) return;
      // Echap appartient au cockpit tant qu'il est ouvert : sans l'arret, le meme
      // evenement repliait aussi le panneau de droite.
      event.stopImmediatePropagation();
      event.preventDefault();
      if (view.full) setFull(false);
      else closeCockpit();
      return;
    }
    if (event.key === "F11") {
      event.preventDefault();
      event.stopImmediatePropagation();
      setFull(!view.full);
      return;
    }
    trapTab(event);
  }

  // --- branchement DOM --------------------------------------------------------
  function wire() {
    const openBtn = node("voice-open");
    if (openBtn) {
      openBtn.addEventListener("click", (event) => {
        event.stopPropagation();
        openCockpit(event.currentTarget);
      });
    }
    const closeBtn = node("voice-close");
    if (closeBtn) closeBtn.addEventListener("click", () => closeCockpit());
    const backdrop = node("voice-backdrop");
    if (backdrop) backdrop.addEventListener("click", () => closeCockpit());
    const modal = node("voice-cockpit");
    if (modal) {
      modal.addEventListener("click", (event) => {
        // Un clic dans la fenetre n'est pas un clic dans le vide autour d'elle.
        event.stopPropagation();
      });
    }
    const full = node("voice-fullscreen");
    if (full) full.addEventListener("click", () => setFull(!view.full));
    const dock = node("voice-dock");
    if (dock) dock.addEventListener("click", () => setDocked(!view.docked));
    const bubble = node("voice-mode-bubble");
    if (bubble) bubble.addEventListener("click", () => setMode("bubble"));
    const curve = node("voice-mode-curve");
    if (curve) curve.addEventListener("click", () => setMode("curve"));
    const talk = node("voice-talk");
    if (talk) talk.addEventListener("click", () => toggleTalk());
    const sendBtn = node("voice-send");
    if (sendBtn) sendBtn.addEventListener("click", () => sendNow());
    const mute = node("voice-mute");
    if (mute) mute.addEventListener("click", () => toggleMute());
    const tts = node("voice-tts");
    if (tts) {
      const synth = window.speechSynthesis;
      if (!synth || typeof synth.speak !== "function") {
        tts.disabled = true;
        tts.title = "La synthèse vocale du navigateur n'est pas disponible.";
      }
      tts.addEventListener("click", () => toggleTts());
    }
    const sub = node("voice-caption-toggle");
    if (sub) sub.addEventListener("click", () => toggleSubtitle());
    const stop = node("voice-stop");
    if (stop) stop.addEventListener("click", () => stopEverything());
    const allow = node("voice-consent-allow");
    if (allow) allow.addEventListener("click", () => consentAllow());
    const deny = node("voice-consent-deny");
    if (deny) deny.addEventListener("click", () => consentDeny());
    const reset = node("voice-consent-reset");
    if (reset) reset.addEventListener("click", () => consentReset());

    document.addEventListener("keydown", onKeyDown);
    const messages = node("messages");
    if (messages && typeof window.MutationObserver === "function") {
      const observer = new window.MutationObserver(() => scheduleMirror());
      observer.observe(messages, {
        childList: true,
        subtree: true,
        characterData: true,
      });
    }
    window.addEventListener("pagehide", () => {
      stopListening();
      cancelSpeech();
    });
    // Le bandeau ancre vit dans le flux de `.main`, juste au-dessus du composeur :
    // un seul deplacement, fait une fois. En modale le cockpit reste `position: fixed`
    // et `.layout` n'a ni transform ni filter : son centrage ne bouge pas.
    const composer = node("composer");
    if (composer && composer.parentNode && modal) {
      composer.parentNode.insertBefore(modal, composer);
    }
    applyDock();
    syncControls();
  }

  // --- points d'entree du tour (appeles par app.js) ---------------------------
  function onToken() {
    energy.streaming = true;
    energy.pulse = Math.min(1, energy.pulse + 0.28);
    setCaption("UH répond…");
  }

  function onAnswerDone(text) {
    energy.streaming = false;
    if (speakingNow) return;
    const body = String(text || "");
    if (view.tts && body.trim()) {
      setCaption("UH lit la réponse…");
      speakAnswer(body);
    } else {
      setCaption(listeningNow() ? "À l'écoute…" : "Prêt — cliquez sur Parler");
    }
  }

  function onTurnEnd() {
    energy.streaming = false;
    autoPending = false;
  }

  return {
    wire,
    open: openCockpit,
    close: closeCockpit,
    setLocalLock,
    // Exposes pour les autres entrees d'interface (un pad MIDI ne fait qu'appeler
    // ces gestes-la : Parler, ancrer, muet, stop).
    toggleTalk,
    setDocked,
    toggleDock,
    onToken,
    onAnswerDone,
    onTurnEnd,
  };
}
