"""API docs framework: docs layer, E-REFERENCE, E-GROUND, E-EXAMPLES, E-VERSION, reviews, guides, and its interface."""
import datetime as dt
import shutil
import socket
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from docflow.apidocs import codefacts, contract, ground, guides, playground, reviews, versioning
from docflow.apidocs import api as api_cfg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services/platform-api-v2/scripts"))
import docs_layer  # noqa: E402

COPY = ["docs/openapi/v2", "docs/assets/openapi", "docs/assets/playground", "docs/assets/apis", "docs/api-reference", "docs/playground",
        "docs/developers/windows-onboarding", "docs/developers/get-started/windows-device-api",
        "docs/developers/get-started/windows-deployment-api", "docs/developers/windows-secrets-config", "docs/_reuse",
        "services/platform-api-v2/app", "services/platform-api-v2/scripts"]


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture()
def repo(tmp_path):
    """A throwaway repository with the API v2 contract, docs layer, service code, and pages, committed as the base."""
    for rel in COPY:
        shutil.copytree(ROOT / rel, tmp_path / rel, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "mkdocs.yml", tmp_path / "mkdocs.yml")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path


# --- the docs layer (exporter side) ---------------------------------------------------------

SPEC = {
    "openapi": "3.1.0", "info": {"title": "T", "version": "1.0.0"},
    "paths": {"/v2/things/{thing_id}": {"get": {
        "operationId": "get_thing", "summary": "Get a thing",
        "parameters": [{"name": "thing_id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Successful Response", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}}},
                      "422": {"description": "Validation Error", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}}}}}}},
    "components": {"schemas": {"Thing": {"type": "object", "properties": {"id": {"type": "string"}}},
                               "HTTPValidationError": {"type": "object"}}},
}
PROBLEM = {"type": "object", "properties": {"status": {"type": "integer"}}}


def test_overlay_adds_descriptions_problem_errors_and_deprecation():
    overlay = {"operations": {"GET /v2/things/{thing_id}": {
        "description": "Returns one thing.", "parameters": {"thing_id": "The thing's `id`."},
        "responses": {"200": "The thing.", "404": "No thing has this `id`.", "422": None},
        "deprecated": {"since": "1.1.0", "sunset": "2027-06-30", "replacement": "GET /v3/things/{thing_id}"}}},
        "schemas": {"Thing": {"description": "A thing.", "properties": {"id": "Its identifier."}}}}
    out = docs_layer.apply_overlay(SPEC, overlay, PROBLEM)
    op = out["paths"]["/v2/things/{thing_id}"]["get"]
    assert op["parameters"][0]["description"] == "The thing's `id`."
    assert op["responses"]["404"]["content"]["application/problem+json"]["schema"] == {"$ref": "#/components/schemas/ProblemDetail"}
    assert "422" not in op["responses"], "null removes FastAPI's default 422"
    assert op["deprecated"] is True and op["x-sunset"] == "2027-06-30" and op["description"].startswith("**Deprecated** since 1.1.0")
    assert out["components"]["schemas"]["ProblemDetail"] == PROBLEM
    assert out["components"]["schemas"]["Thing"]["properties"]["id"]["description"] == "Its identifier."
    assert SPEC["paths"]["/v2/things/{thing_id}"]["get"].get("description") is None, "the input is not changed"


@pytest.mark.parametrize("overlay, message", [
    ({"operations": {"GET /v2/nothing": {"description": "x"}}}, "not an operation"),
    ({"operations": {"GET /v2/things/{thing_id}": {"parameters": {"nope": "x"}}}}, "no parameter"),
    ({"operations": {"GET /v2/things/{thing_id}": {"responses": {"201": "x"}}}}, "the code decides success"),
    ({"schemas": {"Thing": {"properties": {"nope": "x"}}}}, "has no field"),
    ({"schemas": {"Ghost": {"description": "x"}}}, "not in the generated contract"),
])
def test_overlay_cant_change_the_structure(overlay, message):
    with pytest.raises(docs_layer.DocsLayerError, match=message):
        docs_layer.apply_overlay(SPEC, overlay, PROBLEM)


