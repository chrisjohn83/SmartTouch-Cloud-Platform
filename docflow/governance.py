"""The docflow governance model: who decides, what is enforced, what is measured, and how
the measurements are kept honest.

Six components, all read from the live configuration so the interface always shows what
actually runs:

  1. Human gates   - decisions only people make (states.yaml human_gates, plan sign-offs)
  2. Guardrails    - hard limits that block (guardrails.yaml, guardrails.py, workflows)
  3. Evals         - advisory quality measurements (evals.py), scored on every PR
  4. Style guides  - Microsoft Writing Style Guide for guides, Google developer
                     documentation style guide for API docs (styleguides.yaml, Vale)
  5. CI checks     - every validation the GitHub workflows run, and whether it blocks
  6. Assurance     - the golden suite and reviewer calibration, which decide when an
                     eval is accurate enough to become a guardrail

`request_status` applies the model to one documentation request: which gates have
passed, who passed them, and what is still open.
"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import yaml

from . import golden, guardrails, style, tracks
from .common import PACKAGE_DIR

PRINCIPLES = [
    "Two tracks, one core: General docs and API docs share the gates, briefs, IA, guardrails, and interface; each track brings its own profiles, style guide, evals, impact detection, and example execution.",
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
    {"id": "E-CONTRACT", "measures": "API examples match the OpenAPI contract", "how": "Method, path, and body fields against the spec (API profiles)", "tracks": ["api"]},
    {"id": "E-DITA", "measures": "Each page is a well-formed DITA topic in Markdown", "how": "Short description, element order for the topic type, one-action steps"},
    {"id": "E-REUSE", "measures": "Single-sourcing", "how": "Changed lines that hard-code a key's value or copy a snippet's text"},
    {"id": "E-STYLE", "measures": "The writing follows the style guide for its content type", "how": "Microsoft Writing Style Guide for guides, Google developer documentation style guide for API docs; on changed lines"},
    {"id": "E-OUTLINE", "measures": "The draft follows the approved IA plan", "how": "Approved title, outline headings in order, links, retrieval questions"},
    {"id": "E-IMPACT", "measures": "Pages that describe what a PR changed are reviewed", "how": "API: OpenAPI operations changed since the merge base (path-level parameters and $ref schemas included) matched to the pages that call or name them. General: code and config paths matched through impact_map.yaml and front matter describes:. A page passes when the PR updates it or records why it still applies (docs-impact: line)", "ci": True},
    {"id": "E-EXEC", "measures": "Documented examples still work and do what the page promises", "how": "API: every call to the local V2 API runs against a fresh reference service. General: blocks marked <!-- exec --> run on a fresh Windows runner. expect= checks the output", "ci": True},
    {"id": "E-REFERENCE", "measures": "The API reference is complete", "how": "Every operation, parameter, body, and schema field described; every error the code can return (read from the routers) declared as Problem Details, and nothing it can't; an example for every operation", "tracks": ["api"], "ci": True},
    {"id": "E-GROUND", "measures": "Every sentence in the reference traces to a source of truth", "how": "Code-font text, numbers, IDs, and METHOD /path in each description must appear in the code, the contract, the recorded examples, or cited docs; sentences without specifics need a matching docs passage (RAG or local index) or the SME's review", "tracks": ["api"], "ci": True},
    {"id": "E-EXAMPLES", "measures": "The playground's test data works", "how": "Every example step validates against its schemas offline, then runs on a fresh sandbox: documented status, schema-valid body, and the recorded response (volatile values masked); every protected operation returns 401 without a token", "tracks": ["api"], "ci": True},
    {"id": "E-VERSION", "measures": "The contract's version tells clients what changed", "how": "oasdiff (or docflow's classifier) against the merge base: patch for docs only, minor for additive or approved corrections, breaking changes need a new major API or an approval; deprecations need a sunset and replacement; a changelog section for every version", "tracks": ["api"], "ci": True},
    {"id": "E-REVIEW", "measures": "A writer and an SME have reviewed each operation as published", "how": "The checklist in apidocs.yaml per operation; a review goes stale when the operation's contract, descriptions, or examples change", "tracks": ["api"]},
    {"id": "E-GUIDES", "measures": "The guides cover the API", "how": "Onboarding, authentication, and usage pages exist, have content, are in the navigation, and use the operations; operations no guide uses are listed as candidates for new guides", "tracks": ["api"]},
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
                 "note": "Every draft-stage guardrail can reject an AI draft before a file is written. The drafting prompt carries the page's style guide."},
    "review":   {"gates": ["G4"], "guardrails": [], "stage": "pr", "evals": ["E-STRUCTURE", "E-PROCEDURE", "E-CLAIMS", "E-COVERAGE", "E-CONTRACT", "E-DITA", "E-REUSE", "E-STYLE", "E-OUTLINE", "E-JUDGE", "E-IMPACT", "E-EXEC"],
                 "note": "Blocking guardrails fail docs-gate; evals, including the style guide, are posted as advisory scores."},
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

# The API docs framework's own gates (docflow/apidocs.yaml), shown in its interface (/api-docs).
API_GATES = [
    {"id": "G-API1", "name": "Contract change approved", "phase": "versioning", "jira": "API change → Approved", "who": "API owner (SME role)",
     "decides": "A breaking change is a correction that no working client depends on, recorded with its reason in approvals.yaml",
     "tracks": ["api"], "framework": "api"},
    {"id": "G-API2", "name": "Operation reviewed", "phase": "review", "jira": "In Review → Approved", "who": "Writer and SME",
     "decides": "Each operation's reference explains what developers need and matches the service; stale after any change",
     "tracks": ["api"], "framework": "api"},
]


# --- CI checks ------------------------------------------------------------------------
# Each validation step in .github/workflows is matched to one of these, in order. Steps that
# match nothing (checkout, setup, install, commit, upload) are setup, not validation.
CI_SETUP = re.compile(r"^(Install|Set ?up|Checkout|Cache|Fetch|Re-index|Refresh|Resolve|Switch|Commit|Open|Update|Record|Assemble|File in)\b", re.IGNORECASE)
CI_VALIDATORS = [
    (r"^Check the issue key|MANUAL.*=~", "Input validation", "The Jira key from the trigger is well formed"),
    (r"docflow brief validate", "Human gate", "The brief is valid; drafting needs an SME-approved brief"),
    (r"Validate plans|docflow plan validate", "Human gate", "IA plans are valid and approved by all three reviewers"),
    (r"Refuse to overwrite|Keep reviewers", "Process guardrail", "Never overwrite a branch people may be editing"),
    (r"docflow reuse check", "Content reuse", "Keys, snippets, conditions, and channels resolve"),
    (r"docflow guard\b", "Guardrails", "Pull-request guardrails on added lines"),
    (r"docflow draft\b", "Guardrails", "Draft-stage guardrails reject an unsafe AI draft"),
    (r"docflow impact", "Docs impact", "Pages to review for the PR's API operation and code changes (E-IMPACT)"),
    (r"docflow exec", "Executable examples", "Documented examples run and their promised results are checked (E-EXEC)"),
    (r"docflow eval-suite", "Assurance", "Golden suite: guardrails and evals behave as labelled"),
    (r"docflow eval\b", "Evals", "Advisory evals, including E-STYLE, posted to the PR"),
    (r"docflow api examples", "API docs", "Every playground example runs on a fresh sandbox exactly as documented (E-EXAMPLES)"),
    (r"docflow api version", "API versioning", "Semantic version, breaking changes (oasdiff), deprecations, and changelog (E-VERSION)"),
    (r"docflow api check", "API docs", "Reference completeness, grounding, Google style on descriptions, example data, guides, reviews"),
    (r"docflow examples", "API contract", "Request examples match the OpenAPI contract"),
    (r"docflow export|--channel", "Output channels", "Each output builds from the same source; DITA-OT in strict mode"),
    (r"docflow verify", "Verification", "The live page and SmartTouch's citation of it"),
    (r"evaluate_retrieval", "Verification", "Retrieval eval on the rebuilt RAG index"),
    (r"docflow dita\b", "Report", "DITA-aligned Markdown scores for published pages"),
    (r"docflow maintain", "Report", "Freshness and coverage report"),
    (r"vale", "Style guide", "Vale: Microsoft Writing Style Guide for guides, Google style guide for API docs"),
    (r"markdownlint", "Markdown lint", "Markdown formatting rules (.markdownlint.json)"),
    (r"textlint", "Writing quality", "textlint rules (.textlintrc.json)"),
    (r"build-docs", "Build", "API reference HTML rebuilt from the committed contract"),
    (r"lint:openapi|redocly", "API contract", "OpenAPI specs pass the Redocly lint rules"),
    (r"oasdiff", "API contract", "No breaking changes against the base branch's API contract"),
    (r"export_openapi|git diff --exit-code", "API contract", "Committed OpenAPI specs match the code"),
    (r"mkdocs build --strict", "Build", "Strict site build: broken references and nav errors fail"),
    (r"lychee", "Links", "Broken links in the built site"),
    (r"playwright test", "Tests", "Browser tests of the site (Playwright)"),
    (r"relnotes eval", "Assurance", "Release-notes accuracy gate"),
    (r"pytest", "Tests", "Unit tests"),
    (r"auto-assign", "Human review", "Reviewers are requested on every docs PR"),
    (r"All applicable checks passed", "Required gate", "docs-gate: one required check that fails if any applicable job failed"),
]


def _triggers(workflow: dict) -> list[str]:
    on = workflow.get(True, workflow.get("on"))
    if isinstance(on, dict):
        return list(on)
    if isinstance(on, str):
        return [on]
    return list(on or [])


def ci_checks(root: Path) -> dict:
    """Every validation step in the repository's GitHub workflows, classified."""
    folder = root / ".github" / "workflows"
    workflows = {}
    for path in sorted(folder.glob("*.yml")) if folder.is_dir() else []:
        try:
            workflows[path.name] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
    gate = workflows.get("docs-gate.yml") or {}
    gate_jobs = gate.get("jobs") or {}
    required_jobs = set((gate_jobs.get("docs-gate") or {}).get("needs") or [])
    called_by_gate = {str(j.get("uses", "")).rsplit("/", 1)[-1] for name, j in gate_jobs.items() if name in required_jobs and j.get("uses")}
    checks = []
    for file, wf in workflows.items():
        triggers = _triggers(wf)
        for job_id, job in (wf.get("jobs") or {}).items():
            job_advisory = bool(job.get("continue-on-error"))
            for step in job.get("steps") or []:
                name = str(step.get("name") or "")
                if CI_SETUP.match(name):
                    continue
                text = " ".join(str(step.get(k, "")) for k in ("name", "run", "uses"))
                match = next(((cat, what) for pattern, cat, what in CI_VALIDATORS
                              if re.search(pattern, name if pattern.startswith("^") else text, re.IGNORECASE)), None)
                if not match:
                    continue
                if step.get("continue-on-error") or job_advisory:
                    effect = "advisory"
                elif file == "docs-gate.yml" and (job_id in required_jobs or job_id == "docs-gate"):
                    effect = "required"
                elif file in called_by_gate:
                    effect = "required"
                elif "schedule" in triggers and set(triggers) <= {"schedule", "workflow_dispatch"}:
                    effect = "report"
                elif not set(triggers) & {"pull_request", "push"}:
                    effect = "stops automation"
                else:
                    effect = "fails its workflow"
                excluded = {name for name, t in tracks.tracks().items() if match[0] in (t.get("ci_categories_excluded") or [])}
                checks.append({"tracks": [t for t in tracks.tracks() if t not in excluded],
                               "workflow": wf.get("name") or file, "file": file, "job": job.get("name") or job_id,
                               "step": step.get("name") or step.get("uses") or str(step.get("run", "")).split("\n")[0][:60],
                               "category": match[0], "what": match[1], "effect": effect, "triggers": triggers})
    order = {"required": 0, "fails its workflow": 1, "stops automation": 2, "advisory": 3, "report": 4}
    checks.sort(key=lambda c: (order[c["effect"]], c["category"], c["workflow"]))
    counts = defaultdict(int)
    for c in checks:
        counts[c["effect"]] += 1
    return {"checks": checks, "counts": dict(counts), "workflows": len(workflows),
            "required_jobs": sorted(required_jobs), "called_by_gate": sorted(called_by_gate)}


