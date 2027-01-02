"""GO98/GO103 : le diagnostic setup/doctor refuse une politique d'approbation absente ou < 2.

Avant le premier outil, le même verdict que le gate de mint (uh/toolsets/uhb.py) :
un UHB d'apparence compatible (version lisible) mais dont la politique publiée ne
couvre pas celle que UH exige est refusé, fail-closed, avec la cause nommée.
GO103-B étend l'exigence aux candidats LOCAUX : serveur (GET /status), checkout
(uhb/core/contract.py) et interpréteur/paquet installé (sonde subprocess).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from uh import setup


class _Response:
    status_code = 200

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


def _serve(monkeypatch, payload: dict[str, Any]) -> None:
    monkeypatch.setattr(setup, "_http_get_status", lambda target: _Response(payload))


# --- serveur déjà lancé (GO98) --------------------------------------------- #
def test_a_policy_two_server_is_compatible(monkeypatch) -> None:
    _serve(monkeypatch, {"version": "0.4.1", "approval_policy": 2})

    verdict = setup._server_verdict("http://127.0.0.1:8101")

    assert verdict.compatible is True
    assert verdict.state == "compatible"
    assert "0.4.1" in verdict.detail


def test_a_policy_one_server_is_refused(monkeypatch) -> None:
    _serve(monkeypatch, {"version": "0.4.0", "approval_policy": 1})

    verdict = setup._server_verdict("http://127.0.0.1:8101")

    assert verdict.compatible is False
    assert verdict.state == "incompatible"
    assert "politique" in verdict.detail
    assert "2" in verdict.detail


def test_a_server_without_any_policy_is_refused(monkeypatch) -> None:
    _serve(monkeypatch, {"version": "0.4.1"})

    verdict = setup._server_verdict("http://127.0.0.1:8101")

    assert verdict.compatible is False
    assert verdict.state == "incompatible"
    assert "politique" in verdict.detail


# --- parseur strict (GO103-B) ---------------------------------------------- #
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("APPROVAL_POLICY = 2\n", 2),
        ("APPROVAL_POLICY = 1\n", 1),
        ("APPROVAL_POLICY = 2  # commentaire\n", 2),
        ("APPROVAL_POLICY = True\n", None),
        ("APPROVAL_POLICY = False\n", None),
        ('APPROVAL_POLICY = "2"\n', None),
        ("APPROVAL_POLICY = 2.0\n", None),
        ("APPROVAL_POLICY: int = 2\n", None),
        ("# pas de politique\n", None),
        ("", None),
        # GO105-B — valeur EFFECTIVE (dernière affectation), rejets fail-closed :
        ("APPROVAL_POLICY = 2\nAPPROVAL_POLICY = 1\n", None),  # réassignation 2 -> 1
        ("APPROVAL_POLICY = 1\nAPPROVAL_POLICY = 2\n", None),  # 1 -> 2 : ambiguë aussi
        ("APPROVAL_POLICY = 2\nAPPROVAL_POLICY = 2\n", None),  # deux fois 2 : ambiguë
        ("APPROVAL_POLICY = 2; APPROVAL_POLICY = 1\n", None),
        ("APPROVAL_POLICY = 2 + 0\n", None),  # expression dynamique
        ("APPROVAL_POLICY = VALUE\n", None),  # nom, pas une constante
        ("APPROVAL_POLICY = -2\n", None),  # expression unaire
        ("if True:\n    APPROVAL_POLICY = 2\n", None),  # conditionnelle
        ("try:\n    APPROVAL_POLICY = 2\nexcept Exception:\n    pass\n", None),
        ("def f():\n    APPROVAL_POLICY = 2\n", None),
        ("APPROVAL_POLICY += 1\n", None),
        ("APPROVAL_POLICY = (", None),  # source invalide
    ],
)
def test_parse_approval_policy_source_is_strict(source: str, expected: int | None) -> None:
    assert setup.parse_approval_policy_source(source) == expected


# --- candidat checkout (GO103-B) ------------------------------------------- #
def _make_checkout(root: Path, version: str, policy_expr: str | None) -> Path:
    co = root / "checkout_uhb"
    (co / "uhb" / "core").mkdir(parents=True)
    (co / "uhb" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    if policy_expr is not None:
        (co / "uhb" / "core" / "contract.py").write_text(
            f"# synthetic\n{policy_expr}\n", encoding="utf-8"
        )
    return co


@pytest.mark.parametrize(
    ("version", "policy_expr", "compatible"),
    [
        ("0.4.0", "APPROVAL_POLICY = 1", False),  # la wheel 0.4.0 de PyPI
        ("0.4.1", "APPROVAL_POLICY = 2", True),
        ("0.4.1", None, False),  # contract.py absent
        ("0.4.1", "# aucune politique", False),
        ("0.4.1", "APPROVAL_POLICY = True", False),
        ("0.4.1", 'APPROVAL_POLICY = "2"', False),
        ("0.4.1", "APPROVAL_POLICY = 2.0", False),
        ("0.4.1", "APPROVAL_POLICY = 2\nAPPROVAL_POLICY = 1", False),  # GO105-B réassignation
    ],
)
def test_a_checkout_candidate_is_judged_on_its_approval_policy(
    tmp_path: Path, version: str, policy_expr: str | None, compatible: bool
) -> None:
    checkout = _make_checkout(tmp_path, version, policy_expr)
    status = setup.probe_checkout_uhb(checkout)
    assert status.present is True
    verdict = setup._local_launch_verdict(None, checkout, False)

    assert verdict.source == "checkout"
    assert verdict.compatible is compatible
    if not compatible:
        assert "politique" in verdict.detail and "2" in verdict.detail


def test_setup_verdict_refuses_a_checkout_with_policy_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    checkout = _make_checkout(tmp_path, "0.4.0", "APPROVAL_POLICY = 1")
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: checkout)

    verdict = setup.setup_verdict(probe_server=False)

    assert verdict.compatible is False
    assert verdict.source == "checkout"
    assert "politique" in verdict.detail


def test_setup_verdict_accepts_a_checkout_with_policy_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    checkout = _make_checkout(tmp_path, "0.4.1", "APPROVAL_POLICY = 2")
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: checkout)

    verdict = setup.setup_verdict(probe_server=False)

    assert verdict.compatible is True
    assert verdict.source == "checkout"


# --- candidat interpréteur / paquet installé (GO103-B) -------------------- #
def _install_fake_package(root: Path, version: str, policy_expr: str | None) -> Path:
    site = root / "site"
    (site / "uhb" / "core").mkdir(parents=True)
    (site / "uhb" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (site / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    if policy_expr is not None:
        (site / "uhb" / "core" / "contract.py").write_text(
            f"# synthetic\n{policy_expr}\n", encoding="utf-8"
        )
    return site


@pytest.mark.parametrize(
    ("version", "policy_expr", "compatible"),
    [
        ("0.4.0", "APPROVAL_POLICY = 1", False),
        ("0.4.1", "APPROVAL_POLICY = 2", True),
        ("0.4.1", None, False),
        ("0.4.1", "APPROVAL_POLICY = True", False),
        ("0.4.1", 'APPROVAL_POLICY = "2"', False),
    ],
)
def test_an_installed_candidate_is_judged_on_its_approval_policy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    version: str,
    policy_expr: str | None,
    compatible: bool,
) -> None:
    site = _install_fake_package(tmp_path, version, policy_expr)
    monkeypatch.setenv("PYTHONPATH", str(site))
    monkeypatch.setenv("UH_HOME", str(tmp_path / "uh_home"))
    (tmp_path / "uh_home" / "spawn").mkdir(parents=True)

    status = setup.probe_installed_uhb(sys.executable)
    assert status.present is True
    assert status.version == version
    verdict = setup._local_launch_verdict(sys.executable, None, False)

    assert verdict.source == "interpreter"
    assert verdict.compatible is compatible
    if not compatible:
        assert "politique" in verdict.detail and "2" in verdict.detail


def test_setup_verdict_refuses_an_installed_package_with_policy_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        setup, "probe_checkout_uhb", lambda checkout=None: setup.UhbStatus(present=False)
    )
    monkeypatch.setattr(
        setup,
        "probe_installed_uhb",
        lambda python=None: setup.UhbStatus(
            present=True, version="0.4.0", source="interpreter", approval_policy=1
        ),
    )

    verdict = setup.setup_verdict(probe_server=False)

    assert verdict.compatible is False
    assert verdict.source == "interpreter"
    assert "politique" in verdict.detail


def test_assess_refuses_a_status_without_any_policy() -> None:
    status = setup.UhbStatus(present=True, version="0.4.1", source="checkout")
    assert status.approval_policy is None, "aucune valeur par défaut permissive"
    compatible, detail = setup.assess(status)
    assert compatible is False
    assert "politique" in detail
