"""G25 — the push gate refuses to validate a tree it was not asked to push.

The gate runs ruff, mypy and the whole suite in ``ROOT``. Before this lot it never
read the references git hands a ``pre-push`` hook, so pushing branch B from a
folder where B was not ``HEAD`` validated another tree and printed green: a merge
commit with unresolved conflict markers reached CI that way (measured 01/12).

These tests fix the rule and its three transports (stdin, pre-commit's exported
reference, manual run), without a repository and without running any check.
"""

from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "push_gate.py"

HEAD = "1" * 40
OTHER = "2" * 40
REMOTE = "3" * 40
ZERO = "0" * 40


def load_gate() -> ModuleType:
    """Import the gate from its file, without going through ``scripts`` as a package."""
    spec = importlib.util.spec_from_file_location("push_gate_refs_under_test", GATE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["push_gate_refs_under_test"] = module
    spec.loader.exec_module(module)
    return module


gate = load_gate()


def ref(
    local_ref: str = "refs/heads/main",
    local_sha: str = HEAD,
    remote_ref: str = "refs/heads/main",
    remote_sha: str = REMOTE,
) -> "gate.PushRef":
    return gate.PushRef(local_ref, local_sha, remote_ref, remote_sha)


def test_refuses_when_local_sha_is_not_head() -> None:
    message = gate.check_refs([ref(local_sha=OTHER)], head=HEAD, dirty=False)

    assert message is not None
    assert "pousses un autre" in message


def test_accepts_when_local_sha_is_head() -> None:
    assert gate.check_refs([ref()], head=HEAD, dirty=False) is None


def test_a_deleted_branch_is_ignored() -> None:
    assert gate.check_refs([ref(local_sha=ZERO)], head=HEAD, dirty=False) is None
    assert gate.check_refs([ref(local_sha=ZERO), ref()], head=HEAD, dirty=False) is None


def test_every_ref_must_be_head() -> None:
    message = gate.check_refs(
        [ref(), ref("refs/heads/side", OTHER, "refs/heads/side")], head=HEAD, dirty=False
    )

    assert message is not None
    assert OTHER in message


def test_a_dirty_tree_is_refused() -> None:
    message = gate.check_refs([ref()], head=HEAD, dirty=True)

    assert message is not None
    assert "not clean" in message


def test_the_message_names_both_shas() -> None:
    message = gate.check_refs([ref(local_sha=OTHER)], head=HEAD, dirty=False)

    assert message is not None
    assert HEAD in message and OTHER in message


def test_a_tag_is_checked_on_the_commit_it_points_at() -> None:
    tagged = ref("refs/tags/v1.0.0", local_sha=OTHER, remote_ref="refs/tags/v1.0.0")

    assert gate.check_refs([tagged], head=HEAD, dirty=False, peel=lambda _sha: HEAD) is None


def test_a_tag_that_points_elsewhere_is_refused() -> None:
    tagged = ref("refs/tags/v1.0.0", local_sha=OTHER, remote_ref="refs/tags/v1.0.0")

    message = gate.check_refs([tagged], head=HEAD, dirty=False, peel=lambda _sha: ZERO)

    assert message is not None
    assert "tag" in message


def test_refs_on_stdin_are_parsed_line_by_line() -> None:
    text = f"refs/heads/main {HEAD} refs/heads/main {ZERO}\n\nrefs/heads/side {OTHER} refs/heads/side {REMOTE}\n"

    refs = gate.parse_refs(text)

    assert [(item.local_sha, item.local_ref) for item in refs] == [
        (HEAD, "refs/heads/main"),
        (OTHER, "refs/heads/side"),
    ]


def test_pre_commit_exports_one_reference_only() -> None:
    refs = gate.refs_from_environment({"PRE_COMMIT_TO_REF": HEAD, "PRE_COMMIT_FROM_REF": REMOTE})

    assert len(refs) == 1
    assert refs[0].local_sha == HEAD


def test_pre_commit_local_branch_lets_an_annotated_tag_be_peeled() -> None:
    """Le SHA d'un tag annoté est l'objet tag : sans son nom, le gate le refuse."""
    refs = gate.refs_from_environment(
        {
            "PRE_COMMIT_TO_REF": OTHER,
            "PRE_COMMIT_FROM_REF": ZERO,
            "PRE_COMMIT_LOCAL_BRANCH": "refs/tags/v1.0.0",
        }
    )

    assert len(refs) == 1
    assert refs[0].local_ref == "refs/tags/v1.0.0"
    assert refs[0].is_tag
    assert gate.check_refs(refs, head=HEAD, dirty=False, peel=lambda _sha: HEAD) is None


def test_pre_commit_annotated_tag_pointing_elsewhere_is_still_refused() -> None:
    refs = gate.refs_from_environment(
        {
            "PRE_COMMIT_TO_REF": OTHER,
            "PRE_COMMIT_FROM_REF": ZERO,
            "PRE_COMMIT_LOCAL_BRANCH": "refs/tags/v1.0.0",
        }
    )

    message = gate.check_refs(refs, head=HEAD, dirty=False, peel=lambda _sha: REMOTE)

    assert message is not None
    assert "tag" in message


def test_pre_commit_local_branch_on_a_branch_still_must_be_head() -> None:
    refs = gate.refs_from_environment(
        {
            "PRE_COMMIT_TO_REF": OTHER,
            "PRE_COMMIT_FROM_REF": REMOTE,
            "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/side",
        }
    )

    assert refs[0].local_ref == "refs/heads/side"
    assert not refs[0].is_tag
    assert gate.check_refs(refs, head=HEAD, dirty=False) is not None


def test_no_pre_commit_reference_yields_nothing() -> None:
    assert gate.refs_from_environment({}) == []


def _run_main(
    monkeypatch, stdin_text: str, *, head: str = HEAD, status: str = ""
) -> tuple[int, list]:
    """Call main() with git answers and the command runner replaced."""
    started: list[list[str]] = []

    def fake_run(command, **kwargs):  # noqa: ANN001, ANN003 - signature of subprocess.run
        started.append(list(command))

        class Done:
            returncode = 0

        return Done()

    monkeypatch.setattr(gate, "_MISSING", [])
    monkeypatch.setattr(
        gate, "_git", lambda args: head if args[:2] == ["rev-parse", "HEAD"] else status
    )
    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setattr(gate.sys, "stdin", io.StringIO(stdin_text))
    return gate.main(), started


def test_main_refuses_a_non_head_reference_before_running_anything(monkeypatch, capsys) -> None:
    code, started = _run_main(monkeypatch, f"refs/heads/side {OTHER} refs/heads/side {REMOTE}\n")

    err = capsys.readouterr().err
    assert code == 1
    assert started == []
    assert HEAD in err and OTHER in err


def test_main_refuses_a_dirty_tree_before_running_anything(monkeypatch) -> None:
    code, started = _run_main(
        monkeypatch, f"refs/heads/main {HEAD} refs/heads/main {REMOTE}\n", status=" M uh/x.py\n"
    )

    assert code == 1
    assert started == []


def test_main_refuses_when_no_reference_names_the_tree(monkeypatch) -> None:
    code, started = _run_main(monkeypatch, "")

    assert code == 1
    assert started == []


def test_main_runs_the_checks_when_the_reference_is_head(monkeypatch) -> None:
    code, started = _run_main(monkeypatch, f"refs/heads/main {HEAD} refs/heads/main {REMOTE}\n")

    assert code == 0
    assert started, "aucun contrôle lancé sur une référence valide"


def test_main_reads_the_pre_commit_reference_when_stdin_is_empty(monkeypatch) -> None:
    """Le stage pre-commit a déjà mangé stdin : sa variable doit être lue."""
    monkeypatch.setenv("PRE_COMMIT_TO_REF", OTHER)
    monkeypatch.setenv("PRE_COMMIT_FROM_REF", REMOTE)

    code, started = _run_main(monkeypatch, "")

    assert code == 1
    assert started == []
