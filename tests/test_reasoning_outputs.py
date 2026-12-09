"""V2 — chaque sortie qui lit des messages, et ce qu'elle révèle du raisonnement.

Inventaire des lectures du store (`grep -rn "get_messages(" uh/`) et de ce que
chacune fait du champ `reasoning_content` :

===========================  ==============================================  ==========
sortie                        fichier:ligne                                    reasoning
===========================  ==============================================  ==========
API messages                 uh/web/app.py:1186 (route 1160)                 retiré
`uh sessions show`           uh/cli.py:2345 (impression 2361)                 jamais lu
`uh sessions search`         uh/cli.py:2376 + uh/store.py:486 (`search`)      jamais indexé
fork d'une session           uh/cli.py:1330                                   conservé (voulu)
aperçu de liens              uh/web/app.py:826, 2329                          interne, non rendu
résumé de maintenance        uh/web/app.py:1317                               comptages seuls
sauvegarde (`backup.export`) uh/backup.py:120 (archive du fichier SQLite)      conservé (voulu)
`/router/serve`              uh/router/serve.py:144                            ne lit pas le store
===========================  ==============================================  ==========

Les deux « conservé (voulu) » ne sont pas des fuites : sans le raisonnement, une
session forkée ou restaurée repartirait en 400 au tour suivant. Un test positif
les couvre donc aussi, pour que personne ne les « nettoie » par erreur.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from uh.store import Store

REASONING = "réflexion privée : appeler get_date puis répondre"


def _seed(db: Path) -> str:
    with Store(db) as store:
        session_id = store.create_session(title="raisonnement")
        store.append_message(session_id, {"role": "user", "content": "quelle date ?"})
        store.append_message(
            session_id,
            {"role": "assistant", "content": "voilà la réponse", "reasoning_content": REASONING},
        )
    return session_id


def test_the_search_never_indexes_the_reasoning(tmp_path) -> None:
    """La recherche porte sur `content` : le raisonnement n'est pas une réponse."""
    db = tmp_path / "uh.db"
    _seed(db)
    with Store(db) as store:
        assert store.search("réflexion privée") == [], "le raisonnement est cherchable"
        hits = store.search("voilà")
    assert hits, "le contenu visible doit rester cherchable"


def test_the_cli_session_view_never_prints_the_reasoning(tmp_path, capsys, monkeypatch) -> None:
    """`uh sessions show` imprime `content`, rien d'autre."""
    db = tmp_path / "uh.db"
    session_id = _seed(db)
    monkeypatch.setenv("UH_HOME", str(tmp_path))

    from uh import cli

    args = argparse.Namespace(
        session_id=session_id, all=True, home=str(tmp_path), config=None, json=False
    )
    cli.cmd_sessions_show(args)

    printed = capsys.readouterr().out
    assert "voilà la réponse" in printed, "le contenu visible doit être affiché"
    assert "réflexion privée" not in printed, "le raisonnement ne doit pas s'afficher"


def test_a_fork_keeps_the_reasoning_so_the_next_turn_is_not_refused(tmp_path) -> None:
    """Positif volontaire : sans le raisonnement, un fork rejouerait le 400."""
    db = tmp_path / "uh.db"
    session_id = _seed(db)
    with Store(db) as store:
        fork_id = store.create_session(title="fork")
        for message in store.get_messages(session_id):
            store.append_message(fork_id, message)
        copied = [m for m in store.get_messages(fork_id) if m.get("role") == "assistant"]

    assert copied and copied[0].get("reasoning_content") == REASONING
    assert copied[0].get("content") == "voilà la réponse"
