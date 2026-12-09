"""Quel effet une ligne de shell aura-t-elle, avant de l'exécuter ?

Le terminal de UH n'est pas un bac à sable : le README le dit (« a seatbelt, not a
sandbox »). Ce module ne prétend pas le devenir. Il répond à une seule question,
posée **avant** `subprocess.run` : cette ligne fait-elle quelque chose qu'on ne peut
pas défaire ? Si oui, elle demande une approbation explicite au lieu de partir.

Ce qui est couvert, et ce qui ne l'est pas :

* couvert — le programme et son sous-commande, segment par segment, après
  découpage conscient des guillemets : ``echo "git push"`` n'est pas ``git push`` ;
  ``git push``, ``git reset --hard``, ``rm -rf``, ``del /f /s /q``, ``mkfs``,
  ``curl -X POST``, ``Remove-Item -Recurse -Force`` ;
* non couvert — ce qu'un programme décide tout seul à l'exécution : ``python -c``
  avec un ``open(...)`` est reconnu au mieux (motif), un script que le modèle vient
  d'écrire ne l'est pas, un serveur MCP non plus. Une ceinture, pas un bac à sable.
"""

from __future__ import annotations

import os
import re

#: Les effets, du plus bénin au plus grave. La valeur de retour de `classify`.
EFFECTS = ("fs:read", "net:egress", "fs:write", "irreversible", "unknown")

#: Programmes qui ne font que lire (ou qui ne touchent à rien).
READ_PROGRAMS = {
    "cat",
    "dir",
    "echo",
    "false",
    "find",
    "grep",
    "head",
    "hostname",
    "less",
    "ls",
    "more",
    "pwd",
    "rg",
    "sort",
    "tail",
    "true",
    "type",
    "uniq",
    "wc",
    "where",
    "which",
    "whoami",
    "date",
    "env",
    "printenv",
    "basename",
    "dirname",
    "realpath",
    "stat",
    "file",
    "du",
    "df",
    "ps",
    "tasklist",
    "whereis",
    "uname",
    "systeminfo",
}

#: Sous-commandes git, classées. Absent de cette table -> `unknown`, jamais « sûr ».
GIT_READ = {
    "status",
    "diff",
    "log",
    "show",
    "branch",
    "remote",
    "reflog",
    "rev-parse",
    "ls-files",
    "describe",
    "blame",
    "config",
    "help",
    "version",
    "shortlog",
    "cat-file",
    "for-each-ref",
}
GIT_NET = {"fetch", "pull", "clone", "ls-remote"}
GIT_WRITE = {"add", "stash", "merge", "checkout", "switch", "restore", "apply", "am", "init"}
GIT_IRREVERSIBLE = {"push", "commit", "reset", "clean", "rebase", "filter-branch", "gc", "prune"}

#: Programmes de suppression, et ceux dont toute invocation détruit.
DELETE_PROGRAMS = {"rm", "del", "erase", "rmdir", "rd", "unlink", "shred"}
DESTRUCTIVE_PROGRAMS = {"mkfs", "mkfs.ext4", "mkfs.xfs", "diskpart", "format", "dd", "wipefs"}

#: Programmes qui écrivent, sans détruire.
WRITE_PROGRAMS = {
    "mkdir",
    "md",
    "touch",
    "tee",
    "cp",
    "copy",
    "mv",
    "move",
    "install",
    "ln",
    "mklink",
    "xcopy",
    "robocopy",
    "chmod",
    "chown",
    "attrib",
    "ren",
    "rename",
    "sed",
    "patch",
    "pip",
    "npm",
    "pnpm",
    "uv",
}

#: Programmes réseau.
NET_PROGRAMS = {
    "curl",
    "wget",
    "invoke-webrequest",
    "iwr",
    "invoke-restmethod",
    "ssh",
    "scp",
    "rsync",
}

