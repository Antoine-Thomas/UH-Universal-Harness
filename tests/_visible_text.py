"""Visible text fragments served by the UH web UI.

The French-language guard must inspect what a person can read, not comments,
identifiers, URLs or CSS selectors.  This module keeps that extraction separate
from ``_static_source.MODULES``: other tests depend on that exact tuple, while
the linguistic guard covers every static script the page serves.
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "uh" / "web" / "static"

VISIBLE_JS_MODULES: tuple[str, ...] = (
    "app.js",
    "audio.js",
    "cards.js",
    "decision.js",
    "dreams.js",
    "links.js",
    "machine.js",
    "markdown.js",
    "midi.js",
    "transport.js",
    "voice.js",
)

VISIBLE_HTML_ATTRIBUTES = frozenset({"aria-label", "title", "placeholder", "alt"})

_REGEX_KEYWORDS = frozenset(
    {
        "await",
        "case",
        "delete",
        "do",
        "else",
        "in",
        "instanceof",
        "new",
        "of",
        "return",
        "throw",
        "typeof",
        "void",
        "yield",
    }
)
_REGEX_PUNCTUATION = frozenset("([{,;:=!?&|+-*%~^<>")


class _VisibleHTMLCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.fragments: list[str] = []
        self._raw_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._raw_depth += 1
        for name, value in attrs:
            if name in VISIBLE_HTML_ATTRIBUTES and value:
                self.fragments.append(value)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag in {"script", "style"} and self._raw_depth:
            self._raw_depth -= 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._raw_depth:
            self._raw_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._raw_depth:
            return
        text = data.strip()
        if text:
            self.fragments.append(text)

    # HTMLParser ignores comments by default; kept explicit for the guard's intent.
    def handle_comment(self, data: str) -> None:  # noqa: ARG002
        return


def html_visible_strings(path: Path | None = None) -> list[str]:
    parser = _VisibleHTMLCollector()
    parser.feed((path or STATIC / "index.html").read_text(encoding="utf-8"))
    parser.close()
    return parser.fragments


def _read_quoted(text: str, start: int, quote: str) -> tuple[str, int]:
    index = start + 1
    chars: list[str] = []
    size = len(text)
    while index < size:
        char = text[index]
        if char == "\\" and index + 1 < size:
            chars.append(text[index : index + 2])
            index += 2
            continue
        if char == quote:
            index += 1
            break
        chars.append(char)
        index += 1
    return "".join(chars), index


def _skip_regex(text: str, start: int) -> int:
    index = start + 1
    in_class = False
    size = len(text)
    while index < size:
        char = text[index]
        if char == "\\" and index + 1 < size:
            index += 2
            continue
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            index += 1
            while index < size and (text[index].isalpha() or text[index] in "dgimsuvy"):
                index += 1
            return index
        elif char == "\n":
            return index + 1
        index += 1
    return index


def _scan_js(
    text: str, start: int = 0, strings: list[str] | None = None, *, brace_depth: int = 0
) -> tuple[int, list[str]]:
    out = strings if strings is not None else []
    index = start
    size = len(text)
    prev = ""
    depth = brace_depth

    while index < size:
        char = text[index]

        if char == "/" and index + 1 < size:
            nxt = text[index + 1]
            if nxt == "/":
                newline = text.find("\n", index + 2)
                index = size if newline == -1 else newline + 1
                continue
            if nxt == "*":
                end = text.find("*/", index + 2)
                index = size if end == -1 else end + 2
                continue
            if prev in _REGEX_PUNCTUATION or prev in _REGEX_KEYWORDS or prev == "":
                index = _skip_regex(text, index)
                prev = "value"
                continue

        if char in {"'", '"'}:
            value, index = _read_quoted(text, index, char)
            out.append(value)
            prev = "value"
            continue

        if char == "`":
            index += 1
            chunk: list[str] = []
            while index < size:
                char = text[index]
                if char == "\\" and index + 1 < size:
                    chunk.append(text[index : index + 2])
                    index += 2
                    continue
                if char == "`":
                    out.append("".join(chunk))
                    index += 1
                    break
                if char == "$" and index + 1 < size and text[index + 1] == "{":
                    out.append("".join(chunk))
                    chunk = []
                    index, _ = _scan_js(text, index + 2, out, brace_depth=1)
                    continue
                chunk.append(char)
                index += 1
            prev = "value"
            continue

        if char == "{" and depth:
            depth += 1
            index += 1
            prev = char
            continue
        if char == "}" and depth:
            depth -= 1
            index += 1
            if depth == 0:
                return index, out
            prev = char
            continue

        if char.isalpha() or char in "_$":
            start_word = index
            index += 1
            while index < size and (text[index].isalnum() or text[index] in "_$"):
                index += 1
            word = text[start_word:index]
            prev = word if word in _REGEX_KEYWORDS else "value"
            continue

        if char.isdigit():
            index += 1
            while index < size and (text[index].isalnum() or text[index] in "._"):
                index += 1
            prev = "value"
            continue

        if not char.isspace():
            prev = char
        index += 1

    return index, out


def js_visible_strings(path: Path) -> list[str]:
    _, strings = _scan_js(path.read_text(encoding="utf-8"))
    return strings


def served_js_modules() -> tuple[str, ...]:
    return VISIBLE_JS_MODULES


def all_visible_strings() -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = [("index.html", text) for text in html_visible_strings()]
    for name in VISIBLE_JS_MODULES:
        items.extend((name, text) for text in js_visible_strings(STATIC / name))
    return items
