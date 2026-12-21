#!/usr/bin/env python3
"""Scan docs/**/*.md frontmatter for overdue review-cadence dates."""

from datetime import date, datetime, timedelta
from pathlib import Path
import yaml

DOCS_DIR = Path("docs")
EXCLUDED_DIRS = {"_templates", "_snippets", "stylesheets", "assets", "planning"}
CADENCE_DAYS = {"monthly": 30, "quarterly": 90, "biannual": 180, "annual": 365}

def main() -> None:
    today = date.today()
    overdue = []

    for md_file in DOCS_DIR.rglob("*.md"):
        if any(part in EXCLUDED_DIRS for part in md_file.parts):
            continue
        text = md_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        if not text.startswith("---\n"):
            continue
        parts = text.split("---\n", 2)
        if len(parts) < 3:
            continue

        meta = yaml.safe_load(parts[1]) or {}
        reviewed_str = str(meta.get("last-reviewed", "")).strip()
        cadence = str(meta.get("review-cadence", "quarterly")).strip().lower()
        owner = meta.get("owner", "tech-writing-guild")

        if not reviewed_str:
            continue

        try:
            reviewed_date = datetime.strptime(reviewed_str, "%Y-%m-%d").date()
            max_age = timedelta(days=CADENCE_DAYS.get(cadence, 90))
            if today - reviewed_date > max_age:
                overdue.append(f"- `{md_file}` (Owner: `{owner}`, Last reviewed: `{reviewed_str}`, Cadence: `{cadence}`)")
        except ValueError:
            overdue.append(f"- `{md_file}` (Invalid `last-reviewed` date format: `{reviewed_str}`)")

    if overdue:
        print("## Overdue Documentation Review Report\n")
        print("\n".join(overdue))
    else:
        print("All documentation pages are within their scheduled review cadence.")

if __name__ == "__main__":
    main()
