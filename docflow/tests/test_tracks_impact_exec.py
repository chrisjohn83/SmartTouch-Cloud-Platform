"""Tracks (General and API docs), docs impact (digest #1), and executable examples (digest #2)."""
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

from docflow import execute, governance, impact, style, tracks

ROOT = Path(__file__).resolve().parents[2]


# --- tracks ------------------------------------------------------------------------------

def test_every_profile_is_in_exactly_one_track_with_a_matching_style_guide():
    assert tracks.validate() == []
    assert tracks.track_for("configuration") == "general" and tracks.track_for("api-reference") == "api"
    assert tracks.track_for(None, "docs/api-reference/device-api-v2.md") == "api"
    assert tracks.track_for(None, "docs/developers/deploy-release/how-to-rollback.md") == "general"
    assert tracks.track_for(None, "docs/developers/windows-onboarding/authentication.md") == "api"
    assert tracks.track_for(None, "docs/x.md", {"track": "api"}) == "api"
    # pages outside a brief take their track's style guide
    assert style.guide_for(None, "docs/api-reference/device-api-v2.md") == "google"
    assert style.guide_for(None, "docs/developers/deploy-release/how-to-rollback.md") == "microsoft"


# --- docs impact -------------------------------------------------------------------------

SPEC = {
    "openapi": "3.0.3", "info": {"title": "t", "version": "1"},
    "paths": {
        "/v2/devices": {
            "parameters": [{"name": "fleet", "in": "query", "required": False, "schema": {"type": "string"}}],
            "get": {"operationId": "listDevices", "responses": {"200": {"description": "ok", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Device"}}}}}},
            "post": {"operationId": "createDevice", "responses": {"201": {"description": "created"}}},
        },
        "/v2/health": {"get": {"operationId": "health", "responses": {"200": {"description": "ok"}}}},
    },
    "components": {"schemas": {"Device": {"type": "object", "properties": {"agent_status": {"type": "string"}}}}},
}


def _spec(**changes):
    spec = json.loads(json.dumps(SPEC))
    for path, value in changes.items():
        node = spec
        keys = path.split(".")
        for key in keys[:-1]:
            node = node[key] if not isinstance(node, list) else node[int(key)]
        node[keys[-1] if not isinstance(node, list) else int(keys[-1])] = value
    return yaml.safe_dump(spec)


def test_shared_path_level_parameter_flags_every_operation_on_the_path():
    head = _spec(**{"paths./v2/devices.parameters.0.required": True})
    changes = {c.label: c for c in impact.diff_operations(yaml.safe_dump(SPEC), head, "s.yaml")}
    assert set(changes) == {"GET /v2/devices", "POST /v2/devices"}
    assert all("path-level parameters" in c.parts for c in changes.values())


def test_referenced_schema_change_flags_the_operations_that_use_it():
    head = _spec(**{"components.schemas.Device.properties": {"agentStatus": {"type": "string"}}})
    changes = impact.diff_operations(yaml.safe_dump(SPEC), head, "s.yaml")
    assert [(c.label, c.parts) for c in changes] == [("GET /v2/devices", ["responses"])]


def test_pages_match_by_call_or_by_method_and_path_not_by_path_alone():
    change = impact.OperationChange("post", "/v2/devices", "createDevice", "s.yaml", "changed", ["responses"])
    pages = {
        "calls.md": '```bash\ncurl -X POST http://127.0.0.1:8090/v2/devices -d \'{"id":"x"}\'\n```\n',
        "names.md": "Send `POST /v2/devices` with the body below.",
        "other-method.md": "```powershell\nInvoke-RestMethod -Uri \"http://127.0.0.1:8090/v2/devices\" -Method Get\n```\n",
        "by-id.md": "The createDevice operation registers a device.",
    }
    found = impact.pages_for_operation(change, pages)
    assert found["calls.md"].startswith("calls") and found["names.md"].startswith("names") and "by-id.md" in found
    assert "other-method.md" not in found


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    (tmp_path / "docs/openapi/v2").mkdir(parents=True)
    (tmp_path / "docs/guide").mkdir(parents=True)
    (tmp_path / "app").mkdir()
    (tmp_path / "docs/openapi/v2/device-api.yaml").write_text(yaml.safe_dump(SPEC))
    (tmp_path / "docs/guide/list.md").write_text("# List\n\n```bash\ncurl http://127.0.0.1:8090/v2/devices\n```\n")
    (tmp_path / "docs/guide/auth.md").write_text("---\ndescribes: [\"app/security.py\"]\n---\n# Auth\n\nUse a token.\n")
    (tmp_path / "docs/guide/create.md").write_text("# Create\n\n```bash\ncurl -X POST http://127.0.0.1:8090/v2/devices\n```\n")
    (tmp_path / "app/security.py").write_text("TOKEN = 'demo'\n")
    (tmp_path / "mkdocs.yml").write_text("site_name: t\n")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    _git(tmp_path, "checkout", "-qb", "change")
    monkeypatch.setattr(impact, "config", lambda root=None: {"openapi": ["docs/openapi/v2/*.yaml"], "code_to_docs": []})
    return tmp_path


def test_impact_statuses_updated_acknowledged_and_needs_review(repo):
    (repo / "docs/openapi/v2/device-api.yaml").write_text(_spec(**{"paths./v2/devices.parameters.0.required": True}))
    (repo / "app/security.py").write_text("TOKEN = 'changed'\n")
    (repo / "docs/guide/create.md").write_text("# Create\n\nSend the fleet too.\n\n```bash\ncurl -X POST http://127.0.0.1:8090/v2/devices?fleet=a\n```\n")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "make fleet required")
    report = impact.analyse(repo, impact.merge_base(repo, "main"), pr_body="docs-impact: docs/guide/auth.md token name unchanged")
    status = {p["page"]: p["status"] for p in report["pages"]}
    assert status == {"docs/guide/list.md": "needs review", "docs/guide/auth.md": "acknowledged", "docs/guide/create.md": "updated"}
    text = impact.markdown(report)
    assert "1 page(s) need review" in text and "docs-impact:" in text


def test_impact_is_measured_from_the_merge_base_not_the_base_tip(repo):
    _git(repo, "checkout", "-q", "main")  # someone else changes the spec on main after we branched
    (repo / "docs/openapi/v2/device-api.yaml").write_text(_spec(**{"paths./v2/health.get.operationId": "healthz"}))
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "other change")
    _git(repo, "checkout", "-q", "change")
    (repo / "docs/guide/list.md").write_text("# List\n\nUpdated.\n")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "docs only")
    report = impact.analyse(repo, impact.merge_base(repo, "main"))
    assert report["operations"] == []  # main's later change is not this PR's


