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
