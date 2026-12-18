"""Shared helpers: findings, git diffs, front matter, and CI summaries."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass
class Finding:
    level: str  # "error" | "warning" | "info"
    message: str
    where: str = ""
    rule: str = ""  # guardrail or eval id, e.g. G-SECRET or E-STRUCTURE

    def line(self) -> str:
        icon = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}.get(self.level, "-")
        loc = f"`{self.where}`: " if self.where else ""
        rule = f"**{self.rule}** " if self.rule else ""
        return f"- {icon} {rule}{loc}{self.message}"


def has_errors(findings: list[Finding]) -> bool:
    return any(f.level == "error" for f in findings)


def render_findings(title: str, findings: list[Finding]) -> str:
    if not findings:
        return f"### {title}\n\n✅ No findings.\n"
    body = "\n".join(f.line() for f in findings)
    return f"### {title}\n\n{body}\n"


def write_step_summary(markdown: str) -> None:
    """Append to the GitHub Actions job summary when running in CI."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(markdown + "\n")


def changed_files(base_ref: str, root: Path) -> list[str]:
    """Files changed between base_ref and HEAD (added, copied, modified, renamed)."""
    result = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=ACMR", f"{base_ref}...HEAD"],
        cwd=root, capture_output=True, text=True, check=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def read_front_matter(text: str) -> tuple[dict, str]:
    match = FRONT_MATTER.match(text)
    if not match:
        return {}, text
    try:
        data = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        data = {}
    return (data if isinstance(data, dict) else {}), text[match.end():]


def page_url(site_url: str, page_path: str) -> str:
    """Map docs/a/b.md -> {site}/a/b/ and docs/a/index.md -> {site}/a/ (MkDocs default URLs)."""
    rel = page_path.removeprefix("docs/").removesuffix(".md")
    if rel == "index":
        rel = ""
    elif rel.endswith("/index"):
        rel = rel[: -len("/index")]
    base = site_url.rstrip("/")
    return f"{base}/{rel}/" if rel else f"{base}/"


def docs_relative(path: str) -> str:
    """Normalise any path that contains a docs/ segment to the part after docs/."""
    path = path.replace("\\", "/")
    while path.startswith("./") or path.startswith("../"):
        path = path.split("/", 1)[1]
    if path.startswith("docs/"):
        return path[len("docs/"):]
    if "/docs/" in path:
        return path.rsplit("/docs/", 1)[1]
    return path
