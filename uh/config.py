"""Layered configuration for UH (Jalon 3).

Precedence, lowest to highest::

    defaults  <  ~/.uh/config.toml  <  ./uh.toml  <  UH_* environment  <  CLI flags

Reading uses :mod:`tomllib` (stdlib on 3.11+, the ``tomli`` backport on 3.10,
through :mod:`uh._compat`). Writing uses the small
serialiser below, which handles **flat tables only**: booleans, integers and
strings. Arrays, nested tables and datetimes are deliberately unsupported -
they raise, they are never silently mangled. A hand-written ``config.toml``
mentioning an unknown key produces a warning and the key is ignored; it is not
an error, so a newer file never breaks an older build.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ._compat import tomllib

DEFAULTS: dict[str, Any] = {
    "default_provider": "ollama",
    "default_model": "",
    "omnirouter_model": "auto/best-free",
    # Modeles essayes dans l'ordre quand le modele configure repond 404
    # « not found » (l'alias auto/* de la passerelle tombe sur un amont mort).
    "omnirouter_fallback_models": "",
    "max_iterations": 8,
    "workspace": "",
    "outputs_dir": "",
    "store_path": "$UH_HOME/uh.db",
    "stream": True,
    "banner": True,
    # Jalon 6a: the router never leaves the machine unless the user says so.
    "allow_remote": False,
    "remote_consent": "",
    # Meme regle pour la chaine de repli: un tour commence sur un modele local
    # ne bascule pas vers un fournisseur cloud sans cet accord explicite.
    "allow_remote_fallback": False,
    "router_strategy": "priority",
    # comma-separated catalogue names the user accepts despite "partial" status
    "router_extra_providers": "",
    # Cloudflare Workers AI account id (not a credential - the API token is
    # read from UH_CLOUDFLARE_API_TOKEN only and is never stored)
    "cloudflare_account_id": "",
}

KEY_TYPES: dict[str, type] = {
    "default_provider": str,
    "default_model": str,
    "omnirouter_model": str,
    "omnirouter_fallback_models": str,
    "max_iterations": int,
    "workspace": str,
    "outputs_dir": str,
    "store_path": str,
    "stream": bool,
    "banner": bool,
    "allow_remote": bool,
    "remote_consent": str,
    "allow_remote_fallback": bool,
    "router_strategy": str,
    "router_extra_providers": str,
    "cloudflare_account_id": str,
}

ENV_KEYS: dict[str, str] = {
    "default_provider": "UH_DEFAULT_PROVIDER",
    "default_model": "UH_DEFAULT_MODEL",
    "omnirouter_model": "UH_OMNIROUTER_MODEL",
    "omnirouter_fallback_models": "UH_OMNIROUTER_FALLBACK_MODELS",
    "max_iterations": "UH_MAX_ITERATIONS",
    "workspace": "UH_WORKSPACE",
    "store_path": "UH_STORE_PATH",
    "stream": "UH_STREAM",
    "banner": "UH_BANNER",
    "allow_remote": "UH_ALLOW_REMOTE",
    "allow_remote_fallback": "UH_ALLOW_REMOTE_FALLBACK",
    "router_strategy": "UH_ROUTER_STRATEGY",
    "router_extra_providers": "UH_ROUTER_EXTRA_PROVIDERS",
    "cloudflare_account_id": "UH_CLOUDFLARE_ACCOUNT_ID",
}

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}

#: Tables UH reads but never writes: the flat serialiser would drop them, so
#: they are a hand-written escape hatch the user owns. ``[providers.file]``
#: holds the sandbox's extra roots, ``[mcp]``/``[[mcp.servers]]`` the external
#: tool servers the MCP client launches (see :mod:`uh.mcp`).
READ_ONLY_TABLES = ("providers", "mcp")

HEADER = (
    "# UH configuration - written by `uh config set`.\n"
    "# Flat keys only: no tables, no arrays, no datetimes.\n"
    "\n"
)


class ConfigError(RuntimeError):
    """Invalid key, invalid value or unreadable configuration file."""


def uh_home() -> Path:
    raw = os.environ.get("UH_HOME")
    return (Path(raw).expanduser() if raw else Path.home() / ".uh").resolve()


def user_config_path() -> Path:
    return uh_home() / "config.toml"


def project_config_path(cwd: Optional[Path] = None) -> Path:
    return ((cwd or Path.cwd()) / "uh.toml").resolve()


def coerce(key: str, raw: Any) -> Any:
    """Convert ``raw`` to the declared type of ``key`` or raise :class:`ConfigError`."""
    if key not in KEY_TYPES:
        raise ConfigError(f"unknown config key '{key}'; known keys: {', '.join(sorted(KEY_TYPES))}")
    kind = KEY_TYPES[key]
    if kind is bool:
        if isinstance(raw, bool):
            return raw
        text = str(raw).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise ConfigError(f"'{key}' expects a boolean (true/false), got '{raw}'")
    if kind is int:
        if isinstance(raw, bool):  # bool is an int subclass: reject it explicitly
            raise ConfigError(f"'{key}' expects an integer, got a boolean")
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"'{key}' expects an integer, got '{raw}'") from exc
    return str(raw)


def read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} does not contain a table")
    return data


def _quote(text: str) -> str:
    out: list[str] = []
    for character in text:
        if character == "\\":
            out.append("\\\\")
        elif character == '"':
            out.append('\\"')
        elif character == "\n":
            out.append("\\n")
        elif character == "\t":
            out.append("\\t")
        elif character == "\r":
            out.append("\\r")
        elif ord(character) < 0x20 or ord(character) == 0x7F:
            out.append(f"\\u{ord(character):04x}")
        else:
            out.append(character)
    return '"' + "".join(out) + '"'


def _render_scalar(key: str, value: Any) -> str:
    """Le rendu TOML d'une valeur plate, ou un refus nomme."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _quote(value)
    raise ConfigError(f"cannot write '{key}': only booleans, integers and strings are supported")


