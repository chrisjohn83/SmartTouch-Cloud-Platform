"""The docflow governance model: who decides, what is enforced, what is measured, and how
the measurements are kept honest.

Four layers, all read from the live configuration so the interface always shows what
actually runs:

  1. Human gates   - decisions only people make (states.yaml human_gates, plan sign-offs)
  2. Guardrails    - hard limits that block (guardrails.yaml, guardrails.py, workflows)
  3. Evals         - advisory quality measurements (evals.py), scored on every PR
  4. Assurance     - the golden suite and reviewer calibration, which decide when an
                     eval is accurate enough to become a guardrail

`request_status` applies the model to one documentation request: which gates have
passed, who passed them, and what is still open.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import yaml

from . import golden, guardrails
from .common import PACKAGE_DIR

PRINCIPLES = [
    "People decide; automation prepares and checks. docflow never merges a pull request and never leaves a human-gate stage.",
    "Guardrails block, evals advise. A rule becomes blocking only after it has proven accurate on labelled cases and real reviews.",
    "Only approved evidence reaches the drafter, and every new command, version, or port in a draft must trace back to it.",
    "Every decision is a file in Git: requests, briefs, plans, and signatures are reviewed in pull requests and kept in history.",
]

STAGES = [
    {"id": "input", "name": "Input", "when": "Before anything reaches a model (evidence, page text, prompt)",
     "effect": "Secrets and personal emails are redacted; evidence with instructions to the model is dropped; oversized prompts are refused"},
    {"id": "draft", "name": "Draft output", "when": "On the model's reply, before any file is written",
     "effect": "block rejects the whole draft; nothing is written and the findings are reported"},
    {"id": "pr", "name": "Pull request", "when": "In docs-gate, on lines added by any pull request (human or bot)",
     "effect": "block fails the required docs-gate check; warn only reports"},
]

PROCESS_GUARDRAILS = [
    {"id": "P-HUMAN-GATES", "rule": "docflow never merges a pull request and never moves work out of a human-gate stage",
     "enforced_by": "states.yaml, docflow jira, workflow permissions"},
    {"id": "P-BRIEF-READY", "rule": "Drafting refuses a brief that is not ready or has open conflicts",
     "enforced_by": "docflow brief validate --require-ready, docflow-draft.yml"},
    {"id": "P-PLAN-APPROVED", "rule": "Drafting refuses unless the IA plan is approved and signed by the content lead, writer, and SME",
     "enforced_by": "docflow plan validate --require-approved, the interface's sign-off"},
    {"id": "P-APPROVED-EVIDENCE", "rule": "The drafter only sees approved evidence; output citing anything else is rejected",
     "enforced_by": "docflow draft"},
    {"id": "P-SCOPE", "rule": "The drafter may only write the pages listed in the brief",
     "enforced_by": "G-SCOPE at the draft stage"},
    {"id": "P-REUSE", "rule": "Unknown keys, missing snippets, and unbalanced conditions fail the build",
     "enforced_by": "docflow reuse check in docs-gate, mkdocs build --strict"},
    {"id": "P-DITA-STRICT", "rule": "PDF and HTML5 outputs build in DITA-OT strict mode; invalid DITA fails the PR",
     "enforced_by": "docflow-channels.yml"},
    {"id": "P-KILL-SWITCH", "rule": "Bot tokens are scoped to one repository; DOCFLOW_ENABLED=false stops every trigger",
     "enforced_by": "repository variables, GitHub App permissions"},
]

EVALS = [
    {"id": "E-STRUCTURE", "measures": "The page has the sections its profile requires", "how": "Heading patterns from profiles.yaml; overview pages are exempt"},
    {"id": "E-PROCEDURE", "measures": "Steps are ordered, not too long, and precise", "how": "Numbered steps, at most 12, no vague wording or TODO markers, sentences of 30 words or fewer"},
    {"id": "E-CLAIMS", "measures": "New specifics are traceable", "how": "Every added command, inline term, version, and port appears in approved evidence, the contract, or the previous page"},
    {"id": "E-COVERAGE", "measures": "The brief's acceptance criteria are met", "how": "Each must_cover item's key words appear on the pages"},
    {"id": "E-CONTRACT", "measures": "API examples match the OpenAPI contract", "how": "Method, path, and body fields against the spec (API profiles)"},
    {"id": "E-DITA", "measures": "Each page is a well-formed DITA topic in Markdown", "how": "Short description, element order for the topic type, one-action steps"},
    {"id": "E-REUSE", "measures": "Single-sourcing", "how": "Changed lines that hard-code a key's value or copy a snippet's text"},
    {"id": "E-OUTLINE", "measures": "The draft follows the approved IA plan", "how": "Approved title, outline headings in order, links, retrieval questions"},
    {"id": "E-JUDGE", "measures": "Rubric: accuracy, completeness, task focus, clarity, safety (1-5)", "how": "Optional LLM judge with the versioned prompt judge_v1; sees approved evidence only", "optional": True},
    {"id": "Retrieval", "measures": "The RAG index still retrieves the right pages", "how": "ai_docs.evaluate_retrieval on the rebuilt index after publishing", "after_publish": True},
    {"id": "Citation", "measures": "SmartTouch answers the brief's question by citing the new page", "how": "docflow verify after publishing", "after_publish": True},
]

# Which controls apply in each interface phase. Ids refer to the lists above, the
# guardrail rules in guardrails.yaml, and the gates below.
PHASE_CONTROLS = {
    "intake":   {"gates": ["G1"], "guardrails": [], "evals": [], "note": "The requirement and its acceptance criteria become the definition of done."},
    "stories":  {"gates": [], "guardrails": [], "evals": [], "note": "Every story carries docflow's definition of done; nothing is sent to Jira automatically."},
    "coverage": {"gates": [], "guardrails": [], "evals": [], "note": "Checks for duplicate content before anything new is written."},
    "brief":    {"gates": ["G2"], "guardrails": ["G-SECRET", "G-PII", "G-INJECTION"], "stage": "input", "evals": [],
                 "note": "Evidence is screened by the input guardrails; only the SME can approve it."},
    "ia":       {"gates": ["G3"], "guardrails": ["P-PLAN-APPROVED"], "evals": ["E-OUTLINE", "E-DITA"],
                 "note": "The approved plan is what E-OUTLINE and E-DITA score the draft against."},
    "draft":    {"gates": [], "guardrails": ["P-BRIEF-READY", "P-PLAN-APPROVED", "P-APPROVED-EVIDENCE", "P-SCOPE"], "stage": "draft", "evals": [],
                 "note": "Every draft-stage guardrail can reject an AI draft before a file is written."},
    "review":   {"gates": ["G4"], "guardrails": [], "stage": "pr", "evals": ["E-STRUCTURE", "E-PROCEDURE", "E-CLAIMS", "E-COVERAGE", "E-CONTRACT", "E-DITA", "E-REUSE", "E-OUTLINE", "E-JUDGE"],
                 "note": "Blocking guardrails fail docs-gate; evals are posted as advisory scores."},
    "channels": {"gates": [], "guardrails": ["P-REUSE", "P-DITA-STRICT"], "evals": [], "note": "Each output must build cleanly from the same source."},
    "verify":   {"gates": [], "guardrails": [], "evals": ["Retrieval", "Citation"], "note": "Checks after publishing that readers and SmartTouch can find the page."},
}

GATES = [
    {"id": "G1", "name": "Requirement accepted", "phase": "intake", "jira": "Intake → Evidence", "who": "PM or writer",
     "decides": "The need is real and the acceptance criteria are testable"},
    {"id": "G2", "name": "Brief approved", "phase": "brief", "jira": "Brief Review → IA Review", "who": "SME",
     "decides": "Every piece of evidence is approved or rejected, conflicts are resolved, the facts are right"},
    {"id": "G3", "name": "Structure approved", "phase": "ia", "jira": "IA Review → Drafting", "who": "Content lead, writer, and SME (all three sign)",
     "decides": "The content strategy, page set, DITA topic types, and outlines are right before any drafting"},
    {"id": "G4", "name": "Content approved", "phase": "review", "jira": "In Review → Approved", "who": "Writer and SME (CODEOWNERS)",
     "decides": "The pages are accurate and complete; docs-gate is green"},
]


def _states() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "states.yaml").read_text(encoding="utf-8"))


def guardrail_rules() -> list[dict]:
    rules = []
    for item in guardrails.config().get("rules", []):
        rules.append({"id": item["id"], "description": item.get("description", ""),
                      "input": item.get("input", "off"), "draft": item.get("draft", "off"), "pr": item.get("pr", "off"),
                      "profiles": item.get("profiles") or [], "patterns": len(item.get("patterns") or [])})
    return rules


def calibration(path: Path | None = None) -> list[dict]:
    path = path or PACKAGE_DIR / "calibration.csv"
    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"useful": 0, "noise": 0})
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                verdict = (row.get("verdict") or "").strip().lower()
                if verdict in ("useful", "noise"):
                    counts[(row.get("rule") or "").strip()][verdict] += 1
    out = []
    for rule in sorted(counts):
        c = counts[rule]
        total = c["useful"] + c["noise"]
        precision = c["useful"] / total
        if total >= golden.PROMOTE_MIN_FINDINGS and precision >= golden.PROMOTE_MIN_PRECISION:
            advice = "promote"
        elif total >= 5 and precision < golden.DEMOTE_BELOW_PRECISION:
            advice = "tune"
        else:
            advice = "collecting"
        out.append({"rule": rule, "findings": total, "precision": round(precision, 3), "advice": advice})
    return out


def golden_cases() -> list[dict]:
    return yaml.safe_load((PACKAGE_DIR / "golden" / "cases.yaml").read_text(encoding="utf-8")) or []


def run_golden() -> dict:
    """Run the golden suite and return precision and recall per rule."""
    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    failures = []
    cases = golden_cases()
    for case in cases:
        rules = golden._case_rules(case)
        for rule in case.get("expect", []):
            key = "tp" if rule in rules else "fn"
            stats[rule][key] += 1
            if key == "fn":
                failures.append(f"{case['name']}: expected {rule}, not raised")
        for rule in case.get("expect_absent", []):
            if rule in rules:
                stats[rule]["fp"] += 1
                failures.append(f"{case['name']}: {rule} raised but should not be")
    rows = []
    for rule in sorted(stats):
        s = stats[rule]
        rows.append({"rule": rule, **s,
                     "precision": round(s["tp"] / (s["tp"] + s["fp"]), 3) if s["tp"] + s["fp"] else 1.0,
                     "recall": round(s["tp"] / (s["tp"] + s["fn"]), 3) if s["tp"] + s["fn"] else 1.0})
    return {"cases": len(cases), "rules": rows, "failures": failures, "ok": not failures}


def model(permissions: dict[str, set[str]] | None = None, roles: dict[str, str] | None = None) -> dict:
    states = _states()
    config = guardrails.config()
    return {
        "principles": PRINCIPLES,
        "gates": GATES,
        "workflow": {"stages": list(states["stages"]), "human_gates": states["human_gates"],
                     "jira_status": states.get("jira_status", {})},
        "stages": STAGES,
        "guardrails": guardrail_rules(),
        "process_guardrails": PROCESS_GUARDRAILS,
        "limits": config.get("limits", {}),
        "allowlists": {k: len(v or []) for k, v in (config.get("allowlists") or {}).items()},
        "evals": EVALS,
        "assurance": {
            "golden_cases": len(golden_cases()),
            "promote": {"min_findings": golden.PROMOTE_MIN_FINDINGS, "min_precision": golden.PROMOTE_MIN_PRECISION},
            "tune_below": golden.DEMOTE_BELOW_PRECISION,
            "calibration": calibration(),
        },
        "phase_controls": PHASE_CONTROLS,
        "permissions": {action: sorted(who) for action, who in (permissions or {}).items()},
        "roles": roles or {},
    }


def _when(activity: list[dict], *needles: str) -> dict | None:
    for entry in reversed(activity or []):
        text = (entry.get("action", "") + " " + entry.get("detail", "")).lower()
        if all(n in text for n in needles):
            return {"who": entry.get("who"), "role": entry.get("role"), "at": entry.get("at")}
    return None


def request_status(item: dict, briefs: dict[str, dict], plans: dict[str, dict | None]) -> dict:
    """Gate-by-gate status for one request. `briefs` and `plans` are keyed by brief key."""
    activity = item.get("activity") or []
    has_stories = bool(item.get("stories"))
    gates = [{**GATES[0], "status": "passed" if has_stories or item.get("phase") != "intake" else "open",
              "record": _when(activity, "created the request")}]
    per_brief = []
    for key, brief in briefs.items():
        evidence = brief.get("evidence") or []
        counts = {s: sum(1 for e in evidence if e.get("status") == s) for s in ("approved", "rejected", "candidate")}
        open_conflicts = sum(1 for c in brief.get("conflicts") or [] if c.get("status") == "open")
        plan = plans.get(key)
        review = (plan or {}).get("review") or {}
        signed = {k: v for k, v in (review.get("reviewers") or {}).items()}
        checklist = review.get("checklist") or []
        per_brief.append({
            "key": key,
            "brief": {"status": "passed" if brief.get("status") == "ready" else "open",
                      "evidence": counts, "open_conflicts": open_conflicts,
                      "record": _when(activity, key.lower(), "status=ready")},
            "plan": {"status": "passed" if review.get("decision") == "approved" else ("open" if plan else "not started"),
                     "signatures": signed, "assigned": review.get("assigned") or {},
                     "checklist": {"done": sum(1 for c in checklist if c.get("done")), "total": len(checklist)},
                     "record": _when(activity, key.lower(), "approved the plan")},
        })
    review_record = _when(activity, "finished review")
    return {"gates": gates, "briefs": per_brief,
            "content": {"status": "passed" if review_record else "open", "record": review_record}}
