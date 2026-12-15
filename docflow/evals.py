"""Draft evals: measure a page against its brief and profile, and report a score per eval.

Evals are advisory. They are posted to the PR as one comment and never fail docs-gate.
Each finding carries an eval id so reviewers can calibrate it (calibration.csv); once an
eval is accurate enough, promote it into guardrails.yaml, where it can block.

  E-STRUCTURE  required sections for the profile are present
  E-PROCEDURE  procedures are ordered, not too long, and use precise language
  E-CLAIMS     new commands, inline terms, versions, and ports are supported by evidence
  E-COVERAGE   every `must_cover` acceptance criterion appears on the pages
  E-CONTRACT   API examples match the OpenAPI contract (API profiles)
  E-DITA       DITA-aligned Markdown: short description, element order, one-action steps
  E-REUSE      hard-coded values that are keys, and copies of snippet text
  E-STYLE      style guide: Microsoft Writing Style Guide for guides, Google developer
               documentation style guide for API docs (styleguides.yaml), on changed lines
  E-OUTLINE    pages follow the approved IA plan: title, H2 outline in order, links, metadata
  E-JUDGE      optional LLM rubric score (accuracy, completeness, task focus, clarity, safety)
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import dita, guardrails, profiles, reuse, style
from .commands import extract as extract_commands
from .common import PACKAGE_DIR, Finding, read_front_matter
from .examples import check_page as check_api_examples
from .openapi import load_operations

CODE_SPAN = re.compile(r"`([^`\n]{2,60})`")
FENCE = re.compile(r"^```.*?^```", re.DOTALL | re.MULTILINE)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)
NUMBERED = re.compile(r"^\s*\d+\.\s+\S", re.MULTILINE)
VERSION = re.compile(r"(?<![\w.])v?\d+\.\d+(?:\.\d+)?(?![\w.])")
PORT = re.compile(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|--port|-p)[: =](\d{2,5})\b")
METHOD_PATH = re.compile(r"^(GET|POST|PUT|PATCH|DELETE)\s+(/\S+)$")
LEFTOVERS = re.compile(r"\b(TODO|TBD|FIXME|XXX)\b|\?\?\?")
STOPWORDS = {"that", "with", "from", "this", "into", "your", "they", "their", "will", "when", "what",
             "have", "must", "should", "page", "pages", "user", "users", "reader", "readers", "explain", "show"}
# Same list as build/validation/weak_instructions.json, the existing procedure validator.
WEAK_TERMS = ["click here", "do the setup", "configure settings", "appropriate button",
              "simply", "easily", "obviously", "somehow", "just "]
MAX_STEPS = 12
MAX_SENTENCE_WORDS = 30
JUDGE_PROMPT_VERSION = "judge_v1"
JUDGE_MIN_SCORE = 3


@dataclass
class EvalResult:
    eval_id: str
    score: float | None          # 0..1, or None when the eval does not apply
    findings: list[Finding] = field(default_factory=list)
    note: str = ""


def previous_version(root: Path, page: str, ref: str | None) -> str | None:
    """The page as it was at `ref` (default HEAD), or None if it did not exist."""
    result = subprocess.run(["git", "show", f"{ref or 'HEAD'}:{page}"], cwd=root, capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def support_text(brief: dict, root: Path) -> str:
    parts = [f"{e['claim']} {e.get('locator', '')} {e.get('source', '')}"
             for e in brief.get("evidence") or [] if e["status"] == "approved"]
    contract = brief.get("contract")
    if contract and (root / contract["spec"]).is_file():
        parts.append((root / contract["spec"]).read_text(encoding="utf-8"))
    return "\n".join(parts)


def _significant_words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.-]{3,}", text.lower()) if w not in STOPWORDS]


# --- individual evals -------------------------------------------------------

def task_pages(brief: dict, pages: dict[str, str]) -> dict[str, str]:
    """Pages that carry a procedure; overview pages (index.md by default) are exempt."""
    roles = {p["path"]: p.get("role") or ("overview" if p["path"].endswith("/index.md") else "task")
             for p in brief["pages"]}
    return {path: text for path, text in pages.items() if roles.get(path, "task") == "task"}


def eval_structure(brief: dict, pages: dict[str, str]) -> EvalResult:
    profile = profiles.get(brief["profile"])
    sections = profile.get("sections") or []
    if not sections:
        return EvalResult("E-STRUCTURE", None, note="profile has no required sections")
    pages = task_pages(brief, pages)
    if not pages:
        return EvalResult("E-STRUCTURE", None, note="only overview pages")
    findings, scores = [], []
    for path, text in pages.items():
        _, body = read_front_matter(text)
        headings = [h.lower() for h in HEADING.findall(body)]
        hits = 0
        for section in sections:
            pattern = re.compile(section["match"], re.IGNORECASE)
            found = any(pattern.search(h) for h in headings)
            if not found and "^\\d+\\." in section["match"]:
                found = bool(NUMBERED.search(FENCE.sub("", body)))
            if not found and section.get("or_link"):
                found = bool(re.search(rf"\]\([^)]*{section['or_link']}[^)]*\)", body, re.IGNORECASE))
            if found:
                hits += 1
            else:
                level = "error" if section.get("required") else "info"
                findings.append(Finding(level, f"missing section: {section['name']}", path, rule="E-STRUCTURE"))
        scores.append(hits / len(sections))
    return EvalResult("E-STRUCTURE", sum(scores) / len(scores), findings)


def eval_procedure(brief: dict, pages: dict[str, str]) -> EvalResult:
    profile = profiles.get(brief["profile"])
    pages = task_pages(brief, pages)
    findings: list[Finding] = []
    checks = passed = 0
    for path, text in pages.items():
        _, body = read_front_matter(text)
        prose = FENCE.sub("", body)
        if profile.get("steps"):
            checks += 1
            steps = len(NUMBERED.findall(prose)) + len(re.findall(r"^#+\s*(step\s*\d|\d+\.)", prose, re.IGNORECASE | re.MULTILINE))
            if steps == 0:
                findings.append(Finding("warning", "no ordered steps (numbered list or 'Step N' headings)", path, rule="E-PROCEDURE"))
            elif steps > MAX_STEPS:
                findings.append(Finding("warning", f"{steps} steps; consider splitting pages over {MAX_STEPS} steps", path, rule="E-PROCEDURE"))
            else:
                passed += 1
        lower = prose.lower()
        for term in WEAK_TERMS:
            if term in lower:
                findings.append(Finding("warning", f"vague wording: “{term.strip()}”", path, rule="E-PROCEDURE"))
        for m in LEFTOVERS.finditer(prose):
            findings.append(Finding("warning", f"leftover marker `{m.group(0)}`", path, rule="E-PROCEDURE"))
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", prose)) if s]
        long = [s for s in sentences if len(s.split()) > MAX_SENTENCE_WORDS and not s.lstrip().startswith(("|", "-", "*"))]
        checks += 1
        if long:
            findings.append(Finding("info", f"{len(long)} sentence(s) over {MAX_SENTENCE_WORDS} words", path, rule="E-PROCEDURE"))
        else:
            passed += 1
    penalty = len([f for f in findings if f.level == "warning"])
    score = max(0.0, passed / checks - 0.1 * penalty) if checks else None
    return EvalResult("E-PROCEDURE", score, findings)


def eval_claims(brief: dict, root: Path, pages: dict[str, str], previous: dict[str, str | None], support: str) -> EvalResult:
    """Specifics added by this change must be traceable to approved evidence or the old page."""
    findings: list[Finding] = []
    total = unsupported = 0
    operations = []
    contract = brief.get("contract")
    if contract and (root / contract["spec"]).is_file():
        operations = list(load_operations(str(root / contract["spec"])).values())

    for path, text in pages.items():
        old = previous.get(path) or ""
        changed = guardrails.changed_line_numbers(previous.get(path), text)
        lines = text.splitlines()
        known_signatures = {c.signature for c in extract_commands(old)}
        reference = support + "\n" + old

        def is_supported(token: str) -> bool:
            if token in reference:
                return True
            m = METHOD_PATH.match(token)
            return bool(m) and any(op.method == m.group(1).lower() and op.path_regex().match(m.group(2)) for op in operations)

        bad: dict[str, set[str]] = {"command": set(), "term": set(), "version": set(), "port": set()}
        for cmd in extract_commands(text):
            if cmd.line in changed and cmd.signature:
                total += 1
                if cmd.signature not in known_signatures and cmd.signature not in support:
                    bad["command"].add(cmd.signature)
        in_code = set()
        for fence in FENCE.finditer(text):
            start = text[: fence.start()].count("\n") + 1
            in_code.update(range(start, start + fence.group(0).count("\n") + 1))
        for number in sorted(changed):
            if number > len(lines):
                continue
            line = lines[number - 1]
            if number not in in_code:
                for span in CODE_SPAN.findall(line):
                    total += 1
                    if not span.startswith(("http", "$")) and not is_supported(span):
                        bad["term"].add(span)
            for m in VERSION.finditer(line):
                total += 1
                if not is_supported(m.group(0)) and not is_supported(m.group(0).lstrip("v")):
                    bad["version"].add(m.group(0))
            for m in PORT.finditer(line):
                total += 1
                if not is_supported(m.group(1)):
                    bad["port"].add(m.group(1))
        for kind, values in bad.items():
            if values:
                unsupported += len(values)
                level = "warning" if kind in ("command", "version", "port") else "info"
                shown = ", ".join(f"`{v}`" for v in sorted(values)[:12])
                findings.append(Finding(level, f"unsupported {kind}(s) not found in approved evidence: {shown}", path, rule="E-CLAIMS"))
    score = None if total == 0 else max(0.0, 1 - unsupported / total)
    return EvalResult("E-CLAIMS", score, findings, note="no new specifics" if total == 0 else "")


def eval_coverage(brief: dict, pages: dict[str, str]) -> EvalResult:
    criteria = brief.get("must_cover") or []
    if not criteria:
        return EvalResult("E-COVERAGE", None, note="brief has no must_cover criteria")
    corpus = "\n".join(pages.values()).lower()
    findings, covered = [], 0
    for item in criteria:
        words = _significant_words(item)
        hit = sum(1 for w in words if w in corpus)
        if words and hit / len(words) >= 0.7:
            covered += 1
        else:
            findings.append(Finding("warning", f"acceptance criterion may be missing: “{item}”", rule="E-COVERAGE"))
    return EvalResult("E-COVERAGE", covered / len(criteria), findings)


def eval_contract(brief: dict, root: Path, pages: dict[str, str]) -> EvalResult:
    if "api_examples" not in (profiles.get(brief["profile"]).get("checks") or []) or not brief.get("contract"):
        return EvalResult("E-CONTRACT", None, note="not an API profile")
    spec = root / brief["contract"]["spec"]
    ops = list(load_operations(str(spec)).values())
    prefixes = tuple(sorted({"/" + op.path.strip("/").split("/")[0] + "/" for op in ops}))
    findings = []
    for path in pages:
        for f in check_api_examples(root / path, ops, prefixes):
            f.where = path + ":" + f.where.rsplit(":", 1)[-1]
            f.rule = "E-CONTRACT"
            findings.append(f)
    errors = len([f for f in findings if f.level == "error"])
    return EvalResult("E-CONTRACT", 1.0 if not errors else max(0.0, 1 - errors / 5), findings)


def eval_outline(plan: dict | None, pages: dict[str, str]) -> EvalResult:
    if not plan:
        return EvalResult("E-OUTLINE", None, note="no approved plan")
    findings, scores = [], []
    for page in plan["ia"]["pages"]:
        if not page.get("include") or page["path"] not in pages:
            continue
        meta, body = read_front_matter(pages[page["path"]])
        h1 = re.search(r"^#\s+(.+?)\s*$", body, re.MULTILINE)
        h2 = [h.strip().lower() for h in re.findall(r"^##\s+(.+?)\s*#*\s*$", FENCE.sub("", body), re.MULTILINE)]
        checks = hits = 0
        checks += 1
        if h1 and h1.group(1).strip() == page["title"]:
            hits += 1
        else:
            findings.append(Finding("warning", f"H1 should be the approved title “{page['title']}”", page["path"], rule="E-OUTLINE"))
        positions = []
        for section in page.get("outline") or []:
            checks += 1
            want = section.lower()
            idx = next((i for i, h in enumerate(h2) if h == want or want in h or h in want), None)
            if idx is None:
                findings.append(Finding("warning", f"approved section missing: “{section}”", page["path"], rule="E-OUTLINE"))
            else:
                hits += 1
                positions.append(idx)
        if positions != sorted(positions):
            findings.append(Finding("warning", "sections are not in the approved order", page["path"], rule="E-OUTLINE"))
        for target in page.get("links_to") or []:
            checks += 1
            if Path(target).name in body:
                hits += 1
            else:
                findings.append(Finding("info", f"approved link missing: {Path(target).name}", page["path"], rule="E-OUTLINE"))
        for question in page.get("retrieval_questions") or []:
            checks += 1
            if question in (meta.get("ai-retrieval-questions") or []):
                hits += 1
            else:
                findings.append(Finding("info", f"retrieval question not in front matter: “{question}”", page["path"], rule="E-OUTLINE"))
        scores.append(hits / checks if checks else 1.0)
    return EvalResult("E-OUTLINE", sum(scores) / len(scores) if scores else None, findings)


def eval_dita(brief: dict, pages: dict[str, str], plan: dict | None = None) -> EvalResult:
    """Score each page as a DITA topic. The topic type comes from the approved plan, else the profile."""
    planned = {p["path"]: p for p in (plan or {}).get("ia", {}).get("pages", []) if p.get("include")}
    roles = {p["path"]: p.get("role") or ("overview" if p["path"].endswith("/index.md") else "task") for p in brief["pages"]}
    findings, scores = [], []
    for path, text in pages.items():
        dita_type = (planned.get(path) or {}).get("dita_type") or dita.topic_type(brief["profile"], roles.get(path))
        found, score = dita.check(path, text, dita_type)
        findings += found
        scores.append(score)
    return EvalResult("E-DITA", sum(scores) / len(scores) if scores else None, findings)


def eval_reuse(root: Path, pages: dict[str, str], previous: dict[str, str | None]) -> EvalResult:
    findings, total, flagged = [], 0, 0
    for path, text in pages.items():
        changed = guardrails.changed_line_numbers(previous.get(path), text)
        total += len(changed)
        for line, advice in reuse.suggestions(text, root, changed):
            flagged += 1
            findings.append(Finding("info", advice, f"{path}:{line}", rule="E-REUSE"))
    score = None if total == 0 else max(0.0, 1 - flagged / max(total, 1) * 5)
    return EvalResult("E-REUSE", score, findings, note="" if total else "no changed lines")


def eval_style(brief: dict, pages: dict[str, str], previous: dict[str, str | None]) -> EvalResult:
    """Style-guide rules on added or changed lines; the guide comes from the brief's profile."""
    findings: list[Finding] = []
    lines = 0
    used = set()
    for path, text in pages.items():
        front, _ = read_front_matter(text)
        guide = style.guide_for(brief.get("profile"), path, front)
        used.add(style.guides()[guide]["name"])
        found, counted = style.check_text(text, guide, path=path, only_lines=guardrails.changed_line_numbers(previous.get(path), text))
        findings += found
        lines += counted
    note = "; ".join(sorted(used)) if lines else "no changed prose lines"
    return EvalResult("E-STYLE", style.score(findings, lines), style.cap(findings), note=note)


