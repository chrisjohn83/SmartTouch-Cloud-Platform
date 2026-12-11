"""Gather candidate evidence for a brief from the contract, existing pages, and the RAG index.

Everything gathered here is a *candidate*. The SME approves or rejects each item in the
brief PR; the drafter only ever sees approved evidence.
"""
from __future__ import annotations

from pathlib import Path

from .common import Finding
from .examples import check_page
from .openapi import load_operations
from .rag import RagClient, RagError

SNIPPET_CHARS = 400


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
        drift = len([c for c in conflicts if c["status"] == "open"])
        if drift:
            notes.append(f"Found {drift} open conflict(s) between current examples and the contract.")

    # 3. Related material already in the docs, via the SmartTouch RAG index.
    if rag is not None:
        queries = [brief["user_task"]] + [op.summary for op in operations if op.summary]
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
