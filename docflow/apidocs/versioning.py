"""Versioning and breaking changes (eval E-VERSION, gate G-API1).

For every API v2 document, compared with the merge base of the pull request:

  1. What changed, classified as breaking, warning, additive, or documentation. oasdiff
     decides when it's installed (CI installs it); otherwise a built-in classifier covers
     the common cases: removed operations, parameters, and fields; new required inputs;
     tighter limits; changed types, statuses, and media types.
  2. The version bump that the changes need, under the policy in apidocs.yaml:
       patch  documentation only
       minor  additive, a deprecation, or an approved correction
       major  breaking: not allowed in v2; ship it as a new major API (/v3)
     The version comes from one place, services/platform-api-v2/app/version.py.
  3. Breaking changes need an approval in docs/openapi/v2/approvals.yaml, by the API owner,
     with the reason (G-API1). A correction that makes the contract describe what the
     service already did is the usual one.
  4. Deprecations name `since`, `sunset`, and a `replacement` operation, and give clients at
     least `min_deprecation_days`. An operation can be removed only after its sunset.
  5. A new version needs its section in the changelog (docs/api-reference/changelog.md).
     `python -m docflow api changelog` drafts it from the changes.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from ..common import Finding
from ..impact import _git, merge_base
from . import api, apis, config, operations, read_yaml, resolve, version

LEVELS = {"breaking": 3, "warning": 2, "additive": 1, "docs": 0}
BUMP_FOR = {"breaking": "major", "warning": "minor", "additive": "minor", "docs": "patch"}
ORDER = ["none", "patch", "minor", "major"]


def parse(v: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(v).strip())
    if not m:
        raise ValueError(f"{v!r} isn't a semantic version (MAJOR.MINOR.PATCH)")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def bump_kind(old: str, new: str) -> str:
    a, b = parse(old), parse(new)
    if b == a:
        return "none"
    if b < a:
        return "lower"
    if b[0] > a[0]:
        return "major"
    if b[1] > a[1]:
        return "minor" if b[2] == 0 else "invalid"
    return "patch"


def next_version(old: str, kind: str) -> str:
    major, minor, patch = parse(old)
    return {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}"}.get(kind, old)


# --- the built-in classifier ------------------------------------------------------------

def _deref(doc: dict, node, depth: int = 0):
    node = resolve(doc, node)
    if not isinstance(node, dict) or depth > 12:
        return node
    out = {}
    for k, v in node.items():
        if k in ("description", "summary", "examples", "example", "title"):
            continue
        if isinstance(v, dict):
            out[k] = _deref(doc, v, depth + 1)
        elif isinstance(v, list):
            out[k] = [_deref(doc, x, depth + 1) if isinstance(x, dict) else x for x in v]
        else:
            out[k] = v
    return out


def _variants(schema: dict) -> list[dict]:
    if isinstance(schema, dict) and "anyOf" in schema:
        return [v for v in schema["anyOf"] if v.get("type") != "null"]
    return [schema]


def _types(schema: dict) -> set[str]:
    return {v.get("type", "object" if "properties" in v else "any") for v in _variants(schema)}


def schema_changes(old: dict, new: dict, where: str, direction: str) -> list[tuple[str, str]]:
    """(level, text) for one schema; direction is 'request' or 'response'."""
    out: list[tuple[str, str]] = []
    if not isinstance(old, dict) or not isinstance(new, dict):
        return out
    if _types(old) != _types(new):
        out.append(("breaking", f"{where}: type changed from {'/'.join(sorted(_types(old)))} to {'/'.join(sorted(_types(new)))}"))
        return out
    o, n = _variants(old)[0], _variants(new)[0]
    o_enum, n_enum = set(map(str, o.get("enum") or [])), set(map(str, n.get("enum") or []))
    if o_enum or n_enum:
        removed, added = o_enum - n_enum, n_enum - o_enum
        if removed:
            out.append(("breaking" if direction == "request" else "warning", f"{where}: enum values removed: {', '.join(sorted(removed))}"))
        if added:
            out.append(("additive" if direction == "request" else "warning", f"{where}: enum values added: {', '.join(sorted(added))}"))
    for low, high in (("minimum", "maximum"), ("minLength", "maxLength"), ("minItems", "maxItems")):
        if direction == "request":
            if n.get(low) is not None and (o.get(low) is None or n[low] > o[low]):
                out.append(("breaking", f"{where}: {low} raised to {n[low]}"))
            if n.get(high) is not None and (o.get(high) is None or n[high] < o[high]):
                out.append(("breaking", f"{where}: {high} lowered to {n[high]}"))
    if direction == "request" and n.get("pattern") != o.get("pattern") and n.get("pattern"):
        out.append(("breaking", f"{where}: pattern changed to {n['pattern']}"))
    o_props, n_props = o.get("properties") or {}, n.get("properties") or {}
    o_req, n_req = set(o.get("required") or []), set(n.get("required") or [])
    for name in sorted(o_props.keys() - n_props.keys()):
        level = "breaking" if direction == "response" or n.get("additionalProperties") is False else "warning"
        out.append((level, f"{where}: field `{name}` removed"))
    for name in sorted(n_props.keys() - o_props.keys()):
        if direction == "request" and name in n_req:
            out.append(("breaking", f"{where}: new required field `{name}`"))
        else:
            out.append(("additive", f"{where}: field `{name}` added"))
    for name in sorted(n_req - o_req):
        if name in o_props and direction == "request":
            out.append(("breaking", f"{where}: field `{name}` became required"))
    for name in sorted(o_req - n_req):
        if name in n_props and direction == "response":
            out.append(("breaking", f"{where}: field `{name}` is no longer always returned"))
    for name in sorted(o_props.keys() & n_props.keys()):
        out += schema_changes(o_props[name], n_props[name], f"{where}.{name}", direction)
    if "items" in o and "items" in n:
        out += schema_changes(o["items"], n["items"], f"{where}[]", direction)
    return out


def builtin_changes(old_doc: dict | None, new_doc: dict | None) -> list[dict]:
    old_ops = {k: op for k, _, _, op in operations(old_doc or {})}
    new_ops = {k: op for k, _, _, op in operations(new_doc or {})}
    changes: list[dict] = []

    def add(level, key, text, status=None):
        changes.append({"level": level, "operation": key, "text": text, "status": status, "source": "docflow"})

    for key in sorted(old_ops.keys() - new_ops.keys()):
        add("breaking", key, "operation removed")
    for key in sorted(new_ops.keys() - old_ops.keys()):
        add("additive", key, "operation added")
    for key in sorted(old_ops.keys() & new_ops.keys()):
        o, n = old_ops[key], new_ops[key]
        if n.get("deprecated") and not o.get("deprecated"):
            add("additive", key, f"deprecated; sunset {n.get('x-sunset', '?')}")
        o_params = {(p.get("in"), p.get("name")): resolve(old_doc, p) for p in o.get("parameters") or []}
        n_params = {(p.get("in"), p.get("name")): resolve(new_doc, p) for p in n.get("parameters") or []}
        for pk in sorted(o_params.keys() - n_params.keys(), key=str):
            add("breaking", key, f"{pk[0]} parameter `{pk[1]}` removed")
        for pk in sorted(n_params.keys() - o_params.keys(), key=str):
            add("breaking" if n_params[pk].get("required") else "additive", key,
                f"{'required' if n_params[pk].get('required') else 'optional'} {pk[0]} parameter `{pk[1]}` added")
        for pk in sorted(o_params.keys() & n_params.keys(), key=str):
            if n_params[pk].get("required") and not o_params[pk].get("required"):
                add("breaking", key, f"{pk[0]} parameter `{pk[1]}` became required")
            for level, text in schema_changes(_deref(old_doc, o_params[pk].get("schema", {})), _deref(new_doc, n_params[pk].get("schema", {})),
                                              f"parameter {pk[1]}", "request"):
                add(level, key, text)
        o_body = ((o.get("requestBody") or {}).get("content") or {}).get("application/json", {}).get("schema")
        n_body = ((n.get("requestBody") or {}).get("content") or {}).get("application/json", {}).get("schema")
        if o_body and n_body:
            for level, text in schema_changes(_deref(old_doc, o_body), _deref(new_doc, n_body), "request body", "request"):
                add(level, key, text)
        elif n_body and not o_body:
            add("breaking" if (n.get("requestBody") or {}).get("required") else "additive", key, "request body added")
        o_res, n_res = {str(c): r for c, r in (o.get("responses") or {}).items()}, {str(c): r for c, r in (n.get("responses") or {}).items()}
        for code in sorted(o_res.keys() - n_res.keys()):
            add("breaking" if code.startswith("2") else "docs", key, f"response {code} removed", code)
        for code in sorted(n_res.keys() - o_res.keys()):
            add("breaking" if code.startswith("2") else "additive", key, f"response {code} declared", code)
        for code in sorted(o_res.keys() & n_res.keys()):
            o_media, n_media = (o_res[code].get("content") or {}), (n_res[code].get("content") or {})
            for media in sorted(o_media.keys() - n_media.keys()):
                add("breaking", key, f"response {code}: media type {media} removed", code)
            for media in sorted(o_media.keys() & n_media.keys()):
                for level, text in schema_changes(_deref(old_doc, o_media[media].get("schema", {})),
                                                  _deref(new_doc, n_media[media].get("schema", {})), f"response {code}", "response"):
                    add(level, key, text, code)
    return changes


def oasdiff_changes(base_text: str, head_text: str, binary: str) -> list[dict]:
    """oasdiff changelog, as change records. ERR is breaking, WARN warning, INFO additive."""
    with tempfile.TemporaryDirectory() as tmp:
        base, head = Path(tmp, "base.yaml"), Path(tmp, "head.yaml")
        base.write_text(base_text, encoding="utf-8")
        head.write_text(head_text, encoding="utf-8")
        proc = subprocess.run([binary, "changelog", str(base), str(head), "--format", "json"], capture_output=True, text=True)
        if proc.returncode not in (0, 1):
            raise RuntimeError(f"oasdiff failed: {proc.stderr.strip()}")
        items = json.loads(proc.stdout or "[]")
    level = {3: "breaking", 2: "warning", 1: "additive"}
    out = []
    for item in items:
        status = re.search(r"status '(\d{3})'", item.get("text", ""))
        out.append({"level": level.get(item.get("level"), "additive"), "operation": f"{item.get('operation', '')} {item.get('path', '')}".strip(),
                    "text": item.get("text", ""), "id": item.get("id", ""), "status": status.group(1) if status else None, "source": "oasdiff"})
    return out


# --- approvals and deprecations --------------------------------------------------------

def approvals(root: Path) -> list[dict]:
    return read_yaml(root, config()["approvals"]).get("approvals") or []


def approval_for(change: dict, name: str, items: list[dict]) -> dict | None:
    for item in items:
        if name not in (item.get("apis") or [name]):
            continue
        if item.get("status") and str(item["status"]) != str(change.get("status")):
            continue
        if item.get("ids") and change.get("id") and change["id"] not in item["ids"]:
            continue
        if item.get("text") and item["text"].lower() not in change["text"].lower():
            continue
        if item.get("operations") and change["operation"] not in item["operations"]:
            continue
        return item
    return None


def deprecation_findings(old_doc: dict | None, new_doc: dict, where: str, today: dt.date, min_days: int) -> list[Finding]:
    out = []
    old_ops = {k: op for k, _, _, op in operations(old_doc or {})}
    new_keys = {k for k, _, _, _ in operations(new_doc)}
    for key, _, _, op in operations(new_doc):
        if not op.get("deprecated"):
            continue
        sunset, replacement = op.get("x-sunset"), op.get("x-replacement")
        if not sunset:
            out.append(Finding("error", f"{key} is deprecated without a sunset date", where, rule="E-VERSION"))
            continue
        try:
            sunset_date = dt.date.fromisoformat(str(sunset))
        except ValueError:
            out.append(Finding("error", f"{key}: sunset {sunset!r} isn't a date (YYYY-MM-DD)", where, rule="E-VERSION"))
            continue
        if not old_ops.get(key, {}).get("deprecated") and (sunset_date - today).days < min_days:
            out.append(Finding("error", f"{key}: a new deprecation needs at least {min_days} days' notice; the sunset {sunset} is "
                                        f"{(sunset_date - today).days} days away", where, rule="E-VERSION"))
        if not replacement or replacement not in new_keys:
            out.append(Finding("warning", f"{key}: the replacement {replacement!r} isn't an operation in this API", where, rule="E-VERSION"))
        if sunset_date <= today:
            out.append(Finding("warning", f"{key}: its sunset {sunset} has passed; remove it in this major version's next minor release",
                               where, rule="E-VERSION"))
    for key, op in old_ops.items():
        if key in new_keys:
            continue
        sunset = op.get("x-sunset")
        if op.get("deprecated") and sunset and dt.date.fromisoformat(str(sunset)) <= today:
            out.append(Finding("info", f"{key} removed after its sunset ({sunset})", where, rule="E-VERSION"))
    return out


# --- the report -------------------------------------------------------------------------

def _base_version(root: Path, base: str) -> str | None:
    """API_VERSION at the base, or (before version.py existed) the base documents' info.version."""
    text = _git(root, "show", f"{base}:{config()['version_file']}", check=False)
    m = re.search(r'^API_VERSION\s*=\s*"([^"]+)"', text or "", re.M)
    if m:
        return m.group(1)
    for a in apis().values():
        doc = yaml.safe_load(_git(root, "show", f"{base}:{a['spec']}", check=False) or "null") or {}
        if doc.get("info", {}).get("version"):
            return str(doc["info"]["version"])
    return None


