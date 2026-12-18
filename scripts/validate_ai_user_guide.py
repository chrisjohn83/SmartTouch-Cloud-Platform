"""Validate governed AI-assisted SmartTouch user-guide topics."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


REQUIRED_SECTIONS = (
    "Before you begin",
    "Procedure",
    "Expected result",
    "Troubleshooting",
    "Related information",
)
REQUIRED_METADATA = (
    "title",
    "content_type",
    "ai_assisted",
    "authoring_tool",
    "review_status",
    "documentation_owner",
    "technical_owner",
    "source_file",
    "prompt_version",
    "model",
    "last_validated",
)
PLACEHOLDER_PATTERN = re.compile(r"\[SME INPUT REQUIRED(?::[^\]]+)?\]", re.IGNORECASE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--mode", choices=("draft", "published"), required=True)
    return parser.parse_args()


def markdown_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return sorted(path.rglob("*.md"))


def front_matter(content: str) -> dict[str, str]:
    if not content.startswith("---\n"):
        return {}
    closing = content.find("\n---\n", 4)
    if closing == -1:
        return {}

    values: dict[str, str] = {}
    for line in content[4:closing].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip().strip('"\'')
    return values


def validate(path: Path, mode: str) -> tuple[list[str], list[str]]:
    content = path.read_text(encoding="utf-8")
    metadata = front_matter(content)

    # Published docs without user-guide metadata belong to the existing content
    # set and are outside this workflow.
    if mode == "published" and metadata.get("content_type") != "user-guide":
        return [], []

    errors: list[str] = []
    warnings: list[str] = []

    for key in REQUIRED_METADATA:
        if not metadata.get(key):
            errors.append(f"missing front-matter field: {key}")

    if metadata.get("content_type") not in (None, "user-guide"):
        errors.append("content_type must be user-guide")

    if metadata.get("ai_assisted", "").lower() != "true":
        errors.append("ai_assisted must be true")

    if metadata.get("authoring_tool") != "MadCap Flare":
        errors.append("authoring_tool must be MadCap Flare")

    if mode == "draft" and metadata.get("review_status") != "ai-draft":
        errors.append("draft review_status must be ai-draft")

    if mode == "published":
        if metadata.get("review_status") != "approved":
            errors.append("published review_status must be approved")
        if metadata.get("last_validated") in (None, "", "pending"):
            errors.append("published last_validated must contain a validation date")

    for section in REQUIRED_SECTIONS:
        if not re.search(rf"^##\s+{re.escape(section)}\s*$", content, re.MULTILINE):
            errors.append(f"missing section: {section}")

    if not re.search(r"^\s*1\.\s+\S", content, re.MULTILINE):
        errors.append("Procedure must contain a numbered list beginning with 1.")

    placeholders = PLACEHOLDER_PATTERN.findall(content)
    if placeholders and mode == "published":
        errors.append("published topic contains unresolved SME input markers")
    elif placeholders:
        warnings.append(f"draft contains {len(placeholders)} SME input marker(s)")

    if re.search(r"\b(TODO|TBD)\b", content, re.IGNORECASE):
        errors.append("replace TODO or TBD with a specific SME input marker")

    return errors, warnings


def main() -> int:
    args = parse_args()
    if not args.path.exists():
        print(f"Path not found: {args.path}", file=sys.stderr)
        return 2

    files = markdown_files(args.path)
    failures = 0
    checked = 0

    for path in files:
        errors, warnings = validate(path, args.mode)
        if args.mode == "published" and not errors and not warnings:
            metadata = front_matter(path.read_text(encoding="utf-8"))
            if metadata.get("content_type") != "user-guide":
                continue

        checked += 1
        print(f"\n{path}")
        for warning in warnings:
            print(f"  WARNING: {warning}")
        for error in errors:
            print(f"  ERROR: {error}")
        if errors:
            failures += 1
        elif not warnings:
            print("  OK")

    print(f"\nChecked {checked} AI-assisted user-guide topic(s).")
    if failures:
        print(f"Validation failed for {failures} topic(s).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
