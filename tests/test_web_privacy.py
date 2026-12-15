"""Le bandeau de confidentialité : deux états, lus sur les vraies réponses API.

Aucune promesse n'est affichée sans les deux réponses `/api/providers` et
`/api/router/settings`. Un état local pur montre la phrase et la liste des
fournisseurs locaux actifs ; la moindre possibilité de sortie distante (fournisseur
configuré/actif, bascule autorisée) montre l'avertissement qui nomme la cause.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from _static_source import script_text

NODE = shutil.which("node")

LOCAL_ROWS = [
    {
        "name": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "local": True,
        "keys": 0,
        "in_chain": True,
        "verified": "custom",
        "custom": True,
    },
    {
        "name": "qwen-local",
        "base_url": "http://127.0.0.1:8000",
        "local": True,
        "keys": 1,
        "in_chain": True,
        "verified": "custom",
        "custom": True,
    },
    {
        "name": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "local": False,
        "keys": 0,
        "in_chain": False,
        "verified": "partial",
        "custom": False,
    },
]

REMOTE_ROWS = [
    *LOCAL_ROWS,
    {
        "name": "deepseek",
        "base_url": "https://api.deepseek.com",
        "local": False,
        "keys": 1,
        "in_chain": True,
        "verified": "partial",
        "custom": False,
    },
]

KEYS = {
    "cloudflare": {"configured": False, "source": "none", "account_id": "", "key_hints": []},
    "deepseek": {"configured": False, "key_hints": []},
    "omniroute": {"detected": False, "base_url": "", "has_key": False, "config_path": ""},
}


def notice_block() -> str:
    source = script_text()
    start = source.index("// BEGIN privacyNotice")
    end = source.index("// END privacyNotice") + len("// END privacyNotice")
    block = source[start:end]
    assert "function privacyNotice" in block, "le bloc délimité ne contient pas privacyNotice"
    return block


def notice(providers_payload: dict | None, settings_payload: dict | None) -> dict | None:
    harness = (
        notice_block()
        + "\nconst [providers, settings] = JSON.parse(process.argv[1]);\n"
        + "console.log(JSON.stringify(privacyNotice(providers, settings)));\n"
    )
    assert NODE is not None
    result = subprocess.run(
        [NODE, "-e", harness, json.dumps([providers_payload, settings_payload])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def providers(rows: list[dict], keys: dict | None = None) -> dict:
    return {"providers": rows, "key_entry_allowed": True, "keys": keys or KEYS}


def settings(**overrides) -> dict:
    base = {
        "allow_remote": False,
        "allow_remote_fallback": False,
        "consent": False,
        "consent_date": "",
        "strategy": "priority",
        "extra_providers": "",
        "warning": "",
    }
    base.update(overrides)
    return base


@pytest.mark.skipif(NODE is None, reason="node n'est pas installé")
def test_local_only_state_promises_privacy_with_the_local_proof() -> None:
    result = notice(providers(LOCAL_ROWS), settings())
    assert result["remote"] is False
    assert (
        "100 % local, 100 % privé — vos données ne quittent jamais votre machine" in result["text"]
    )
    assert "ollama" in result["text"] and "qwen-local" in result["text"]
    assert "ce tour peut sortir de la machine" not in result["text"].lower()


@pytest.mark.skipif(NODE is None, reason="node n'est pas installé")
def test_a_configured_remote_provider_forbids_the_local_promise() -> None:
    result = notice(providers(REMOTE_ROWS), settings())
    assert result["remote"] is True
    assert "ce tour peut sortir de la machine" in result["text"].lower()
    assert "deepseek" in result["text"]
    assert "100 % local" not in result["text"]


@pytest.mark.skipif(NODE is None, reason="node n'est pas installé")
def test_a_remote_gateway_in_the_keys_panel_is_named_too() -> None:
    keys = {
        **KEYS,
        "omniroute": {
            "detected": True,
            "base_url": "http://127.0.0.1:20128",
            "has_key": True,
            "config_path": "x",
        },
    }
    result = notice(providers(LOCAL_ROWS, keys), settings())
    assert result["remote"] is True
    assert "omniroute" in result["text"].lower()
    assert "100 % local" not in result["text"]


@pytest.mark.skipif(NODE is None, reason="node n'est pas installé")
def test_the_cloud_fallback_switch_alone_forbids_the_local_promise() -> None:
    for field in ("allow_remote_fallback", "allow_remote"):
        result = notice(providers(LOCAL_ROWS), settings(**{field: True}))
        assert result["remote"] is True, field
        assert "ce tour peut sortir de la machine" in result["text"].lower(), field
        assert "100 % local" not in result["text"], field


@pytest.mark.skipif(NODE is None, reason="node n'est pas installé")
def test_incomplete_state_never_claims_local_only() -> None:
    assert notice(None, settings()) is None
    assert notice(providers(LOCAL_ROWS), None) is None