# --- executable examples -------------------------------------------------------------------

class Api(BaseHTTPRequestHandler):
    field = "agent_status"

    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != "Bearer demo-token":
            self._send(401, {"title": "Unauthorized"})
        elif self.path.startswith("/v2/services/"):
            name = self.path.split("/")[3].split("?")[0]
            self._send(200, {"data": {"name": name}}) if name in Api.created else self._send(404, {"title": "Not Found"})
        elif self.path.startswith("/v2/devices/sensor-001"):
            self._send(200, {"data": {"id": "sensor-001", Api.field: "online"}})
        else:
            self._send(404, {"title": "Not Found"})

    created: set = set()

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"null")
        except ValueError:
            body = None
        if self.headers.get("Authorization") != "Bearer demo-token":
            self._send(401, {"title": "Unauthorized"})
        elif not isinstance(body, dict) or "name" not in body:
            self._send(422, {"title": "Unprocessable Entity"})
        else:
            Api.created.add(body["name"])
            self._send(201, {"data": {"name": body["name"], "status": "healthy"}})

    def _send(self, code, body):
        data = json.dumps(body).encode()  # no trailing newline, like the real service
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture()
def stub():
    server = HTTPServer(("127.0.0.1", 0), Api)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    Api.field = "agent_status"
    Api.created = set()
    yield f"127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _cfg(host):
    cfg = execute.config()
    cfg["api"] = {**cfg["api"], "hosts": [host]}
    return cfg


QUICKSTART = """# First call

```bash
TOKEN=API_TOKEN
```

<!-- exec: expect="sensor-001" expect="agent_status" -->
```bash
curl -H "Authorization: Bearer $TOKEN" http://HOST/v2/devices/DEVICE_ID
```

<!-- exec: expect-fail -->
```bash
curl -H "Authorization: Bearer $TOKEN" http://HOST/v2/devices/missing
```

<!-- exec: skip -->
```bash
curl http://HOST/never-runs
```
"""