def _write_flat_key_preserving_tables(path: Path, key: str, value: Any) -> Path:
    """Écrit une clé plate sans toucher aux tables du fichier.

    Mesuré le 12/12 sur le poste de l'utilisateur : un ``config.toml`` contenant
    ``[mcp]`` rendait tout l'enregistrement des réglages impossible — le writer
    refusait le fichier entier, et l'écran répondait 500 (puis 409). Une table
    écrite à la main n'est pas une raison de ne plus pouvoir enregistrer un
    réglage : on réécrit la **zone plate seule**, et les blocs ``[table]``
    reviennent octet pour octet. Les clés inconnues de cette zone sont conservées
    (l'ancien chemin les supprimait), et une clé définie *dans* une table est
    refusée : écrire deux fois la même clé serait ambigu.
    """
    text = path.read_bytes().decode("utf-8")
    lines = text.splitlines(keepends=True)
    cut = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
    head, tail = lines[:cut], lines[cut:]

    # La fin de ligne du fichier, pas la nôtre : injecter un LF dans un fichier CRLF
    # mélange les conventions et fait disparaître un \r à chaque écriture (mesuré :
    # 962 CRLF avant, 961 après, sur le config.toml de l'utilisateur).
    eol = "\r\n" if "\r\n" in text else "\n"
    rendered = f"{key} = {_render_scalar(key, value)}{eol}"
    pattern = re.compile(rf"^{re.escape(key)}\s*=")
    for index, line in enumerate(head):
        if pattern.match(line):
            head[index] = rendered
            break
    else:
        if head and not head[-1].endswith("\n"):
            head[-1] += "\n"
        head.append(rendered)

    if any(pattern.match(line.strip()) for line in tail):
        raise ConfigError(
            f"'{key}' est aussi défini dans une table de {path} : UH ne devine pas "
            "laquelle des deux valeurs compte, éditez le fichier à la main"
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    # Octets, pas texte : les fins de ligne du fichier de l'utilisateur reviennent
    # telles quelles (mesuré : read_text/write_text sur un config.toml CRLF rendait
    # 962 octets de moins sur 34 320, sans changer une seule valeur).
    temporary.write_bytes("".join(head + tail).encode("utf-8"))
    os.replace(temporary, path)
    return path


def dump_flat_toml(values: dict[str, Any]) -> str:
    """Serialise flat key/value pairs. Non-scalar values raise :class:`ConfigError`."""
    lines = [HEADER.rstrip("\n"), ""]
    for key in sorted(values):
        value = values[key]
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif isinstance(value, int):
            rendered = str(value)
        elif isinstance(value, str):
            rendered = _quote(value)
        else:
            raise ConfigError(
                f"cannot write '{key}': only booleans, integers and strings are supported"
            )
        lines.append(f"{key} = {rendered}")
    return "\n".join(lines) + "\n"


def write_layer(layer: str, key: str, raw_value: Any) -> Path:
    """Set one key in the ``user`` or ``project`` layer, preserving the others."""
    if layer not in {"user", "project"}:
        raise ConfigError(f"unknown layer '{layer}'; use 'user' or 'project'")
    value = coerce(key, raw_value)
    path = user_config_path() if layer == "user" else project_config_path()

    existing = read_toml(path)
    nested = {key: value for key, value in existing.items() if isinstance(value, dict)}
    if nested:
        # A hand-written table is not a reason to refuse every setting: rewrite the
        # flat zone alone, leave `[table]` blocks byte for byte.
        return _write_flat_key_preserving_tables(path, key, value)
    for other_key in list(existing):
        if other_key not in KEY_TYPES:
            del existing[other_key]  # unknown key from a newer build: dropped, warned at load
    existing[key] = value

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_flat_toml(existing), encoding="utf-8")
    return path


