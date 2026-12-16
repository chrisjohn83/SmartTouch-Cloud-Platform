"""`python -m docflow api ...`: the API docs framework's commands."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ..common import Finding, write_step_summary
from . import apis, config, contract, framework, ground, guides, playground, reviews, versioning


def _annotate(findings: list[Finding]) -> None:
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    for f in findings:
        if f.level in ("error", "warning"):
            file = f.where.split(" ›")[0].split(":")[0]
            message = f"{f.rule}: {f.message}".replace("\n", " ")
            print(f"::{f.level} file={file}::{message}" if file.endswith((".yaml", ".md", ".py")) else f"::{f.level}::{message}")


def _write(args, text: str, data=None) -> None:
    print(text)
    write_step_summary(text)
    if getattr(args, "out", None):
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if getattr(args, "json", None) and data is not None:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(data, indent=2, default=lambda o: o.__dict__), encoding="utf-8")


def _names(args) -> list[str]:
    return [args.api] if getattr(args, "api", None) else list(apis())


def _lines(findings: list[Finding], limit: int = 60) -> list[str]:
    return [f.line() for f in findings[:limit]] + ([f"- … and {len(findings) - limit} more"] if len(findings) > limit else [])


def cmd_check(args) -> int:
    root = Path(args.root).resolve()
    result = framework.check(root, None if args.no_version else args.base, not args.no_merge_base, os.environ.get("RAG_URL"), args.oasdiff)
    _annotate(result["findings"])
    _write(args, framework.markdown(result), result)
    return 1 if any(f.level == "error" for f in result["findings"]) else 0


def cmd_coverage(args) -> int:
    root = Path(args.root).resolve()
    out, findings = ["## API reference completeness (E-REFERENCE)", ""], []
    for name in _names(args):
        rep = contract.report(root, name)
        t = rep["totals"]
        out.append(f"- **{rep['title']}** {round((rep['score'] or 0) * 100)}%: {t['described_operations']}/{t['operations']} operations, "
                   f"{t['described_parameters']}/{t['parameters']} parameters, {t['described_fields']}/{t['fields']} fields described; "
                   f"{t['errors_declared']} errors declared for {t['errors_in_code']} in the code; {t['operations_with_examples']} with examples")
        findings += rep["findings"]
    _annotate(findings)
    _write(args, "\n".join(out + [""] + _lines(findings)))
    return 1 if any(f.level == "error" for f in findings) else 0


def cmd_ground(args) -> int:
    root = Path(args.root).resolve()
    out, findings = ["## Grounding (E-GROUND) and Google style", ""], []
    data = {}
    for name in _names(args):
        g = ground.ground(root, name, os.environ.get("RAG_URL"), reviews.reviewed_keys(root, name))
        st = ground.style_check(root, name)
        data[name] = g
        counts = ", ".join(f"{v} {k}" for k, v in sorted(g["counts"].items()))
        out.append(f"- **{config()['apis'][name]['title']}** grounding {round((g['score'] or 0) * 100)}% ({counts}); "
                   f"Google style {round((st['score'] or 0) * 100)}%, {len(st['findings'])} finding(s). Docs: {g['rag']}.")
        findings += g["findings"] + st["findings"]
    _annotate(findings)
    _write(args, "\n".join(out + [""] + _lines([f for f in findings if f.level != "info"] + [f for f in findings if f.level == "info"])), data)
    return 1 if any(f.level == "error" for f in findings) else 0


def cmd_examples(args) -> int:
    root = Path(args.root).resolve()
    names = _names(args)
    findings: list[Finding] = []
    out = ["## Playground examples (E-EXAMPLES)", ""]
    for name in names:
        s = playground.check_static(root, name)
        findings += s["findings"] + playground.playground_html_problems(root, name)
        out.append(f"- **{config()['apis'][name]['title']}**: {len(s['steps'])} steps cover {len(s['covered'])}/{s['operations']} operations")
    live = None
    if not args.offline:
        live = playground.run(root, names, start_services=args.start_services, install=args.install, base_url=args.base_url, record=args.record)
        out += ["", "| API | Passed | Failed |", "|---|---|---|"]
        for name, r in live.items():
            out.append(f"| {config()['apis'][name]['title']} | {r['passed']} | {r['total'] - r['passed']} |")
            findings += r["findings"]
        if args.record:
            out += ["", "Recorded the responses into the example files. Re-export the contract: "
                        "`python services/platform-api-v2/scripts/export_openapi.py`"]
    _annotate(findings)
    _write(args, "\n".join(out + [""] + _lines(findings)), live)
    return 1 if any(f.level == "error" for f in findings) else 0


def cmd_version(args) -> int:
    root = Path(args.root).resolve()
    rep = versioning.report(root, args.base, not args.no_merge_base, args.oasdiff)
    _annotate(rep["findings"])
    text = versioning.markdown(rep) + "\n" + "\n".join(_lines(rep["findings"]))
    _write(args, text, rep)
    return 1 if any(f.level == "error" for f in rep["findings"]) else 0


def cmd_changelog(args) -> int:
    root = Path(args.root).resolve()
    rep = versioning.report(root, args.base, not args.no_merge_base, args.oasdiff)
    entry = versioning.changelog_entry(rep)
    if args.write:
        path = root / config()["changelog"]
        text = path.read_text(encoding="utf-8") if path.is_file() else "# API changelog\n\n"
        marker = text.find("\n## ")
        text = (text[:marker + 1] + entry + "\n" + text[marker + 1:]) if marker >= 0 else text.rstrip() + "\n\n" + entry
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"Added a draft {rep['version']} section to {config()['changelog']}; edit it before you commit.")
    else:
        print(entry)
    return 0


def cmd_guides(args) -> int:
    root = Path(args.root).resolve()
    rep = guides.report(root)
    out = ["## API guides (E-GUIDES)", "", f"Guides use {rep['covered']} of {rep['operations']} operations.", ""]
    for kind in rep["kinds"].values():
        out.append(f"- **{kind['title']}**: {sum(1 for p in kind['pages'] if p['exists'])} pages")
    if rep["gaps"]:
        out += ["", "No guide uses: " + ", ".join(f"`{g['key']}`" for g in rep["gaps"])]
    _write(args, "\n".join(out + [""] + _lines(rep["findings"])), rep)
    return 0


def cmd_reviews(args) -> int:
    root = Path(args.root).resolve()
    out = ["## Operation reviews (G-API2)", ""]
    for name in _names(args):
        s = reviews.state(root, name)
        out.append(f"- **{s['title']}**: " + ", ".join(f"{v} {k}" for k, v in sorted(s["counts"].items())))
    findings = reviews.findings(root)
    _write(args, "\n".join(out + [""] + _lines(findings)))
    return 1 if args.strict and any(f.level in ("error", "warning") for f in findings) else 0


def add_parser(sub) -> None:
    api_p = sub.add_parser("api", help="API docs framework: reference, grounding, examples, versioning, guides, reviews")
    cmds = api_p.add_subparsers(dest="api_cmd", required=True)

    def base_args(p):
        p.add_argument("--base", default="origin/main", help="compare with this ref (its merge base with HEAD)")
        p.add_argument("--no-merge-base", action="store_true", help="compare with --base itself")
        p.add_argument("--oasdiff", help="path to oasdiff (default: on PATH; without it docflow's own classifier runs)")

    p = cmds.add_parser("check", help="every offline API docs eval, with the version check; fails on errors")
    base_args(p)
    p.add_argument("--no-version", action="store_true", help="skip the version check (no git history)")
    p.add_argument("--out"); p.add_argument("--json")
    p.set_defaults(func=cmd_check)

    p = cmds.add_parser("coverage", help="E-REFERENCE: how complete each API's reference is")
    p.add_argument("--api", choices=list(apis())); p.add_argument("--out")
    p.set_defaults(func=cmd_coverage)

    p = cmds.add_parser("ground", help="E-GROUND and Google style for the descriptions in the contract")
    p.add_argument("--api", choices=list(apis())); p.add_argument("--out"); p.add_argument("--json")
    p.set_defaults(func=cmd_ground)

    p = cmds.add_parser("examples", help="E-EXAMPLES: validate the playground's test data and run it on a sandbox")
    p.add_argument("--api", choices=list(apis()))
    p.add_argument("--offline", action="store_true", help="only the checks that need no service")
    p.add_argument("--start-services", action="store_true", help="start a fresh reference service (exec.yaml) first")
    p.add_argument("--install", action="store_true", help="install the service's requirements first")
    p.add_argument("--base-url", help="use a service that is already running here")
    p.add_argument("--record", action="store_true", help="write the responses into the example files")
    p.add_argument("--out"); p.add_argument("--json")
    p.set_defaults(func=cmd_examples)

    p = cmds.add_parser("version", help="E-VERSION: semantic version, breaking changes, deprecations, changelog")
    base_args(p)
    p.add_argument("--out"); p.add_argument("--json")
    p.set_defaults(func=cmd_version)

    p = cmds.add_parser("changelog", help="draft the changelog section for the new version")
    base_args(p)
    p.add_argument("--write", action="store_true", help="insert the draft into the changelog page")
    p.set_defaults(func=cmd_changelog)

    p = cmds.add_parser("guides", help="E-GUIDES: onboarding, authentication, and usage guides")
    p.add_argument("--out"); p.add_argument("--json")
    p.set_defaults(func=cmd_guides)

    p = cmds.add_parser("reviews", help="G-API2: the per-operation review state")
    p.add_argument("--api", choices=list(apis())); p.add_argument("--strict", action="store_true")
    p.add_argument("--out")
    p.set_defaults(func=cmd_reviews)