def _page(tmp_path, text, host, name="docs/quick.md"):
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text(text.replace("HOST", host))
    return name


def test_marks_selection_and_placeholders():
    blocks = execute.parse_blocks(QUICKSTART.replace("HOST", "127.0.0.1:8090"))
    assert [b.run for b in blocks] == [None, True, True, False]
    assert blocks[1].expect == ["sensor-001", "agent_status"] and blocks[2].expect_fail
    assert [b.line for b in execute.select(blocks, "api")] == [3, 8, 13]   # setup block + API calls, not the skipped one
    assert [b.line for b in execute.select(blocks, "general")] == [8, 13]  # general track: marked blocks only
    assert execute.substitute('curl -H "Bearer API_TOKEN" .../DEVICE_ID', {"API_TOKEN": "t", "DEVICE_ID": "d"}) == 'curl -H "Bearer t" .../d'
    for untouched in ("$env:API_TOKEN", "export API_TOKEN=x", "${API_TOKEN}", "MY_API_TOKEN"):
        assert execute.substitute(untouched, {"API_TOKEN": "t"}) == untouched


def test_examples_pass_and_carry_variables_between_blocks(tmp_path, stub):
    page = _page(tmp_path, QUICKSTART, stub)
    results = execute.run_page(tmp_path, page, "api", _cfg(stub))
    assert [(r.line, r.status) for r in results] == [(3, "passed"), (8, "passed"), (13, "passed")]


def test_renamed_response_field_fails_the_example(tmp_path, stub):
    """Digest experiment: rename a field the example reads; the example must fail until updated."""
    Api.field = "agentStatus"
    page = _page(tmp_path, QUICKSTART, stub)
    failed = [r for r in execute.run_page(tmp_path, page, "api", _cfg(stub)) if r.status != "passed"]
    assert [(r.line, r.message) for r in failed] == [(8, "output does not contain “agent_status”")]


def test_missing_token_step_fails_with_the_http_error(tmp_path, stub):
    """Digest experiment: a quickstart that drops the token step must fail in a clean run."""
    text = QUICKSTART.replace("```bash\nTOKEN=API_TOKEN\n```\n", "")
    page = _page(tmp_path, text, stub)
    first = execute.run_page(tmp_path, page, "api", _cfg(stub))[0]
    assert first.status == "failed" and "401" in first.message + first.output


def test_unmarked_general_blocks_never_run(tmp_path, stub):
    page = _page(tmp_path, "# Guide\n\n```bash\nrm -rf /tmp/should-not-run-$$\n```\n", stub, "docs/general.md")
    assert execute.run_page(tmp_path, page, "general", _cfg(stub)) == []


@pytest.mark.skipif(not (shutil.which("pwsh") or shutil.which("powershell")), reason="PowerShell is not installed here; CI runners have it")
def test_powershell_quickstart_runs_with_shared_variables(tmp_path, stub):
    text = f"""# PowerShell

```powershell
$headers = @{{ Authorization = "Bearer demo-token" }}
```

<!-- exec: expect="online" -->
```powershell
$r = Invoke-RestMethod -Uri "http://{stub}/v2/devices/sensor-001" -Headers $headers -Method Get
$r.data | Format-Table id, agent_status
```

<!-- exec: expect-fail -->
```powershell
Invoke-RestMethod -Uri "http://{stub}/v2/devices/sensor-001" -Method Get
```
"""
    page = _page(tmp_path, text, stub, "docs/ps.md")
    assert [r.status for r in execute.run_page(tmp_path, page, "api", _cfg(stub))] == ["passed", "passed", "passed"]


def test_pilot_pages_are_marked():
    first = (ROOT / "docs/developers/windows-onboarding/first-api-call.md").read_text(encoding="utf-8")
    blocks = execute.select(execute.parse_blocks(first), "api")
    assert len(blocks) == 3 and blocks[0].expect == ["sensor-001", "online"]
    env = (ROOT / "docs/developers/windows-secrets-config/environment-configuration.md").read_text(encoding="utf-8")
    assert len(execute.select(execute.parse_blocks(env), "general")) == 2


# --- governance ------------------------------------------------------------------------------

