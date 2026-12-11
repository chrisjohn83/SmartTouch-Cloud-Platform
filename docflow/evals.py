"""Advisory draft evals: flag gaps and unsupported specifics for reviewers.

These findings are posted to the PR but are NOT part of the required gate. Promote a
check to blocking only after reviewers have confirmed it is accurate on real drafts.
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import Finding, read_front_matter
from .openapi import load_operations

CODE_SPAN = re.compile(r"`([^`\n]{2,60})`")
FENCE = re.compile(r"^```.*?^```", re.DOTALL | re.MULTILINE)
REQUIRED_FRONT_MATTER = ("owner", "last-reviewed", "ai-retrieval-questions")
METHOD_PATH = re.compile(r"^(GET|POST|PUT|PATCH|DELETE)\s+(/\S+)$")
LEFTOVERS = re.compile(r"\b(TODO|TBD|FIXME|XXX)\b|\?\?\?")


def _support_text(brief: dict, root: Path) -> str:
    parts = [e["claim"] + " " + e.get("locator", "") for e in brief.get("evidence") or [] if e["status"] == "approved"]
    contract = brief.get("contract")
    if contract and (root / contract["spec"]).is_file():
        parts.append((root / contract["spec"]).read_text(encoding="utf-8"))
    return "\n".join(parts)


def run(brief: dict, root: Path, changed: list[str] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    support = _support_text(brief, root)
    page_texts: dict[str, str] = {}
    operations = []
    contract = brief.get("contract")
    if contract and (root / contract["spec"]).is_file():
        operations = list(load_operations(str(root / contract["spec"])).values())

    def supported(span: str, own_code: str) -> bool:
        if span in support or span in own_code or span.startswith(("http", "$")):
            return True
        m = METHOD_PATH.match(span)
        return bool(m) and any(op.method == m.group(1).lower() and op.path_regex().match(m.group(2)) for op in operations)

    for page in brief["pages"]:
        path = root / page["path"]
        if not path.is_file():
            findings.append(Finding("warning", "page in the brief does not exist yet", page["path"]))
            continue
        text = path.read_text(encoding="utf-8")
        page_texts[page["path"]] = text
        if changed is not None and page["path"] not in changed:
            findings.append(Finding("warning", "page is in the brief but not changed in this PR", page["path"]))

        meta, body = read_front_matter(text)
        for key in REQUIRED_FRONT_MATTER:
            if key not in meta:
                findings.append(Finding("warning", f"front matter is missing `{key}`", page["path"]))

        for m in LEFTOVERS.finditer(body):
            line = body[: m.start()].count("\n") + 1
            findings.append(Finding("warning", f"leftover marker `{m.group(0)}`", f"{page['path']} (body line {line})"))

        # Inline code in prose usually names a field, value, or command. Values the page's
        # own examples already use (sample IDs, tokens) are consistent, so they don't count.
        own_code = "\n".join(FENCE.findall(body)) + "\n" + text[: len(text) - len(body)]
        prose = FENCE.sub("", body)
        unsupported = sorted({span for span in CODE_SPAN.findall(prose) if not supported(span, own_code)})
        if unsupported and support:
            findings.append(Finding(
                "info",
                "inline terms not found in approved evidence or the contract; confirm with the SME: "
                + ", ".join(f"`{s}`" for s in unsupported[:15]),
                page["path"],
            ))

    if operations:
        known = load_operations(str(root / contract["spec"]))
        combined = "\n".join(page_texts.values())
        for op_id in contract["operations"]:
            op = known.get(op_id)
            if op is None:
                continue
            if not op.mentioned_in(combined):
                findings.append(Finding("warning", f"no page mentions `{op.method.upper()} {op.path}` ({op_id})"))
    return findings
