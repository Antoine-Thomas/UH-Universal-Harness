"""Consentement cloud depuis la bulle d'erreur : lire d'abord, accepter ensuite.

Deux refus exacts du serveur (``console.py`` _ChainProvider et
``router/policy.py`` ensure_consent) deviennent une phrase et un bouton, jamais
une commande ou une variable à taper. Le clic ouvre une confirmation qui montre
l'avertissement du serveur (``settings.warning``), nomme le fournisseur visé et
dit que l'accord est écrit dans la configuration. Le PUT n'est envoyé qu'à
l'acceptation explicite, chaque refus n'active que son propre réglage, et le
message n'est renvoyé que sur « Renvoyer le message ».
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from _static_source import script_text

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "uh" / "web" / "static" / "app.js"

KEEP = pytest.mark.skipif(not APP.is_file(), reason="web assets absent")

ERROR_BLOCK_START = "const HTTP_TEXTS = {"
CONSENT_BLOCK_START = "function errorButton("
CONSENT_BLOCK_END = "// Adds the technical detail (collapsed)"

FALLBACK_MESSAGE = (
    "omnirouter n'a pas répondu (transport) ; la bascule vers deepseek est un "
    "fournisseur cloud et n'a pas été tentée. Pour l'autoriser : UH_ALLOW_REMOTE_FALLBACK=1"
)
LOCAL_ONLY_MESSAGE = (
    "router: remote providers are disabled (local-only). "
    "Enable them with: uh config set allow_remote true"
)
LOCKED_MESSAGE = (
    "ollama n'a pas répondu (transport) ; la bascule vers deepseek est un "
    "fournisseur cloud et n'a pas été tentée. Interrupteur global actif : "
    "--local-only / UH_ALLOW_REMOTE=0."
)
FALLBACK_LINE = (
    "Votre message et les extraits joints quitteront cette machine pour un service tiers."
)
WARNING = (
    "This prompt will leave your machine and be sent to a third-party service.\n"
    "  Free tiers routinely keep requests and may use them for training."
)


def _block(start: str, end: str) -> str:
    script = script_text()
    assert start in script and end in script, "the error helpers moved"
    return script[script.index(start) : script.index(end)]


NODE_HARNESS = r"""
const calls = { puts: [], sent: [], notes: [], renders: [], badge: 0, reads: 0 };
const state = { lastUserText: "bonjour", privacySettings: null };
const serverSettings = {
  allow_remote: false,
  allow_remote_fallback: false,
  consent: false,
  warning: __WARNING__,
};

function makeNode(tag, cls, text) {
  const handlers = {};
  const node = {
    tag,
    className: cls || "",
    textContent: text || "",
    title: "",
    type: "",
    hidden: false,
    disabled: false,
    children: [],
    appendChild(child) { child.parent = this; this.children.push(child); return child; },
    addEventListener(event, fn) { (handlers[event] = handlers[event] || []).push(fn); },
    remove() {
      this.removed = true;
      if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this);
    },
    focus() { this.focused = true; },
    async click() {
      for (const fn of handlers.click || []) await fn({ currentTarget: this });
    },
  };
  return node;
}
function el(tag, cls, text) { return makeNode(tag, cls, text); }
function $(id) { return id === "router-settings" ? { id } : null; }
function canSend() { return true; }
function modelNote(message, kind) { calls.notes.push([message, kind]); }
function renderRouterSettings(settings) {
  calls.renders.push(settings);
  state.privacySettings = settings;
}
function renderPrivacyBadge() { calls.badge += 1; }
async function sendMessage(text, options) { calls.sent.push([text, options]); }
async function api(path, options) {
  if (path === "/api/router/settings" && !options) {
    calls.reads += 1;
    return { ...serverSettings };
  }
  if (path === "/api/router/settings" && options.method === "PUT") {
    const body = JSON.parse(options.body);
    calls.puts.push(body);
    Object.assign(serverSettings, body, { consent: Boolean(body.consent || serverSettings.consent) });
    return { ...serverSettings };
  }
  throw new Error("unexpected api " + path);
}
function findButton(node, label) {
  if (node.tag === "button" && node.textContent === label) return node;
  for (const child of node.children || []) {
    const found = findButton(child, label);
    if (found) return found;
  }
  return null;
}
function collectText(node) {
  let out = node.textContent || "";
  for (const child of node.children || []) out += "\n" + collectText(child);
  return out;
}
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

