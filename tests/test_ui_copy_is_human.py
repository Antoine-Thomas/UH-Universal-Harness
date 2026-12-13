"""La copie de l'interface parle à un humain, pas à un développeur. Mesures du 12/12.

Trois corrections mesurées sur les captures de l'opérateur :

* le bandeau des outils retirés listait dix-huit noms techniques
  (`mcp__atelier__list_directory`, `desktop_click`, …) dans un pavé jaune ;
* le panneau machine affichait « Aucun modèle du catalogue ne tient sur cette
  machine » juste au-dessus de « carte libérée : qwen2.5:7b tiendrait » ;
* un « salut » mettait 60 s — mesuré : 20 829 tokens de contexte coûtent 44,6 s de
  relecture (468 tok/s) avant le premier mot, alors qu'un modèle chargé répond en
  0,6 s. Le compteur de contexte doit le dire.
"""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "uh" / "web" / "static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def _function_body(source: str, name: str) -> str:
    start = source.index(f"function {name}(")
    end = source.find("\nfunction ", start + 1)
    return source[start : end if end != -1 else len(source)]


def test_the_withheld_banner_never_lists_raw_tool_names() -> None:
    body = _function_body(_read("app.js"), "withheldCard")

    assert "`${name}`" not in body, "les noms d'outils ne sont plus dans le texte"
    assert "card.title = names.join" in body, "ils restent en infobulle pour qui les cherche"
    assert "${count} outil${plural}" in body, "la carte dit combien d'outils sont concernés"


def test_the_withheld_banner_says_what_it_blocks_and_what_to_do() -> None:
    body = _function_body(_read("app.js"), "withheldCard")

    assert "Écriture et exécution sont désactivées" in body
    assert "Passer en mode dev" in body, "l'action reste à côté de la phrase"


def test_the_machine_panel_does_not_contradict_its_own_projection() -> None:
    source = _read("machine.js")

    assert "Aucun modèle du catalogue ne tient" not in source, "phrase fataliste supprimée"
    assert "Rien ne tient dans la mémoire libre à cet instant" in source


def test_a_long_context_announces_its_own_cost() -> None:
    source = _read("app.js")

    assert "LONG_CONTEXT_TOKENS" in source
    assert "s avant le 1er mot" in source, "le compteur dit le prix mesuré"
    assert "nouvelle discussion" in source, "et l'action qui le fait tomber à zéro"


def test_the_withheld_banner_is_a_thin_band_not_an_alarm() -> None:
    css = _read("style.css")
    start = css.index(".mode-card-inline {")
    block = css[start : css.index("}", start)]

    assert "padding: 7px 10px" in block, "bandeau fin"
    assert "color-mix(" in block, "teinte discrète plutôt qu'un aplat jaune"
    assert "border-left: 2px" in block


def test_the_long_context_colour_exists() -> None:
    assert ".telem-gauge-label.gauge-long" in _read("style.css")


def test_the_same_withheld_explanation_is_not_repeated_every_turn() -> None:
    """Mesuré le 12/12 : la carte revenait à chaque message, rien n'ayant changé."""
    client = _read("app.js")

    assert 'state.lastWithheldSignature = ""' in client, "le champ existe et se réinitialise"
    assert "if (signature === state.lastWithheldSignature) return null;" in client
    assert "state.lastWithheldSignature = signature;" in client


def test_changing_the_mode_makes_the_explanation_useful_again() -> None:
    body = _function_body(_read("app.js"), "applyMode")

    assert 'state.lastWithheldSignature = ""' in body, "changer de mode réarme la carte"
