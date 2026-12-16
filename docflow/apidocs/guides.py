"""Guides phase: the three kinds of API documentation beyond the reference (onboarding and
quickstarts; authentication and authorization; usage guides, versioning, and changelog).

For each kind, its pages (apidocs.yaml doc_types) and, for each page: whether it exists and
has content, whether it's in the site navigation, how many runnable examples it has
(E-EXEC runs them), and which operations it uses. Then, across all the guides, the
operations that no guide uses yet: each is a candidate for a usage guide, and one click in
the interface starts a docflow request for it.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .. import execute
from ..common import Finding, read_front_matter
from . import api, apis, config, operations, spec

WORDS = re.compile(r"[A-Za-z][A-Za-z'-]+")
THIN_WORDS = 40


def _nav_pages(root: Path) -> set[str]:
    path = root / "mkdocs.yml"
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8")
    return {"docs/" + m for m in re.findall(r":\s*([\w./-]+\.md)\s*$", text, re.M)}


def _expand(root: Path, patterns: list[str]) -> list[str]:
    out: list[str] = []
    for pattern in patterns:
        hits = sorted(p.relative_to(root).as_posix() for p in root.glob(pattern)) if any(c in pattern for c in "*?[") else [pattern]
        for hit in hits:
            if hit not in out:
                out.append(hit)
    return out


def _operations(root: Path) -> list[tuple[str, str, str]]:
    out = []
    for name in apis():
        for key, method, path, _ in operations(spec(root, name)):
            out.append((name, key, path))
    return out


def _mentions(text: str, method: str, path: str) -> bool:
    pattern = re.sub(r"\\\{[^}]+\\\}", r"[^/\\s\"'`)?]+", re.escape(path)) + r"(?![\w/-])"
    for m in re.finditer(pattern, text):
        window = text[max(0, m.start() - 400): m.end() + 400]
        method_hint = re.search(rf"\b{method}\b|-Method\s+{method}\b|-X\s+{method}\b", window, re.I)
        if method_hint or (method == "GET" and not re.search(r"-Method\s+(Post|Put|Patch|Delete)|-X\s+(POST|PUT|PATCH|DELETE)", window, re.I)):
            return True
    return False


def page_report(root: Path, rel: str, ops: list[tuple[str, str, str]], nav: set[str], must_mention: list[str]) -> dict:
    path = root / rel
    entry = {"path": rel, "exists": path.is_file(), "in_nav": rel in nav, "words": 0, "examples": 0, "operations": [],
             "missing_terms": [], "title": ""}
    if not path.is_file():
        return entry
    text = path.read_text(encoding="utf-8")
    front, body = read_front_matter(text)
    entry["title"] = front.get("title") or (re.search(r"^#\s+(.+)$", body, re.M) or [None, Path(rel).stem])[1]
    prose = re.sub(r"```.*?```", " ", body, flags=re.S)
    entry["words"] = len(WORDS.findall(prose))
    blocks = execute.parse_blocks(text)
    entry["examples"] = len(execute.select(blocks, "api"))
    entry["operations"] = [key for _, key, p in ops if _mentions(text, key.split()[0], p)]
    entry["missing_terms"] = [t for t in must_mention if t.lower() not in text.lower()]
    return entry


def report(root: Path) -> dict:
    cfg = config()
    nav = _nav_pages(root)
    ops = _operations(root)
    kinds = {}
    findings: list[Finding] = []
    used: dict[str, list[str]] = {key: [] for _, key, _ in ops}
    for kind, spec_ in cfg["doc_types"].items():
        pages = _expand(root, spec_.get("pages") or [])
        reports = [page_report(root, rel, ops, nav, spec_.get("must_mention") or []) for rel in pages]
        for r in reports:
            if not r["exists"]:
                findings.append(Finding("warning", f"{r['path']} is listed for {spec_['title']} but doesn't exist", r["path"], rule="E-GUIDES"))
                continue
            if r["words"] < THIN_WORDS and kind != "reference":
                findings.append(Finding("warning", f"{r['path']} has only {r['words']} words of prose", r["path"], rule="E-GUIDES"))
            if not r["in_nav"]:
                findings.append(Finding("info", f"{r['path']} isn't in the site navigation", r["path"], rule="E-GUIDES"))
            if kind in ("onboarding", "usage", "auth"):
                for key in r["operations"]:
                    if r["path"] not in used[key]:
                        used[key].append(r["path"])
        for term in spec_.get("must_mention") or []:
            if not any(term not in r["missing_terms"] for r in reports if r["exists"]):
                findings.append(Finding("warning", f"no {spec_['title']} page mentions “{term}”", "", rule="E-GUIDES"))
        missing_ops = [k for k in spec_.get("must_cover") or [] if not any(k in r["operations"] for r in reports)]
        for k in missing_ops:
            findings.append(Finding("warning", f"no {spec_['title']} page uses {k}", "", rule="E-GUIDES"))
        kinds[kind] = {"title": spec_["title"], "purpose": spec_.get("purpose", ""), "pages": reports}
    gaps = [{"api": name, "title": api(name)["title"], "key": key} for name, key, _ in ops if not used[key]]
    placeholders = []
    for folder in ("docs/developers", "docs/api-reference", "docs/playground"):
        for p in sorted((root / folder).rglob("*.md")) if (root / folder).is_dir() else []:
            if p.stat().st_size == 0:
                placeholders.append(p.relative_to(root).as_posix())
    for p in placeholders:
        findings.append(Finding("warning", f"{p} is empty", p, rule="E-GUIDES"))
    unique, seen = [], set()
    for f in findings:
        if (f.level, f.message) not in seen:
            seen.add((f.level, f.message))
            unique.append(f)
    findings = unique
    total = len(ops)
    return {"kinds": kinds, "usage": used, "gaps": gaps, "placeholders": placeholders, "findings": findings,
            "covered": total - len(gaps), "operations": total, "score": round((total - len(gaps)) / total, 3) if total else None}
