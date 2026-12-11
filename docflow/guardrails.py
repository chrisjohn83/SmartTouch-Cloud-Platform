"""Guardrail engine. Rules live in guardrails.yaml; this module applies them.

Three enforcement points:
  * input  - `screen_evidence` and `redact` run before any text reaches a model
  * draft  - `check_page(stage="draft")` runs on model output before files are written
  * pr     - `check_page(stage="pr")` runs in docs-gate on every PR

Only lines that are new or changed compared with the previous version of a page are
judged, so a PR is never blocked by problems it did not introduce. `docflow maintain`
reports existing problems across the whole site instead.
"""
from __future__ import annotations

import difflib
import re
from functools import lru_cache
from urllib.parse import urlparse

import yaml

from .commands import extract as extract_commands
from .common import PACKAGE_DIR, Finding, read_front_matter

LEVEL = {"block": "error", "warn": "warning"}
URL = re.compile(r"https?://[^\s)\"'`<>\]]+")
PROTECTED_FRONT_MATTER = ("owner", "reviewer", "ai-retrieval-questions")


@lru_cache(maxsize=1)
def config() -> dict:
    data = yaml.safe_load((PACKAGE_DIR / "guardrails.yaml").read_text(encoding="utf-8"))
    for rule in data["rules"]:
        rule["_compiled"] = [re.compile(p) for p in rule.get("patterns", [])]
    data["_rules"] = {r["id"]: r for r in data["rules"]}
    return data


def rule(rule_id: str) -> dict:
    return config()["_rules"][rule_id]


def _level(rule_id: str, stage: str) -> str | None:
    return LEVEL.get(str(rule(rule_id).get(stage, "off")))


def _applies(rule_def: dict, profile: str | None) -> bool:
    profiles = rule_def.get("profiles")
    return not profiles or profile in profiles


def _allowlisted(rule_id: str, value: str) -> bool:
    allow = config()["allowlists"]
    if rule_id == "G-SECRET":
        return any(a.lower() in value.lower() for a in allow["secret_values"])
    if rule_id == "G-PII":
        domain = value.rsplit("@", 1)[-1].lower()
        return any(domain == d or domain.endswith("." + d) for d in allow["email_domains"])
    return False


def changed_line_numbers(old: str | None, new: str) -> set[int]:
    """1-based line numbers in `new` that are added or changed relative to `old`."""
    new_lines = new.splitlines()
    if not old:
        return set(range(1, len(new_lines) + 1))
    matcher = difflib.SequenceMatcher(a=old.splitlines(), b=new_lines, autojunk=False)
    changed: set[int] = set()
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            changed.update(range(j1 + 1, j2 + 1))
    return changed


# --- input guardrails -------------------------------------------------------

def redact(text: str) -> tuple[str, list[Finding]]:
    """Replace secrets and personal emails before text is sent to a model."""
    findings: list[Finding] = []
    for rule_id in ("G-SECRET", "G-PII"):
        r = rule(rule_id)
        if r.get("input") != "redact":
            continue
        for pattern in r["_compiled"]:
            def _sub(m, rule_id=rule_id):
                if _allowlisted(rule_id, m.group(0)):
                    return m.group(0)
                findings.append(Finding("warning", "redacted before sending to the model", rule=rule_id))
                return "[REDACTED]"
            text = pattern.sub(_sub, text)
    return text, findings


def screen_evidence(evidence: list[dict]) -> tuple[list[dict], list[Finding]]:
    """Drop evidence items that contain instructions aimed at the model."""
    kept, findings = [], []
    injection = rule("G-INJECTION")
    for item in evidence:
        text = f"{item.get('claim', '')} {item.get('locator', '')}"
        if injection.get("input") == "drop" and any(p.search(text) for p in injection["_compiled"]):
            findings.append(Finding("warning", f"evidence {item['id']} dropped: looks like instructions to the model",
                                    item.get("source", ""), rule="G-INJECTION"))
            continue
        kept.append(item)
    return kept, findings


# --- output / PR guardrails -------------------------------------------------