def eval_judge(brief: dict, pages: dict[str, str], support: str, completion: str | None = None, model: str | None = None) -> EvalResult:
    """LLM rubric. The prompt passes the input guardrails; the reply must be valid JSON."""
    from .draft import DEFAULT_MODEL, _parse, call_model  # lazy: avoids a cycle and the SDK when unused

    template = (PACKAGE_DIR / "prompts" / f"{JUDGE_PROMPT_VERSION}.md").read_text(encoding="utf-8")
    prompt = template.format(
        profile=brief["profile"], user_task=brief["user_task"],
        must_cover="\n".join(f"- {c}" for c in brief.get("must_cover") or []) or "(none)",
        evidence=support[:60000] or "(none)",
        pages="\n\n".join(f"### {p}\n\n{t}" for p, t in pages.items()),
    )
    prompt, _ = guardrails.redact(prompt)
    text = completion if completion is not None else call_model(prompt, model or DEFAULT_MODEL, max_tokens=4000)
    try:
        result = _parse(text)
        scores = {k: int(v) for k, v in result["scores"].items()}
    except Exception as error:
        return EvalResult("E-JUDGE", None, [Finding("warning", f"judge reply unusable: {error}", rule="E-JUDGE")])
    findings = [Finding("warning", f"judge scored {k} {v}/5", rule="E-JUDGE") for k, v in scores.items() if v < JUDGE_MIN_SCORE]
    findings += [Finding("warning", f"judge: unsupported claim — {c}", rule="E-JUDGE") for c in result.get("unsupported_claims", [])[:10]]
    findings += [Finding("info", f"judge: missing — {m}", rule="E-JUDGE") for m in result.get("missing", [])[:10]]
    return EvalResult("E-JUDGE", sum(scores.values()) / (5 * len(scores)), findings,
                      note=", ".join(f"{k} {v}/5" for k, v in scores.items()))


