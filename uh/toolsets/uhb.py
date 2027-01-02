"""UHB toolset (Niveau 2): the second brain's plan, its modes, and its state.

Three read-only questions, each answered without spending a token:

* ``uhb_status()`` -> ``GET {UH_UHB_URL}/status``, summarised as
  ``{connected, version, mode, harness, providers: [names], modes: [names]}``.
  Names only: the model gets the shape of the control plane, not its config.
* ``uhb_modes()`` -> ``GET /modes``: every mode with the globs it may read and
  write, the tools it may call, its model tier and whether it may pay. Prose
  (``system_prompt``) is dropped - it is another harness's internal
  instruction, and it can be long.
* ``uhb_route(prompt, mode?, complexity?)`` -> ``POST /route``: the plan UHB
  would follow - complexity, score, signals, reason, and the ordered chain. The
  first entry is the model that *would* answer; nothing is called.

Fail-closed by construction:

* the URL must be loopback (``UH_UHB_URL``, default ``http://127.0.0.1:8101``);
  an empty value disables the toolset, and a remote host is refused rather than
  contacted - UH never asks a remote "UHB" anything;
* the toolset is only built when a 1 s probe of ``GET /modes`` answers, so a UHB
  that is down - or older than this contract - contributes no tool at all and
  ``/tools`` shows nothing. Probing ``/modes`` rather than ``/status`` is the
  point: an old UHB would otherwise advertise tools that answer 404;
* a UHB that dies mid-session yields ``{"error": "uhb unreachable", "kind":
  "transport"}``: a tool result the model can read, never an exception inside
  ``run_turn``;
* every ``execute_code`` and every ``desktop_*`` call asks the operator first,
  under its own ``uhb:<tool>`` scope; with no stream wired the answer is a
  refusal, never a run. The read-only questions ask nothing - they spend nothing.

Errors carry a ``kind`` so the model can act differently: ``invalid_request``
(400 - fix the call), ``unroutable`` (409 - no model can serve this mode and
complexity; report it, do not retry), ``configuration`` (500 - UHB's setup is
broken), ``http`` (another status), ``invalid_response`` (not JSON).

No dependency beyond ``httpx``, which UH already requires.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import threading
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional
from urllib.parse import unquote, urlsplit

import httpx

ENV_URL = "UH_UHB_URL"
DEFAULT_URL = "http://127.0.0.1:8101"
TIMEOUT = 1.0  # the probe: a control plane answers fast or does not exist
#: The switch that exposes `execute_code` to the chat, and the tool it names.
EXECUTE_ENV = "UH_UHB_EXECUTE"
EXECUTE_TOOL = "execute_code"
#: Every tool UHB publishes under this prefix acts on the operator's machine -
#: clicks, keystrokes, screenshots, URLs. Visible in the catalogue, so UHB can
#: add a member without an edit here: the gate is the prefix, not a list.
DESKTOP_PREFIX = "desktop_"

#: Les refus de UHB, traduits en phrases que le modèle a le droit de lire.
#:
#: Le texte de UHB contient, pour `operator_token_*`, le chemin du secret et les noms de
#: variables d'environnement : utile à l'opérateur dans sa console, interdit dans le
#: contexte du modèle tant que les outils de fichiers ne sont pas confinés. Le détail
#: part donc au journal, et le modèle ne reçoit qu'une phrase fixe par code.
_REFUSAL_PHRASES: Dict[str, str] = {
    "operator_token_not_configured": (
        "UHB n'a pas de secret opérateur configuré : crée-le (la commande est affichée "
        "au démarrage de UHB), puis redemande l'approbation."
    ),
    "operator_token_missing": (
        "UHB a refusé : le secret opérateur n'a pas été envoyé. Vérifie la configuration "
        "du jeton côté UH."
    ),
    "operator_token_invalid": "UHB a refusé : le secret opérateur ne correspond pas.",
    "approval_required": (
        "Cette action demande une approbation : demande-la d'abord, puis renvoie le même contenu."
    ),
    "approval_params_mismatch": (
        "L'approbation portait sur un autre contenu : redemande une approbation pour cette action."
    ),
    # Les cinq codes du lot G54-A+C. UH les traduit AVANT que UHB ne les émette : un UH
    # déployé en retard lirait « code inconnu », et c'est le modèle qui paierait l'ordre
    # de livraison. Deux existent déjà côté UHB ancien (`approval_params_mismatch`
    # ci-dessus reste pour eux), trois n'existeront qu'avec le lot.
    "canonical_payload_drift": (
        "L'approbation ne couvre plus l'action demandée : son empreinte de contenu a changé. "
        "Redemande-la pour cette action, sans refaire de plan."
    ),
    "target_state_changed": (
        "Ce que cette action visait a changé depuis l'approbation : refais le plan, puis "
        "redemande une approbation pour la nouvelle action."
    ),
    "target_unreadable": (
        "L'état de ce que cette action visait n'a pas pu être lu de façon cohérente : rien "
        "n'a été exécuté. Vérifie que le fichier ne bouge plus, puis redemande."
    ),
    "target_outside_workspace": (
        "Ce que cette action visait est hors du périmètre autorisé : rien n'a été exécuté. "
        "Reste dans le workspace du projet, puis redemande."
    ),
    "approval_capacity": (
        "Trop d'approbations sont déjà en attente : attends qu'elles soient utilisées ou "
        "qu'elles expirent, puis redemande."
    ),
    "approval_check_failed": ("UHB n'a pas pu vérifier l'approbation ; rien n'a été exécuté."),
    # Les deux refus que UH produit lui-même (porte a2) : ils portent un code, comme
    # ceux de UHB, pour que le modèle lise une phrase fixe et que le détail — statut
    # HTTP, valeur lue — reste au journal.
    "approval_policy_missing": (
        "UHB ne publie pas de politique d'approbation, ou une version antérieure à celle "
        "que UH sait lire : UH n'émet aucun nonce qui ne couvrirait pas le code approuvé. "
        "Mets UH et UHB à jour ensemble."
    ),
    "approval_policy_unverified": (
        "UH n'a pas pu lire la politique d'approbation de UHB : aucun nonce n'est émis "
        "sans savoir ce qu'il couvre. Vérifie que UHB répond, puis redemande."
    ),
}
#: Réponse quand le code est présent mais inconnu de cette version de UH.
_REFUSAL_UNKNOWN = "UHB a refusé l'approbation (code inconnu)."
#: G54 : UH déclare la cible, UHB doit PROUVER qu'il l'a liée. Un serveur antérieur au
#: lot ignore `target_path` en silence ; sans écho, UH croirait la cible liée alors que
#: le contrôle serait absent — un contrôle absent qui se tait est pire qu'un refus.
TARGET_ECHO_MISSING = (
    "UHB n'a pas confirmé le fichier visé par cette action : rien n'est exécuté. "
    "Redemande l'approbation ; si cela se répète, le serveur ne sait pas encore lier une cible."
)
#: G54/F2 : seuls les chemins ABSOLUS sont acceptés. Le mint résout un relatif contre le
#: cwd du serveur, l'extrait tourne dans le dossier du run : deux fichiers différents pour
#: une même écriture. On refuse avant de demander un nonce, plutôt que de lier autre chose.
TARGET_NOT_ABSOLUTE = (
    "La cible déclarée doit être un chemin ABSOLU : l'extrait s'exécute dans son propre "
    "dossier, un chemin relatif désignerait un autre fichier. Rien n'est exécuté."
)
#: Forme d'un état de cible renvoyé par UHB : `absent` ou `sha256:<64 hex>`.
_TARGET_STATE_SHAPE = re.compile(r"^(absent|sha256:[0-9a-f]{64})$")
#: Un code venu du réseau est validé avant d'être cherché : ni espace, ni saut de ligne.
_CODE_SHAPE = re.compile(r"^[a-z_]{1,64}$")

_log = logging.getLogger("uh.uhb")


def _refusal_phrase(code: str) -> str:
    """``code: phrase fixe`` pour un refus que UH produit lui-même.

    Même forme que ``_refusal_sentence`` pour les refus de UHB : le code est un
    identifiant, la phrase est la seule chose que le modèle lit, et le détail reste au
    journal. Sans cette forme, un refus local arriverait au modèle en texte libre —
    exactement ce que #119 a fermé pour les refus du serveur.
    """
    return f"{code}: {_REFUSAL_PHRASES[code]}"


def _target_echo_ok(echoed: object) -> bool:
    """L'écho du mint prouve-t-il que la cible a été liée ?

    On ne peut pas comparer au chemin demandé : la canonisation (`realpath`, `normcase`)
    est l'affaire du serveur, et UH n'a pas à la refaire. Ce qui EST vérifiable côté
    client : la forme. Un chemin non vide et un état parmi `absent` / `sha256:<64 hex>`
    — c'est-à-dire un serveur qui a réellement capturé quelque chose.
    """
    if not isinstance(echoed, dict):
        return False
    path = echoed.get("path")
    state = echoed.get("state")
    return (
        isinstance(path, str)
        and bool(path.strip())
        and isinstance(state, str)
        and bool(_TARGET_STATE_SHAPE.match(state))
    )


def _refusal_parts(payload: Optional[Dict[str, Any]]) -> tuple[str, str]:
    """``(code, message)`` d'un refus, tels que UHB les a écrits."""
    error = (payload or {}).get("error")
    if isinstance(error, dict):
        return str(error.get("code") or "").strip(), str(error.get("message") or "").strip()
    return "", ""


