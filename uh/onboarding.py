"""First-run provider selection: zero configuration, no key required (Jalon 4).

Resolution order, first hit wins:

a. Ollama reachable **with** at least one model -> use the first one;
b. Ollama reachable, no model -> ask before pulling the zero-config model
   (``ZERO_CONFIG_MODEL``); ``--pull-default-model`` skips the question, a
   remembered refusal skips the download, and a non-interactive run never pulls
   without that flag;
c. a local OmniRouter gateway that answers ``GET /v1/models`` -> use it;
d. a provider the user already added with ``uh providers add`` -> use it;
e. nothing available -> guided assistant: show where to get a free key, take
   the values, store them in ``$UH_HOME/keys.toml`` (0600).

A refusal is stored in ``$UH_HOME/onboarding.json`` so the next launch does not
ask again. Nothing is ever downloaded, *sent* to a remote provider, or written
without consent. Every probe is short-timeout: onboarding must never hang a
console that has a working setup.

The size shown for a model is approximate: a remote model's exact size is not
knowable before the pull (Ollama answers 404 on ``/api/show`` for a model that
is not local).
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import keys as keys_mod
from .config import uh_home
from .providers import ProviderError
from .providers.ollama import list_models, pull_model
from .providers.omnirouter import DEFAULT_MODEL as OMNIROUTER_DEFAULT_MODEL
from .providers.omnirouter import list_remote_models

# The one model pulled when nothing is installed: small enough to run on any
# machine (~400 MB) and tool-capable.
#
# History: the first-run suggestion used to be RAM-tiered (SMALL_MODELS, floor
# at 1.5b - a measured qwen2.5:0.5b called tools, then answered with an empty
# message). Operator ruling, 2026-11-12: 0.5b is the zero-config default; the
# console now nudges once when a post-tool answer comes back empty
# (console.run_text), which covers the measured failure mode. Re-measure if
# the nudge ever goes away.
ZERO_CONFIG_MODEL = ("qwen2.5:0.5b", "~400 Mo")

FREE_KEY_HINTS: tuple[tuple[str, str], ...] = (
    ("OpenRouter", "https://openrouter.ai/keys"),
    ("Google AI Studio", "https://aistudio.google.com/apikey"),
)


@dataclass
class Choice:
    kind: str
    model: str
    source: str  # ollama-existing | ollama-pulled | omnirouter | user-provider | guided
    message: str = ""


# --------------------------------------------------------------------------- #
# probes
# --------------------------------------------------------------------------- #
def _ollama_models() -> list[str]:
    try:
        return [str(entry["name"]) for entry in list_models(timeout=1.5)]
    except ProviderError:
        return []


def _omnirouter_ready() -> bool:
    try:
        return bool(list_remote_models(timeout=1.5))
    except ProviderError:
        return False


def _ask(prompt: str, input_fn: Callable[[str], str]) -> str:
    try:
        return input_fn(prompt)
    except (EOFError, KeyboardInterrupt):
        return ""


def refusal_path() -> Path:
    """Where the remembered default-model refusal lives (outside config.toml)."""
    return uh_home() / "onboarding.json"


def default_model_refused() -> bool:
    """True when the operator already refused the zero-config download."""
    try:
        payload = json.loads(refusal_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(isinstance(payload, dict) and payload.get("default_model_refused") is True)


def remember_default_model_refusal() -> Path:
    """Persist the refusal in ``$UH_HOME/onboarding.json`` and return its path."""
    path = refusal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict = {}
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(existing, dict):
            payload.update(existing)
    except (OSError, ValueError):
        pass
    payload["default_model_refused"] = True
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _accepted(answer: str) -> bool:
    return answer.strip().lower() in {"o", "oui", "y", "yes"}


def _refused(answer: str) -> bool:
    return answer.strip().lower() in {"n", "non"}


def _format_bytes(value: float) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f} Go"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f} Mo"
    if value >= 1_000:
        return f"{value / 1_000:.1f} Ko"
    return f"{int(value)} o"


def _pull_with_progress(
    name: str,
    pull: Callable[[str, Callable[[dict], None]], None],
    stream,
) -> bool:
    """Download ``name`` and print the progression Ollama reports; never lie on failure."""
    last_line: list[str] = []

    def report(event: dict) -> None:
        if not isinstance(event, dict):
            return
        status = str(event.get("status") or "").strip()
        completed = event.get("completed")
        total = event.get("total")
        if (
            isinstance(completed, (int, float))
            and not isinstance(completed, bool)
            and isinstance(total, (int, float))
            and not isinstance(total, bool)
            and total > 0
        ):
            percent = max(0, min(100, int(completed * 100 / total)))
            line = (
                f"  {status or 'téléchargement'} : {percent}% "
                f"({_format_bytes(float(completed))} / {_format_bytes(float(total))})"
            )
        elif status:
            line = f"  {status}"
        else:
            return
        if last_line and last_line[-1] == line:
            return
        last_line.append(line)
        print(line, file=stream)

    try:
        pull(name, report)
    except ProviderError as exc:
        print(f"  échec du téléchargement : {exc}", file=stream)
        return False
    return True


def _is_interactive(input_fn: Callable[[str], str], interactive: Optional[bool]) -> bool:
    if interactive is not None:
        return bool(interactive)
    if input_fn is not input:
        # Injected input is the test/embedding path: it exists to answer the prompt.
        return True
    return bool(getattr(sys.stdin, "isatty", lambda: False)())


def first_run_requires_onboarding() -> bool:
    """True when Ollama answers but has no local model installed."""
    return not _ollama_models() and _ollama_is_up()


def choose_provider(
    *,
    stream=None,
    input_fn: Callable[[str], str] = input,
    ollama_probe: Callable[[], list[str]] = _ollama_models,
    router_probe: Callable[[], bool] = _omnirouter_ready,
    pull: Callable[[str, Callable[[dict], None]], None] = pull_model,
    keys_reader: Callable[[], dict] = keys_mod.read_providers,
    pull_default_model: bool = False,
    interactive: Optional[bool] = None,
    local_only: bool = False,
) -> Optional[Choice]:
    """Pick a provider for the first console run. ``None`` when nothing works."""
    err = stream if stream is not None else sys.stderr
    remote_locked = bool(local_only)
    if not remote_locked:
        try:
            from .router.policy import remote_locked as remote_access_locked

            remote_locked = remote_access_locked()
        except Exception:  # noqa: BLE001 - a missing policy must not unlock remote
            remote_locked = True

    def say(text: str) -> None:
        print(text, file=err)

    # a. an installed local model
    models = ollama_probe()
    if models:
        return Choice("ollama", models[0], "ollama-existing", f"using local model {models[0]}")

    # b. Ollama up but empty: never download without consent or an explicit flag.
    if _ollama_is_up():
        name, size = ZERO_CONFIG_MODEL
        should_pull = False
        if pull_default_model:
            say(f"Option --pull-default-model : téléchargement de {name} ({size}) ...")
            should_pull = True
        elif default_model_refused():
            say(
                f"Téléchargement de {name} ignoré : refus mémorisé "
                "(relancez avec --pull-default-model pour l'autoriser)."
            )
        elif _is_interactive(input_fn, interactive):
            answer = _ask(
                f"Aucun modèle local trouvé. Télécharger {name} ({size}) ? [o/N] ",
                input_fn,
            )
            if _accepted(answer):
                say(f"Téléchargement de {name} ({size}) ...")
                should_pull = True
            elif _refused(answer):
                try:
                    path = remember_default_model_refusal()
                except OSError as exc:
                    say(
                        "Téléchargement refusé : rien n'a été téléchargé. "
                        f"Refus non mémorisé ({type(exc).__name__}: {exc})."
                    )
                else:
                    say(
                        f"Téléchargement refusé : rien n'a été téléchargé. Refus mémorisé dans {path}."
                    )
            else:
                say(
                    "Téléchargement non lancé (pas maintenant) : rien n'a été téléchargé. "
                    "Répondez « o » pour télécharger ou « n » pour refuser durablement."
                )
        else:
            say(
                f"Aucun modèle local trouvé : téléchargement de {name} non lancé en mode "
                "non interactif (ajoutez --pull-default-model pour l'autoriser)."
            )
        if should_pull and _pull_with_progress(name, pull, err):
            return Choice("ollama", name, "ollama-pulled", f"pulled {name}")

    # c. a local gateway already serving models
    if not remote_locked and router_probe():
        return Choice(
            "omnirouter", OMNIROUTER_DEFAULT_MODEL, "omnirouter", "using local OmniRouter"
        )

    # d. a provider the user already configured, but only if a local endpoint
    # actually answers (a qwen4/vLLM entry on a stopped port caused WinError 10061).
    configured = keys_reader()
    if configured:
        from .providers_admin import local_provider_answers, provider_is_local

        usable = {}
        for kind, entry in configured.items():
            base_url = (entry or {}).get("base_url")
            local = provider_is_local(kind, base_url)
            if remote_locked and not local:
                continue
            if local and not local_provider_answers(base_url):
                continue
            usable[kind] = entry
        if usable:
            kind = sorted(usable)[0]
            model = usable[kind].get("model") or ""
            return Choice(kind, model, "user-provider", f"using configured provider {kind}")

    # e. guided setup
    if remote_locked:
        return None
    return _guided(stream=err, input_fn=input_fn)


def _ollama_is_up() -> bool:
    """Cheap reachability probe that does not depend on the model list being empty."""
    try:
        import httpx

        from .providers.ollama import base_url

        response = httpx.get(f"{base_url()}/api/tags", timeout=1.5)
        return response.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _guided(*, stream, input_fn: Callable[[str], str]) -> Optional[Choice]:
    print("", file=stream)
    print("No local model and no router found. Two ways to get one:", file=stream)
    print("  - Ollama, free and on this machine   https://ollama.com/download", file=stream)
    print(
        "    (once installed, UH finds it; `uh model pull qwen2.5:0.5b` takes ~400 MB)", file=stream
    )
    print("  - a free OpenAI-compatible API key:", file=stream)
    for name, url in FREE_KEY_HINTS:
        print(f"      {name:<18} {url}", file=stream)
    print("", file=stream)
    print(
        "Add it later with: uh providers add <name> --base-url <url> --model <model>", file=stream
    )

    if not (hasattr(sys.stdin, "isatty") and sys.stdin.isatty()):
        print(
            "stdin is not a terminal: nothing configured, run `uh providers add` first.",
            file=stream,
        )
        return None

    print("Guided setup (leave a field empty to abort):", file=stream)
    name = _ask("  provider name (e.g. openrouter): ", input_fn).strip().lower()
    if not name:
        return None
    base_url = _ask("  base URL (e.g. https://openrouter.ai/api/v1): ", input_fn).strip()
    model = _ask("  model id: ", input_fn).strip()
    key = _ask(
        "  API key (input is echoed; use `uh providers add` to avoid it): ", input_fn
    ).strip()
    if not (base_url and model and key):
        print("  incomplete setup, nothing saved.", file=stream)
        return None

    try:
        path = keys_mod.add_provider(name, base_url, model, key)
    except ValueError as exc:
        print(f"  cannot save: {exc}", file=stream)
        return None
    print(f"  saved to {path} (0600 where supported)", file=stream)
    return Choice(name, model, "guided", f"saved provider {name}")
