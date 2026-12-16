"""Playground test data (eval E-EXAMPLES): examples for every operation, from the sandbox's
seed data, that run on a fresh sandbox exactly as documented.

The steps live in docs/openapi/v2/examples/<api>.yaml. The exporter puts each one into the
contract as a parameter, request body, and response example, so the reference and the
Scalar playground open with working values, and the token is filled in for you.

Offline (every PR, no service needed):
  - each step's operation exists, its path parameters are all given, and its required query
    parameters are present
  - its body validates against the request schema, and its recorded response against the
    response schema of its status
  - every operation has at least one example

Live (`--start-services`, in CI on a fresh service):
  - each step returns the documented status and a body that matches its schema
  - the body equals the recorded response once volatile values (times, generated IDs)
    are masked, so examples can't drift from what the service really returns
  - every operation that declares 401 returns it, as Problem Details, without a token

`--record` writes what the service returned into the steps (with stable stand-ins for the
volatile values), for a writer to review in the pull request.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from copy import deepcopy
from pathlib import Path

import yaml

from ..common import Finding
from . import api, apis, config, operations, read_yaml, resolve, spec

HEADER = """# Playground test data for the {title}: one step per example request, run in order
# against a fresh sandbox (python -m docflow api examples --start-services).
#
#   operation, name, summary   which operation, the example's key, and the label readers see
#   path, query, body          what to send; auth: false sends no token
#   status                     the status the service must return
#   response                   what it returned, recorded by --record (review it in the PR)
#   document: false            a setup step: runs, but isn't shown as an example
#
# Steps share one sandbox, in order, so a step can use what an earlier one created.
"""
DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
VOLATILE = [
    (re.compile(r"^req-[0-9a-f]{16}$"), "<request-id>"),
    (re.compile(r"^audit-[0-9a-f]{12}$"), "<audit-id>"),
    (re.compile(r"^rev-[0-9a-f]{8}$"), "<revision-id>"),
]
STABLE_TIME = "2026-11-02T10:15:00Z"


def _validator(doc: dict, schema: dict):
    from jsonschema import Draft202012Validator

    root = {**deepcopy(schema), "components": doc.get("components", {})}
    return Draft202012Validator(root)


def schema_errors(doc: dict, schema: dict | None, value) -> list[str]:
    if not schema:
        return []
    errors = sorted(_validator(doc, schema).iter_errors(value), key=lambda e: list(e.path))
    return [f"{'/'.join(str(p) for p in e.path) or '(body)'}: {e.message}" for e in errors[:5]]


def _op(doc: dict, key: str) -> dict | None:
    return next((op for k, _, _, op in operations(doc) if k == key), None)


def _request_schema(op: dict) -> dict | None:
    return (((op.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema")


def _response(op: dict, status) -> tuple[dict | None, str | None]:
    response = (op.get("responses") or {}).get(str(status))
    if not response:
        return None, None
    media = next(iter(response.get("content") or {}), None)
    return ((response.get("content") or {}).get(media) or {}).get("schema") if media else None, media


def check_static(root: Path, name: str) -> dict:
    a = api(name)
    doc = spec(root, name)
    steps = read_yaml(root, a["examples"]).get("steps") or []
    where = a["examples"]
    findings: list[Finding] = []
    covered = set()
    for step in steps:
        label = f"{step.get('name', '?')} ({step.get('operation', '?')})"
        op = _op(doc, step.get("operation", ""))
        if op is None:
            findings.append(Finding("error", f"step {label}: no such operation in {a['spec']}", where, rule="E-EXAMPLES"))
            continue
        if step.get("document") is not False:
            covered.add(step["operation"])
        path = step["operation"].split(" ", 1)[1]
        for param in re.findall(r"\{(\w+)\}", path):
            if param not in (step.get("path") or {}):
                findings.append(Finding("error", f"step {label}: path parameter `{param}` has no value", where, rule="E-EXAMPLES"))
        for p in op.get("parameters") or []:
            if p.get("in") == "query" and p.get("required") and p["name"] not in (step.get("query") or {}):
                findings.append(Finding("error", f"step {label}: required query parameter `{p['name']}` has no value", where, rule="E-EXAMPLES"))
        if str(step.get("status")) not in {str(c) for c in (op.get("responses") or {})}:
            findings.append(Finding("error", f"step {label}: the operation doesn't declare status {step.get('status')}", where, rule="E-EXAMPLES"))
        if step.get("body") is not None:
            for e in schema_errors(doc, _request_schema(op), step["body"]):
                findings.append(Finding("error", f"step {label}: the body doesn't match the request schema: {e}", where, rule="E-EXAMPLES"))
        if step.get("response") is not None:
            schema, _ = _response(op, step.get("status"))
            for e in schema_errors(doc, schema, step["response"]):
                findings.append(Finding("error", f"step {label}: the recorded response doesn't match the {step.get('status')} schema: {e}",
                                        where, rule="E-EXAMPLES"))
        elif str(step.get("status")) != "204" and step.get("document") is not False:
            findings.append(Finding("warning", f"step {label}: no recorded response; run `python -m docflow api examples --start-services --record`",
                                    where, rule="E-EXAMPLES"))
    for key, _, _, _ in operations(doc):
        if key not in covered:
            findings.append(Finding("warning", f"{key} has no example step", where, rule="E-EXAMPLES"))
    total = len(list(operations(doc)))
    return {"api": name, "steps": steps, "findings": findings, "covered": sorted(covered), "operations": total,
            "score": round(len(covered) / total, 3) if total else None}


def mask(value):
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    if isinstance(value, str):
        if DATETIME.match(value):
            return "<datetime>"
        for pattern, stand_in in VOLATILE:
            if pattern.match(value):
                return stand_in
    return value


def stabilise(value, seed_text: str, salt: str, memo: dict | None = None):
    """What --record writes: volatile values replaced by stable, realistic stand-ins. The
    stand-in depends on where the value first appears, not on the value, so recording again
    changes nothing unless the response really changed."""
    memo = {} if memo is None else memo
    if isinstance(value, dict):
        return {k: stabilise(v, seed_text, f"{salt}.{k}", memo) for k, v in value.items()}
    if isinstance(value, list):
        return [stabilise(v, seed_text, f"{salt}.{i}", memo) for i, v in enumerate(value)]
    if isinstance(value, str):
        if DATETIME.match(value) and value not in seed_text:
            return STABLE_TIME
        for pattern, _ in VOLATILE:
            if pattern.match(value):
                if value not in memo:
                    prefix, digits = value.rsplit("-", 1)
                    memo[value] = f"{prefix}-{hashlib.sha1(salt.encode()).hexdigest()[:len(digits)]}"
                return memo[value]
    return value


def differences(documented, live, path: str = "") -> list[str]:
    if isinstance(documented, dict) and isinstance(live, dict):
        out = []
        for k in documented.keys() | live.keys():
            if k not in live:
                out.append(f"{path}/{k}: documented but not returned")
            elif k not in documented:
                out.append(f"{path}/{k}: returned but not documented")
            else:
                out += differences(documented[k], live[k], f"{path}/{k}")
        return out
    if isinstance(documented, list) and isinstance(live, list):
        if len(documented) != len(live):
            return [f"{path or '/'}: documented {len(documented)} items, returned {len(live)}"]
        return [d for i, (x, y) in enumerate(zip(documented, live)) for d in differences(x, y, f"{path}/{i}")]
    return [] if documented == live else [f"{path or '/'}: documented {json.dumps(documented)}, returned {json.dumps(live)}"]


def send(base_url: str, token: str | None, method: str, path: str, path_params: dict, query: dict, body):
    url = base_url.rstrip("/") + re.sub(r"\{(\w+)\}", lambda m: urllib.parse.quote(str(path_params.get(m.group(1), m.group(0)))), path)
    if query:
        url += "?" + urllib.parse.urlencode({k: (str(v).lower() if isinstance(v, bool) else v) for k, v in query.items()})
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            status, ctype, raw = response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as error:
        status, ctype, raw = error.code, error.headers.get("Content-Type", ""), error.read()
    payload = json.loads(raw) if raw and "json" in ctype else (raw.decode(errors="replace") if raw else None)
    return status, ctype, payload


def run_live(root: Path, names: list[str] | None = None, base_url: str | None = None, record: bool = False) -> dict:
    cfg = config()
    base_url = base_url or cfg["base_url"]
    token = cfg["token"]
    seed = "".join((root / p).read_text(encoding="utf-8") for p in cfg.get("code_common", []) if p.endswith("store.py"))
    results: dict[str, dict] = {}
    memo: dict = {}
    for name in names or list(apis()):
        a = api(name)
        doc = spec(root, name)
        data = read_yaml(root, a["examples"])
        steps = data.get("steps") or []
        findings: list[Finding] = []
        outcomes = []
        where = a["examples"]
        # Without a token, every protected operation must refuse with 401 Problem Details.
        for key, method, path, op in operations(doc):
            if "401" not in {str(c) for c in op.get("responses") or {}}:
                continue
            first = next((s for s in steps if s.get("operation") == key), {})
            status, ctype, payload = send(base_url, None, method.upper(), path, first.get("path") or {}, first.get("query") or {},
                                          first.get("body"))
            ok = status == 401 and "problem+json" in ctype
            outcomes.append({"name": f"{key} without a token", "operation": key, "status": status, "expected": 401, "result": "passed" if ok else "failed",
                             "probe": True})
            if not ok:
                findings.append(Finding("error", f"{key} without a token returned {status} ({ctype}), not 401 Problem Details", where, rule="E-EXAMPLES"))
        for step in steps:
            key = step["operation"]
            method, path = key.split(" ", 1)
            op = _op(doc, key) or {}
            status, ctype, payload = send(base_url, None if step.get("auth") is False else token, method, path,
                                          step.get("path") or {}, step.get("query") or {}, step.get("body"))
            outcome = {"name": step["name"], "operation": key, "status": status, "expected": step.get("status"), "result": "passed",
                       "problems": []}
            if status != step.get("status"):
                outcome["problems"].append(f"returned {status}, documented {step.get('status')}" +
                                           (f": {payload.get('detail')}" if isinstance(payload, dict) and payload.get("detail") else ""))
            schema, media = _response(op, status)
            if payload is not None and schema:
                outcome["problems"] += [f"schema: {e}" for e in schema_errors(doc, schema, payload)]
            if media and ctype and media.split(";")[0] not in ctype:
                outcome["problems"].append(f"Content-Type is {ctype}, documented {media}")
            if record and status == step.get("status"):
                if payload is not None:
                    step["response"] = stabilise(payload, seed, f"{name}.{step['name']}", memo)
                else:
                    step.pop("response", None)
            elif step.get("response") is not None and payload is not None and status == step.get("status"):
                diff = differences(mask(step["response"]), mask(payload))
                if diff:
                    outcome["problems"].append("the response differs from the documented example: " + "; ".join(diff[:4]))
            if outcome["problems"]:
                outcome["result"] = "failed"
                findings.append(Finding("error", f"step {step['name']} ({key}): " + "; ".join(outcome["problems"]), where, rule="E-EXAMPLES"))
            outcome["response"] = payload
            outcomes.append(outcome)
        if record:
            text = HEADER.format(title=a["title"]) + "\n" + yaml.safe_dump({"steps": steps}, sort_keys=False, allow_unicode=True, width=110)
            (root / a["examples"]).write_text(text, encoding="utf-8", newline="\n")
        results[name] = {"api": name, "outcomes": outcomes, "findings": findings,
                         "passed": sum(1 for o in outcomes if o["result"] == "passed"), "total": len(outcomes)}
    return results


def run(root: Path, names: list[str] | None = None, start_services: bool = False, install: bool = False,
        base_url: str | None = None, record: bool = False) -> dict:
    if not start_services:
        return run_live(root, names, base_url, record)
    from .. import execute

    with execute.service(root, config()["service"], install=install):
        return run_live(root, names, base_url, record)


def playground_html_problems(root: Path, name: str) -> list[Finding]:
    """The playground page loads this API's contract and fills in the sandbox token."""
    a = api(name)
    path = root / a["playground_html"]
    if not path.is_file():
        return [Finding("error", f"{a['playground_html']} is missing", a["playground_html"], rule="E-EXAMPLES")]
    text = path.read_text(encoding="utf-8")
    out = []
    if Path(a["asset"]).name not in text:
        out.append(Finding("error", f"the playground doesn't load {Path(a['asset']).name}", a["playground_html"], rule="E-EXAMPLES"))
    if config()["token"] not in text:
        out.append(Finding("warning", "the playground doesn't fill in the sandbox token, so readers must paste it before trying a request",
                           a["playground_html"], rule="E-EXAMPLES"))
    return out
