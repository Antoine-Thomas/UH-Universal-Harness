"""Generic OpenAI-compatible provider, configured by the user (Jalon 4).

A user adds one with ``uh providers add <name> --base-url ... --model ...``;
the key lands in ``$UH_HOME/keys.toml`` (mode 0600) and never touches the
repository. The transport is the same OpenAI surface the OmniRouter provider
already speaks (``/v1/chat/completions``, SSE streaming), so this class only
changes the labels and the configuration source - the parsing stays in one
place.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit

from . import Provider, ProviderError
from .omnirouter import OmniRouterProvider

#: Plancher de lecture pour un fournisseur qui tourne sur cette machine.
LOCAL_TIMEOUT = 300.0
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class OpenAICompatProvider(OmniRouterProvider):
    """Any OpenAI-compatible endpoint the user configured."""

    name = "openai-compat"

    def __init__(
        self,
        model: str,
        base_url: str,
        api_key: str = "",
        label: Optional[str] = None,
        timeout: float = 120.0,
    ) -> None:
        if not base_url:
            raise ProviderError("OpenAI-compatible provider needs a base_url")
        # Le socle pose les compteurs d'usage, les parametres de requete et le
        # budget de reprise (retry_attempts, retry_backoff, retry_sleep). On ne
        # appelle PAS OmniRouterProvider.__init__ ici : il resoudrait une base_url
        # d'OmniRoute et ecraserait model/api_key. On appelle le socle, qui ne
        # fait que le menage interne.
        Provider.__init__(self)
        self.base_url = base_url.rstrip("/")
        self.model = model or ""
        self.api_key = api_key or ""
        self.label = label or self.name
        # Un 35B en Q4 met 20-30 s à charger son premier token (mesuré), et un
        # disque froid fait pire. 120 s suffit pour un cloud, pas pour un moteur
        # local : sur loopback, le plancher monte sans raccourcir un réglage
        # explicite plus large.
        host = (urlsplit(self.base_url).hostname or "").lower()
        self.timeout = max(timeout, LOCAL_TIMEOUT) if host in _LOCAL_HOSTS else timeout
