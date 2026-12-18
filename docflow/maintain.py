"""Scheduled maintenance: stale pages, missing owners, and contract coverage gaps."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

from .common import Finding, read_front_matter
from .openapi import load_all

class _MkDocsLoader(yaml.SafeLoader):
    """Safe loader that ignores MkDocs' !!python/name and !ENV tags instead of failing."""


_MkDocsLoader.add_multi_constructor("tag:yaml.org,2002:python/", lambda loader, suffix, node: None)
_MkDocsLoader.add_multi_constructor("!", lambda loader, suffix, node: None)

CADENCE_DAYS = {"monthly": 31, "quarterly": 92, "biannual": 183, "semiannual": 183, "yearly": 366, "annual": 366}


def published_pages(root: Path) -> list[Path]:
    """Pages MkDocs actually builds: all docs/*.md except exclude_docs patterns (simple prefix match)."""
    config_path = root / "mkdocs.yml"
    config = yaml.load(config_path.read_text(encoding="utf-8"), Loader=_MkDocsLoader) if config_path.is_file() else {}
    excluded = [line.strip().rstrip("*").rstrip("/") for line in str((config or {}).get("exclude_docs", "")).splitlines() if line.strip()]
    pages = []
    for path in sorted((root / "docs").rglob("*.md")):
        rel = path.relative_to(root / "docs").as_posix()
        if not any(rel.startswith(prefix) for prefix in excluded):
            pages.append(path)
    return pages


def is_published(root: Path, page: str) -> bool:
    return (root / page) in set(published_pages(root)) or not (root / page).is_file()


def freshness(root: Path, today: dt.date | None = None) -> list[Finding]:
    today = today or dt.date.today()
    findings = []
    for path in published_pages(root):
        meta, _ = read_front_matter(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        if not meta:
            continue  # pages without front matter are out of scope for freshness
        if not meta.get("owner"):
            findings.append(Finding("warning", "no `owner` in front matter", rel))
        reviewed, cadence = meta.get("last-reviewed"), str(meta.get("review-cadence", "")).lower()
        if reviewed and cadence in CADENCE_DAYS:
            try:
                last = reviewed if isinstance(reviewed, dt.date) else dt.date.fromisoformat(str(reviewed))
            except ValueError:
                findings.append(Finding("warning", f"`last-reviewed` is not a date: {reviewed!r}", rel))
                continue
            overdue = (today - last).days - CADENCE_DAYS[cadence]
            if overdue > 0:
                findings.append(Finding("warning", f"review overdue by {overdue} day(s) ({cadence}, last {last}); owner: {meta.get('owner', 'none')}", rel))
    return findings


def coverage(root: Path, spec_globs: tuple[str, ...] = ("docs/openapi/v2/*.yaml",)) -> list[Finding]:
    """Operations whose path never appears in a published task page (reference iframes don't count)."""
    specs = sorted(str(p) for g in spec_globs for p in root.glob(g))
    corpus = "\n".join(p.read_text(encoding="utf-8") for p in published_pages(root))
    findings = []
    for op in load_all(specs):
        if not op.mentioned_in(corpus):
            findings.append(Finding("info", f"no task page shows `{op.method.upper()} {op.path}` ({op.summary})", Path(op.spec).name))
    return findings


def guardrail_scan(root: Path) -> list[Finding]:
    """Existing guardrail problems anywhere on the published site (reported, never blocking)."""
    from . import guardrails

    findings = []
    for path in published_pages(root):
        rel = path.relative_to(root).as_posix()
        for f in guardrails.check_page(rel, path.read_text(encoding="utf-8"), None, stage="pr"):
            if f.rule in ("G-UNSUPPORTED-COMMAND", "G-URL"):
                continue
            f.level = "warning"
            findings.append(f)
    return findings
