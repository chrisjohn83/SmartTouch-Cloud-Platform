"""The API docs framework's interface: /api-docs and its /api/apidocs endpoints.

Same engine, roles, and repository as the General docs interface; its own phases (contract,
reference, grounding, Google style, playground data, guides, versioning, review, publish)
and its own governance view. Everything it writes is a file in Git: reviews.yaml,
approvals.yaml, and, when a writer records examples, the example files.
"""
from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import HTMLResponse

from .. import requests_store as store
from ..apidocs import api as api_cfg
from ..apidocs import apis, config, contract, framework, ground, guides, playground, reviews, version, versioning
from . import app as core
from .app import STATIC, actor, findings_json, rag_url

router = APIRouter()

API_PERMISSIONS = {
    "run_examples": {"writer"},
    "review": {"writer", "sme"},
    "approve_change": {"sme"},
    "start_request": {"pm", "writer"},
}
REF = re.compile(r"^[\w./~^-]+$")


def _allow(action: str, role: str) -> None:
    if role not in API_PERMISSIONS[action]:
        names = " or ".join(store.ROLES[r] for r in sorted(API_PERMISSIONS[action]))
        raise HTTPException(403, f"Only a {names} can do this.")


def _api(name: str) -> dict:
    if name not in apis():
        raise HTTPException(404, f"unknown API {name}")
    return api_cfg(name)


def _oasdiff() -> str | None:
    return shutil.which("oasdiff")


@router.get("/api-docs", response_class=HTMLResponse)
def page() -> str:
    return (STATIC / "api.html").read_text(encoding="utf-8")


@router.get("/api/apidocs/overview")
def overview() -> dict:
    out = []
    for name, a in apis().items():
        rep = contract.report(core.ROOT, name)
        ex = playground.check_static(core.ROOT, name)
        rv = reviews.state(core.ROOT, name)
        out.append({"name": name, "title": a["title"], "spec": a["spec"], "version": rep["version"], "totals": rep["totals"],
                    "reference": rep["score"], "examples": ex["score"], "reviews": rv["counts"],
                    "errors": sum(1 for f in rep["findings"] + ex["findings"] if f.level == "error")})
    return {"version": version(core.ROOT), "apis": out, "phases": framework.PHASES, "repo": core.ROOT.name,
            "doc_types": {k: {"title": v["title"], "purpose": v.get("purpose", "")} for k, v in config()["doc_types"].items()},
            "oasdiff": bool(_oasdiff()), "rag": "RAG index" if rag_url() else "local index of the published pages"}


@router.get("/api/apidocs/governance")
def governance_view() -> dict:
    view = framework.governance_view(core.ROOT)
    view["permissions"] = {k: sorted(v) for k, v in API_PERMISSIONS.items()}
    return view


@router.get("/api/apidocs/{name}/contract")
def contract_view(name: str) -> dict:
    a = _api(name)
    rep = contract.report(core.ROOT, name)
    rep["findings"] = findings_json(rep["findings"])
    for op in rep["operations"]:
        op["findings"] = findings_json(op["findings"])
    rep["overlay_exists"] = (core.ROOT / a["overlay"]).is_file()
    return rep


@router.get("/api/apidocs/{name}/grounding")
def grounding_view(name: str) -> dict:
    _api(name)
    g = ground.ground(core.ROOT, name, rag_url(), reviews.reviewed_keys(core.ROOT, name))
    g["findings"] = findings_json(g["findings"])
    return g


@router.get("/api/apidocs/{name}/style")
def style_view(name: str) -> dict:
    _api(name)
    s = ground.style_check(core.ROOT, name)
    s["findings"] = findings_json(s["findings"])
    return s


@router.get("/api/apidocs/{name}/playground")
def playground_view(name: str) -> dict:
    a = _api(name)
    s = playground.check_static(core.ROOT, name)
    s["findings"] = findings_json(s["findings"] + playground.playground_html_problems(core.ROOT, name))
    s["files"] = {k: a[k] for k in ("examples", "asset", "playground_html", "playground_page")}
    s["base_url"], s["token"] = config()["base_url"], config()["token"]
    return s