def style_guides() -> dict:
    cfg = style.config()
    return {
        "guides": {name: {**g, "rules": [{k: r[k] for k in ("id", "message", "link", "level", "kind")} for r in style.rules_for(name)]}
                   for name, g in cfg["guides"].items()},
        "paths": {tracks.tracks()[t]["style_guide"]: globs for t, globs in (tracks.config().get("paths") or {}).items()},
        "default": tracks.tracks()[tracks.config()["default"]]["style_guide"],
    }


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


def model(permissions: dict[str, set[str]] | None = None, roles: dict[str, str] | None = None, root: Path | None = None) -> dict:
    states = _states()
    config = guardrails.config()
    return {
        "principles": PRINCIPLES,
        "gates": GATES,
        "api_gates": API_GATES,
        "workflow": {"stages": list(states["stages"]), "human_gates": states["human_gates"],
                     "jira_status": states.get("jira_status", {})},
        "stages": STAGES,
        "guardrails": guardrail_rules(),
        "process_guardrails": PROCESS_GUARDRAILS,
        "limits": config.get("limits", {}),
        "allowlists": {k: len(v or []) for k, v in (config.get("allowlists") or {}).items()},
        "evals": [{**e, "tracks": e.get("tracks") or [t for t, cfg in tracks.tracks().items() if e["id"] in cfg["evals"]] or list(tracks.tracks())} for e in EVALS],
        "tracks": {name: {k: t[k] for k in ("name", "summary", "profiles", "style_guide", "evals", "impact", "execution")} for name, t in tracks.tracks().items()},
        "style": style_guides(),
        "ci": ci_checks(root) if root else {"checks": [], "counts": {}, "workflows": 0},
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