async function scenario(scope, provider, accept) {
  Object.assign(serverSettings, { allow_remote: false, allow_remote_fallback: false, consent: false });
  const box = makeNode("div");
  const action = errorButton("action", "", () => {});
  box.appendChild(action);
  calls.puts.length = 0;
  calls.sent.length = 0;
  calls.renders.length = 0;
  await askCloudConsent(box, { scope, provider }, action, "bonjour");
  const beforeAccept = {
    puts: calls.puts.length,
    sent: calls.sent.length,
    text: collectText(box),
    actionHidden: action.hidden,
  };
  if (!accept) {
    await findButton(box, "Annuler").click();
    await flush();
    return {
      beforeAccept,
      after: { puts: calls.puts.length, actionHidden: action.hidden, removed: box.children.length },
    };
  }
  await findButton(box, "J'accepte et j'enregistre").click();
  await flush();
  const resend = findButton(box, "Renvoyer le message");
  const afterAccept = {
    puts: calls.puts.slice(),
    sent: calls.sent.length,
    rendered: calls.renders.length,
    hasResend: Boolean(resend),
    text: collectText(box),
  };
  if (resend) {
    await resend.click();
    await flush();
  }
  return {
    beforeAccept,
    afterAccept,
    afterResend: { sent: calls.sent.slice() },
  };
}

