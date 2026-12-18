"""Draft or update the brief's pages with an LLM, using only approved evidence.

The drafter refuses to run unless the brief is `ready` (SME-approved, no open conflicts).
Its output is a branch + PR for people to review; it never merges anything.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

import yaml

from . import guardrails, profiles, style
from .common import PACKAGE_DIR, Finding

PROMPT_VERSION = "draft_v6"
DEFAULT_MODEL = "claude-sonnet-5-5"  # same model family the release-notes pipeline uses


class DraftError(RuntimeError):
    def __init__(self, message: str, findings: list[Finding] | None = None):
        super().__init__(message)
        self.findings = findings or []


def structure_text(plan: dict | None) -> str:
    if not plan:
        return "(no plan)"
    s = plan["strategy"]
    lines = [f"Strategy: {s['purpose']}", f"Content model: {s.get('content_model', '')}",
             "Voice: " + "; ".join(s.get("voice_and_style") or []),
             "Out of scope (link instead): " + "; ".join(s.get("scope_out") or [])]
    for page in plan["ia"]["pages"]:
        if not page.get("include"):
            continue
        lines += ["", f"### {page['path']}", f"- title (H1): {page['title']}", f"- role: {page['role']}",
                  f"- dita_type: {page.get('dita_type', 'task')}",
                  f"- shortdesc (first paragraph): {page.get('shortdesc') or page['purpose']}",
                  f"- purpose: {page['purpose']}", "- outline (H2, in order): " + " | ".join(page.get("outline") or []),
                  "- covers: " + ("; ".join(page.get("covers") or []) or "nothing specific"),
                  "- links_to: " + (", ".join(page.get("links_to") or []) or "none"),
                  "- metadata: " + yaml.safe_dump(page.get("metadata") or {}, default_flow_style=True, sort_keys=False).strip(),
                  "- retrieval_questions: " + "; ".join(page.get("retrieval_questions") or [])]
    if plan["review"].get("changes"):
        lines += ["", "Reviewer changes to keep: " + "; ".join(plan["review"]["changes"])]
    return "\n".join(lines)


def load_approved_plan(brief: dict, root: Path) -> dict:
    """The content strategy and IA layer must be approved before drafting."""
    from . import plan as plans

    path = plans.plan_path(root, brief["id"])
    if not path.is_file():
        raise DraftError(f"no plan at plans/{brief['id']}.yaml; run `docflow plan new {brief['id']}` and get it reviewed")
    data = plans.load(path)
    problems = [f for f in plans.validate(data, brief, root, require_approved=True) if f.level == "error"]
    if problems:
        raise DraftError("the content strategy and IA plan is not approved", problems)
    included = {p["path"] for p in data["ia"]["pages"] if p.get("include")}
    if included != {p["path"] for p in brief["pages"]}:
        raise DraftError("the brief's pages differ from the approved plan; run `docflow plan start` first")
    return data


def build_prompt(brief: dict, root: Path, today: str | None = None, plan: dict | None = None) -> tuple[str, list[Finding]]:
    """Return the prompt and the input-guardrail findings (redactions, dropped evidence)."""
    template = (PACKAGE_DIR / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
    approved = [e for e in brief.get("evidence") or [] if e["status"] == "approved"]
    approved, input_findings = guardrails.screen_evidence(approved)
    profile = profiles.get(brief["profile"])
    evidence = "\n".join(
        f"- {e['id']} [{e['source']}{' :: ' + e['locator'] if e.get('locator') else ''}] {e['claim']}"
        for e in approved
    ) or "(none)"
    pages = []
    for page in brief["pages"]:
        path = root / page["path"]
        current = path.read_text(encoding="utf-8") if path.is_file() else "(new page)"
        note = f"\nWriter notes: {page['notes']}" if page.get("notes") else ""
        pages.append(f"### {page['path']} ({page['action']}){note}\n\n{current}")
    issues = [f"- {c['description']} → {c.get('resolution', '')}" for c in brief.get("conflicts") or []
              if c["status"] == "resolved" and c["description"].startswith("Existing page issue")]
    public_brief = {k: v for k, v in brief.items() if k not in {"evidence", "provenance", "conflicts"}}
    from . import reuse

    lib = reuse.library(root)
    snippets_dir = root / reuse.REUSE_DIR / "snippets"
    snippet_list = []
    for path in sorted(snippets_dir.glob("*.md")) if snippets_dir.is_dir() else []:
        sections = re.findall(r"--8<--\s+\[start:([\w.-]+)\]", path.read_text(encoding="utf-8"))
        first = reuse.snippet_text(lib, path.name, None).strip().split("\n")[0][:90]
        snippet_list.append(f"  - {path.name}" + (f" (sections: {', '.join(sections)})" if sections else "") + f": {first}")
    prompt = template.format(
        reuse_keys="\n".join(f"  - {k} = {v}" for k, v in sorted(lib.keys.items())) or "  (none)",
        reuse_snippets="\n".join(snippet_list) or "  (none)",
        reuse_attributes="; ".join(f"{a}: {', '.join(v)}" for a, v in lib.attributes.items()) or "(none)",
        structure=structure_text(plan),
        profile=brief["profile"],
        doc_type=profiles.diataxis(brief),
        profile_guidance=profile.get("guidance", "").strip(),
        style_guide=style.drafting_guidance(style.guide_for(brief["profile"])).replace("\n", "\n  "),
        sections=", ".join(s["name"] for s in profile.get("sections") or []) or "none required",
        must_cover="\n".join(f"  - {c}" for c in brief.get("must_cover") or []) or "  (none)",
        audience=", ".join(brief["audience"]),
        user_task=brief["user_task"],
        today=today or dt.date.today().isoformat(),
        issues="\n".join(issues) or "(none)",
        brief_yaml=yaml.safe_dump(public_brief, sort_keys=False, allow_unicode=True),
        evidence=evidence,
        pages="\n\n".join(pages),
    )
    prompt, redactions = guardrails.redact(prompt)
    limit = guardrails.config()["limits"]["max_prompt_chars"]
    if len(prompt) > limit:
        raise DraftError(f"prompt is {len(prompt)} characters (limit {limit}); split the brief or trim evidence")
    return prompt, input_findings + redactions


def _parse(text: str) -> dict:
    text = text.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise DraftError(f"model did not return JSON: {error}") from error


def check_output(result: dict, brief: dict) -> dict:
    expected = {p["path"] for p in brief["pages"]}
    pages = result.get("pages")
    if not isinstance(pages, list):
        raise DraftError("`pages` missing from model output")
    got = {p.get("path") for p in pages if isinstance(p, dict)}
    scope = guardrails.scope_finding(sorted(got - expected))
    if scope is not None:
        raise DraftError(f"model wrote pages outside the brief: {sorted(got - expected)}", [scope])
    if expected - got:
        raise DraftError(f"model skipped pages: {sorted(expected - got)}")
    for page in pages:
        if not str(page.get("content", "")).strip():
            raise DraftError(f"empty content for {page['path']}")
    approved = {e["id"] for e in brief.get("evidence") or [] if e["status"] == "approved"}
    used = result.get("evidence_used") or {}
    unknown = sorted({i for ids in used.values() for i in ids} - approved)
    if unknown:
        raise DraftError(f"model cited evidence that is not approved: {unknown}")
    result.setdefault("open_questions", [])
    return result


def call_model(prompt: str, model: str, max_tokens: int = 16000) -> str:
    import anthropic  # lazy import: validation and dry runs need no SDK

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    response = client.messages.create(
        model=model, max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(block.text for block in response.content if getattr(block, "type", "") == "text")


def output_guardrails(result: dict, brief: dict, root: Path, support: str) -> list[Finding]:
    findings: list[Finding] = []
    for page in result["pages"]:
        path = root / page["path"]
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        findings += guardrails.check_page(page["path"], page["content"], old, stage="draft",
                                          profile=brief["profile"], support=support)
    return findings


def run(brief: dict, root: Path, model: str | None = None, completion: str | None = None) -> tuple[dict, dict]:
    """Return (result, provenance). `completion` lets tests inject a model reply.

    Raises DraftError (with .findings) when a process or output guardrail blocks the draft;
    nothing is written in that case.
    """
    from .evals import support_text  # lazy: evals imports this module

    if brief["status"] != "ready":
        raise DraftError("brief is not `ready`; the SME must approve it first")
    if any(c["status"] == "open" for c in brief.get("conflicts") or []):
        raise DraftError("brief has open conflicts")
    plan = load_approved_plan(brief, root)
    model = model or os.environ.get("DOCFLOW_MODEL", DEFAULT_MODEL)
    prompt, input_findings = build_prompt(brief, root, plan=plan)
    text = completion if completion is not None else call_model(prompt, model)
    result = check_output(_parse(text), brief)
    output_findings = output_guardrails(result, brief, root, support_text(brief, root))
    blocking = [f for f in output_findings if f.level == "error"]
    if blocking:
        raise DraftError(f"{len(blocking)} guardrail violation(s); no files were written", output_findings)
    result["guardrails"] = input_findings + output_findings
    for page in result["pages"]:
        path = root / page["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        content = page["content"] if page["content"].endswith("\n") else page["content"] + "\n"
        path.write_text(content, encoding="utf-8")
    provenance = {
        "step": "draft",
        "model": model,
        "prompt": PROMPT_VERSION,
        "plan": f"plans/{brief['id']}.yaml",
        "date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "evidence_used": result.get("evidence_used", {}),
    }
    return result, provenance


def pr_body(brief: dict, result: dict, provenance: dict) -> str:
    lines = [
        f"## Draft for {brief['id']}: {brief['title']}", "",
        f"Profile `{brief['profile']}`. Generated by `{provenance['model']}` with prompt `{provenance['prompt']}` from the approved brief "
        f"`briefs/{brief['id']}.yaml`. Treat it as a first draft.", "",
        "### Pages", "",
    ]
    for page in result["pages"]:
        used = ", ".join(result.get("evidence_used", {}).get(page["path"], [])) or "none recorded"
        lines.append(f"- `{page['path']}` (evidence: {used})")
    lines += ["", "### Guardrails", ""]
    notes = result.get("guardrails") or []
    lines += [f.line() for f in notes] or ["- ✅ Input and output guardrails passed with no findings."]
    lines += ["", "### Open questions", ""]
    lines += [f"- [ ] {q}" for q in result["open_questions"]] or ["- None raised."]
    lines += ["", "### Review", "",
              "- [ ] SME: behaviour, limits, and examples are correct.",
              "- [ ] Writer: task flow, structure, and style serve the reader.", ""]
    return "\n".join(lines)
