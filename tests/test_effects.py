"""E2 — la permission suit l'effet, pas le nom de l'outil.

Ce que ces tests fixent, et pourquoi chacun existe :

* **complétude** — chaque outil réellement offert déclare ses effets. Sans ça, un outil
  ajouté plus tard deviendrait « non classé » et disparaîtrait des modes restreints sans
  que personne ne l'ait décidé ; le test force la déclaration à côté du schéma ;
* **le verbe ne décide rien** — un outil nommé `read_secret` qui écrit n'est pas une
  lecture, et `cat_file` qui lit en est une. C'est la règle qu'on veut, pas l'inverse ;
* **changer d'outil ne change pas l'effet** — `terminal` déclare les cinq effets, donc il
  ne peut pas servir de porte de service à un effet refusé ailleurs ;
* **non classé = refusé** — dans un mode restreint, ce qu'on ne peut pas prouver n'est
  pas offert. La direction de l'allow-list est conservée.
"""

from __future__ import annotations

import importlib

from uh import effects, mode_gate


class _Toolset:
    """Un toolset minimal : des schémas et rien d'autre, comme la vue les lit."""

    def __init__(self, name: str, tool_names: list[str]) -> None:
        self.name = name
        self.tools = [
            {"type": "function", "function": {"name": tool, "parameters": {"type": "object"}}}
            for tool in tool_names
        ]
        self.calls: list[tuple[str, dict]] = []

    def call(self, name: str, args: dict) -> dict:
        self.calls.append((name, args))
        return {"ok": True}

    def explain_missing(self, name: str) -> None:
        return None


# --------------------------------------------------------------------------- #
# complétude des déclarations
# --------------------------------------------------------------------------- #
def test_every_offered_tool_declares_its_effects() -> None:
    """Un outil offert sans déclaration serait withheld en silence : on le refuse ici."""
    undeclared: list[str] = []
    for module_name in effects._MODULES:
        module = importlib.import_module(module_name)
        for spec in getattr(module, "TOOLS", []):
            name = str((spec.get("function") or {}).get("name") or "")
            if name and (module_name, name) and effects.effects_of(name) is None:
                undeclared.append(f"{module_name}:{name}")

    assert undeclared == [], f"outils offerts sans effets déclarés : {undeclared}"


def test_declared_effects_use_the_closed_vocabulary() -> None:
    unknown = {
        tool: sorted(set(declared) - effects.ALL)
        for tool, declared in effects.declarations().items()
        if set(declared) - effects.ALL
    }

    assert unknown == {}, f"effets hors vocabulaire : {unknown}"


# --------------------------------------------------------------------------- #
# la seule conséquence sur l'existant
# --------------------------------------------------------------------------- #
def test_the_read_only_set_gains_exactly_the_tool_that_reads() -> None:
    """L'ancienne liste, nommée à la main, plus `read_pdf` — et rien d'autre.

    `read_pdf` lit un fichier : avec une règle par effet il entre dans la vue en lecture
    seule, alors que l'allow-list par nom l'oubliait (comme elle avait oublié
    `web_image_search`). C'est le seul changement de comportement de ce lot, et il est
    voulu : l'oubli d'un outil de lecture coûtait une capacité, l'ajout d'un outil
    d'écriture coûterait une permission — seule la déclaration tranche désormais.
    """
    before = {
        "read_file",
        "search_files",
        "web_search",
        "web_image_search",
        "memory_read",
        "uhb_status",
        "uhb_modes",
        "uhb_route",
        "describe_tools",
    }

    assert effects.read_only_tools() == before | {"read_pdf"}
    assert mode_gate.READ_ONLY_TOOLS == before | {"read_pdf"}


def test_the_write_tools_stay_out() -> None:
    for name in ("write_file", "patch", "memory_write", "terminal"):
        assert not effects.is_read_only_tool(name), name


# --------------------------------------------------------------------------- #
# le verbe ne décide rien, et un renommage garde l'effet
# --------------------------------------------------------------------------- #
def test_a_rename_keeps_the_effect() -> None:
    declared = {"cat_file": {effects.FS_READ}, "save_file": {effects.FS_WRITE}}

    assert effects.read_only_tools(declared) == {"cat_file"}
    assert effects.is_read_only_tool("cat_file", declared) is True
    assert effects.is_read_only_tool("save_file", declared) is False


def test_the_verb_in_the_name_decides_nothing() -> None:
    declared = {
        "read_secret": {effects.FS_WRITE},  # « read » dans le nom, écriture dans l'effet
        "open_notes": {effects.FS_READ},
    }

    assert effects.read_only_tools(declared) == {"open_notes"}
    assert effects.is_read_only_tool("read_secret", declared) is False


# --------------------------------------------------------------------------- #
# changer d'outil ne change pas l'effet (le contournement « curl »)
# --------------------------------------------------------------------------- #
def test_the_shell_cannot_stand_in_for_a_denied_effect() -> None:
    """`terminal` lit et écrit : il est refusé là où une écriture l'est.

    C'est le contournement mesuré ailleurs (« utiliser `curl` au lieu de `read_file` ») :
    si la décision se prenait sur le nom, le shell passerait. Ici il déclare ses cinq
    effets, donc il tombe sous la même règle que l'outil qu'il imite.
    """
    declared = effects.effects_of("terminal")

    assert declared == effects.ALL
    assert effects.FS_READ in declared, "lire par le shell, c'est encore lire"
    assert effects.FS_WRITE in declared
    assert effects.is_read_only_tool("terminal") is False


def test_the_refusal_names_the_effect_and_says_that_switching_tool_changes_nothing() -> None:
    toolset = _Toolset("terminal", ["terminal", "read_file"])
    view = mode_gate.ReadOnlyToolset(toolset, "chat")

    assert [spec["function"]["name"] for spec in view.tools] == ["read_file"]
    explained = view.explain_missing("terminal")

    assert explained is not None
    assert explained["reason"] == "mode_forbidden"
    assert "fs:write" in explained["error"], "le refus doit nommer l'effet qui bloque"
    assert "Changer d'outil ne change pas cet effet" in explained["error"]


def test_an_unclassified_tool_is_withheld_and_says_so() -> None:
    toolset = _Toolset("mcp", ["mcp_mystery_tool"])
    view = mode_gate.ReadOnlyToolset(toolset, "chat")

    assert view.tools == []
    explained = view.explain_missing("mcp_mystery_tool")

    assert explained is not None
    assert "effets ne sont pas déclarés" in explained["error"]
    assert effects.effects_of("mcp_mystery_tool") is None


def test_a_read_only_mode_still_offers_its_reads() -> None:
    """La restriction ne doit pas devenir une panne : lire reste possible."""
    toolset = _Toolset("file", ["read_file", "search_files", "write_file"])
    view = mode_gate.ReadOnlyToolset(toolset, "chat")

    assert {spec["function"]["name"] for spec in view.tools} == {"read_file", "search_files"}
    assert view.call("read_file", {"path": "a.txt"}) == {"ok": True}
    assert toolset.calls == [("read_file", {"path": "a.txt"})]
