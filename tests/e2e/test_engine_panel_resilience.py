"""Lot 1 (audit UX U6/U7) — T1, T2, T4, T7 : preuves à l'écran et aux frontières.

Quatre garanties mesurées ici, chacune échoue sans son correctif :

* **T1 (U6f)** — la section du moteur local n'est jamais vidée avant la réponse de
  `/api/engine/status`, une réponse dépassée par un rendu plus récent est ignorée,
  et un scan plus ancien n'écrase pas un panneau déjà repeint ;
* **T2** — le message d'une action refusée (409 carte pleine, 504…) survit au
  re-rendu qui suit l'action, et ne part qu'au clic sur « Fermer » ;
* **T4** — « Charger <tag> » affiche le `detail` du serveur (avec la suggestion
  « Libérer la VRAM » sur un 409 carte pleine), garde la durée mesurée en cas de
  succès, et un verrou unique grise les autres actions pendant l'opération ;
* **T7** — « Démarrer le moteur local » désactivé porte une raison visible, liée
  par `aria-describedby`, pas seulement une infobulle.
"""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402

SCAN = {
    "profile": {
        "os": "Windows",
        "arch": "AMD64",
        "python": "3.10.0",
        "cpu": {"model": "test", "cores": 16},
        "ram": {"total_gb": 63.9, "free_gb": 38.4, "source": "test"},
        "disk": {"home_free_gb": None},
        "gpu": {
            "vendor": "nvidia",
            "name": "RTX 3070 Ti",
            "vram_total_gb": 8.0,
            "vram_free_gb": 6.05,
        },
        "unknown": ["disk_home_free_gb"],
    },
    "catalog": {"version": "1", "updated": "2026-11-27", "count": 0},
    "entry": None,
    "alternatives": [],
    "reasons": [],
}

CARD_FULL = (
    "la carte est pleine (0,6 Go libres sur 8,0) : arrêter le moteur qui la tient "
    "libère sa VRAM, puis démarrer"
)


def status(configured: bool, binary: str = "", model: str = "") -> dict:
    return {
        "llama": {
            "url": "http://127.0.0.1:8000",
            "port": 8000,
            "running": False,
            "managed": False,
            "pid": None,
            "configured": configured,
            "binary": binary,
            "model": model,
            "log": "C:/Users/x/.uh/engine.log",
            "size_gb": None,
            "budget_s": None,
            "oversized": False,
            "oversized_note": "",
        },
        "ollama": {"url": "http://127.0.0.1:11434", "running": True, "loaded": []},
        "holder_note": "",
        "vram": {"measured": True, "total_gb": 8.0, "used_gb": 7.4, "free_gb": 0.4},
        "gpu_processes": [],
        "ghost": False,
        "sentence": (
            "Aucun moteur local ne répond : UH peut démarrer le modèle choisi."
            if configured
            else "Ollama répond sur http://127.0.0.1:11434 : un tag Ollama se sert sans llama-server."
        ),
    }


def open_panel(page) -> None:
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.wait_for_timeout(200)
    page.click("#group-models")
    page.wait_for_timeout(150)
    page.click("#tab-machine")


def mock(page, payload: dict) -> None:
    page.route("**/api/machine/scan", lambda route: route.fulfill(status=200, json=SCAN))
    page.route("**/api/engine/status", lambda route: route.fulfill(status=200, json=payload))


