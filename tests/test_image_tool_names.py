"""Le garde-fou d'image, nom par nom.

Mesuré le 02/12 : le filtre comparait le nom **à l'identique**, donc
`mcp__positron__execute_code` — un second chemin vers un noyau Python, capable de
matplotlib — passait sans être retiré (9 noms sur 28 retenus). Une liste d'alias
n'aurait pas suffi : le prochain générateur s'appellera `draw_image`,
`comfyui_generate` ou `GenerateImage` avant qu'on l'ait écrit quelque part.

Ce fichier fixe la règle et son piège : `render_chart` commence par un verbe de
fabrication et ne fabrique aucune image — il doit rester offert. Une règle naïve sur
`render` casserait les graphiques, c'est-à-dire le seul usage légitime de
`execute_code`.
"""

from __future__ import annotations

import pytest

from uh import intent


class Toolset:
    """Un toolset minimal, avec la déclaration optionnelle de ses outils d'image."""

    def __init__(self, name: str, tools: list[str], creation_tools: tuple[str, ...] = ()) -> None:
        self.name = name
        self.tools = [
            {
                "type": "function",
                "function": {"name": tool, "description": "", "parameters": {"type": "object"}},
            }
            for tool in tools
        ]
        if creation_tools:
            self.creation_tools = creation_tools

    def call(self, name: str, args: dict) -> dict:
        return {"ok": True}


# --------------------------------------------------------------------------- #
# la batterie du 02/12 : 28 noms, dont 2 contournements mesurés
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("name", "withheld"),
    [
        # les noms qui étaient déjà couverts
        ("execute_code", True),
        ("web_image_search", True),
        ("image_generation", True),
        ("mcp.image_generation", True),
        ("mcp__uhb__image_generate", True),
        ("generate_image", True),
        ("mcp__comfy__generate_image", True),
        ("txt2img", True),
        ("img2img", True),
        # les deux contournements mesurés
        ("mcp__positron__execute_code", True),
        ("mcp.positron.execute_code", True),
        # les noms de générateurs qu'aucun marqueur ne contenait
        ("comfyui_generate", True),
        ("comfy_generate", True),
        ("draw_image", True),
        ("make_picture", True),
        ("render_illustration", True),
        ("paint_portrait", True),
        ("inpaint", True),
        ("upscale_image", True),
        # les noms qui doivent rester offerts
        ("image_search", False),
        ("search_images", False),
        ("read_image", False),
        ("view_image", False),
        ("image_analyse", False),
        ("generate", False),
        ("draw", False),
        ("fais_un_dessin", False),
        ("execute_code_absent", True),
    ],
)
def test_the_name_battery(name: str, withheld: bool) -> None:
    assert intent.answers_image_creation(name) is withheld, name


@pytest.mark.parametrize(
    "name",
    [
        "render_chart",
        "render_plot",
        "render_graph",
        "render_diagram",
        "make_chart",
        "create_chart",
        "draw_chart",
        "plot_images",
        "chart_image",
        "graph_image",
        "image_analysis",
        "describe_image",
        "caption_image",
        "ocr_image",
        "capture_screenshot",
    ],
)
def test_charts_reads_and_analysis_are_never_withheld(name: str) -> None:
    """Le piège du filtre : `render` est un verbe de fabrication, un graphique n'est
    pas une image demandée. Retirer cet outil casserait le seul usage légitime du
    rendu par code (G13, G14)."""
    assert intent.answers_image_creation(name) is False, name


@pytest.mark.parametrize(
    "name",
    [
        "GenerateImage",
        "generateImage",
        "DrawIllustration",
        "flux_generate_image",
        "mcp__sd__stable_diffusion",
        "mcp__comfy__sdxl_txt2img",
        "image_upscaler",
        "image_generator",
        "artwork_creator",
    ],
)
def test_future_generator_names_are_caught(name: str) -> None:
    """Un nom qu'on n'a pas écrit ici doit tomber quand même : casse, camelCase,
    pluriel, préfixe de serveur. C'est la garantie « pas de contournement par un
    nouveau nom »."""
    assert intent.answers_image_creation(name) is True, name


