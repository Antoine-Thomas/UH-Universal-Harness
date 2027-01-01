"""P2-9 — le contrat UH <-> UHB est versionné, et une majeure différente se refuse.

Trois preuves, chacune par une entrée réelle :

* ``uh.contract.check`` sur les cinq formes qu'un UHB peut publier ;
* la route ``/api/uhb/status`` : contrat v2 -> état ``error`` et phrase nommée ;
* le toolset : contrat v2 -> l'appel est refusé **sans** qu'une requête POST parte.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from uh import contract as wire
from uh.toolsets.uhb import Uhbtoolset
from uh.web.app import create_app

TOKEN = "test-token-0123456789"
BASE = "http://127.0.0.1:8765"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

#: Borne du démarrage du faux serveur. Un démarrage normal prend quelques millisecondes ;
#: cinq secondes ne se dépassent pas sans qu'il y ait un vrai problème à nommer.
READY_TIMEOUT = 5.0


class FakeUHB:
    """Publie le contrat demandé et compte les POST reçus."""

    def __init__(self, contract: dict[str, Any] | None, approval_policy: int | None = 2) -> None:
        self.contract = contract
        self.approval_policy = approval_policy
        self.posts: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                payload: dict[str, Any] = {
                    "connected": True,
                    "version": "0.4.0",
                    "mode": "chat",
                    "harness": {"name": "fake"},
                    "providers": [],
                    "modes": ["chat", "dev"],
                    "execute": {},
                }
                if outer.contract is not None:
                    payload["contract"] = outer.contract
                if outer.approval_policy is not None:
                    payload["approval_policy"] = outer.approval_policy
                self._send(payload)

            def do_POST(self) -> None:
                # Le corps n'est pas sous test, mais il doit être consommé : répondre
                # puis fermer la connexion avec des octets non lus fait envoyer un RST
                # par Windows, et le client lit `WinError 10053` au lieu de la réponse.
                # Mesuré avant ce drain : 13 à 15 échecs sur 400 appels avec le corps
                # minuscule du test, 8 sur 15 dès que le corps dépasse le tampon.
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                outer.posts.append(self.path)
                self._send({"ok": True})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(
            target=lambda: self.httpd.serve_forever(poll_interval=0.01), daemon=True
        ).start()
        self._wait_until_answering()

    def _wait_until_answering(self) -> None:
        """Ne rend la main qu'une fois le serveur capable de répondre, ou échoue en le disant.

        `ThreadingHTTPServer` écoute dès sa construction, mais ne répond qu'une fois son
        fil `serve_forever` ordonnancé : un client qui se connecte avant attend dans la
        file du noyau, et son propre délai (10 s dans ces tests) commence à courir. Le
        toolset avale ce délai (`_get` rend « UHB muet », le contrat passe à « inconnu »),
        si bien que le test pouvait réussir en 10 s sans avoir lu le contrat — ou échouer
        si le POST subissait le même retard. L'attente est ici, bornée et nommée.

        Ce n'est pas la cause des échecs observés sur Windows (aucun ne dépassait 91 ms,
        mesuré sur 300 appels) : c'est la porte fermée au faux vert « contrat inconnu ».
        """
        deadline = time.monotonic() + READY_TIMEOUT
        last: Exception | None = None
        while time.monotonic() < deadline:
            connection = http.client.HTTPConnection(
                "127.0.0.1", self.httpd.server_address[1], timeout=0.5
            )
            try:
                connection.request("GET", "/status")
                connection.getresponse().read()
                return
            except (OSError, http.client.HTTPException) as error:
                last = error
                time.sleep(0.01)
            finally:
                connection.close()
        # Pas de `shutdown()` : sans boucle `serve_forever` en cours, il attendrait sans fin.
        self.httpd.server_close()
        raise RuntimeError(
            f"FakeUHB ne répond pas après {READY_TIMEOUT:g} s (dernière erreur : {last!r})"
        )

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# --- la fonction pure ------------------------------------------------------ #


def test_no_contract_is_unknown_not_incompatible() -> None:
    state, sentence = wire.check({"connected": True})

    assert state == wire.STATE_UNKNOWN
    assert "antérieur au contrat" in sentence


def test_the_same_major_is_compatible() -> None:
    state, sentence = wire.check({"contract": {"name": "uh-uhb", "version": 1}})

    assert state == wire.STATE_OK
    assert "v1" in sentence


def test_a_newer_minor_is_accepted() -> None:
    state, _ = wire.check({"contract": {"name": "uh-uhb", "version": 1, "minor": 3}})

    assert state == wire.STATE_OK


def test_a_newer_major_is_incompatible() -> None:
    state, sentence = wire.check({"contract": {"name": "uh-uhb", "version": 2}})

    assert state == wire.STATE_INCOMPATIBLE
    assert "majeure" in sentence
    assert "v2" in sentence and "v1" in sentence


def test_another_contract_is_incompatible() -> None:
    state, sentence = wire.check({"contract": {"name": "autre-produit", "version": 1}})

    assert state == wire.STATE_INCOMPATIBLE
    assert "autre-produit" in sentence


def test_a_string_version_is_read() -> None:
    assert wire.parse({"contract": {"version": "1.4"}}) == (1, 4)


# --- la route réelle ------------------------------------------------------- #


def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    return create_app(
        token=TOKEN,
        port=8765,
        workspace=tmp_path,
        provider_factory=lambda kind, model: object(),
        kind="stub",
        model="stub:1b",
    )


def status_of(app: Any) -> dict:
    async def go() -> dict:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
            response = await client.get("/api/uhb/status", headers=AUTH)
        assert response.status_code == 200, response.text
        return response.json()

    return asyncio.run(go())


def test_a_version_two_uhb_puts_the_badge_in_error(monkeypatch, tmp_path) -> None:
    uhb = FakeUHB({"name": "uh-uhb", "version": 2})
    monkeypatch.setenv("UH_UHB_URL", uhb.url)
    try:
        payload = status_of(make_app(tmp_path, monkeypatch))
    finally:
        uhb.close()

    assert payload["state"] == "error"
    assert payload["contract"] == wire.STATE_INCOMPATIBLE
    assert "majeure" in payload["sentence"]
    assert payload["reason"] == "contract_mismatch"


def test_a_version_one_uhb_is_ok_and_publishes_its_contract(monkeypatch, tmp_path) -> None:
    uhb = FakeUHB({"name": "uh-uhb", "version": 1})
    monkeypatch.setenv("UH_UHB_URL", uhb.url)
    try:
        payload = status_of(make_app(tmp_path, monkeypatch))
    finally:
        uhb.close()

    assert payload["state"] == "ok"
    assert payload["contract"] == wire.STATE_OK


def test_an_old_uhb_without_contract_stays_usable(monkeypatch, tmp_path) -> None:
    uhb = FakeUHB(None)
    monkeypatch.setenv("UH_UHB_URL", uhb.url)
    try:
        payload = status_of(make_app(tmp_path, monkeypatch))
    finally:
        uhb.close()

    assert payload["state"] == "ok", "un UHB qui marche ne doit pas être refusé"
    assert payload["contract"] == wire.STATE_UNKNOWN


def test_a_policy_one_uhb_puts_the_badge_in_error(monkeypatch, tmp_path) -> None:
    """GO98 : 0.4.0 publié sur PyPI annonce approval_policy 1 ; UH 1.12 exige 2."""
    uhb = FakeUHB({"name": "uh-uhb", "version": 1}, approval_policy=1)
    monkeypatch.setenv("UH_UHB_URL", uhb.url)
    try:
        payload = status_of(make_app(tmp_path, monkeypatch))
    finally:
        uhb.close()

    assert payload["state"] == "error"
    assert payload["reason"] == "approval_policy_missing"
    assert payload["approval_policy_required"] == wire.APPROVAL_POLICY
    assert payload["uh_contract"] == {"name": wire.WIRE_NAME, "version": wire.WIRE_VERSION}


def test_an_absent_policy_puts_the_badge_in_error(monkeypatch, tmp_path) -> None:
    uhb = FakeUHB({"name": "uh-uhb", "version": 1}, approval_policy=None)
    monkeypatch.setenv("UH_UHB_URL", uhb.url)
    try:
        payload = status_of(make_app(tmp_path, monkeypatch))
    finally:
        uhb.close()

    assert payload["state"] == "error"
    assert payload["reason"] == "approval_policy_missing"
    assert payload["approval_policy_required"] == wire.APPROVAL_POLICY


def test_a_policy_two_uhb_publishes_the_expected_contract(monkeypatch, tmp_path) -> None:
    uhb = FakeUHB({"name": "uh-uhb", "version": 1}, approval_policy=2)
    monkeypatch.setenv("UH_UHB_URL", uhb.url)
    try:
        payload = status_of(make_app(tmp_path, monkeypatch))
    finally:
        uhb.close()

    assert payload["state"] == "ok"
    assert payload["uh_contract"] == {"name": wire.WIRE_NAME, "version": wire.WIRE_VERSION}
    assert payload["approval_policy"] == 2
    assert payload["approval_policy_required"] == wire.APPROVAL_POLICY


# --- le toolset ------------------------------------------------------------ #


def test_the_toolset_refuses_to_call_a_version_two_uhb() -> None:
    uhb = FakeUHB({"name": "uh-uhb", "version": 2})
    try:
        tools = Uhbtoolset(uhb.url, timeout=10.0)
        tools.remote = {"read_file"}

        refusal = tools.call("read_file", {"path": "x"})
    finally:
        uhb.close()

    assert refusal["reason"] == "contract_mismatch"
    assert refusal["status"] == 409
    assert uhb.posts == [], "aucun appel ne doit partir vers un contrat incompatible"


def test_the_toolset_calls_a_version_one_uhb() -> None:
    uhb = FakeUHB({"name": "uh-uhb", "version": 1})
    try:
        tools = Uhbtoolset(uhb.url, timeout=10.0)
        tools.remote = {"read_file"}

        answer = tools.call("read_file", {"path": "x"})
    finally:
        uhb.close()

    assert uhb.posts == ["/tools/read_file"], "le contrat compatible laisse passer"
    assert answer.get("ok") is True
    # Lu, et compatible. Sans cette ligne, un `/status` qui expire passait pour
    # « contrat inconnu » : le test restait vert sans avoir prouvé la compatibilité.
    assert tools._contract_state is not None and tools._contract_state[0] == wire.STATE_OK, (
        f"contrat non lu par le toolset : {tools._contract_state!r}"
    )


# -- une version publiée mais illisible n'est pas « un vieux UHB » ------------- #


@pytest.mark.parametrize(
    "published",
    [
        "2",  # chaîne sans mineure : le contrat publie un entier
        "x.y",  # ni l'un ni l'autre
        1.5,  # un flottant n'est pas une majeure
        True,  # booléen : `isinstance(True, int)` est vrai en Python, pas ici
        None,  # publié explicitement, donc pas absent
    ],
)
def test_a_malformed_version_is_refused_not_presumed_compatible(published: Any) -> None:
    """Codex : « 2 » ou « x.y » tombait dans « présumé v1 ». C'est un refus nommé.

    Absence de bloc = UHB antérieur au contrat, on suppose v1 (un vieux UHB qui
    marche n'est pas une panne). Publication illisible = on ne sait pas ce que
    l'autre parle : on refuse, et la phrase cite la valeur telle qu'elle est arrivée.
    """
    state, sentence = wire.check({"contract": {"name": wire.WIRE_NAME, "version": published}})
    assert state == wire.STATE_INCOMPATIBLE, (published, state, sentence)
    assert "illisible" in sentence
    assert repr(published) in sentence, "la phrase doit citer la valeur publiée"
    assert wire.incompatible({"contract": {"name": wire.WIRE_NAME, "version": published}})


def test_a_block_without_any_version_stays_a_previous_uhb() -> None:
    """Un bloc de contrat sans version, c'est encore l'absence : présumé v1."""
    state, sentence = wire.check({"contract": {"name": wire.WIRE_NAME}})
    assert state == wire.STATE_UNKNOWN
    assert "présumée compatible" in sentence


def test_the_toolset_refuses_a_uhb_publishing_an_unreadable_version() -> None:
    """La preuve par l'entrée réelle : aucune requête POST ne part."""
    uhb = FakeUHB({"name": "uh-uhb", "version": "2"})
    try:
        tools = Uhbtoolset(uhb.url, timeout=2.0)
        tools.remote = {"read_file"}

        refusal = tools.call("read_file", {"path": "x"})

        assert refusal["reason"] == "contract_mismatch"
        assert refusal["status"] == 409
        assert "illisible" in refusal["error"]
        assert uhb.posts == [], "un contrat illisible doit refuser avant tout POST"
    finally:
        uhb.close()
