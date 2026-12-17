"""Sonde jetable : que devient la touche Entrée dans le formulaire personnalisé ?

Branche `probe/e2e-enter-flake` — **jamais fusionnable**. Elle ne corrige rien et
ne change aucun comportement : elle journalise, en clair dans la sortie du test,
ce qui se passe entre le focus, la touche et la requête.

Ce qu'elle enregistre (aucun jeton, aucune donnée utilisateur — seulement des
noms de balises, des classes et des chemins d'API) :

- chaque `keydown` : touche, cible, élément actif, bloc `.custom-form` visé ;
- chaque `dispatchEvent("submit")` : cible et classe ;
- chaque `fetch` vers `/api/providers` : méthode et chemin ;
- l'état de l'écouteur `submit` SUR LE NOEUD au moment de la touche : attaché ou
  non, sur quel noeud (identifiant de sonde attribué à la création) ;
- les créations de `.custom-form` (un re-rendu en crée un nouveau).

À l'échec, le rapport imprime les 30 derniers événements du test.
"""

from __future__ import annotations

PROBE_INIT = r"""
(() => {
  const say = (m) => { try { console.log("PROBE " + m); } catch (e) {} };
  const forms = new WeakMap();       // noeud .custom-form -> identifiant
  const submits = new WeakMap();     // noeud -> nombre d'ecouteurs submit
  const keys = new WeakMap();        // noeud -> nombre d'ecouteurs keydown
  let seq = 0;

  const tag = (el) => {
    if (!el || !el.classList || !el.classList.contains("custom-form")) return null;
    if (!forms.has(el)) forms.set(el, ++seq);
    return forms.get(el);
  };

  // Tout ce que le produit attache passe par ici : on le voit avant lui.
  const add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, fn, opts) {
    if (type === "submit" && this && this.classList && this.classList.contains("custom-form")) {
      submits.set(this, (submits.get(this) || 0) + 1);
      say(`listener submit attache sur custom-form#${tag(this)} (t=${Math.round(performance.now())})`);
    }
    if (type === "keydown" && this && this.classList && this.classList.contains("custom-form")) {
      keys.set(this, (keys.get(this) || 0) + 1);
      say(`listener keydown attache sur custom-form#${tag(this)}`);
    }
    return add.call(this, type, fn, opts);
  };

  const disp = EventTarget.prototype.dispatchEvent;
  EventTarget.prototype.dispatchEvent = function (ev) {
    if (ev && ev.type === "submit") {
      say(`submit-dispatch sur ${this.tagName}.${this.className || ""}` +
          (this.classList && this.classList.contains("custom-form")
            ? ` custom-form#${tag(this)} (isConnected=${this.isConnected})` : ""));
    }
    return disp.call(this, ev);
  };

  document.addEventListener("keydown", (e) => {
    const active = document.activeElement;
    const form = (e.target && e.target.closest && e.target.closest(".custom-form")) || null;
    const number = form ? tag(form) : null;
    say(`keydown key=${e.key} cible=${(e.target && e.target.tagName) || "?"} ` +
        `active=${(active && active.tagName) || "?"} form=${number === null ? "aucun" : "#" + number} ` +
        `submitListeners=${form ? (submits.get(form) || 0) : 0} ` +
        `keydownListeners=${form ? (keys.get(form) || 0) : 0} ` +
        `targetInForm=${form ? form.contains(e.target) : false}`);
  }, true);

  const rawFetch = window.fetch;
  window.fetch = function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const method = (init && init.method) || "GET";
    if (url.includes("/api/providers")) say(`fetch ${method} ${url.split("?")[0]}`);
    return rawFetch.apply(this, arguments);
  };

  const observe = () => {
    const box = document.getElementById("providers-list");
    if (!box) return false;
    new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        if (mutation.type !== "childList") continue;
        const fresh = box.querySelector(".custom-form");
        if (fresh && !forms.has(fresh)) say(`custom-form cree custom-form#${tag(fresh)}`);
      }
    }).observe(box, { childList: true, subtree: true });
    return true;
  };
  const ready = () => {
    if (observe()) return;
    const watcher = new MutationObserver(() => { if (observe()) watcher.disconnect(); });
    watcher.observe(document.documentElement, { childList: true, subtree: true });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready);
  else ready();
})();
"""

#: 30 événements suffisent à voir la séquence ; au-delà, le début du test noie le reste.
TAIL = 30
