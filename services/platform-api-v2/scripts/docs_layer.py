"""Merge the documentation layer into a generated OpenAPI document.

The code is the source of truth for the contract's structure: paths, parameters, schemas,
constraints, and status codes come from FastAPI. Writers own everything a reader needs on
top of that, in two files per API under docs/openapi/v2/:

  overlays/<api>.yaml   descriptions for the API, operations, parameters, responses, and
                        schema fields; the error responses the service returns; and
                        deprecation notices
  overlays/_shared.yaml descriptions of schemas that every API uses, such as ProblemDetail
  examples/<api>.yaml   the playground's test data: one step per example request, run in
                        order against a fresh sandbox, with the response the service
                        returned (recorded by `python -m docflow api examples --record`)

export_openapi.py applies both, so the committed specification is always code + docs layer
and the CI drift check (`git diff --exit-code`) still holds. Unknown operations, parameters,
or fields are errors: when the code changes, the docs layer has to follow.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import yaml

METHODS = ("get", "put", "post", "patch", "delete")
PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_REF = {"$ref": "#/components/schemas/ProblemDetail"}
DOCS_ONLY_KEYS = {"sources", "note"}  # kept in the docs layer for docflow, never exported


class DocsLayerError(ValueError):
    pass


def load(path: Path) -> dict:
    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return (value.get("description") or "").strip() or None
    raise DocsLayerError(f"expected a description, got {value!r}")


def _operation(spec: dict, key: str, where: str) -> dict:
    try:
        method, path = key.split(" ", 1)
    except ValueError as exc:
        raise DocsLayerError(f"{where}: operation keys look like 'GET /v2/devices', not {key!r}") from exc
    op = (spec.get("paths", {}).get(path) or {}).get(method.lower())
    if not isinstance(op, dict):
        raise DocsLayerError(f"{where}: {key} is not an operation in the generated contract")
    return op


def _parameter(op: dict, name: str, key: str, where: str) -> dict:
    for param in op.get("parameters") or []:
        if param.get("name") == name:
            return param
    raise DocsLayerError(f"{where}: {key} has no parameter named {name!r}")


def _problem_response(description: str) -> dict:
    return {"description": description, "content": {PROBLEM_MEDIA_TYPE: {"schema": deepcopy(PROBLEM_REF)}}}


def apply_overlay(spec: dict, overlay: dict, problem_schema: dict | None, where: str = "overlay",
                  shared: bool = False) -> dict:
    """Return a copy of `spec` with the overlay's descriptions, errors, and deprecations.

    An error response set to null removes the one FastAPI declares (FastAPI declares 422 on
    every operation, even those with nothing to validate). A shared overlay skips schemas
    that this API doesn't use."""
    spec = deepcopy(spec)
    info = overlay.get("info") or {}
    if _text(info.get("description")):
        spec["info"]["description"] = _text(info["description"])
    if overlay.get("tags"):
        spec["tags"] = [{"name": name, "description": _text(text)} for name, text in overlay["tags"].items()]

    uses_problem = False
    for key, doc in (overlay.get("operations") or {}).items():
        op = _operation(spec, key, where)
        doc = doc or {}
        if doc.get("summary"):
            op["summary"] = doc["summary"].strip()
        description = _text(doc.get("description"))
        deprecation = doc.get("deprecated")
        if deprecation:
            notice = (f"**Deprecated** since {deprecation['since']}. This operation stops working on "
                      f"{deprecation['sunset']}. Use `{deprecation['replacement']}` instead.")
            description = f"{notice}\n\n{description}" if description else notice
            op["deprecated"] = True
            op["x-sunset"] = str(deprecation["sunset"])
            op["x-replacement"] = deprecation["replacement"]
        if description:
            op["description"] = description
        for name, text in (doc.get("parameters") or {}).items():
            _parameter(op, name, key, where)["description"] = _text(text)
        if doc.get("requestBody"):
            if "requestBody" not in op:
                raise DocsLayerError(f"{where}: {key} has no request body")
            op["requestBody"]["description"] = _text(doc["requestBody"])
        for code, text in (doc.get("responses") or {}).items():
            code = str(code)
            responses = op.setdefault("responses", {})
            if int(code) >= 400 and text is None:
                responses.pop(code, None)
            elif int(code) >= 400:
                responses[code] = _problem_response(_text(text))
                uses_problem = True
            elif code in responses:
                responses[code]["description"] = _text(text)
            else:
                raise DocsLayerError(f"{where}: {key} does not return {code}; the code decides success responses")

    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    if uses_problem:
        if not problem_schema:
            raise DocsLayerError(f"{where}: error responses need the ProblemDetail schema")
        schemas["ProblemDetail"] = deepcopy(problem_schema)
    for name, doc in (overlay.get("schemas") or {}).items():
        if name not in schemas and shared:
            continue
        if name not in schemas:
            raise DocsLayerError(f"{where}: schema {name!r} is not in the generated contract")
        schema = schemas[name]
        if _text(doc.get("description")):
            schema["description"] = _text(doc["description"])
        for field, text in (doc.get("properties") or {}).items():
            if field not in (schema.get("properties") or {}):
                raise DocsLayerError(f"{where}: schema {name} has no field {field!r}")
            schema["properties"][field]["description"] = _text(text)
    return spec


def apply_examples(spec: dict, examples: dict, where: str = "examples") -> dict:
    """Return a copy of `spec` with each documented step as a parameter, body, and response example."""
    spec = deepcopy(spec)
    for step in examples.get("steps") or []:
        if step.get("document") is False:
            continue
        key, name = step["operation"], step["name"]
        op = _operation(spec, key, f"{where} step {name}")
        summary = step.get("summary", "")
        for location in ("path", "query"):
            for param_name, value in (step.get(location) or {}).items():
                param = _parameter(op, param_name, key, f"{where} step {name}")
                param.setdefault("examples", {})[name] = {"summary": summary, "value": value}
        if step.get("body") is not None:
            content = op.get("requestBody", {}).get("content", {}).get("application/json")
            if content is None:
                raise DocsLayerError(f"{where} step {name}: {key} takes no JSON body")
            content.setdefault("examples", {})[name] = {"summary": summary, "value": step["body"]}
        status = str(step.get("status", ""))
        if "response" in step and step["response"] is not None:
            response = op.get("responses", {}).get(status)
            if response is None:
                raise DocsLayerError(f"{where} step {name}: {key} does not declare a {status} response")
            media = next(iter(response.get("content") or {}), None)
            if media is None:
                raise DocsLayerError(f"{where} step {name}: the {status} response of {key} has no body")
            response["content"][media].setdefault("examples", {})[name] = {"summary": summary, "value": step["response"]}
    return spec


def apply(spec: dict, overlay_path: Path, examples_path: Path, problem_schema: dict | None) -> dict:
    spec = apply_overlay(spec, load(overlay_path), problem_schema, where=overlay_path.name)
    shared_path = overlay_path.parent / "_shared.yaml"
    spec = apply_overlay(spec, {"schemas": load(shared_path).get("schemas") or {}}, problem_schema,
                         where=shared_path.name, shared=True)
    return apply_examples(spec, load(examples_path), where=examples_path.name)
