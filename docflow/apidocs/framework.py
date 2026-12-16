"""The API docs framework as a whole: its phases, its governance view, and `check`, which runs
every API docs eval at once (used by CI and `python -m docflow api check`)."""
from __future__ import annotations

from pathlib import Path

from .. import governance, style, tracks
from ..common import Finding
from . import apis, config, contract, ground, guides, playground, reviews, versioning

PHASES = [
    {"id": "contract", "title": "Contract", "owner": "Engineer", "controls": {"evals": ["E-REFERENCE"], "gates": []},
     "guide": "The code is the source of truth. FastAPI generates each OpenAPI document; the export adds the docs layer and CI fails "
              "if a committed document is out of date. Here: each API's operations, what the code says they return, and how complete the reference is."},
    {"id": "reference", "title": "Reference", "owner": "Writer", "controls": {"evals": ["E-REFERENCE"], "gates": []},
     "guide": "Writers own the docs layer (docs/openapi/v2/overlays): what each operation is for, what each input means, and what "
              "causes each error. The code decides the structure; the docs layer can't add a path, a field, or a success code."},
    {"id": "grounding", "title": "Grounding", "owner": "Writer · SME", "controls": {"evals": ["E-GROUND"], "gates": []},
     "guide": "Every sentence is checked against the code, the contract, the recorded examples, and the docs (RAG, or a local index of the "
              "published pages). Specifics that appear nowhere fail. Sentences with nothing to check go to the SME."},
    {"id": "style", "title": "Google style", "owner": "Writer", "controls": {"evals": ["E-STYLE"], "gates": []},
     "guide": "The Google developer documentation style guide, on the descriptions inside the contract, where Vale can't reach: code font "
              "for fields and paths, present tense, second person, active voice."},
    {"id": "playground", "title": "Playground data", "owner": "Writer · Engineer", "controls": {"evals": ["E-EXAMPLES"], "gates": []},
     "guide": "Example steps from the sandbox's sample data (docs/openapi/v2/examples) become the reference's examples and the playground's "
              "prefilled values, with the token filled in. CI runs every step on a fresh sandbox and compares the response with the recorded one."},
    {"id": "guides", "title": "Guides", "owner": "Writer", "controls": {"evals": ["E-GUIDES", "E-EXEC", "E-STYLE"], "gates": ["G4"]},
     "guide": "Onboarding and quickstarts, authentication and authorization, and usage guides. Each page's runnable examples run in CI (E-EXEC). "
              "Operations that no guide uses yet are candidates for a new guide: start a docflow request for one."},
    {"id": "versioning", "title": "Versioning", "owner": "API owner", "controls": {"evals": ["E-VERSION", "E-IMPACT"], "gates": ["G-API1"]},
     "guide": "One version for the contract (app/version.py), checked against what changed since the merge base: patch for documentation, minor "
              "for additions and approved corrections. Breaking changes need a new major API or the API owner's approval. Deprecations "
              "carry a sunset and a replacement, and every version has a changelog section."},
    {"id": "review", "title": "Review", "owner": "Writer · SME", "controls": {"evals": ["E-REVIEW"], "gates": ["G-API2"]},
     "guide": "Per operation, the writer checks that the reference explains it and the SME checks that it's right and fits what developers "
              "use it for. A review goes stale as soon as the operation's contract, descriptions, or examples change."},
    {"id": "publish", "title": "Publish", "owner": "Writer", "controls": {"evals": [], "gates": ["G4"]},
     "guide": "One contract, several outputs: the read-only reference and the try-it playground (both Scalar, loading the committed contract "
              "when the page opens, so they can't go stale), the MkDocs pages, and the RAG index. Nothing publishes until docs-gate is "
              "green and the pull request is approved."},
]

PRINCIPLES = [
    "The code owns the structure; writers own the words. The docs layer can describe the contract but can't change it.",
    "Every specific in the reference traces to the code, the contract, a real response, or a cited source; the rest is confirmed by an SME.",
    "Examples are tests: each one runs on a fresh sandbox in CI and must return what the reference shows.",
    "Clients learn what changed from the version number and the changelog, never from a broken call.",
    "Same engine as the General track: requests, briefs, IA, guardrails, reuse, channels, and the human gates.",
]


