"""Lot 1 (audit UX U6/U7) — garde-fous de source pour T1, T2, T4, T7.

Les preuves de comportement vivent dans `tests/e2e/test_engine_panel_resilience.py`
(navigateur réel). Ce fichier garde les contrats qui ne doivent pas régresser
silencieusement dans `uh/web/static/machine.js` :

* T1/U6f — la cause mesurée du panneau vide était une variable locale `picker`
  qui masquait la fonction `picker()` (`TypeError: picker is not a function`,
  avalée par `.catch(() => {})`) ; plus aucun jeton de rendu/scan ne doit manquer ;
* T2 — l'erreur d'action est un état, pas un nœud jeté par le re-rendu ;
* T4 — le bouton « Charger <tag> » passe par le même verrou et le même chemin
  d'erreur que les autres actions ;
* T7 — la raison d'un bouton désactivé est un texte visible, lié par aria-describedby.
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "uh" / "web" / "static"
MACHINE = STATIC / "machine.js"


def _source() -> str:
    return MACHINE.read_text(encoding="utf-8")


def test_t1_the_dom_select_never_shadows_the_picker_function() -> None:
    source = _source()

    assert "function picker(container, llama)" in source, "la fabrique du formulaire manque"
    assert "box.appendChild(picker(container, llama))" in source, "le bloc doit l'appeler"
    assert not re.search(r"\bconst\s+picker\s*=", source), (
        "une variable locale `picker` masque la fonction du même nom "
        "(cause mesurée du panneau Machine vide)"
    )


def test_t1_render_has_a_monotonic_token_and_never_empties_before_the_answer() -> None:
    source = _source()
    render = source[
        source.index("async function render(container)") : source.index("return { render };")
    ]

    assert "let renderToken = 0;" in source
    assert "const token = ++renderToken;" in render
    assert "if (token !== renderToken) return;" in render
    # La section existante est réutilisée ; elle n'est vidée qu'après la réponse.
    assert "sectionOf(container)" in render
    assert render.index('await apiResult("/api/engine/status")') < render.index(
        'section.textContent = ""'
    )
    # Un défaut d'affichage ne laisse plus une section vide et muette.
    assert "catch (error)" in render and "Moteur local : ${" in render


def test_t1_machine_scan_has_its_own_monotonic_token() -> None:
    source = _source()
    load = source[
        source.index("async function loadMachinePanel()") : source.index(
            "// -- suivi d'un téléchargement"
        )
    ]

    assert "let scanToken = 0;" in source
    assert "const token = ++scanToken;" in load
    assert "if (token !== scanToken) return;" in load
    assert "keptEngine" in source, "la section moteur survit au re-rendu du profil"


def test_t2_the_action_error_is_state_kept_across_the_rerender() -> None:
    source = _source()

    assert "let lastError = null;" in source
    assert 'row.setAttribute("role", "alert")' in source
    assert 'action("Fermer"' in source
    assert "if (lastError) section.appendChild(errorNode(container));" in source


def test_t4_load_tag_shares_the_global_lock_and_reports_the_detail() -> None:
    source = _source()

    assert "async function loadTag(tag, container, button)" in source
    assert "function setLock(container, locked)" in source
    assert "suggestFreeVram" in source and "Libérer la VRAM" in source
    assert "lastNote =" in source and "chargé en ${seconds} s" in source
    assert "event.currentTarget" in source
    # Le verrou est posé et levé autour de l'action, pas laissé au hasard.
    load = source[source.index("async function loadTag(") : source.index("function block(")]
    assert load.count("setLock(container, true)") == 1
    assert load.count("setLock(container, false)") == 1


def test_t7_the_disabled_start_button_has_a_visible_reason() -> None:
    source = _source()

    assert "Choisissez d'abord le binaire et le modèle ci-dessous." in source
    assert 'start.setAttribute("aria-describedby", startHint.id)' in source
    assert "startHint.id = `engine-start-hint-${++hintSeq}`" in source
