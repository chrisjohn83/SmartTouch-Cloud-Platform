"""Gather candidate evidence for a brief from the contract, existing pages, and the RAG index.

Everything gathered here is a *candidate*. The SME approves or rejects each item in the
brief PR; the drafter only ever sees approved evidence.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from . import guardrails
from .common import Finding
from .examples import check_page
from .openapi import load_operations
from .rag import RagClient, RagError

SNIPPET_CHARS = 600
DOCKER_KEYS = re.compile(r"^\s*(FROM|EXPOSE|CMD|ENTRYPOINT|ENV|ARG|WORKDIR|USER|HEALTHCHECK)\b", re.IGNORECASE)


def _flatten(data, prefix="") -> list[str]:
    if isinstance(data, dict):
        out = []
        for key, value in data.items():
            out += _flatten(value, f"{prefix}.{key}" if prefix else str(key))
        return out
    if isinstance(data, list) and all(not isinstance(v, (dict, list)) for v in data):
        return [f"{prefix} = {data}"]
    if isinstance(data, list):
        out = []
        for i, value in enumerate(data):
            out += _flatten(value, f"{prefix}[{i}]")
        return out
    return [f"{prefix} = {data}"]


def _markdown_section(text: str, heading: str) -> str:
    pattern = re.compile(rf"^(#+)\s*{re.escape(heading)}\s*$", re.IGNORECASE | re.MULTILINE)
    m = pattern.search(text)
    if not m:
        return ""
    level = len(m.group(1))
    end = re.compile(rf"^#{{1,{level}}}\s", re.MULTILINE).search(text, m.end())
    return text[m.end(): end.start() if end else len(text)].strip()


def file_evidence(root: Path, source: dict) -> list[tuple[str, str]]:
    """(locator, claim) pairs extracted from a repository file."""
    path = root / source["path"]
    text = path.read_text(encoding="utf-8", errors="replace")
    locator = source.get("locator", "")
    lines = text.splitlines()
    span = re.fullmatch(r"(\d+)-(\d+)", locator)
    if span:
        a, b = int(span.group(1)), int(span.group(2))
        return [(f"lines {a}-{b}", "\n".join(lines[a - 1: b]))]
    if locator:
        section = _markdown_section(text, locator)
        return [(locator, section)] if section else []
    name = path.name.lower()
    if name == "dockerfile" or name.endswith(".dockerfile"):
        return [(f"line {i}", line.strip()) for i, line in enumerate(lines, 1) if DOCKER_KEYS.match(line)]
    if name.startswith("requirements") and name.endswith(".txt"):
        deps = [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]
        return [("dependencies", "Python dependencies: " + "; ".join(deps))]
    if name.endswith((".yaml", ".yml", ".json")):
        try:
            data = json.loads(text) if name.endswith(".json") else yaml.safe_load(text)
        except Exception:
            return [("whole file", text[:SNIPPET_CHARS])]
        leaves = _flatten(data)
        return [(f"keys {i + 1}-{i + len(leaves[i:i + 12])}", "\n".join(leaves[i:i + 12])) for i in range(0, min(len(leaves), 60), 12)]
    if name.endswith(".md"):
        sections = re.split(r"^##\s+", text, flags=re.MULTILINE)[1:]
        return [(sec.splitlines()[0].strip(), "\n".join(sec.splitlines()[1:]).strip()) for sec in sections if sec.strip()]
    return [("first 40 lines", "\n".join(lines[:40]))]


def _next_id(evidence: list[dict]) -> int:
    nums = [int(e["id"][1:]) for e in evidence if str(e.get("id", "")).startswith("E") and e["id"][1:].isdigit()]
    return max(nums, default=0) + 1


def gather(brief: dict, root: Path, rag: RagClient | None, per_query: int = 3) -> tuple[dict, list[str]]:
    """Return the updated brief and a list of notes for the PR body."""
    notes: list[str] = []
    evidence = list(brief.get("evidence") or [])
    seen = {(e["source"], e.get("locator", "")) for e in evidence}
    conflicts = list(brief.get("conflicts") or [])
    counter = _next_id(evidence)

    def add(source: str, locator: str, claim: str, found_by: str) -> None:
        nonlocal counter
        if (source, locator) in seen:
            return
        seen.add((source, locator))
        evidence.append({
            "id": f"E{counter}", "source": source, "locator": locator,
            "claim": claim.strip()[:SNIPPET_CHARS], "status": "candidate", "found_by": found_by,
        })
        counter += 1

    # 1. The contract is the primary source of truth for API behaviour.
    contract = brief.get("contract")
    operations = []
    if contract and (root / contract["spec"]).is_file():
        known = load_operations(str(root / contract["spec"]))
        for op_id in contract["operations"]:
            if op_id in known:
                operations.append(known[op_id])
                add(contract["spec"], op_id, known[op_id].describe(), "contract")
        notes.append(f"Added contract evidence for {len(operations)} operation(s) from `{contract['spec']}`.")

    # 1b. Other sources of truth: repository files, SME notes, Jira issues, URLs.
    for source in brief.get("sources") or []:
        kind = source["kind"]
        if kind == "file" and source.get("path") and (root / source["path"]).is_file():
            items = file_evidence(root, source)
            for locator, claim in items:
                add(source["path"], locator, claim, "file")
            notes.append(f"Added {len(items)} item(s) from `{source['path']}`{' (' + source['locator'] + ')' if source.get('locator') else ''}.")
        elif kind == "note":
            facts = [line.strip("-* ").strip() for line in source.get("text", "").splitlines() if line.strip()]
            for i, fact in enumerate(facts, 1):
                add("SME note", f"fact {i}", fact, "human")
        elif kind in ("jira", "url") and source.get("summary"):
            add(source.get("key") or source.get("url") or kind, "", source["summary"], kind)

    # 2. Existing examples that disagree with the contract become open conflicts.
    if operations:
        prefixes = tuple(sorted({"/" + op.path.strip("/").split("/")[0] for op in operations}))
        all_ops = list(load_operations(str(root / contract["spec"])).values())
        known_conflicts = {c["description"] for c in conflicts}
        for page in brief["pages"]:
            path = root / page["path"]
            if not path.is_file():
                continue
            for finding in check_page(path, all_ops, prefixes):
                if finding.level != "error":
                    continue
                description = f"Example drift at {finding.where}: {finding.message}"
                if description not in known_conflicts:
                    conflicts.append({"description": description, "evidence": [], "status": "open"})
                    known_conflicts.add(description)
    drift = len([c for c in conflicts if c["status"] == "open" and c["description"].startswith("Example drift")])
    if drift:
        notes.append(f"Found {drift} open conflict(s) between current examples and the contract.")

    # 2b. Guardrail problems already on the pages become conflicts, so the SME decides
    #     whether the draft must fix them (record that decision as the resolution).
    known_conflicts = {c["description"] for c in conflicts}
    for page in brief["pages"]:
        path = root / page["path"]
        if not path.is_file():
            continue
        for finding in guardrails.check_page(page["path"], path.read_text(encoding="utf-8"), None,
                                             stage="pr", profile=brief.get("profile")):
            if finding.rule in ("G-UNSUPPORTED-COMMAND", "G-URL", "G-INJECTION"):
                continue
            description = f"Existing page issue {finding.rule} at {finding.where}: {finding.message}"
            if description not in known_conflicts:
                conflicts.append({"description": description, "evidence": [], "status": "open"})
                known_conflicts.add(description)

    # 3. Related material already in the docs, via the SmartTouch RAG index.
    if rag is not None:
        queries = [brief["user_task"]] + list(brief.get("must_cover") or []) + [op.summary for op in operations if op.summary]
        hits = 0
        for query in queries:
            try:
                results = rag.search(query, limit=per_query)
            except RagError as error:
                notes.append(f"RAG search skipped: {error}")
                break
            for result in results:
                source = result.get("source_path") or result.get("source_url") or "unknown"
                locator = " > ".join(result.get("heading_path") or []) or (result.get("heading") or "")
                before = len(evidence)
                add(source, locator, result.get("content") or "", "rag")
                hits += len(evidence) - before
        notes.append(f"Added {hits} candidate item(s) from the RAG index.")
    else:
        notes.append("RAG search not run (no RAG_URL). Add related-doc evidence by hand if needed.")

    # Input guardrail: evidence that tries to instruct the model never enters the brief.
    evidence, dropped = guardrails.screen_evidence(evidence)
    notes += [f"Guardrail {f.rule}: {f.message}" for f in dropped]

    brief["evidence"] = evidence
    brief["conflicts"] = conflicts
    return brief, notes


def summary_markdown(brief: dict, notes: list[str], findings: list[Finding]) -> str:
    lines = [f"## Brief for {brief['id']}: {brief['title']}", ""]
    lines += [f"- {n}" for n in notes]
    lines += ["", "### SME review checklist", "",
              "- [ ] Set each evidence item's `status` to `approved` or `rejected`.",
              "- [ ] Resolve every conflict (fix the source or record a `resolution`).",
              "- [ ] Confirm audience, user task, pages, and the verify question.",
              "- [ ] Set `status: ready`, then approve and merge this PR.", ""]
    if findings:
        lines += ["### Validation", ""] + [f.line() for f in findings]
    return "\n".join(lines) + "\n"
