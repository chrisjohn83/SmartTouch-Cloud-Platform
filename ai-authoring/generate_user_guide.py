"""Generate a governed SmartTouch user-guide draft from approved notes."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from openai import OpenAI


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "user-guide.md"
PROMPTS_ROOT = Path(__file__).resolve().parent / "prompts"
DRAFTS_ROOT = Path(__file__).resolve().parent / "drafts"
DOCS_ROOT = REPOSITORY_ROOT / "docs"
DEFAULT_MODEL = os.getenv("AI_AUTHORING_MODEL", "gpt-5.4-mini")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate an AI-assisted SmartTouch user-guide draft."
    )
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prompt", type=Path, default=PROMPT_PATH)
    parser.add_argument("--title", required=True)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--doc-owner", required=True)
    parser.add_argument("--technical-owner", required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    return parser.parse_args()


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def yaml_text(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main() -> int:
    args = parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    prompt_path = args.prompt.resolve()

    if not source.is_file():
        raise SystemExit(f"Source file not found: {source}")

    if not prompt_path.is_file():
        raise SystemExit(f"Prompt file not found: {prompt_path}")

    if not is_within(prompt_path, PROMPTS_ROOT.resolve()):
        raise SystemExit(f"Prompt must be inside {PROMPTS_ROOT}")

    if is_within(output, DOCS_ROOT.resolve()):
        raise SystemExit(
            "Refusing to write an AI draft into docs/. Generate it in "
            "ai-authoring/drafts/ and complete human review first."
        )

    if not is_within(output, DRAFTS_ROOT.resolve()):
        raise SystemExit(f"Output must be inside {DRAFTS_ROOT}")

    prompt = prompt_path.read_text(encoding="utf-8")
    approved_source = source.read_text(encoding="utf-8")

    user_input = f"""# Draft request

Title: {args.title}
Audience: {args.audience}
User task: {args.task}

# Approved source material

{approved_source}
"""

    response = OpenAI().responses.create(
        model=args.model,
        input=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": user_input},
        ],
    )
    draft = getattr(response, "output_text", None)
    if not draft:
        raise SystemExit("The AI response did not contain output text.")

    relative_source = source
    relative_prompt = prompt_path
    try:
        relative_source = source.relative_to(REPOSITORY_ROOT)
    except ValueError:
        pass

    try:
        relative_prompt = prompt_path.relative_to(REPOSITORY_ROOT)
    except ValueError:
        pass

    front_matter = "\n".join(
        [
            "---",
            f"title: {yaml_text(args.title)}",
            "content_type: user-guide",
            "ai_assisted: true",
            f"authoring_tool: {yaml_text('MadCap Flare')}",
            "review_status: ai-draft",
            f"audience: {yaml_text(args.audience)}",
            f"user_task: {yaml_text(args.task)}",
            f"documentation_owner: {yaml_text(args.doc_owner)}",
            f"technical_owner: {yaml_text(args.technical_owner)}",
            f"source_file: {yaml_text(relative_source.as_posix())}",
            f"prompt_version: {yaml_text(relative_prompt.as_posix())}",
            f"model: {yaml_text(args.model)}",
            "last_validated: pending",
            "---",
            "",
        ]
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(front_matter + draft.strip() + "\n", encoding="utf-8")
    print(f"Draft written to {output}")
    print("Next: resolve SME markers, test the procedure, and complete human review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
