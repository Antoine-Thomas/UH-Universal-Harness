"""What a tool *does*, declared next to it — not what it is called (E2).

Le défaut que ce module ferme : une permission accordée ou refusée *par nom d'outil*
se contourne en changeant d'outil. Lire un fichier avec `read_file` ou avec `curl` dans
`terminal`, c'est le même effet sur le même fichier ; si la règle ne regarde que le nom,
le second passe. La classification est donc portée par une **déclaration** attachée au
toolset qui définit l'outil, et la décision se prend sur l'effet.

Vocabulaire fermé, volontairement court :

* ``fs:read`` — lire un fichier ou une mémoire persistée ;
* ``fs:write`` — créer, modifier, supprimer ;
* ``net:egress`` — faire sortir une requête de la machine ;
* ``process:spawn`` — lancer un processus ;
* ``git:push`` — publier sur un dépôt distant.

Un outil **non classé** n'a pas d'effet connu : dans un mode qui restreint quoi que ce
soit, il est refusé (fail-closed), parce qu'on ne peut pas prouver qu'il respecte la
règle. C'est le même sens que l'allow-list qu'il remplace, avec une différence qui
compte : un outil renommé garde ses effets, et un outil mal nommé ne devient pas
inoffensif.

Ce module ne décide de rien : il classe et il dit pourquoi. La politique reste dans
``uh/mode_gate.py`` (ce qu'un mode peut offrir) et, à terme, dans UHB.
"""

from __future__ import annotations

import importlib
from functools import lru_cache
from typing import Dict, Iterable, Mapping, Optional

__all__ = [
    "ALL",
    "FS_READ",
    "FS_WRITE",
    "GIT_PUSH",
    "NET_EGRESS",
    "PROCESS_SPAWN",
    "READ_ONLY",
    "declarations",
    "describe",
    "effects_of",
    "is_read_only_effect_set",
    "is_read_only_tool",
    "read_only_tools",
]

FS_READ = "fs:read"
FS_WRITE = "fs:write"
NET_EGRESS = "net:egress"
PROCESS_SPAWN = "process:spawn"
GIT_PUSH = "git:push"

#: Les cinq effets, et rien d'autre : un nom d'effet inconnu est une faute de frappe,
#: pas une extension du vocabulaire.
ALL = frozenset({FS_READ, FS_WRITE, NET_EGRESS, PROCESS_SPAWN, GIT_PUSH})

#: Ce qu'un mode qui ne peut pas écrire accepte encore. ``net:egress`` en fait partie :
#: une recherche lit le web, et la refuser renverrait la question par une autre porte —
#: ce que ce module existe précisément pour empêcher.
READ_ONLY = frozenset({FS_READ, NET_EGRESS})

#: Les modules qui portent une déclaration ``EFFECTS``, à côté de leurs schémas.
#: Importés à la demande : `uh/toolsets/uhb.py` tire httpx et ne doit pas peser sur
#: l'import de ce module.
_MODULES = (
    "uh.toolsets.file",
    "uh.toolsets.terminal",
    "uh.toolsets.web_search",
    "uh.toolsets.memory",
    "uh.toolsets.uhb",
)


@lru_cache(maxsize=1)
def declarations() -> Dict[str, frozenset[str]]:
    """Every declared tool, merged. Empty only if a toolset module lost its EFFECTS."""
    merged: Dict[str, frozenset[str]] = {}
    for module_name in _MODULES:
        module = importlib.import_module(module_name)
        for tool, effects in getattr(module, "EFFECTS", {}).items():
            merged[str(tool)] = frozenset(effects)
    return merged


def effects_of(
    tool: str, declared: Optional[Mapping[str, Iterable[str]]] = None
) -> Optional[frozenset[str]]:
    """The declared effects of ``tool``, or ``None`` when nobody classified it."""
    table = declarations() if declared is None else declared
    found = table.get(str(tool))
    return frozenset(found) if found is not None else None


def is_read_only_effect_set(effects: Iterable[str]) -> bool:
    """True when every effect is one a read-only mode can vouch for.

    Un ensemble **vide** est en lecture seule : ne rien faire est le cas le plus sûr.
    """
    return frozenset(effects) <= READ_ONLY


def is_read_only_tool(tool: str, declared: Optional[Mapping[str, Iterable[str]]] = None) -> bool:
    """True for a *classified* tool whose effects all fit a read-only mode."""
    found = effects_of(tool, declared)
    return found is not None and is_read_only_effect_set(found)


def read_only_tools(
    declared: Optional[Mapping[str, Iterable[str]]] = None,
) -> frozenset[str]:
    """Every tool a read-only mode may offer — derived, never listed by hand.

    Un toolset qui ajoute un outil sans le déclarer ne l'obtient pas ici : il est
    *non classé*, donc withheld, exactement comme l'ancienne allow-list — sauf qu'un
    renommage ne change plus rien.
    """
    table = declarations() if declared is None else declared
    return frozenset(
        str(tool) for tool, effects in table.items() if is_read_only_effect_set(effects)
    )


def describe(effects: Iterable[str]) -> str:
    """A stable, human-readable list: ``fs:write, process:spawn``."""
    return ", ".join(sorted(frozenset(effects))) or "no effect"
