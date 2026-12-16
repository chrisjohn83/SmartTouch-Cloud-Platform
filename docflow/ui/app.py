"""docflow interface: a guided, role-aware web app over the docflow engine.

Run from the repository root:  python -m docflow ui   (http://127.0.0.1:8100)

Every action calls the same functions as the CLI and workflows, and writes the same
files (requests/, briefs/, plans/, maps/, docs/), so work done here is committed and
reviewed through the normal pull-request flow. Jira stories are previewed and exported
(CSV/JSON), not created through the API.

Roles come from the X-Docflow-Role / X-Docflow-User headers that the page sends. They
shape who may do what, but there is no sign-in yet: run it for a trusted team only.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import yaml
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .. import brief as briefs
from .. import channels as channel_out
from .. import coverage, dita, draft, evals, evidence, execute, factcheck, governance, guardrails, impact, maintain, tracks, profiles, reuse, stories, verify
from .. import plan as plans
from .. import requests_store as store
from ..common import Finding, docs_relative, has_errors
from ..rag import RagClient, RagError

STATIC = Path(__file__).parent / "static"
ROOT = Path(os.environ.get("DOCFLOW_ROOT", ".")).resolve()

app = FastAPI(title="docflow", docs_url="/api/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

PERMISSIONS = {
    "edit_request": {"pm", "writer"},
    "stories": {"pm", "writer"},
    "create_brief": {"writer"},
    "edit_brief": {"writer", "sme"},
    "decide_evidence": {"sme"},
    "edit_plan": {"writer"},
    "sign_plan": {"writer", "sme"},
    "draft": {"writer"},
    "channels": {"writer"},
}


# --- helpers ------------------------------------------------------------------

def actor(role: str | None, user: str | None) -> tuple[str, str]:
    role = (role or "").lower()
    if role not in store.ROLES:
        raise HTTPException(400, f"choose a role: {', '.join(store.ROLES)}")
    return role, (user or "").strip() or role


def allow(action: str, role: str) -> None:
    if role not in PERMISSIONS[action]:
        names = " or ".join(store.ROLES[r] for r in sorted(PERMISSIONS[action]))
        raise HTTPException(403, f"Only a {names} can do this.")


def findings_json(findings: list[Finding]) -> list[dict]:
    return [{"level": f.level, "message": f.message, "where": f.where, "rule": f.rule} for f in findings]


def load_request(request_id: str) -> dict:
    try:
        return store.load(ROOT, request_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, f"request {request_id} not found")


def load_brief(key: str) -> tuple[Path, dict]:
    if not re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", key):
        raise HTTPException(400, "bad brief key")
    path = briefs.brief_path(ROOT, key)
    if not path.is_file():
        raise HTTPException(404, f"brief {key} not found")
    return path, briefs.load(path)


def request_for_brief(key: str) -> dict | None:
    for item in store.list_all(ROOT):
        if key in (item.get("briefs") or []):
            return item
    return None


def touch_request(key: str, who: str, role: str, action: str, phase: str | None = None, detail: str = "") -> None:
    item = request_for_brief(key)
    if item:
        store.log(item, who, role, action, detail)
        if phase:
            store.advance(item, phase)
        store.save(ROOT, item)


def rag_url() -> str | None:
    return os.environ.get("RAG_URL") or None


# --- pages and metadata -------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/api/meta")
def meta() -> dict:
    lib = reuse.library(ROOT)
    specs = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "docs/openapi/v2").glob("*.yaml")) if (ROOT / "docs/openapi/v2").is_dir() else []
    return {
        "roles": store.ROLES,
        "phases": store.PHASES,
        "profiles": {name: {"diataxis": p["diataxis"], "dita": dita.topic_type(name), "track": tracks.track_for(name)} for name, p in profiles.all_profiles().items()},
        "tracks": {name: {"name": t["name"], "summary": t["summary"], "profiles": t["profiles"], "style_guide": t["style_guide"]} for name, t in tracks.tracks().items()},
        "attributes": lib.attributes,
        "channels": {n: {"format": c.get("format") or "", "description": c.get("description", "")} for n, c in lib.channels.items()},
        "specs": specs,
        "rag": bool(rag_url()),
        "ai": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "dita_ot": bool(channel_out.dita_command()),
        "repo": ROOT.name,
    }


@app.get("/api/contracts")
def contracts(spec: str) -> list[dict]:
    from ..openapi import load_operations

    path = (ROOT / spec).resolve()
    if not str(path).startswith(str(ROOT)) or not path.is_file():
        raise HTTPException(404, "spec not found")
    return [{"id": op.operation_id, "label": f"{op.method.upper()} {op.path} — {op.summary}"} for op in load_operations(str(path)).values()]


# --- intake -------------------------------------------------------------------

@app.get("/api/requests")
def list_requests() -> list[dict]:
    return [{"id": r["id"], "title": r.get("title"), "phase": r.get("phase"), "updated": r.get("updated"),
             "output_type": (r.get("requirement") or {}).get("output_type"), "stories": len(r.get("stories") or []),
             "track": (r.get("requirement") or {}).get("track") or tracks.track_for((r.get("requirement") or {}).get("output_type")),
             "briefs": r.get("briefs") or []} for r in store.list_all(ROOT)]


def clean_requirement(body: dict) -> dict:
    lines = lambda v: [x.strip() for x in (v if isinstance(v, list) else str(v or "").split("\n")) if str(x).strip()]
    output_type = body.get("output_type") or "user-guide"
    if output_type not in profiles.all_profiles():
        raise HTTPException(400, f"unknown output type {output_type}")
    track = body.get("track") or tracks.track_for(output_type)
    if track not in tracks.tracks():
        raise HTTPException(400, f"unknown track {track}")
    if output_type not in tracks.profiles_for(track):
        raise HTTPException(400, f"{output_type} belongs to the {tracks.tracks()[tracks.track_for(output_type)]['name']} track, not {tracks.tracks()[track]['name']}")
    req = {
        "title": (body.get("title") or "").strip(),
        "track": track,
        "output_type": output_type,
        "product_area": (body.get("product_area") or "").strip(),
        "audience": lines(body.get("audience")) or ["developer"],
        "problem": (body.get("problem") or "").strip(),
        "outcome": (body.get("outcome") or "").strip(),
        "reader_tasks": lines(body.get("reader_tasks")),
        "acceptance_criteria": lines(body.get("acceptance_criteria")),
        "target_release": (body.get("target_release") or "").strip(),
        "due_date": (body.get("due_date") or "").strip(),
        "priority": body.get("priority") or "Medium",
        "sme": (body.get("sme") or "").strip(),
        "sources": [s for s in body.get("sources") or [] if isinstance(s, dict) and s.get("kind")],
        "contract": body.get("contract") or None,
        "conditions": body.get("conditions") or {},
    }
    if not req["title"]:
        raise HTTPException(400, "give the request a title")
    if not req["problem"]:
        raise HTTPException(400, "describe what readers need (the problem)")
    return req


@app.post("/api/requests")
def create_request(body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("edit_request", role)
    return store.create(ROOT, clean_requirement(body), who, role)


@app.get("/api/requests/{request_id}")
def get_request(request_id: str) -> dict:
    return load_request(request_id)


@app.put("/api/requests/{request_id}/requirement")
def update_requirement(request_id: str, body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("edit_request", role)
    item = load_request(request_id)
    item["requirement"] = clean_requirement(body)
    item["title"] = item["requirement"]["title"]
    store.log(item, who, role, "updated the requirement")
    return store.save(ROOT, item)


# --- stories ------------------------------------------------------------------

@app.post("/api/requests/{request_id}/stories/generate")
def generate_stories(request_id: str, x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("stories", role)
    item = load_request(request_id)
    item["epic"], item["stories"] = stories.generate(item["requirement"])
    item["coverage"] = {}
    store.log(item, who, role, "drafted Jira stories", f"{len(item['stories'])} stories")
    store.advance(item, "stories")
    return store.save(ROOT, item)


@app.put("/api/requests/{request_id}/stories")
def save_stories(request_id: str, body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("stories", role)
    item = load_request(request_id)
    keep = {"id", "summary", "type", "as_a", "i_want", "so_that", "dita_type", "slug", "acceptance_criteria",
            "definition_of_done", "verify_question", "labels", "jira_key", "page", "action"}
    cleaned = []
    for i, s in enumerate(body.get("stories") or [], 1):
        story = {k: v for k, v in s.items() if k in keep}
        story["id"] = story.get("id") or f"S{i}"
        if story.get("jira_key") and not re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", story["jira_key"]):
            raise HTTPException(400, f"{story['id']}: Jira key must look like DOCS-12")
        if story.get("page") and not re.fullmatch(r"docs/[A-Za-z0-9/_.-]+\.md", story["page"]):
            raise HTTPException(400, f"{story['id']}: page must be a docs/....md path")
        cleaned.append(story)
    item["stories"] = cleaned
    if body.get("epic"):
        item["epic"].update({k: v for k, v in body["epic"].items() if k in ("summary", "description", "labels")})
    store.log(item, who, role, "edited the stories")
    return store.save(ROOT, item)


@app.get("/api/requests/{request_id}/stories.csv", response_class=PlainTextResponse)
def stories_csv(request_id: str) -> PlainTextResponse:
    item = load_request(request_id)
    return PlainTextResponse(stories.to_csv(item), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{request_id}-jira-stories.csv"'})


@app.get("/api/requests/{request_id}/stories.json")
def stories_json(request_id: str) -> dict:
    return stories.to_json(load_request(request_id))


# --- coverage against RAG -------------------------------------------------------

@app.post("/api/requests/{request_id}/coverage")
def run_coverage(request_id: str, x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    item = load_request(request_id)
    if not item.get("stories"):
        raise HTTPException(400, "draft the stories first")
    item["coverage"] = coverage.check(ROOT, item["stories"], rag_url())
    for story in item["stories"]:
        result = item["coverage"]["stories"].get(story["id"], {})
        if not story.get("page"):
            story["page"] = result.get("suggested_page") or ""
            story["action"] = result.get("suggested_action") or "create"
    counts = {}
    for r in item["coverage"]["stories"].values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    summary = ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
    store.log(item, who, role, "compared the stories with existing docs", f"{summary} (source: {item['coverage']['source']})")
    store.advance(item, "coverage")
    return store.save(ROOT, item)


@app.post("/api/requests/{request_id}/advance")
def advance(request_id: str, body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    """Hand-offs people make explicitly: draft done -> review, review done -> channels."""
    role, who = actor(x_docflow_role, x_docflow_user)
    phase = body.get("phase")
    allowed = {"review": {"writer"}, "channels": {"writer", "sme"}}
    if phase not in allowed:
        raise HTTPException(400, "only the review and channels hand-offs are manual")
    if role not in allowed[phase]:
        raise HTTPException(403, "Only " + " or ".join(store.ROLES[r] for r in sorted(allowed[phase])) + " can do this.")
    item = load_request(request_id)
    store.advance(item, phase)
    store.log(item, who, role, {"review": "sent the draft for review", "channels": "finished review; ready to publish"}[phase])
    return store.save(ROOT, item)


# --- brief, evidence, fact check ------------------------------------------------

def new_page_path(item: dict, story: dict) -> str:
    _, template = plans.template_for(item["requirement"]["output_type"])
    group = re.sub(r"[^a-z0-9]+", "-", (item["requirement"].get("product_area") or item["title"]).lower()).strip("-") or "guide"
    folder = template["ia"]["folder"].replace("{group}", group)
    return f"{folder}/{story.get('slug') or 'page'}.md"


@app.post("/api/requests/{request_id}/stories/{story_id}/brief")
def create_brief(request_id: str, story_id: str, x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("create_brief", role)
    item = load_request(request_id)
    story = next((s for s in item.get("stories") or [] if s["id"] == story_id), None)
    if story is None:
        raise HTTPException(404, "story not found")
    req = item["requirement"]
    key = story.get("jira_key") or f"DRAFT-{int(request_id.split('-')[1]) * 100 + int(story_id.lstrip('S'))}"
    path = briefs.brief_path(ROOT, key)
    if path.exists():
        raise HTTPException(409, f"brief {key} already exists")
    page = story.get("page") or new_page_path(item, story)
    action = "update" if (ROOT / page).is_file() else "create"
    data = briefs.scaffold(key, story["summary"].removeprefix("Docs: "), owner=who, sme=req.get("sme") or "",
                           profile=req["output_type"])
    data.update({
        "product": req.get("product_area") or "SmartTouch",
        "audience": req.get("audience") or ["developer"],
        "user_task": f"{story['i_want'][0].upper() + story['i_want'][1:]} so that {story['so_that'][0].lower() + story['so_that'][1:]}",
        "must_cover": list(story.get("acceptance_criteria") or []),
        "target_release": req.get("target_release") or "TODO",
        "sources": list(req.get("sources") or []),
        "pages": [{"path": page, "action": action}],
        "verify": {"question": story.get("verify_question") or f"How do I {story['i_want']}?", "expected_page": page},
    })
    if req.get("contract") and req["contract"].get("spec") and req["contract"].get("operations"):
        data["contract"] = {"spec": req["contract"]["spec"], "operations": req["contract"]["operations"]}
    rag = None
    if rag_url():
        try:
            rag = RagClient(rag_url())
        except RagError:
            rag = None
    data, notes = evidence.gather(data, ROOT, rag)
    briefs.save(path, data)
    item.setdefault("briefs", []).append(key)
    story["brief"] = key
    store.log(item, who, role, f"created brief {key} and gathered evidence", "; ".join(notes))
    store.advance(item, "brief")
    store.save(ROOT, item)
    return {"key": key, "notes": notes}


@app.get("/api/briefs/{key}")
def get_brief(key: str) -> dict:
    path, data = load_brief(key)
    findings = briefs.validate(data, ROOT, where=path.relative_to(ROOT).as_posix())
    plan_file = plans.plan_path(ROOT, key)
    for page in data.get("pages") or []:
        page["exists"] = (ROOT / page["path"]).is_file()
    return {"brief": data, "findings": findings_json(findings), "factcheck": factcheck.check(data),
            "has_plan": plan_file.is_file(), "request": (request_for_brief(key) or {}).get("id")}


@app.put("/api/briefs/{key}")
def update_brief(key: str, body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    """Writers edit the brief's text fields; SMEs decide evidence and resolve conflicts."""
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("edit_brief", role)
    path, data = load_brief(key)
    changed = []
    if role == "writer":
        for field in ("title", "user_task", "target_release", "owner", "sme"):
            if field in body and body[field] != data.get(field):
                data[field] = body[field]
                changed.append(field)
        for field in ("audience", "must_cover"):
            if field in body:
                data[field] = [x for x in body[field] if str(x).strip()]
                changed.append(field)
        if "verify" in body:
            data["verify"].update({k: v for k, v in body["verify"].items() if k in ("question", "expected_page", "expected_text") and v})
            changed.append("verify")
    if "evidence" in body:
        allow("decide_evidence", role)
        decisions = {e["id"]: e["status"] for e in body["evidence"] if e.get("status") in ("candidate", "approved", "rejected")}
        for e in data.get("evidence") or []:
            if e["id"] in decisions and decisions[e["id"]] != e["status"]:
                e["status"] = decisions[e["id"]]
                changed.append(f"{e['id']}={e['status']}")
    if "add_evidence" in body and body["add_evidence"].get("claim"):
        allow("decide_evidence", role)
        ids = [int(e["id"][1:]) for e in data.get("evidence") or [] if e["id"][1:].isdigit()]
        data.setdefault("evidence", []).append({"id": f"E{max(ids, default=0) + 1}", "source": body["add_evidence"].get("source") or "SME note",
                                                "locator": "", "claim": body["add_evidence"]["claim"], "status": "approved", "found_by": "human"})
        changed.append("added evidence")
    if "conflicts" in body:
        allow("decide_evidence", role)
        for update in body["conflicts"]:
            index = update.get("index")
            if isinstance(index, int) and 0 <= index < len(data.get("conflicts") or []):
                conflict = data["conflicts"][index]
                if update.get("resolution"):
                    conflict["resolution"] = update["resolution"]
                    conflict["status"] = "resolved"
                    changed.append(f"resolved conflict {index + 1}")
    if body.get("status") in ("draft", "ready"):
        allow("decide_evidence", role)
        if body["status"] == "ready":
            problems = [f for f in briefs.validate({**data, "status": "ready"}, ROOT, require_ready=True) if f.level == "error"]
            if problems:
                raise HTTPException(400, "Not ready yet: " + "; ".join(f.message for f in problems[:5]))
        data["status"] = body["status"]
        changed.append(f"status={body['status']}")
    briefs.save(path, data)
    touch_request(key, who, role, f"updated brief {key}", "ia" if data.get("status") == "ready" else None, ", ".join(changed))
    return get_brief(key)


