"""Per-operation review (gate G-API2, eval E-REVIEW).

A writer and an SME answer the checklist in apidocs.yaml for each operation: does the
reference explain the operation the way developers need it, and is it right? Their answers
go to docs/openapi/v2/reviews.yaml, which is reviewed in the pull request like any file.

Each review stores a fingerprint of the operation as published: its contract, descriptions,
and examples, with the schemas it uses. When any of that changes, the review is *stale* and
the operation needs another look. Statuses: unreviewed, in-review (some items answered),
changes-requested, reviewed, stale.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import yaml

from ..common import Finding
from . import api, apis, config, operations, read_yaml, spec
from .contract import schema_names

HEADER = """# Per-operation reviews of the API v2 reference (gate G-API2). Written by the docflow
# interface (/api-docs, Review phase); edit by hand only to fix a name.
#
# fingerprint: what the reviewers saw. When the operation's contract, descriptions, or
# examples change, the review becomes stale and needs another look.
"""


def fingerprint(doc: dict, key: str) -> str:
    op = next((o for k, _, _, o in operations(doc) if k == key), None)
    if op is None:
        return ""
    schemas = {n: doc.get("components", {}).get("schemas", {}).get(n) for n in sorted(schema_names(doc, op))}
    blob = json.dumps({"op": op, "schemas": schemas}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def load(root: Path) -> dict:
    return read_yaml(root, config()["reviews"]).get("reviews") or {}


def save(root: Path, data: dict) -> None:
    path = root / config()["reviews"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER + "\n" + yaml.safe_dump({"reviews": data}, sort_keys=True, allow_unicode=True, width=110),
                    encoding="utf-8", newline="\n")


def checklist() -> list[dict]:
    return config()["review"]["checklist"]


def status_of(entry: dict | None, current: str) -> str:
    if not entry:
        return "unreviewed"
    if entry.get("fingerprint") != current:
        return "stale"
    answers = entry.get("checklist") or {}
    if any(v is False for v in answers.values()):
        return "changes-requested"
    if all(answers.get(item["id"]) is True for item in checklist()):
        return "reviewed"
    return "in-review"


def state(root: Path, name: str) -> dict:
    a = api(name)
    doc = spec(root, name)
    saved = load(root).get(name) or {}
    ops = []
    for key, _, _, op in operations(doc):
        current = fingerprint(doc, key)
        entry = saved.get(key)
        ops.append({"key": key, "summary": op.get("summary", ""), "fingerprint": current, "status": status_of(entry, current),
                    "review": entry or None})
    counts: dict[str, int] = {}
    for o in ops:
        counts[o["status"]] = counts.get(o["status"], 0) + 1
    return {"api": name, "title": a["title"], "operations": ops, "counts": counts, "checklist": checklist()}


def record(root: Path, name: str, key: str, answers: dict, who: str, role: str, notes: str = "") -> dict:
    """Store one reviewer's answers. Writers answer writer items, SMEs answer SME items."""
    doc = spec(root, name)
    current = fingerprint(doc, key)
    if not current:
        raise KeyError(f"{key} is not an operation of the {api(name)['title']}")
    items = {item["id"]: item for item in checklist()}
    data = load(root)
    entry = dict((data.get(name) or {}).get(key) or {})
    if entry.get("fingerprint") != current:
        entry = {"checklist": {}, "by": {}}  # stale or new: start again
    for item_id, value in answers.items():
        if item_id not in items:
            raise ValueError(f"unknown checklist item {item_id!r}")
        if items[item_id]["who"] != role:
            raise PermissionError(f"the {items[item_id]['who']} answers “{items[item_id]['ask']}”")
        entry["checklist"][item_id] = None if value is None else bool(value)
    entry["by"] = {**(entry.get("by") or {}), role: who}
    entry["fingerprint"] = current
    entry["date"] = dt.date.today().isoformat()
    if notes is not None and notes != "":
        entry["notes"] = notes
    data.setdefault(name, {})[key] = entry
    save(root, data)
    return {**entry, "status": status_of(entry, current)}


def reviewed_keys(root: Path, name: str) -> set[str]:
    """Operations whose current review has the SME's accuracy item checked (used by E-GROUND)."""
    out = set()
    for o in state(root, name)["operations"]:
        review = o.get("review") or {}
        if o["status"] in ("reviewed", "in-review") and (review.get("checklist") or {}).get("accuracy") is True:
            out.add(o["key"])
    return out


def findings(root: Path) -> list[Finding]:
    strict = config()["review"].get("required_for_publish")
    out = []
    for name in apis():
        s = state(root, name)
        for o in s["operations"]:
            if o["status"] in ("unreviewed", "stale", "changes-requested", "in-review"):
                level = "error" if strict and o["status"] != "in-review" else "warning" if o["status"] in ("stale", "changes-requested") else "info"
                out.append(Finding(level, f"{o['key']} is {o['status']}", config()["reviews"], rule="E-REVIEW"))
    return out
