"""G12 (a) — la phrase de bascule appartient au serveur, pas au client.

Quand la voix du navigateur échoue, `audio.js` bascule sur le serveur. La raison de
cette bascule vient de `capabilities.fallback` (`uh/audio/__init__.py`), et cette
raison est une **politique** : elle change sans que le client change. Écrite en dur
dans le client, l'écran finit par contredire la politique — le défaut que P2-10 a
corrigé sur le routage.

Ce test rend la phrase du serveur reconnaissable : si le client affiche autre chose,
il ne la lit pas.
"""

from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402

#: La phrase que seul le serveur connaît. Aucun littéral du client ne peut la deviner.
SERVER_SENTENCE = "le serveur prend le relais : quatre morceaux, voix locale prioritaire"

ANSWER = (
    "Première phrase de la réponse, assez longue pour être lue. "
    "Deuxième phrase, pour que le plan compte plusieurs morceaux. "
    "Troisième phrase, qui termine la réponse."
)

#: Une voix du navigateur qui échoue **tout de suite** : c'est le cas à mesurer.
FAILING_SYNTH = """
() => {
  window.__spoken = [];
  const listeners = [];
  // Une voix LOCALE existe : sans elle, `readAloud` ne tente rien et passe
  // directement au serveur — on ne mesurerait pas la bascule.
  let current = [];
  const voices = [{ name: "Voix française locale", lang: "fr-FR", localService: true }];
  window.SpeechSynthesisUtterance = function (text) {
    this.text = text;
    this.lang = "";
    this.voice = null;
  };
  const fake = {
    getVoices: () => current,
    addEventListener: (type, callback) => {
      if (type === "voiceschanged") listeners.push(callback);
    },
    removeEventListener: () => {},
    speak: (line) => {
      window.__spoken.push({ text: line.text });
      // L'échec réel de la Web Speech API : `error` au lieu de `end`.
      setTimeout(() => line.onerror && line.onerror(new Event("error")), 0);
    },
    cancel: () => {},
  };
  Object.defineProperty(window, "speechSynthesis", { configurable: true, get: () => fake });
  setTimeout(() => {
    current = voices;
    listeners.forEach((callback) => callback());
  }, 50);
}
"""


def seed_answer(server) -> str:
    from uh.store import Store

    store = Store(server.home / "uh.db")
    try:
        session_id = store.create_session(title="voix", model="stub:1b", provider="stub")
        store.append_messages(
            session_id,
            [
                {"role": "user", "content": "lis-moi cette réponse"},
                {"role": "assistant", "content": ANSWER},
            ],
        )
        return session_id
    finally:
        store.close()


def test_the_fallback_sentence_comes_from_the_server(browser, server) -> None:
    seed_answer(server)
    context, page = open_app(browser, server)
    try:
        page.route(
            "**/api/audio/capabilities",
            lambda route: route.fulfill(
                status=200,
                json={
                    "engines": [],
                    "tts": False,
                    "stt": False,
                    "cloud": {"policy": "ask", "consent_line": "test", "calls": 0},
                    "fallback": {"engine": "server", "info": SERVER_SENTENCE},
                    "heavy": {"fits": False, "free_gb": 0.0, "needed_gb": 4.2, "reason": "test"},
                },
            ),
        )

        def plan(route):
            # Le repli serveur part juste après l'échec : on le retient pour lire le
            # statut avant qu'il ne le remplace.
            time.sleep(4)
            route.fulfill(status=503, json={"detail": "pas de moteur"})

        page.route("**/api/audio/plan", plan)

        page.evaluate(FAILING_SYNTH)
        # Les voix arrivent par `voiceschanged` (50 ms). Sans voix, `readAloud` ne
        # tente rien et passe directement au serveur : on mesurerait le mauvais chemin.
        page.wait_for_function("() => window.speechSynthesis.getVoices().length > 0", timeout=5000)
        button = page.locator("#messages .answer-audio button").first
        button.wait_for(timeout=20000)
        # Le statut est écrit puis remplacé en quelques millisecondes (le repli
        # serveur enchaîne). On enregistre donc ce qu'il a affiché, au lieu de le
        # photographier à un instant qui n'est jamais le bon.
        # Un MutationObserver ne rend que la DERNIÈRE valeur quand deux écritures
        # tombent dans la même micro-tâche : la phrase du serveur serait perdue.
        # On enregistre donc chaque affectation de `textContent`, dans l'ordre.
        page.evaluate(
            """() => {
                const el = document.querySelector('#messages .answer-audio .tool-artifact-status');
                window.__statuses = [el.textContent];
                const desc = Object.getOwnPropertyDescriptor(Node.prototype, 'textContent');
                Object.defineProperty(el, 'textContent', {
                    configurable: true,
                    get() { return desc.get.call(el); },
                    set(value) { window.__statuses.push(String(value)); desc.set.call(el, value); },
                });
            }"""
        )
        button.click()
        page.wait_for_timeout(6000)

        seen = page.evaluate("() => window.__statuses")
        assert any(SERVER_SENTENCE in line for line in seen), (
            "la phrase de bascule du serveur n'a jamais été affichée : " + repr(seen)
        )
        assert any("voix du navigateur indisponible" in line for line in seen), seen
        assert page.evaluate("() => window.__spoken.length") >= 1, (
            "la voix du navigateur a bien été tentée"
        )
    finally:
        context.close()