@router.post("/api/apidocs/{name}/playground/run")
def playground_run(name: str, body: dict = Body(default={}), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, _ = actor(x_docflow_role, x_docflow_user)
    _allow("run_examples", role)
    _api(name)
    try:
        # Each run gets its own fresh sandbox, as in CI: every API's steps, in order.
        result = playground.run(core.ROOT, None, start_services=True, record=bool(body.get("record")))
    except RuntimeError as error:
        raise HTTPException(409, f"Couldn't start a fresh sandbox on port 8090: {str(error).splitlines()[0]}. "
                                 "If the reference service is already running, stop it and try again.")
    r = result[name]
    r["findings"] = findings_json(r["findings"])
    r["others"] = {k: {"passed": v["passed"], "total": v["total"]} for k, v in result.items() if k != name}
    r["recorded"] = bool(body.get("record"))
    return r


@router.get("/api/apidocs/guides")
def guides_view() -> dict:
    rep = guides.report(core.ROOT)
    rep["findings"] = findings_json(rep["findings"])
    return rep


@router.post("/api/apidocs/guides/request")
def guides_request(body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    """Start a docflow request (API track) for a usage guide that covers the given operations."""
    role, who = actor(x_docflow_role, x_docflow_user)
    _allow("start_request", role)
    keys = [k for k in body.get("operations") or [] if isinstance(k, str)]
    if not keys:
        raise HTTPException(400, "choose at least one operation")
    summaries = {}
    for name in apis():
        for key, _, _, op in contract.operations(contract.spec(core.ROOT, name)):
            summaries[key] = (op.get("summary") or key, api_cfg(name)["spec"])
    unknown = [k for k in keys if k not in summaries]
    if unknown:
        raise HTTPException(400, f"unknown operations: {', '.join(unknown)}")
    title = body.get("title") or f"Usage guide: {', '.join(summaries[k][0].lower() for k in keys[:3])}"
    requirement = {
        "title": title[:120], "track": "api", "output_type": "api-how-to", "product_area": "Platform API v2",
        "audience": ["developer"],
        "problem": "Developers have no guide that shows how to use " + ", ".join(f"`{k}`" for k in keys) + " together for a real task.",
        "outcome": "A developer completes the task on the sandbox, using only the guide and the reference.",
        "reader_tasks": [summaries[k][0] for k in keys],
        "acceptance_criteria": [f"The guide shows a working `{k}` request and its expected response" for k in keys]
                               + ["Every example runs on a fresh sandbox (E-EXEC)"],
        "priority": "Medium", "sources": [{"kind": "openapi", "path": summaries[keys[0]][1]}],
        "contract": summaries[keys[0]][1], "conditions": {},
    }
    item = store.create(core.ROOT, requirement, who, role)
    return {"id": item["id"], "title": item["requirement"]["title"]}


@router.get("/api/apidocs/version")
def version_view(base: str = "origin/main", merge_base: bool = True) -> dict:
    if not REF.match(base):
        raise HTTPException(400, "bad ref")
    try:
        rep = versioning.report(core.ROOT, base, merge_base, _oasdiff())
    except Exception as error:  # an unknown ref, no git history
        raise HTTPException(400, f"Couldn't compare with {base}: {str(error).splitlines()[0]}")
    rep["findings"] = findings_json(rep["findings"])
    rep["draft"] = versioning.changelog_entry(rep)
    rep["policy"] = {**config()["versioning"], "page": config()["policy_page"], "version_file": config()["version_file"],
                     "approvals_file": config()["approvals"]}
    for data in rep["apis"].values():
        for change in data.get("changes") or []:
            approval = change.get("approval")
            change["approval"] = {"id": approval.get("id"), "approved_by": approval.get("approved_by")} if approval else None
    return rep


def _set_field(block: str, field: str, value: str) -> str:
    line = f'  {field}: "{value}"'
    if re.search(rf"^\s+{field}:.*$", block, re.M):
        return re.sub(rf"^\s+{field}:.*$", line, block, count=1, flags=re.M)
    return block.rstrip("\n") + "\n" + line + "\n"


@router.post("/api/apidocs/approvals/{approval_id}/approve")
def approve(approval_id: str, x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    """The API owner approves a recorded correction (G-API1). Edits approvals.yaml in place."""
    role, who = actor(x_docflow_role, x_docflow_user)
    _allow("approve_change", role)
    if not re.fullmatch(r"[\w.-]+", approval_id):
        raise HTTPException(400, "bad approval id")
    if who == role:
        raise HTTPException(400, "Type your name first: the approval records who approved it.")
    path = core.ROOT / config()["approvals"]
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    match = re.search(rf"^- id: {re.escape(approval_id)}\s*$.*?(?=^- id: |\Z)", text, re.M | re.S)
    if not match:
        raise HTTPException(404, f"no approval {approval_id} in {config()['approvals']}")
    block = _set_field(_set_field(match.group(0), "approved_by", who), "date", dt.date.today().isoformat())
    path.write_text(text[:match.start()] + block + text[match.end():], encoding="utf-8", newline="\n")
    return {"id": approval_id, "approved_by": who}


@router.get("/api/apidocs/{name}/reviews")
def reviews_view(name: str) -> dict:
    _api(name)
    state = reviews.state(core.ROOT, name)
    g = ground.ground(core.ROOT, name, rag_url(), reviews.reviewed_keys(core.ROOT, name))
    by_key: dict[str, list[dict]] = {}
    for s in g["sentences"]:
        if s["status"] in ("needs-sme", "sme-approved", "unsupported") and s.get("key"):
            by_key.setdefault(s["key"], []).append({"sentence": s["sentence"], "status": s["status"], "where": s["where"]})
    rep = contract.report(core.ROOT, name)
    ops = {o["key"]: o for o in rep["operations"]}
    for o in state["operations"]:
        o["to_confirm"] = by_key.get(o["key"], [])
        op = ops.get(o["key"]) or {}
        o["description"] = op.get("description", "")
        o["declared_errors"] = op.get("declared_errors", [])
        o["parameters"] = op.get("parameters", [])
    return state


@router.put("/api/apidocs/{name}/reviews")
def reviews_save(name: str, body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    _allow("review", role)
    _api(name)
    try:
        return reviews.record(core.ROOT, name, str(body.get("key") or ""), body.get("answers") or {}, who, role, str(body.get("notes") or ""))
    except KeyError as error:
        raise HTTPException(404, str(error))
    except PermissionError as error:
        raise HTTPException(403, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))


@router.get("/api/apidocs/publish")
def publish_view() -> dict:
    cfg = config()
    proc = subprocess.run([sys.executable, "scripts/export_openapi.py", "--check"], cwd=core.ROOT / cfg["export_cwd"],
                          capture_output=True, text=True, timeout=120)
    outputs = []
    nav = guides._nav_pages(core.ROOT)
    for name, a in apis().items():
        spec_text = (core.ROOT / a["spec"]).read_text(encoding="utf-8") if (core.ROOT / a["spec"]).is_file() else ""
        asset_text = (core.ROOT / a["asset"]).read_text(encoding="utf-8") if (core.ROOT / a["asset"]).is_file() else ""
        html = core.ROOT / a["reference_html"]
        outputs.append({
            "name": name, "title": a["title"],
            "items": [
                {"what": "OpenAPI document", "path": a["spec"], "ok": bool(spec_text), "note": "code + docs layer"},
                {"what": "Playground copy", "path": a["asset"], "ok": asset_text == spec_text, "note": "same as the document" if asset_text == spec_text else "differs: run the export"},
                {"what": "Reference (read-only)", "path": a["reference_html"],
                 "ok": html.is_file() and Path(a["asset"]).name in html.read_text(encoding="utf-8"),
                 "note": "loads the playground copy when it opens" if html.is_file() and Path(a["asset"]).name in html.read_text(encoding="utf-8")
                         else "doesn't load this API's contract"},
                {"what": "Scalar playground", "path": a["playground_html"],
                 "ok": not [f for f in playground.playground_html_problems(core.ROOT, name) if f.level == "error"],
                 "note": "token filled in" if cfg["token"] in (core.ROOT / a["playground_html"]).read_text(encoding="utf-8") else "token not filled in"},
                {"what": "Reference page", "path": a["reference_page"], "ok": a["reference_page"] in nav, "note": "in the site navigation" if a["reference_page"] in nav else "not in the navigation"},
                {"what": "Playground page", "path": a["playground_page"], "ok": a["playground_page"] in nav, "note": "in the site navigation" if a["playground_page"] in nav else "not in the navigation"},
            ]})
    changelog = core.ROOT / cfg["changelog"]
    return {"export": {"ok": proc.returncode == 0, "output": (proc.stdout + proc.stderr).strip()[-2000:]},
            "outputs": outputs, "changelog": {"path": cfg["changelog"], "exists": changelog.is_file(), "in_nav": cfg["changelog"] in nav},
            "policy": {"path": cfg["policy_page"], "exists": (core.ROOT / cfg["policy_page"]).is_file()},
            "version": version(core.ROOT)}
