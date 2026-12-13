"""Content strategy and information architecture (IA) layer.

    brief (SME-approved)  ->  docflow plan new  ->  plans/<KEY>.yaml  ->  IA Review (people)
        ->  approved plan  ->  docflow plan sync + scaffold  ->  drafting

The plan proposes a strategy (purpose, audience, scope, success measures, maintenance),
an IA (navigation placement, page set, outlines, metadata, links, sequence), and a review
section. Reviewers correct the YAML in the PR, CI re-validates it and refreshes the
review view, and drafting is refused until the review decision is `approved`.
"""
from __future__ import annotations

import datetime as dt
import difflib
import os
import re
from functools import lru_cache
from pathlib import Path

import yaml

from . import dita, profiles
from .brief import _Dumper
from .common import PACKAGE_DIR, Finding, read_front_matter

PLANS_DIR = "plans"
H1 = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
VERBS = {"add", "check", "choose", "configure", "connect", "create", "debug", "delete", "deploy", "enable",
         "find", "fix", "get", "inspect", "install", "manage", "migrate", "monitor", "open", "prepare",
         "promote", "register", "remove", "roll", "run", "set", "start", "submit", "test", "troubleshoot",
         "uninstall", "update", "upgrade", "use", "verify", "view", "write", "build", "call", "send"}
PROPER_NOUNS = {"SmartTouch", "Windows", "Linux", "PowerShell", "Kubernetes", "MkDocs", "Docker", "GitHub",
                "Jira", "Argo", "Python", "Homebrew", "Helm", "Azure", "Playground"}
DECISIONS = ("pending", "changes_requested", "approved")
REVIEW_ROLES = ("content_lead", "writer", "sme")


# --- templates and site structure ------------------------------------------

@lru_cache(maxsize=1)
def templates() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "strategy.yaml").read_text(encoding="utf-8"))["templates"]


def template_for(profile: str) -> tuple[str, dict]:
    for name, template in templates().items():
        if profile in template.get("profiles", []):
            return name, template
    return "reference", templates()["reference"]


class _MkDocsLoader(yaml.SafeLoader):
    pass


_MkDocsLoader.add_multi_constructor("tag:yaml.org,2002:python/", lambda loader, suffix, node: None)
_MkDocsLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def mkdocs_config(root: Path) -> dict:
    path = root / "mkdocs.yml"
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_MkDocsLoader) if path.is_file() else {}


def nav_locations(root: Path) -> dict[str, list[str]]:
    """docs-relative page path -> list of nav titles leading to it."""
    found: dict[str, list[str]] = {}

    def walk(items, trail):
        for item in items or []:
            if isinstance(item, str):
                found[item] = trail
            elif isinstance(item, dict):
                for title, value in item.items():
                    if isinstance(value, str):
                        found[value] = trail + [title]
                    else:
                        walk(value, trail + [title])

    walk(mkdocs_config(root).get("nav"), [])
    return found


def excluded_prefixes(root: Path) -> list[str]:
    raw = str(mkdocs_config(root).get("exclude_docs") or "")
    return [line.strip().rstrip("*").rstrip("/") for line in raw.splitlines() if line.strip()]


def site_titles(root: Path) -> dict[str, str]:
    """docs path -> H1 title for every page on disk."""
    titles = {}
    for path in (root / "docs").rglob("*.md"):
        _, body = read_front_matter(path.read_text(encoding="utf-8", errors="replace"))
        m = H1.search(body)
        if m:
            titles[path.relative_to(root).as_posix()] = m.group(1).strip()
    return titles


# --- helpers ------------------------------------------------------------------

def _slug(path: str) -> str:
    return re.sub(r"^\d+-", "", Path(path).stem)


def _sequence(path: str) -> int | None:
    m = re.match(r"^(\d+)-", Path(path).name)
    return int(m.group(1)) if m else None