# --- suite ------------------------------------------------------------------

def _approved_plan(brief: dict, root: Path) -> dict | None:
    path = root / "plans" / f"{brief['id']}.yaml"
    if not path.is_file():
        return None
    import yaml as _yaml
    data = _yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if (data.get("review") or {}).get("decision") == "approved" else None


def run(brief: dict, root: Path, base_ref: str | None = None, *, judge: bool = False,
        judge_completion: str | None = None, changed: list[str] | None = None) -> list[EvalResult]:
    pages = {p["path"]: (root / p["path"]).read_text(encoding="utf-8") for p in brief["pages"] if (root / p["path"]).is_file()}
    previous = {p: previous_version(root, p, base_ref) for p in pages}
    support = support_text(brief, root)
    results = [
        eval_structure(brief, pages),
        eval_procedure(brief, pages),
        eval_claims(brief, root, pages, previous, support),
        eval_coverage(brief, pages),
        eval_contract(brief, root, pages),
        eval_outline(_approved_plan(brief, root), pages),
        eval_dita(brief, pages, _approved_plan(brief, root)),
        eval_reuse(root, pages, previous),
        eval_style(brief, pages, previous),
    ]
    if judge:
        results.append(eval_judge(brief, pages, support, completion=judge_completion))
    missing = [p["path"] for p in brief["pages"] if p["path"] not in pages]
    untouched = [p for p in pages if changed is not None and p not in changed]
    if missing or untouched:
        extra = [Finding("warning", "page in the brief does not exist yet", p, rule="E-COVERAGE") for p in missing]
        extra += [Finding("info", "page in the brief is not changed in this PR", p, rule="E-COVERAGE") for p in untouched]
        results[3].findings = extra + results[3].findings
    return results


def render(brief: dict, results: list[EvalResult]) -> str:
    lines = [f"### Evals for {brief['id']} ({brief['profile']})", "", "| Eval | Score | Findings |", "|---|---|---|"]
    for r in results:
        score = "n/a" if r.score is None else f"{r.score:.0%}"
        detail = r.note or ""
        lines.append(f"| {r.eval_id} | {score} | {len(r.findings)}{' — ' + detail if detail else ''} |")
    lines.append("")
    for r in results:
        lines += [f.line() for f in r.findings]
    return "\n".join(lines) + "\n"


def to_json(brief: dict, results: list[EvalResult]) -> dict:
    return {"brief": brief["id"], "profile": brief["profile"], "evals": [
        {"id": r.eval_id, "score": r.score, "note": r.note,
         "findings": [{"level": f.level, "message": f.message, "where": f.where, "rule": f.rule} for f in r.findings]}
        for r in results]}