def changelog_sections(root: Path) -> dict[str, str]:
    path = root / config()["changelog"]
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^##\s+(\d+\.\d+\.\d+)\b.*$", text, flags=re.M)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def report(root: Path, base: str = "origin/main", use_merge_base: bool = True, oasdiff: str | bool | None = None,
           today: dt.date | None = None) -> dict:
    """oasdiff: a path, None to look on PATH, or False for docflow's own classifier."""
    cfg = config()
    today = today or dt.date.today()
    binary = None if oasdiff is False else (oasdiff or shutil.which("oasdiff"))
    try:
        since = merge_base(root, base) if use_merge_base else base
    except Exception:
        since = base
    head_version = version(root)
    base_version = _base_version(root, since) if since else None
    approved = approvals(root)
    per_api, findings = {}, []
    pending: dict[str, list[str]] = {}
    worst = "none"
    for name, a in apis().items():
        head_text = (root / a["spec"]).read_text(encoding="utf-8") if (root / a["spec"]).is_file() else ""
        base_text = _git(root, "show", f"{since}:{a['spec']}", check=False) if since else ""
        head_doc = yaml.safe_load(head_text) or {}
        base_doc = yaml.safe_load(base_text) if base_text else None
        if head_doc.get("info", {}).get("version") != head_version:
            findings.append(Finding("error", f"{a['spec']} says version {head_doc.get('info', {}).get('version')}, but "
                                             f"{cfg['version_file']} says {head_version}; run the export", a["spec"], rule="E-VERSION"))
        if base_text and base_text == head_text:
            per_api[name] = {"api": name, "changed": False, "changes": [], "required": "none", "engine": None}
            continue
        if not base_text:
            changes = [{"level": "additive", "operation": "", "text": "new API document", "status": None, "source": "docflow"}]
            engine = "docflow"
        elif binary:
            changes, engine = oasdiff_changes(base_text, head_text, binary), "oasdiff"
        else:
            changes, engine = builtin_changes(base_doc, head_doc), "docflow"
        for change in changes:
            approval = approval_for(change, name, approved) if change["level"] == "breaking" else None
            change["approval"] = approval
            if change["level"] == "breaking":
                if approval and str(approval.get("approved_by") or "").strip():
                    change["effective"] = "additive"
                    change["note"] = f"approved correction: {approval.get('reason', '').strip().splitlines()[0] if approval.get('reason') else ''}"
                else:
                    change["effective"] = "breaking"
                    if approval:
                        pending.setdefault(approval.get("id", "?"), []).append(f"{name} {change['operation']}")
                    else:
                        findings.append(Finding("error", f"{name}: breaking change in {change['operation']}: {change['text']}. "
                                                         f"Ship breaking changes as a new major API, or, for a correction, have the API owner "
                                                         f"approve it in {cfg['approvals']}", a["spec"], rule="E-VERSION"))
            else:
                change["effective"] = change["level"]
        # A breaking change that waits for its approval counts as the correction it claims to be
        # for the bump; the missing approval is its own error above.
        levels = [("additive" if c["effective"] == "breaking" and c.get("approval") else c["effective"]) for c in changes] or ["docs"]
        required = BUMP_FOR[max(levels, key=lambda l: LEVELS[l])]
        if not changes:
            required = "patch"  # only prose and examples changed
        findings += deprecation_findings(base_doc, head_doc, a["spec"], today, cfg["versioning"]["min_deprecation_days"])
        per_api[name] = {"api": name, "changed": True, "changes": changes, "required": required, "engine": engine,
                         "counts": {lvl: sum(1 for c in changes if c["level"] == lvl) for lvl in LEVELS}}
        if ORDER.index(required) > ORDER.index(worst):
            worst = required

    for approval_id, where in pending.items():
        findings.append(Finding("error", f"{len(where)} breaking change(s) wait for the API owner's approval `{approval_id}` in "
                                         f"{cfg['approvals']} (G-API1): " + ", ".join(where[:6]) + (" …" if len(where) > 6 else ""),
                                cfg["approvals"], rule="E-VERSION"))
    actual = bump_kind(base_version, head_version) if base_version else "new"
    expected = next_version(base_version, worst) if base_version and worst != "none" else head_version
    if worst != "none" and base_version:
        if actual in ("none", "lower", "invalid"):
            findings.append(Finding("error", f"the contract changed ({worst} change), but the version went from {base_version} to "
                                             f"{head_version}; set API_VERSION = \"{expected}\" in {cfg['version_file']}",
                                    cfg["version_file"], rule="E-VERSION"))
        elif ORDER.index(actual) < ORDER.index(worst):
            findings.append(Finding("error", f"a {worst} change needs a {worst} version bump: {base_version} → {expected}, not {head_version}",
                                    cfg["version_file"], rule="E-VERSION"))
        elif worst == "major" or actual == "major":
            findings.append(Finding("error", "a major version doesn't belong in API v2: release it as a new major API", cfg["version_file"], rule="E-VERSION"))
    elif base_version and actual not in ("none",) and worst == "none":
        findings.append(Finding("warning", f"the version changed ({base_version} → {head_version}) but the contract didn't", cfg["version_file"], rule="E-VERSION"))
    sections = changelog_sections(root)
    if base_version and head_version != base_version and head_version not in sections:
        findings.append(Finding("error", f"the changelog has no section for {head_version}; run `python -m docflow api changelog` and edit the draft",
                                cfg["changelog"], rule="E-VERSION"))
    return {"base": base, "since": since, "base_version": base_version, "version": head_version, "bump": actual,
            "required": worst, "expected": expected, "apis": per_api, "findings": findings,
            "changelog": cfg["changelog"], "has_changelog_section": head_version in sections,
            "approvals": approved, "engine": "oasdiff" if binary else "docflow (install oasdiff for the full rule set)"}