#: Options qui envoient un corps (donc une écriture chez un tiers).
NET_PAYLOAD_FLAGS = {
    "-x",
    "--request",
    "-d",
    "--data",
    "--data-binary",
    "--data-raw",
    "-f",
    "--form",
    "--upload-file",
    "-t",
}

#: Programmes qui exécutent une autre commande : on regarde à l'intérieur.
WRAPPERS = {
    "sudo",
    "env",
    "command",
    "nohup",
    "time",
    "timeout",
    "xargs",
    "cmd",
    "sh",
    "bash",
    "powershell",
    "pwsh",
}

_PY_OPEN_WRITE = re.compile(r"""open\s*\([^)]*['"][^'"]*[wax+]""")
_SHELL_CONTROL = re.compile(r"[;&|]")


def scan_command(command: str) -> tuple[list[list[str]], list[str]]:
    """Découpe une ligne en segments de mots, plus les cibles de redirection.

    Conscient des guillemets et préservant les barres obliques inverses :
    ``echo "a > b"`` est un seul mot sans redirection, ``C:\\Users\\x`` garde ses
    barres. ``;``, ``&&``, ``||`` et ``|`` ouvrent un nouveau segment, donc seule la
    commande qui possède une destination est jugée.
    """
    segments: list[list[str]] = [[]]
    targets: list[str] = []
    token: list[str] = []
    quote: str | None = None
    index = 0

    def flush() -> None:
        nonlocal token
        if token:
            segments[-1].append("".join(token))
            token = []

    while index < len(command):
        char = command[index]
        if quote:
            if char == quote:
                quote = None
            else:
                token.append(char)
            index += 1
            continue
        if char in "\"'":
            quote = char
            index += 1
            continue
        if char == ">":
            flush()
            if segments[-1] and segments[-1][-1].isdigit() and len(segments[-1][-1]) <= 2:
                segments[-1].pop()  # "2>" names a file descriptor, not an argument
            index += 1
            if index < len(command) and command[index] == ">":
                index += 1
            while index < len(command) and command[index].isspace():
                index += 1
            chunk: list[str] = []
            inner: str | None = None
            while index < len(command):
                current = command[index]
                if inner:
                    if current == inner:
                        inner = None
                    else:
                        chunk.append(current)
                elif current in "\"'":
                    inner = current
                elif current.isspace() or current in ";&|<>":
                    break
                else:
                    chunk.append(current)
                index += 1
            if chunk:
                targets.append("".join(chunk))
            continue
        if char in ";&|":
            flush()
            segments.append([])
            index += 1
            continue
        if char.isspace():
            flush()
            index += 1
            continue
        token.append(char)
        index += 1

    flush()
    return [segment for segment in segments if segment], targets


def _words(segment: list[str]) -> list[str]:
    """Le segment sans ses affectations ``FOO=bar`` ni ses enveloppes (``sudo``)."""
    rest = list(segment)
    while rest and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", rest[0]):
        rest.pop(0)
    while rest and os.path.basename(rest[0].lower()) in {"sudo", "nohup", "time"}:
        rest.pop(0)
    return rest


def _program(words: list[str]) -> str:
    name = os.path.basename(words[0].lower()) if words else ""
    return name[:-4] if name.endswith(".exe") else name


def _flags(words: list[str]) -> list[str]:
    return [word.lower() for word in words[1:] if word.startswith("-") or word.startswith("/")]


def _has_any_flag(flags: list[str], letters: str) -> bool:
    """``rm -rf``, ``rm -fr``, ``rm -r -f`` : toutes les orthographes comptent."""
    for flag in flags:
        bare = flag.lstrip("-/")
        if bare and set(bare) >= set(letters) and len(bare) <= 4:
            return True
        if bare and all(letter in bare for letter in letters) and len(letters) == 1:
            return True
    return False


