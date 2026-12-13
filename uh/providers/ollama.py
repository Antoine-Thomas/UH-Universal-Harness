"""Ollama provider over httpx: blocking or streamed chat, model discovery, pull.

Endpoints used:
  * ``POST /api/chat``  - one turn; ``stream: false`` for blocking, ``stream: true``
    (NDJSON) when ``on_token`` is given;
  * ``GET  /api/tags``  - model discovery for ``uh model list`` / default model;
  * ``POST /api/pull``  - model download, NDJSON progress events.

Base URL: ``UH_OLLAMA_URL``, default ``http://127.0.0.1:11434``.
Every failure surfaces as :class:`ProviderError` - never as a raw httpx error.
"""

from __future__ import annotations

import json
import os
from typing import Callable, Iterator, List, Optional

import httpx

from . import Provider, ProviderError, request_messages, retry_transport

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
#: A local 8B model reading a few thousand characters can take minutes on a
#: laptop GPU/CPU mix; 120 s cut it off mid-answer and the pass lost the turn.
DEFAULT_TIMEOUT = 300.0
DISCOVERY_TIMEOUT = 5.0
PULL_READ_TIMEOUT = 300.0


def base_url() -> str:
    return (os.environ.get("UH_OLLAMA_URL") or DEFAULT_BASE_URL).rstrip("/")


def _tool_calls_from(message: dict) -> List[dict]:
    calls = message.get("tool_calls") or []
    return [call for call in calls if isinstance(call, dict)]


#: Ollama's runtime context default is small (8192 on this machine) whatever the model
#: card says - three 1536px images overflow it and the turn dies on a 400. Sending the
#: measured context is what makes a vision turn fit; the cap keeps VRAM sane on an 8 GB
#: card, where a 128k window would be the opposite failure.
NUM_CTX_CAP = 32768

#: The window we ask for when the turn does not need more. Measured on the 8 GB card
#: (2026-12-09, VRAM cleared between each run, same prompt, same tools):
#:
#:     qwen3:8b    4096 -> 5.59 GB,   0 % CPU,  9.7 s   |  8192 -> 6.19 GB,  0 % CPU
#:                 16384 -> 7.84 GB, 19.7 % CPU         | 32768 -> 10.33 GB, 38.6 % CPU
#:     qwen3.5:9b  4096 -> 5.61 GB,  0 % CPU,  9.1 s   | 32768 -> 7.34 GB, 24.1 % CPU
#:
#: Asking 32768 for every turn is what pushed an 8B model onto the CPU: the weights
#: fit, the KV cache does not. 8192 is the largest window where both stayed on the GPU.
BASE_CTX = 8192

#: ESTIMATION, pas une constante d'architecture : bytes de cache KV par token de
#: fenêtre, tirée d'un seul modèle mesuré le 09/12 (qwen3:8b : (10,33 - 5,59) Go sur
#: 28 672 tokens). Un autre modèle peut être deux fois plus gourmand ; cette valeur
#: ne sert qu'à refuser une fenêtre qui ne tiendrait visiblement pas.
CTX_BYTES_PER_TOKEN = 165_000

#: How much an image costs in tokens. Measured through UH: three 1536px pictures
#: pushed a turn to 9 641 tokens against Ollama's 8 192 default, so ~3 000 each.
#: Under-estimating this is what makes a vision turn die on a 400.
IMAGE_TOKENS = 3000

#: Room kept free for the desktop and the other processes of the card.
WINDOW_HEADROOM_BYTES = 512 * 1024 * 1024


def context_window(model: str) -> int:
    """The window to ask Ollama for: the measured one, bounded, never a guess.

    ``uh.capabilities`` reads ``model_info[…context_length]`` from ``/api/show``. An
    unknown model gets ``0`` and no ``num_ctx`` at all - which keeps the previous
    behaviour instead of inventing a number.
    """
    try:
        from .. import capabilities as uh_caps

        info = uh_caps.describe("ollama", model)
    except Exception:  # noqa: BLE001 - a broken table must not break a request
        return 0
    context = info.get("context")
    if not isinstance(context, int) or context <= 0:
        return 0
    return min(max(context, 4096), NUM_CTX_CAP)


