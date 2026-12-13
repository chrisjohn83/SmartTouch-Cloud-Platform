"""Evaluate the evaluators: golden cases and reviewer calibration.

* `run_suite` runs labelled examples (golden/cases.yaml) through the guardrails and the
  deterministic evals, and reports precision and recall per rule. CI fails if any rule
  misses an expected finding or raises an unexpected one, so rule changes can't silently
  get worse.
* `calibration_report` summarises reviewer verdicts on real PR findings
  (calibration.csv) and recommends which rules to promote to blocking or tone down.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import yaml

from . import evals, guardrails
from .common import PACKAGE_DIR

PROMOTE_MIN_FINDINGS = 20
PROMOTE_MIN_PRECISION = 0.9
DEMOTE_BELOW_PRECISION = 0.6

BASE_BRIEF = {
    "id": "GOLD-1", "title": "Golden case", "status": "ready", "owner": "w", "sme": "s",
    "audience": ["developer"], "user_task": "Complete the task", "target_release": "1",
    "pages": [{"path": "docs/golden.md", "action": "update"}], "evidence": [], "conflicts": [],
    "verify": {"question": "How do I complete the task?", "expected_page": "docs/golden.md"},
}


def _case_rules(case: dict) -> set[str]:
    brief = {**BASE_BRIEF, "profile": case["profile"], **(case.get("brief") or {})}
    brief["evidence"] = [{"id": f"E{i}", "source": "golden", "claim": c, "status": "approved"}
                         for i, c in enumerate(case.get("evidence") or [], 1)]
    page = "docs/golden.md"
    new, old = case["new"], case.get("old")
    support = "\n".join(case.get("evidence") or [])
    found = guardrails.check_page(page, new, old, stage=case.get("stage", "draft"), profile=case["profile"], support=support)
    pages, previous = {page: new}, {page: old}
    if case.get("dita_type"):
        brief["pages"] = [{"path": page, "action": "update", "role": {"concept": "explanation", "troubleshooting": "troubleshooting"}.get(case["dita_type"], "task")}]
    plan = {"ia": {"pages": [{"path": page, "include": True, "dita_type": case["dita_type"]}]}} if case.get("dita_type") else None
    for result in (evals.eval_structure(brief, pages), evals.eval_procedure(brief, pages),
                   evals.eval_claims(brief, Path("."), pages, previous, support), evals.eval_coverage(brief, pages),
                   evals.eval_dita(brief, pages, plan), evals.eval_reuse(Path("."), pages, previous),
                   evals.eval_style(brief, pages, previous)):
        found += result.findings
    hints = set(case.get("count_info") or [])  # rules whose info-level findings count for this case
    return {f.rule for f in found if f.rule and (f.level != "info" or f.rule in hints)}  # info is otherwise a hint


def run_suite(path: Path | None = None) -> tuple[str, bool]:
    cases = yaml.safe_load((path or PACKAGE_DIR / "golden" / "cases.yaml").read_text(encoding="utf-8"))
    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    failures = []
    for case in cases:
        rules = _case_rules(case)
        for rule in case.get("expect", []):
            if rule in rules:
                stats[rule]["tp"] += 1
            else:
                stats[rule]["fn"] += 1
                failures.append(f"- `{case['name']}`: expected **{rule}**, not raised")
        for rule in case.get("expect_absent", []):
            if rule in rules:
                stats[rule]["fp"] += 1
                failures.append(f"- `{case['name']}`: **{rule}** raised but should not be")
    lines = [f"### Golden eval suite ({len(cases)} cases)", "", "| Rule | Precision | Recall | TP | FP | FN |", "|---|---|---|---|---|---|"]
    for rule in sorted(stats):
        s = stats[rule]
        precision = s["tp"] / (s["tp"] + s["fp"]) if s["tp"] + s["fp"] else 1.0
        recall = s["tp"] / (s["tp"] + s["fn"]) if s["tp"] + s["fn"] else 1.0
        lines.append(f"| {rule} | {precision:.0%} | {recall:.0%} | {s['tp']} | {s['fp']} | {s['fn']} |")
    lines += ["", "**Failures**", ""] + failures if failures else ["", "✅ Every case behaved as labelled."]
    return "\n".join(lines) + "\n", not failures


def calibration_report(path: Path) -> str:
    """calibration.csv columns: date, pr, rule, verdict (useful|noise), note."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"useful": 0, "noise": 0})
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                verdict = (row.get("verdict") or "").strip().lower()
                if verdict in ("useful", "noise"):
                    counts[(row.get("rule") or "").strip()][verdict] += 1
    if not counts:
        return "### Calibration\n\nNo reviewer verdicts recorded yet in calibration.csv.\n"
    lines = ["### Calibration from reviewer verdicts", "", "| Rule | Findings | Precision | Recommendation |", "|---|---|---|---|"]
    for rule in sorted(counts):
        c = counts[rule]
        total = c["useful"] + c["noise"]
        precision = c["useful"] / total
        if total >= PROMOTE_MIN_FINDINGS and precision >= PROMOTE_MIN_PRECISION:
            advice = "promote: set `pr: block` in guardrails.yaml (or add it as a guardrail)"
        elif total >= 5 and precision < DEMOTE_BELOW_PRECISION:
            advice = "too noisy: tighten the rule or lower it to `info`"
        else:
            advice = f"keep collecting ({total}/{PROMOTE_MIN_FINDINGS})"
        lines.append(f"| {rule} | {total} | {precision:.0%} | {advice} |")
    return "\n".join(lines) + "\n"
