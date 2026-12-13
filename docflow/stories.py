"""Turn a documentation requirement into Jira stories (preview and export only).

The epic is the requirement; stories come from the reader tasks and, for installation
and deployment guides, from the output type's recommended page set in strategy.yaml.
Each story carries the acceptance criteria that fit it plus docflow's definition of done.
Export as JSON or as CSV in Jira's import format (Issue Id / Parent Id hierarchy).
"""
from __future__ import annotations

import csv
import io
import re

from . import plan as plans
from . import profiles

DEFINITION_OF_DONE = [
    "Page has a one-paragraph short description and follows the DITA {dita} structure",
    "Facts, commands, and values are approved by the SME as evidence",
    "docs-gate passes (no blocking guardrails)",
    "Ask SmartTouch answers “{question}” and cites the page",
]


FIX_VERBS = {"fix", "troubleshoot", "resolve", "debug", "recover", "diagnose"}


def _words(text: str) -> set[str]:
    """Significant words reduced to a 5-letter stem, so install/installation and verify/verification match."""
    return {w[:5] for w in plans._words(text) if len(w) > 2}


def _fit(text: str, candidate: dict) -> int:
    body = candidate["title"] + " " + candidate["purpose"] + " " + " ".join(candidate.get("tasks", []))
    score = len(_words(text) & _words(body))
    first = (re.findall(r"[a-z]+", text.lower()) or [""])[0]
    if first and first[:5] in _words(candidate["title"]):
        score += 2  # same leading verb: "Install …" fits "Install the tools"
    if first in FIX_VERBS and candidate["dita"] == "troubleshooting":
        score += 3
    return score


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "page"


def _question(title: str) -> str:
    t = title.strip().rstrip(".?")
    return f"How do I {t[0].lower() + t[1:]}?" if t else "How do I complete this task?"


def generate(requirement: dict) -> tuple[dict, list[dict]]:
    profile = requirement.get("output_type") or "user-guide"
    profiles.get(profile)  # validates the name
    template_name, template = plans.template_for(profile)
    audience = ", ".join(requirement.get("audience") or ["developer"])
    product = requirement.get("product_area") or "SmartTouch"
    tasks = [t.strip() for t in requirement.get("reader_tasks") or [] if t.strip()]
    criteria = [c.strip() for c in requirement.get("acceptance_criteria") or [] if c.strip()]
    problem = (requirement.get("problem") or "").strip()

    candidates: list[dict] = []
    # Recommended pages for installation and deployment guides.
    for page in template["ia"].get("page_set") or []:
        if page.get("required"):
            candidates.append({"title": page["title"].replace("{product}", product), "purpose": page["purpose"],
                               "dita": "troubleshooting" if page.get("role") == "troubleshooting"
                               else "concept" if page.get("role") == "explanation" else "task",
                               "slug": page["slug"]})
    # Reader tasks: matched to a recommended page, or a story of their own.
    for task in tasks:
        best = max(candidates, key=lambda c: _fit(task, c), default=None)
        if best and _fit(task, best) >= 2:
            best.setdefault("tasks", []).append(task)
        else:
            candidates.append({"title": task[0].upper() + task[1:], "purpose": task, "dita": "task", "slug": _slug(task), "tasks": [task]})
    if not candidates:
        candidates.append({"title": requirement.get("title") or "Document the change", "purpose": problem, "dita": "task",
                           "slug": _slug(requirement.get("title") or "page")})

    # Each acceptance criterion goes to the one story it fits best (ties: the earlier story).
    owner = {c: max(range(len(candidates)), key=lambda i: (_fit(c, candidates[i]), -i)) for c in criteria}
    stories = []
    for index, cand in enumerate(candidates, 1):
        mine = [c for c in criteria if owner[c] == index - 1]
        question = _question(cand["title"])
        dod = [d.format(dita=cand["dita"], question=question) for d in DEFINITION_OF_DONE]
        stories.append({
            "id": f"S{index}",
            "summary": f"Docs: {cand['title']}",
            "type": "Story",
            "as_a": audience,
            "i_want": (cand.get("tasks") or [cand["purpose"]])[0].rstrip("."),
            "so_that": (requirement.get("outcome") or "I can complete it without help").rstrip("."),
            "dita_type": cand["dita"],
            "slug": cand["slug"],
            "acceptance_criteria": mine,
            "definition_of_done": dod,
            "verify_question": question,
            "labels": ["docflow", profile, _slug(product)],
            "jira_key": "",
            "page": "",
            "action": "",
        })
    epic = {
        "summary": f"Docs: {requirement.get('title') or product}",
        "description": problem,
        "labels": ["docflow", profile],
        "template": template_name,
    }
    return epic, stories


def description(story: dict, requirement: dict) -> str:
    lines = [f"As a {story['as_a']}, I want to {story['i_want'][0].lower() + story['i_want'][1:]} so that {story['so_that'].lower()}.", ""]
    if requirement.get("target_release"):
        lines.append(f"Target release: {requirement['target_release']}")
    lines.append(f"Output: {requirement.get('output_type', 'user-guide')} page (DITA {story['dita_type']})")
    if story.get("page"):
        lines.append(f"Page: {story['page']} ({story.get('action') or 'create'})")
    lines += ["", "h3. Acceptance criteria"] + [f"* {c}" for c in story["acceptance_criteria"] or ["(none yet)"]]
    lines += ["", "h3. Definition of done"] + [f"* {d}" for d in story["definition_of_done"]]
    return "\n".join(lines)


def to_json(request: dict) -> dict:
    req = request["requirement"]
    return {"epic": {**request["epic"], "description": request["epic"].get("description", "")},
            "stories": [{**s, "description": description(s, req)} for s in request["stories"]]}


def to_csv(request: dict) -> str:
    """Jira CSV import: Issue Id / Parent Id link stories to the epic; one Labels column per label."""
    req = request["requirement"]
    max_labels = max([len(request["epic"].get("labels", []))] + [len(s["labels"]) for s in request["stories"]] or [1])
    header = ["Issue Id", "Parent Id", "Issue Type", "Summary", "Description", "Priority", "Due Date"] + ["Labels"] * max_labels
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    pad = lambda labels: labels + [""] * (max_labels - len(labels))
    priority = req.get("priority") or "Medium"
    due = req.get("due_date") or ""
    writer.writerow(["1", "", "Epic", request["epic"]["summary"], request["epic"].get("description", ""), priority, due]
                    + pad(request["epic"].get("labels", [])))
    for index, story in enumerate(request["stories"], 2):
        writer.writerow([str(index), "1", story.get("type", "Story"), story["summary"], description(story, req), priority, due]
                        + pad(story["labels"]))
    return out.getvalue()