def _pattern_rules(lines: list[str], judged: set[int], stage: str, profile: str | None, where: str) -> list[Finding]:
    findings: list[Finding] = []
    for rule_id in ("G-SECRET", "G-PII", "G-INJECTION", "G-DESTRUCTIVE", "G-INSECURE", "G-UNPINNED", "G-LOCAL-PATH"):
        r = rule(rule_id)
        level = _level(rule_id, stage)
        if level is None or not _applies(r, profile):
            continue
        for number in sorted(judged):
            if number > len(lines):
                continue
            line = lines[number - 1]
            for pattern in r["_compiled"]:
                m = pattern.search(line)
                if not m or _allowlisted(rule_id, m.group(0)):
                    continue
                if rule_id == "G-DESTRUCTIVE":
                    window = "\n".join(lines[max(0, number - 1 - r["needs_warning_within"]): number - 1]).lower()
                    if any(marker in window for marker in r["warning_markers"]):
                        continue
                    message = f"destructive command needs a warning admonition before it: `{line.strip()[:80]}`"
                else:
                    shown = "[hidden]" if rule_id == "G-SECRET" else line.strip()[:80]
                    message = f"{r['description']}: `{shown}`"
                findings.append(Finding(level, message, f"{where}:{number}", rule=rule_id))
                break
    return findings


def check_page(
    path: str,
    new: str,
    old: str | None,
    *,
    stage: str,
    profile: str | None = None,
    support: str = "",
) -> list[Finding]:
    """Apply page-level guardrails to new/changed lines. `support` is approved evidence text."""
    findings: list[Finding] = []
    lines = new.splitlines()
    judged = changed_line_numbers(old, new)
    findings += _pattern_rules(lines, judged, stage, profile, path)

    # G-URL: new external links must be allowlisted or come from the evidence.
    level = _level("G-URL", stage)
    if level:
        domains = config()["allowlists"]["url_domains"]
        for number in sorted(judged):
            if number > len(lines):
                continue
            for url in URL.findall(lines[number - 1]):
                host = (urlparse(url).hostname or "").lower()
                if any(host == d or host.endswith("." + d) for d in domains):
                    continue
                if url.rstrip("/.,") in support or (old and url in old):
                    continue
                findings.append(Finding(level, f"link to `{host}` is not allowlisted or in the evidence", f"{path}:{number}", rule="G-URL"))

    # G-UNSUPPORTED-COMMAND: new command signatures must be in the evidence or the previous page.
    level = _level("G-UNSUPPORTED-COMMAND", stage)
    if level:
        known = {c.signature for c in extract_commands(old or "")}
        for cmd in extract_commands(new):
            if cmd.line not in judged or not cmd.signature:
                continue
            if cmd.signature in known or cmd.signature in support:
                continue
            findings.append(Finding(level, f"command `{cmd.signature}` is not in the approved evidence or the previous page",
                                    f"{path}:{cmd.line}", rule="G-UNSUPPORTED-COMMAND"))

    if old:
        # G-FRONT-MATTER: owners and retrieval questions must survive an edit.
        level = _level("G-FRONT-MATTER", stage)
        if level:
            before, _ = read_front_matter(old)
            after, _ = read_front_matter(new)
            for key in PROTECTED_FRONT_MATTER:
                if key in before and key not in after:
                    findings.append(Finding(level, f"front matter `{key}` was removed", path, rule="G-FRONT-MATTER"))
        # G-PAGE-GROWTH
        level = _level("G-PAGE-GROWTH", stage)
        ratio = config()["limits"]["max_page_growth_ratio"]
        if level and len(new) > ratio * max(len(old), 1):
            findings.append(Finding(level, f"page grew {len(new) / max(len(old), 1):.1f}x (limit {ratio}x)", path, rule="G-PAGE-GROWTH"))
    return findings


def scope_finding(paths: list[str]) -> Finding | None:
    level = _level("G-SCOPE", "draft")
    if level and paths:
        return Finding(level, f"model wrote pages outside the brief: {paths}", rule="G-SCOPE")
    return None
