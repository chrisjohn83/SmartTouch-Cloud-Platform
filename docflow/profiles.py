"""Documentation profiles (profiles.yaml): structure and checks per kind of guide."""
from __future__ import annotations

from functools import lru_cache

import yaml

from .common import PACKAGE_DIR

API_PROFILES = {"api-how-to", "api-reference"}


@lru_cache(maxsize=1)
def all_profiles() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "profiles.yaml").read_text(encoding="utf-8"))["profiles"]


def get(name: str) -> dict:
    profiles = all_profiles()
    if name not in profiles:
        raise KeyError(f"unknown profile {name!r}; choose one of {', '.join(profiles)}")
    return profiles[name]


def diataxis(brief: dict) -> str:
    return brief.get("doc_type") or get(brief["profile"])["diataxis"]
