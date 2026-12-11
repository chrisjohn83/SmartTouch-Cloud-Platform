"""Extract shell commands from Markdown so evals and guardrails can reason about them."""
from __future__ import annotations

import re
from dataclasses import dataclass

SHELL_LANGS = {"bash", "sh", "shell", "zsh", "console", "powershell", "pwsh", "ps", "ps1", "cmd", "bat"}
FENCE = re.compile(r"^```[ \t]*([\w+-]*)[^\n]*\n(.*?)^```", re.DOTALL | re.MULTILINE)
PROMPT = re.compile(r"^\s*(\$|PS [^>]*>|PS>|>|#)\s+")
ASSIGNMENT = re.compile(r"^\s*(\$[\w:]+|[A-Z_][A-Z0-9_]*)\s*=")
# Lines that are not commands in their own right.
SKIP = re.compile(r"^\s*($|#|//|REM\b|\}|\)|@\{|\]|-[A-Za-z]+\s|[A-Za-z_]+\s*=\s*@?\{?)")


@dataclass
class Command:
    text: str          # the whole logical line, continuations joined
    signature: str     # program plus up to two sub-commands, e.g. "stctl remote-access probe"
    line: int          # 1-based line number in the Markdown file
    lang: str


def _signature(text: str) -> str:
    text = re.split(r"\s#\s|\s#$", text, maxsplit=1)[0]  # drop trailing shell comments
    tokens = re.findall(r"[^\s\"'`|;&]+", text)
    if not tokens:
        return ""
    words = [tokens[0].lstrip(".\\/")]
    rest = tokens[1:]
    if len(rest) >= 2 and rest[0] == "-m":  # python -m module
        words, rest = [words[0], "-m", rest[1]], rest[2:]
        return " ".join(words + [t for t in rest[:1] if not t.startswith("-") and ":" not in t])
    for token in rest:
        if token.startswith(("-", "$", "<", "{", "@", "\"", "'", "/", ".", "~", "http")) or "=" in token or ":" in token:
            break
        if len(words) == 3:
            break
        words.append(token)
    return " ".join(words)


def extract(markdown: str) -> list[Command]:
    commands: list[Command] = []
    for fence in FENCE.finditer(markdown):
        lang = (fence.group(1) or "").lower()
        if lang not in SHELL_LANGS:
            continue
        start_line = markdown[: fence.start(2)].count("\n") + 1
        lines = fence.group(2).split("\n")
        i = 0
        while i < len(lines):
            first = i
            text = lines[i]
            while text.rstrip().endswith(("\\", "`")) and i + 1 < len(lines):
                i += 1
                text = text.rstrip()[:-1] + " " + lines[i].strip()
            i += 1
            text = PROMPT.sub("", text).strip()
            if not text or SKIP.match(text) or (ASSIGNMENT.match(text) and "|" not in text):
                continue
            commands.append(Command(text, _signature(text), start_line + first, lang))
    return commands


def code_line_numbers(markdown: str) -> set[int]:
    """1-based line numbers that are inside fenced code blocks (any language)."""
    numbers: set[int] = set()
    for fence in FENCE.finditer(markdown):
        start = markdown[: fence.start(2)].count("\n") + 1
        numbers.update(range(start, start + fence.group(2).count("\n") + 1))
    return numbers