def turn_tokens(messages: Optional[List[dict]], tools: Optional[List[dict]] = None) -> int:
    """A cheap, deliberately rough token count for the window decision.

    Four characters per token is the usual rule of thumb, and an image counts as
    ``IMAGE_TOKENS``: the point is to tell 4 000 from 40 000, not to be exact.

    The tool definitions are counted too, and they are not optional: eight to twelve
    JSON schemas weigh 800 to 1 500 tokens on their own. Left out, a turn could ask
    8 192 while sending 9 000 - Ollama truncates the oldest messages without saying
    so, and the model quietly "forgets" the start of the conversation.
    """
    total = 0
    if tools:
        # The schemas travel as JSON; a quarter of their serialised length is the
        # same rough rule as the text, and it is deliberately generous.
        total += len(json.dumps(tools, ensure_ascii=False)) // 4
    for message in messages or []:
        content = message.get("content")
        if isinstance(content, str):
            total += len(content) // 4
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    text = part.get("text")
                    if isinstance(text, str):
                        total += len(text) // 4
        images = message.get("images")
        if isinstance(images, list):
            total += IMAGE_TOKENS * len(images)
    return total


def has_images(messages: Optional[List[dict]]) -> bool:
    """True when the turn carries at least one image for the model to read."""
    for message in messages or []:
        images = message.get("images")
        if isinstance(images, list) and images:
            return True
        content = message.get("content")
        if isinstance(content, list) and any(
            isinstance(part, dict) and part.get("type") == "image_url" for part in content
        ):
            return True
    return False


def window_fits(model: str, window: int) -> bool:
    """Would this window keep the model on the GPU?

    Answers from measurements, not from a hope: the model's size comes from
    ``/api/tags`` (cached a minute), the free VRAM from ``nvidia-smi`` (cached a few
    seconds). With no measurement available the answer is ``False`` - a guess about
    VRAM is how the desktop starts swapping.
    """
    try:
        from .. import telemetry as uh_telemetry

        usage = uh_telemetry.vram_usage()
    except Exception:  # noqa: BLE001 - a probe is never worth a failed turn
        usage = None
    free = _free_vram_bytes(usage)
    size = _model_size_bytes(model)
    if free is None or not size:
        # Pas de mesure = pas de promesse : on refuse la grande fenêtre (fail-closed),
        # et on le journalise. Sans cette ligne, un tour avec image retombait sur une
        # fenêtre plus petite sans que rien ne dise pourquoi - la qualité baissait en
        # silence. ``reason`` nomme la mesure qui manque, jamais une valeur supposée.
        from .. import turnlog as uh_turnlog

        uh_turnlog.event(
            "window_no_measure",
            model=model,
            window=int(window),
            free=free,
            size=size,
            reason="no_vram_measure" if free is None else "no_model_size",
        )
        return False
    needed = size + int(window * CTX_BYTES_PER_TOKEN) + WINDOW_HEADROOM_BYTES
    return needed <= free


def _free_vram_bytes(usage: Optional[dict]) -> Optional[int]:
    if not isinstance(usage, dict):
        return None
    total = usage.get("total_mb") or usage.get("total")
    used = usage.get("used_mb") or usage.get("used")
    if not isinstance(total, (int, float)) or not isinstance(used, (int, float)):
        return None
    return int(max(0.0, float(total) - float(used)) * 1024 * 1024)


_SIZES: dict = {"at": 0.0, "table": {}}


def _model_size_bytes(model: str) -> int:
    """Size on disk of ``model``, from ``/api/tags``, remembered for a minute."""
    import time as _time

    now = _time.monotonic()
    table = _SIZES.get("table") or {}
    if not table or now - float(_SIZES.get("at") or 0.0) > 60.0:
        try:
            table = {str(entry.get("name")): int(entry.get("size") or 0) for entry in list_models()}
        except ProviderError:
            table = {}
        _SIZES["at"] = now
        _SIZES["table"] = table
    return int(table.get(str(model)) or 0)


