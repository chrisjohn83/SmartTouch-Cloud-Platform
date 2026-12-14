"""docflow interface: the API behind each phase, with role rules, on a throwaway repo."""
import csv
import io
import subprocess
from pathlib import Path

import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from docflow import reuse  # noqa: E402
from docflow.ui import app as ui  # noqa: E402

PM = {"X-Docflow-Role": "pm", "X-Docflow-User": "priya"}
WRITER = {"X-Docflow-Role": "writer", "X-Docflow-User": "chris"}
SME = {"X-Docflow-Role": "sme", "X-Docflow-User": "sam"}
PAGE = """---
owner: dx
ai-retrieval-questions: ["How do I run the API locally?"]
---
# Run the API locally

Run the V2 API on your machine.

## Prerequisites

- Python 3.12

## Steps

1. Start the API with uvicorn on port 8090.
2. Open the health endpoint.

## Verify the result

The health endpoint returns ok.
"""


@pytest.fixture()
def client(tmp_path, monkeypatch):
    reuse.clear_cache()
    (tmp_path / "docs/guide").mkdir(parents=True)
    (tmp_path / "docs/guide/run-api.md").write_text(PAGE)
    (tmp_path / "docs/guide/index.md").write_text("# Guide\n\nLocal development.\n")
    (tmp_path / "docs/_reuse").mkdir()
    (tmp_path / "docs/_reuse/keys.yml").write_text(yaml.safe_dump({"api": {"v2": {"port": "8090"}}}))
    (tmp_path / "docs/_reuse/channels.yml").write_text(yaml.safe_dump({"attributes": {"audience": ["internal"]},
                                                                        "channels": {"web": {}, "rag": {}, "html5": {"format": "html5"}}}))
    (tmp_path / "README.md").write_text("# Svc\n\n## Run locally\n\npython -m uvicorn app.main:app --port 8090\n")
    (tmp_path / "mkdocs.yml").write_text("site_name: T\nsite_url: https://example.invalid/T\nexclude_docs: |\n  _reuse/\nnav:\n  - Guide:\n    - guide/index.md\n    - guide/run-api.md\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], cwd=tmp_path, check=True)
    monkeypatch.setattr(ui, "ROOT", tmp_path)
    monkeypatch.delenv("RAG_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    yield TestClient(ui.app)
    reuse.clear_cache()


REQUIREMENT = {
    "title": "Run the API locally", "output_type": "user-guide", "product_area": "local API",
    "problem": "Developers need to run the V2 API locally.", "outcome": "I can test requests on my machine",
    "reader_tasks": ["Run the API locally"], "acceptance_criteria": ["Start the API with uvicorn on port 8090"],
    "target_release": "2.1", "sme": "sam", "sources": [{"kind": "file", "path": "README.md", "locator": "Run locally"}],
}


def test_role_is_required_and_enforced(client):
    assert client.post("/api/requests", json=REQUIREMENT).status_code == 400
    assert client.post("/api/requests", json=REQUIREMENT, headers=SME).status_code == 403
    assert client.post("/api/requests", json={**REQUIREMENT, "problem": ""}, headers=PM).status_code == 400


def test_full_flow_through_every_phase(client):
    item = client.post("/api/requests", json=REQUIREMENT, headers=PM).json()
    rid = item["id"]
    assert rid == "REQ-1" and item["phase"] == "intake"

    item = client.post(f"/api/requests/{rid}/stories/generate", headers=PM).json()
    story = item["stories"][0]
    assert story["so_that"] == "I can test requests on my machine"
    assert "Start the API with uvicorn on port 8090" in story["acceptance_criteria"]

    rows = list(csv.reader(io.StringIO(client.get(f"/api/requests/{rid}/stories.csv").text)))
    assert rows[0][:4] == ["Issue Id", "Parent Id", "Issue Type", "Summary"]
    assert rows[1][2] == "Epic" and rows[2][1] == "1" and "h3. Acceptance criteria" in rows[2][4]

    item = client.post(f"/api/requests/{rid}/coverage", headers=PM).json()
    result = item["coverage"]["stories"][story["id"]]
    assert item["coverage"]["source"] == "local"
    assert result["status"] in ("covered", "partial") and result["suggested_page"] == "docs/guide/run-api.md"
    assert item["stories"][0]["page"] == "docs/guide/run-api.md"

    assert client.post(f"/api/requests/{rid}/stories/{story['id']}/brief", headers=PM).status_code == 403
    key = client.post(f"/api/requests/{rid}/stories/{story['id']}/brief", headers=WRITER).json()["key"]
    assert key == "DRAFT-101"
    brief = client.get(f"/api/briefs/{key}").json()
    assert brief["brief"]["pages"] == [{"path": "docs/guide/run-api.md", "action": "update", "exists": True}]
    assert brief["factcheck"]["counts"]["pending"] == 1

    evidence = [{"id": e["id"], "status": "approved"} for e in brief["brief"]["evidence"]]
    assert client.put(f"/api/briefs/{key}", json={"evidence": evidence}, headers=WRITER).status_code == 403
    brief = client.put(f"/api/briefs/{key}", json={"evidence": evidence}, headers=SME).json()
    assert brief["factcheck"]["counts"]["supported"] == 1
    assert client.put(f"/api/briefs/{key}", json={"status": "ready"}, headers=SME).json()["brief"]["status"] == "ready"

    plan = client.post(f"/api/briefs/{key}/plan", json={}, headers=WRITER).json()
    assert plan["plan"]["review"]["reviewers"] == {"content_lead": "", "writer": "", "sme": ""}
    assert plan["plan"]["review"]["assigned"]["sme"] == "sam"
    n = len(plan["plan"]["review"]["checklist"])
    assert client.post(f"/api/briefs/{key}/start", headers=WRITER).status_code == 400  # not approved yet
    plan = client.put(f"/api/briefs/{key}/plan", json={"checklist": [True] * n, "sign": True, "as_content_lead": True}, headers=WRITER).json()
    assert not plan["approved"]  # the SME has not signed
    plan = client.put(f"/api/briefs/{key}/plan", json={"checklist": [True] * n, "sign": True}, headers=SME).json()
    assert plan["approved"]
    assert plan["plan"]["review"]["reviewers"] == {"content_lead": "chris", "writer": "chris", "sme": "sam"}

    started = client.post(f"/api/briefs/{key}/start", headers=WRITER).json()
    assert started["map"] == f"maps/{key}.ditamap" and "nav:" in started["nav"]
    prompt = client.post(f"/api/briefs/{key}/draft", json={}, headers=WRITER).json()
    assert prompt["mode"] == "prompt" and "ANTHROPIC_API_KEY" in prompt["message"]

    review = client.get(f"/api/briefs/{key}/review").json()
    assert {e["id"] for e in review["evals"]} >= {"E-STRUCTURE", "E-DITA", "E-REUSE", "E-OUTLINE"}
    assert review["blocking"] is False
    assert client.post(f"/api/requests/{rid}/advance", json={"phase": "review"}, headers=SME).status_code == 403
    client.post(f"/api/requests/{rid}/advance", json={"phase": "review"}, headers=WRITER)
    client.post(f"/api/requests/{rid}/advance", json={"phase": "channels"}, headers=SME)

    exported = client.post("/api/channels/html5/export", json={"request": rid}, headers=WRITER).json()
    assert exported["pages"] == 2 and "site.ditamap" in exported["maps"]
    assert client.post("/api/channels/nope/export", json={}, headers=WRITER).status_code == 400

    item = client.get(f"/api/requests/{rid}").json()
    assert item["phase"] == "channels"
    actions = [a["action"] for a in item["activity"]]
    assert actions[0] == "created the request" and "finished review; ready to publish" in actions
    changes = {c["path"] for c in client.get("/api/git").json()["changes"]}
    assert {"requests/", "briefs/", "plans/", "maps/"} <= changes


def test_stories_validation_and_page_reads_are_safe(client):
    rid = client.post("/api/requests", json=REQUIREMENT, headers=PM).json()["id"]
    item = client.post(f"/api/requests/{rid}/stories/generate", headers=PM).json()
    bad = [{**item["stories"][0], "jira_key": "not a key"}]
    assert client.put(f"/api/requests/{rid}/stories", json={"stories": bad}, headers=PM).status_code == 400
    bad = [{**item["stories"][0], "page": "../secrets.md"}]
    assert client.put(f"/api/requests/{rid}/stories", json={"stories": bad}, headers=PM).status_code == 400
    assert client.get("/api/pages", params={"path": "docs/../README.md"}).status_code == 404
    assert client.get("/api/pages", params={"path": "docs/guide/run-api.md"}).status_code == 200
    assert client.get("/api/outputs/html5/../../README.md").status_code == 404
    assert client.get("/").status_code == 200 and "docflow" in client.get("/").text


def test_governance_model_reads_live_config(client):
    from docflow import guardrails as guard_cfg
    model = client.get("/api/governance").json()
    assert [g["id"] for g in model["gates"]] == ["G1", "G2", "G3", "G4"]
    assert {r["id"] for r in model["guardrails"]} == {r["id"] for r in guard_cfg.config()["rules"]}
    secret = next(r for r in model["guardrails"] if r["id"] == "G-SECRET")
    assert (secret["input"], secret["draft"], secret["pr"]) == ("redact", "block", "block")
    assert "E-CLAIMS" in {e["id"] for e in model["evals"]}
    assert model["workflow"]["human_gates"] == ["intake", "brief_review", "ia_review", "in_review"]
    assert model["permissions"]["decide_evidence"] == ["sme"]
    assert set(model["phase_controls"]) == {"intake", "stories", "coverage", "brief", "ia", "draft", "review", "channels", "verify"}
    for controls in model["phase_controls"].values():
        known = {r["id"] for r in model["guardrails"]} | {r["id"] for r in model["process_guardrails"]}
        assert set(controls["guardrails"]) <= known
        assert set(controls["evals"]) <= {e["id"] for e in model["evals"]}
    golden = client.post("/api/governance/golden").json()
    assert golden["ok"] and golden["cases"] == model["assurance"]["golden_cases"]


def test_request_governance_tracks_each_gate(client):
    rid = client.post("/api/requests", json=REQUIREMENT, headers=PM).json()["id"]
    status = client.get(f"/api/requests/{rid}/governance").json()
    assert status["gates"][0]["record"]["who"] == "priya" and status["briefs"] == []
    story = client.post(f"/api/requests/{rid}/stories/generate", headers=PM).json()["stories"][0]
    key = client.post(f"/api/requests/{rid}/stories/{story['id']}/brief", headers=WRITER).json()["key"]
    b = client.get(f"/api/requests/{rid}/governance").json()["briefs"][0]
    assert b["key"] == key and b["brief"]["status"] == "open" and b["plan"]["status"] == "not started"
    ev = [{"id": e["id"], "status": "approved"} for e in client.get(f"/api/briefs/{key}").json()["brief"]["evidence"]]
    client.put(f"/api/briefs/{key}", json={"evidence": ev}, headers=SME)
    client.put(f"/api/briefs/{key}", json={"status": "ready"}, headers=SME)
    client.post(f"/api/briefs/{key}/plan", json={}, headers=WRITER)
    b = client.get(f"/api/requests/{rid}/governance").json()["briefs"][0]
    assert b["brief"]["status"] == "passed" and b["brief"]["record"]["who"] == "sam"
    assert b["plan"]["status"] == "open" and b["plan"]["signatures"]["sme"] == ""


def test_governance_lists_style_guides_and_ci_checks(client):
    model = client.get("/api/governance").json()
    guides = model["style"]["guides"]
    assert "configuration" in guides["microsoft"]["profiles"] and "user-guide" in guides["microsoft"]["profiles"]
    assert set(guides["google"]["profiles"]) == {"api-how-to", "api-reference"}
    assert all(r["id"].startswith("MS-") for r in guides["microsoft"]["rules"])
    assert "GG-CODE-IN-TEXT" in {r["id"] for r in guides["google"]["rules"]}
    assert "E-STYLE" in {e["id"] for e in model["evals"]}
    assert model["ci"]["workflows"] == 0  # the throwaway repo has no workflows


def test_tracks_at_intake_and_in_the_request_list(client):
    meta = client.get("/api/meta").json()
    assert set(meta["tracks"]) == {"general", "api"}
    assert meta["profiles"]["api-how-to"]["track"] == "api" and meta["profiles"]["user-guide"]["track"] == "general"
    bad = client.post("/api/requests", json={**REQUIREMENT, "track": "api"}, headers=PM)  # user-guide is a General type
    assert bad.status_code == 400 and "General docs" in bad.json()["detail"]
    api_req = client.post("/api/requests", json={**REQUIREMENT, "track": "api", "output_type": "api-how-to"}, headers=PM).json()
    assert api_req["requirement"]["track"] == "api"
    general = client.post("/api/requests", json=REQUIREMENT, headers=PM).json()
    assert general["requirement"]["track"] == "general"
    listed = {r["id"]: r["track"] for r in client.get("/api/requests").json()}
    assert listed == {api_req["id"]: "api", general["id"]: "general"}


def test_impact_and_examples_endpoints(client):
    rep = client.get("/api/impact").json()
    assert rep["base"] and rep["pages"] == [] and rep["operations"] == []
    assert client.get("/api/impact", params={"base": "main; rm -rf /"}).status_code == 400
    rid = client.post("/api/requests", json=REQUIREMENT, headers=PM).json()["id"]
    story = client.post(f"/api/requests/{rid}/stories/generate", headers=PM).json()["stories"][0]
    key = client.post(f"/api/requests/{rid}/stories/{story['id']}/brief", headers=WRITER).json()["key"]
    assert client.post(f"/api/briefs/{key}/exec", headers=SME).status_code == 403
    report = client.post(f"/api/briefs/{key}/exec", headers=WRITER).json()
    assert report == {"pages": [], "passed": 0, "failed": 0}  # the page's example calls port 8090 on a General page: not auto-run
