"""Load, validate, scaffold, and save documentation briefs (briefs/<JIRA-KEY>.yaml)."""
from __future__ import annotations

import json
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from . import profiles
from .common import PACKAGE_DIR, Finding
from .openapi import load_operations

BRIEFS_DIR = "briefs"
SCHEMA = json.loads((PACKAGE_DIR / "brief_schema.json").read_text(encoding="utf-8"))


class _Dumper(yaml.SafeDumper):
    pass


def _str_presenter(dumper, data):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_presenter)


def brief_path(root: Path, key: str) -> Path:
    return root / BRIEFS_DIR / f"{key}.yaml"


def load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a YAML mapping")
    return data


def save(path: Path, brief: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    order = list(SCHEMA["properties"])
    brief = {k: brief[k] for k in sorted(brief, key=lambda k: order.index(k) if k in order else len(order))}
    text = yaml.dump(brief, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)
    path.write_text(text, encoding="utf-8")


def scaffold(key: str, title: str, owner: str = "", sme: str = "", jira_url: str = "", profile: str = "user-guide") -> dict:
    profiles.get(profile)  # fail early on a typo
    brief = {
        "id": key,
        "title": title,
        "status": "draft",
        "profile": profile,
        "owner": owner or "TODO-writer",
        "sme": sme or "TODO-sme",
        "audience": ["developer"],
        "user_task": "TODO: describe what the reader is trying to get done",
        "must_cover": [],
        "target_release": "TODO",
        "sources": [],
        "pages": [{"path": "docs/TODO.md", "action": "create"}],
        "evidence": [],
        "conflicts": [],
        "verify": {"question": "TODO: a question the published page should answer", "expected_page": "docs/TODO.md"},
    }
    if jira_url:
        brief["jira"] = jira_url
    return brief


def validate(brief: dict, root: Path, *, require_ready: bool = False, where: str = "") -> list[Finding]:
    findings: list[Finding] = []
    for err in sorted(Draft202012Validator(SCHEMA).iter_errors(brief), key=lambda e: list(e.path)):
        loc = "/".join(str(p) for p in err.path) or "(root)"
        findings.append(Finding("error", f"schema: {loc}: {err.message}", where))
    if any(f.level == "error" for f in findings):
        return findings  # semantic checks assume a well-formed brief

    if where and Path(where).stem != brief["id"]:
        findings.append(Finding("error", f"file name must match id `{brief['id']}`", where))

    try:
        profile = profiles.get(brief["profile"])
    except KeyError as error:
        findings.append(Finding("error", str(error), where))
        return findings
    if brief["profile"] in profiles.API_PROFILES and not brief.get("contract"):
        findings.append(Finding("error", f"profile `{brief['profile']}` needs a `contract` (OpenAPI spec and operations)", where))
    if profile.get("steps") and brief.get("doc_type") in ("reference", "explanation"):
        findings.append(Finding("warning", f"doc_type `{brief['doc_type']}` conflicts with the procedural profile `{brief['profile']}`", where))

    from .guardrails import config as guardrail_config  # local import: guardrails imports common only
    limit = guardrail_config()["limits"]["max_pages_per_brief"]
    if len(brief["pages"]) > limit:
        findings.append(Finding("error", f"{len(brief['pages'])} pages; split briefs larger than {limit} pages", where))

    for source in brief.get("sources") or []:
        if source["kind"] == "file":
            if not source.get("path"):
                findings.append(Finding("error", "file source needs a `path`", where))
            elif not (root / source["path"]).is_file():
                findings.append(Finding("error", f"source file not found: {source['path']}", where))
        elif source["kind"] == "note" and not source.get("text"):
            findings.append(Finding("error", "note source needs `text`", where))
        elif source["kind"] in ("jira", "url") and not source.get("summary"):
            findings.append(Finding("warning", f"{source['kind']} source has no `summary`, so it adds no evidence", where))

    for field in ("owner", "sme", "user_task", "target_release"):
        if str(brief.get(field, "")).startswith("TODO"):
            findings.append(Finding("error" if require_ready else "warning", f"`{field}` is still a placeholder", where))

    page_paths = set()
    for page in brief["pages"]:
        path = root / page["path"]
        page_paths.add(page["path"])
        if page["action"] == "update" and not path.is_file():
            findings.append(Finding("error", f"page to update does not exist: {page['path']}", where))
        if page["action"] == "create" and path.is_file():
            findings.append(Finding("warning", f"page marked create already exists: {page['path']}", where))

    contract = brief.get("contract")
    if contract:
        spec = root / contract["spec"]
        if not spec.is_file():
            findings.append(Finding("error", f"contract spec not found: {contract['spec']}", where))
        else:
            known = load_operations(str(spec))
            for op in contract["operations"]:
                if op not in known:
                    findings.append(Finding("error", f"operation `{op}` is not in {contract['spec']}", where))

    evidence = brief.get("evidence") or []
    ids = [e["id"] for e in evidence]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        findings.append(Finding("error", f"duplicate evidence id {dup}", where))
    for conflict in brief.get("conflicts") or []:
        for ref in conflict.get("evidence") or []:
            if ref not in ids:
                findings.append(Finding("error", f"conflict refers to unknown evidence {ref}", where))
        if conflict["status"] == "resolved" and not conflict.get("resolution"):
            findings.append(Finding("error", f"resolved conflict needs a resolution: {conflict['description'][:60]}", where))

    expected = brief["verify"]["expected_page"]
    if expected not in page_paths and not (root / expected).is_file():
        findings.append(Finding("error", f"verify.expected_page is neither in pages nor on disk: {expected}", where))

    from .maintain import is_published  # local import avoids a cycle at module load
    try:
        if not is_published(root, expected):
            findings.append(Finding("warning", f"{expected} is excluded from the site in mkdocs.yml, so post-publish verification will fail", where))
    except Exception:
        pass

    if brief["status"] == "ready" or require_ready:
        if not brief.get("must_cover"):
            findings.append(Finding("warning", "no `must_cover` acceptance criteria; the coverage eval will have nothing to check", where))
        open_conflicts = [c for c in brief.get("conflicts") or [] if c["status"] == "open"]
        if open_conflicts:
            findings.append(Finding("error", f"{len(open_conflicts)} open conflict(s); resolve before the brief is ready", where))
        if not any(e["status"] == "approved" for e in evidence):
            findings.append(Finding("error", "no approved evidence; the SME must approve at least one item", where))
        pending = [e["id"] for e in evidence if e["status"] == "candidate"]
        if pending:
            findings.append(Finding("warning", f"candidate evidence not yet reviewed: {', '.join(pending)} (ignored by the drafter)", where))
        if brief["status"] != "ready" and require_ready:
            findings.append(Finding("error", "brief status must be `ready`", where))
    return findings


def find_briefs(root: Path) -> list[Path]:
    directory = root / BRIEFS_DIR
    return sorted(p for p in directory.glob("*.yaml")) if directory.is_dir() else []


def briefs_touching(root: Path, files: list[str], pages_only: bool = False) -> list[Path]:
    """Briefs that were changed, or whose pages were changed, in `files`.

    With pages_only, a change to the brief file alone does not count (used after publishing,
    so merging a brief does not trigger verification of pages that were not drafted yet).
    """
    touched = []
    changed = set(files)
    for path in find_briefs(root):
        rel = path.relative_to(root).as_posix()
        try:
            brief = load(path)
        except Exception:
            continue
        pages = {p.get("path") for p in brief.get("pages") or [] if isinstance(p, dict)}
        if (pages & changed) or (rel in changed and not pages_only):
            touched.append(path)
    return touched