def test_examples_become_parameter_body_and_response_examples():
    steps = {"steps": [{"operation": "GET /v2/things/{thing_id}", "name": "first", "summary": "Get the first thing",
                        "path": {"thing_id": "t-1"}, "status": 200, "response": {"id": "t-1"}},
                       {"operation": "GET /v2/things/{thing_id}", "name": "setup", "document": False, "path": {"thing_id": "x"}, "status": 200}]}
    op = docs_layer.apply_examples(SPEC, steps)["paths"]["/v2/things/{thing_id}"]["get"]
    assert op["parameters"][0]["examples"] == {"first": {"summary": "Get the first thing", "value": "t-1"}}
    assert op["responses"]["200"]["content"]["application/json"]["examples"]["first"]["value"] == {"id": "t-1"}


def test_committed_contract_is_code_plus_docs_layer():
    proc = subprocess.run([sys.executable, "scripts/export_openapi.py", "--check"], cwd=ROOT / "services/platform-api-v2",
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


# --- E-REFERENCE: code facts and completeness ------------------------------------------------

ROUTER = '''
from fastapi import APIRouter, Depends, HTTPException, Query
from ..security import get_principal
from ..store import paginate
router = APIRouter(prefix="/v2/things")

def _thing_or_404(thing_id):
    raise HTTPException(status_code=404, detail="nope")

@router.get("", summary="List")
def list_things(cursor: str | None = None, limit: int = Query(default=5, ge=1, le=9), _=Depends(get_principal)):
    return paginate([], cursor, limit)

@router.get("/{thing_id}")
def get_thing(thing_id: str, _=Depends(get_principal)):
    return _thing_or_404(thing_id)

@router.post("", status_code=201)
def make_thing(payload: ThingCreate):
    return {}
'''
STORE = '''
def decode_cursor(cursor):
    raise ValueError("bad cursor")

def paginate(items, cursor, limit):
    return decode_cursor(cursor)
'''


def test_codefacts_reads_error_codes_from_the_routes(tmp_path):
    (tmp_path / "r.py").write_text(ROUTER)
    (tmp_path / "store.py").write_text(STORE)
    (tmp_path / "models.py").write_text("class ThingCreate:\n    pass\n")
    facts = codefacts.routes(tmp_path / "r.py", tmp_path / "store.py", tmp_path / "models.py")
    assert sorted(facts) == ["GET /v2/things", "GET /v2/things/{thing_id}", "POST /v2/things"]
    assert sorted(facts["GET /v2/things"].errors) == [400, 401, 422]
    assert sorted(facts["GET /v2/things/{thing_id}"].errors) == [401, 404], "a string path parameter has nothing to validate"
    assert facts["POST /v2/things"].success == 201 and sorted(facts["POST /v2/things"].errors) == [422], "no auth dependency, no 401"
    assert "_thing_or_404" in facts["GET /v2/things/{thing_id}"].source


def test_reference_is_complete_for_every_api():
    for name in ("device", "deployment", "audit"):
        rep = contract.report(ROOT, name)
        assert rep["score"] == 1.0, [f.message for f in rep["findings"]]
        assert rep["totals"]["errors_declared"] == rep["totals"]["errors_in_code"]


def test_an_undeclared_error_is_an_error():
    doc = contract.spec(ROOT, "device")
    facts = codefacts.for_api(ROOT, contract.config(), api_cfg("device"))
    key, _, _, op = next(o for o in contract.operations(doc) if o[0] == "GET /v2/devices/{device_id}")
    op = deepcopy(op)
    del op["responses"]["404"]
    found = contract.operation_report(doc, key, op, facts[key], "x")["findings"]
    assert any(f.level == "error" and "can return 404" in f.message for f in found)


# --- E-GROUND -------------------------------------------------------------------------------

def test_atoms_and_pattern_lengths():
    assert sorted(ground.atoms("Send `meta.next_cursor` as `cursor`; up to 200 devices, such as sensor-001, with GET /v2/devices.")) == \
        sorted(["meta.next_cursor", "cursor", "GET /v2/devices", "200", "sensor-001"])
    assert ground.pattern_length("^[a-z0-9][a-z0-9-]{2,63}$") == (3, 64)
    assert ground.pattern_length("^(a|b)$") is None


def test_every_sentence_in_the_docs_layer_traces_to_evidence():
    for name in ("device", "deployment", "audit"):
        g = ground.ground(ROOT, name)
        assert not g["counts"].get("unsupported"), [s for s in g["sentences"] if s["status"] == "unsupported"]
        assert g["counts"].get("grounded", 0) > 10


@pytest.mark.parametrize("sentence, status", [
    ("Results come in pages of up to 1000 devices.", "unsupported"),       # the limit is 200
    ("Filter with `owner_email` to find a device's owner.", "unsupported"),  # no such field
    ("Results come in pages of up to 200 devices.", "grounded"),
    ("The device.", "label"),
])
def test_invented_specifics_fail_grounding(sentence, status):
    ev = ground.Evidence(ROOT, "device")
    unit = {"where": "test", "unit": "operation", "key": "GET /v2/devices", "text": sentence, "sources": []}
    assert ground.check_unit(ev, unit, None, set())[0].status == status


def test_sme_review_confirms_what_cant_be_checked():
    ev = ground.Evidence(ROOT, "device")
    unit = {"where": "test", "unit": "operation", "key": "POST /v2/devices",
            "text": "Adds a device to SmartTouch so that you can manage it and open remote sessions to it.", "sources": []}
    assert ground.check_unit(ev, unit, None, set())[0].status == "needs-sme"
    assert ground.check_unit(ev, unit, None, {"POST /v2/devices"})[0].status == "sme-approved"


def test_descriptions_follow_google_style():
    for name in ("device", "deployment", "audit"):
        assert not [f for f in ground.style_check(ROOT, name)["findings"] if f.level == "warning"]


# --- E-EXAMPLES -----------------------------------------------------------------------------

def test_test_data_validates_offline_and_covers_every_operation():
    for name in ("device", "deployment", "audit"):
        s = playground.check_static(ROOT, name)
        assert s["score"] == 1.0 and not s["findings"], [f.message for f in s["findings"]]
        assert not playground.playground_html_problems(ROOT, name), "the playground fills in the sandbox token"


def test_a_bad_example_body_is_caught(repo):
    path = repo / api_cfg("device")["examples"]
    data = yaml.safe_load(path.read_text())
    data["steps"][1]["body"]["id"] = "Not Valid!"
    data["steps"][1]["body"]["colour"] = "red"
    path.write_text(yaml.safe_dump(data))
    messages = [f.message for f in playground.check_static(repo, "device")["findings"]]
    assert any("register-sensor" in m and "request schema" in m for m in messages)


def test_masking_and_stable_recording():
    live = {"data": {"id": "rev-1a2b3c4d", "at": "2026-12-16T10:11:12.123456Z", "request_id": "req-0123456789abcdef"}}
    assert playground.mask(live) == {"data": {"id": "<revision-id>", "at": "<datetime>", "request_id": "<request-id>"}}
    one = playground.stabilise(live, "", "salt", {})
    two = playground.stabilise({"data": {"id": "rev-ffffffff", "at": "2026-12-17T00:00:00Z", "request_id": "req-ffffffffffffffff"}}, "", "salt", {})
    assert one == two, "recording again gives the same stand-ins"
    assert sorted(playground.differences({"a": 1, "b": [1]}, {"a": 2, "c": 3, "b": [1]})) == \
        ["/a: documented 1, returned 2", "/c: returned but not documented"]


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


@pytest.mark.skipif(not _port_free(8090), reason="something already listens on port 8090")
def test_every_example_runs_on_a_fresh_sandbox_as_documented():
    pytest.importorskip("uvicorn")
    result = playground.run(ROOT, None, start_services=True)  # all APIs, in order: audit sees what the others did
    for name, r in result.items():
        assert r["passed"] == r["total"] and r["total"] > 0, [f.message for f in r["findings"]]


# --- E-VERSION ------------------------------------------------------------------------------

def test_semantic_versions():
    assert versioning.bump_kind("2.0.0", "2.1.0") == "minor"
    assert versioning.bump_kind("2.1.0", "2.1.1") == "patch"
    assert versioning.bump_kind("2.1.0", "2.0.9") == "lower"
    assert versioning.next_version("2.1.3", "minor") == "2.2.0"


def test_builtin_classifier():
    old = contract.spec(ROOT, "device")
    new = deepcopy(old)
    schemas = new["components"]["schemas"]
    del schemas["Device"]["properties"]["fleet"]                                  # response field removed
    schemas["DeviceCreate"]["properties"]["owner"] = {"type": "string"}
    schemas["DeviceCreate"]["required"].append("owner")                            # new required input
    new["paths"]["/v2/devices"]["get"]["parameters"].append({"name": "site", "in": "query", "schema": {"type": "string"}})
    changes = versioning.builtin_changes(old, new)
    levels = {(c["operation"], c["level"], c["text"]) for c in changes}
    assert any(l == "breaking" and "field `fleet` removed" in t for _, l, t in levels)
    assert any(o == "POST /v2/devices" and l == "breaking" and "new required field `owner`" in t for o, l, t in levels)
    assert ("GET /v2/devices", "additive", "optional query parameter `site` added") in levels


def _bump(repo: Path, version: str) -> None:
    path = repo / "services/platform-api-v2/app/version.py"
    path.write_text(path.read_text().replace('API_VERSION = "2.1.0"', f'API_VERSION = "{version}"'))
    for name in ("device", "deployment", "audit"):
        p = repo / api_cfg(name)["spec"]
        p.write_text(p.read_text().replace("version: 2.1.0", f"version: {version}"))


def test_version_policy_on_a_pull_request(repo):
    spec = repo / api_cfg("device")["spec"]
    doc = yaml.safe_load(spec.read_text())
    doc["paths"]["/v2/devices"]["get"]["parameters"].append({"name": "site", "in": "query", "required": False, "schema": {"type": "string"}})
    spec.write_text(yaml.safe_dump(doc, sort_keys=False))
    rep = versioning.report(repo, "HEAD", use_merge_base=False, oasdiff=False)
    assert rep["required"] == "minor" and rep["expected"] == "2.2.0"
    assert any("set API_VERSION" in f.message for f in rep["findings"]), "an additive change without a bump fails"

    _bump(repo, "2.2.0")
    rep = versioning.report(repo, "HEAD", use_merge_base=False, oasdiff=False)
    assert [f.message for f in rep["findings"] if f.level == "error"] == [
        "the changelog has no section for 2.2.0; run `python -m docflow api changelog` and edit the draft"]
    changelog = repo / "docs/api-reference/changelog.md"
    changelog.write_text(changelog.read_text().replace("## 2.1.0", versioning.changelog_entry(rep) + "\n## 2.1.0"))
    rep = versioning.report(repo, "HEAD", use_merge_base=False, oasdiff=False)
    assert not [f for f in rep["findings"] if f.level == "error"]


def test_breaking_changes_need_an_approved_correction(repo):
    spec = repo / api_cfg("device")["spec"]
    doc = yaml.safe_load(spec.read_text())
    del doc["components"]["schemas"]["Device"]["properties"]["fleet"]
    spec.write_text(yaml.safe_dump(doc, sort_keys=False))
    rep = versioning.report(repo, "HEAD", use_merge_base=False, oasdiff=False)
    assert any("breaking change" in f.message and "fleet" in f.message for f in rep["findings"])
    approvals = repo / "docs/openapi/v2/approvals.yaml"
    data = yaml.safe_load(approvals.read_text())
    data["approvals"].append({"id": "fleet", "apis": ["device"], "text": "fleet", "reason": "Never returned.", "approved_by": ""})
    approvals.write_text(yaml.safe_dump(data))
    rep = versioning.report(repo, "HEAD", use_merge_base=False, oasdiff=False)
    assert any("wait for the API owner's approval `fleet`" in f.message for f in rep["findings"]), "no approver, no approval"
    data["approvals"][-1]["approved_by"] = "Chris"
    approvals.write_text(yaml.safe_dump(data))
    rep = versioning.report(repo, "HEAD", use_merge_base=False, oasdiff=False)
    assert not any("breaking" in f.message for f in rep["findings"]) and rep["required"] == "minor"


def test_deprecations_need_notice_and_a_replacement():
    doc = deepcopy(contract.spec(ROOT, "device"))
    op = doc["paths"]["/v2/devices"]["get"]
    op.update({"deprecated": True, "x-sunset": "2027-01-10", "x-replacement": "GET /v2/fleet-devices"})
    found = versioning.deprecation_findings(contract.spec(ROOT, "device"), doc, "x", dt.date(2026, 12, 16), 90)
    messages = " ".join(f.message for f in found)
    assert "90 days' notice" in messages and "replacement" in messages
    op["x-sunset"] = None
    assert any("without a sunset" in f.message for f in versioning.deprecation_findings(None, doc, "x", dt.date(2026, 12, 16), 90))


def test_removing_an_operation_after_its_sunset():
    old = deepcopy(contract.spec(ROOT, "device"))
    old["paths"]["/v2/devices"]["get"].update({"deprecated": True, "x-sunset": "2026-01-01", "x-replacement": "POST /v2/devices"})
    new = deepcopy(old)
    del new["paths"]["/v2/devices"]["get"]
    found = versioning.deprecation_findings(old, new, "x", dt.date(2026, 12, 16), 90)
    assert any("removed after its sunset" in f.message for f in found)


# --- G-API2 reviews -------------------------------------------------------------------------

def test_review_checklist_by_role_and_staleness(repo):
    key = "GET /v2/devices"
    with pytest.raises(PermissionError):
        reviews.record(repo, "device", key, {"accuracy": True}, "chris", "writer")
    reviews.record(repo, "device", key, {"purpose": True, "inputs": True, "errors": True, "example": True}, "chris", "writer")
    assert reviews.state(repo, "device")["operations"][0]["status"] == "in-review"
    reviews.record(repo, "device", key, {"needs": True, "accuracy": True}, "sam", "sme")
    op = reviews.state(repo, "device")["operations"][0]
    assert op["status"] == "reviewed" and op["review"]["by"] == {"writer": "chris", "sme": "sam"}
    assert key in reviews.reviewed_keys(repo, "device")
    spec = repo / api_cfg("device")["spec"]
    spec.write_text(spec.read_text().replace("Returns the registered devices", "Lists the registered devices"))
    assert reviews.state(repo, "device")["operations"][0]["status"] == "stale"
    reviews.record(repo, "device", key, {"needs": False}, "sam", "sme")
    assert reviews.state(repo, "device")["operations"][0]["status"] == "changes-requested"


# --- E-GUIDES -------------------------------------------------------------------------------

def test_guides_report_what_no_guide_uses():
    rep = guides.report(ROOT)
    assert rep["placeholders"] == []
    assert "POST /v2/devices" not in [g["key"] for g in rep["gaps"]]
    assert {"onboarding", "auth", "usage", "reference"} <= set(rep["kinds"])
    assert 0 < rep["covered"] < rep["operations"]


# --- the interface --------------------------------------------------------------------------

@pytest.fixture()
def client(repo, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from docflow.ui import app as ui

    monkeypatch.setattr(ui, "ROOT", repo)
    monkeypatch.delenv("RAG_URL", raising=False)
    return TestClient(ui.app)


WRITER = {"X-Docflow-Role": "writer", "X-Docflow-User": "chris"}
SME = {"X-Docflow-Role": "sme", "X-Docflow-User": "sam"}
PM = {"X-Docflow-Role": "pm", "X-Docflow-User": "priya"}


def test_api_docs_interface(client, repo):
    page = client.get("/api-docs")
    assert page.status_code == 200 and "API docs" in page.text
    overview = client.get("/api/apidocs/overview").json()
    assert [p["id"] for p in overview["phases"]] == ["contract", "reference", "grounding", "style", "playground", "guides", "versioning", "review", "publish"]
    assert {a["name"] for a in overview["apis"]} == {"device", "deployment", "audit"}
    assert client.get("/api/apidocs/nope/contract").status_code == 404
    assert client.get("/api/apidocs/device/contract").json()["score"] == 1.0
    assert client.get("/api/apidocs/device/grounding").json()["counts"]["grounded"] > 0
    assert client.get("/api/apidocs/version", params={"base": "HEAD; rm -rf /"}).status_code == 400
    v = client.get("/api/apidocs/version", params={"base": "HEAD", "merge_base": False}).json()
    assert v["required"] == "none" and v["draft"].startswith("## 2.1.0")
    gov = client.get("/api/apidocs/governance").json()
    assert {"G-API1", "G-API2"} <= {g["id"] for g in gov["gates"]} and "E-GROUND" in {e["id"] for e in gov["evals"]}
    assert all("api" in c["tracks"] for c in gov["ci"]["checks"])


def test_review_and_approval_go_to_files_by_role(client, repo):
    body = {"key": "GET /v2/devices", "answers": {"accuracy": True}}
    assert client.put("/api/apidocs/device/reviews", json=body, headers=WRITER).status_code == 403
    assert client.put("/api/apidocs/device/reviews", json=body, headers=PM).status_code == 403
    assert client.put("/api/apidocs/device/reviews", json=body, headers=SME).json()["checklist"] == {"accuracy": True}
    assert "GET /v2/devices" in yaml.safe_load((repo / "docs/openapi/v2/reviews.yaml").read_text())["reviews"]["device"]

    assert client.post("/api/apidocs/approvals/problem-details-422/approve", headers=WRITER).status_code == 403
    assert client.post("/api/apidocs/approvals/problem-details-422/approve", headers={"X-Docflow-Role": "sme"}).status_code == 400
    assert client.post("/api/apidocs/approvals/nope/approve", headers=SME).status_code == 404
    assert client.post("/api/apidocs/approvals/problem-details-422/approve", headers=SME).json()["approved_by"] == "sam"
    text = (repo / "docs/openapi/v2/approvals.yaml").read_text()
    assert text.startswith("# Approved breaking changes") and 'approved_by: "sam"' in text, "comments survive"


def test_guide_request_starts_on_the_api_track(client, repo):
    assert client.post("/api/apidocs/guides/request", json={"operations": ["PATCH /v2/devices/{device_id}"]}, headers=SME).status_code == 403
    assert client.post("/api/apidocs/guides/request", json={"operations": ["GET /nope"]}, headers=PM).status_code == 400
    made = client.post("/api/apidocs/guides/request", json={"operations": ["PATCH /v2/devices/{device_id}", "DELETE /v2/devices/{device_id}"]}, headers=PM).json()
    item = client.get(f"/api/requests/{made['id']}").json()
    assert item["requirement"]["track"] == "api" and item["requirement"]["output_type"] == "api-how-to"