def _refusal_sentence(payload: Optional[Dict[str, Any]], status: int) -> Optional[str]:
    """La phrase que le modèle peut lire, ou ``None`` si ce refus n'est pas traduit.

    ``None`` laisse passer le message de UHB, qui pour un refus de mode est le seul
    texte utile (« ce mode n'a pas cet outil »). Les codes d'approbation et de secret,
    eux, sont toujours traduits.
    """
    code, message = _refusal_parts(payload)
    if not code:
        # Pas de code : c'est un refus de mode (« ce mode n'a pas cet outil »), dont le
        # texte est l'information utile. Rien de secret ne s'y trouve.
        if message:
            _log.warning("uhb refusal HTTP %s (sans code) : %r", status, message)
        return None
    _log.warning("uhb refusal HTTP %s code=%r message=%r", status, code, message)
    if not _CODE_SHAPE.match(code):
        # Code hors forme : il ne s'affiche pas, même tronqué.
        return _REFUSAL_UNKNOWN
    # Le code est un identifiant, pas un secret : il reste visible, il nomme la cause.
    # Le texte de UHB, lui, ne passe jamais.
    return f"{code}: {_REFUSAL_PHRASES.get(code, _REFUSAL_UNKNOWN)}"


def approval_scope(name: str) -> str:
    """The gate scope of one tool: ``uhb:<tool>``.

    One scope per tool, never the bare ``uhb``: the UI remembers "always allow"
    per scope, and a shared scope would make one answer authorise every tool.
    """
    return f"uhb:{name}"


def is_gated(name: str) -> bool:
    """True when a call must carry the operator's approval before it is sent.

    Two families ask first: ``execute_code`` (it runs a snippet as the operator's
    user) and every ``desktop_*`` tool (it acts through the OS: a click, a URL, a
    keystroke). Screenshots and window titles are gated too - they leak e-mail
    subjects and file names. The read-only questions (``uhb_status``,
    ``uhb_modes``, ``uhb_route``, ``describe_tools``) spend nothing and ask
    nothing.

    A prefix rather than an enumeration, and that is the security property: a
    tool UHB catalogues tomorrow as ``desktop_<something>`` is gated by this
    function without anyone remembering to add it here.
    """
    return name == EXECUTE_TOOL or name.startswith(DESKTOP_PREFIX)


#: The scope an approval is remembered under by the UI gate. Kept as a module
#: constant for the callers that name it; it is `approval_scope(EXECUTE_TOOL)`.
APPROVAL_SCOPE = approval_scope(EXECUTE_TOOL)

CALL_TIMEOUT = 5.0  # a route decision reads the catalog, but stays local
#: How long the client waits *past* the time a snippet was allowed to run. UHB
#: starts a child, waits for it, kills the tree on timeout, scans the run
#: directory for artifacts and only then answers: the answer cannot arrive
#: before the snippet ends. A client budget equal to the requested timeout cuts
#: a run that is working exactly as asked.
EXECUTE_MARGIN = 15.0
#: Bounds used only when a catalogue does not publish them. UHB publishes
#: ``timeout.default`` and ``timeout.maximum`` in the tool schema, and those are
#: preferred: a copy here would drift from the clamp UHB actually applies.
EXECUTE_DEFAULT_TIMEOUT = 30.0
EXECUTE_MAX_TIMEOUT = 300.0
EXECUTE_MIN_TIMEOUT = 1.0
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

#: Le plan de contrôle local : lire l'état, les modes, un plan de routage, le catalogue.
#: Aucun effet sur le disque, aucune sortie hors de la boucle locale — donc une liste
#: vide, et non « pas déclaré » : ne rien faire est le cas le plus sûr.
EFFECTS: dict[str, frozenset[str]] = {
    "uhb_status": frozenset(),
    "uhb_modes": frozenset(),
    "uhb_route": frozenset(),
    "describe_tools": frozenset(),
}


