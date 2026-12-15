"""Content reuse for every channel: keys, snippets, and conditional text.

The library lives in docs/_reuse/:
  keys.yml       single-sourced values, used as {{ dotted.key }}            (DITA keyref)
  snippets/*.md  reusable content, pulled in with --8<-- "file.md[:section]" (DITA conref)
  channels.yml   condition attributes and output channels                  (DITAVAL)

Conditional text is marked with HTML comments, so it previews cleanly on GitHub:
  <!-- if platform=windows audience=admin --> ... <!-- endif -->

`resolve()` produces the final Markdown for a channel (web site, RAG). The DITA export
keeps the same constructs as native keyref, conref, and profiling attributes instead, and
lets DITA-OT apply the channel's DITAVAL file. This module only needs PyYAML, so the
MkDocs hook can import it in the deploy workflow.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

REUSE_DIR = "docs/_reuse"
KEY_REF = re.compile(r"(?<![$\\])\{\{\s*([a-z][a-z0-9_-]*(?:\.[a-z0-9_-]+)+)\s*\}\}")
SNIPPET_LINE = re.compile(r'^(?P<indent>[ \t]*)--8<--\s+"(?P<file>[^":]+)(?::(?P<section>[\w.-]+))?"\s*$')
SECTION_MARK = re.compile(r"^\s*--8<--\s+\[(?P<kind>start|end):(?P<name>[\w.-]+)\]\s*$")
COND_OPEN = re.compile(r"<!--\s*if\s+(?P<expr>[^>]*?)\s*-->")
COND_CLOSE = re.compile(r"<!--\s*endif\s*-->")
COND_ELSE = re.compile(r"<!--\s*else\s*-->")
ROOT_LINK = re.compile(r"\]\((/[^)\s]+?\.md)(#[^)\s]*)?\)")
MAX_DEPTH = 5


class ReuseError(ValueError):
    pass


@dataclass
class Library:
    root: Path
    keys: dict[str, str]
    attributes: dict[str, list[str]]
    channels: dict[str, dict]

    def channel(self, name: str) -> dict:
        if name not in self.channels:
            raise ReuseError(f"unknown channel {name!r}; choose one of {', '.join(self.channels)}")
        return self.channels[name]

    def keys_for(self, channel: str | None) -> dict[str, str]:
        if not channel:
            return dict(self.keys)
        merged = dict(self.keys)
        merged.update(_flatten(self.channel(channel).get("keys") or {}))
        return merged


def _flatten(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in (data or {}).items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            out.update(_flatten(value, name))
        else:
            out[name] = "" if value is None else str(value)
    return out


@lru_cache(maxsize=8)
def _load(root_str: str) -> Library:
    root = Path(root_str)
    base = root / REUSE_DIR
    keys = _flatten(yaml.safe_load((base / "keys.yml").read_text(encoding="utf-8")) or {}) if (base / "keys.yml").is_file() else {}
    channels_cfg = yaml.safe_load((base / "channels.yml").read_text(encoding="utf-8")) or {} if (base / "channels.yml").is_file() else {}
    return Library(root, keys, channels_cfg.get("attributes") or {}, channels_cfg.get("channels") or {"web": {}})


def library(root: Path) -> Library:
    return _load(str(Path(root).resolve()))


def clear_cache() -> None:
    _load.cache_clear()


# --- conditions ---------------------------------------------------------------

def parse_condition(expr: str) -> dict[str, list[str]]:
    props: dict[str, list[str]] = {}
    for part in expr.split():
        if "=" not in part:
            raise ReuseError(f"condition `{part}` must look like attribute=value[,value]")
        attr, values = part.split("=", 1)
        props[attr.strip()] = [v.strip() for v in values.split(",") if v.strip()]
    if not props:
        raise ReuseError("empty condition")
    return props


def included(props: dict[str, list[str]], exclude: dict[str, list[str]]) -> bool:
    """DITAVAL rule: excluded when, for any attribute, every listed value is excluded."""
    for attr, values in props.items():
        excluded_values = set((exclude or {}).get(attr) or [])
        if values and all(v in excluded_values for v in values):
            return False
    return True


@dataclass
class CondBlock:
    props: dict[str, list[str]]
    start: int
    end: int            # index after the closing marker
    inner_start: int
    inner_end: int


def find_conditions(text: str) -> list[CondBlock]:
    """Top-level condition blocks (nested blocks are handled recursively)."""
    tokens = sorted([(m.start(), m.end(), "open", m) for m in COND_OPEN.finditer(text)]
                    + [(m.start(), m.end(), "close", m) for m in COND_CLOSE.finditer(text)]
                    + [(m.start(), m.end(), "else", m) for m in COND_ELSE.finditer(text)], key=lambda t: t[0])
    blocks, stack = [], []
    for start, end, kind, match in tokens:
        if kind == "else":
            raise ReuseError(f"`<!-- else -->` at offset {start} is not supported; write a second `<!-- if ... -->` block")
        if kind == "open":
            stack.append((start, end, parse_condition(match.group("expr"))))
        else:
            if not stack:
                raise ReuseError(f"`<!-- endif -->` without a matching `<!-- if -->` at offset {start}")
            o_start, o_end, props = stack.pop()
            if not stack:
                blocks.append(CondBlock(props, o_start, end, o_end, start))
    if stack:
        raise ReuseError("`<!-- if ... -->` without a matching `<!-- endif -->`")
    return blocks


def apply_conditions(text: str, exclude: dict[str, list[str]]) -> str:
    out, last = [], 0
    for block in find_conditions(text):
        out.append(text[last:block.start])
        if included(block.props, exclude):
            out.append(apply_conditions(text[block.inner_start:block.inner_end], exclude))
        last = block.end
    out.append(text[last:])
    result = "".join(out)
    return re.sub(r"\n{3,}", "\n\n", result)


# --- snippets -----------------------------------------------------------------

def snippet_path(lib: Library, name: str) -> Path:
    return lib.root / REUSE_DIR / "snippets" / name


def snippet_text(lib: Library, name: str, section: str | None) -> str:
    path = snippet_path(lib, name)
    if not path.is_file():
        raise ReuseError(f"snippet not found: docs/_reuse/snippets/{name}")
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"\A\s*<!--.*?-->\s*\n", "", text, flags=re.DOTALL)  # leading usage comment
    lines = text.split("\n")
    if section:
        out, inside, found = [], False, False
        for line in lines:
            mark = SECTION_MARK.match(line)
            if mark and mark.group("name") == section:
                inside = mark.group("kind") == "start"
                found = found or inside
                continue
            if inside and not SECTION_MARK.match(line):
                out.append(line)
        if not found:
            raise ReuseError(f"section `{section}` not found in docs/_reuse/snippets/{name}")
        lines = out
    else:
        lines = [l for l in lines if not SECTION_MARK.match(l)]
    return "\n".join(lines).strip("\n")


def rewrite_root_links(text: str, page: str | None) -> str:
    """Links written from the docs root (/developers/x.md) become relative to the including page."""
    if not page:
        return text
    page_dir = os.path.dirname(page.removeprefix("docs/"))

    def _sub(m):
        target = m.group(1).lstrip("/")
        rel = os.path.relpath(target, page_dir or ".").replace("\\", "/")
        return f"]({rel}{m.group(2) or ''})"

    return ROOT_LINK.sub(_sub, text)


def expand_snippets(text: str, lib: Library, page: str | None = None, depth: int = 0, chain: tuple = ()) -> str:
    if depth > MAX_DEPTH:
        raise ReuseError(f"snippets nested more than {MAX_DEPTH} levels: {' → '.join(chain)}")
    out, in_fence = [], False
    for line in text.split("\n"):
        if re.match(r"^\s*(```|~~~)", line):
            in_fence = not in_fence
        m = None if in_fence else SNIPPET_LINE.match(line)
        if not m:
            out.append(line)
            continue
        ref = f"{m.group('file')}:{m.group('section') or ''}"
        if ref in chain:
            raise ReuseError(f"snippet cycle: {' → '.join(chain + (ref,))}")
        body = snippet_text(lib, m.group("file"), m.group("section"))
        body = expand_snippets(body, lib, page, depth + 1, chain + (ref,))
        indent = m.group("indent")
        out.extend((indent + l) if l else l for l in body.split("\n"))
    return rewrite_root_links("\n".join(out), page)


# --- keys ---------------------------------------------------------------------

def key_refs(text: str) -> list[str]:
    return KEY_REF.findall(text)


def apply_keys(text: str, keys: dict[str, str], strict: bool = True) -> str:
    def _sub(m):
        name = m.group(1)
        if name in keys:
            return keys[name]
        if strict:
            raise ReuseError(f"unknown key `{name}`; define it in docs/_reuse/keys.yml")
        return m.group(0)

    return KEY_REF.sub(_sub, text)


# --- whole pipeline -----------------------------------------------------------

def resolve(text: str, root: Path, channel: str = "web", page: str | None = None, strict: bool = True) -> str:
    """Snippets → conditions → keys, for one channel. Used by the MkDocs hook and RAG export."""
    lib = library(root)
    text = expand_snippets(text, lib, page)
    text = apply_conditions(text, lib.channel(channel).get("exclude") or {})
    return apply_keys(text, lib.keys_for(channel), strict=strict)


# --- checks -------------------------------------------------------------------

@dataclass
class Problem:
    where: str
    message: str


def check_text(text: str, root: Path, where: str) -> list[Problem]:
    lib = library(root)
    problems: list[Problem] = []
    try:
        expanded = expand_snippets(text, lib, where)
    except ReuseError as error:
        return [Problem(where, str(error))]
    try:
        blocks = find_conditions(expanded)
    except ReuseError as error:
        problems.append(Problem(where, str(error)))
        blocks = []

    def walk(blocks_, text_):
        for block in blocks_:
            for attr, values in block.props.items():
                if attr not in lib.attributes:
                    problems.append(Problem(where, f"unknown condition attribute `{attr}`; add it to channels.yml"))
                    continue
                for value in values:
                    if value not in lib.attributes[attr]:
                        problems.append(Problem(where, f"unknown value `{attr}={value}`; allowed: {', '.join(lib.attributes[attr])}"))
            inner = text_[block.inner_start:block.inner_end]
            try:
                walk(find_conditions(inner), inner)
            except ReuseError as error:
                problems.append(Problem(where, str(error)))

    walk(blocks, expanded)
    for name in key_refs(expanded):
        if name not in lib.keys:
            close = [k for k in lib.keys if k.split(".")[-1] == name.split(".")[-1]]
            hint = f" (did you mean `{close[0]}`?)" if close else ""
            problems.append(Problem(where, f"unknown key `{name}`{hint}; define it in docs/_reuse/keys.yml"))
    return problems


def check_library(root: Path) -> list[Problem]:
    lib = library(root)
    problems: list[Problem] = []
    for name, cfg in lib.channels.items():
        for attr, values in (cfg.get("exclude") or {}).items():
            if attr not in lib.attributes:
                problems.append(Problem("docs/_reuse/channels.yml", f"channel `{name}` excludes unknown attribute `{attr}`"))
            for value in values or []:
                if value not in lib.attributes.get(attr, []):
                    problems.append(Problem("docs/_reuse/channels.yml", f"channel `{name}` excludes unknown value `{attr}={value}`"))
        for key in _flatten(cfg.get("keys") or {}):
            if key not in lib.keys:
                problems.append(Problem("docs/_reuse/channels.yml", f"channel `{name}` overrides unknown key `{key}`"))
        if cfg.get("format") not in (None, "pdf", "html5"):
            problems.append(Problem("docs/_reuse/channels.yml", f"channel `{name}` has unsupported format `{cfg.get('format')}` (pdf or html5)"))
    snippets_dir = root / REUSE_DIR / "snippets"
    for path in sorted(snippets_dir.glob("*.md")) if snippets_dir.is_dir() else []:
        problems += check_text(f'--8<-- "{path.name}"', root, path.relative_to(root).as_posix())
    return problems


# --- suggestions (advisory; used by the E-REUSE eval) ------------------------------

def suggestions(text: str, root: Path, changed_lines: set[int] | None = None) -> list[tuple[int, str]]:
    """(line, advice) for hard-coded key values and copies of snippet text."""
    lib = library(root)
    # Values worth a key: 4+ characters, not purely common words.
    values = {v: k for k, v in sorted(lib.keys.items(), key=lambda kv: -len(kv[1])) if len(v) >= 4}
    snippet_lines: dict[str, str] = {}
    folder = root / REUSE_DIR / "snippets"
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        try:
            body = apply_keys(snippet_text(lib, path.name, None), lib.keys, strict=False)
        except ReuseError:
            continue
        for line in body.split("\n"):
            norm = " ".join(line.strip("-*> ").split())
            if len(norm) >= 40:
                snippet_lines[norm] = path.name
    out: list[tuple[int, str]] = []
    for number, line in enumerate(text.split("\n"), 1):
        if changed_lines is not None and number not in changed_lines:
            continue
        if SNIPPET_LINE.match(line) or line.lstrip().startswith("<!--"):
            continue
        bare = KEY_REF.sub("", line)
        for value, key in values.items():
            pattern = rf"(?<![\w.-]){re.escape(value)}(?![\w-])"
            if re.search(pattern, bare):
                out.append((number, f"`{value}` is the key `{key}`; write {{{{ {key} }}}} so it changes everywhere at once"))
                bare = re.sub(pattern, "", bare)
        norm = " ".join(line.strip("-*> ").split())
        if norm in snippet_lines:
            out.append((number, f"this text is in the snippet `{snippet_lines[norm]}`; include it with --8<-- \"{snippet_lines[norm]}\" instead of copying"))
    return out
