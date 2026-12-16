"""Docs impact (digest pick #1): which pages to review when a pull request changes what they describe.

API track:     OpenAPI operations that differ between the merge base and the head, compared
               after resolving $refs and merging path-level parameters into each operation, so
               a shared parameter or a referenced schema that changes flags every operation
               that uses it. Each changed operation is matched to the pages that call it
               (examples.extract_calls) or name its path or operationId.
General track: changed code, script, and configuration paths are matched to pages through
               impact_map.yaml and page front matter `describes:`.

A flagged page is `updated` when the PR changes it too, `acknowledged` when the PR description
has a `docs-impact: <page|all> <reason>` line for it, and `needs review` otherwise.
"""
from __future__ import annotations

import fnmatch
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import examples, maintain, tracks
from .common import PACKAGE_DIR, read_front_matter
from .openapi import METHODS, Operation

ACK = re.compile(r"^\s*docs-impact:\s*(\S+)\s*(.*)$", re.IGNORECASE | re.MULTILINE)


@dataclass
class OperationChange:
    method: str
    path: str
    operation_id: str
    spec: str
    change: str  # added, removed, changed
    parts: list[str] = field(default_factory=list)  # parameters, path-level parameters, request body, responses, ...

    @property
    def label(self) -> str:
        return f"{self.method.upper()} {self.path}"


@dataclass
class Impact:
    page: str
    track: str
    reasons: list[str] = field(default_factory=list)
    status: str = "needs review"  # updated, acknowledged, needs review
    note: str = ""


def config(root: Path | None = None) -> dict:
    path = PACKAGE_DIR / "impact_map.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout if result.returncode == 0 else ""


def merge_base(root: Path, base: str, head: str = "HEAD") -> str:
    """What this PR introduced is measured from where it branched, not from the base branch's tip."""
    return _git(root, "merge-base", base, head).strip()


def changed_paths(root: Path, since: str, head: str | None = "HEAD") -> list[str]:
    args = ["diff", "--name-only", since] + ([head] if head else [])
    return [line for line in _git(root, *args).splitlines() if line.strip()]


# --- OpenAPI -----------------------------------------------------------------------------

