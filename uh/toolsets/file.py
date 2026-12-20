"""File toolset: read, write, targeted patch, regex search - sandboxed.

Sandbox contract
----------------
Every path goes through ``_resolve``:

1. relative paths are joined to the workspace;
2. paths that *look* absolute (``/x``, ``\\x``, ``C:x``) are made absolute with
   ``os.path.abspath`` - on Windows ``"/etc/passwd"`` has no drive and would
   otherwise silently become ``<workspace>/etc/passwd``;
3. ``Path.resolve()`` follows symlinks and junctions;
4. the result must satisfy ``is_relative_to(workspace.resolve())``.

Anything outside is refused with ``{"error": ...}`` - no exception, no write,
including when the escape happens through a symlink pointing outside.

Workspace = ``UH_WORKSPACE`` if set, else the current directory - unless that
directory is system-owned (``C:\\Windows``, ``/usr``, ...), in which case
``~/uh-workspace`` is used and the console says so (see :mod:`uh.sandbox`).
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Any, Callable, Iterable, List

from ..effects import FS_READ, FS_WRITE
from ..sandbox import (
    allowed_paths,
    default_workspace,
    is_allowed,
    outside_message,
    restricted_reason,
)

MAX_READ_BYTES = 1_000_000
#: A PDF read is capped both ways: pages, then characters of extracted text.
MAX_PDF_PAGES = 50
MAX_PDF_CHARS = 10_000
MAX_SEARCH_RESULTS = 100
MAX_SEARCH_FILE_BYTES = 1_000_000
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    ".pytest_cache",
}


#: Déclaration des effets (E2). Elle vit à côté des schémas, dans le module qui définit
#: l'outil : c'est ce lien qui fait qu'un renommage ne change pas la permission.
#: `read_pdf` lit ; `patch` lit **et** écrit, parce qu'il doit lire avant de remplacer.
EFFECTS: dict[str, frozenset[str]] = {
    "read_file": frozenset({FS_READ}),
    "search_files": frozenset({FS_READ}),
    "read_pdf": frozenset({FS_READ}),
    "write_file": frozenset({FS_WRITE}),
    "patch": frozenset({FS_READ, FS_WRITE}),
}


TOOLS: List[dict] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Workspace-relative path"}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write (create or overwrite) a UTF-8 text file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "patch",
            "description": (
                "Replace an anchor (old_string) by new_string in one file. "
                "The anchor must be unique unless replace_all is true."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search a regular expression in workspace files. Returns path, line and text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Python regular expression"},
                    "path": {"type": "string", "description": "Directory to search, default '.'"},
                    "file_glob": {"type": "string", "description": "e.g. '*.py'"},
                },
                "required": ["pattern"],
            },
        },
    },
]

ALLOWED_ARGS = {
    "read_file": {"path"},
    "write_file": {"path", "content"},
    "patch": {"path", "old_string", "new_string", "replace_all"},
    "search_files": {"pattern", "path", "file_glob"},
    "read_pdf": {"path", "pages"},
}

REQUIRED_ARGS = {
    "read_file": {"path"},
    "write_file": {"path", "content"},
    "patch": {"path", "old_string", "new_string"},
    "search_files": {"pattern"},
    "read_pdf": {"path"},
}


def pdf_available() -> bool:
    """True when ``pypdf`` can be imported. No error, no warning: it is optional."""
    try:
        import pypdf  # noqa: F401
    except Exception:  # noqa: BLE001 - a broken install counts as absent
        return False
    return True


READ_PDF = {
    "type": "function",
    "function": {
        "name": "read_pdf",
        "description": (
            "Extract the text of a PDF inside the workspace. Use it instead of "
            "read_file for .pdf files: their bytes are not text. Returns the page "
            "count, the text, and whether it was truncated."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Workspace-relative path"},
                "pages": {
                    "type": "string",
                    "description": (
                        "Page range, 1-based: '3', '2-7' or '1,4,9'. Omit for the "
                        "first pages, up to 50."
                    ),
                },
            },
            "required": ["path"],
        },
    },
}


class FileToolset:
    name = "file"
    tools = TOOLS

    def __init__(
        self,
        workspace: str | os.PathLike[str] | None = None,
        allowed: list[Path] | None = None,
        read_roots: list[Path] | None = None,
        protected_roots: list[Path] | None = None,
    ) -> None:
        self.workspace = (
            Path(workspace).expanduser().resolve() if workspace else default_workspace()
        )
        # Writes may leave the workspace for a whitelisted directory; reads may
        # not, which keeps the model from wandering the disk.
        self.allowed = list(allowed) if allowed is not None else allowed_paths(self.workspace)
        # Racines en LECTURE SEULE, en plus du workspace : les pieces jointes de la
        # session vivent dans ~/.uh/uploads/<session>/, hors workspace. On ouvre ce
        # dossier-la, jamais ~/.uh (keys.toml, mcp-secrets.toml, web-token y sont).
        # Une racine de lecture ne peut pas etre un lien symbolique : sinon un lien vers une
        # autre session deviendrait une autorisation de la lire.
        self.read_roots = []
        for root in read_roots or []:
            raw = Path(root).expanduser()
            if raw.is_symlink():
                continue
            self.read_roots.append(raw.resolve())
        # Racines ou l'acces n'est permis QUE par une read_root explicite : le dossier des
        # pieces jointes de UH. Le workspace ne suffit jamais, meme quand ~/.uh est dedans.
        self.protected_roots = [
            Path(root).expanduser().resolve() for root in (protected_roots or [])
        ]
        # read_pdf exists only when pypdf does: a tool that fails on every call is
        # worse than a tool that is not offered.
        self.tools = (TOOLS + [READ_PDF]) if pdf_available() else list(TOOLS)

    def set_workspace(self, workspace: str | os.PathLike[str]) -> None:
        """Move the sandbox: the old workspace stops being writable."""
        self.workspace = Path(workspace).expanduser().resolve()
        self.allowed = allowed_paths(self.workspace)

    # -- plumbing ---------------------------------------------------------- #
    def call(self, name: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        handlers: dict[str, Callable[..., dict]] = {
            "read_file": self.read_file,
            "write_file": self.write_file,
            "patch": self.patch,
            "search_files": self.search_files,
        }
        if "read_pdf" in {spec["function"]["name"] for spec in self.tools}:
            handlers["read_pdf"] = self.read_pdf
        handler = handlers.get(name)
        if handler is None:
            return {"error": f"unknown file tool '{name}'. Known: {sorted(ALLOWED_ARGS)}"}

        unexpected = set(args) - ALLOWED_ARGS[name]
        if unexpected:
            return {"error": f"unexpected argument(s) for {name}: {sorted(unexpected)}"}
        missing = REQUIRED_ARGS[name] - set(args)
        if missing:
            return {"error": f"missing argument(s) for {name}: {sorted(missing)}"}

        try:
            return handler(**args)
        except OSError as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}

    def _resolve(self, raw: Any, *, write: bool = False) -> tuple[Path | None, dict | None]:
        text = str(raw or "").strip()
        if not text:
            return None, {"error": "path is required"}

        candidate = Path(text).expanduser()
        looks_absolute = (
            candidate.is_absolute()
            or text.startswith(("/", "\\"))
            or re.match(r"^[A-Za-z]:", text) is not None
        )
        if looks_absolute:
            candidate = Path(os.path.abspath(os.path.expanduser(text)))
        else:
            candidate = self.workspace / candidate

        try:
            resolved = candidate.resolve()
        except OSError as exc:
            return None, {"error": f"cannot resolve path '{text}': {exc}"}

        # 1. Exclusions d'abord : un upload n'est lisible que par la racine de lecture du tour.
        #    La comparaison se fait sur le chemin RESOLU, donc `..`, les liens et les variantes
        #    `C:\` sont deja neutralises ; si la resolution echoue, on a deja refuse plus haut.
        for protected in self.protected_roots:
            inside = resolved == protected or resolved.is_relative_to(protected)
            if not inside:
                continue
            # Une racine de lecture n'ouvre QUE la sous-arborescence des pieces jointes.
            # Elle ne peut jamais ouvrir keys.toml, mcp-secrets.toml ou web-token : la
            # protection de ~/.uh prime sur le workspace ET sur les read_roots.
            uploads = protected / "uploads"
            open_by_root = any(
                # `root.parent == uploads` impose un dossier de session de premier niveau :
                # ni `uploads` lui-meme (toutes les sessions), ni `~/.uh`, ni un sous-dossier
                # arbitraire plus profond.
                root.parent == uploads and (resolved == root or resolved.is_relative_to(root))
                for root in self.read_roots
            )
            if not write and open_by_root:
                return resolved, None
            return None, {
                "error": (
                    f"refused: '{text}' is inside the UH configuration folder; only this "
                    "turn's attachments (uploads/<session>) are readable, and nothing there "
                    "is writable"
                )
            }

        # 2. Refus prioritaire ($UH_HOME, dossiers de secrets) AVANT le raccourci
        #    « dans le workspace » : un workspace posé sur ~ ou sur C:\Users ne doit
        #    pas ouvrir ~/.uh/voice.toml ni ~/.ssh/id_rsa.
        #    Exception unique, réservée à la LECTURE d'une pièce jointe du tour
        #    (`.../uploads/<session>/` dans read_roots) : elle ne lève QUE le volet
        #    « sous $UH_HOME » du veto. Le volet « dossiers de secrets » reste
        #    prioritaire : une read_root sous ~/.ssh/uploads/x ne lit rien.
        upload_read = not write and any(
            root.parent.name == "uploads" and (resolved == root or resolved.is_relative_to(root))
            for root in self.read_roots
        )
        veto = restricted_reason(resolved, allow_uh_home=upload_read)
        if veto:
            return None, {"error": f"refused: {veto}"}

        if resolved == self.workspace or resolved.is_relative_to(self.workspace):
            return resolved, None
        if not write:
            for root in self.read_roots:
                if resolved == root or resolved.is_relative_to(root):
                    return resolved, None
            # Reading stays workspace-only: a write leaves files behind, a read
            # would let the model wander the disk for anything interesting.
            return None, {
                "error": (
                    f"refused: '{text}' resolves to {resolved}, "
                    f"outside the workspace {self.workspace}"
                )
            }
        if not is_allowed(resolved, self.workspace, self.allowed):
            return None, {"error": outside_message(text, self.workspace, self.allowed)}
        return resolved, None

    def _relative(self, resolved: Path) -> str:
        try:
            return resolved.relative_to(self.workspace).as_posix()
        except ValueError:  # pragma: no cover - guarded by _resolve
            return str(resolved)

    # -- tools ------------------------------------------------------------- #
    def resolve_read(self, raw: Any) -> tuple[Path | None, dict | None]:
        """Resolution en LECTURE, la meme porte que les outils.

        L'explorateur du web passe par ici plutot que par sa propre logique : `..`, les
        liens et tout `~/.uh` sont refuses avant que la route ne touche au disque, et une
        seule implementation repond de la borne.
        """
        return self._resolve(raw, write=False)

    def read_pdf(self, path: str, pages: str = "") -> dict:
        """Text of a PDF, page range optional. Refuses what it cannot do, clearly."""
        target, error = self._resolve(path)
        if error:
            return error
        assert target is not None
        if not target.exists():
            return {"error": f"not found: {self._relative(target)}"}
        if target.suffix.lower() != ".pdf":
            return {"error": f"not a PDF: {self._relative(target)} (use read_file)"}
        try:
            from pypdf import PdfReader
        except Exception:  # noqa: BLE001 - absent or broken: same answer
            return {"error": "read_pdf needs pypdf: pip install pypdf"}
        try:
            reader = PdfReader(str(target))
            total = len(reader.pages)
        except Exception as exc:  # noqa: BLE001 - a corrupt file is a tool error
            return {"error": f"cannot open the PDF ({type(exc).__name__}: {exc})"}

        wanted = self._pdf_pages(pages, total)
        if isinstance(wanted, dict):
            return wanted
        chunks: List[str] = []
        used = 0
        truncated = False
        for number in wanted:
            try:
                text = reader.pages[number - 1].extract_text() or ""
            except Exception as exc:  # noqa: BLE001 - one bad page, not one bad file
                text = f"[page {number} unreadable: {type(exc).__name__}]"
            chunk = f"--- page {number} ---\n{text.strip()}"
            if used + len(chunk) > MAX_PDF_CHARS:
                keep = max(0, MAX_PDF_CHARS - used)
                chunks.append(chunk[:keep] + "\n…[text truncated]")
                truncated = True
                break
            chunks.append(chunk)
            used += len(chunk)
        body = "\n\n".join(chunks)
        if len(wanted) < total and not truncated:
            truncated = True
        return {
            "path": self._relative(target),
            "pages": total,
            "read_pages": list(wanted),
            "text": body,
            "truncated": truncated,
            "chars": len(body),
        }

    @staticmethod
    def _pdf_pages(spec: str, total: int) -> list[int] | dict:
        """1-based page numbers from '3', '2-7' or '1,4,9'; empty means the head."""
        text = (spec or "").strip()
        if not text:
            return list(range(1, min(total, MAX_PDF_PAGES) + 1)) or [1]
        wanted: list[int] = []
        for part in text.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                low, _, high = part.partition("-")
                try:
                    start, stop = int(low), int(high)
                except ValueError:
                    return {"error": f"cannot read the page range '{spec}' (use '3', '2-7', '1,4')"}
                wanted.extend(range(start, stop + 1))
            else:
                try:
                    wanted.append(int(part))
                except ValueError:
                    return {"error": f"cannot read the page range '{spec}' (use '3', '2-7', '1,4')"}
        if not wanted:
            return {"error": f"cannot read the page range '{spec}'"}
        bad = [page for page in wanted if page < 1 or page > total]
        if bad:
            return {"error": f"page {bad[0]} does not exist (the PDF has {total} pages)"}
        return sorted(dict.fromkeys(wanted))[:MAX_PDF_PAGES]

    def read_file(self, path: str) -> dict:
        target, error = self._resolve(path)
        if error:
            return error
        assert target is not None
        if not target.exists():
            return {"error": f"not found: {self._relative(target)}"}
        if target.is_dir():
            return {"error": f"is a directory: {self._relative(target)} (use search_files)"}
        size = target.stat().st_size
        if size > MAX_READ_BYTES:
            return {"error": f"file too large ({size} bytes > {MAX_READ_BYTES})"}
        content = target.read_text(encoding="utf-8", errors="replace")
        return {
            "path": self._relative(target),
            "content": content,
            "bytes": size,
            "lines": content.count("\n") + (1 if content and not content.endswith("\n") else 0),
        }

    def write_file(self, path: str, content: str) -> dict:
        target, error = self._resolve(path, write=True)
        if error:
            return error
        assert target is not None
        if target.is_dir():
            return {"error": f"is a directory: {self._relative(target)}"}
        created = not target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content if isinstance(content, str) else str(content), encoding="utf-8")
        return {
            "path": self._relative(target),
            "bytes": target.stat().st_size,
            "created": created,
        }

    def patch(
        self,
        path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> dict:
        target, error = self._resolve(path, write=True)
        if error:
            return error
        assert target is not None
        if not target.exists():
            return {"error": f"not found: {self._relative(target)}"}
        if not old_string:
            return {"error": "old_string must not be empty"}

        original = target.read_text(encoding="utf-8")
        occurrences = original.count(old_string)
        if occurrences == 0:
            return {"error": f"anchor not found in {self._relative(target)}"}
        if occurrences > 1 and not replace_all:
            return {
                "error": (
                    f"anchor is ambiguous in {self._relative(target)} "
                    f"({occurrences} matches); set replace_all=true or extend the anchor"
                )
            }

        updated = original.replace(old_string, new_string, -1 if replace_all else 1)
        target.write_text(updated, encoding="utf-8")
        return {
            "path": self._relative(target),
            "replacements": occurrences if replace_all else 1,
            "bytes": target.stat().st_size,
        }

    def search_files(
        self,
        pattern: str,
        path: str = ".",
        file_glob: str | None = None,
    ) -> dict:
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            return {"error": f"invalid regular expression '{pattern}': {exc}"}

        root, error = self._resolve(path or ".")
        if error:
            return error
        assert root is not None
        if root.is_file():
            files: Iterable[Path] = [root]
        else:
            files = self._walk(root)

        matches: List[dict] = []
        truncated = False
        for candidate in files:
            if file_glob and not fnmatch.fnmatch(candidate.name, file_glob):
                continue
            try:
                if candidate.stat().st_size > MAX_SEARCH_FILE_BYTES:
                    continue
                text = candidate.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append(
                        {
                            "path": self._relative(candidate),
                            "line": number,
                            "text": line[:400],
                        }
                    )
                    if len(matches) >= MAX_SEARCH_RESULTS:
                        truncated = True
                        break
            if truncated:
                break

        return {"matches": matches, "count": len(matches), "truncated": truncated}

    def _walk(self, root: Path) -> Iterable[Path]:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for filename in filenames:
                yield Path(dirpath) / filename