def write_flat_key_preserving_tables(key: str, raw_value: Any) -> Path:
    """Set one root-level key without rewriting the file around it.

    :func:`write_layer` refuses a file that carries a table (``[[mcp.servers]]``):
    its writer is flat and would drop the block. But a root key is one line, and a
    key written before the first table header belongs to the root - so the edit is
    in place, tables untouched. This is what lets "choose deepseek-flash" survive a
    restart on a config that also holds MCP servers.
    """
    if key not in KEY_TYPES:
        raise ConfigError(f"unknown config key '{key}'")
    value = coerce(key, raw_value)
    line = dump_flat_toml({key: value}).strip()
    path = user_config_path()

    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.splitlines()
    first_table = next(
        (index for index, entry in enumerate(lines) if entry.lstrip().startswith("[")),
        len(lines),
    )

    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for index in range(first_table):
        if pattern.match(lines[index]):
            lines[index] = line
            break
    else:
        # Insert above the first table: below it the key would belong to that table.
        insert_at = first_table
        while insert_at > 0 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines.insert(insert_at, line)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    return path


@dataclass
class Config:
    values: dict[str, Any] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    # Nested tables read from the files (``[providers.file]``). They are never
    # written back: the serialiser is flat on purpose, and a nested table is a
    # hand-written escape hatch, not a configuration UH manages.
    tables: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str) -> Any:
        return self.values.get(key, DEFAULTS.get(key))

    def source(self, key: str) -> str:
        return self.sources.get(key, "default")

    def file_allowed_paths(self) -> list[Path]:
        """``[providers.file] allowed_paths`` from the config files (read-only).

        Accepts a list of strings or a single string. Missing, empty or
        malformed values yield an empty list: the sandbox falls back to its
        defaults instead of failing to start.
        """
        section = self.tables.get("providers") or {}
        file_section = section.get("file") if isinstance(section, dict) else None
        raw = (file_section or {}).get("allowed_paths") if isinstance(file_section, dict) else None
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list):
            return []
        return [
            Path(item.strip()).expanduser()
            for item in raw
            if isinstance(item, str) and item.strip()
        ]

    def resolved_store_path(self) -> Path:
        raw = str(self.get("store_path") or "")
        raw = raw.replace("$UH_HOME", str(uh_home()))
        if not raw:
            return uh_home() / "uh.db"
        return Path(raw).expanduser()


def load(cli_overrides: Optional[dict[str, Any]] = None, cwd: Optional[Path] = None) -> Config:
    """Read every layer; later layers win. Unknown keys warn and are ignored."""
    config = Config(values=dict(DEFAULTS), sources={key: "default" for key in DEFAULTS})

    layers = (("user", user_config_path()), ("project", project_config_path(cwd)))
    for layer_name, path in layers:
        try:
            data = read_toml(path)
        except ConfigError as exc:
            config.warnings.append(str(exc))
            continue
        for key, value in data.items():
            if key in READ_ONLY_TABLES and isinstance(value, dict):
                # A nested table is read-only (see Config.tables): honour it
                # instead of warning about an unknown key. Later layers win.
                merged = {**(config.tables.get(key) or {}), **value}
                config.tables[key] = merged
                config.sources[key] = layer_name
                continue
            if key not in KEY_TYPES:
                config.warnings.append(f"{path}: unknown config key '{key}' ignored")
                continue
            if (
                not isinstance(value, KEY_TYPES[key])
                or isinstance(value, bool)
                and KEY_TYPES[key] is int
            ):
                config.warnings.append(
                    f"{path}: '{key}' expects {KEY_TYPES[key].__name__}, got "
                    f"{type(value).__name__} - ignored"
                )
                continue
            config.values[key] = value
            config.sources[key] = layer_name

    for key, env_name in ENV_KEYS.items():
        raw = os.environ.get(env_name)
        if raw is None or raw == "":
            continue
        try:
            config.values[key] = coerce(key, raw)
        except ConfigError as exc:
            config.warnings.append(f"{env_name}: {exc} - ignored")
            continue
        config.sources[key] = "env"

    for key, value in (cli_overrides or {}).items():
        if value is None:
            continue
        if key not in KEY_TYPES:
            config.warnings.append(f"unknown CLI override '{key}' ignored")
            continue
        try:
            config.values[key] = coerce(key, value)
        except ConfigError as exc:
            config.warnings.append(f"--{key}: {exc} - ignored")
            continue
        config.sources[key] = "cli"

    return config
