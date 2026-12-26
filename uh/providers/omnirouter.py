"""OmniRouter provider: a local OmniRoute gateway behind the OpenAI API.

Measured facts about the installed OmniRoute (3.8.52, data dir
``~/.omniroute``) - see README, "OmniRouter discovery":

* it is **not** configured by YAML/TOML; the data dir holds a dotenv file
  (``~/.omniroute/.env``) plus an opaque database file, and the npm package
  ships another dotenv with ``PORT``/``BASE_URL``;
* the server listens on ``http://127.0.0.1:20128`` and answers
  ``GET /v1/models`` and ``POST /v1/chat/completions`` (OpenAI-compatible,
  SSE for ``stream: true``, ``Bearer`` API key).

Base URL resolution order (first hit wins, no guessing beyond the defaults):

1. ``UH_OMNIROUTER_URL``                 (explicit, highest priority)
2. ``OMNIROUTE_BASE_URL``                (the OmniRoute CLI's own variable)
3. ``BASE_URL`` in ``~/.omniroute/.env``
4. ``http://{HOST}:{PORT}`` from that dotenv (``PORT`` defaults to 20128)
5. otherwise ``ProviderError("OmniRouter not configured: set UH_OMNIROUTER_URL")``

API key: ``UH_OMNIROUTER_API_KEY``, then ``OMNIROUTE_API_KEY``, then the
dotenv file. The key is only ever sent as a header - never printed.
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Callable, List, Optional

import httpx

from . import Provider, ProviderError, request_messages, retry_transport

DEFAULT_OMNIROUTER_PORT = 20128
DEFAULT_MODEL = "auto/best-free"
DEFAULT_TIMEOUT = 120.0
DISCOVERY_TIMEOUT = 5.0
ENV_FILE = Path.home() / ".omniroute" / ".env"
#: Modeles de repli sur 404 « not found » (liste separee par des virgules).
ENV_FALLBACK_MODELS = "UH_OMNIROUTER_FALLBACK_MODELS"


# --------------------------------------------------------------------------- #
# configuration discovery
# --------------------------------------------------------------------------- #
def config_path() -> Path | None:
    """The dotenv file used for discovery, if it exists."""
    override = os.environ.get("UH_OMNIROUTER_CONFIG")
    if override:
        candidate = Path(override).expanduser()
        return candidate if candidate.is_file() else None
    return ENV_FILE if ENV_FILE.is_file() else None


def read_dotenv(path: Path) -> dict:
    """Minimal ``KEY=VALUE`` parser - no YAML/TOML dependency needed here."""
    values: dict = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw = line.partition("=")
        value = raw.strip().strip('"').strip("'")
        values[key.strip().lstrip("\ufeff")] = value
    return values


def _dotenv() -> dict:
    path = config_path()
    return read_dotenv(path) if path else {}


def resolve_base_url() -> str | None:
    for env_var in ("UH_OMNIROUTER_URL", "OMNIROUTE_BASE_URL"):
        value = os.environ.get(env_var)
        if value:
            return value.rstrip("/")

    values = _dotenv()
    if values.get("BASE_URL"):
        return str(values["BASE_URL"]).rstrip("/")

    host = values.get("OMNIROUTE_SERVER_HOST") or values.get("HOST")
    if host:
        if "://" not in host:
            port = values.get("PORT") or str(DEFAULT_OMNIROUTER_PORT)
            host = f"http://{host}:{port}"
        return host.rstrip("/")
    return None


def resolve_api_key() -> str | None:
    """The key, in the order that respects who wrote it.

    1. ``UH_OMNIROUTER_API_KEY`` / ``OMNIROUTE_API_KEY``: an explicit environment.
    2. **UH's own store** (``uh keys add omnirouter``, or the Providers panel): a key
       typed INTO this product must beat a file written by another one - and until
       this line existed, the panel's key was silently ignored, so the provider
       only ever saw the gateway's dotenv.
    3. ``~/.omniroute/.env``: the gateway's file, which goes stale. Measured
       16/11/2026: the key there was rotated, every call answered 401, while the
       live key sat in another dotenv.
    """
    for env_var in ("UH_OMNIROUTER_API_KEY", "OMNIROUTE_API_KEY"):
        value = os.environ.get(env_var)
        if value:
            return value
    try:
        from .. import keys as uh_keys

        stored = str((uh_keys.get_provider("omnirouter") or {}).get("key") or "").strip()
        if stored:
            return stored
    except Exception:  # noqa: BLE001 - a broken key store must not forbid the rest
        pass
    return _dotenv().get("OMNIROUTE_API_KEY") or None


def auth_hint(status: int) -> str:
    """Where UH reads this key, in the order it applies.

    Written once: the chat path and the model listing refuse the same way, and a
    401 that says "check your key" without naming a file is a dead end.
    """
    return (
        f"{status} : clé OmniRoute refusée. UH la lit dans `uh keys add omnirouter` "
        "(panneau Fournisseurs), sinon dans UH_OMNIROUTER_API_KEY, sinon dans "
        "~/.omniroute/.env — ce dernier fichier peut porter une clé restreinte ou "
        "périmée, qui répond 401 sur /v1/models. Colle la clé maître dans le panneau."
    )


def is_configured() -> bool:
    return resolve_base_url() is not None


def _auth_error_detail(response: httpx.Response) -> tuple[str, str, str]:
    """``(code, upstream provider, message)`` read from a 401/403 body.

    OmniRoute answers 401 for two unrelated failures, and only the body tells
    them apart: ``invalid_api_key`` (the gateway's own key) versus
    ``provider_not_configured`` (the route names an upstream it has no
    credentials for, e.g. ``No active credentials for provider: deepseek.``).
    """
    text = (response.text or "")[:300]
    try:
        payload = response.json()
    except ValueError:
        return "", "", text
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return "", "", text
    code = str(error.get("code") or "")
    message = str(error.get("message") or "")
    upstream = str(error.get("provider") or "")
    if not upstream:
        match = re.search(r"provider:\s*([A-Za-z0-9_.\-]+)", message)
        upstream = match.group(1) if match else ""
    return code, upstream, message


def upstream_credentials_hint(status: int, upstream: str, detail: str) -> str:
    """Message for ``provider_not_configured``: the key is fine, the route is not.

    The gateway accepted our key - it is telling us the *model id* points at an
    upstream provider with no credentials. Sending the reader to the key files
    here is a false lead (measured 2026-11-17: hours lost on a valid key).
    """
    name = upstream or "<inconnu>"
    return (
        f"{status} : OmniRoute n'a pas d'identifiants pour le fournisseur amont "
        f"{name} (provider_not_configured). La clé de la passerelle, elle, a été "
        f"acceptée : c'est le modèle demandé qui route vers « {name} ». Choisis une "
        f"route du catalogue (`uh providers list`, p.ex. auto/best-free) ou "
        f"enregistre une clé {name} dans OmniRoute. Détail: {detail}"
    )


def openai_params(params: dict, model: str) -> dict:
    """The chat parameters this surface documents, and nothing else.

    ``reasoning_effort`` is sent only for the model families that accept it: some
    gateways answer ``400 unknown parameter`` for the whole payload otherwise, and
    a settings slider must never be able to break a turn.
    """
    from ..llm_params import REASONING_MODELS

    clean: dict = {}
    for key in ("temperature", "top_p", "max_tokens", "frequency_penalty", "presence_penalty"):
        if key in params:
            clean[key] = params[key]
    effort = str(params.get("reasoning_effort") or "").strip()
    if effort and REASONING_MODELS.match(model or ""):
        clean["reasoning_effort"] = effort
    return clean


#: Ce qu'un utilisateur (ou un preset) colle déjà dans ``base_url`` : ajouter le
#: chemin complet par-dessus produisait ``/v1/v1/chat/completions``, donc un 404
#: « File Not Found » que le produit présentait comme un fournisseur cassé.
_OPENAI_SUFFIXES = ("/v1beta/openai", "/openai/v1", "/v1", "/openai")
_CHAT_PATH = "/v1/chat/completions"


def chat_url(base_url: str, chat_path: str = _CHAT_PATH) -> str:
    """Coller le chemin du chat sur ``base_url`` sans doubler le préfixe.

    Une seule convention, celle que le panneau et ``test_connection`` tenaient
    déjà : ``base_url`` porte la racine du fournisseur (``…/v1`` chez OpenAI,
    rien chez llama.cpp). Si elle porte déjà le suffixe, on n'ajoute que
    ``/chat/completions`` ; sinon le chemin complet. DeepSeek (``/chat/completions``
    sans ``/v1``) traverse la fonction inchangé.
    """
    base = (base_url or "").rstrip("/")
    if chat_path.startswith("/v1/"):
        rest = chat_path[len("/v1") :]
        for suffix in _OPENAI_SUFFIXES:
            if base.endswith(suffix):
                return f"{base}{rest}"
    return f"{base}{chat_path}"


# --------------------------------------------------------------------------- #
# provider
# --------------------------------------------------------------------------- #
class OmniRouterProvider(Provider):
    name = "omnirouter"
    label = "OmniRouter"  # overridden by subclasses (e.g. a user's own gateway)
    # The OpenAI path appended to ``base_url``. Subclasses whose vendor does not
    # use the ``/v1`` prefix (DeepSeek) override it.
    chat_path = "/v1/chat/completions"

    def request_url(self) -> str:
        """L'URL réellement appelée : une seule règle pour les deux transports."""
        return chat_url(self.base_url, self.chat_path)

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        resolved = (base_url or resolve_base_url() or "").rstrip("/")
        if not resolved:
            raise ProviderError(
                "OmniRouter not configured: set UH_OMNIROUTER_URL (e.g. http://127.0.0.1:20128)"
            )
        self.base_url = resolved
        self.model = model or DEFAULT_MODEL
        self.api_key = api_key or resolve_api_key()
        self.timeout = timeout
        #: (modele configure, modele de repli) quand un 404 a declenche un essai
        #: sur un autre modele du meme fournisseur. Lu par la chaine pour notifier.
        self.last_model_switch: Optional[tuple[str, str]] = None
        super().__init__()

    # -- plumbing ---------------------------------------------------------- #
    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _error(self, exc: Exception) -> ProviderError:
        """A network failure, classified: retryable, never a client error."""
        return ProviderError(
            f"cannot reach {self.label} at {self.base_url} ({type(exc).__name__}: {exc})",
            kind="timeout" if isinstance(exc, httpx.TimeoutException) else "transport",
        )

    def _client_error(self, status: int, body: str) -> ProviderError:
        """A refusal from the API, named when the cause is a known one.

        DeepSeek answers 400 with a JSON body when a thinking turn did not carry
        the reasoning of the earlier turns (``api-docs.deepseek.com/guides/
        thinking_mode``, read 2026-12-08). The raw sentence is accurate but says
        nothing an operator can act on, so it is replaced by what happened and
        what to do; the body is kept in ``hint`` for the log, never in the text.
        """
        lowered = (body or "").lower()
        if status == 400 and "reasoning_content" in lowered and "thinking" in lowered:
            return ProviderError(
                f"{self.label} a refusé le tour : le raisonnement d'un tour précédent "
                "n'a pas été renvoyé (mode thinking). La conversation doit reprendre "
                "sur un tour qui renvoie ce raisonnement, ou repartir d'un historique "
                "neuf — un message manquant ne se répare pas en réessayant.",
                status=status,
                hint="reasoning_content absent d'un tour précédent",
            )
        return ProviderError(f"{self.label} HTTP {status}: {(body or '')[:300]}", status=status)

    # -- chat -------------------------------------------------------------- #
    def configured_fallback_models(self) -> List[str]:
        """Modeles de repli quand le modele configure repond 404 « not found ».

        Ordre : ``UH_OMNIROUTER_FALLBACK_MODELS`` puis la cle de config
        ``omnirouter_fallback_models`` (liste separee par des virgules). Le modele
        configure passe toujours en premier et n'est pas repete dans la liste.
        """
        if self.name != "omnirouter":
            # La cle nomme la passerelle OmniRouter ; DeepSeek et les fournisseurs
            # OpenAI-compatibles heritent de cette classe sans partager son catalogue
            # de modeles.
            return []
        raw = os.environ.get(ENV_FALLBACK_MODELS, "").strip()
        if not raw:
            try:
                from .. import config as uh_config

                raw = str(uh_config.load().get("omnirouter_fallback_models") or "").strip()
            except Exception:  # noqa: BLE001 - une config illisible ne casse pas le tour
                raw = ""
        values = [item.strip() for item in raw.split(",") if item.strip()]
        return [value for value in dict.fromkeys(values) if value != self.model]

    def chat(
        self,
        messages: List[dict],
        tools: List[dict],
        *,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> dict:
        self.last_model_switch = None
        self.last_real_model = None
        self.last_usage = None
        models = [self.model, *self.configured_fallback_models()]
        last_error: Optional[ProviderError] = None
        for index, model in enumerate(models):
            payload: dict = {
                "model": model,
                "messages": request_messages(
                    messages,
                    tools=tools,
                    replay_reasoning=self.supports_reasoning_replay,
                ),
                "stream": on_token is not None,
            }
            if tools:
                payload["tools"] = tools
            payload.update(openai_params(getattr(self, "request_params", {}) or {}, model))

            seen = {"any": False}

            def counted(delta: str, _sink=on_token, _seen=seen) -> None:
                _seen["any"] = True
                if _sink is not None:
                    _sink(delta)

            def run_blocking(ready: dict = payload) -> dict:
                return self._chat_blocking(ready)

            def run_streaming(ready: dict = payload, sink: Callable[[str], None] = counted) -> dict:
                return self._stream_with_usage(ready, sink)

            def has_emitted(state: dict = seen) -> bool:
                return bool(state["any"])

            try:
                if on_token is None:
                    result = retry_transport(
                        run_blocking,
                        label=self.label,
                        attempts=self.retry_attempts,
                        backoff=self.retry_backoff,
                        sleep=self.retry_sleep,
                    )
                else:
                    result = retry_transport(
                        run_streaming,
                        label=self.label,
                        emitted=has_emitted,
                        attempts=self.retry_attempts,
                        backoff=self.retry_backoff,
                        sleep=self.retry_sleep,
                    )
            except ProviderError as exc:
                last_error = exc
                next_model = models[index + 1] if index + 1 < len(models) else None
                # Un 404 ou un 429 avant tout token dit « ce modele n'est pas servi
                # ici / ses credentials sont en refroidissement » : on reessaie sur
                # le suivant de la liste configuree au lieu de perdre le tour
                # (auto/best-free a route vers un amont mort le 25/12, puis
                # gemini-3-flash-preview a repondu 429 « cooling down »). Une fois
                # un token emis, rejouer dupliquerait le texte : jamais.
                if next_model is None or seen["any"] or exc.status not in (404, 429):
                    raise
                self.last_model_switch = (model, next_model)
                print(
                    f"fallback: {self.label} model {model} -> {next_model} "
                    f"(reason: {exc.status} {exc.reason})",
                    file=sys.stderr,
                )
            else:
                # Une passerelle peut ne pas renvoyer le champ ``model`` (stream
                # sans métadonnées) : le modèle qui a réellement répondu est celui
                # qu'on vient d'essayer, jamais l'alias configuré. Sans ça les
                # métriques et la trace attribueraient la réponse à ``auto/*``.
                if not self.last_real_model:
                    self.last_real_model = model
                return result
        if last_error is not None:
            raise last_error
        raise ProviderError(f"{self.label}: aucun modele configure")

    def _stream_with_usage(self, payload: dict, on_token: Callable[[str], None]) -> dict:
        """Stream, asking the gateway for its final usage chunk.

        ``stream_options.include_usage`` is the OpenAI way to get token counters
        on a streamed answer. A gateway that does not know the parameter answers
        400 before any token is sent; the call is then retried once without it,
        so streaming never regresses for the sake of metrics.
        """
        requested = dict(payload, stream_options={"include_usage": True})
        emitted = False

        def counted(delta: str) -> None:
            nonlocal emitted
            emitted = True
            on_token(delta)

        try:
            return self._chat_streaming(requested, counted)
        except ProviderError as exc:
            refused = exc.status == 400 and "stream_options" in str(exc).lower()
            if emitted or not refused:
                raise
            return self._chat_streaming(payload, on_token)

    def _chat_blocking(self, payload: dict) -> dict:
        try:
            response = httpx.post(
                self.request_url(),
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise self._error(exc) from exc

        data = self._payload(response)
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ProviderError(f"{self.label} response has no 'choices' entry")
        message = choices[0].get("message") or {}
        self._record_meta(model=data.get("model"), usage=data.get("usage"))
        payload = {
            "role": "assistant",
            "content": message.get("content") or "",
            "tool_calls": _normalise_tool_calls(message.get("tool_calls")),
        }
        # DeepSeek's thinking mode returns the chain of thought beside the answer.
        # It is kept under the key the API expects and never merged into
        # `content`: the interface renders the text, the model reads the reasoning.
        reasoning = message.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning.strip():
            payload["reasoning_content"] = reasoning
        # OpenAI-compatible providers say "length" when max_tokens cut it. Only
        # when true: a flag on every payload would reach the store and come back.
        if choices[0].get("finish_reason") == "length":
            payload["truncated"] = True
        return payload

    def _chat_streaming(self, payload: dict, on_token: Callable[[str], None]) -> dict:
        parts: List[str] = []
        thoughts: List[str] = []
        fragments: dict = {}
        served_model: Optional[str] = None
        usage: object = None
        stop_reason = ""
        try:
            with httpx.stream(
                "POST",
                self.request_url(),
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            ) as response:
                if response.status_code != 200:
                    body = "".join(response.iter_text())[:600]
                    raise self._client_error(response.status_code, body)
                for line in response.iter_lines():
                    text = (line or "").strip()
                    if not text or not text.startswith("data:"):
                        continue
                    chunk = text[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        event = json.loads(chunk)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    if event.get("model"):
                        served_model = str(event["model"])
                    if event.get("usage"):
                        # Sent in a final chunk with empty "choices" when
                        # stream_options.include_usage was accepted.
                        usage = event["usage"]
                    if event.get("error"):
                        detail = event["error"]
                        if isinstance(detail, dict):
                            detail = detail.get("message") or detail
                        raise ProviderError(f"{self.label} error: {detail}")
                    for choice in event.get("choices") or []:
                        if choice.get("finish_reason"):
                            stop_reason = str(choice["finish_reason"])
                        delta = choice.get("delta") or {}
                        content = delta.get("content")
                        if content:
                            parts.append(content)
                            on_token(content)
                        # The chain of thought arrives on the same stream, under its
                        # own key. It is collected for the replay DeepSeek demands
                        # and deliberately NOT passed to `on_token`: the operator
                        # sees the answer, not the model thinking out loud.
                        thought = delta.get("reasoning_content")
                        if isinstance(thought, str) and thought:
                            thoughts.append(thought)
                        _merge_tool_call_fragments(fragments, delta.get("tool_calls"))
        except httpx.HTTPError as exc:
            raise self._error(exc) from exc

        self._record_meta(model=served_model, usage=usage)
        streamed: dict = {
            "role": "assistant",
            "content": "".join(parts),
            "tool_calls": [fragments[index] for index in sorted(fragments)],
        }
        if thoughts:
            streamed["reasoning_content"] = "".join(thoughts)
        if stop_reason == "length":
            streamed["truncated"] = True
        return streamed

    def _payload(self, response: httpx.Response) -> dict:
        if response.status_code in (401, 403):
            # Two failures share the code 401: the gateway's own key, and a route
            # naming an upstream it has no credentials for. Only the body tells
            # them apart, and blaming the key in the second case is a false lead.
            code, upstream, body_detail = _auth_error_detail(response)
            if code == "provider_not_configured":
                raise ProviderError(
                    upstream_credentials_hint(response.status_code, upstream, body_detail),
                    status=response.status_code,
                    hint=f"OmniRoute: fournisseur amont {(upstream or '?')} sans identifiants",
                )
            # Two files, two owners, and only one of them is refreshed: say where
            # the key is read from instead of sending the user to a dead end.
            raise ProviderError(
                f"{self.label} a refusé la clé (HTTP {response.status_code}). "
                + auth_hint(response.status_code),
                status=response.status_code,
                hint="clé OmniRoute refusée",
            )
        if response.status_code != 200:
            raise self._client_error(response.status_code, response.text or "")
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(f"{self.label} returned non-JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ProviderError(f"{self.label} returned an unexpected payload")
        if data.get("error"):
            detail = data["error"]
            if isinstance(detail, dict):
                detail = detail.get("message") or detail
            raise ProviderError(f"{self.label} error: {detail}")
        return data


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _normalise_tool_calls(raw) -> List[dict]:
    calls: List[dict] = []
    for call in raw or []:
        if not isinstance(call, dict):
            continue
        function = call.get("function") or {}
        arguments = function.get("arguments")
        if not isinstance(arguments, str):
            # Le message assistant rejoue une CHAINE JSON : un dict est refuse par
            # OpenAI/DeepSeek (422). Les arguments invalides sont conserves tels
            # quels, jamais remplaces par {} : la validation decide plus loin.
            arguments = json.dumps(arguments if arguments is not None else {}, ensure_ascii=False)
        calls.append(
            {
                "id": call.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                "type": call.get("type") or "function",
                "function": {"name": function.get("name", ""), "arguments": arguments},
            }
        )
    return calls


def _merge_tool_call_fragments(fragments: dict, raw) -> None:
    """OpenAI streams tool calls as deltas keyed by ``index``; merge the strings."""
    for position, call in enumerate(raw or []):
        if not isinstance(call, dict):
            continue
        index = call.get("index", position)
        slot = fragments.setdefault(
            index,
            {
                "id": call.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                "type": call.get("type") or "function",
                "function": {"name": "", "arguments": ""},
            },
        )
        function = call.get("function") or {}
        if function.get("name"):
            slot["function"]["name"] += str(function["name"])
        if function.get("arguments"):
            slot["function"]["arguments"] += str(function["arguments"])


def list_remote_models(
    base_url: str | None = None,
    api_key: str | None = None,
    timeout: float = DISCOVERY_TIMEOUT,
) -> List[str]:
    """Model ids exposed by OmniRoute, for ``uh providers list``."""
    root = (base_url or resolve_base_url() or "").rstrip("/")
    if not root:
        raise ProviderError("OmniRouter not configured: set UH_OMNIROUTER_URL")
    headers = {}
    key = api_key or resolve_api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        response = httpx.get(f"{root}/v1/models", headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        raise ProviderError(f"cannot reach OmniRouter at {root} ({type(exc).__name__})") from exc
    if response.status_code in (401, 403):
        code, upstream, body_detail = _auth_error_detail(response)
        if code == "provider_not_configured":
            raise ProviderError(
                f"OmniRouter HTTP {response.status_code} on /v1/models — "
                + upstream_credentials_hint(response.status_code, upstream, body_detail),
                status=response.status_code,
            )
        raise ProviderError(
            f"OmniRouter HTTP {response.status_code} on /v1/models — "
            + auth_hint(response.status_code),
            status=response.status_code,
        )
    if response.status_code != 200:
        raise ProviderError(f"OmniRouter HTTP {response.status_code} on /v1/models")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError(f"OmniRouter returned non-JSON body on /v1/models: {exc}") from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise ProviderError("unexpected /v1/models payload: missing 'data' list")
    return [str(entry.get("id")) for entry in data if isinstance(entry, dict) and entry.get("id")]
