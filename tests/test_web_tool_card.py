"""La carte d'outil : un échec n'est pas « ✓ terminé », et le code reste du code.

Mesure du 01/12 (capture C3) : trois cartes « ✓ terminé » dont **deux** appels
`execute_code` qui ont rendu `{"ok": false, "exit_code": 1, "stderr": "Traceback…"}`
(base : messages #872 et #874 de la session 2037-dc37), et le code affiché sur une
seule ligne avec des `\\n` littéraux parce que la carte rendait `JSON.stringify`.

Les fonctions testées sont pures ; `tests/e2e/test_tool_card_result.py` vérifie le
câblage par le vrai point d'entrée (l'historique rendu par `renderHistory`).
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from _static_source import script_text

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node n'est pas installé")

FAILED_RUN = json.dumps(
    {
        "ok": False,
        "exit_code": 1,
        "stdout": "",
        "stderr": 'Traceback (most recent call last):\n  File "x.py", line 3\nValueError: boom',
        "timed_out": False,
        "duration_s": 1.25,
        "images": [],
    }
)
OK_RUN = json.dumps(
    {
        "ok": True,
        "exit_code": 0,
        "stdout": "render 3.82s",
        "stderr": "",
        "duration_s": 4.83,
        "images": [{"relative": "dog_v3.png", "mime": "image/png", "bytes": 47982}],
    }
)


def view_block() -> str:
    source = script_text()
    start = source.index("// BEGIN toolResultView")
    end = source.index("// END toolResultView") + len("// END toolResultView")
    block = source[start:end]
    assert "function toolResultView" in block
    assert "function toolArgsText" in block
    assert "function classifyToolResult" in block
    return block


def views(cases: list[dict]) -> list[dict]:
    harness = (
        "const TOOL_STATE_TEXT = { loading: 'en cours…', success: '✓ terminé', "
        "failed: '✕ échoué', refused: '✕ refusé', error: '⚠ erreur' };\n"
        + view_block()
        + "\nconst cases = JSON.parse(process.argv[1]);\n"
        + "console.log(JSON.stringify(cases.map((c) => toolResultView(c.content, c.args))));\n"
    )
    assert NODE is not None
    result = subprocess.run(
        [NODE, "-e", harness, json.dumps(cases)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@needs_node
def test_a_failed_execution_is_not_reported_as_terminated() -> None:
    (failed,) = views(
        [
            {
                "name": "execute_code",
                "content": FAILED_RUN,
                "args": {"code": "import numpy as np\nplt.savefig('dog.png')"},
            }
        ]
    )
    assert failed["state"] == "failed", failed
    assert "échoué" in failed["label"], failed["label"]
    assert "exit 1" in failed["label"], failed["label"]
    assert "aucun fichier produit" in failed["label"], failed["label"]
    assert "ValueError: boom" in failed["body"], failed["body"]


@needs_node
def test_the_code_is_shown_with_real_line_breaks() -> None:
    (failed,) = views(
        [
            {
                "name": "execute_code",
                "content": FAILED_RUN,
                "args": {"code": "import numpy as np\nplt.savefig('dog.png')"},
            }
        ]
    )
    assert "import numpy as np\nplt.savefig" in failed["body"], repr(failed["body"])
    assert "\\n" not in failed["body"], "les sauts de ligne sont restés échappés"


@needs_node
def test_the_code_stored_as_a_json_string_is_decoded_too() -> None:
    (failed,) = views(
        [
            {
                "name": "execute_code",
                "content": FAILED_RUN,
                "args": json.dumps({"code": "a = 1\nb = 2\n"}),
            }
        ]
    )
    assert "a = 1\nb = 2" in failed["body"], repr(failed["body"])


@needs_node
def test_a_successful_run_names_the_file_it_produced() -> None:
    (ok,) = views(
        [
            {
                "name": "execute_code",
                "content": OK_RUN,
                "args": {"code": "plt.savefig('dog_v3.png')"},
            }
        ]
    )
    assert ok["state"] == "success", ok
    assert "exit 0" in ok["label"], ok["label"]
    assert "dog_v3.png" in ok["label"], ok["label"]
    assert "render 3.82s" in ok["body"], ok["body"]


@needs_node
def test_other_tools_keep_their_json_and_their_states() -> None:
    refused, error = views(
        [
            {
                "name": "read_file",
                "content": '{"error": "tool read_file is not available in this mode"}',
                "args": {"path": "x"},
            },
            {"name": "read_file", "content": '{"error": "not found: x"}', "args": {"path": "x"}},
        ]
    )
    assert refused["state"] == "refused", refused
    assert error["state"] == "error", error
    assert refused["label"] is None
    assert '"path": "x"' in error["body"], error["body"]


def test_the_card_uses_the_view() -> None:
    source = script_text()
    assert "toolResultView(content, card._args)" in source, "fillToolCard n'utilise pas la vue"
    assert "toolArgsText(args)" in source, "toolCard n'affiche pas les arguments décodés"


@pytest.mark.skipif(NODE is None, reason="node n'est pas installé")
def test_node_is_available_for_the_other_cases() -> None:
    assert NODE is not None