def _title_from_slug(slug: str) -> str:
    words = slug.replace("how-to-", "").split("-")
    return " ".join(words).capitalize()


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())} - {"the", "and", "for", "with", "your", "how", "you"}


def _fill(text: str, values: dict) -> str:
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):
        return text


def _first_sentence(body: str) -> str:
    """First reader-facing sentence of the page's introduction (text between the H1 and the
    first H2). Lead-ins ending in a colon and non-paragraph blocks don't count."""
    intro = re.split(r"^##\s", body, maxsplit=1, flags=re.MULTILINE)[0]
    intro = re.sub(r"^```.*?^```", "", intro, flags=re.DOTALL | re.MULTILINE)
    for block in re.split(r"\n\s*\n", intro):
        text = block.strip()
        if text and not text.startswith(("#", "<", "|", "-", "*", ">", "!", "1.", "?")):
            sentence = re.split(r"(?<=[.!?])\s", " ".join(text.split()))[0]
            if sentence.endswith(":") or len(sentence) > 200:
                return ""
            return sentence
    return ""


def _role(path: str) -> str:
    return "overview" if path.endswith("/index.md") or path == "docs/index.md" else "task"


def plan_path(root: Path, key: str) -> Path:
    return root / PLANS_DIR / f"{key}.yaml"


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def save(path: Path, plan: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(plan, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")


# --- generate -----------------------------------------------------------------

def generate(brief: dict, root: Path, product: str | None = None) -> dict:
    """Propose a strategy and IA for a brief. Deterministic: same inputs, same plan."""
    template_name, template = template_for(brief["profile"])
    strategy_t, ia_t = template["strategy"], template["ia"]
    profile = profiles.get(brief["profile"])

    brief_pages = [p["path"] for p in brief["pages"]]
    if brief_pages:
        folder = os.path.commonpath([str(Path(p).parent) for p in brief_pages]).replace("\\", "/")
    else:
        folder = _fill(ia_t["folder"], {"group": "todo"})
    group = Path(folder).name
    product = product or brief.get("product") or "SmartTouch"
    values = {"product": product, "group": group, "group_title": group.replace("-", " ").capitalize()}
    default_location = list(ia_t["nav_section"]) + ([values["group_title"]] if "{group}" in ia_t["folder"] else [])

    navs = nav_locations(root)
    excluded = excluded_prefixes(root)
    titles = site_titles(root)

    sibling_trail = next((navs[p.removeprefix("docs/")][:-1] for p in brief_pages if p.removeprefix("docs/") in navs), None)

    def nav_status(path: str) -> tuple[str, list[str], str]:
        """(status, parent nav trail, current nav label)."""
        rel = path.removeprefix("docs/")
        if any(rel.startswith(prefix) for prefix in excluded):
            return "excluded", default_location, ""
        if rel in navs:
            return "in-nav", navs[rel][:-1], navs[rel][-1] if navs[rel] else ""
        return ("not-in-nav" if (root / path).is_file() else "new"), sibling_trail or default_location, ""

    pages = []
    bodies: dict[str, str] = {}
    used_template_slugs = set()
    for page in brief["pages"]:
        path = page["path"]
        existing = (root / path).read_text(encoding="utf-8") if (root / path).is_file() else ""
        meta, body = read_front_matter(existing)
        bodies[path] = body
        role = page.get("role") or _role(path)
        slug = _slug(path)
        match = None
        for candidate in ia_t.get("page_set") or []:
            if candidate["slug"] == slug or candidate["slug"] in slug or slug in candidate["slug"]:
                match = candidate
                used_template_slugs.add(candidate["slug"])
                break
        h1 = H1.search(body)
        title = h1.group(1).strip() if h1 else (_fill(match["title"], values) if match else _title_from_slug(slug))
        if role == "overview":
            outline = list(ia_t["landing"]["outline"])
            purpose = f"Orient readers and list the {template['label'].lower()} pages in order."
        else:
            outline = list(match["outline"] if match else ia_t.get("task_outline") or [s["name"] for s in profile.get("sections") or []])
            purpose = match["purpose"] if match else _first_sentence(body) or f"Help the reader {title[0].lower() + title[1:].rstrip('?.')}."
            role = match.get("role", role) if match else role
        status, trail, label = nav_status(path)
        questions = list(meta.get("ai-retrieval-questions") or [])
        if not questions and role != "overview":
            questions = [f"How do I {title[0].lower() + title[1:]}?"]
        pages.append({
            "path": path,
            "include": True,
            "title": title,
            "role": role,
            "dita_type": dita.topic_type(brief["profile"], role),
            "sequence": _sequence(path),
            "purpose": purpose,
            # Reader-facing text only: the page's own intro, else the template's purpose; never a
            # writer note like "Help the reader…". Empty asks reviewers to write one.
            "shortdesc": _first_sentence(body) or (match["purpose"] if match and role != "overview" else ""),
            "outline": outline,
            "covers": [],
            "nav": {"status": status, "location": trail, "label": label or title},
            "metadata": {
                "persona": meta.get("persona") or ia_t["metadata_defaults"].get("persona"),
                "task": meta.get("task") or [],
                "tags": meta.get("tags") or [],
                "part-of": meta.get("part-of") or group,
                "owner": meta.get("owner") or brief["owner"],
                "review-cadence": meta.get("review-cadence") or strategy_t["maintenance"]["review_cadence"],
            },
            "retrieval_questions": questions,
            "links_to": [],
            "source": "brief",
        })

    # Template pages the brief did not ask for become suggestions for the reviewers.
    next_seq = max([p["sequence"] or 0 for p in pages] + [0]) + 1
    for candidate in ia_t.get("page_set") or []:
        if candidate["slug"] in used_template_slugs:
            continue
        name = _fill(ia_t["file_pattern"], {"nn": next_seq, "slug": candidate["slug"]})
        if "{nn" in ia_t["file_pattern"]:
            next_seq += 1
        path = f"{folder}/{name}"
        status, trail, _ = nav_status(path)
        title = _fill(candidate["title"], values)
        pages.append({
            "path": path,
            "include": False,
            "title": title,
            "role": candidate.get("role", "task"),
            "dita_type": dita.topic_type(brief["profile"], candidate.get("role", "task")),
            "sequence": _sequence(path),
            "purpose": candidate["purpose"],
            "shortdesc": candidate["purpose"],
            "outline": list(candidate["outline"]),
            "covers": [],
            "nav": {"status": status, "location": trail, "label": title},
            "metadata": {"persona": ia_t["metadata_defaults"].get("persona"), "task": [], "tags": [],
                         "part-of": group, "owner": brief["owner"],
                         "review-cadence": strategy_t["maintenance"]["review_cadence"]},
            "retrieval_questions": [f"How do I {title[0].lower() + title[1:]}?"],
            "links_to": [],
            "source": (f"existing page, not in this brief; suggested by the {template['label'].lower()} template"
                       if (root / path).is_file() else f"suggested by the {template['label'].lower()} template")
                      + (" (recommended)" if candidate.get("required") else ""),
        })

    assign_coverage(brief, pages, bodies)
    add_links(pages, ia_t)

    # Possible duplicates elsewhere on the site.
    duplicates = []
    for page in pages:
        for other, other_title in titles.items():
            if other == page["path"] or other.startswith(folder + "/"):
                continue
            ratio = difflib.SequenceMatcher(a=page["title"].lower(), b=other_title.lower()).ratio()
            a, b = _words(page["title"]), _words(other_title)
            jaccard = len(a & b) / len(a | b) if a | b else 0
            if ratio >= 0.75 and jaccard >= 0.6:
                duplicates.append({"page": page["path"], "similar_to": other, "title": other_title, "similarity": round(ratio, 2)})

    checklist = [{"item": item, "area": "strategy", "done": False} for item in template["review_checklist"]["strategy"]]
    checklist += [{"item": item, "area": "ia", "done": False} for item in template["review_checklist"]["ia"]]

    return {
        "id": brief["id"],
        "brief": f"briefs/{brief['id']}.yaml",
        "output_type": template_name,
        "profile": brief["profile"],
        "generated": dt.date.today().isoformat(),
        "strategy": {
            "purpose": strategy_t["purpose"].strip(),
            "reader_goal": brief["user_task"],
            "audience": brief["audience"],
            "audience_assumptions": strategy_t["audience_assumptions"],
            "reader_questions": strategy_t["reader_questions"],
            "scope_in": strategy_t["scope_in"],
            "scope_out": strategy_t["scope_out"],
            "content_model": strategy_t["content_model"].strip(),
            "voice_and_style": strategy_t["voice_and_style"],
            "reuse": strategy_t["reuse"],
            "success_measures": strategy_t["success_measures"],
            "maintenance": {**strategy_t["maintenance"], "owner": brief["owner"]},
            "target_release": brief["target_release"],
        },
        "ia": {
            "section": list(ia_t["nav_section"]),
            "folder": folder,
            "file_pattern": ia_t["file_pattern"],
            "max_nav_depth": ia_t["max_nav_depth"],
            "naming": ia_t["naming"],
            "linking": ia_t["linking"],
            "required_links": ia_t.get("required_links") or [],
            "pages": pages,
            "possible_duplicates": duplicates,
        },
        "review": {
            "decision": "pending",
            # Who is expected to review, and who actually signed. Signatures start empty:
            # a name in `reviewers` means that person reviewed and approved.
            "assigned": {"content_lead": "", "writer": brief["owner"], "sme": brief["sme"]},
            "reviewers": {"content_lead": "", "writer": "", "sme": ""},
            "checklist": checklist,
            "changes": [],
            "notes": "",
        },
    }


def assign_coverage(brief: dict, pages: list[dict], bodies: dict[str, str] | None = None) -> None:
    """Assign each must_cover item to the included page that fits best.

    Title, purpose, slug, and outline count double; the current page text counts once.
    """
    bodies = bodies or {}
    candidates = [p for p in pages if p["include"] and p["role"] != "overview"] or [p for p in pages if p["include"]]
    for item in brief.get("must_cover") or []:
        words = _words(item)
        best, best_score = None, -1
        for page in candidates:
            text = " ".join([page["title"], page["purpose"], _slug(page["path"]).replace("-", " "), _slug(page["path"]),
                             " ".join(page["outline"]), " ".join(page["retrieval_questions"])])
            score = 2 * len(words & _words(text)) + len(words & _words(bodies.get(page["path"], "")))
            if score > best_score:
                best, best_score = page, score
        if best is not None:
            best["covers"].append(item)


def add_links(pages: list[dict], ia_t: dict) -> None:
    included = sorted([p for p in pages if p["include"]], key=lambda p: (p["sequence"] is None, p["sequence"] or 0, p["path"]))
    landing = next((p for p in included if p["role"] == "overview"), None)
    tasks = [p for p in included if p["role"] != "overview"]
    for i, page in enumerate(tasks):
        if i + 1 < len(tasks):
            page["links_to"].append(tasks[i + 1]["path"])
        if landing:
            page["links_to"].append(landing["path"])
    if landing:
        landing["links_to"] = [p["path"] for p in tasks]
    for required in ia_t.get("required_links") or []:
        target = next((p["path"] for p in pages if _slug(p["path"]) == required), None)
        for page in tasks:
            if target and page["path"] != target and target not in page["links_to"]:
                page["links_to"].append(target)


# --- validate -----------------------------------------------------------------

def validate(plan: dict, brief: dict, root: Path, *, require_approved: bool = False, where: str = "") -> list[Finding]:
    findings: list[Finding] = []

    def add(level, message, page=""):
        findings.append(Finding(level, message, page or where, rule="IA"))

    for key in ("strategy", "ia", "review"):
        if key not in plan:
            add("error", f"plan is missing `{key}`")
    if any(f.level == "error" for f in findings):
        return findings
    if plan.get("id") != brief["id"]:
        add("error", f"plan id {plan.get('id')} does not match brief {brief['id']}")

    strategy = plan["strategy"]
    for field in ("purpose", "reader_goal", "scope_in", "scope_out", "success_measures"):
        if not strategy.get(field):
            add("error", f"strategy.{field} is empty")
    if not (strategy.get("maintenance") or {}).get("owner"):
        add("error", "strategy.maintenance.owner is empty")

    ia = plan["ia"]
    pages = ia.get("pages") or []
    included = [p for p in pages if p.get("include")]
    if not included:
        add("error", "no pages are included")
    profile = profiles.get(brief["profile"])
    template_name, template = template_for(brief["profile"])
    recommended = {c["slug"] for c in template["ia"].get("page_set") or [] if c.get("required")}

    seen_paths, seen_seq = set(), {}
    for page in pages:
        path = page.get("path", "")
        if path in seen_paths:
            add("error", "page listed twice", path)
        seen_paths.add(path)
        if not page.get("include"):
            if _slug(path) in recommended and "recommended" in str(page.get("source", "")):
                add("warning", f"the {template['label'].lower()} template recommends this page; include it or say why not in review.notes", path)
            continue
        if not re.fullmatch(r"docs/[a-z0-9/_.-]+\.md", path):
            add("error", "path must be lowercase under docs/ and end in .md", path)
        title = str(page.get("title", "")).strip()
        if not title:
            add("error", "title is empty", path)
        if page.get("role") in ("task",) and title and title.split()[0].lower() not in VERBS:
            add("warning", f"task title should start with a verb: “{title}”", path)
        capitalised = [w for w in re.findall(r"\b[A-Z][a-z]+\b", title)[1:] if w not in PROPER_NOUNS]
        if capitalised:
            add("info", f"use sentence case for the title (capitalised: {', '.join(capitalised)}): “{title}”", path)
        purpose = str(page.get("purpose", ""))
        if not purpose or purpose.startswith("TODO"):
            add("error", "purpose is missing", path)
        outline = page.get("outline") or []
        if len(outline) < 2 and page.get("role") != "explanation":
            add("error", "outline needs at least two sections", path)
        dita_type = page.get("dita_type") or dita.topic_type(brief["profile"], page.get("role"))
        if dita_type not in dita.config()["types"]:
            add("error", f"dita_type must be one of {', '.join(dita.config()['types'])}", path)
        else:
            shortdesc = str(page.get("shortdesc") or "").strip()
            limit = dita.config()["shortdesc"]["max_words"]
            if not shortdesc:
                add("warning", "add a `shortdesc`: the one-paragraph DITA short description under the title", path)
            elif len(shortdesc.split()) > limit:
                add("warning", f"`shortdesc` is {len(shortdesc.split())} words (max {limit})", path)
            if dita.config()["types"][dita_type].get("elements"):
                last_rank = -1
                for heading in outline:
                    match = dita.element_for(heading, dita_type)
                    if match is None:
                        add("warning", f"outline section “{heading}” doesn't map to a DITA {dita_type} element", path)
                        continue
                    rank = match[1]["rank"]
                    if rank < last_rank and not dita.config()["types"][dita_type].get("cycle"):
                        add("warning", f"outline section “{heading}” is out of DITA {dita_type} order", path)
                    last_rank = max(last_rank, rank)
        if page.get("role") == "task":
            for section in profile.get("sections") or []:
                if not section.get("required"):
                    continue
                pattern = re.compile(section["match"], re.IGNORECASE)
                if not any(pattern.search(h) for h in outline) and not section.get("or_link"):
                    add("warning", f"outline has no `{section['name']}` section, which the `{brief['profile']}` profile requires", path)
            if len(page.get("retrieval_questions") or []) < 2:
                add("info", "add a second retrieval question so readers and SmartTouch find this page", path)
        seq = page.get("sequence")
        if seq is not None:
            folder = str(Path(path).parent)
            if (folder, seq) in seen_seq:
                add("error", f"sequence {seq} is also used by {seen_seq[(folder, seq)]}", path)
            seen_seq[(folder, seq)] = path
            if _sequence(path) not in (None, seq):
                add("warning", f"sequence {seq} does not match the file name prefix", path)
        nav = page.get("nav") or {}
        if nav.get("status") == "excluded":
            add("warning", "this page is excluded from the site in mkdocs.yml; readers and SmartTouch will not see it", path)
        if len(nav.get("location") or []) + 1 > int(ia.get("max_nav_depth", 3)) + 1:
            add("warning", f"navigation is {len(nav['location']) + 1} levels deep (max {ia.get('max_nav_depth', 3)})", path)
        for target in page.get("links_to") or []:
            if target not in {p["path"] for p in included} and not (root / target).is_file():
                add("warning", f"links to a page that is neither included nor on disk: {target}", path)

    for required in ia.get("required_links") or []:
        target = next((p["path"] for p in included if _slug(p["path"]) == required), None)
        for page in included:
            if page.get("role") == "task" and target and page["path"] != target and target not in (page.get("links_to") or []):
                add("warning", f"should link to {target}", page["path"])

    covered = {c for p in included for c in p.get("covers") or []}
    for item in brief.get("must_cover") or []:
        if item not in covered:
            add("error", f"acceptance criterion is not assigned to an included page: “{item}”")

    for dup in ia.get("possible_duplicates") or []:
        add("warning", f"similar to existing page {dup['similar_to']} (“{dup['title']}”); link, merge, or explain in review.notes", dup["page"])

    review = plan["review"]
    if review.get("decision") not in DECISIONS:
        add("error", f"review.decision must be one of {', '.join(DECISIONS)}")
    if require_approved or review.get("decision") == "approved":
        if review.get("decision") != "approved":
            add("error", "the IA review is not approved; drafting cannot start")
        for role in REVIEW_ROLES:
            if not (review.get("reviewers") or {}).get(role) or str(review["reviewers"][role]).startswith("TODO"):
                add("error", f"review.reviewers.{role} must name the person who reviewed")
        open_items = [c["item"] for c in review.get("checklist") or [] if not c.get("done")]
        if open_items:
            add("error", f"{len(open_items)} review checklist item(s) not done, for example: “{open_items[0]}”")
    return findings


# --- review view --------------------------------------------------------------

def render_review(plan: dict, findings: list[Finding] | None = None) -> str:
    s, ia, review = plan["strategy"], plan["ia"], plan["review"]
    included = sorted([p for p in ia["pages"] if p.get("include")], key=lambda p: (p.get("sequence") is None, p.get("sequence") or 0, p["path"]))
    suggested = [p for p in ia["pages"] if not p.get("include")]
    out = [f"## Content strategy and IA review: {plan['id']} ({plan['output_type']})", "",
           f"Edit `plans/{plan['id']}.yaml` in this PR to correct anything below. CI re-checks the plan and "
           "updates this view on every push. Drafting starts only after the review decision is `approved`.", ""]
    out += ["### Content strategy", "",
            f"**Purpose:** {s['purpose']}  ",
            f"**Reader goal:** {s['reader_goal']}  ",
            f"**Audience:** {', '.join(s['audience'])}; " + " ".join(s.get("audience_assumptions") or []), "",
            "| | |", "|---|---|",
            "| Reader questions | " + "<br>".join(s.get("reader_questions") or []) + " |",
            "| In scope | " + "<br>".join(s.get("scope_in") or []) + " |",
            "| Out of scope | " + "<br>".join(s.get("scope_out") or []) + " |",
            f"| Content model | {s.get('content_model', '')} |",
            "| Voice and style | " + "<br>".join(s.get("voice_and_style") or []) + " |",
            "| Reuse | " + "<br>".join(s.get("reuse") or []) + " |",
            "| Success measures | " + "<br>".join(s.get("success_measures") or []) + " |",
            f"| Maintenance | Owner {s['maintenance'].get('owner')}, {s['maintenance'].get('review_cadence')} review; triggers: "
            + ", ".join(s["maintenance"].get("triggers") or []) + " |", ""]
    out += ["### Information architecture", "", f"Folder `{ia['folder']}`. Proposed navigation:", "", "```text"]
    groups: dict[str, list[dict]] = {}
    for page in included:
        groups.setdefault(" > ".join(page["nav"]["location"]) or "(top level)", []).append(page)
    for location, items in groups.items():
        out.append(location)
        for page in items:
            flag = {"in-nav": "", "new": "  [new page]", "not-in-nav": "  [not in nav yet]",
                    "excluded": "  [EXCLUDED from site]"}.get(page["nav"]["status"], "")
            out.append(f"  └─ {page['title']}  ({Path(page['path']).name}){flag}")
    out += ["```", ""]
    for page in included:
        out += [f"#### {page.get('sequence') or '-'} · {page['title']}  `{page['path']}`", "",
                f"*{page['role']}* · DITA **{page.get('dita_type', '?')}** — {page['purpose']}", "",
                f"Short description: {page.get('shortdesc') or '(missing)'}", "",
                "Outline: " + " → ".join(page.get("outline") or []), ""]
        if page.get("covers"):
            out += ["Covers: " + "; ".join(page["covers"]), ""]
        if page.get("retrieval_questions"):
            out += ["Retrieval questions: " + "; ".join(page["retrieval_questions"]), ""]
        if page.get("links_to"):
            out += ["Links to: " + ", ".join(f"`{Path(l).name}`" for l in page["links_to"]), ""]
    if suggested:
        out += ["### Suggested pages (set `include: true` to add)", ""]
        out += [f"- **{p['title']}** `{p['path']}`: {p['purpose']} _({p.get('source', '')})_" for p in suggested]
        out.append("")
    if findings:
        out += ["### Checks", ""] + [f.line() for f in findings] + [""]
    assigned = review.get("assigned") or {}
    out += ["### Human review", "",
            f"Decision: **{review.get('decision')}**. Sign-offs: "
            + ", ".join(f"{k.replace('_', ' ')} `{v or 'not signed'}`"
                        + (f" (assigned: {assigned[k]})" if assigned.get(k) and not v else "")
                        for k, v in (review.get("reviewers") or {}).items()), ""]
    out += [f"- [{'x' if c.get('done') else ' '}] ({c['area']}) {c['item']}" for c in review.get("checklist") or []]
    out += ["", "**How to review**", "",
            "1. Correct the strategy, page set, titles, outlines, order (`sequence`), `covers`, and links directly in the YAML.",
            "2. Turn suggested pages on with `include: true`, or explain in `review.notes` why they are not needed.",
            "3. Record each structural change in `review.changes` (one line each) so the drafter and future readers know why.",
            "4. Tick each checklist item (`done: true`), fill in `review.reviewers`, and set `review.decision: approved`.",
            "5. Merge this PR, then move the Jira issue to **Drafting**. The draft follows this approved structure.", ""]
    return "\n".join(out)


def nav_snippet(plan: dict) -> str:
    """YAML to paste into mkdocs.yml nav for the included pages (docflow never edits mkdocs.yml)."""
    included = sorted([p for p in plan["ia"]["pages"] if p.get("include")],
                      key=lambda p: (p["role"] != "overview", p.get("sequence") or 0, p["path"]))
    location = included[0]["nav"]["location"] if included else plan["ia"]["section"]
    location = location or plan["ia"]["section"]
    entries = [{("Overview" if p["role"] == "overview" else p["title"]): p["path"].removeprefix("docs/")} for p in included]
    tree: object = entries
    for title in reversed(location):
        tree = [{title: tree}]
    return yaml.safe_dump({"nav": tree}, sort_keys=False, allow_unicode=True)


# --- get started with drafting ------------------------------------------------

def sync_brief(plan: dict, brief: dict, root: Path) -> dict:
    """Make the brief's pages match the approved plan's included pages."""
    included = sorted([p for p in plan["ia"]["pages"] if p.get("include")],
                      key=lambda p: (p["role"] != "overview", p.get("sequence") or 0, p["path"]))
    brief["pages"] = [{"path": p["path"], "action": "update" if (root / p["path"]).is_file() else "create",
                       "role": "overview" if p["role"] == "overview" else "task",
                       "notes": f"{p['purpose']} Outline: {' → '.join(p['outline'])}"} for p in included]
    return brief


def fill_missing_links(plan: dict) -> None:
    """Give pages a reviewer switched on (and left without links) the standard links."""
    import copy

    _, template = template_for(plan["profile"])
    fresh = copy.deepcopy(plan["ia"]["pages"])
    for page in fresh:
        page["links_to"] = []
    add_links(fresh, template["ia"])
    by_path = {p["path"]: p["links_to"] for p in fresh}
    for page in plan["ia"]["pages"]:
        if page.get("include") and not page.get("links_to"):
            page["links_to"] = by_path.get(page["path"], [])


def scaffold(plan: dict, root: Path, today: str | None = None) -> list[str]:
    """Create skeleton files for included pages that do not exist yet. Returns created paths."""
    created = []
    for page in plan["ia"]["pages"]:
        path = root / page["path"]
        if not page.get("include") or path.exists():
            continue
        meta = {k: v for k, v in (page.get("metadata") or {}).items() if v not in (None, [], "")}
        meta = {"id": _slug(page["path"]), **meta}
        meta.update({"status": "draft", "last-reviewed": today or dt.date.today().isoformat(),
                     "ai-retrieval-questions": page.get("retrieval_questions") or []})
        if page.get("sequence") is not None:
            meta["sequence"] = page["sequence"]
        lines = ["---", yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip(), "---", "",
                 f"# {page['title']}", "", page.get("shortdesc") or f"<!-- docflow: {page['purpose']} -->", "",
                 f"<!-- docflow: DITA {page.get('dita_type', 'topic')} topic. Keep the H2 order below. -->", ""]
        for section in page.get("outline") or []:
            lines += [f"## {section}", ""]
            match = dita.element_for(section, page.get("dita_type") or "task") if page.get("dita_type") in ("task", "troubleshooting") else None
            if match and match[1]["element"] == "steps":
                lines += ["1. <!-- docflow: one action per step, starting with a verb. Indent code blocks 4 spaces. -->", ""]
            covers = [c for c in page.get("covers") or [] if _words(c) & _words(section)]
            if covers:
                lines += [f"<!-- docflow: cover here: {'; '.join(covers)} -->", ""]
        for target in page.get("links_to") or []:
            if target.endswith("index.md"):
                continue
            rel = Path(target).relative_to(Path(page["path"]).parent) if target.startswith(str(Path(page["path"]).parent)) else target
            lines += [f"<!-- docflow: link to {rel} -->"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        created.append(page["path"])
    return created


def write_map(plan: dict, root: Path) -> Path:
    path = root / "maps" / f"{plan['id']}.ditamap"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dita.ditamap(plan), encoding="utf-8")
    return path


def outline_for(plan: dict, page_path: str) -> dict | None:
    return next((p for p in plan["ia"]["pages"] if p["path"] == page_path and p.get("include")), None)
