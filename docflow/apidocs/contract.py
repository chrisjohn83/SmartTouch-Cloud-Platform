"""Contract and reference phases: how complete the generated reference is (eval E-REFERENCE).

For each operation in the committed OpenAPI document (code + docs layer):

  - it has a description, and every parameter, request body, and schema field has one
  - it declares every error the code can return (codefacts.py), each as Problem Details,
    and nothing the code can't return
  - it has at least one example that the playground can send

Missing errors are errors: a developer would meet a status code the reference never
mentions. Everything else advises.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from ..common import Finding
from . import api, apis, codefacts, config, operations, read_yaml, resolve, spec

PROBLEM = "application/problem+json"
PROSE_KEYS = {"description", "summary", "examples", "example", "title"}


def structural(node):
    """The contract without its prose and examples: what the code alone decides."""
    if isinstance(node, dict):
        return {k: structural(v) for k, v in node.items() if k not in PROSE_KEYS and not k.startswith("x-")}
    if isinstance(node, list):
        return [structural(v) for v in node]
    return node


def schema_names(spec_doc: dict, node, seen: set[str] | None = None) -> set[str]:
    """Component schemas reachable from node."""
    seen = set() if seen is None else seen
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            name = ref.rsplit("/", 1)[-1]
            if name not in seen:
                seen.add(name)
                schema_names(spec_doc, spec_doc.get("components", {}).get("schemas", {}).get(name, {}), seen)
        for value in node.values():
            schema_names(spec_doc, value, seen)
    elif isinstance(node, list):
        for value in node:
            schema_names(spec_doc, value, seen)
    return seen


def _has_examples(op: dict) -> bool:
    if any(p.get("examples") or p.get("example") for p in op.get("parameters") or []):
        return True
    for container in [op.get("requestBody") or {}] + list((op.get("responses") or {}).values()):
        for media in (container.get("content") or {}).values():
            if media.get("examples") or media.get("example"):
                return True
    return False


def operation_report(spec_doc: dict, key: str, op: dict, facts: codefacts.RouteFacts | None, where: str) -> dict:
    findings: list[Finding] = []
    params = op.get("parameters") or []
    described_params = [p["name"] for p in params if (p.get("description") or "").strip()]
    responses = {str(k): v for k, v in (op.get("responses") or {}).items()}
    declared_errors = sorted(int(c) for c in responses if c.isdigit() and int(c) >= 400)
    code_errors = sorted((facts.errors if facts else {}).keys())

    if not (op.get("description") or "").strip():
        findings.append(Finding("warning", f"{key} has no description", where, rule="E-REFERENCE"))
    for p in params:
        if p["name"] not in described_params:
            findings.append(Finding("warning", f"{key}: parameter `{p['name']}` has no description", where, rule="E-REFERENCE"))
    body = op.get("requestBody")
    if body and not (body.get("description") or "").strip():
        findings.append(Finding("warning", f"{key}: the request body has no description", where, rule="E-REFERENCE"))
    if facts is None:
        findings.append(Finding("error", f"{key} is in the contract but not in the code; re-export the contract", where, rule="E-REFERENCE"))
    else:
        for code in code_errors:
            if code not in declared_errors:
                findings.append(Finding("error", f"{key} can return {code} ({facts.errors[code]}), but the contract doesn't declare it",
                                        where, rule="E-REFERENCE"))
        for code in declared_errors:
            if code not in code_errors:
                findings.append(Finding("warning", f"{key} declares {code}, but nothing in the code returns it", where, rule="E-REFERENCE"))
        if str(facts.success) not in responses:
            findings.append(Finding("error", f"{key} returns {facts.success} in the code, but the contract doesn't declare it", where, rule="E-REFERENCE"))
    for code in declared_errors:
        content = responses[str(code)].get("content") or {}
        if PROBLEM not in content:
            findings.append(Finding("warning", f"{key}: the {code} response isn't declared as Problem Details ({PROBLEM}), "
                                               "which is what the service returns", where, rule="E-REFERENCE"))
    if not _has_examples(op):
        findings.append(Finding("warning", f"{key} has no example for the playground", where, rule="E-REFERENCE"))

    return {
        "key": key,
        "operation_id": op.get("operationId", ""),
        "summary": op.get("summary", ""),
        "description": op.get("description", ""),
        "deprecated": bool(op.get("deprecated")),
        "sunset": op.get("x-sunset"),
        "parameters": [{"name": p["name"], "in": p.get("in"), "required": bool(p.get("required")),
                        "description": p.get("description", ""), "examples": list((p.get("examples") or {}).keys())} for p in params],
        "request_body": bool(body),
        "responses": {c: {"description": r.get("description", ""), "media": list((r.get("content") or {}).keys()),
                          "examples": sorted({e for m in (r.get("content") or {}).values() for e in (m.get("examples") or {})})}
                      for c, r in responses.items()},
        "declared_errors": declared_errors,
        "code_errors": {str(c): (facts.errors[c]) for c in code_errors} if facts else {},
        "code": {"file": facts.file, "line": facts.line, "function": facts.function} if facts else None,
        "has_examples": _has_examples(op),
        "findings": findings,
    }


def field_report(spec_doc: dict, names: set[str]) -> list[dict]:
    schemas = spec_doc.get("components", {}).get("schemas", {})
    out = []
    for name in sorted(names):
        schema = schemas.get(name, {})
        props = schema.get("properties") or {}
        out.append({"schema": name, "description": schema.get("description", ""),
                    "fields": [{"name": f, "description": (p or {}).get("description", ""),
                                "required": f in (schema.get("required") or [])} for f, p in props.items()]})
    return out


def report(root: Path, name: str) -> dict:
    cfg, a = config(), api(name)
    doc = spec(root, name)
    facts = codefacts.for_api(root, cfg, a)
    ops = [operation_report(doc, key, op, facts.get(key), a["spec"]) for key, _, _, op in operations(doc)]
    findings = [f for o in ops for f in o["findings"]]
    for key in facts:
        if key not in {o["key"] for o in ops}:
            findings.append(Finding("error", f"{key} is in the code ({facts[key].file}:{facts[key].line}) but not in the contract; "
                                             "run the export", a["spec"], rule="E-REFERENCE"))
    schemas = field_report(doc, schema_names(doc, doc.get("paths", {})))
    fields = [f for s in schemas for f in s["fields"]]
    for s in schemas:
        for f in s["fields"]:
            if not f["description"].strip():
                findings.append(Finding("warning", f"schema {s['schema']}: field `{f['name']}` has no description", a["spec"], rule="E-REFERENCE"))
    totals = {
        "operations": len(ops),
        "described_operations": sum(1 for o in ops if o["description"].strip()),
        "parameters": sum(len(o["parameters"]) for o in ops),
        "described_parameters": sum(1 for o in ops for p in o["parameters"] if p["description"].strip()),
        "fields": len(fields),
        "described_fields": sum(1 for f in fields if f["description"].strip()),
        "operations_with_examples": sum(1 for o in ops if o["has_examples"]),
        "errors_declared": sum(len(o["declared_errors"]) for o in ops),
        "errors_in_code": sum(len(o["code_errors"]) for o in ops),
        "errors_missing": sum(1 for f in findings if f.level == "error" and "doesn't declare" in f.message),
    }
    checks = (totals["operations"] * 2 + totals["parameters"] + totals["fields"] + totals["errors_in_code"])
    passed = (totals["described_operations"] + totals["operations_with_examples"] + totals["described_parameters"]
              + totals["described_fields"] + totals["errors_in_code"] - totals["errors_missing"])
    return {
        "api": name, "title": a["title"], "spec": a["spec"], "version": doc.get("info", {}).get("version"),
        "openapi": doc.get("openapi"), "info_description": doc.get("info", {}).get("description", ""),
        "operations": ops, "schemas": schemas, "totals": totals,
        "score": round(passed / checks, 3) if checks else None,
        "overlay": a["overlay"], "examples": a["examples"], "code": a["code"],
        "findings": findings,
    }


def all_reports(root: Path) -> dict[str, dict]:
    return {name: report(root, name) for name in apis()}


def overlay_texts(root: Path, name: str):
    """(where, text, sources) for every piece of prose in the docs layer of one API."""
    a = api(name)
    overlay = read_yaml(root, a["overlay"])
    file = Path(a["overlay"]).name
    base_sources = list((overlay.get("info") or {}).get("sources") or [])
    info = overlay.get("info") or {}
    if info.get("description"):
        yield {"where": f"{file} › info", "unit": "info", "key": None, "text": info["description"], "sources": base_sources}
    for tag, text in (overlay.get("tags") or {}).items():
        yield {"where": f"{file} › tag {tag}", "unit": "tag", "key": None, "text": text, "sources": base_sources}
    for key, doc in (overlay.get("operations") or {}).items():
        doc = doc or {}
        sources = list(doc.get("sources") or [])
        if doc.get("description"):
            yield {"where": f"{file} › {key}", "unit": "operation", "key": key, "text": doc["description"], "sources": sources}
        for pname, text in (doc.get("parameters") or {}).items():
            yield {"where": f"{file} › {key} › {pname}", "unit": "parameter", "key": key, "text": _str(text), "sources": sources}
        if doc.get("requestBody"):
            yield {"where": f"{file} › {key} › body", "unit": "body", "key": key, "text": _str(doc["requestBody"]), "sources": sources}
        for code, text in (doc.get("responses") or {}).items():
            yield {"where": f"{file} › {key} › {code}", "unit": "response", "key": key, "code": int(code), "text": _str(text), "sources": sources}
    for sname, doc in (overlay.get("schemas") or {}).items():
        sources = list((doc or {}).get("sources") or [])
        if (doc or {}).get("description"):
            yield {"where": f"{file} › {sname}", "unit": "schema", "key": None, "schema": sname, "text": doc["description"], "sources": sources}
        for field, text in ((doc or {}).get("properties") or {}).items():
            yield {"where": f"{file} › {sname}.{field}", "unit": "field", "key": None, "schema": sname, "field": field,
                   "text": _str(text), "sources": sources}


def _str(value) -> str:
    return value.get("description", "") if isinstance(value, dict) else str(value or "")


def code_only(doc: dict) -> dict:
    return structural(deepcopy(doc))
