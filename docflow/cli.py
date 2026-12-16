"""docflow command line. Run from the repository root: `python -m docflow <command> ...`."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import brief as briefs
from . import draft, evals, evidence, examples, golden, guardrails, maintain, verify
from . import channels as channel_out
from . import dita as dita_rules
from . import execute, impact, reuse, style
from . import plan as plans
from .common import Finding, changed_files, has_errors, read_front_matter, render_findings, write_step_summary
from .jira import Jira, JiraError
from .openapi import load_all
from .rag import RagClient, RagError


def _root(args) -> Path:
    return Path(args.root).resolve()


def _emit(title: str, findings: list[Finding], out: str | None = None) -> str:
    markdown = render_findings(title, findings)
    print(markdown)
    write_step_summary(markdown)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        with open(out, "a", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
    return markdown


def _rag(args) -> RagClient | None:
    if getattr(args, "no_rag", False):
        return None
    try:
        return RagClient(args.rag_url)
    except RagError:
        return None


def _resolve_brief(root: Path, ref: str) -> Path:
    path = Path(ref)
    if path.suffix == ".yaml":
        return path if path.is_absolute() else root / path
    return briefs.brief_path(root, ref)


# --- commands ---------------------------------------------------------------

def cmd_brief_new(args) -> int:
    root = _root(args)
    path = briefs.brief_path(root, args.key)
    if path.exists():
        print(f"{path.relative_to(root)} already exists; leaving it as is")
        return 0
    briefs.save(path, briefs.scaffold(args.key, args.title, args.owner, args.sme, args.jira_url, args.profile))
    print(f"created {path.relative_to(root)}")
    return 0


def cmd_brief_validate(args) -> int:
    root = _root(args)
    if args.files:
        paths = [_resolve_brief(root, f) for f in args.files]
    elif args.changed_from:
        paths = [root / f for f in changed_files(args.changed_from, root)
                 if f.startswith(briefs.BRIEFS_DIR + "/") and f.endswith(".yaml")]
    else:
        paths = briefs.find_briefs(root)
    findings: list[Finding] = []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        try:
            data = briefs.load(path)
        except Exception as error:
            findings.append(Finding("error", f"cannot read brief: {error}", rel))
            continue
        findings += briefs.validate(data, root, require_ready=args.require_ready, where=rel)
    _emit(f"Brief validation ({len(paths)} brief(s))", findings, args.out)
    return 1 if has_errors(findings) else 0


def cmd_evidence(args) -> int:
    root = _root(args)
    path = _resolve_brief(root, args.brief)
    data = briefs.load(path)
    data, notes = evidence.gather(data, root, _rag(args), per_query=args.per_query)
    briefs.save(path, data)
    findings = briefs.validate(data, root, where=path.relative_to(root).as_posix())
    summary = evidence.summary_markdown(data, notes, findings)
    print(summary)
    write_step_summary(summary)
    if args.pr_body:
        Path(args.pr_body).write_text(summary, encoding="utf-8")
    return 0


def cmd_plan(args) -> int:
    root = _root(args)
    brief_file = _resolve_brief(root, args.key)
    brief = briefs.load(brief_file)
    path = plans.plan_path(root, brief["id"])
    rel = path.relative_to(root).as_posix()
    if args.plan_cmd == "new":
        if path.exists() and not args.force:
            print(f"{rel} already exists; use --force to regenerate (this discards review edits)")
            return 1
        plans.save(path, plans.generate(brief, root))
        print(f"created {rel}")
    data = plans.load(path)
    findings = plans.validate(data, brief, root, require_approved=getattr(args, "require_approved", False), where=rel)
    if args.plan_cmd in ("new", "review"):
        view = plans.render_review(data, findings)
        print(view)
        write_step_summary(view)
        if args.out:
            Path(args.out).write_text(view, encoding="utf-8")
        return 0
    if args.plan_cmd == "map":
        map_file = plans.write_map(data, root)
        print(f"wrote {map_file.relative_to(root).as_posix()}")
        return 0
    if args.plan_cmd == "validate":
        _emit(f"Strategy and IA plan {rel}", findings, args.out)
        return 1 if has_errors(findings) else 0
    if args.plan_cmd == "start":
        # Get started with drafting: requires approval, then syncs the brief and scaffolds pages.
        findings = plans.validate(data, brief, root, require_approved=True, where=rel)
        if has_errors(findings):
            _emit("The plan is not approved yet; drafting cannot start", findings)
            return 1
        briefs.save(brief_file, plans.sync_brief(data, brief, root))
        plans.fill_missing_links(data)
        plans.save(path, data)
        created = plans.scaffold(data, root)
        map_file = plans.write_map(data, root)
        snippet = plans.nav_snippet(data)
        summary = ("### Drafting started from the approved plan\n\n"
                   + (f"Created skeleton pages: {', '.join(f'`{c}`' for c in created)}\n\n" if created else "")
                   + f"Brief `{brief_file.relative_to(root).as_posix()}` now lists {len(brief['pages'])} page(s). "
                   + f"DITA map: `{map_file.relative_to(root).as_posix()}`.\n\n"
                   + "Add these entries to `mkdocs.yml` nav (docflow does not edit it):\n\n```yaml\n" + snippet + "```\n")
        print(summary)
        write_step_summary(summary)
        if args.out:
            Path(args.out).write_text(summary, encoding="utf-8")
        return 0
    return 0


def cmd_examples(args) -> int:
    root = _root(args)
    specs = sorted(str(p) for g in args.spec for p in root.glob(g))
    operations = load_all(specs)
    if args.files:
        pages = [root / f for f in args.files]
    elif args.changed_from:
        pages = [root / f for f in changed_files(args.changed_from, root) if f.startswith("docs/") and f.endswith(".md")]
    else:
        pages = sorted((root / "docs").rglob("*.md"))
    prefixes = tuple(args.prefix)
    findings: list[Finding] = []
    for page in pages:
        if page.is_file():
            for f in examples.check_page(page, operations, prefixes):
                f.where = f.where.replace(root.as_posix() + "/", "")
                findings.append(f)
    _emit(f"API examples vs contract ({len(pages)} page(s), {len(operations)} operation(s))", findings, args.out)
    return 1 if has_errors(findings) else 0


def cmd_draft(args) -> int:
    root = _root(args)
    path = _resolve_brief(root, args.brief)
    data = briefs.load(path)
    problems = briefs.validate(data, root, require_ready=True, where=path.relative_to(root).as_posix())
    if has_errors(problems):
        _emit("Brief is not ready for drafting", problems)
        return 1
    if args.dry_run:
        from . import plan as plans
        plan_file = plans.plan_path(root, data["id"])
        prompt, notes = draft.build_prompt(data, root, plan=plans.load(plan_file) if plan_file.is_file() else None)
        print(prompt)
        for f in notes:
            print(f.line(), file=sys.stderr)
        return 0
    completion = Path(args.completion).read_text(encoding="utf-8") if args.completion else None
    try:
        result, provenance = draft.run(data, root, model=args.model, completion=completion)
    except draft.DraftError as error:
        report = render_findings(f"Draft for {data['id']} rejected: {error}", error.findings)
        print(report, file=sys.stderr)
        write_step_summary(report)
        if args.pr_body:
            Path(args.pr_body).write_text(report, encoding="utf-8")
        return 1
    data.setdefault("provenance", []).append(provenance)
    briefs.save(path, data)
    body = draft.pr_body(data, result, provenance)
    print(body)
    write_step_summary(body)
    if args.pr_body:
        Path(args.pr_body).write_text(body, encoding="utf-8")
    return 0


def cmd_eval(args) -> int:
    root = _root(args)
    changed = changed_files(args.changed_from, root) if args.changed_from else None
    if args.brief:
        paths = [_resolve_brief(root, args.brief)]
    elif changed is not None:
        paths = briefs.briefs_touching(root, changed, pages_only=True)
    else:
        paths = []
    if not paths:
        _emit("Draft evals (advisory)", [Finding("info", "no brief is linked to the pages in this PR")], args.out)
        return 0
    report, payload = [], []
    judge_completion = Path(args.judge_completion).read_text(encoding="utf-8") if args.judge_completion else None
    for path in paths:
        data = briefs.load(path)
        results = evals.run(data, root, args.changed_from, judge=args.judge,
                            judge_completion=judge_completion, changed=changed)
        report.append(evals.render(data, results))
        payload.append(evals.to_json(data, results))
    markdown = "\n".join(report)
    print(markdown)
    write_step_summary(markdown)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(markdown)
    if args.json:
        Path(args.json).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 0  # advisory: never fails the build


def _page_profile(root: Path, page: str, linked: dict[str, dict]) -> str | None:
    """Profile from a linked brief, else front matter `docflow-profile`, else a path/tag guess."""
    if page in linked:
        return linked[page]["profile"]
    meta, _ = read_front_matter((root / page).read_text(encoding="utf-8"))
    if meta.get("docflow-profile"):
        return str(meta["docflow-profile"])
    hints = " ".join([page.lower()] + [str(t).lower() for t in (meta.get("tags") or []) + (meta.get("task") or [])])
    if "rollback" in hints or "deploy" in hints:
        return "deployment"
    if "install" in hints or "set-up" in hints or "setup" in hints:
        return "installation"
    if "troubleshoot" in hints:
        return "troubleshooting"
    return None


def cmd_guard(args) -> int:
    """Guardrails on lines added by a PR (stage `pr`). Blocking rules fail the command."""
    root = _root(args)
    files = args.files or [f for f in changed_files(args.changed_from, root) if f.startswith("docs/") and f.endswith(".md")]
    linked: dict[str, dict] = {}
    support_by_page: dict[str, str] = {}
    for path in briefs.find_briefs(root):
        try:
            data = briefs.load(path)
        except Exception:
            continue
        text = evals.support_text(data, root)
        for page in data.get("pages") or []:
            linked[page["path"]] = data
            support_by_page[page["path"]] = text
    findings: list[Finding] = []
    for page in files:
        if not (root / page).is_file():
            continue
        new = (root / page).read_text(encoding="utf-8")
        old = evals.previous_version(root, page, args.changed_from) if args.changed_from else None
        findings += guardrails.check_page(page, new, old, stage="pr", profile=_page_profile(root, page, linked),
                                          support=support_by_page.get(page, ""))
    _emit(f"Guardrails on changed lines ({len(files)} page(s))", findings, args.out)
    return 1 if has_errors(findings) else 0


def _guess_dita_type(root: Path, page: str, linked: dict[str, dict]) -> str:
    """Topic type from a linked brief's profile, front matter `dita-type`, or the page's shape."""
    meta, body = read_front_matter((root / page).read_text(encoding="utf-8"))
    if meta.get("dita-type") in dita_rules.config()["types"]:
        return str(meta["dita-type"])
    if page in linked:
        role = next((p.get("role") for p in linked[page]["pages"] if p["path"] == page), None)
        return dita_rules.topic_type(linked[page]["profile"], role or ("overview" if page.endswith("/index.md") else "task"))
    if page.endswith("/index.md") or "api-reference" in page:
        return "concept" if page.endswith("/index.md") else "reference"
    if "troubleshoot" in page:
        return "troubleshooting"
    topic = dita_rules.parse(read_front_matter((root / page).read_text(encoding="utf-8"))[1])
    has_steps = bool(dita_rules.parse_steps([r for sec in topic.sections for r in sec.lines])[0]) or bool(topic.step_headings)
    return "task" if has_steps else "concept"


def cmd_dita(args) -> int:
    """Advisory DITA-aligned Markdown check for any pages (no brief needed)."""
    root = _root(args)
    if args.files:
        pages = args.files
    elif args.changed_from:
        pages = [f for f in changed_files(args.changed_from, root) if f.startswith("docs/") and f.endswith(".md")]
    else:
        pages = [p.relative_to(root).as_posix() for p in maintain.published_pages(root)]
    linked = {}
    for path in briefs.find_briefs(root):
        try:
            data = briefs.load(path)
        except Exception:
            continue
        for page in data.get("pages") or []:
            linked[page["path"]] = data
    rows, findings = [], []
    for page in pages:
        if not (root / page).is_file():
            continue
        dita_type = _guess_dita_type(root, page, linked)
        found, score = dita_rules.check(page, (root / page).read_text(encoding="utf-8"), dita_type)
        rows.append((score, page, dita_type, len(found)))
        findings += found
    rows.sort()
    average = sum(r[0] for r in rows) / len(rows) if rows else 1.0
    table = [f"### DITA-aligned Markdown ({len(rows)} page(s), average {average:.0%}, advisory)", "",
             "| Page | Topic type | Score | Findings |", "|---|---|---|---|"]
    table += [f"| `{p}` | {t} | {s:.0%} | {n} |" for s, p, t, n in rows[: args.limit]]
    if len(rows) > args.limit:
        table.append(f"| … {len(rows) - args.limit} more | | | |")
    markdown = "\n".join(table) + "\n\n" + "\n".join(f.line() for f in findings[: args.limit * 4]) + "\n"
    print(markdown)
    write_step_summary(markdown)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(markdown)
    return 0  # advisory


def cmd_impact(args) -> int:
    """Docs impact: pages to review for what this PR changed (API operations and mapped code paths)."""
    import json as _json
    import os

    root = _root(args)
    since = impact.merge_base(root, args.base) if not args.no_merge_base else args.base
    body = os.environ.get("DOCFLOW_PR_BODY", "")
    if args.pr_body_file:
        body = Path(args.pr_body_file).read_text(encoding="utf-8")
    report = impact.analyse(root, since, None if args.working_tree else "HEAD", body)
    text = impact.markdown(report)
    print(text)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(text)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(_json.dumps(report, indent=2), encoding="utf-8")
    need = [p for p in report["pages"] if p["status"] == "needs review"]
    for p in need:  # GitHub annotations on the PR's Files tab
        print(f"::warning file={p['page']}::Docs impact: {p['reasons'][0]}")
    return 1 if (args.strict and need) else 0


def cmd_exec(args) -> int:
    """Run documented examples: API calls against a fresh reference service, and <!-- exec --> blocks."""
    import json as _json

    root = _root(args)
    pages = None
    if args.files:
        pages = list(args.files)
    elif args.changed_from or args.impacted_from:
        base = args.changed_from or args.impacted_from
        since = impact.merge_base(root, base)
        pages = [f for f in impact.changed_paths(root, since) if f.startswith("docs/") and f.endswith(".md")]
        if args.impacted_from:
            pages += [p["page"] for p in impact.analyse(root, since)["pages"]]
        pages = sorted(set(pages))
    report = execute.run(root, pages, args.track, start_services=args.start_services, install=args.install)
    text = execute.markdown(report)
    print(text)
    for page in report["pages"]:
        for block in page["blocks"]:
            if block["status"] != "passed":
                print(f"::error file={page['page']},line={block['line']}::Example failed: {block['message']}")
    if args.out:
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(text)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(_json.dumps(report, indent=2), encoding="utf-8")
    return 1 if report["failed"] else 0


def cmd_style(args) -> int:
    """Advisory: style-guide check (Microsoft for guides, Google for API docs) on whole pages."""
    root = _root(args)
    if args.files:
        pages = args.files
    elif args.changed_from:
        pages = [f for f in changed_files(args.changed_from, root) if f.startswith("docs/") and f.endswith(".md")]
    else:
        pages = [p.relative_to(root).as_posix() for p in maintain.published_pages(root)]
    report = style.check_files(root, pages, profile=args.profile)
    lines = ["### Style guide check (advisory)", "", "| Page | Guide | Score | Warnings | Suggestions |", "|---|---|---|---|---|"]
    rows = sorted(report.items(), key=lambda kv: (kv[1]["score"] if kv[1]["score"] is not None else 1))
    for page, r in rows[: args.limit]:
        warn = sum(1 for f in r["findings"] if f.level == "warning")
        lines.append(f"| `{page}` | {style.guides()[r['guide']]['name']} | {'n/a' if r['score'] is None else format(r['score'], '.0%')} | {warn} | {len(r['findings']) - warn} |")
    lines.append("")
    for page, r in rows[: args.limit]:
        lines += [f.line() for f in style.cap([f for f in r["findings"] if f.level == "warning" or args.suggestions])]
    markdown = "\n".join(lines) + "\n"
    print(markdown)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(markdown)
    return 0  # advisory


def cmd_reuse_check(args) -> int:
    """Blocking: unknown keys, missing snippets or sections, bad conditions, bad channels."""
    root = _root(args)
    if args.files:
        pages = args.files
    elif args.changed_from:
        changed = changed_files(args.changed_from, root)
        if any(f.startswith(reuse.REUSE_DIR + "/") for f in changed):
            pages = [p.relative_to(root).as_posix() for p in maintain.published_pages(root)]  # library changed: check all
        else:
            pages = [f for f in changed if f.startswith("docs/") and f.endswith(".md")]
    else:
        pages = [p.relative_to(root).as_posix() for p in maintain.published_pages(root)]
    findings = [Finding("error", p.message, p.where, rule="REUSE") for p in reuse.check_library(root)]
    for page in pages:
        if (root / page).is_file() and not page.startswith(reuse.REUSE_DIR + "/"):
            findings += [Finding("error", p.message, p.where, rule="REUSE")
                         for p in reuse.check_text((root / page).read_text(encoding="utf-8"), root, page)]
    _emit(f"Content reuse ({len(pages)} page(s))", findings, args.out)
    return 1 if has_errors(findings) else 0


def cmd_channels(args) -> int:
    lib = reuse.library(_root(args))
    print("| Channel | Output | Excludes | Key overrides | Description |\n|---|---|---|---|---|")
    for name, cfg in lib.channels.items():
        excl = "; ".join(f"{a}={','.join(v)}" for a, v in (cfg.get("exclude") or {}).items()) or "nothing"
        keys = ", ".join(reuse._flatten(cfg.get("keys") or {})) or "none"
        out = {"pdf": "PDF (DITA-OT)", "html5": "HTML5 (DITA-OT)"}.get(cfg.get("format"), "Markdown" if name != "web" else "MkDocs site")
        print(f"| {name} | {out} | {excl} | {keys} | {cfg.get('description', '')} |")
    return 0


def cmd_export(args) -> int:
    root = _root(args)
    try:
        result = channel_out.export(root, args.channel, Path(args.out) if args.out else None)
    except reuse.ReuseError as error:
        print(f"export failed: {error}", file=sys.stderr)
        return 1
    rel = result.out.relative_to(root) if result.out.is_relative_to(root) else result.out
    lines = [f"### Channel `{args.channel}` exported", "", f"- {result.pages} page(s) to `{rel}`"]
    if result.format:
        lines += [f"- Maps: {', '.join(f'`{m}`' for m in result.maps)}", f"- Filter: `{result.ditaval}`"]
        notes: dict[str, set[str]] = {}
        for note in result.report:
            page, _, message = note.partition(": ")
            notes.setdefault(message.split(";")[0].split(":")[0], set()).add(page)
        lines += [f"- {len(pages)} page(s): {kind}" for kind, pages in sorted(notes.items())]
    if args.build and result.format:
        code, output = channel_out.build(result, args.map, Path(args.dest) if args.dest else None)
        problems = [l for l in output.splitlines() if "Error" in l or "[DOT" in l and ("E]" in l or "F]" in l)]
        lines += ["", f"DITA-OT {result.format} build {'succeeded' if code == 0 else 'FAILED'}"] + [f"    {p}" for p in problems[:20]]
        markdown = "\n".join(lines) + "\n"
        print(markdown)
        write_step_summary(markdown)
        return code
    markdown = "\n".join(lines) + "\n"
    print(markdown)
    write_step_summary(markdown)
    return 0


def cmd_ui(args) -> int:
    """Start the docflow interface for this repository."""
    try:
        import uvicorn
    except ImportError:
        print("The interface needs FastAPI and uvicorn: pip install -r docflow/requirements.txt", file=sys.stderr)
        return 1
    os.environ["DOCFLOW_ROOT"] = str(_root(args))
    print(f"docflow interface: http://{args.host}:{args.port}  (repository {_root(args)})")
    uvicorn.run("docflow.ui.app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def cmd_eval_suite(args) -> int:
    report, ok = golden.run_suite()
    print(report)
    write_step_summary(report)
    return 0 if ok else 1


def cmd_calibration(args) -> int:
    report = golden.calibration_report(Path(args.file))
    print(report)
    write_step_summary(report)
    return 0


def cmd_touched(args) -> int:
    root = _root(args)
    files = changed_files(args.changed_from, root)
    keys = [briefs.load(p)["id"] for p in briefs.briefs_touching(root, files, pages_only=args.pages_only)]
    print(json.dumps(keys))
    return 0


def cmd_verify(args) -> int:
    root = _root(args)
    data = briefs.load(_resolve_brief(root, args.brief))
    findings, urls = verify.check_live(data, args.site_url, attempts=args.attempts, wait=args.wait)
    rag_result: dict = {}
    rag = _rag(args)
    if rag is None:
        findings.append(Finding("warning", "RAG citation check skipped (no RAG_URL)"))
    else:
        rag_findings, rag_result = verify.check_citation(data, rag)
        findings += rag_findings
    _emit(f"Post-publish verification for {data['id']}", findings, args.out)
    text = verify.report(data, urls, rag_result, findings)
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    jira = Jira()
    try:
        jira.comment(data["id"], text)
        if not has_errors(findings) and args.transition:
            jira.transition(data["id"], "verified")
    except JiraError as error:
        print(f"jira: {error}", file=sys.stderr)
    return 1 if has_errors(findings) else 0


def cmd_jira(args) -> int:
    jira = Jira()
    try:
        if args.jira_cmd == "comment":
            text = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else args.text
            jira.comment(args.key, text)
        elif args.jira_cmd == "transition":
            print(jira.transition(args.key, args.to))
        elif args.jira_cmd == "create":
            text = Path(args.body_file).read_text(encoding="utf-8")
            print(jira.create(args.project, args.summary, text, labels=args.label))
    except JiraError as error:
        print(f"jira: {error}", file=sys.stderr)
        return 1
    return 0


def cmd_maintain(args) -> int:
    root = _root(args)
    stale = maintain.freshness(root)
    gaps = maintain.coverage(root, tuple(args.spec))
    risky = maintain.guardrail_scan(root)
    _emit("Stale or unowned pages", stale, args.out)
    _emit("Contract operations without a task page", gaps, args.out)
    _emit("Guardrail issues in published pages", risky, args.out)
    print(f"::notice::docflow maintain: {len(stale)} freshness, {len(gaps)} coverage, {len(risky)} guardrail finding(s)")
    return 0


# --- parser -----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docflow", description=__doc__)
    parser.add_argument("--root", default=".", help="repository root (default: current directory)")
    sub = parser.add_subparsers(dest="command", required=True)

    brief = sub.add_parser("brief", help="create or validate briefs").add_subparsers(dest="brief_cmd", required=True)
    p = brief.add_parser("new", help="scaffold briefs/<KEY>.yaml")
    p.add_argument("key"); p.add_argument("--title", required=True)
    p.add_argument("--profile", default="user-guide", help="see docflow/profiles.yaml")
    p.add_argument("--owner", default=""); p.add_argument("--sme", default=""); p.add_argument("--jira-url", default="")
    p.set_defaults(func=cmd_brief_new)
    p = brief.add_parser("validate", help="schema and consistency checks")
    p.add_argument("files", nargs="*"); p.add_argument("--changed-from")
    p.add_argument("--require-ready", action="store_true"); p.add_argument("--out")
    p.set_defaults(func=cmd_brief_validate)

    p = sub.add_parser("evidence", help="gather candidate evidence into a brief")
    p.add_argument("brief"); p.add_argument("--rag-url"); p.add_argument("--no-rag", action="store_true")
    p.add_argument("--per-query", type=int, default=3); p.add_argument("--pr-body")
    p.set_defaults(func=cmd_evidence)

    plan_p = sub.add_parser("plan", help="content strategy and IA layer").add_subparsers(dest="plan_cmd", required=True)
    p = plan_p.add_parser("new", help="propose plans/<KEY>.yaml from the brief and its template")
    p.add_argument("key"); p.add_argument("--force", action="store_true"); p.add_argument("--out")
    p.set_defaults(func=cmd_plan)
    p = plan_p.add_parser("review", help="render the human review view (Markdown)")
    p.add_argument("key"); p.add_argument("--out")
    p.set_defaults(func=cmd_plan)
    p = plan_p.add_parser("validate", help="check the plan; --require-approved before drafting")
    p.add_argument("key"); p.add_argument("--require-approved", action="store_true"); p.add_argument("--out")
    p.set_defaults(func=cmd_plan)
    p = plan_p.add_parser("map", help="write maps/<KEY>.ditamap from the plan (DITA map of the page set)")
    p.add_argument("key")
    p.set_defaults(func=cmd_plan)
    p = plan_p.add_parser("start", help="after approval: sync the brief, scaffold new pages, write the DITA map, print nav entries")
    p.add_argument("key"); p.add_argument("--out")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("examples", help="check API examples in Markdown against OpenAPI")
    p.add_argument("files", nargs="*"); p.add_argument("--changed-from")
    p.add_argument("--spec", action="append", default=None, help="glob, repeatable (default: docs/openapi/v2/*.yaml)")
    p.add_argument("--prefix", action="append", default=None, help="only check calls under this path, repeatable (default: /v2/)")
    p.add_argument("--out")
    p.set_defaults(func=cmd_examples)

    p = sub.add_parser("draft", help="draft pages from an approved brief")
    p.add_argument("brief"); p.add_argument("--model"); p.add_argument("--dry-run", action="store_true")
    p.add_argument("--completion", help="use a saved model reply instead of calling the API (testing)")
    p.add_argument("--pr-body")
    p.set_defaults(func=cmd_draft)

    p = sub.add_parser("eval", help="advisory draft evals with scores")
    p.add_argument("--brief"); p.add_argument("--changed-from"); p.add_argument("--out"); p.add_argument("--json")
    p.add_argument("--judge", action="store_true", help="add the LLM rubric eval (needs ANTHROPIC_API_KEY)")
    p.add_argument("--judge-completion", help="use a saved judge reply (testing)")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("guard", help="guardrails on changed lines; fails on blocking rules")
    p.add_argument("files", nargs="*"); p.add_argument("--changed-from"); p.add_argument("--out")
    p.set_defaults(func=cmd_guard)

    p = sub.add_parser("dita", help="advisory DITA-aligned Markdown check for any pages")
    p.add_argument("files", nargs="*"); p.add_argument("--changed-from"); p.add_argument("--out")
    p.add_argument("--limit", type=int, default=40, help="rows and findings to show")
    p.set_defaults(func=cmd_dita)

    p = sub.add_parser("impact", help="docs impact: pages to review for what this PR changed (API operations, code paths)")
    p.add_argument("--base", default="origin/main", help="the branch the PR merges into; compared from its merge base")
    p.add_argument("--no-merge-base", action="store_true", help="compare with --base itself, not the merge base")
    p.add_argument("--working-tree", action="store_true", help="include uncommitted changes")
    p.add_argument("--pr-body-file", help="file with the PR description (else $DOCFLOW_PR_BODY), for docs-impact: lines")
    p.add_argument("--out"); p.add_argument("--json")
    p.add_argument("--strict", action="store_true", help="exit 1 while any page needs review")
    p.set_defaults(func=cmd_impact)

    p = sub.add_parser("exec", help="run documented examples and check what the page promises")
    p.add_argument("files", nargs="*")
    p.add_argument("--track", choices=["api", "general", "all"], default="all")
    p.add_argument("--changed-from", help="only pages this PR changed (from the merge base with this ref)")
    p.add_argument("--impacted-from", help="pages this PR changed plus pages its docs impact flags")
    p.add_argument("--start-services", action="store_true", help="start a fresh reference API for API pages")
    p.add_argument("--install", action="store_true", help="install the service's requirements first")
    p.add_argument("--out"); p.add_argument("--json")
    p.set_defaults(func=cmd_exec)

    p = sub.add_parser("style", help="advisory style-guide check: Microsoft for guides, Google for API docs")
    p.add_argument("files", nargs="*"); p.add_argument("--changed-from"); p.add_argument("--out")
    p.add_argument("--profile", help="force the guide for this profile instead of each page's folder")
    p.add_argument("--suggestions", action="store_true", help="also list suggestions (contractions, passive voice)")
    p.add_argument("--limit", type=int, default=40, help="pages to show")
    p.set_defaults(func=cmd_style)

    reuse_p = sub.add_parser("reuse", help="content reuse: keys, snippets, conditions").add_subparsers(dest="reuse_cmd", required=True)
    p = reuse_p.add_parser("check", help="blocking check of keys, snippets, conditions, and channels")
    p.add_argument("files", nargs="*"); p.add_argument("--changed-from"); p.add_argument("--out")
    p.set_defaults(func=cmd_reuse_check)

    p = sub.add_parser("channels", help="list output channels from docs/_reuse/channels.yml")
    p.set_defaults(func=cmd_channels)

    p = sub.add_parser("export", help="export one channel: resolved Markdown (web, rag) or DITA XML (pdf, html5, custom)")
    p.add_argument("--channel", required=True); p.add_argument("--out")
    p.add_argument("--build", action="store_true", help="also run DITA-OT (needs DITA_HOME or `dita` on PATH)")
    p.add_argument("--map", default="site.ditamap", help="map to build (site.ditamap or <KEY>.ditamap)")
    p.add_argument("--dest", help="DITA-OT output folder (default build/output/<channel>)")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("ui", help="start the docflow interface (guided phases for PMs, writers, and SMEs)")
    p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=8100)
    p.add_argument("--reload", action="store_true", help="reload on code changes (development)")
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("eval-suite", help="run the golden cases that test the evals and guardrails")
    p.set_defaults(func=cmd_eval_suite)

    p = sub.add_parser("calibration", help="precision per rule from reviewer feedback")
    p.add_argument("--file", default=str(Path(__file__).parent / "calibration.csv"))
    p.set_defaults(func=cmd_calibration)

    p = sub.add_parser("touched", help="print brief ids touched since a git ref, as JSON")
    p.add_argument("--changed-from", required=True)
    p.add_argument("--pages-only", action="store_true", help="ignore changes to the brief file itself")
    p.set_defaults(func=cmd_touched)

    p = sub.add_parser("verify", help="post-publish live page + RAG citation check")
    p.add_argument("brief"); p.add_argument("--site-url", required=True); p.add_argument("--rag-url")
    p.add_argument("--no-rag", action="store_true")
    p.add_argument("--attempts", type=int, default=10); p.add_argument("--wait", type=float, default=30.0)
    p.add_argument("--transition", action="store_true", help="move the Jira issue to Verified on success")
    p.add_argument("--out"); p.add_argument("--report")
    p.set_defaults(func=cmd_verify)

    jira = sub.add_parser("jira", help="Jira helpers").add_subparsers(dest="jira_cmd", required=True)
    p = jira.add_parser("comment"); p.add_argument("key"); p.add_argument("--text", default=""); p.add_argument("--body-file")
    p.set_defaults(func=cmd_jira)
    p = jira.add_parser("transition"); p.add_argument("key"); p.add_argument("--to", required=True)
    p.set_defaults(func=cmd_jira)
    p = jira.add_parser("create"); p.add_argument("--project", required=True); p.add_argument("--summary", required=True)
    p.add_argument("--body-file", required=True); p.add_argument("--label", action="append")
    p.set_defaults(func=cmd_jira)

    p = sub.add_parser("maintain", help="freshness and coverage report")
    p.add_argument("--spec", action="append", default=None); p.add_argument("--out")
    p.set_defaults(func=cmd_maintain)

    from .apidocs.cli import add_parser as add_api_parser
    add_api_parser(sub)
    return parser


def _utf8_output() -> None:
    """Windows pipes default to cp1252, which can't print ✅ or a page's own text; never crash on it."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)
    if getattr(args, "spec", "unset") is None:
        args.spec = ["docs/openapi/v2/*.yaml"]
    if getattr(args, "prefix", "unset") is None:
        args.prefix = ["/v2/"]
    if hasattr(args, "rag_url") and not args.rag_url:
        args.rag_url = os.environ.get("RAG_URL")
    return args.func(args)
