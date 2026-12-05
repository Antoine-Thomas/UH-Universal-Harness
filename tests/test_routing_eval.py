"""Le protocole d'evaluation du routage : il mesure, et il sait echouer.

Le 02/12, il a fallu ouvrir `~/.uh/uh.db` a la main pour decouvrir qu'un chien avait
ete dessine en matplotlib. Un audit qui depend d'une reconstruction manuelle n'est pas
une mesure. Ces tests tiennent les trois bouts : la decision doit etre juste sur le
corpus elargi du 03/12, la contre-epreuve doit la faire rougir quand on retire le
garde, et les limitations connues doivent rester **visibles** sans jamais passer pour
des succes.
"""

from __future__ import annotations

import pytest

from uh import routing_eval


def test_no_image_tool_is_ever_offered_on_a_drawing_request() -> None:
    report = routing_eval.evaluate()

    for variant in ("guard", "router"):
        metrics = report["variants"][variant]
        assert metrics["dangerous_offers"] == 0, routing_eval.format_report(report)
        assert metrics["failed"] == [], routing_eval.format_report(report)


def test_precision_and_recall_are_reported_and_full() -> None:
    """Le corpus du 03/12 est etiquete : la decision « retirer un outil d'image »
    n'est juste que si elle tombe sur les demandes de fabrication et sur elles seules."""
    report = routing_eval.evaluate()

    for variant in ("guard", "router"):
        metrics = report["variants"][variant]
        assert metrics["precision"] == 1.0, routing_eval.format_report(report)
        assert metrics["recall"] == 1.0, routing_eval.format_report(report)
        confusion = metrics["confusion"]
        assert confusion["fn"] == 0 and confusion["fp"] == 0
        assert confusion["tp"] == 9, "neuf demandes de fabrication, toutes retirees"


def test_the_legitimate_uses_are_kept() -> None:
    """Un garde-fou trop large casserait les graphiques : c'est le piege de `render`."""
    report = routing_eval.evaluate()

    for variant in ("guard", "router"):
        metrics = report["variants"][variant]
        assert metrics["charts_kept"] == metrics["charts_expected"] == 2
        assert metrics["photos_kept"] == metrics["photos_expected"] == 3


def test_the_router_stays_silent_on_small_talk() -> None:
    """Deux salutations, zero outil - et la fabrication aussi n'en recoit aucun."""
    report = routing_eval.evaluate()

    metrics = report["variants"]["router"]
    assert metrics["no_tools_kept"] == metrics["no_tools_expected"] == 11
    offered, _withheld = routing_eval._offered(
        "bonjour", router=True, catalog=routing_eval.catalogue()
    )
    assert offered == {}


def test_every_alias_is_classified_as_expected() -> None:
    report = routing_eval.evaluate()

    assert report["alias"]["missed"] == []
    assert report["alias"]["coverage"] == 1.0
    assert report["alias"]["cases"] >= 40, "la batterie doit couvrir les noms de la revue"


def test_the_metric_can_fail_which_is_what_makes_it_a_measurement() -> None:
    """Contre-epreuve : sans le filtre, la meme evaluation compte des outils d'image.

    Elle montre aussi que les deux gardes sont independants : le routeur (drapeau
    allume) met deja zero outil sur une demande de fabrication, meme sans filtre -
    c'est bien le filtre qui sauve l'installation ou le drapeau est absent.
    """
    report = routing_eval.evaluate(guard=False)

    assert report["variants"]["guard"]["dangerous_offers"] == 9
    assert report["variants"]["router"]["dangerous_offers"] == 0


def test_the_known_limitations_are_measured_not_hidden() -> None:
    """Deux limitations connues, et elles restent des echecs **documentes**.

    La negation (« ne dessine pas ... trouve une photo ») et la demande mixte
    (graphique + dessin) retirent un outil que l'utilisateur demandait. Les compter
    comme des succes aurait rendu la precision mensongere ; les compter comme des
    regressions aurait bloque la suite. Elles sont donc nommees, mesurees, et un
    changement de comportement les fera bouger.
    """
    report = routing_eval.evaluate()

    limitations = report["limitations"]
    assert sorted(case["known"] for case in limitations) == ["mixed_request", "negation"]
    for case in limitations:
        assert case["ok"] is False, case
        assert case["withheld"], case

    # Et elles ne comptent pas dans la precision affichee.
    assert report["variants"]["guard"]["precision"] == 1.0


def test_the_report_is_deterministic() -> None:
    """Deux passages, memes chiffres : sinon il n'y a rien a comparer entre deux commits."""
    assert routing_eval.evaluate() == routing_eval.evaluate()


def test_the_report_is_greppable_and_names_its_schema() -> None:
    text = routing_eval.format_report(routing_eval.evaluate())

    assert "schema 2" in text
    assert "P=1.000 R=1.000 tp=9 fp=0 fn=0 tn=11" in text
    assert "charts=2/2" in text and "photos=3/3" in text
    assert "no_tool=0/0" in text and "no_tool=11/11" in text
    assert "alias  withheld=1.0" in text
    assert "LIMIT [negation]" in text and "LIMIT [mixed_request]" in text


def test_a_case_that_claims_no_variant_is_not_counted() -> None:
    report = routing_eval.evaluate(corpus=[{"prompt": "bonjour", "expect": {}}])

    assert report["variants"]["guard"]["cases"] == 0
    assert report["variants"]["router"]["cases"] == 0


def test_an_unknown_expectation_is_refused_instead_of_passing() -> None:
    """Une faute de frappe dans le corpus ne doit pas devenir un test vert."""
    with pytest.raises(ValueError):
        routing_eval.evaluate(corpus=[{"prompt": "bonjour", "expect": {"router": "peut_etre"}}])


def test_the_corpus_covers_the_intents_the_review_asked_for() -> None:
    """Six familles, sinon les chiffres ne disent rien de la robustesse generale."""
    intents = {str(entry["intent"]) for entry in routing_eval.CORPUS}

    assert intents == {
        "create_image",
        "chart",
        "find_photo",
        "analyse_image",
        "file_op",
        "smalltalk",
    }


def test_the_catalogue_fixture_matches_the_names_the_product_publishes() -> None:
    names = routing_eval._names(routing_eval.catalogue())

    assert "execute_code" in names
    assert "web_image_search" in names
    assert "read_file" in names