@pytest.mark.parametrize(
    "name", ["", "   ", "search_files", "write_file", "desktop_click", "mcp__atelier__read_file"]
)
def test_ordinary_tools_are_not_image_creation(name: str) -> None:
    assert intent.answers_image_creation(name) is False, name


# --------------------------------------------------------------------------- #
# revue indépendante du 03/12 : ce que ma propre règle laissait encore passer
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "name",
    [
        "execute-code",
        "Execute Code",
        "executeCode",
        "mcp.positron.execute.code.v2",
        "mcp__srv__execute_code__v2",
        "mcp__srv__execute-code",
    ],
)
def test_execute_code_stays_withheld_however_it_is_written(name: str) -> None:
    """La ponctuation ne doit pas rouvrir un noyau Python.

    Mesuré pendant la revue : `execute-code` et `mcp__srv__execute_code__v2` étaient
    offerts, parce que la comparaison portait sur `name.lower().startswith("execute_code")`
    et que `_short_name` ne gardait que le dernier segment (`v2`).
    """
    assert intent.answers_image_creation(name) is True, name


@pytest.mark.parametrize("name", ["openai_image_generate", "open_images_generator"])
def test_a_provider_prefix_does_not_hide_a_generator(name: str) -> None:
    """`open` était une exclusion par préfixe : `openai_image_generate` était offert."""
    assert intent.answers_image_creation(name) is True, name


@pytest.mark.parametrize(
    "name", ["general_image_analysis", "general_image_report", "general_image_tool"]
)
def test_general_is_not_a_generation_verb(name: str) -> None:
    """`gen` était un préfixe : `general_*` devenait un générateur d'images."""
    assert intent.answers_image_creation(name) is False, name


@pytest.mark.parametrize(
    "name",
    ["image_analysis", "image_descriptor", "image_ocr", "image_analyser"],
)
def test_analysis_is_an_exclusion_even_in_derived_forms(name: str) -> None:
    assert intent.answers_image_creation(name) is False, name


# --------------------------------------------------------------------------- #
# le filtre sur un catalogue : ce qui reste offert, et ce qui est nommé
# --------------------------------------------------------------------------- #
def test_the_catalogue_keeps_everything_that_is_not_an_image_tool() -> None:
    catalog = {
        "uhb": Toolset("uhb", ["execute_code", "uhb_status"]),
        "web_search": Toolset("web_search", ["web_search", "web_image_search"]),
        "file": Toolset("file", ["read_file", "write_file"]),
    }

    kept, withheld = intent.without_image_creation(catalog)

    assert sorted(withheld) == ["execute_code", "web_image_search"]
    offered = sorted(
        spec["function"]["name"] for toolset in kept.values() for spec in toolset.tools
    )
    assert offered == ["read_file", "uhb_status", "web_search", "write_file"]
    assert "uhb" in kept, "un toolset dont un seul outil est retiré garde les autres"


def test_a_toolset_can_declare_its_image_tools_whatever_their_name() -> None:
    """La déclaration gagne sur le nom : c'est la réponse au « le nom est la seule
    vérité ». Un adaptateur qui sait ce qu'il publie le dit, et le nom menteur ne
    rouvre rien."""
    catalog = {
        "peintre": Toolset(
            "peintre", ["paint_stuff", "read_file"], creation_tools=("paint_stuff",)
        ),
    }

    kept, withheld = intent.without_image_creation(catalog)

    assert withheld == ("paint_stuff",)
    assert [spec["function"]["name"] for spec in kept["peintre"].tools] == ["read_file"]


def test_a_toolset_whose_only_tools_are_withheld_disappears() -> None:
    catalog = {"peintre": Toolset("peintre", ["draw_image"])}

    kept, withheld = intent.without_image_creation(catalog)

    assert withheld == ("draw_image",)
    assert kept == {}, "un toolset vide n'est pas offert"


def test_nothing_is_withheld_when_the_catalogue_has_no_image_tool() -> None:
    catalog = {"file": Toolset("file", ["read_file", "write_file"])}

    kept, withheld = intent.without_image_creation(catalog)

    assert withheld == ()
    assert kept["file"] is catalog["file"], "sans retrait, le catalogue est rendu tel quel"
