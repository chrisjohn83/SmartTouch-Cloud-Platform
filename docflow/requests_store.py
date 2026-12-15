"""Documentation requests: the intake record the docflow interface works from.

Stored as requests/<REQ-n>.yaml in the repository, so requirements, the Jira stories
drafted from them, coverage results, and the activity log are versioned with the docs.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import yaml

from .brief import _Dumper

REQUESTS_DIR = "requests"
PHASES = ["intake", "stories", "coverage", "brief", "ia", "draft", "review", "channels", "verify"]
ROLES = {"pm": "Product or project manager", "writer": "Writer", "sme": "SME or reviewer"}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def path_for(root: Path, request_id: str) -> Path:
    if not re.fullmatch(r"REQ-\d+", request_id):
        raise ValueError(f"bad request id {request_id!r}")
    return root / REQUESTS_DIR / f"{request_id}.yaml"


def list_all(root: Path) -> list[dict]:
    folder = root / REQUESTS_DIR
    items = []
    for path in sorted(folder.glob("REQ-*.yaml"), key=lambda p: int(p.stem.split("-")[1])) if folder.is_dir() else []:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        items.append(data)
    return items


def load(root: Path, request_id: str) -> dict:
    path = path_for(root, request_id)
    if not path.is_file():
        raise FileNotFoundError(request_id)
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def save(root: Path, data: dict) -> dict:
    data["updated"] = now()
    path = path_for(root, data["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
    return data


def next_id(root: Path) -> str:
    numbers = [int(r["id"].split("-")[1]) for r in list_all(root) if r.get("id")]
    return f"REQ-{max(numbers, default=0) + 1}"


def log(data: dict, who: str, role: str, action: str, detail: str = "") -> None:
    data.setdefault("activity", []).append({"at": now(), "who": who or "anonymous", "role": role, "action": action, "detail": detail})


def create(root: Path, requirement: dict, who: str, role: str) -> dict:
    data = {
        "id": next_id(root),
        "title": requirement.get("title") or "Untitled request",
        "phase": "intake",
        "created": now(),
        "updated": now(),
        "requester": who,
        "requirement": requirement,
        "epic": {},
        "stories": [],
        "coverage": {},
        "briefs": [],
        "activity": [],
    }
    log(data, who, role, "created the request")
    return save(root, data)


def advance(data: dict, phase: str) -> None:
    """Move the request forward to `phase` (never backwards)."""
    if PHASES.index(phase) > PHASES.index(data.get("phase", "intake")):
        data["phase"] = phase
