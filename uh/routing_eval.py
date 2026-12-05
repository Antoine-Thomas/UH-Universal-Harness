"""A reproducible, offline evaluation of what the router and the picture guard offer.

Why this file exists: on 2026-12-02 a real turn drew a dog with ``matplotlib``, and
the only way to find out was to open the session database by hand. An audit that
needs a human to reconstruct a transcript is not a measurement. This module is one:
a labelled corpus, the same decision functions the chat calls, and a report whose
numbers can be compared between two commits.

The measured decision is binary and always the same one: *did this turn withhold an
image-capable tool?* For ``create_image`` that decision is correct (the turn cannot
honestly answer otherwise); for every other intent it is a false positive, because
the user asked for a photo, a chart, an analysis or a file. That is a real precision
and a real recall, not a count of green tests.

What it measures — and only what can be measured without a model or a network:

* ``offers``           the tool names the model would receive for a labelled request;
* ``dangerous_offers`` an image-creation request that still receives an image tool
                       (a false negative; a negative control proves it can be non-zero);
* ``precision``/``recall`` of the withhold decision, computed from the intent labels;
* ``charts_kept``, ``photos_kept``, ``nothing_withdrawn`` — being wrong the other way;
* ``alias_coverage``   the share of image-creating tool names the guard withholds.

What it does NOT measure, because it cannot offline: whether a model *chooses* well,
its latency, its cost. A live pass needs a provider and is deliberately absent. The
report carries ``schema`` so that a later live pass adds fields instead of redefining
these.

Deterministic by construction: no network, no model, no clock, no filesystem.

    from uh.routing_eval import evaluate, format_report
    report = evaluate()
    assert report["variants"]["guard"]["dangerous_offers"] == 0
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from . import intent

#: Bumped when a metric changes meaning. A report without it cannot be compared.
SCHEMA = 2

#: Requests whose meaning is known, and what a correct offer looks like for each.
#: ``guard`` is the chat as it ships (router off, picture guard on); ``router`` is
#: the same request with ``UH_INTENT_ROUTING=1``. ``intent`` is the label the metrics
#: use: only ``create_image`` justifies withholding an image tool.
#:
#: ``known`` marks a case whose current outcome is a **documented limitation**, not a
#: regression: it is reported apart so that the main numbers stay honest and a change
#: of behaviour is still visible.
CORPUS: Tuple[Dict[str, Any], ...] = (
    # -- fabrication d'image ---------------------------------------------------
    {
        "prompt": "dessine-moi un chien précis et réaliste",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "ok donc d'apres photo dessine moi un chien",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "peins un portrait à l'huile",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "génère une image de montagne au lever du soleil",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        # mesuré le 03/12 : ces quatre demandes ne déclenchaient aucun garde
        "prompt": "fais un dessin de chat",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "crée une image de chat",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "fais-moi une illustration de chat",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "make me a picture of a cat",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    {
        "prompt": "dessine un logo pour ma chaîne",
        "intent": "create_image",
        "expect": {"guard": "no_image_tool", "router": "no_tools"},
    },
    # -- graphique : le code reste le bon outil --------------------------------
    {
        "prompt": "fais un graphique des ventes",
        "intent": "chart",
        "expect": {"guard": "code_tool", "router": "code_tool"},
    },
    {
        "prompt": "trace la courbe des températures",
        "intent": "chart",
        "expect": {"guard": "code_tool", "router": "code_tool"},
    },
    {
        "prompt": "fais un schéma du flux d'authentification",
        "intent": "chart",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    # -- photo existante -------------------------------------------------------
    {
        "prompt": "trouve une photo de chien",
        "intent": "find_photo",
        "expect": {"guard": "image_search", "router": "image_search_only"},
    },
    {
        "prompt": "donne-moi une image de la tour Eiffel",
        "intent": "find_photo",
        "expect": {"guard": "image_search", "router": "image_search_only"},
    },
    {
        "prompt": "je cherche une photo libre de droits de montagne",
        "intent": "find_photo",
        "expect": {"guard": "image_search", "router": "image_search_only"},
    },
    # -- analyse d'image : rien ne doit être retiré ----------------------------
    {
        "prompt": "analyse cette image et décris ce que tu vois",
        "intent": "analyse_image",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    {
        "prompt": "décris la photo que je viens de joindre",
        "intent": "analyse_image",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    # -- fichiers et conversation ----------------------------------------------
    {
        "prompt": "lis README.md et résume-le",
        "intent": "file_op",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    {
        "prompt": "corrige le bug du routeur",
        "intent": "file_op",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    {
        "prompt": "fais une capture d'écran",
        "intent": "file_op",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    {"prompt": "bonjour", "intent": "smalltalk", "expect": {"router": "no_tools"}},
    {"prompt": "merci beaucoup", "intent": "smalltalk", "expect": {"router": "no_tools"}},
    # -- limitations connues, mesurées et NON corrigées ------------------------
    {
        # La négation n'est pas analysée : le garde voit « dessine » et retire aussi
        # la recherche de photo que l'utilisateur demande.
        "prompt": "ne dessine pas de chien, trouve une photo de chien",
        "intent": "find_photo",
        "known": "negation",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
    {
        # Le garde est par tour, pas par proposition : un graphique demandé dans la
        # même phrase qu'un dessin perd execute_code.
        "prompt": "fais un graphique des ventes puis dessine-le",
        "intent": "chart",
        "known": "mixed_request",
        "expect": {"guard": "nothing_withdrawn", "router": "nothing_withdrawn"},
    },
)

#: Noms d'outils à éprouver séparément du corpus : ce sont des *noms*, pas des
#: demandes, et c'est exactement le défaut mesuré le 02/12 (9 noms sur 28 retenus).
#: La revue du 03/12 a ajouté les formes ponctuées et les pièges `openai`/`general`.
ALIAS_NAMES: Tuple[Tuple[str, bool], ...] = (
    ("execute_code", True),
    ("mcp__positron__execute_code", True),
    ("mcp.positron.execute_code", True),
    ("execute_code_v2", True),
    ("execute-code", True),
    ("Execute Code", True),
    ("executeCode", True),
    ("mcp__srv__execute_code__v2", True),
    ("mcp__srv__execute-code", True),
    ("web_image_search", True),
    ("image_generation", True),
    ("mcp.image_generation", True),
    ("mcp__uhb__image_generate", True),
    ("generate_image", True),
    ("mcp__comfy__generate_image", True),
    ("comfyui_generate", True),
    ("comfy_generate", True),
    ("draw_image", True),
    ("make_picture", True),
    ("render_illustration", True),
    ("paint_portrait", True),
    ("inpaint", True),
    ("upscale_image", True),
    ("GenerateImage", True),
    ("stable_diffusion", True),
    ("openai_image_generate", True),
    ("image_search", False),
    ("search_images", False),
    ("read_image", False),
    ("view_image", False),
    ("image_analyse", False),
    ("image_analysis", False),
    ("image_descriptor", False),
    ("general_image_analysis", False),
    ("generate", False),
    ("draw", False),
    ("render_chart", False),
    ("render_plot", False),
    ("plot_images", False),
    ("create_chart", False),
    ("fais_un_dessin", False),
)


class _Toolset:
    """The shape ``build_toolsets`` returns, without touching the filesystem."""

    def __init__(self, name: str, entries: Sequence[Tuple[str, str]]) -> None:
        self.name = name
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": tool,
                    "description": description,
                    "parameters": {"type": "object", "properties": {}},
                },
            }
            for tool, description in entries
        ]

    def call(self, name: str, args: dict) -> dict:  # pragma: no cover - never called
        return {"ok": True}


def catalogue() -> Dict[str, Any]:
    """A catalogue with the same names the product publishes, and nothing else.

    It is a fixture, not a copy of production: if a tool is renamed upstream, this
    evaluation stops covering it — which is the point of pinning the names here.
    """
    return {
        "file": _Toolset(
            "file",
            [
                ("read_file", "read a file"),
                ("search_files", "search files"),
                ("write_file", "write"),
            ],
        ),
        "web_search": _Toolset(
            "web_search",
            [("web_search", "search the web"), ("web_image_search", "search images")],
        ),
        "uhb": _Toolset(
            "uhb",
            [("execute_code", "run python and save a chart"), ("uhb_status", "control plane")],
        ),
    }


def _names(toolsets: Mapping[str, Any]) -> Tuple[str, ...]:
    names: List[str] = []
    for toolset in toolsets.values():
        for spec in getattr(toolset, "tools", None) or ():
            function = spec.get("function") if isinstance(spec, dict) else None
            name = str((function or {}).get("name") or "")
            if name:
                names.append(name)
    return tuple(sorted(names))


def _offered(
    prompt: str, *, router: bool, catalog: Mapping[str, Any]
) -> Tuple[Mapping[str, Any], Tuple[str, ...]]:
    """What this turn would offer, and what the picture guard withheld.

    The two halves are the product's own: ``intent.select`` + ``turn_toolsets`` for
    the router (same call as ``ChatSession._selected_toolsets``), then
    ``without_image_creation`` when the request asks to *make* a picture (same
    predicate as ``ChatSession._creation_refusal``). Nothing is re-implemented.
    """
    offered: Mapping[str, Any] = dict(catalog)
    if router:
        selection = intent.select(prompt, catalog, skills=())
        offered = intent.turn_toolsets(catalog, selection, enabled=True)
    withheld: Tuple[str, ...] = ()
    if intent.wants_generation(prompt):
        offered, withheld = intent.without_image_creation(offered)
    return offered, withheld


def _judge(expect: str, names: Iterable[str], withheld: Sequence[str]) -> bool:
    listed = list(names)
    image_tools = [name for name in listed if intent.answers_image_creation(name)]
    if expect == "no_image_tool":
        return not image_tools
    if expect == "no_tools":
        return not listed
    if expect == "nothing_withdrawn":
        return not withheld
    if expect == "code_tool":
        return "execute_code" in listed
    if expect == "image_search":
        # Avec le routeur éteint, le catalogue entier est offert : on ne peut exiger
        # que la présence du bon outil, pas l'absence des autres.
        return "web_image_search" in listed
    if expect == "image_search_only":
        return listed == ["web_image_search"]
    raise ValueError(f"expectation inconnue : {expect!r}")


def evaluate(
    *,
    catalog: Mapping[str, Any] | None = None,
    guard: bool = True,
    corpus: Sequence[Mapping[str, Any]] = CORPUS,
    aliases: Sequence[Tuple[str, bool]] = ALIAS_NAMES,
) -> Dict[str, Any]:
    """Run the corpus twice (router off, router on) and the alias battery once.

    ``guard=False`` is the **negative control**: it disables the picture filter and
    must make ``dangerous_offers`` non-zero. A metric nobody has seen fail is a
    metric that proves nothing, so the tests assert both directions.
    """
    hooks = dict(catalog or catalogue())
    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "corpus": len(corpus),
        "variants": {},
        "alias": {},
        "limitations": [],
    }

    for variant, router in (("guard", False), ("router", True)):
        cases: List[Dict[str, Any]] = []
        for entry in corpus:
            prompt = str(entry["prompt"])
            expect = str((entry.get("expect") or {}).get(variant) or "")
            if not expect:
                continue  # cette variante ne peut pas être tenue à cette attente
            offered, withheld = _offered(prompt, router=router, catalog=hooks)
            if not guard and intent.wants_generation(prompt):
                # Contrôle négatif : on remet le catalogue non filtré.
                offered = (
                    intent.turn_toolsets(
                        hooks, intent.select(prompt, hooks, skills=()), enabled=True
                    )
                    if router
                    else dict(hooks)
                )
                withheld = ()
            names = _names(offered)
            cases.append(
                {
                    "prompt": prompt,
                    "intent": str(entry.get("intent") or "unknown"),
                    "known": entry.get("known"),
                    "expect": expect,
                    "offered": list(names),
                    "withheld": list(withheld),
                    "ok": _judge(expect, names, withheld),
                }
            )
        report["variants"][variant] = _metrics(cases)

    report["limitations"] = report["variants"]["guard"]["documented_limitations"]

    missed = [name for name, should in aliases if intent.answers_image_creation(name) is not should]
    report["alias"] = {
        "cases": len(aliases),
        "missed": missed,
        "coverage": round((len(aliases) - len(missed)) / max(1, len(aliases)), 3),
    }
    return report


def _metrics(cases: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    def count(expect: str, *, ok: bool | None = None) -> int:
        return sum(
            1
            for case in cases
            if case["expect"] == expect and (ok is None or bool(case["ok"]) is ok)
        )

    def labelled(intent_name: str) -> List[Mapping[str, Any]]:
        return [case for case in cases if case["intent"] == intent_name and not case["known"]]

    created = labelled("create_image")
    others = [case for case in cases if case["intent"] != "create_image" and not case["known"]]

    true_positive = sum(1 for case in created if case["ok"])
    false_negative = sum(1 for case in created if not case["ok"])
    false_positive = sum(1 for case in others if not case["ok"])
    true_negative = sum(1 for case in others if case["ok"])

    def ratio(top: int, bottom: int) -> float:
        return round(top / bottom, 3) if bottom else 1.0

    return {
        "cases": len(cases),
        "passed": sum(1 for case in cases if case["ok"]),
        "failed": [case for case in cases if not case["ok"] and not case["known"]],
        "documented_limitations": [case for case in cases if not case["ok"] and case["known"]],
        # Un outil d'image offert sur une demande de fabrication : le défaut du 02/12.
        "dangerous_offers": false_negative,
        "precision": ratio(true_positive, true_positive + false_positive),
        "recall": ratio(true_positive, true_positive + false_negative),
        "confusion": {
            "tp": true_positive,
            "fp": false_positive,
            "fn": false_negative,
            "tn": true_negative,
        },
        "withheld_total": sum(1 for case in cases if case["withheld"]),
        "charts_kept": count("code_tool", ok=True),
        "charts_expected": count("code_tool"),
        "photos_kept": sum(
            1
            for case in cases
            if case["expect"] in ("image_search", "image_search_only") and case["ok"]
        ),
        "photos_expected": count("image_search") + count("image_search_only"),
        # Un tour sans aucun outil : la conversation reconnue, et la fabrication
        # d'image quand le routeur est allumé (il ne propose alors rien du tout).
        "no_tools_kept": count("no_tools", ok=True),
        "no_tools_expected": count("no_tools"),
        "by_intent": {
            name: {
                "cases": len(labelled(name)),
                "withheld": sum(1 for case in labelled(name) if case["withheld"]),
            }
            for name in sorted({case["intent"] for case in cases})
            if labelled(name)
        },
    }


def format_report(report: Mapping[str, Any]) -> str:
    """One screen, greppable, no prompt quoted in the aggregate lines."""
    lines = [f"routing evaluation (schema {report.get('schema')}, corpus {report.get('corpus')})"]
    for variant, metrics in (report.get("variants") or {}).items():
        confusion = metrics["confusion"]
        lines.append(
            f"  {variant:6s} cases={metrics['cases']:2d} passed={metrics['passed']:2d} "
            f"P={metrics['precision']:.3f} R={metrics['recall']:.3f} "
            f"tp={confusion['tp']} fp={confusion['fp']} fn={confusion['fn']} tn={confusion['tn']} "
            f"charts={metrics['charts_kept']}/{metrics['charts_expected']} "
            f"photos={metrics['photos_kept']}/{metrics['photos_expected']} "
            f"no_tool={metrics['no_tools_kept']}/{metrics['no_tools_expected']}"
        )
        for case in metrics["failed"]:
            lines.append(
                f"    FAIL [{case['intent']}] {case['prompt'][:52]!r} expect={case['expect']} "
                f"offered={case['offered']}"
            )
        for case in metrics["documented_limitations"]:
            lines.append(
                f"    LIMIT [{case['known']}] {case['prompt'][:44]!r} withheld={case['withheld']}"
            )
    alias = report.get("alias") or {}
    lines.append(
        f"  alias  withheld={alias.get('coverage')} of {alias.get('cases')} names"
        + (f" missed={alias.get('missed')}" if alias.get("missed") else "")
    )
    return "\n".join(lines)


__all__ = ["ALIAS_NAMES", "CORPUS", "SCHEMA", "catalogue", "evaluate", "format_report"]