def test_governance_shows_tracks_and_the_two_new_checks():
    model = governance.model(root=ROOT)
    assert set(model["tracks"]) == {"general", "api"}
    evals = {e["id"]: e for e in model["evals"]}
    assert evals["E-CONTRACT"]["tracks"] == ["api"] and set(evals["E-EXEC"]["tracks"]) == {"general", "api"}
    ci = {(c["file"], c["category"]): c for c in model["ci"]["checks"]}
    assert ci[("docs-gate.yml", "Docs impact")]["effect"] == "advisory"
    assert ci[("docflow-exec.yml", "Executable examples")]["effect"] == "fails its workflow"
    assert all(c["tracks"] == ["api"] for c in model["ci"]["checks"] if c["category"] == "API contract")


def test_impact_map_pages_exist():
    data = yaml.safe_load((ROOT / "docflow/impact_map.yaml").read_text(encoding="utf-8"))
    for entry in data["code_to_docs"]:
        for page in entry["pages"]:
            assert (ROOT / page).is_file(), page


def test_cli_report_survives_a_windows_cp1252_console(tmp_path):
    """Windows runners pipe Python's output as cp1252; the ✅/❌ report must not crash docflow."""
    import os
    import sys

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/t.md").write_text('# T\n\n<!-- exec: expect="ok" -->\n```bash\necho ok\n```\n', encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONPATH": str(ROOT)}
    proc = subprocess.run([sys.executable, "-m", "docflow", "--root", str(tmp_path), "exec", "docs/t.md", "--track", "general"],
                          capture_output=True, env=env, cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")
    assert "1 block(s) passed" in proc.stdout.decode("utf-8")


SEQUENCE = {
    "docs/deploy/01-prepare.md": "# Prepare\n\n```bash\nBODY='{\"name\": \"temperature-service\"}'\necho \"$BODY\"\n```\n",
    "docs/deploy/02-submit.md": "# Submit\n\nRun this in the same terminal.\n\n<!-- exec: expect=\"healthy\" -->\n```bash\n"
                                "curl -X POST -H \"Authorization: Bearer demo-token\" -H \"Content-Type: application/json\" -d \"$BODY\" http://HOST/v2/services\n```\n",
    "docs/deploy/03-verify.md": "# Verify\n\n```bash\ncurl -H \"Authorization: Bearer demo-token\" http://HOST/v2/services/temperature-service\n```\n",
}


def test_numbered_pages_share_one_session_like_a_reader_terminal(tmp_path, stub):
    """Page 02 posts the $BODY page 01 built; without a shared session it was empty (422) and 03 got 404."""
    for name, text in SEQUENCE.items():
        _page(tmp_path, text, stub, name)
    pages = list(SEQUENCE)
    assert len({execute.session_key(p) for p in pages}) == 1
    assert execute.session_key("docs/guide/first-api-call.md") == "page:docs/guide/first-api-call.md"
    assert execute.session_key("docs/a/intro.md", {"exec-session": "tour"}) == execute.session_key("docs/b/x.md", {"exec-session": "tour"})
    results = execute.run_session(tmp_path, pages, "api", _cfg(stub))
    assert {p: [r.status for r in rs] for p, rs in results.items()} == {
        "docs/deploy/01-prepare.md": ["passed"], "docs/deploy/02-submit.md": ["passed"], "docs/deploy/03-verify.md": ["passed"]}
    alone = execute.run_session(tmp_path, ["docs/deploy/02-submit.md"], "api", _cfg(stub))["docs/deploy/02-submit.md"][0]
    assert alone.status == "failed" and "422" in alone.message + alone.output


def test_selecting_a_later_page_brings_its_sequence(tmp_path, stub, monkeypatch):
    for name, text in SEQUENCE.items():
        _page(tmp_path, text, stub, name)
    cfg = _cfg(stub)
    monkeypatch.setattr(execute, "config", lambda: cfg)
    monkeypatch.setattr(execute, "page_order", lambda root: list(SEQUENCE))
    monkeypatch.setattr(execute.tracks, "track_for", lambda *a, **k: "api")
    report = execute.run(tmp_path, ["docs/deploy/03-verify.md"], "api")
    assert [p["page"] for p in report["pages"]] == list(SEQUENCE) and report["failed"] == 0