def test_t2_an_action_error_survives_the_rerender_until_closed(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        mock(page, status(True, "C:/llama/llama-server.exe", "C:/models/qwen4.gguf"))
        page.route(
            "**/api/engine/start",
            lambda route: route.fulfill(status=409, json={"detail": CARD_FULL}),
        )
        open_panel(page)
        start = page.locator(
            "#machine-panel .engine-section button", has_text="Démarrer le moteur local"
        )
        start.wait_for(state="visible", timeout=20000)
        start.click()

        warning = page.locator("#machine-panel .engine-error")
        warning.wait_for(state="visible", timeout=20000)
        assert "la carte est pleine" in warning.inner_text()
        assert warning.get_attribute("role") == "alert"
        # Le re-rendu qui suit l'action a déjà eu lieu : le message doit toujours être là.
        page.wait_for_timeout(800)
        assert warning.count() == 1
        assert "la carte est pleine" in page.locator("#machine-panel").inner_text()
        assert warning.locator("button", has_text="Libérer la VRAM").count() == 1

        warning.locator("button", has_text="Fermer").click()
        warning.wait_for(state="detached", timeout=5000)
        assert "la carte est pleine" not in page.locator("#machine-panel").inner_text()
    finally:
        context.close()


def test_t7_the_disabled_start_button_names_its_reason_in_text(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        mock(page, status(False))
        open_panel(page)
        hint = page.locator("#machine-panel .engine-hint")
        hint.wait_for(state="visible", timeout=20000)
        assert hint.inner_text() == "Choisissez d'abord le binaire et le modèle ci-dessous."

        start = page.locator("#machine-panel button", has_text="Démarrer le moteur local")
        assert start.is_disabled()
        described = start.get_attribute("aria-describedby")
        assert described, "le bouton doit pointer vers sa raison par aria-describedby"
        assert page.eval_on_selector(f"#{described}", "el => el.textContent") == (
            "Choisissez d'abord le binaire et le modèle ci-dessous."
        )
    finally:
        context.close()


JS_HARNESS_PRELUDE = r"""
  const mod = await import('/static/machine.js');
  const status = (opts = {}) => ({
    llama: {
      url: 'http://127.0.0.1:8000', port: 8000, running: false, managed: false, pid: null,
      configured: Boolean(opts.configured), binary: opts.binary || '', model: opts.model || '',
      log: opts.log || 'C:/x/engine.log', size_gb: opts.size_gb ?? null,
      budget_s: opts.budget_s ?? null,
      oversized: Boolean(opts.oversized), oversized_note: opts.oversized_note || '',
    },
    ollama: { url: 'http://127.0.0.1:11434', running: opts.ollama !== false, loaded: opts.loaded || [] },
    holder_note: '',
    vram: { measured: true, total_gb: 8.0, used_gb: 2.1, free_gb: 5.7 },
    gpu_processes: [],
    ghost: false,
    sentence: opts.sentence || 'état neutre',
  });
  const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
  const button = (root, label) =>
    [...root.querySelectorAll('button')].find((node) => node.textContent === label);
"""


def test_t1_render_keeps_content_and_ignores_a_stale_response(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        result = page.evaluate(
            """async () => {
  %s
  const pending = [];
  const apiResult = (path) => new Promise((resolve) => pending.push({ path, resolve }));
  const container = document.createElement('div');
  document.body.appendChild(container);
  const panel = mod.createEnginePanel({ apiResult });
  const out = {};

  const first = panel.render(container);
  pending.shift().resolve({ ok: true, status: 200, body: status({ sentence: 'REPONSE FRAICHE' }) });
  await first;

  // Rendu en vol : la section et son contenu précédent restent en place.
  const second = panel.render(container);
  out.keptWhilePending = container.innerText.includes('REPONSE FRAICHE');
  const third = panel.render(container);
  out.singleSection = container.querySelectorAll('.engine-section').length === 1;

  const secondReq = pending.shift();
  const thirdReq = pending.shift();
  thirdReq.resolve({ ok: true, status: 200, body: status({ sentence: 'REPONSE FINALE' }) });
  await third;
  secondReq.resolve({ ok: true, status: 200, body: status({ sentence: 'REPONSE PERIMEE' }) });
  await second;
  await tick();
  out.finalText = container.innerText;
  out.staleIgnored = out.finalText.includes('REPONSE FINALE') && !out.finalText.includes('REPONSE PERIMEE');
  container.remove();
  return out;
}"""
            % JS_HARNESS_PRELUDE
        )
        assert result["keptWhilePending"] is True, "la section a été vidée avant la réponse"
        assert result["singleSection"] is True, "deux rendus concurrents ont créé deux sections"
        assert result["staleIgnored"] is True, result["finalText"]
    finally:
        context.close()


def test_t1_a_stale_machine_scan_does_not_overwrite_the_panel(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        result = page.evaluate(
            """async () => {
  %s
  const scanPayload = (raison) => ({
    profile: {
      os: 'Windows', arch: 'AMD64', python: '3.10',
      cpu: { model: 'test', cores: 8 },
      ram: { total_gb: 16, free_gb: 8 },
      disk: { home_free_gb: null },
      gpu: { name: 'RTX', vram_total_gb: 8, vram_free_gb: 5 },
      unknown: [],
    },
    entry: null, alternatives: [], reasons: [raison],
  });
  const realPanel = document.getElementById('machine-panel');
  if (realPanel) realPanel.id = 'machine-panel-app';
  const host = document.createElement('div');
  host.id = 'machine-panel';
  document.body.appendChild(host);
  const out = {};
  try {
    const pending = [];
    const apiResult = (path, options) => new Promise((resolve) => pending.push({ path, options, resolve }));
    const panel = mod.createMachinePanel({ apiResult, $: (id) => document.getElementById(id) });

    const firstScan = panel.loadMachinePanel();
    const firstReq = pending.shift();
    out.loadingText = host.innerText;

    const secondScan = panel.loadMachinePanel();
    const secondReq = pending.shift();
    secondReq.resolve({ ok: true, status: 200, body: scanPayload('RAISON FRAICHE') });
    await tick();
    const statusReq = pending.find((item) => item.path === '/api/engine/status');
    statusReq.resolve({ ok: true, status: 200, body: status({ sentence: 'moteur ok' }) });
    await secondScan;
    await tick();

    firstReq.resolve({ ok: true, status: 200, body: scanPayload('RAISON PERIMEE') });
    await firstScan;
    await tick();
    out.finalText = host.innerText;
    out.freshKept = out.finalText.includes('RAISON FRAICHE') && !out.finalText.includes('RAISON PERIMEE');
    out.hasEngineBlock = host.querySelectorAll('.engine-section').length === 1
      && out.finalText.includes('Moteur local');
  } finally {
    host.remove();
    if (realPanel) realPanel.id = 'machine-panel';
  }
  return out;
}"""
            % JS_HARNESS_PRELUDE
        )
        assert "Lecture de la machine par UHB" in result["loadingText"]
        assert result["freshKept"] is True, result["finalText"]
        assert result["hasEngineBlock"] is True, result["finalText"]
    finally:
        context.close()


def test_t4_load_tag_locks_other_actions_keeps_duration_and_shows_errors(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        result = page.evaluate(
            """async () => {
  %s
  const realSelect = document.getElementById('model-select');
  if (realSelect) realSelect.id = 'model-select-app';
  const select = document.createElement('select');
  select.id = 'model-select';
  select.innerHTML = '<option value="ollama/lfm3">lfm3</option>';
  select.value = 'ollama/lfm3';
  document.body.appendChild(select);
  const container = document.createElement('div');
  document.body.appendChild(container);
  const out = {};
  try {
    const pending = [];
    const apiResult = (path, options) => new Promise((resolve) => pending.push({ path, options, resolve }));
    const panel = mod.createEnginePanel({ apiResult });
    const baseStatus = () => status({ configured: false, ollama: true });

    const rendering = panel.render(container);
    pending.shift().resolve({ ok: true, status: 200, body: baseStatus() });
    await rendering;
    await tick();

    const load = button(container, 'Charger lfm3');
    out.loadVisible = Boolean(load);
    load.click();
    await tick();
    const loadReq = pending.shift();
    out.loadPath = loadReq.path;
    out.loadBody = JSON.parse(loadReq.options.body);
    out.loadLabel = load.textContent;
    const freeDuring = button(container, 'Libérer la VRAM');
    out.lockedDuringLoad = Boolean(freeDuring && freeDuring.disabled);

    loadReq.resolve({ ok: true, status: 200, body: { kind: 'ollama', model: 'lfm3' } });
    await tick();
    pending.shift().resolve({ ok: true, status: 200, body: baseStatus() });
    await tick();
    await tick();
    out.noteKept = /chargé en [0-9.]+ s/.test(container.innerText);
    const freeAfter = button(container, 'Libérer la VRAM');
    out.unlockedAfterLoad = Boolean(freeAfter && !freeAfter.disabled);

    // Deuxième clic : refus 409 carte pleine → le detail est dit, avec la suggestion.
    button(container, 'Charger lfm3').click();
    await tick();
    pending.shift().resolve({
      ok: false, status: 409,
      body: { detail: 'la carte est pleine (0,6 Go libres sur 8,0) : arrêter le moteur qui la tient libère sa VRAM, puis démarrer' },
    });
    await tick();
    pending.shift().resolve({ ok: true, status: 200, body: baseStatus() });
    await tick();
    await tick();
    out.errorVisible = container.innerText.includes('la carte est pleine');
    out.noteClearedByNextAction = !/chargé en [0-9.]+ s/.test(container.innerText);
    const errorBox = container.querySelector('.engine-error');
    out.suggestionInError = Boolean(errorBox && [...errorBox.querySelectorAll('button')]
      .some((node) => node.textContent === 'Libérer la VRAM'));
  } finally {
    select.remove();
    if (realSelect) realSelect.id = 'model-select';
    container.remove();
  }
  return out;
}"""
            % JS_HARNESS_PRELUDE
        )
        assert result["loadVisible"] is True
        assert result["loadPath"] == "/api/engine/start"
        assert result["loadBody"] == {"model": "lfm3", "provider": "ollama", "confirm": True}
        assert result["loadLabel"] == "Chargement…"
        assert result["lockedDuringLoad"] is True, (
            "les autres actions doivent être grisées pendant le chargement"
        )
        assert result["noteKept"] is True, "la durée mesurée doit rester affichée après le re-rendu"
        assert result["unlockedAfterLoad"] is True
        assert result["errorVisible"] is True, "le detail du 409 doit être affiché"
        assert result["noteClearedByNextAction"] is True
        assert result["suggestionInError"] is True, (
            "un 409 carte pleine doit proposer « Libérer la VRAM »"
        )
    finally:
        context.close()


HEAVY_NOTE = (
    "Modèle de démonstration : 20.3 Go pour 8.0 Go de VRAM — il tournera en "
    "débordant sur la RAM, lentement."
)


def test_t3_start_shows_budget_chrono_wait_step_log_and_stop(browser, server) -> None:
    """T3 — avant le clic : budget 203 s ; pendant : chrono, palier 10 s, journal, Arrêter."""
    context, page = open_app(browser, server)
    try:
        result = page.evaluate(
            """async () => {
  %s
  const pending = [];
  const apiResult = (path) => new Promise((resolve) => pending.push({ path, resolve }));
  const container = document.createElement('div');
  document.body.appendChild(container);
  const panel = mod.createEnginePanel({ apiResult });
  const out = {};
  try {
    const heavyOptions = {
      configured: true, binary: 'C:/llama/llama-server.exe',
      model: 'C:/models/Qwen4-35B-A3B-ngram-Q8_0.gguf',
      budget_s: 203, size_gb: 20.3, oversized: true,
      oversized_note: %s,
    };
    const rendering = panel.render(container);
    pending.shift().resolve({ ok: true, status: 200, body: status(heavyOptions) });
    await rendering;
    await tick();
    out.beforeClick = container.innerText;

    const start = button(container, 'Démarrer le moteur local');
    start.click();
    await tick();
    const startReq = pending.shift();
    out.startPath = startReq.path;
    out.duringStart = container.innerText;
    const stop = button(container, 'Arrêter');
    out.stopDuringStart = Boolean(stop && !stop.disabled);

    await new Promise((resolve) => setTimeout(resolve, 10600));
    out.afterTenSeconds = container.innerText;
    const clock = container.querySelector('.engine-clock');
    out.clockAfter = clock ? clock.textContent : '';

    stop.click();
    await tick();
    const stopReq = pending.shift();
    out.stopPath = stopReq ? stopReq.path : null;
    stopReq.resolve({ ok: true, status: 200, body: {} });
    await tick();
    const clockAtStop = container.querySelector('.engine-clock');
    out.clockAtStop = clockAtStop ? clockAtStop.textContent : '';
    await new Promise((resolve) => setTimeout(resolve, 1200));
    const clockAfterWait = container.querySelector('.engine-clock');
    out.clockAfterWait = clockAfterWait ? clockAfterWait.textContent : '';
    // Le 504 qui suit l'arrêt demandé ne doit pas s'afficher comme une panne.
    startReq.resolve({
      ok: false, status: 504,
      body: { detail: "llama-server n'a pas répondu sur http://127.0.0.1:8000 en 203 s" },
    });
    await tick();
    pending.shift().resolve({ ok: true, status: 200, body: status(heavyOptions) });
    await tick();
    await tick();
    out.afterStop = container.innerText;
  } finally {
    container.remove();
  }
  return out;
}"""
            % (JS_HARNESS_PRELUDE, json.dumps(HEAVY_NOTE))
        )
        assert "budget 203 s" in result["beforeClick"]
        assert "20.3 Go" in result["beforeClick"]
        assert "20.3 Go pour 8.0 Go de VRAM" in result["beforeClick"]
        assert result["startPath"] == "/api/engine/start"
        assert "Démarrage du moteur local" in result["duringStart"]
        assert "budget 203 s" in result["duringStart"]
        assert "C:/x/engine.log" in result["duringStart"]
        assert "débordement RAM inévitable" in result["duringStart"]
        assert result["stopDuringStart"] is True, (
            "« Arrêter » doit rester cliquable pendant le démarrage"
        )
        assert "Aucun signe depuis 10 s" in result["afterTenSeconds"], result["afterTenSeconds"]
        assert "écoulées" in result["clockAfter"]
        assert result["stopPath"] == "/api/engine/stop"
        assert result["clockAtStop"], "le chrono reste affiché après le clic sur Arrêter"
        assert result["clockAfterWait"] != result["clockAtStop"], (
            "le chrono continue d'avancer tant que le démarrage n'a pas rendu la main"
        )
        assert "Démarrage interrompu" in result["afterStop"]
        assert "n'a pas répondu" not in result["afterStop"]
    finally:
        context.close()


def test_t3_the_panel_announces_the_budget_before_the_click(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        heavy = status(True, "C:/llama/llama-server.exe", "C:/models/Qwen4-35B-A3B-ngram-Q8_0.gguf")
        heavy["llama"].update(
            {"budget_s": 203, "size_gb": 20.3, "oversized": True, "oversized_note": HEAVY_NOTE}
        )
        mock(page, heavy)
        open_panel(page)
        budget = page.locator("#machine-panel .engine-budget")
        budget.wait_for(state="visible", timeout=20000)
        text = budget.inner_text()
        assert "budget 203 s" in text, text
        assert "20.3 Go" in text, text
        assert "UH_LLAMA_START_TIMEOUT" in text, text
        assert "20.3 Go pour 8.0 Go de VRAM" in page.locator("#machine-panel").inner_text()
    finally:
        context.close()


def test_t5_an_oversized_ollama_model_is_named_in_the_panel(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        payload = status(False)
        payload["ollama"]["loaded"] = [
            {
                "name": "qwen3:8b",
                "vram_gb": 5.9,
                "size_gb": 20.3,
                "oversized": True,
                "expires_at": "",
            }
        ]
        payload["oversized_loaded_note"] = (
            "Modèle trop gros pour la carte — débordement RAM inévitable : "
            "`qwen3:8b` (20.3 Go pour 8.0 Go de VRAM)."
        )
        mock(page, payload)
        open_panel(page)
        warning = page.locator("#machine-panel .engine-oversized")
        warning.wait_for(state="visible", timeout=20000)
        text = warning.inner_text()
        assert "trop gros pour la carte" in text, text
        assert "débordement RAM inévitable" in text, text
        assert "qwen3:8b" in text, text
    finally:
        context.close()
