"""HTTP front-end for :mod:`uh.providers_admin` (Jalons 7a and 7b.1).

This module holds no rule of its own: it parses a body, checks the loopback
bind, and translates :class:`~uh.providers_admin.AdminError` into a status code.
Everything that decides *what is allowed* lives in ``providers_admin``, so the
console, the CLI and the web panel cannot drift apart.

Invariant, enforced by tests: **no route ever returns a full key**. The
API-key panel receives a masked hint (3 leading + 4 trailing characters) for a
stored key, nothing at all for an environment-provided one. Deletion takes an
index in the body, never a value in the URL.
"""

from __future__ import annotations

from typing import Annotated, Any, Callable

from fastapi import Body, Depends, FastAPI, HTTPException

from .. import config as uh_config
from ..keys import KeysBusy
from ..providers_admin import (
    AdminError,
    add_key_to,
    clone_provider,
    create_custom,
    import_from_omnirouter,
    is_loopback_bind,
    keys_panel,
    presets_panel,
    provider_rows,
    remove_key_index,
    save_cloudflare,
    save_deepseek_key,
    settings,
    test_connection,
    update_settings,
)

_STATUS = {"invalid": 400, "unknown": 404, "forbidden": 403}

__all__ = ["register_provider_routes", "is_loopback_bind"]


def register_provider_routes(app: FastAPI, dependency: Callable[..., Any]) -> None:
    """Attach the provider routes. ``dependency`` is the token check of the app."""

    def bound_host() -> str:
        return str(getattr(app.state.settings, "host", ""))

    def require_loopback(what: str = "key entry") -> None:
        if not is_loopback_bind(bound_host()):
            raise HTTPException(
                status_code=403,
                detail=f"{what} is only allowed when uh web listens on loopback",
            )

    def translate(exc: AdminError) -> HTTPException:
        return HTTPException(status_code=_STATUS.get(exc.kind, 400), detail=str(exc))

    @app.get("/api/providers", dependencies=[Depends(dependency)])
    def list_providers() -> dict:
        return {
            "providers": provider_rows(),
            "key_entry_allowed": is_loopback_bind(bound_host()),
            "keys": keys_panel(),
        }

    @app.get("/api/providers/presets", dependencies=[Depends(dependency)])
    def list_presets() -> dict:
        """Form defaults for the popular providers (nothing is stored here)."""
        return presets_panel()

    @app.post("/api/providers/cloudflare/config", dependencies=[Depends(dependency)])
    def save_cloudflare_config(payload: Annotated[dict, Body()]) -> dict:
        require_loopback()
        body = payload or {}
        token = body.get("token")
        if not token:
            # No credential submitted: nothing to store. An empty answer, not a
            # 400 - the panel submits this form on every save, including one the
            # user never filled in, and a 400 there read as "Cloudflare is broken".
            return {}
        try:
            stored = save_cloudflare(str(body.get("account_id") or ""), token)
        except AdminError as exc:
            raise translate(exc) from exc
        return {"stored": True, **stored}

    @app.post("/api/providers/deepseek/key", dependencies=[Depends(dependency)])
    def add_deepseek_key(payload: Annotated[dict, Body()]) -> dict:
        require_loopback()
        try:
            stored = save_deepseek_key((payload or {}).get("key"))
        except AdminError as exc:
            raise translate(exc) from exc
        return {"stored": True, **stored}

    @app.post("/api/providers/omniroute/import", dependencies=[Depends(dependency)])
    def import_omnirouter_config() -> dict:
        require_loopback()
        try:
            return import_from_omnirouter()
        except AdminError as exc:
            raise translate(exc) from exc

    @app.post("/api/providers/{name}/keys", dependencies=[Depends(dependency)])
    def add_provider_key(name: str, payload: Annotated[dict, Body()]) -> dict:
        require_loopback()
        try:
            count = add_key_to(name, (payload or {}).get("key"))
        except AdminError as exc:
            raise translate(exc) from exc
        return {"stored": True, "keys": count}

    @app.delete("/api/providers/{name}/keys", dependencies=[Depends(dependency)])
    def delete_provider_key(name: str, payload: Annotated[dict, Body()]) -> dict:
        require_loopback()
        index = (payload or {}).get("index")
        if not isinstance(index, int):
            raise HTTPException(status_code=400, detail="index must be a positive integer")
        try:
            count = remove_key_index(name, index)
        except AdminError as exc:
            raise translate(exc) from exc
        except KeysBusy as exc:
            # Le fichier de cles est occupe par un autre processus : message
            # clair, jamais un 500 ni une trace.
            raise HTTPException(status_code=503, detail=str(exc)) from None
        return {"deleted": True, "keys": count}

    @app.post("/api/providers/custom", dependencies=[Depends(dependency)])
    def create_custom_provider(payload: Annotated[dict, Body()]) -> dict:
        require_loopback()
        body = payload or {}
        try:
            created = create_custom(
                str(body.get("name") or ""),
                str(body.get("base_url") or ""),
                str(body.get("model") or ""),
                str(body.get("key") or ""),
            )
        except AdminError as exc:
            raise translate(exc) from exc
        return {"created": True, **created}

    @app.post("/api/providers/{name}/clone", dependencies=[Depends(dependency)])
    def clone_provider_route(name: str, payload: Annotated[dict, Body()]) -> dict:
        """Duplicate a gateway under a new name; the key is copied, never shown."""
        require_loopback()
        body = payload or {}
        try:
            cloned = clone_provider(name, str(body.get("name") or ""))
        except AdminError as exc:
            raise translate(exc) from exc
        return {"cloned": True, **cloned}

    @app.post("/api/providers/{name}/test", dependencies=[Depends(dependency)])
    def test_provider(name: str) -> dict:
        try:
            return test_connection(name, transport=getattr(app.state, "probe_transport", None))
        except AdminError as exc:
            raise translate(exc) from exc

    @app.get("/api/router/settings", dependencies=[Depends(dependency)])
    def read_settings() -> dict:
        return settings()

    @app.put("/api/router/settings", dependencies=[Depends(dependency)])
    def write_settings(payload: Annotated[dict, Body()]) -> dict:
        # Enabling remote providers is a privacy decision: same loopback rule as
        # key entry, no exception.
        require_loopback("changing privacy settings")
        body = payload or {}
        try:
            updated = update_settings(
                allow_remote=bool(body.get("allow_remote")),
                consent=bool(body.get("consent")),
                strategy=str(body.get("strategy") or ""),
                # Absent = ne touche pas : un ancien client qui envoie seulement
                # allow_remote ne doit pas remettre la bascule cloud à False.
                allow_remote_fallback=(
                    None
                    if body.get("allow_remote_fallback") is None
                    else bool(body.get("allow_remote_fallback"))
                ),
            )
        except AdminError as exc:
            raise translate(exc) from exc
        # Le serveur garde un instantané de la config au démarrage : sans ce
        # rechargement, l'accord enregistré ne s'applique qu'au prochain lancement.
        app.state.cfg = uh_config.load()
        return updated