TOOLS: List[dict] = [
    {
        "type": "function",
        "function": {
            "name": "uhb_status",
            "description": (
                "Check whether UHB (the second brain / control plane) is up, and "
                "return its version, active mode, harness, and the names of its "
                "providers and modes. Read-only: no model is called, nothing is "
                "spent, no prompt leaves the machine."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "uhb_modes",
            "description": (
                "List UHB's execution modes with their permissions: the path "
                "globs each may read and write, the paths it denies, the tools "
                "it may call, its model tier and whether it may use a paid "
                "model. Read-only, costs nothing."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "uhb_route",
            "description": (
                "Ask UHB which model it would use for a prompt, in a given mode, "
                "WITHOUT running anything. Returns the complexity, the reason "
                "and the ordered failover chain; the first entry is the model "
                "that would answer. No token is spent, no prompt is sent to a "
                "provider."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "The request to plan for."},
                    "mode": {
                        "type": "string",
                        "description": "UHB mode (chat, dev, review, observe). Defaults to UHB's own mode.",
                    },
                    "complexity": {
                        "type": "string",
                        "enum": ["trivial", "standard", "complex"],
                        "description": "Force a complexity instead of letting UHB classify the prompt.",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_tools",
            "description": (
                "Look up what UHB can actually do: the tools it knows, with their "
                "description and JSON Schema of parameters, the modes that declare "
                "them, and whether the current mode allows each one (with the reason "
                "when it does not). Consultation only: this does not run anything, "
                "and an `available: true` here is information, not a permission - "
                "the call itself is checked again by UHB."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "One tool to detail. Omit to list every tool.",
                    },
                    "mode": {
                        "type": "string",
                        "description": "Mode to answer for. Defaults to the mode UHB serves.",
                    },
                },
            },
        },
    },
]

#: The fields the model needs from a mode. ``system_prompt`` is dropped on
#: purpose: it is UHB's instruction, not UH's, and it is the longest field.
MODE_FIELDS = (
    "name",
    "description",
    "kind",
    "read",
    "write",
    "deny",
    "tools",
    "allow_paid",
    "max_turns",
)

#: HTTP status -> the action the model should take.
KINDS = {400: "invalid_request", 409: "unroutable", 500: "configuration"}


# --------------------------------------------------------------------------- #
# URL policy
# --------------------------------------------------------------------------- #
def _is_loopback(host: str) -> bool:
    raw = (host or "").strip().lower()
    if raw in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(raw.strip("[]")).is_loopback
    except ValueError:
        return False


def resolve_url() -> Optional[str]:
    """``UH_UHB_URL`` when it is a loopback http(s) URL, ``None`` otherwise.

    ``None`` means "no toolset": an empty variable disables UHB on purpose, and
    a non-loopback host is refused instead of being contacted.
    """
    raw = os.environ.get(ENV_URL, DEFAULT_URL)
    value = (raw or "").strip()
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"}:
        return None
    # hostname, not netloc: "http://***@evil.example" has hostname
    # evil.example, and netloc would have let it through.
    if not _is_loopback(parts.hostname or ""):
        return None
    return value.rstrip("/")


# --------------------------------------------------------------------------- #
# payload compaction
# --------------------------------------------------------------------------- #
def _scalar(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (str, int, float)):
        return str(value)
    return None


def _names(value: Any) -> List[str]:
    """Names only, from a list of entries or a name -> entry mapping."""
    names: List[str] = []
    if isinstance(value, dict):
        for key, entry in value.items():
            if isinstance(entry, dict):
                names.append(str(entry.get("name") or entry.get("id") or key))
            else:
                names.append(str(key))
    elif isinstance(value, list):
        for entry in value:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("id") or entry.get("ref")
                if name:
                    names.append(str(name))
            elif isinstance(entry, str):
                names.append(entry)
    return list(dict.fromkeys(names))


def _harness(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        name = value.get("name") or value.get("id")
        version = value.get("version")
        if name and version:
            return f"{name} {version}"
        return str(name) if name else None
    return _scalar(value)


def _execute(raw: Any) -> dict:
    """Which interpreter serves `execute_code`, and what the confinement refuses.

    Field by field, never passed through: this rides on a payload the panel
    prints, so a wrong type must become an empty value, not a browser crash.
    """
    if not isinstance(raw, dict):
        return {}
    confinement = raw.get("confinement")
    return {
        "interpreter": _scalar(raw.get("interpreter")),
        "atelier": bool(raw.get("atelier")),
        "confinement": (
            {str(key): _scalar(value) for key, value in confinement.items()}
            if isinstance(confinement, dict)
            else {}
        ),
    }


def summarize(payload: Dict[str, Any]) -> dict:
    """The compact status: what is up, what it runs, nothing else."""
    return {
        "connected": True,
        #: P2-9 : le contrat publié par UHB, tel quel. `summarize` ne l'interprète
        #: pas — c'est `uh.contract` qui décide, et lui seul.
        "contract": payload.get("contract") if isinstance(payload.get("contract"), dict) else None,
        #: GO98 : la politique d'approbation publiée, à côté de `contract`, telle quelle
        #: (un booléen ou une chaîne reste illisible pour `uh.contract.approval_policy`).
        "approval_policy": payload.get("approval_policy"),
        "version": _scalar(payload.get("version")),
        "mode": _scalar(payload.get("mode")),
        "harness": _harness(payload.get("harness")),
        "providers": _names(payload.get("providers")),
        "modes": _names(payload.get("modes")),
        #: The interpreter behind execute_code, and what that workshop refuses:
        #: the diagnostic that was missing when "matplotlib is absent" cost a
        #: whole session (point 0, 19/11).
        "execute": _execute(payload.get("execute")),
    }


def compact_mode(entry: Dict[str, Any]) -> dict:
    """One mode: permissions and envelope, without the prose."""
    mode: Dict[str, Any] = {field: entry[field] for field in MODE_FIELDS if field in entry}
    model = entry.get("model")
    if isinstance(model, dict):
        mode["model"] = {key: model[key] for key in ("tier", "max_tokens") if key in model}
    return mode


def compact_decision(payload: Dict[str, Any]) -> dict:
    """One plan: what would answer, why, and the failover order.

    ``base_url`` and ``api_key_env`` are left out: they describe UHB's
    installation, not the decision, and the model cannot act on them.
    """
    chain: List[dict] = []
    raw_chain = payload.get("chain")
    if isinstance(raw_chain, list):
        for candidate in raw_chain:
            if isinstance(candidate, dict):
                chain.append(
                    {
                        "ref": _scalar(candidate.get("ref")),
                        "tier": _scalar(candidate.get("tier")),
                        "model_id": _scalar(candidate.get("model_id")),
                    }
                )
    signals = payload.get("signals")
    return {
        "mode": _scalar(payload.get("mode")),
        "complexity": _scalar(payload.get("complexity")),
        "score": payload.get("score"),
        "signals": signals if isinstance(signals, dict) else {},
        "allow_paid": payload.get("allow_paid"),
        "reason": _scalar(payload.get("reason")),
        "chosen": chain[0]["ref"] if chain else None,
        "chain": chain,
    }


def _json(response: httpx.Response) -> Optional[Dict[str, Any]]:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _message(payload: Optional[Dict[str, Any]]) -> str:
    """UHB's own message, which names the accepted modes or complexities."""
    error = (payload or {}).get("error")
    if isinstance(error, dict):
        return str(error.get("message") or "")
    return str(error or "")


def _unreachable() -> dict:
    return {"error": "uhb unreachable", "kind": "transport"}


def _invalid() -> dict:
    return {"error": "uhb returned invalid JSON", "kind": "invalid_response"}


def _failure(response: httpx.Response) -> dict:
    """Map a status code to the action the model should take.

    UHB is the authority: a 403 means the mode does not allow this, and the payload
    says ``type: forbidden`` in the same shape ``uh/agent.py`` uses when it refuses
    a tool it was never offered. The model reads one vocabulary, not two.
    """
    payload_in = _json(response)
    phrase = _refusal_sentence(payload_in, response.status_code)
    detail = phrase if phrase else _message(payload_in)
    forbidden = response.status_code == 403
    payload: dict = {
        "error": detail or f"uhb HTTP {response.status_code}",
        "kind": KINDS.get(response.status_code, "http"),
        "status": response.status_code,
    }
    payload["type"] = "forbidden" if forbidden else "tool_error"
    # A refusal caused by the mode is not a permission bug and not the model's
    # fault: the tool exists, the profile does not carry it. Marking it lets the
    # interface offer the only thing that helps - a click that grants execution -
    # instead of a sentence that sends the user looking for a setting.
    if forbidden and "has no tool" in (detail or ""):
        payload["reason"] = "mode_forbidden"
        payload["mode"] = _mode_from_detail(detail or "")
    return payload


def _mode_from_detail(detail: str) -> str:
    """`mode 'chat' has no tool 'execute_code'` -> ``chat``."""
    match = re.search(r"mode '([^']+)'", detail)
    return match.group(1) if match else ""


# --------------------------------------------------------------------------- #
# transport
# --------------------------------------------------------------------------- #
def _operator_headers() -> Dict[str, str]:
    """The operator secret UHB expects on execution and desktop routes (P0-3A).

    Imported lazily: a module-level import of `uh.uhb_spawn` here would close the cycle
    `mcp_http` -> `toolsets.uhb` -> `uhb_spawn`. Empty when UH holds no secret — the
    header is then absent and UHB answers ``operator_token_missing``, which is the
    honest outcome: better a clear 403 than a silent pass.
    """
    from ..uhb_spawn import operator_token

    token = operator_token()
    return {"X-UHB-Token": token} if token else {}


def _refusal_because(response: "httpx.Response") -> str:
    """UHB's own words for a refused nonce, code first — it names the fix.

    ``operator_token_not_configured`` arrive ici avec la commande à lancer ; la remplacer
    par un « refusé » générique ferait perdre le seul élément actionnable de la réponse.
    """
    payload = _json(response) or {}
    phrase = _refusal_sentence(payload, response.status_code)
    if phrase:
        return phrase
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
        if message:
            return message
    return f"UHB refused the approval request (HTTP {response.status_code})"


#: Route d'artefact UHB servie en boucle locale : /runs/<run>/artifacts/<relative>.
ARTIFACT_PATH = re.compile(r"^/runs/[A-Za-z0-9._-]+/artifacts/.+$")
#: Miroir de la borne UHB (MAX_IMAGE_BYTES) : au-delà, rien n'est récupéré.
ARTIFACT_MAX_BYTES = 32 * 1024 * 1024


@contextmanager
def _client(timeout: float, client: Optional[httpx.Client]) -> Iterator[httpx.Client]:
    """Reuse an injected client (tests), or own a short-lived one per call."""
    if client is not None:
        yield client
        return
    with httpx.Client(timeout=timeout) as made:
        yield made


def _runtime_gate_refusal() -> str:
    """Un UHB incompatible avec celui réellement utilisé ferme le client avant HTTP.

    Le verdict (serveur existant via GET /status, sinon checkout prioritaire puis
    paquet installé) et son cache court vivent dans ``uh.setup`` ; toute
    installation/mise à jour par ``uh setup --full`` l'invalide.
    """
    from .. import setup as setup_mod

    try:
        return setup_mod.runtime_refusal()
    except Exception as exc:  # noqa: BLE001 - un doute ferme la porte
        return f"compatibilité UHB illisible ({exc})"


def _compatibility_error(refusal: str) -> Dict[str, Any]:
    return {
        "error": f"UHB incompatible : {refusal}",
        "type": "forbidden",
        "kind": "forbidden",
        "status": 409,
        "reason": "compatibility",
    }


def probe(
    url: Optional[str] = None,
    timeout: float = TIMEOUT,
    client: Optional[httpx.Client] = None,
) -> bool:
    """True when a UHB exposing the ``/modes`` + ``/route`` contract answers.

    ``GET /modes`` is the probe on purpose: it exists only once that contract is
    deployed. An older UHB is then invisible rather than half-usable.
    """
    target = url or resolve_url()
    if not target:
        return False
    if _runtime_gate_refusal():
        return False
    try:
        with _client(timeout, client) as http:
            response = http.get(f"{target}/modes")
    except Exception:  # noqa: BLE001 - a probe reports a state, never raises
        return False
    payload = _json(response)
    return response.status_code == 200 and isinstance((payload or {}).get("modes"), list)


#: Sentinelle de `TurnApprover(home_thread=…)` : « le fil qui construit la clôture ».
_SENTINEL = object()


class TurnApprover:
    """La clôture d'approbation d'un *tour* : un refus ferme l'outil, une autorisation non.

    Le tour web s'exécute dans un fil dédié (`uh-chat-<session>`) où la boucle d'agent
    appelle les outils séquentiellement : `__call__` n'est donc jamais invoqué depuis la
    boucle asyncio. La garde de fil le vérifie au lieu de l'espérer — depuis un autre fil,
    l'attente bloquerait le serveur, on refuse donc net (fail-closed).

    États tenus pour la durée du tour, dans la clôture (rien de global) :
    * ``_closed`` : verdict de fermeture par outil — après un refus humain (``DENIED``)
      ou une expiration (``EXPIRED``), tout appel ultérieur reçoit le verdict initial sans
      nouvelle carte ; une erreur de l'approbateur (``owner_error``) ferme aussi l'outil.
      Une autorisation (``ALLOWED``/``TRUSTED``) ne ferme rien : un autre script du même
      tour redemande sa propre carte, ou passe sans carte sur « toujours autoriser ces
      arguments exacts ».
    """

    def __init__(
        self,
        notify: Callable[[Dict[str, Any]], None],
        context: Any = None,
        *,
        home_thread=_SENTINEL,
    ):
        self._lock = threading.Lock()
        self._closed: Dict[str, Any] = {}
        self._notify = notify
        self._context = context if context is not None else {}
        self._home = threading.get_ident() if home_thread is _SENTINEL else home_thread

    def __call__(self, tool: str, arguments: Dict[str, Any]) -> Any:
        from ..mcp_http import GATE, ApprovalOutcome, ApprovalResult

        if self._home is not None and threading.get_ident() != self._home:
            # Refus immédiat : `_approval_refusal` le traduit en `approval_refused`.
            raise RuntimeError("approval: attente bloquante hors du fil du tour")
        with self._lock:
            closed = self._closed.get(tool)
        if closed is not None:
            return closed
        try:
            result = GATE.ask(
                approval_scope(tool),
                tool,
                arguments,
                notify=self._notify,
                context=self._context or None,
            )
        except BaseException:
            # Une approbation qui lève ferme l'outil pour le tour.
            with self._lock:
                self._closed[tool] = ApprovalResult(
                    ApprovalOutcome.ALREADY_REFUSED, None, "owner_error"
                )
            raise
        if (
            result.outcome in (ApprovalOutcome.DENIED, ApprovalOutcome.EXPIRED)
            and not result.detail
        ):
            # Seul un refus sans détail ferme l'outil : no_digest (arguments illisibles) et
            # approver_error n'imputent rien à l'opérateur et ne doivent pas bloquer
            # les appels valides du même tour.
            with self._lock:
                self._closed[tool] = result
        return result


def approver_for(
    notify: Callable[[Dict[str, Any]], None],
    context: Optional[Dict[str, Any]] = None,
) -> Callable[[str, Dict[str, Any]], Any]:
    """L'approbateur d'un tour, lié à la porte de l'interface.

    Le contexte (session, tour) vient de l'appelant ou, à défaut, de l'attribut
    ``context`` posé sur `notify` par le serveur web : aucun paramètre de plus à faire
    traverser les constructeurs de toolsets.
    """
    if context is None:
        context = getattr(notify, "context", None)
    return TurnApprover(notify, context)


def _refusal_payload(name: str, verdict: Any) -> Dict[str, Any]:
    """Traduit un `ApprovalResult` en refus typé, dans le vocabulaire partagé.

    Le détail passe avant l'issue : une erreur de l'approbateur (``approver_error``), des
    arguments illisibles (``no_digest``) ou une défaillance du propriétaire
    (``owner_error``) ne sont pas des refus de l'opérateur — il n'a rien refusé. Deux
    raisons seulement : ``approval_refused`` (refus humain, erreur de l'approbateur,
    arguments illisibles, erreur du propriétaire) et ``approval_expired`` (personne n'a
    répondu dans le délai). Le champ ``outcome`` distingue les situations secondaires
    sans multiplier les raisons.
    """
    from ..mcp_http import ApprovalOutcome

    outcome = verdict.outcome
    detail = str(verdict.detail or "")
    if detail == "approver_error":
        reason, label = "approval_refused", "approver_error"
        error = (
            f"la vérification d'approbation pour {name} a échoué (approbateur en erreur) : "
            "rien n'a été exécuté. Aucune autorisation n'est accordée dans le doute."
        )
    elif detail == "no_digest":
        reason, label = "approval_refused", "no_digest"
        error = (
            f"{name} : arguments illisibles, aucune autorisation possible : rien n'a été exécuté."
        )
    elif outcome is ApprovalOutcome.EXPIRED or verdict.original_outcome is ApprovalOutcome.EXPIRED:
        reason, label = "approval_expired", "expired"
        error = (
            f"{name} : aucune réponse dans le délai, donc refusé : rien n'a été exécuté. "
            "Ne redemande pas cet appel dans ce tour."
        )
    elif outcome is ApprovalOutcome.DENIED or verdict.original_outcome is ApprovalOutcome.DENIED:
        reason, label = "approval_refused", "denied"
        error = (
            f"{name} a été refusé par l'opérateur : rien n'a été exécuté. "
            "Ne redemande pas cet appel sans nouvelle instruction."
        )
    else:
        # Seul owner_error arrive ici : une autorisation ne ferme rien, un refus sans
        # détail est traité plus haut. La demande précédente a échoué, l'opérateur
        # n'a rien refusé.
        reason = "approval_refused"
        label = detail or "owner_error"
        error = (
            f"la demande d'approbation précédente pour {name} a échoué : "
            "rien n'a été exécuté dans ce tour."
        )
    # Un refus qui ne ferme pas l'outil pour le tour le dit : no_digest (arguments
    # illisibles) et approver_error (vérification en échec) ne bloquent pas les
    # appels valides du même tour, contrairement à un refus humain, une expiration
    # ou une erreur du propriétaire.
    turn_closed = label not in ("no_digest", "approver_error")
    return {
        "error": error,
        "type": "forbidden",
        "kind": "forbidden",
        "status": 403,
        "tool": name,
        "reason": reason,
        "outcome": label,
        "retry": False,
        "turn_closed": turn_closed,
    }


class Uhbtoolset:
    """Three read-only tools: UHB's state, its modes, its plan."""

    name = "uhb"
    tools = TOOLS

    def __init__(
        self,
        url: str,
        timeout: float = CALL_TIMEOUT,
        client: Optional[httpx.Client] = None,
        discover: bool = False,
        approver: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
    ) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.client = client
        #: Asks the operator before a snippet runs. `None` means the interface wired
        #: nothing, and then `execute_code` is refused rather than run: the design is
        #: fail-closed, so a missing approval control cannot become "it runs anyway".
        self.approver = approver
        #: Tools UHB catalogues that this file does not hardcode. Their names and
        #: schemas come from `GET /tools` at construction: a list here would be a
        #: second registry, and the two would drift the first time one changed.
        self.tools = list(TOOLS)
        self.remote: set[str] = set()
        #: Tools UHB knows but does not publish to the mode it serves, with the
        #: modes that do declare them. This is what turns "unknown tool" into a
        #: typed `mode_forbidden` for the interface's « Autoriser » card (point 2).
        self.blocked: Dict[str, Dict[str, Any]] = {}
        #: Pourquoi UHB a refusé le dernier nonce (P0-3A). Sans cela, un serveur sans
        #: secret opérateur produisait « uhb did not issue one », qui n'indique pas quoi
        #: faire — alors que la réponse de UHB, elle, nomme le fichier à créer.
        self._approval_error: str = ""
        #: The mode read once from `/status`, so `explain_missing` never asks twice.
        self._mode: str = ""
        #: P2-9 : contrat lu une fois par instance — (état, phrase), None tant que
        #: `/status` n'a pas répondu. Une majeure différente refuse les appels.
        self._contract_state: Optional[tuple[str, str]] = None
        #: Bounds published by UHB for `execute_code.timeout` (``default`` and
        #: ``maximum``), captured from the catalogue so this file never carries a
        #: second copy of the clamp. Empty until a catalogue is read.
        self.execute_limits: Dict[str, float] = {}
        if discover:
            self._discover()
        #: The last plan UHB returned in this session. The Decision view reads it
        #: to report what the model actually asked, instead of guessing.
        self.last_route: Optional[dict] = None

    @classmethod
    def from_environment(cls, probe_fn=None, notify=None) -> Optional["Uhbtoolset"]:
        """Build the toolset only when UHB answers. ``None`` means "no tools".

        ``notify`` is the turn's stream: with it, `execute_code` asks the operator
        before running and UHB checks the approval it is given. Without it, the tool
        stays advertised but refuses every call — a toolset built for a panel is not
        a permission to execute.
        """
        url = resolve_url()
        if url is None:
            return None
        if _runtime_gate_refusal():
            return None
        check = probe_fn or probe
        if not check(url):
            return None
        # Production builds the catalogue into the toolset; tests construct directly,
        # so they are not forced into an extra request they did not script.
        return cls(url, discover=True, approver=approver_for(notify) if notify else None)

    def call(self, name: str, args: Optional[dict] = None) -> dict:
        arguments = dict(args or {})
        gate_refusal = _runtime_gate_refusal()
        if gate_refusal:
            return _compatibility_error(gate_refusal)
        if name == "uhb_status":
            return self.status()
        if name == "uhb_modes":
            return self.modes()
        if name == "uhb_route":
            return self.route(
                str(arguments.get("prompt") or ""),
                str(arguments.get("mode") or ""),
                str(arguments.get("complexity") or ""),
            )
        if name == "describe_tools":
            return self.describe_tools(
                str(arguments.get("name") or ""), str(arguments.get("mode") or "")
            )
        if name in self.remote:
            if is_gated(name):
                refusal = self._approval_refusal(name, arguments)
                if refusal is not None:
                    return refusal
            # P2-9 : un contrat majeur différent se refuse ici, pas au milieu d'un
            # appel qui renverrait des champs manquants.
            mismatch = self._contract_refusal()
            if mismatch is not None:
                return mismatch
            # UHB decides: this only transports the call and its answer.
            return self._call_remote(name, arguments)
        return {"error": f"unknown tool: {name}", "type": "forbidden", "tool": name}

    def _contract_refusal(self) -> Optional[dict]:
        """Refuse d'appeler UHB quand les deux majeures de contrat diffèrent.

        La sonde est faite une fois par instance : le contrat ne change pas pendant
        une session, et un `/status` par appel coûterait un aller-retour à chaque
        outil. Une incompatibilité est nommée ici, avant tout appel, au lieu de
        laisser un champ manquant échouer loin de sa cause.
        """
        if self._contract_state is None:
            payload = self._get("/status")
            if "error" in payload:
                # UHB muet : ce n'est pas un problème de contrat, et le refus
                # viendra de l'appel lui-même.
                self._contract_state = ("unknown", "")
            else:
                from .. import contract as uh_contract

                self._contract_state = uh_contract.check(payload)
        state, sentence = self._contract_state
        if state != "incompatible":
            return None
        return {
            "error": sentence,
            "type": "forbidden",
            "kind": "forbidden",
            "status": 409,
            "reason": "contract_mismatch",
        }

    def _policy_refusal(self) -> str:
        """Pourquoi UH ne peut pas affirmer que ce nonce couvrira ce code — ou ``""``.

        a2 : la politique est **relue à chaque émission de nonce**, par un GET. Un
        `/status` lu une fois au démarrage ne dit rien du serveur qui répond
        maintenant — et c'est précisément le cas mesuré le 04/12 (matrice, combinaison
        B) : un UHB d'avant P0-1 mint un nonce qui ne regarde pas le corps de l'appel,
        l'exécution marche, et l'approbation ne porte plus sur le code approuvé.

        Fail-closed à chaque doute : GET en échec, clé absente, valeur qui n'est pas un
        entier (``True`` n'est pas 1), valeur < ``APPROVAL_POLICY``. Le détail part au
        journal ; le modèle ne lit que la phrase fixe du code.
        """
        from .. import contract as uh_contract

        payload = self._get("/status")
        if "error" in payload:
            _log.warning("approval policy unreadable: %s", payload.get("error"))
            return _refusal_phrase("approval_policy_unverified")
        policy = uh_contract.approval_policy(payload)
        if policy is not None and policy >= uh_contract.APPROVAL_POLICY:
            return ""
        _log.warning("approval policy %r, UH speaks v%d", policy, uh_contract.APPROVAL_POLICY)
        return _refusal_phrase("approval_policy_missing")

    def _approval_refusal(self, name: str, arguments: dict) -> Optional[dict]:
        """Refuse a call the operator did not authorise, in the shared vocabulary.

        The question is asked here, in the turn's thread, so the answer arrives while
        the tool call is waiting — and UHB still demands its own nonce afterwards for
        `execute_code`. Two checks, two authorities: the interface carries the
        decision, the backend enforces it.

        ``name`` is the tool actually asked for, and it is what the refusal reports:
        a refusal that names `execute_code` while the call was `desktop_click`
        would misdirect the operator's next answer.
        """
        from ..mcp_http import ApprovalOutcome, ApprovalResult

        if self.approver is None:
            return {
                "error": (
                    f"{name} needs an approval and this interface wired none: nothing was run"
                ),
                "type": "forbidden",
                "kind": "forbidden",
                "status": 403,
                "tool": name,
                "reason": "approval_required",
                "outcome": "unwired",
                "retry": False,
                "turn_closed": False,
            }
        try:
            raw = self.approver(name, arguments)
        except Exception:  # noqa: BLE001 - a broken notifier is a refusal, not a run
            raw = ApprovalResult(ApprovalOutcome.DENIED, None, "approver_error")
        if isinstance(raw, ApprovalResult):
            verdict = raw
        elif isinstance(raw, ApprovalOutcome):
            verdict = ApprovalResult(raw)
        else:
            # Un faux de test peut encore répondre un booléen : même lecture, même refus.
            verdict = ApprovalResult(ApprovalOutcome.ALLOWED if raw else ApprovalOutcome.DENIED)
        if verdict.allowed:
            return None
        return _refusal_payload(name, verdict)

    def _mint_approval(
        self,
        params: Optional[Dict[str, Any]] = None,
        target_path: Optional[str] = None,
        tool: str = EXECUTE_TOOL,
    ) -> Optional[str]:
        """Ask UHB for the nonce one call is allowed to carry; `None` on any doubt.

        ``params`` est l'action que le nonce couvre. Le champ est additif : un UHB qui
        ne le lit pas ignore un paramètre inconnu et mint comme avant — c'est ce qui
        permet de livrer UH d'abord, puis de rendre la vérification obligatoire côté
        UHB (P0-1, étape 2). Sans lui, deux extraits différents obtenaient le même
        nonce, et rien ne pouvait être comparé.

        UHB is the authority here, so a refusal, a timeout or a payload without an id
        all mean the same thing: nothing runs. Returning an empty string instead
        would push the decision to the next layer, which is exactly what the nonce
        exists to prevent.

        a2 : avant de demander le nonce, la politique d'approbation est relue (un GET).
        Un UHB qui ne la publie pas — ou pas à la version que UH sait lire — n'en reçoit
        aucune : ce n'est pas un essai, c'est un refus.

        ``tool`` est ``execute_code`` ou l'un des outils desktop_* : le nom est lié à
        l'empreinte côté UHB, et le mint desktop n'accepte pas de ``target_path``
        (cette cible est une notion de fichier propre à execute_code).
        """
        self._approval_error = ""
        refusal = _runtime_gate_refusal()
        if refusal:
            self._approval_error = f"UHB incompatible : {refusal}"
            return None
        if tool != EXECUTE_TOOL and not tool.startswith(DESKTOP_PREFIX):
            self._approval_error = f"{tool} does not take an approval"
            return None
        if tool != EXECUTE_TOOL and target_path is not None:
            self._approval_error = "target_path is not supported for desktop tools"
            return None
        if target_path is not None and not os.path.isabs(target_path):
            self._approval_error = TARGET_NOT_ABSOLUTE
            return None
        policy_refusal = self._policy_refusal()
        if policy_refusal:
            self._approval_error = policy_refusal
            return None
        body: Dict[str, Any] = {"tool": tool}
        if params is not None:
            body["params"] = params
        if target_path is not None:
            # G54 : la cible est déclarée AU MINT, pas seulement à l'exécution — c'est au
            # mint que son état est capturé, et l'empreinte porte le chemin et l'état.
            body["target_path"] = target_path
        try:
            with _client(self.timeout, self.client) as http:
                response = http.post(
                    f"{self.url}/tools/approvals", json=body, headers=_operator_headers()
                )
        except Exception as exc:  # noqa: BLE001 - no nonce means no run
            self._approval_error = f"UHB is unreachable ({exc.__class__.__name__})"
            return None
        if response.status_code != 200:
            self._approval_error = _refusal_because(response)
            return None
        payload = _json(response)
        nonce = (payload or {}).get("approval_id") if isinstance(payload, dict) else None
        if not nonce:
            self._approval_error = "UHB answered without an approval id"
            return None
        if target_path is not None and not _target_echo_ok((payload or {}).get("target")):
            # Cible déclarée, binding non prouvé : refus fail-closed, aucun nonce.
            self._approval_error = TARGET_ECHO_MISSING
            return None
        return str(nonce)

    # -- catalogue-driven tools --------------------------------------------- #
    def _discover(self) -> None:
        """Add the tools UHB catalogs that this file does not name.

        A tool already declared here (the three read-only ones, `describe_tools`)
        keeps its hand-written spec: its description mentions behaviour this client
        knows better than a generic string. Everything else is taken verbatim.
        """
        payload = self._get("/tools")
        entries = payload.get("tools") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return
        known = {spec["function"]["name"] for spec in self.tools}
        #: `execute_code` runs a subprocess, so it is not offered on the generic
        #: route — and it is only offered at all when the operator said so. Two
        #: conditions, both required: the switch, and a catalogue that publishes it.
        execute_allowed = os.environ.get(EXECUTE_ENV, "").strip() == "1"
        for entry in entries:
            name = str((entry or {}).get("name") or "")
            parameters = (entry or {}).get("parameters")
            if not name or name in known or not isinstance(parameters, dict):
                continue
            in_process = (entry or {}).get("execution_type") == "in_process"
            if not in_process and not (name == EXECUTE_TOOL and execute_allowed):
                # Not offered here — but if the reason is the mode, remember the
                # name so a model that calls it anyway gets a `mode_forbidden`
                # answer (with the modes that do declare it) instead of "unknown".
                declared = entry.get("available_in")
                if isinstance(declared, list) and declared:
                    self.blocked[name] = {
                        "available_in": [str(item) for item in declared],
                        "execution_type": str(entry.get("execution_type") or ""),
                    }
                continue
            self.tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": str(entry.get("description") or "")[:1000],
                        "parameters": parameters,
                    },
                }
            )
            self.remote.add(name)
            if name == EXECUTE_TOOL:
                self._read_execute_limits(parameters)

    def _read_execute_limits(self, parameters: dict) -> None:
        """Keep the `timeout` bounds UHB publishes, so the wait matches its clamp."""
        spec = (parameters.get("properties") or {}).get("timeout")
        if not isinstance(spec, dict):
            return
        limits: Dict[str, float] = {}
        for key in ("default", "maximum"):
            try:
                limits[key] = float(spec[key])
            except (KeyError, TypeError, ValueError):
                continue
        self.execute_limits = limits

    def execute_timeout(self, arguments: dict) -> float:
        """Client budget for one `execute_code` call: the snippet's time plus margin.

        UHB answers only after the child is over (killed on timeout, artifacts
        scanned), so the transport must outwait the snippet. The requested value is
        bounded by what the catalogue published - not by a constant copied here.
        """
        default = self.execute_limits.get("default", EXECUTE_DEFAULT_TIMEOUT)
        ceiling = self.execute_limits.get("maximum", EXECUTE_MAX_TIMEOUT)
        raw = arguments.get("timeout")
        try:
            requested = float(raw) if raw is not None else default
        except (TypeError, ValueError):
            requested = default
        if requested <= 0:
            requested = default
        return min(max(requested, EXECUTE_MIN_TIMEOUT), ceiling) + EXECUTE_MARGIN

    def _call_timeout(self, name: str, arguments: dict) -> float:
        """Per-call transport timeout: only `execute_code` gets the longer budget."""
        if name == EXECUTE_TOOL:
            return self.execute_timeout(arguments)
        return self.timeout

    def _call_remote(self, name: str, arguments: dict) -> dict:
        """POST an argument object to UHB.

        `execute_code` has its own route and a body shape that is not a parameter
        object; everything else goes to the generic one. The transport differs,
        the authority does not: UHB checks the mode in both cases.
        """
        refusal = _runtime_gate_refusal()
        if refusal:
            return _compatibility_error(refusal)
        path = "/tools/execute" if name == EXECUTE_TOOL else f"/tools/{name}"
        body: Dict[str, Any] = dict(arguments or {})
        if name == EXECUTE_TOOL:
            # The transcript draws a figure from a data URL, never from a path, and
            # UH refuses to read a file the tool merely named (tests/test_tool_images:
            # "a path without a data url is not read"). UHB inlines only on request,
            # so the request is made here: this is a transport detail of the chat,
            # not a choice left to the model. Above UHB's 1.5 MB inline limit the
            # image stays a path — UHB says so in its notes.
            body["include_base64"] = True
            # The operator's answer was carried by `call()`. UHB wants its own proof:
            # a nonce it mints, single use, and checks itself. Without one, nothing
            # runs — including here, rather than sending a body that would be refused.
            declared = body.get("target_path")
            nonce = self._mint_approval(
                {"code": body.get("code")},
                target_path=str(declared) if declared else None,
                tool=EXECUTE_TOOL,
            )
            if nonce is None:
                return {
                    "error": (
                        "execute_code needs an approval nonce and UHB did not "
                        f"issue one — {self._approval_error or 'no reason given'}. "
                        "Nothing was executed."
                    ),
                    "type": "forbidden",
                    "kind": "forbidden",
                    "status": 403,
                    "tool": EXECUTE_TOOL,
                    "reason": "approval_required",
                }
            body["approval_id"] = nonce
        elif is_gated(name):
            if body.get("target_path") is not None:
                return {
                    "error": f"{name} does not accept target_path: nothing was run",
                    "type": "forbidden",
                    "kind": "forbidden",
                    "status": 400,
                    "tool": name,
                    "reason": "invalid_request",
                }
            nonce = self._mint_approval(dict(body), tool=name)
            if nonce is None:
                return {
                    "error": (
                        f"{name} needs an approval nonce and UHB did not issue one — "
                        f"{self._approval_error or 'no reason given'}. "
                        "Nothing was executed."
                    ),
                    "type": "forbidden",
                    "kind": "forbidden",
                    "status": 403,
                    "tool": name,
                    "reason": "approval_required",
                }
            body["approval_id"] = nonce
        try:
            with _client(self._call_timeout(name, arguments), self.client) as http:
                # Le secret opérateur n'accompagne que les routes qui exécutent du
                # code ou des outils desktop (is_gated) : l'envoyer sur les routes
                # de lecture élargirait son exposition sans rien protéger (P0-3A).
                headers = _operator_headers() if is_gated(name) else None
                response = http.post(f"{self.url}{path}", json=body, headers=headers)
        except Exception:  # noqa: BLE001 - transport failure is a tool result
            return _unreachable()
        if response.status_code >= 400:
            return _failure(response)
        payload = _json(response)
        return payload if isinstance(payload, dict) else _invalid()

    def fetch_artifact(self, url: str, *, max_bytes: int = ARTIFACT_MAX_BYTES) -> Optional[bytes]:
        """Récupère les octets d'un artefact image de ce même UHB (loopback).

        Seule une route ``/runs/<id>/artifacts/...`` de l'instance déjà configurée
        est lue : jamais une URL absolue, jamais un chemin traversant. Utilisé
        uniquement à l'affichage (fil de discussion), jamais pour le modèle ; le
        plafond ``max_bytes`` borne ce qui peut être inliné dans le fil.
        """
        if not isinstance(url, str) or not ARTIFACT_PATH.match(url) or ".." in unquote(url):
            return None
        if _runtime_gate_refusal():
            return None
        limit = min(int(max_bytes), ARTIFACT_MAX_BYTES)
        if limit <= 0:
            return None
        try:
            with _client(self.timeout, self.client) as http:
                with http.stream("GET", f"{self.url}{url}") as response:
                    if response.status_code != 200:
                        return None
                    declared = response.headers.get("content-length")
                    if declared is not None:
                        try:
                            if int(declared) > limit:
                                return None
                        except ValueError:
                            pass
                    chunks: List[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if total > limit:
                            return None
                        chunks.append(chunk)
        except Exception:  # noqa: BLE001 - une image manquante ne casse pas l'affichage
            return None
        data = b"".join(chunks)
        return data or None

    def _get(self, path: str) -> Dict[str, Any]:
        """GET ``path``: UHB's payload, or a tool-error dict carrying ``error``.

        Trois issues, trois ``kind`` : un UHB qui refuse la connexion (port fermé,
        processus absent) n'est pas un UHB lent, et l'interface ne doit pas dire
        « rien ne répond » à propos d'un processus qui tourne et réfléchit. Le
        timeout est donc distingué ici, au seul endroit qui voit l'exception.
        """
        refusal = _runtime_gate_refusal()
        if refusal:
            return _compatibility_error(refusal)
        try:
            with _client(self.timeout, self.client) as http:
                response = http.get(f"{self.url}{path}")
        except httpx.ConnectTimeout:
            # La connexion n'a jamais abouti : rien n'écoute (ou le pare-feu
            # avale les SYN). C'est une absence, pas une lenteur — mesuré sur
            # Windows, où un port fermé produit un ConnectTimeout, pas un refus.
            return _unreachable()
        except httpx.TimeoutException:
            return {"error": f"uhb timeout after {self.timeout:g}s", "kind": "timeout"}
        except Exception:  # noqa: BLE001 - a dead UHB is a tool error, not a crash
            return _unreachable()
        if response.status_code != 200:
            return _failure(response)
        payload = _json(response)
        if payload is None:
            return _invalid()
        return payload

    def status(self) -> dict:
        payload = self._get("/status")
        if "error" in payload:
            return payload
        return summarize(payload)

    def modes(self) -> dict:
        payload = self._get("/modes")
        if "error" in payload:
            return payload
        entries = payload.get("modes")
        if not isinstance(entries, list):
            return _invalid()
        return {"modes": [compact_mode(entry) for entry in entries if isinstance(entry, dict)]}

    def route(self, prompt: str, mode: str = "", complexity: str = "") -> dict:
        """The plan UHB would follow. Nothing is executed, nothing is spent."""
        text = (prompt or "").strip()
        if not text:
            return {"error": "prompt is required", "kind": "invalid_request"}
        body: Dict[str, Any] = {"prompt": text}
        if mode.strip():
            body["mode"] = mode.strip()
        if complexity.strip():
            body["complexity"] = complexity.strip()
        refusal = _runtime_gate_refusal()
        if refusal:
            return _compatibility_error(refusal)
        try:
            with _client(self.timeout, self.client) as http:
                response = http.post(f"{self.url}/route", json=body)
        except Exception:  # noqa: BLE001 - transport failure is a tool result
            return _unreachable()
        if response.status_code != 200:
            return _failure(response)
        payload = _json(response)
        if payload is None:
            return _invalid()
        plan = compact_decision(payload)
        self.last_route = plan
        return plan

    def current_mode(self) -> str:
        """The mode UHB serves right now; empty when it cannot be read.

        Read once: a mode is a property of the UHB *process*, so it cannot change
        under a live toolset without a restart - and a restart rebuilds this
        object anyway.
        """
        if self._mode:
            return self._mode
        try:
            payload = self.status()
        except Exception:  # noqa: BLE001 - a missing mode is not a broken turn
            return ""
        if isinstance(payload, dict) and payload.get("connected") and not payload.get("error"):
            self._mode = str(payload.get("mode") or "")
        return self._mode

    def explain_missing(self, name: str) -> Optional[dict]:
        """Why a tool UH does not offer is missing: the mode, or something else.

        Returns a typed refusal when the mode is the cause — the payload the
        browser turns into « Autoriser pour cette conversation » — and ``None``
        when it is not (an unknown name, or a tool withheld by the
        ``UH_UHB_EXECUTE`` switch, which `agent._execute` words differently).

        No approval is asked here, and none can be: this answers a call that was
        never offered, so there is nothing to authorise. Asking the operator
        whether a forbidden tool may run would be a question with one honest
        answer.
        """
        entry = self.blocked.get(name)
        if entry is None:
            return None
        mode = self.current_mode()
        declared = list(entry.get("available_in") or [])
        where = f" (déclaré dans : {', '.join(declared)})" if declared else ""
        return {
            "error": (
                f"`{name}` est publié par UHB, mais le mode « {mode or 'courant'} » "
                f"ne l'autorise pas{where}. Le changement de mode redémarre UHB : "
                "utilise la carte « Autoriser pour cette conversation »."
            ),
            "type": "forbidden",
            "tool": name,
            "reason": "mode_forbidden",
            "mode": mode,
            "available_in": declared,
        }

    def describe_tools(self, name: str = "", mode: str = "") -> dict:
        """What UHB can do, and whether this mode allows it. Never executes anything.

        The catalogue is UHB's: this method asks for it and passes it through
        untouched. A copy in `uh/` would be a second source of truth, and the two
        would drift the first time a schema changed.
        """
        path = f"/tools/{name.strip()}" if name.strip() else "/tools"
        wanted = mode.strip()
        if wanted:
            path = f"{path}?mode={wanted}"
        return self._get(path)


__all__ = [
    "Uhbtoolset",
    "approver_for",
    "approval_scope",
    "is_gated",
    "APPROVAL_SCOPE",
    "DESKTOP_PREFIX",
    "resolve_url",
    "probe",
    "summarize",
    "compact_mode",
    "compact_decision",
    "TOOLS",
    "DEFAULT_URL",
    "ENV_URL",
    "TIMEOUT",
    "CALL_TIMEOUT",
    "EXECUTE_MARGIN",
    "EXECUTE_DEFAULT_TIMEOUT",
    "EXECUTE_MAX_TIMEOUT",
    "EXECUTE_MIN_TIMEOUT",
]