def turn_window(
    model: str,
    messages: Optional[List[dict]],
    tools: Optional[List[dict]] = None,
) -> int:
    """The window this turn needs, and nothing more.

    A short conversation and no image ask ``BASE_CTX``: on an 8 GB card that is the
    difference between an 8B model on the GPU (9 s) and the same model split across
    CPU and GPU (31 s, measured). A longer history rounds up to the next 4096, a
    picture asks the measured window - but only if it fits, otherwise the smallest
    one that can hold the request is asked, because a window too small is a 400.
    """
    desired = context_window(model)
    if not desired:
        return 0
    base = min(desired, BASE_CTX)
    needed = turn_tokens(messages, tools)
    rounded = min(desired, max(base, ((needed + 4095) // 4096) * 4096))
    if has_images(messages):
        return desired if (desired <= base or window_fits(model, desired)) else rounded
    if needed <= base:
        return base
    return rounded


def chat_options(
    params: dict,
    model: str = "",
    messages: Optional[List[dict]] = None,
    tools: Optional[List[dict]] = None,
) -> dict:
    """Ollama's ``options`` block from the session's parameters.

    Only the keys ``/api/chat`` documents, and ``max_tokens`` becomes
    ``num_predict``: a field Ollama does not know is not "ignored", it is a 400.
    ``num_ctx`` is added from the measured window: measured on this machine, three
    1536-pixel images overflow the 8192 default and Ollama answers
    ``request (9641 tokens) exceeds the available context size``.
    """
    options: dict = {}
    for key in ("temperature", "top_p", "frequency_penalty", "presence_penalty"):
        if key in params:
            options[key] = params[key]
    if "max_tokens" in params:
        options["num_predict"] = int(params["max_tokens"])
    window = turn_window(model, messages, tools) if model else 0
    if window:
        options["num_ctx"] = window
    return options


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(
        self,
        model: str,
        base_url_override: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if not model:
            raise ProviderError("a model name is required (uh chat --model <name>)")
        super().__init__()
        self.model = model
        self.base_url = (base_url_override or base_url()).rstrip("/")
        self.timeout = timeout
        #: Compteur de réflexion : le nombre de caractères déjà pensés, jamais le
        #: texte. Branché par l'appelant qui veut rassurer l'utilisateur pendant le
        #: silence (la page), laissé à ``None`` partout ailleurs.
        self.on_reasoning: Optional[Callable[[int], None]] = None

    # -- chat -------------------------------------------------------------- #
    def _think_setting(self) -> Optional[bool]:
        """Faut-il demander à Ollama de réfléchir avant de répondre ?

        Défaut : **non**, pour un modèle qui annonce la capacité `thinking`. Mesuré
        le 12/12 au soir : un qwen3 local passait la minute à produire des tokens
        internes invisibles avant le premier mot affiché, et l'écran ne montrait
        qu'un « n'a rien renvoyé depuis 60 s ». La réflexion reste disponible, mais
        elle se demande : `think: true` dans les paramètres du tour.

        ``None`` (rien dans le corps) quand la capacité n'est pas connue : on
        n'envoie pas un champ qu'Ollama d'un autre âge pourrait refuser.
        """
        asked = (getattr(self, "request_params", {}) or {}).get("think")
        if asked is not None:
            return bool(asked)
        caps = model_capabilities(str(self.model or ""))
        if caps and "thinking" in caps:
            return False
        return None

    def chat(
        self,
        messages: List[dict],
        tools: List[dict],
        *,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> dict:
        payload: dict = {
            "model": self.model,
            "messages": request_messages(messages, wire="ollama", tools=tools),
            "stream": on_token is not None,
        }
        if tools:
            payload["tools"] = tools
        think = self._think_setting()
        if think is not None:
            payload["think"] = think
        options = chat_options(
            getattr(self, "request_params", {}) or {},
            model=str(self.model or ""),
            messages=messages,
            tools=tools,
        )
        if options:
            payload["options"] = options

        if on_token is None:
            return retry_transport(
                lambda: self._chat_blocking(payload),
                label="Ollama",
                attempts=self.retry_attempts,
                backoff=self.retry_backoff,
                sleep=self.retry_sleep,
            )
        emitted = {"any": False}

        def counted(delta: str) -> None:
            emitted["any"] = True
            on_token(delta)

        return retry_transport(
            lambda: self._chat_streaming(payload, counted),
            label="Ollama",
            emitted=lambda: emitted["any"],
            attempts=self.retry_attempts,
            backoff=self.retry_backoff,
            sleep=self.retry_sleep,
        )

    def _chat_blocking(self, payload: dict) -> dict:
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc

        if response.status_code != 200:
            raise self._http_error(response.status_code, response.text or "")

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(f"Ollama returned non-JSON body: {exc}") from exc

        if isinstance(data, dict) and data.get("error"):
            raise ProviderError(f"Ollama error: {data['error']}")

        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict):
            raise ProviderError("Ollama response has no 'message' object")

        # Ollama reports prompt_eval_count / eval_count at the top level, and the
        # model it actually served (an alias may resolve to another tag).
        self._record_meta(model=data.get("model"), usage=data)

        payload = {
            "role": "assistant",
            "content": message.get("content") or "",
            "tool_calls": _tool_calls_from(message),
        }
        # Un modele qui raisonne (qwen3) renvoie sa reflexion dans `thinking` :
        # elle est conservee A PART, jamais melangee au contenu utilisateur, et
        # un tour sans contenu n'est jamais transforme en succes.
        if message.get("thinking"):
            payload["reasoning"] = str(message["thinking"])
        # Ollama says why it stopped: "length" is our own cap, and an answer cut
        # there looks complete to the browser. The key is only present when it is
        # true - a flag on every payload would ride into the store and the next
        # request for no reason.
        if data.get("done_reason") == "length":
            payload["truncated"] = True
        return payload

    def _chat_streaming(self, payload: dict, on_token: Callable[[str], None]) -> dict:
        parts: List[str] = []
        tool_calls: List[dict] = []
        reasoning_parts: List[str] = []
        final: dict = {}
        try:
            with httpx.stream(
                "POST", f"{self.base_url}/api/chat", json=payload, timeout=self.timeout
            ) as response:
                if response.status_code != 200:
                    raise self._http_error(response.status_code, "".join(response.iter_text()))
                for line in response.iter_lines():
                    event = _parse_ndjson(line)
                    if event is None:
                        continue
                    if event.get("error"):
                        raise ProviderError(f"Ollama error: {event['error']}")
                    message = event.get("message") or {}
                    if isinstance(message, dict):
                        delta = message.get("content") or ""
                        if delta:
                            parts.append(delta)
                            on_token(delta)
                        if message.get("thinking"):
                            reasoning_parts.append(str(message["thinking"]))
                            # La réflexion n'est jamais affichée, mais on peut dire
                            # qu'elle avance : un compteur de caractères, pas le texte.
                            if self.on_reasoning is not None:
                                try:
                                    self.on_reasoning(sum(len(part) for part in reasoning_parts))
                                except Exception:  # noqa: BLE001 - jamais bloquant
                                    pass
                        calls = _tool_calls_from(message)
                        if calls:  # Ollama sends the complete list in the final chunk
                            tool_calls = calls
                    if event.get("done"):
                        final = event
                        break
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc

        # The final NDJSON event carries prompt_eval_count / eval_count.
        self._record_meta(model=final.get("model"), usage=final)
        streamed: dict = {"role": "assistant", "content": "".join(parts), "tool_calls": tool_calls}
        if reasoning_parts:
            streamed["reasoning"] = "".join(reasoning_parts)
        if final.get("done_reason") == "length":
            streamed["truncated"] = True
        return streamed

    def _http_error(self, status: int, body: str) -> ProviderError:
        """Turn Ollama's "this model cannot call tools" 400 into an instruction.

        tinyllama and friends reject the ``tools`` array outright. The raw body
        (``{"error":{"message":"registry.ollama.ai/library/tinyllama:latest does
        not support tools"}}``) tells a user nothing actionable, and the fallback
        line would only say "400 bad request". The message is rewritten and a
        short ``hint`` rides on the classified reason.
        """
        text = (body or "").strip()
        if status == 400 and "does not support tools" in text.lower():
            return ProviderError(
                f"model '{self.model}' does not support tool calling; "
                "try a different model or disable tools.",
                status=400,
                hint=f"model '{self.model}' does not support tool calling",
            )
        return ProviderError(f"Ollama HTTP {status}: {text[:300]}", status=status)

    def _unreachable(self, exc: Exception) -> ProviderError:
        """A network failure, classified: the chain may retry it or move on."""
        return ProviderError(
            f"cannot reach Ollama at {self.base_url} ({type(exc).__name__}: {exc}); "
            "start it with `ollama serve`",
            kind="timeout" if isinstance(exc, httpx.TimeoutException) else "transport",
        )


# --------------------------------------------------------------------------- #
# discovery and pull
# --------------------------------------------------------------------------- #
def list_models(
    base_url_override: str | None = None, timeout: float = DISCOVERY_TIMEOUT
) -> List[dict]:
    """Return ``[{"name", "size", "modified_at"}]`` from ``GET /api/tags``."""
    root = (base_url_override or base_url()).rstrip("/")
    try:
        response = httpx.get(f"{root}/api/tags", timeout=timeout)
    except httpx.HTTPError as exc:
        raise ProviderError(
            f"cannot reach Ollama at {root} ({type(exc).__name__}: {exc}); "
            "start it with `ollama serve`"
        ) from exc

    if response.status_code != 200:
        raise ProviderError(f"Ollama HTTP {response.status_code} on /api/tags")

    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError(f"Ollama returned non-JSON body on /api/tags: {exc}") from exc

    raw = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raise ProviderError("unexpected /api/tags payload: missing 'models' list")

    models: List[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") or entry.get("model")
        if not name:
            continue
        models.append(
            {
                "name": str(name),
                "size": int(entry.get("size") or 0),
                "modified_at": str(entry.get("modified_at") or ""),
            }
        )
    return models


#: ``/api/show`` costs one round-trip per model, and the header asks on every
#: reload: the answer only changes when the model is pulled or replaced, so it is
#: kept for the life of the process. A miss is cached too - a model that cannot
#: say is not worth asking twice.
_CAPABILITIES: dict[str, frozenset] = {}


def model_capabilities(
    name: str, base_url_override: str | None = None, timeout: float = 0.6
) -> Optional[frozenset]:
    """Capabilities Ollama reports for ``name``, or ``None`` when it cannot say.

    Ollama answers ``/api/show`` with ``{"capabilities": ["completion", "tools"]}``
    on the versions that call tools; anything else (old build, unknown model,
    timeout) is ``None`` - "unknown" is a fact the UI can show, a guess is not.
    """
    root = (base_url_override or base_url()).rstrip("/")
    key = f"{root}|{name}"
    if key in _CAPABILITIES:
        return _CAPABILITIES[key] or None
    try:
        response = httpx.post(f"{root}/api/show", json={"model": name}, timeout=timeout)
    except httpx.HTTPError:
        _CAPABILITIES[key] = frozenset()
        return None
    if response.status_code != 200:
        _CAPABILITIES[key] = frozenset()
        return None
    try:
        payload = response.json()
    except ValueError:
        _CAPABILITIES[key] = frozenset()
        return None
    raw = payload.get("capabilities") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        _CAPABILITIES[key] = frozenset()
        return None
    found = frozenset(str(item).lower() for item in raw)
    _CAPABILITIES[key] = found
    return found or None


def pull_model(
    name: str,
    on_event: Callable[[dict], None],
    base_url_override: str | None = None,
    timeout: float = PULL_READ_TIMEOUT,
) -> None:
    """``POST /api/pull`` and forward every NDJSON event to ``on_event``.

    Raises ``ProviderError`` on transport failure, bad status or an ``error``
    event. The size of a remote model is NOT known before the download
    (``/api/show`` returns 404 for a non-local model), so no client-side
    size guard is possible: the caller decides about confirmation.
    """
    root = (base_url_override or base_url()).rstrip("/")
    limits = httpx.Timeout(timeout, connect=10.0)
    try:
        with httpx.stream(
            "POST", f"{root}/api/pull", json={"name": name, "stream": True}, timeout=limits
        ) as response:
            if response.status_code != 200:
                body = "".join(response.iter_text())[:300]
                raise ProviderError(f"Ollama HTTP {response.status_code} on /api/pull: {body}")
            for line in response.iter_lines():
                event = _parse_ndjson(line)
                if event is None:
                    continue
                if event.get("error"):
                    raise ProviderError(f"Ollama error: {event['error']}")
                on_event(event)
    except httpx.HTTPError as exc:
        raise ProviderError(
            f"cannot reach Ollama at {root} ({type(exc).__name__}: {exc}); "
            "start it with `ollama serve`"
        ) from exc


def _parse_ndjson(line: str) -> dict | None:
    text = (line or "").strip()
    if not text:
        return None
    try:
        event = json.loads(text)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def iter_pull_events(name: str, base_url_override: str | None = None) -> Iterator[dict]:
    """Generator wrapper around :func:`pull_model` (handy for tests)."""
    events: List[dict] = []
    pull_model(name, events.append, base_url_override=base_url_override)
    yield from events