# --- content strategy and IA ----------------------------------------------------

def plan_payload(key: str) -> dict:
    _, brief = load_brief(key)
    path = plans.plan_path(ROOT, key)
    if not path.is_file():
        raise HTTPException(404, "no plan yet")
    data = plans.load(path)
    findings = plans.validate(data, brief, ROOT, where=path.relative_to(ROOT).as_posix())
    return {"plan": data, "findings": findings_json(findings), "ditamap": dita.ditamap(data),
            "nav": plans.nav_snippet(data), "approved": data["review"].get("decision") == "approved"}


@app.post("/api/briefs/{key}/plan")
def create_plan(key: str, body: dict = Body(default={}), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("edit_plan", role)
    _, brief = load_brief(key)
    path = plans.plan_path(ROOT, key)
    if path.exists() and not body.get("regenerate"):
        raise HTTPException(409, "a plan already exists; regenerate discards review edits")
    plans.save(path, plans.generate(brief, ROOT))
    touch_request(key, who, role, f"proposed the content strategy and IA for {key}", "ia")
    return plan_payload(key)


@app.get("/api/briefs/{key}/plan")
def get_plan(key: str) -> dict:
    return plan_payload(key)


@app.put("/api/briefs/{key}/plan")
def update_plan(key: str, body: dict = Body(...), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    path = plans.plan_path(ROOT, key)
    if not path.is_file():
        raise HTTPException(404, "no plan yet")
    data = plans.load(path)
    edits = []
    if "strategy" in body or "pages" in body or "notes" in body or "changes" in body:
        allow("edit_plan", role)
        if data["review"].get("decision") == "approved":
            data["review"]["decision"] = "changes_requested"
            edits.append("reopened the approved plan")
        for field, value in (body.get("strategy") or {}).items():
            if field in data["strategy"] and field not in ("maintenance",):
                data["strategy"][field] = value
                edits.append(f"strategy.{field}")
        if "pages" in body:
            allowed = {"include", "title", "role", "dita_type", "sequence", "purpose", "shortdesc", "outline",
                       "covers", "retrieval_questions", "links_to", "path"}
            by_path = {p["path"]: p for p in data["ia"]["pages"]}
            for update in body["pages"]:
                page = by_path.get(update.get("original_path") or update.get("path"))
                if page:
                    page.update({k: v for k, v in update.items() if k in allowed})
            edits.append("pages")
        if "notes" in body:
            data["review"]["notes"] = body["notes"]
        if body.get("changes"):
            data["review"].setdefault("changes", []).append(body["changes"])
    if "checklist" in body or "sign" in body:
        allow("sign_plan", role)
        for i, done in enumerate(body.get("checklist") or []):
            if i < len(data["review"]["checklist"]):
                data["review"]["checklist"][i]["done"] = bool(done)
        sign = body.get("sign")
        if sign:
            slot = {"writer": "writer", "sme": "sme"}[role]
            data["review"]["reviewers"][slot] = who
            if role == "writer" and body.get("as_content_lead"):
                data["review"]["reviewers"]["content_lead"] = who
            edits.append(f"signed as {slot}")
        reviewers = data["review"]["reviewers"]
        signed = all(reviewers.get(r) and not str(reviewers[r]).startswith("TODO") for r in plans.REVIEW_ROLES)
        if sign and signed and all(c.get("done") for c in data["review"]["checklist"]):
            _, brief = load_brief(key)
            plans.save(path, {**data, "review": {**data["review"], "decision": "approved"}})
            problems = [f for f in plans.validate(plans.load(path), brief, ROOT, require_approved=True) if f.level == "error"]
            if problems:
                plans.save(path, data)
                raise HTTPException(400, "Can't approve yet: " + "; ".join(f.message for f in problems[:5]))
            data["review"]["decision"] = "approved"
            edits.append("approved the plan")
    plans.save(path, data)
    touch_request(key, who, role, f"updated the IA plan for {key}", "draft" if data["review"]["decision"] == "approved" else None,
                  ", ".join(edits))
    return plan_payload(key)


# --- draft ----------------------------------------------------------------------

@app.post("/api/briefs/{key}/start")
def start_drafting(key: str, x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("draft", role)
    brief_file, brief = load_brief(key)
    path = plans.plan_path(ROOT, key)
    if not path.is_file():
        raise HTTPException(400, "propose and approve the IA plan first")
    data = plans.load(path)
    problems = [f for f in plans.validate(data, brief, ROOT, require_approved=True) if f.level == "error"]
    if problems:
        raise HTTPException(400, "The plan is not approved: " + "; ".join(f.message for f in problems[:4]))
    briefs.save(brief_file, plans.sync_brief(data, brief, ROOT))
    plans.fill_missing_links(data)
    plans.save(path, data)
    created = plans.scaffold(data, ROOT)
    map_file = plans.write_map(data, ROOT)
    touch_request(key, who, role, f"started drafting {key}", "draft", f"skeletons: {', '.join(created) or 'none'}")
    return {"created": created, "map": map_file.relative_to(ROOT).as_posix(), "nav": plans.nav_snippet(data),
            "pages": [p["path"] for p in briefs.load(brief_file)["pages"]]}


@app.post("/api/briefs/{key}/draft")
def ai_draft(key: str, body: dict = Body(default={}), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("draft", role)
    brief_file, brief = load_brief(key)
    plan_file = plans.plan_path(ROOT, key)
    plan = plans.load(plan_file) if plan_file.is_file() else None
    if body.get("dry_run") or not os.environ.get("ANTHROPIC_API_KEY"):
        try:
            prompt, notes = draft.build_prompt(brief, ROOT, plan=plan)
        except draft.DraftError as error:
            raise HTTPException(400, str(error))
        return {"mode": "prompt", "prompt": prompt, "guardrails": findings_json(notes),
                "message": "" if body.get("dry_run") else "ANTHROPIC_API_KEY is not set, so here is the exact prompt instead of a draft."}
    try:
        result, provenance = draft.run(brief, ROOT)
    except draft.DraftError as error:
        raise HTTPException(400, {"message": str(error), "guardrails": findings_json(error.findings)})
    brief.setdefault("provenance", []).append(provenance)
    briefs.save(brief_file, brief)
    touch_request(key, who, role, f"generated an AI draft for {key}", "review", provenance["model"])
    return {"mode": "draft", "pages": [p["path"] for p in result["pages"]], "open_questions": result["open_questions"],
            "guardrails": findings_json(result.get("guardrails") or [])}


@app.get("/api/pages")
def read_page(path: str) -> dict:
    target = (ROOT / path).resolve()
    if not str(target).startswith(str(ROOT / "docs")) or target.suffix != ".md" or not target.is_file():
        raise HTTPException(404, "page not found")
    return {"path": path, "text": target.read_text(encoding="utf-8")}


# --- review -----------------------------------------------------------------------

@app.get("/api/briefs/{key}/review")
def review(key: str, judge: bool = False) -> dict:
    _, brief = load_brief(key)
    results = evals.run(brief, ROOT, None, judge=judge and bool(os.environ.get("ANTHROPIC_API_KEY")))
    guard = []
    for page in brief["pages"]:
        target = ROOT / page["path"]
        if target.is_file():
            guard += guardrails.check_page(page["path"], target.read_text(encoding="utf-8"),
                                           evals.previous_version(ROOT, page["path"], None), stage="pr",
                                           profile=brief["profile"], support=evals.support_text(brief, ROOT))
    reuse_problems = []
    for page in brief["pages"]:
        target = ROOT / page["path"]
        if target.is_file():
            reuse_problems += [{"where": p.where, "message": p.message} for p in reuse.check_text(target.read_text(encoding="utf-8"), ROOT, page["path"])]
    return {"evals": evals.to_json(brief, results)["evals"], "guardrails": findings_json(guard),
            "blocking": has_errors(guard) or bool(reuse_problems), "reuse": reuse_problems}


# --- docs impact and executable examples ------------------------------------------------

def _default_base() -> str:
    for ref in ("origin/main", "main", "origin/master", "master"):
        if subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=ROOT, capture_output=True).returncode == 0:
            return ref
    return "HEAD"


@app.get("/api/impact")
def docs_impact(base: str | None = None) -> dict:
    """Pages to review for the changes in this working copy, measured from its merge base with main."""
    ref = base or _default_base()
    if not re.fullmatch(r"[\w./~^-]+", ref):
        raise HTTPException(400, "bad base ref")
    try:
        since = impact.merge_base(ROOT, ref)
        report = impact.analyse(ROOT, since, None)
    except RuntimeError as error:
        raise HTTPException(400, str(error))
    return {"base": ref, **report}


@app.post("/api/briefs/{key}/exec")
def run_examples(key: str, x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    """Run the brief's pages' examples on this machine (API pages against a fresh reference service)."""
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("draft", role)
    _, brief = load_brief(key)
    pages = [p["path"] for p in brief["pages"] if (ROOT / p["path"]).is_file()]
    try:
        report = execute.run(ROOT, pages, "all", start_services=True)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        raise HTTPException(400, f"Could not start the reference service: {error}")
    return report


# --- channels and verify ------------------------------------------------------------

@app.post("/api/channels/{channel}/export")
def export_channel(channel: str, body: dict = Body(default={}), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    allow("channels", role)
    try:
        result = channel_out.export(ROOT, channel)
    except reuse.ReuseError as error:
        raise HTTPException(400, str(error))
    payload = {"channel": channel, "pages": result.pages, "format": result.format, "maps": result.maps,
               "report": sorted(set(result.report)), "outputs": []}
    if result.format and body.get("build"):
        if not channel_out.dita_command():
            raise HTTPException(400, "DITA-OT is not installed here; set DITA_HOME, or use the Docflow channels workflow")
        dest = ROOT / "build" / "output" / channel
        code, output = channel_out.build(result, body.get("map") or "site.ditamap", dest)
        payload["build"] = {"ok": code == 0, "log": "\n".join(l for l in output.splitlines() if "Picked up" not in l)[-4000:]}
        if code == 0:
            payload["outputs"] = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.suffix in (".pdf", ".html") and p.is_file())[:200]
    if body.get("request"):
        try:
            item = store.load(ROOT, body["request"])
            store.log(item, who, role, f"exported the {channel} channel")
            store.advance(item, "channels")
            store.save(ROOT, item)
        except (FileNotFoundError, ValueError):
            pass
    return payload


@app.get("/api/outputs/{channel}/{path:path}")
def output_file(channel: str, path: str) -> FileResponse:
    base = (ROOT / "build" / "output" / channel).resolve()
    target = (base / path).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(target)


@app.post("/api/briefs/{key}/verify")
def verify_brief(key: str, body: dict = Body(default={}), x_docflow_role: str = Header(None), x_docflow_user: str = Header(None)) -> dict:
    role, who = actor(x_docflow_role, x_docflow_user)
    _, brief = load_brief(key)
    site_url = body.get("site_url") or os.environ.get("DOCS_SITE_URL") or str(channel_out.mkdocs_config(ROOT).get("site_url") or "")
    findings, urls = verify.check_live(brief, site_url, attempts=1, wait=0)
    rag_result = {}
    if rag_url():
        try:
            rag_findings, rag_result = verify.check_citation(brief, RagClient(rag_url()))
            findings += rag_findings
        except RagError as error:
            findings.append(Finding("warning", str(error)))
    else:
        findings.append(Finding("warning", "RAG_URL is not set, so the citation check was skipped"))
    ok = not has_errors(findings)
    touch_request(key, who, role, f"verified {key}: {'passed' if ok else 'failed'}", "verify" if ok else None)
    return {"ok": ok, "urls": urls, "rag": rag_result, "findings": findings_json(findings)}


# --- governance ---------------------------------------------------------------------

@app.get("/api/governance")
def governance_model() -> dict:
    return governance.model(PERMISSIONS, store.ROLES, ROOT)


@app.post("/api/governance/golden")
def governance_golden() -> dict:
    return governance.run_golden()


@app.get("/api/requests/{request_id}/governance")
def request_governance(request_id: str) -> dict:
    item = load_request(request_id)
    briefs_by_key, plans_by_key = {}, {}
    for key in item.get("briefs") or []:
        path = ROOT / "briefs" / f"{key}.yaml"
        if path.is_file():
            briefs_by_key[key] = yaml.safe_load(path.read_text(encoding="utf-8"))
            plan_path = ROOT / "plans" / f"{key}.yaml"
            plans_by_key[key] = yaml.safe_load(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else None
    return governance.request_status(item, briefs_by_key, plans_by_key)


@app.get("/api/git")
def git_status() -> dict:
    try:
        out = subprocess.run(["git", "status", "--porcelain", "--", "requests", "briefs", "plans", "maps", "docs"],
                             cwd=ROOT, capture_output=True, text=True, timeout=20).stdout
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return {"branch": "", "changes": []}
    return {"branch": branch, "changes": [{"status": l[:2].strip(), "path": l[3:]} for l in out.splitlines() if l.strip()]}


@app.get("/api/library")
def library() -> dict:
    lib = reuse.library(ROOT)
    folder = ROOT / reuse.REUSE_DIR / "snippets"
    snippets = []
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        sections = re.findall(r"--8<--\s+\[start:([\w.-]+)\]", path.read_text(encoding="utf-8"))
        snippets.append({"name": path.name, "sections": sections})
    return {"keys": lib.keys, "snippets": snippets, "attributes": lib.attributes}


# --- the API docs framework's own interface (/api-docs) -------------------------------
from .api_docs import router as api_docs_router  # noqa: E402  (needs the helpers above)

app.include_router(api_docs_router)