def _net_effect(words: list[str]) -> str:
    program = _program(words)
    flags = _flags(words)
    method = ""
    sends_body = False
    for index, flag in enumerate(flags):
        bare = flag.lstrip("-/")
        if bare in {"x", "request"} and index + 1 < len(words):
            method = words[index + 1].upper()
        if f"-{bare}" in NET_PAYLOAD_FLAGS or flag in NET_PAYLOAD_FLAGS:
            sends_body = True
    if method in {"POST", "PUT", "PATCH", "DELETE"} or sends_body:
        return "irreversible"
    if program in {"ssh", "scp", "rsync"}:
        return "irreversible"
    return "net:egress"


def _git_effect(words: list[str]) -> str:
    sub = ""
    for word in words[1:]:
        if not word.startswith("-"):
            sub = word.lower()
            break
    if sub in GIT_IRREVERSIBLE:
        if sub == "reset":
            return "irreversible" if "--hard" in [w.lower() for w in words] else "fs:write"
        if sub == "clean":
            flags = _flags(words)
            return (
                "irreversible"
                if _has_any_flag(flags, "f") or _has_any_flag(flags, "x")
                else "fs:write"
            )
        return "irreversible"
    if sub in GIT_NET:
        return "net:egress"
    if sub in GIT_WRITE:
        return "fs:write"
    if sub in GIT_READ:
        return "fs:read"
    return "unknown"


def _segment_effect(segment: list[str]) -> str:
    words = _words(segment)
    if not words:
        return "fs:read"
    program = _program(words)

    if program == "git":
        return _git_effect(words)

    if program in DESTRUCTIVE_PROGRAMS:
        return "irreversible"

    if program in DELETE_PROGRAMS:
        flags = _flags(words)
        recursive = _has_any_flag(flags, "r") or _has_any_flag(flags, "s")
        forced = _has_any_flag(flags, "f") or _has_any_flag(flags, "q")
        return "irreversible" if recursive and forced else "fs:write"

    if program in NET_PROGRAMS:
        return _net_effect(words)

    if program in {"python", "python3", "py"}:
        joined = " ".join(words[1:])
        if "-c" in [word.lower() for word in words[1:2]] or words[1:2] == ["-c"]:
            return "irreversible" if _PY_OPEN_WRITE.search(joined) else "unknown"
        return "unknown"

    if program in WRAPPERS:
        inner = [word for word in words[1:] if not word.startswith("-")]
        if (
            inner
            and _SHELL_CONTROL.search(" ".join(inner))
            or program in {"cmd", "sh", "bash", "powershell", "pwsh"}
        ):
            lowered = " ".join(words[1:]).lower()
            if "remove-item" in lowered and ("-recurse" in lowered or "-force" in lowered):
                return "irreversible"
            if "format-volume" in lowered:
                return "irreversible"
            if "get-childitem" in lowered or "get-content" in lowered:
                return "fs:read"
        return "unknown"

    if program in WRITE_PROGRAMS:
        return "fs:write"

    if program in READ_PROGRAMS:
        return "fs:read"

    return "unknown"


#: Du plus grave au plus bénin : la ligne entière vaut son pire segment.
_SEVERITY = {"irreversible": 4, "fs:write": 3, "net:egress": 2, "fs:read": 1, "unknown": 0}


def classify(command: str) -> str:
    """L'effet d'une ligne de shell, du plus grave au plus bénin.

    Un segment irréversible rend la ligne entière irréversible : ``ls && git push``
    n'est pas une lecture. ``unknown`` n'est pas « sûr » — c'est « je ne sais pas »,
    et l'appelant décide (le terminal le laisse passer et le journalise ; il ne le
    classe jamais comme réversible par défaut).
    """
    if not command or not command.strip():
        return "fs:read"
    segments, targets = scan_command(command)
    worst: str | None = None
    for segment in segments:
        effect = _segment_effect(segment)
        if worst is None or _SEVERITY[effect] > _SEVERITY[worst]:
            worst = effect
    if worst is None:
        return "fs:read"
    if targets and _SEVERITY[worst] < _SEVERITY["fs:write"]:
        worst = "fs:write"
    return worst