def _deref(spec: dict, node, depth: int = 0, seen: tuple = ()):
    if depth > 40:
        return node
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/") and ref not in seen:
            target = spec
            for part in ref[2:].split("/"):
                target = (target or {}).get(part.replace("~1", "/").replace("~0", "~")) if isinstance(target, dict) else None
            return _deref(spec, target, depth + 1, seen + (ref,))
        return {k: _deref(spec, v, depth + 1, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [_deref(spec, v, depth + 1, seen) for v in node]
    return node


PROSE = {"description", "summary", "examples", "example", "title"}


def _structure(node):
    """Without prose and examples: rewording a description doesn't change what a page's call does."""
    if isinstance(node, dict):
        return {k: _structure(v) for k, v in node.items() if k not in PROSE}
    if isinstance(node, list):
        return [_structure(v) for v in node]
    return node


def operation_fingerprints(spec_text: str) -> dict[tuple[str, str], dict]:
    """Each operation, fully resolved and without its prose, with the path-level parameters it inherits."""
    spec = yaml.safe_load(spec_text) or {}
    out = {}
    for path, item in (spec.get("paths") or {}).items():
        item = item or {}
        shared = _structure(_deref(spec, item.get("parameters") or []))
        for method, op in item.items():
            if method not in METHODS or not isinstance(op, dict):
                continue
            resolved = _structure(_deref(spec, op))
            out[(method, path)] = {
                "operationId": op.get("operationId") or f"{method}_{path}",
                "path-level parameters": shared,
                "parameters": resolved.get("parameters") or [],
                "request body": resolved.get("requestBody"),
                "responses": resolved.get("responses"),
                "security": resolved.get("security", spec.get("security")),
                "deprecated": resolved.get("deprecated", False),
            }
    return out


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def diff_operations(base_text: str | None, head_text: str | None, spec: str) -> list[OperationChange]:
    base = operation_fingerprints(base_text) if base_text else {}
    head = operation_fingerprints(head_text) if head_text else {}
    changes = []
    for key in sorted(set(base) | set(head)):
        method, path = key
        if key not in base:
            changes.append(OperationChange(method, path, head[key]["operationId"], spec, "added"))
        elif key not in head:
            changes.append(OperationChange(method, path, base[key]["operationId"], spec, "removed"))
        else:
            parts = [name for name in head[key] if name != "operationId" and _canon(base[key].get(name)) != _canon(head[key].get(name))]
            if base[key]["operationId"] != head[key]["operationId"]:
                parts.append("operationId")
            if parts:
                changes.append(OperationChange(method, path, head[key]["operationId"], spec, "changed", parts))
    return changes


def changed_operations(root: Path, since: str, head: str | None = "HEAD", files: list[str] | None = None) -> list[OperationChange]:
    globs = config().get("openapi") or []
    files = files if files is not None else changed_paths(root, since, head)
    changes = []
    for spec in sorted(f for f in files if any(fnmatch.fnmatch(f, g) for g in globs)):
        base_text = _git(root, "show", f"{since}:{spec}", check=False) or None
        if head:
            head_text = _git(root, "show", f"{head}:{spec}", check=False) or None
        else:
            head_text = (root / spec).read_text(encoding="utf-8") if (root / spec).is_file() else None
        changes += diff_operations(base_text, head_text, spec)
    return changes


def pages_for_operation(change: OperationChange, pages: dict[str, str]) -> dict[str, str]:
    """Pages that call the operation, or name its path or operationId, with how."""
    op = Operation(change.operation_id, change.method, change.path, "", change.spec)
    regex = op.path_regex()
    found = {}
    for page, text in pages.items():
        calls = [c for c in examples.extract_calls(text) if c.method.lower() == change.method and regex.match(c.path)]
        if calls:
            found[page] = f"calls {change.label} (line {calls[0].line})"
        elif re.search(rf"\b{change.method.upper()}\s+`?{regex.pattern[1:].rstrip('$').replace('/?', '')}", text) \
                or re.search(rf"\b{re.escape(change.operation_id)}\b", text):
            found[page] = f"names {change.label}"
    return found


# --- code and configuration paths ------------------------------------------------------

def pages_for_paths(root: Path, changed: list[str], pages: dict[str, str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for entry in config().get("code_to_docs") or []:
        hits = [f for f in changed if any(fnmatch.fnmatch(f, g) for g in entry.get("paths") or [])]
        if hits:
            for page in entry.get("pages") or []:
                found.setdefault(page, []).append(f"{', '.join(hits)} changed ({entry.get('why', 'mapped in impact_map.yaml')})")
    for page, text in pages.items():
        front, _ = read_front_matter(text)
        globs = front.get("describes") or []
        hits = [f for f in changed if any(fnmatch.fnmatch(f, g) for g in globs)]
        if hits:
            found.setdefault(page, []).append(f"{', '.join(hits)} changed (front matter describes:)")
    return found


# --- putting it together ---------------------------------------------------------------

def acknowledgements(pr_body: str) -> dict[str, str]:
    return {m.group(1).strip(): m.group(2).strip() for m in ACK.finditer(pr_body or "")}


def analyse(root: Path, since: str, head: str | None = "HEAD", pr_body: str = "") -> dict:
    changed = changed_paths(root, since, head)
    published = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in maintain.published_pages(root)}
    impacts: dict[str, Impact] = {}

    def add(page: str, reason: str) -> None:
        if page not in impacts:
            text = published.get(page, "")
            front, _ = read_front_matter(text) if text else ({}, "")
            impacts[page] = Impact(page, tracks.track_for(None, page, front))
        impacts[page].reasons.append(reason)

    ops = changed_operations(root, since, head, changed)
    for change in ops:
        for page, how in pages_for_operation(change, published).items():
            detail = f"; {', '.join(change.parts)}" if change.parts else ""
            add(page, f"{change.label} {change.change}{detail}: page {how.split(' ', 1)[0]} it")
    for page, reasons in pages_for_paths(root, changed, published).items():
        for reason in reasons:
            add(page, reason)

    acks = acknowledgements(pr_body)
    for page, impact in impacts.items():
        if page in changed:
            impact.status = "updated"
        elif page in acks or "all" in acks:
            impact.status = "acknowledged"
            impact.note = acks.get(page) or acks.get("all", "")
        if page not in published:
            impact.note = (impact.note + " " if impact.note else "") + "(page not found: fix impact_map.yaml)"
    return {
        "since": since, "changed_files": changed,
        "operations": [vars(c) | {"label": c.label} for c in ops],
        "pages": [vars(i) for i in sorted(impacts.values(), key=lambda i: ({"needs review": 0, "acknowledged": 1, "updated": 2}[i.status], i.page))],
    }


def markdown(report: dict) -> str:
    pages = report["pages"]
    need = [p for p in pages if p["status"] == "needs review"]
    lines = ["### Docs impact", ""]
    if report["operations"]:
        lines.append(f"**API operations changed since the merge base ({len(report['operations'])}):** " +
                     ", ".join(f"`{o['label']}` {o['change']}" + (f" ({', '.join(o['parts'])})" if o["parts"] else "") for o in report["operations"]))
        lines.append("")
    if not pages:
        lines.append("No documented operation or mapped file changed in this PR.")
        return "\n".join(lines) + "\n"
    lines += [f"{len(need)} page(s) need review, {sum(p['status'] == 'updated' for p in pages)} updated in this PR, "
              f"{sum(p['status'] == 'acknowledged' for p in pages)} acknowledged.", "",
              "| Page | Track | Status | Why |", "|---|---|---|---|"]
    for p in pages:
        why = "<br>".join(p["reasons"]) + (f"<br>_{p['note']}_" if p["note"] else "")
        lines.append(f"| `{p['page']}` | {tracks.tracks()[p['track']]['name']} | {p['status']} | {why} |")
    if need:
        lines += ["", "Update each page, or add a line to the PR description saying why it still applies:",
                  "`docs-impact: <page or all> <reason>`"]
    return "\n".join(lines) + "\n"
