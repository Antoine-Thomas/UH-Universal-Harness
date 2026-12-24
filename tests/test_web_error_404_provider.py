"""Un 404 de fournisseur n'est pas un 404 de route UH.

« OmniRouter HTTP 404: [openai/gpt-5.6-terra] [404]: not found » arrive dans la frame
SSE ``error`` d'un tour : c'est un modèle ou une route inconnus chez le fournisseur.
Il passait par la table générique (``HTTP_TEXTS[404]``, « Cet élément n'existe plus ou
le serveur UH est une ancienne version »), qui envoie vérifier UH au lieu du modèle
configuré. La table fournisseur porte désormais son propre 404 ; une route UH qui
répond 404 garde le sien.

Les contrôles statiques tournent toujours. Le contrôle comportemental pilote les
vraies fonctions dans node quand il est installé (ignoré sinon, comme pour le 401).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from _static_source import script_text

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "uh" / "web" / "static" / "app.js"

KEEP = pytest.mark.skipif(not APP.is_file(), reason="web assets absent")

PROVIDER_404 = (
    "Le fournisseur ne reconnaît pas ce modèle ou cette route. "
    "Vérifiez le modèle configuré côté fournisseur."
)
UH_404 = "Cet élément n'existe plus ou le serveur UH est une ancienne version. Rechargez la page."

BLOCK_START = "const HTTP_TEXTS = {"
BLOCK_END = "function errorButton("


def _block() -> str:
    script = script_text()
    assert BLOCK_START in script and BLOCK_END in script, "the error helpers moved"
    return script[script.index(BLOCK_START) : script.index(BLOCK_END)]


@KEEP
def test_the_provider_table_names_the_provider_404_sentence() -> None:
    block = _block()
    table = block[block.index("const HTTP_TEXTS_PROVIDER") : block.index("function httpErrorText")]

    assert "404:" in table, "the provider table must cover the code the gateway returns"
    assert PROVIDER_404 in table


@KEEP
def test_the_uh_404_sentence_is_kept_for_uh_routes() -> None:
    script = script_text()
    literal = script[
        script.index("const HTTP_TEXTS = {") : script.index("const HTTP_TEXTS_PROVIDER")
    ]

    assert f'404: "{UH_404}"' in literal, "a 404 from UH still means the UH route"


@KEEP
def test_provider_404_sentence_is_not_the_uh_one() -> None:
    block = _block()
    table = block[block.index("const HTTP_TEXTS_PROVIDER") : block.index("function httpErrorText")]

    assert "serveur UH" not in table
    assert "Rechargez" not in table, "a reload cannot repair a model name on the provider"


@KEEP
def test_provider_404_is_reached_through_the_provider_origin_when_the_helpers_run(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the static checks above still hold")

    harness = tmp_path / "humanize404.js"
    harness.write_text(
        _block()
        + """
const cases = [
  ["provider", "OmniRouter HTTP 404: [openai/gpt-5.6-terra] [404]: not found (reset after 2m)"],
  ["ui", "HTTP 404"],
  ["ui", "OmniRouter HTTP 404: [openai/gpt-5.6-terra] [404]: not found"],
];
process.stdout.write(
  JSON.stringify(cases.map(([origin, raw]) => ({ origin, raw, ...humanizeError(raw, origin) })))
);
""",
        encoding="utf-8",
    )
    done = subprocess.run(  # noqa: S603 - a path resolved above, no shell
        [node, str(harness)],
        capture_output=True,
        check=True,
        encoding="utf-8",
        text=True,
        timeout=60,
    )
    rows = {(row["origin"], row["raw"]): row for row in json.loads(done.stdout)}

    provider = rows[
        (
            "provider",
            "OmniRouter HTTP 404: [openai/gpt-5.6-terra] [404]: not found (reset after 2m)",
        )
    ]
    assert provider["text"] == PROVIDER_404
    # Un rechargement rejouerait la même requête : pas de bouton qui ne répare rien.
    assert provider["actions"] == []

    local = rows[("ui", "HTTP 404")]
    assert local["text"] == UH_404
    assert local["actions"] == ["reload"]

    # Même message, origine « ui » : c'est UH qui répond 404, la phrase UH s'applique.
    ui_gateway = rows[("ui", "OmniRouter HTTP 404: [openai/gpt-5.6-terra] [404]: not found")]
    assert ui_gateway["text"] == UH_404