def check(root: Path, base: str | None = "origin/main", use_merge_base: bool = True, rag_url: str | None = None,
          oasdiff: str | None = None) -> dict:
    """Every offline API docs eval. (The live examples run separately, with a service.)"""
    out: dict = {"apis": {}, "findings": []}
    for name in apis():
        reviewed = reviews.reviewed_keys(root, name)
        rep = contract.report(root, name)
        gr = ground.ground(root, name, rag_url, reviewed)
        st = ground.style_check(root, name)
        ex = playground.check_static(root, name)
        html = playground.playground_html_problems(root, name)
        out["apis"][name] = {"reference": rep["score"], "grounding": gr["score"], "style": st["score"], "examples": ex["score"],
                             "ground_counts": gr["counts"], "totals": rep["totals"]}
        out["findings"] += rep["findings"] + gr["findings"] + st["findings"] + ex["findings"] + html
    g = guides.report(root)
    out["guides"] = {"covered": g["covered"], "operations": g["operations"], "gaps": [x["key"] for x in g["gaps"]]}
    out["findings"] += g["findings"]
    out["findings"] += reviews.findings(root)
    out["reviews"] = {name: reviews.state(root, name)["counts"] for name in apis()}
    if base:
        v = versioning.report(root, base, use_merge_base, oasdiff)
        out["version"] = {k: v[k] for k in ("base_version", "version", "bump", "required", "expected", "engine", "has_changelog_section")}
        out["version_markdown"] = versioning.markdown(v)
        out["findings"] += v["findings"]
    return out


def markdown(result: dict) -> str:
    lines = ["## API docs framework", "", "| API | Reference | Grounding | Google style | Examples | Needs SME |", "|---|---|---|---|---|---|"]
    pct = lambda v: "n/a" if v is None else f"{round(v * 100)}%"
    for name, r in result["apis"].items():
        lines.append(f"| {config()['apis'][name]['title']} | {pct(r['reference'])} | {pct(r['grounding'])} | {pct(r['style'])} | "
                     f"{pct(r['examples'])} | {r['ground_counts'].get('needs-sme', 0)} |")
    gd = result["guides"]
    lines += ["", f"Guides use **{gd['covered']} of {gd['operations']}** operations."]
    if result.get("version_markdown"):
        lines += ["", result["version_markdown"]]
    errors = [f for f in result["findings"] if f.level == "error"]
    warnings = [f for f in result["findings"] if f.level == "warning"]
    lines += ["", f"**{len(errors)} error(s), {len(warnings)} warning(s).**", ""]
    for f in errors[:40] + warnings[:25]:
        lines.append(f.line())
    return "\n".join(lines) + "\n"


def governance_view(root: Path) -> dict:
    """The API track's slice of the shared governance model, plus its own phases and gates."""
    gov = governance.model(root=root)
    api_track = tracks.tracks()["api"]
    evals = [e for e in gov["evals"] if "api" in (e.get("tracks") or [])]
    ci = [c for c in gov["ci"]["checks"] if "api" in c["tracks"]]
    gates = governance.GATES + governance.API_GATES
    guide = style.guides()[api_track["style_guide"]]
    return {
        "principles": PRINCIPLES,
        "phases": PHASES,
        "gates": gates,
        "evals": evals,
        "ci": {"checks": ci, "counts": {e: sum(1 for c in ci if c["effect"] == e) for e in {c["effect"] for c in ci}}},
        "style": {"id": api_track["style_guide"], "name": guide.get("name", "Google developer documentation style guide"),
                  "rules": [{k: r[k] for k in ("id", "message", "link", "level")} for r in style.rules_for(api_track["style_guide"])]},
        "guardrails": gov["guardrails"],
        "review_checklist": config()["review"]["checklist"],
        "versioning": config()["versioning"],
        "track": {k: api_track[k] for k in ("name", "summary", "profiles", "style_guide", "evals")},
    }
