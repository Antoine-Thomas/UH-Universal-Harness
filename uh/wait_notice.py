"""Dire qu'un tour attend, sans mentir sur ce qu'il attend.

Un modèle local peut prendre plusieurs minutes avant son premier mot : mesuré le
2026-12-09, 4,3 s pour qwen2.5:0.5b et 445 s pour inkling-2-mini sur une carte
8 Go, avec, dans l'intervalle, un flux qui ne porte que des `ping`. L'écran reste
vide, et un écran vide se lit « il ne répond pas ».

Ce module ne devine rien : il compte le temps écoulé depuis le dernier signe de
vie et propose une phrase, à des paliers, une seule fois par palier. Il ne dit
jamais « réfléchit » quand il ne sait pas — c'est le rôle du compteur de
raisonnement, alimenté par les deltas `thinking` du fournisseur.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

#: Paliers en secondes. Le premier est sous les 4,3 s du modèle local le plus rapide
#: mesuré : au-delà, l'utilisateur a déjà le droit de savoir qu'il attend.
STEPS: tuple[float, ...] = (10.0, 30.0, 60.0, 120.0, 300.0)

#: Ce qu'on ajoute quand le fournisseur a signalé qu'il réfléchissait.
REASONING_NOTE = ", et sa réflexion n'est pas affichée"

#: En dessous, la carte est trop pleine pour charger un modèle : à dire dans l'attente.
CARD_TIGHT_GB = 1.5


@dataclass
class WaitNotice:
    """Le silence d'un tour, mesuré et nommé une fois par palier."""

    model: str = ""
    window: int = 0
    kind: str = ""
    started: float = 0.0
    last_token: Optional[float] = None
    steps: tuple[float, ...] = STEPS
    emitted: List[float] = field(default_factory=list)
    reasoning_chars: int = 0
    #: VRAM lue au démarrage du tour, quand elle est mesurée : elle explique l'attente.
    vram_free_gb: Optional[float] = None
    vram_total_gb: Optional[float] = None
    #: Poids du modèle Ollama quand il est connu (``/api/tags``) : un modèle plus
    #: gros que la carte ne tiendra jamais, libérer la VRAM n'y changerait rien.
    model_gb: Optional[float] = None

    def token(self, now: float) -> None:
        """Un token est arrivé : le silence repart de zéro."""
        self.last_token = now
        self.emitted = []
        self.reasoning_chars = 0

    def reasoning(self, chars: int) -> None:
        """Le fournisseur dit qu'il réfléchit : on garde le compte, pas le texte."""
        self.reasoning_chars = max(self.reasoning_chars, int(chars))

    def due(self, now: float) -> Optional[str]:
        """La phrase à afficher maintenant, ou ``None``."""
        since = now - (self.last_token if self.last_token is not None else self.started)
        passed = [step for step in self.steps if since >= step and step not in self.emitted]
        if not passed:
            return None
        step = passed[-1]
        self.emitted.append(step)
        return self.sentence(since, step)

    def sentence(self, since: float, step: float) -> str:
        who = f"« {self.model} »" if self.model else "le modèle"
        where = "le modèle local" if self.kind == "ollama" else "le fournisseur"
        # « ≥ » : la fenêtre annoncée est un plancher, pas la valeur exacte du tour
        # (les schémas d'outils, connus plus tard, ne peuvent que l'agrandir).
        window = f" (fenêtre ≥ {self.window} tokens)" if self.window else ""
        thinking = REASONING_NOTE if self.reasoning_chars else ""
        return (
            f"{who} n'a rien renvoyé depuis {int(since)} s : {where} charge ou réfléchit"
            f"{window}{thinking}{self.card_note()}. Ce n'est pas une erreur — le tour continue."
        )

    def card_note(self) -> str:
        """La carte, quand elle explique l'attente : pleine, elle empêche de charger.

        Mesuré le 12/12 : un tour local a tourné 120 s sans un mot alors que la
        carte affichait 0,6 Go libres sur 8 — Ollama ne pouvait pas allouer, et
        l'écran disait seulement « le modèle local charge ou réfléchit ». La phrase
        nomme la mesure et l'action qui débloque, une fois par tour.
        """
        if self.kind != "ollama" or self.vram_free_gb is None or self.vram_total_gb is None:
            return ""
        # Un modèle plus gros que toute la carte ne tiendra jamais : la phrase
        # ne doit pas promettre que « Libérer la VRAM » débloque quoi que ce soit.
        if self.model_gb is not None and self.model_gb > self.vram_total_gb:
            return (
                f" — la carte affiche {self.vram_free_gb:g} Go libres sur "
                f"{self.vram_total_gb:g} : le modèle ({self.model_gb:g} Go) est trop gros "
                "pour la carte — débordement RAM inévitable, « Libérer la VRAM » n'y changera rien"
            )
        if self.vram_free_gb >= CARD_TIGHT_GB:
            return ""
        return (
            f" — la carte affiche {self.vram_free_gb:g} Go libres sur "
            f"{self.vram_total_gb:g} : « Libérer la VRAM » décharge Ollama et débloque le chargement"
        )
