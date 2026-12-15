"""docflow tracks: General docs and API docs, two frameworks on one shared core (tracks.yaml)."""
from __future__ import annotations

import fnmatch
from functools import lru_cache

import yaml

from .common import PACKAGE_DIR


@lru_cache(maxsize=1)
def config() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "tracks.yaml").read_text(encoding="utf-8"))


def tracks() -> dict[str, dict]:
    return config()["tracks"]


def track_for(profile: str | None = None, path: str | None = None, front_matter: dict | None = None) -> str:
    """Front matter `track:` wins, then the profile, then the page's folder, then the default."""
    cfg = config()
    override = str((front_matter or {}).get("track") or "").lower()
    if override in cfg["tracks"]:
        return override
    if profile:
        for name, track in cfg["tracks"].items():
            if profile in track["profiles"]:
                return name
    if path:
        for name, globs in (cfg.get("paths") or {}).items():
            if any(fnmatch.fnmatch(path, g) for g in globs):
                return name
    return cfg["default"]


def profiles_for(track: str) -> list[str]:
    return list(tracks()[track]["profiles"])


def validate() -> list[str]:
    """Every profile belongs to exactly one track, and each track's style guide exists."""
    from . import profiles, style

    problems = []
    seen: dict[str, str] = {}
    for name, track in tracks().items():
        if track["style_guide"] not in style.guides():
            problems.append(f"track {name}: unknown style guide {track['style_guide']}")
        for profile in track["profiles"]:
            if profile in seen:
                problems.append(f"profile {profile} is in both {seen[profile]} and {name}")
            seen[profile] = name
            if style.guide_for(profile) != track["style_guide"]:
                problems.append(f"profile {profile}: track {name} uses {track['style_guide']} but styleguides.yaml maps it to {style.guide_for(profile)}")
    for profile in profiles.all_profiles():
        if profile not in seen:
            problems.append(f"profile {profile} is in no track")
    return problems