GROUPS = [("breaking", "Breaking changes"), ("additive", "Added"), ("warning", "Changed"), ("docs", "Documentation")]


def changelog_entry(rep: dict, date: dt.date | None = None) -> str:
    """A draft changelog section for the new version, for a writer to edit."""
    date = date or dt.date.today()
    lines = [f"## {rep['version']} ({date.isoformat()})", ""]
    corrections, groups = [], {g: [] for g, _ in GROUPS}
    for name, data in rep["apis"].items():
        title = api(name)["title"]
        for change in data.get("changes") or []:
            text = f"{title}: `{change['operation']}`: {change['text']}" if change["operation"] else f"{title}: {change['text']}"
            if change.get("level") == "breaking" and change.get("effective") == "additive":
                corrections.append(text)
            else:
                groups[change["effective"]].append(text)
        if data.get("changed") and not data.get("changes"):
            groups["docs"].append(f"{title}: descriptions and examples only")
    if corrections:
        lines += ["### Corrections", "", "The contract now describes what the service already returned. Your client doesn't need to change "
                  "unless it was generated from the earlier contract.", ""]
        lines += [f"- {t}" for t in sorted(set(corrections))[:40]] + [""]
    for key, heading in GROUPS:
        items = sorted(set(groups[key]))
        if items:
            lines += [f"### {heading}", ""] + [f"- {t}" for t in items[:60]] + ([f"- … and {len(items) - 60} more"] if len(items) > 60 else []) + [""]
    return "\n".join(lines).rstrip() + "\n"


def markdown(rep: dict) -> str:
    out = [f"### API versioning (E-VERSION)", "",
           f"Version **{rep['base_version'] or '—'} → {rep['version']}** ({rep['bump']}); the changes need **{rep['required']}**"
           + (f" → `{rep['expected']}`" if rep["required"] not in ("none",) else "") + f". Engine: {rep['engine']}.", ""]
    out += ["| API | Changed | Breaking | Additive | Warnings | Needs |", "|---|---|---|---|---|---|"]
    for name, data in rep["apis"].items():
        c = data.get("counts") or {}
        out.append(f"| {api(name)['title']} | {'yes' if data['changed'] else 'no'} | {c.get('breaking', 0)} | {c.get('additive', 0)} | "
                   f"{c.get('warning', 0)} | {data['required']} |")
    return "\n".join(out) + "\n"
