"""Export one OpenAPI YAML document per SmartTouch API v2 surface.

Each document is the code's contract (FastAPI) plus the documentation layer in
docs/openapi/v2/overlays and docs/openapi/v2/examples (see docs_layer.py).

    python scripts/export_openapi.py           write the documents
    python scripts/export_openapi.py --check   exit 1 if a committed document is out of date
"""

from copy import deepcopy
from pathlib import Path
import sys

import yaml

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.main import app  # noqa: E402
from app.models import ProblemDetail  # noqa: E402
from app.version import API_VERSION  # noqa: E402

import docs_layer  # noqa: E402


SOURCE_OUTPUT = REPOSITORY_ROOT / "docs" / "openapi" / "v2"
ASSET_OUTPUT = REPOSITORY_ROOT / "docs" / "assets" / "openapi"
OVERLAYS = SOURCE_OUTPUT / "overlays"
EXAMPLES = SOURCE_OUTPUT / "examples"

APIS = {
    "device-api.yaml": {
        "asset_filename": "device-api-v2.yaml",
        "title": "SmartTouch Device API v2",
        "description": "Register, list, inspect, update, and deregister SmartTouch devices.",
        "path_prefix": "/v2/devices",
    },
    "deployment-api.yaml": {
        "asset_filename": "deployment-api-v2.yaml",
        "title": "SmartTouch Deployment API v2",
        "description": "Deploy services, manage revisions, roll back releases, and control canaries.",
        "path_prefix": "/v2/services",
    },
    "audit-log-api.yaml": {
        "asset_filename": "audit-log-api-v2.yaml",
        "title": "SmartTouch Audit Log API v2",
        "description": "Query immutable SmartTouch device and deployment audit events.",
        "path_prefix": "/v2/audit/events",
    },
}


def collect_schema_references(value: object) -> set[str]:
    references: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "$ref" and isinstance(item, str) and item.startswith("#/components/schemas/"):
                references.add(item.rsplit("/", 1)[-1])
            else:
                references.update(collect_schema_references(item))
    elif isinstance(value, list):
        for item in value:
            references.update(collect_schema_references(item))
    return references


def remove_unused_schemas(spec: dict) -> None:
    all_schemas = spec.get("components", {}).get("schemas", {})
    referenced = collect_schema_references(spec.get("paths", {}))
    pending = list(referenced)
    while pending:
        name = pending.pop()
        for nested in collect_schema_references(all_schemas.get(name, {})):
            if nested not in referenced:
                referenced.add(nested)
                pending.append(nested)
    spec["components"]["schemas"] = {
        name: schema for name, schema in all_schemas.items() if name in referenced
    }


def problem_schema() -> dict:
    schema = ProblemDetail.model_json_schema()
    schema["description"] = "An RFC 9457 Problem Details object, returned as application/problem+json for every error."
    return schema


def build_spec(title: str, description: str, path_prefix: str, asset_filename: str, docs: str | None = None) -> dict:
    combined = app.openapi()
    spec = deepcopy(combined)
    spec["info"] = {
        **spec["info"],
        "title": title,
        "description": description,
        "version": API_VERSION,
        "license": {
            "name": "Proprietary",
            "url": "https://docs.smarttouch.io/legal/license",
        },
    }
    spec["servers"] = [
        {"url": "http://127.0.0.1:8090", "description": "Local reference service"},
        {"url": "https://api.smarttouch.io", "description": "Production placeholder"},
    ]
    spec["paths"] = {
        path: value for path, value in spec["paths"].items() if path.startswith(path_prefix)
    }
    if docs:
        spec = docs_layer.apply(spec, OVERLAYS / docs, EXAMPLES / docs, problem_schema())
    remove_unused_schemas(spec)
    return spec


def render(filename: str, settings: dict) -> str:
    return yaml.safe_dump(
        build_spec(**settings, docs=filename),
        sort_keys=False,
        allow_unicode=True,
        width=110,
    )


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for filename, settings in APIS.items():
        content = render(filename, settings)
        targets = [SOURCE_OUTPUT / filename, ASSET_OUTPUT / settings["asset_filename"]]
        if check:
            stale += [t for t in targets if not t.is_file() or t.read_text(encoding="utf-8") != content]
            continue
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        print(f"Exported {filename}")
    for target in stale:
        print(f"Out of date: {target.relative_to(REPOSITORY_ROOT).as_posix()} (run python scripts/export_openapi.py)")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
