"""docflow API docs framework: the API track's own workflow on the shared docflow engine.

Phases, each with a module here and a page in the /api-docs interface:

  contract     the generated OpenAPI documents and how complete they are (contract.py)
  reference    the docs layer: descriptions and errors on top of the code (contract.py)
  grounding    E-GROUND: every sentence traced to code, contract, examples, or docs (ground.py)
  style        E-STYLE with the Google developer documentation style guide, on the
               descriptions inside the contract (ground.py)
  playground   E-EXAMPLES: test data per operation, run against a fresh sandbox (playground.py)
  guides       onboarding, authentication, and usage guides: coverage of operations (guides.py)
  versioning   E-VERSION: semantic version, breaking changes, deprecation, changelog (versioning.py)
  review       G-API2: a checklist per operation, signed by writer and SME (reviews.py)

Configuration: docflow/apidocs.yaml.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from ..common import PACKAGE_DIR

METHODS = ("get", "put", "post", "patch", "delete")


@lru_cache(maxsize=1)
def config() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "apidocs.yaml").read_text(encoding="utf-8"))


def apis() -> dict[str, dict]:
    return config()["apis"]


def api(name: str) -> dict:
    try:
        return apis()[name]
    except KeyError as exc:
        raise KeyError(f"unknown API {name!r}; choose from {', '.join(apis())}") from exc


def read_yaml(root: Path, rel: str) -> dict:
    path = root / rel
    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def spec(root: Path, name: str) -> dict:
    return read_yaml(root, api(name)["spec"])


def operations(spec_doc: dict):
    """(key, method, path, operation) in document order; key looks like 'GET /v2/devices'."""
    for path, item in (spec_doc.get("paths") or {}).items():
        for method in METHODS:
            op = (item or {}).get(method)
            if isinstance(op, dict):
                yield f"{method.upper()} {path}", method, path, op


def resolve(spec_doc: dict, node, depth: int = 0):
    """Follow local $refs (not recursively into the result)."""
    while isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/") and depth < 20:
        target = spec_doc
        for part in node["$ref"][2:].split("/"):
            target = target.get(part, {})
        node, depth = target, depth + 1
    return node


def version(root: Path) -> str:
    import re

    text = (root / config()["version_file"]).read_text(encoding="utf-8")
    match = re.search(r'^API_VERSION\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise ValueError(f"{config()['version_file']} doesn't set API_VERSION")
    return match.group(1)