(async () => {
  const humanized = __RAW_MESSAGES__.map((raw) => humanizeError(raw, "provider"));
  const noWarnBox = makeNode("div");
  const noWarnAction = errorButton("action", "", () => {});
  serverSettings.warning = "";
  calls.puts.length = 0;
  await askCloudConsent(noWarnBox, { scope: "fallback", provider: "deepseek" }, noWarnAction, "bonjour");
  const noWarn = { puts: calls.puts.length, text: collectText(noWarnBox) };
  serverSettings.warning = __WARNING__;
  const results = {
    humanized,
    noWarn,
    fallback: await scenario("fallback", "deepseek", true),
    remote: await scenario("remote", "", true),
    cancel: await scenario("fallback", "deepseek", false),
  };
  process.stdout.write(JSON.stringify(results));
})();
"""


def _run_node(tmp_path: Path, raw_messages: list[str]) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the static checks above still hold")
    harness = tmp_path / "consent_flow.js"
    script = NODE_HARNESS.replace("__WARNING__", json.dumps(WARNING)).replace(
        "__RAW_MESSAGES__", json.dumps(raw_messages)
    )
    harness.write_text(
        _block(ERROR_BLOCK_START, CONSENT_BLOCK_START)
        + "\n"
        + _block(CONSENT_BLOCK_START, CONSENT_BLOCK_END)
        + "\n"
        + script,
        encoding="utf-8",
    )
    done = subprocess.run(  # noqa: S603 - a path resolved above, no shell
        [node, str(harness)],
        capture_output=True,
        check=False,
        encoding="utf-8",
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@KEEP
def test_humanize_error_matches_the_two_exact_server_messages_only() -> None:
    block = _block(ERROR_BLOCK_START, CONSENT_BLOCK_START)
    assert (
        "la bascule vers ([A-Za-z0-9_.:-]+) est un fournisseur cloud et n'a pas été tentée" in block
    )
    assert (
        r"remote providers are disabled \(local-only\)\. Enable them with: uh config set allow_remote true"
        in block
    )
    assert "UH_ALLOW_REMOTE_FALLBACK=1" not in block.split("function humanizeError")[0], (
        "les phrases ne doivent pas se reposer sur la variable d'environnement"
    )


@KEEP
def test_the_confirmation_shows_the_server_warning_before_any_put(tmp_path: Path) -> None:
    results = _run_node(
        tmp_path,
        [FALLBACK_MESSAGE, LOCAL_ONLY_MESSAGE, "remote fallback exploded", LOCKED_MESSAGE],
    )

    blocked, local_only, broad, locked = results["humanized"]
    assert blocked["actions"] == ["allow_fallback", "reload"]
    assert blocked["consent"] == {"scope": "fallback", "provider": "deepseek"}
    assert blocked["text"] == (
        "Le moteur local n'a pas répondu et la bascule vers le cloud est bloquée : "
        "rien n'a quitté votre machine."
    )
    assert "UH_ALLOW_REMOTE_FALLBACK" not in blocked["text"]

    assert local_only["actions"] == ["allow_remote", "reload"]
    assert local_only["consent"] == {"scope": "remote", "provider": ""}
    assert local_only["text"] == (
        "Les fournisseurs distants sont désactivés : rien n'a été envoyé hors de votre machine."
    )
    assert "uh config set" not in local_only["text"]
    assert broad["actions"] == [], "un mot-clé isolé n'ouvre pas un écran de consentement"

    assert locked["actions"] == ["reload"], "aucun bouton ne promet de lever le verrou global"
    assert "consent" not in locked
    assert "interrupteur global local-only est actif" in locked["text"]
    assert "UH_ALLOW_REMOTE" not in locked["text"]
    assert "deepseek" not in locked["text"]

    no_warning = results["noWarn"]
    assert no_warning["puts"] == 0
    assert FALLBACK_LINE in no_warning["text"], (
        "sans settings.warning, une phrase fixe dit ce qui quitte la machine"
    )

    fallback = results["fallback"]
    before = fallback["beforeAccept"]
    assert before["puts"] == 0, "aucun PUT avant l'acceptation"
    assert before["sent"] == 0, "aucune requête de chat avant l'acceptation"
    assert before["actionHidden"] is True
    assert "third-party service" in before["text"], "l'avertissement du serveur est affiché"
    assert "deepseek" in before["text"], "le fournisseur visé est nommé"
    assert "enregistré dans la configuration" in before["text"]
    assert "à chaque conversation" in before["text"]

    after = fallback["afterAccept"]
    assert after["puts"] == [
        {"allow_remote": False, "allow_remote_fallback": True, "consent": True}
    ], "le repli seul est activé, allow_remote reste tel quel"
    assert after["rendered"] == 1, "le panneau est rafraîchi"
    assert after["hasResend"] is True, "on propose de renvoyer, sans renvoyer tout seul"
    assert after["sent"] == 0
    assert fallback["afterResend"]["sent"] == [["bonjour", {"retry": True}]]


@KEEP
def test_each_refusal_only_enables_its_own_setting_and_cancel_writes_nothing(
    tmp_path: Path,
) -> None:
    results = _run_node(tmp_path, [FALLBACK_MESSAGE, LOCAL_ONLY_MESSAGE])

    remote = results["remote"]
    assert remote["beforeAccept"]["puts"] == 0
    assert "les fournisseurs distants du routeur" in remote["beforeAccept"]["text"]
    assert remote["afterAccept"]["puts"] == [
        {"allow_remote": True, "allow_remote_fallback": False, "consent": True}
    ], "allow_remote seul est activé : le repli n'est pas demandé par ce refus"
    assert remote["afterAccept"]["sent"] == 0

    cancel = results["cancel"]
    assert cancel["beforeAccept"]["puts"] == 0
    assert cancel["after"]["puts"] == 0, "Annuler n'écrit rien"
    assert cancel["after"]["actionHidden"] is False, "le bouton d'origine revient"
    assert cancel["after"]["removed"] == 1


@KEEP
def test_the_click_path_never_sends_consent_without_the_accept_button() -> None:
    script = script_text()
    decorator = script[
        script.index("function decorateError(") : script.index("// --- cartes d'outils")
    ]
    assert 'action === "allow_fallback" || action === "allow_remote"' in decorator
    assert "askCloudConsent(" in decorator
    assert "enregistré dans la configuration" in decorator
    assert "et réessayer" not in decorator, "le libellé ne promet plus un renvoi automatique"
    helper = _block(CONSENT_BLOCK_START, CONSENT_BLOCK_END)
    assert helper.count("consent: true") == 1
    assert "\"J'accepte et j'enregistre\"" in helper
    assert '"Renvoyer le message"' in helper
    assert "settings.warning" in helper
    assert "CONSENT_FALLBACK_LINE" in helper, "pas de confirmation muette sans avertissement"
    assert "consent.checked" not in helper, "aucune case cochée par défaut"
