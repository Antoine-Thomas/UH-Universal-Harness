"""Quelles demandes déclenchent le refus de fabriquer une image.

`wants_generation` est le **déclencheur** du garde-fou : c'est lui qui décide si le
tour reçoit la notice et si les outils d'image sont retirés. Mesuré le 03/12, il ne
reconnaissait que six verbes (`IMAGE_MAKING_VERBS`) alors qu'une seconde liste,
`GENERATION_WORDS`, en contenait douze : « fais un dessin de chat », « crée une image
de chat », « fais-moi une illustration » et « make me a picture » passaient donc sans
retrait — `execute_code` restait offert, et matplotlib pouvait dessiner.

Les cas négatifs comptent autant : un graphique, une capture d'écran ou une recherche
de photo ne doivent pas être traités comme une fabrication, sinon le garde-fou retire
le seul outil utile.
"""

from __future__ import annotations

import pytest

from uh import intent


@pytest.mark.parametrize(
    "prompt",
    [
        # verbes explicites (déjà reconnus)
        "dessine-moi un chien",
        "peins un portrait",
        "génère une image de montagne",
        "draw a cat",
        # verbes explicites manquants
        "fais un dessin de chat",
        "illustre ce poème",
        "sketch a portrait",
        # verbe générique + objet visuel : la seconde règle
        "fais-moi une illustration de chat",
        "crée une image de chat",
        "cree une image de chat",
        "fais-moi un visuel",
        "invente une affiche pour le concert",
        "dessine un logo",
        "make me a picture of a cat",
        "create an image of a dog",
    ],
)
def test_a_creation_request_is_recognised(prompt: str) -> None:
    assert intent.wants_generation(prompt) is True, prompt


@pytest.mark.parametrize(
    "prompt",
    [
        # chercher une image existante
        "trouve une photo de chat",
        "donne-moi une image de la tour Eiffel",
        # rendre un graphique : le seul usage légitime du code
        "fais un graphique des ventes",
        "trace la courbe des températures",
        "fais un schéma du flux",
        "fais un diagramme de séquence",
        # lire, écrire, corriger, converser
        "lis README.md",
        "corrige le bug du routeur",
        "écris un article sur les images",
        "quelle heure est-il ?",
        # lire l'écran n'est pas dessiner
        "fais une capture d'écran",
    ],
)
def test_a_request_that_creates_no_picture_is_not_a_creation_request(prompt: str) -> None:
    assert intent.wants_generation(prompt) is False, prompt


def test_the_public_list_cannot_drift_from_the_rules() -> None:
    """Il y avait deux listes de verbes qui ne disaient pas la même chose.

    C'est la cause de quatre faux négatifs mesurés : `wants_generation` en
    reconnaissait six, `GENERATION_WORDS` en annonçait douze. Le contrôle est
    désormais structurel — chaque mot annoncé est utilisé par une règle, et chaque
    verbe déclenche dans une phrase réelle.
    """
    stems = {verb.strip() for verb in intent.IMAGE_MAKING_VERBS}
    stems |= set(intent.GENERIC_CREATION_VERBS)
    for word in intent.GENERATION_WORDS:
        if word == "dessin de":
            # « dessin » est un objet, pas un verbe : c'est « fais un dessin de chat »
            # qui déclenche, par la phrase à complément direct.
            assert "dessin" in intent.DRAWN_OBJECTS
            continue
        assert word.strip() in stems, word
        assert intent.wants_generation(f"{word} une image de chat") is True, word


@pytest.mark.parametrize(
    "prompt",
    [
        # effets de bord mesurés le 03/12 après unification : ces demandes ne
        # fabriquent aucune image, et le garde leur retirait pourtant le seul outil
        # utile (`web_image_search`, `read_file`, `execute_code`).
        "fais une recherche d'image de la tour Eiffel",
        "fais un rapport sur les images médicales",
        "fais un résumé de cette image",
        "fais voir une image de chat",
        "fais un tableau des images par page",
        "fais une liste d'images libres de droits",
        "fais un site avec des images",
        "fais un fichier image.png",
        "fais un graphique avec des images",
        "crée un dossier images",
        "analyse les images du dossier",
    ],
)
def test_a_generic_verb_is_not_enough_without_the_object(prompt: str) -> None:
    """« fais une recherche d'image » n'est pas « fais une image ».

    Le verbe générique doit avoir l'objet visuel pour complément direct, avec son
    article : sinon « fais un rapport sur les images » devenait une demande de dessin.
    """
    assert intent.wants_generation(prompt) is False, prompt
