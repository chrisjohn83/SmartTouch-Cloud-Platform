"""DITA-aligned Markdown: topic types, short descriptions, element order, steps, and maps.

Pages remain Markdown for MkDocs. These checks make each page behave like a DITA topic
(Lightweight DITA / MDITA conventions) so the content is structured, reusable, and could
be processed by DITA-OT later:

  title      the H1
  shortdesc  the first paragraph after the H1
  sections   each H2 maps to a DITA element in the order DITA requires for the topic type
  steps      a task's procedure is one ordered list, one action per step
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import yaml

from .common import PACKAGE_DIR, Finding, read_front_matter

RULE = "E-DITA"
FENCE_LINE = re.compile(r"^\s*(```|~~~)")
H1 = re.compile(r"^#\s+(.+?)\s*#*\s*$")
H2 = re.compile(r"^##\s+(.+?)\s*#*\s*$")
HEADING_ANY = re.compile(r"^(#{2,6})\s+(.+?)\s*#*\s*$")
ORDERED = re.compile(r"^(\d+)[.)]\s+(.*)$")
LEADING_PHRASE = re.compile(r"^(in|on|from|at|inside|within|using|with|after|before|when|if|for|to)\b[^,.]{0,80},\s*", re.I)


@lru_cache(maxsize=1)
def config() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "dita.yaml").read_text(encoding="utf-8"))


def topic_type(profile: str | None, role: str | None = None) -> str:
    cfg = config()
    if role and role in cfg["role_types"]:
        return cfg["role_types"][role]
    return cfg["profile_types"].get(profile or "", "concept")


def element_for(heading: str, dita_type: str) -> tuple[int, dict] | None:
    for index, element in enumerate(config()["types"][dita_type]["elements"]):
        if re.search(element["match"], heading.strip().lower()):
            return index, element
    return None


# --- parsing ------------------------------------------------------------------

def _mask_fences(lines: list[str]) -> list[bool]:
    """True for lines inside (or delimiting) fenced code blocks."""
    inside, mask = False, []
    for line in lines:
        if FENCE_LINE.match(line):
            mask.append(True)
            inside = not inside
            continue
        mask.append(inside)
    return mask


@dataclass
class Section:
    heading: str
    line: int                       # 1-based line of the H2 in the page
    lines: list[tuple[int, str, bool]] = field(default_factory=list)  # (line no, text, in_fence)


@dataclass
class Topic:
    title: str | None
    title_line: int
    shortdesc: str | None
    shortdesc_problem: str | None
    intro: list[tuple[int, str, bool]]
    sections: list[Section]
    step_headings: list[tuple[int, str]]


def parse(text: str) -> Topic:
    meta, body = read_front_matter(text)
    offset = text[: len(text) - len(body)].count("\n")
    lines = body.split("\n")
    fenced = _mask_fences(lines)
    title, title_line, start = None, 0, 0
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        m = H1.match(line)
        if m:
            title, title_line, start = m.group(1).strip(), offset + i + 1, i + 1
            break
    intro: list[tuple[int, str, bool]] = []
    sections: list[Section] = []
    step_headings: list[tuple[int, str]] = []
    current: Section | None = None
    for i in range(start, len(lines)):
        line, in_fence, number = lines[i], fenced[i], offset + i + 1
        if not in_fence:
            h = HEADING_ANY.match(line)
            if h and re.match(r"^(step\s*\d+\b|\d+[.)]\s)", h.group(2).strip(), re.I):
                step_headings.append((number, h.group(2).strip()))
            m2 = H2.match(line)
            if m2:
                current = Section(m2.group(1).strip(), number)
                sections.append(current)
                continue
        (current.lines if current else intro).append((number, line, in_fence))

    shortdesc, problem = None, None
    blocks: list[str] = []
    for _, line, in_fence in intro:
        stripped = line.strip()
        if not blocks and (not stripped or (stripped.startswith("<!--") and stripped.endswith("-->"))):
            continue
        if in_fence or not stripped:
            break
        blocks.append(stripped)
    if not blocks:
        problem = "no short description: add one paragraph directly under the title"
    elif re.match(r"^([-*+]\s|\d+[.)]\s|!!!|\?\?\?|>|\||<|#)", blocks[0]):
        problem = "the text under the title is not a paragraph; start with a one-paragraph short description"
    else:
        shortdesc = " ".join(blocks)
    return Topic(title, title_line, shortdesc, problem, intro, sections, step_headings)


@dataclass
class Step:
    line: int
    text: str


def parse_steps(rows: list[tuple[int, str, bool]]) -> tuple[list[Step], int, list[int]]:
    """Top-level ordered-list items in a section, the number of separate lists, and the
    line numbers of unindented code fences that break the list."""
    steps: list[Step] = []
    lists, in_list, breakers = 0, False, []
    for number, line, in_fence in rows:
        if not line.strip():
            continue
        if FENCE_LINE.match(line) and not line.startswith((" ", "\t")) and in_list:
            breakers.append(number)
        if in_fence:
            if not line.startswith((" ", "\t")):
                in_list = False
            continue
        m = ORDERED.match(line)
        if m:
            if not in_list:
                lists += 1
                in_list = True
            steps.append(Step(number, m.group(2).strip()))
        elif not line.startswith((" ", "\t")):
            in_list = False
    return steps, lists, sorted(set(breakers))


def _first_sentence(text: str) -> str:
    text = re.sub(r"[*_`]", "", text)
    return re.split(r"(?<=[.!?:])\s", text, maxsplit=1)[0]


def step_problems(step: Step) -> list[str]:
    verbs = set(config()["imperative_verbs"])
    sentence = _first_sentence(step.text)
    core = LEADING_PHRASE.sub("", sentence).strip()
    words = re.findall(r"[A-Za-z']+", core.lower())
    problems = []
    if not words or words[0] not in verbs:
        problems.append(f"step should start with a command verb: “{sentence[:70]}”")
    for m in re.finditer(r"\b(?:and|then)\s+(?:then\s+)?([a-z]+)\b", core.lower()):
        if m.group(1) in verbs:
            problems.append(f"step has more than one action (“…{m.group(0)}…”); split it into two steps")
            break
    return problems


# --- checks -------------------------------------------------------------------

def check(path: str, text: str, dita_type: str) -> tuple[list[Finding], float]:
    cfg = config()
    spec = cfg["types"][dita_type]
    topic = parse(text)
    findings: list[Finding] = []
    checks = passed = 0

    def ok(condition: bool, message: str, line: int | None = None, level: str = "warning") -> None:
        nonlocal checks, passed
        checks += 1
        if condition:
            passed += 1
        else:
            findings.append(Finding(level, f"[{dita_type}] {message}", f"{path}:{line}" if line else path, rule=RULE))

    ok(topic.title is not None, "no H1 title")
    if cfg["shortdesc"]["required"]:
        ok(topic.shortdesc is not None, topic.shortdesc_problem or "", topic.title_line or None)
        if topic.shortdesc:
            words = len(topic.shortdesc.split())
            ok(words <= cfg["shortdesc"]["max_words"],
               f"short description is {words} words (max {cfg['shortdesc']['max_words']}); keep it to one or two sentences",
               topic.title_line or None)

    elements = spec.get("elements") or []
    if elements:
        top_rank = max(e["rank"] for e in elements)
        order = " → ".join(dict.fromkeys(
            " / ".join(e["label"] for e in elements if e["rank"] == r) for r in sorted({e["rank"] for e in elements})))
        last_rank, used = -1, set()
        step_lines = {line for line, _ in topic.step_headings}
        for section in topic.sections:
            if section.line in step_lines:
                continue  # reported once below as "steps are written as headings"
            match = element_for(section.heading, dita_type)
            if match is None:
                names = ", ".join(e["label"] for e in elements)
                advice = next((h["advice"] for h in cfg.get("unmapped_hints") or []
                               if re.search(h["match"], section.heading.lower())),
                              "rename it to one of these, fold it into the steps, or make it a separate topic")
                ok(False, f"section “{section.heading}” doesn't map to a {dita_type} element ({names}): {advice}", section.line)
                continue
            _, element = match
            rank = element["rank"]
            cycle_restart = spec.get("cycle") and last_rank == top_rank and rank == 0
            ok(rank >= last_rank or bool(cycle_restart),
               f"section “{section.heading}” ({element['element']}) is out of DITA order; expected: {order}", section.line)
            if element["element"] in used and not element.get("repeat"):
                ok(False, f"more than one {element['element']} section; merge them", section.line)
            used.add(element["element"])
            last_rank = 0 if cycle_restart else max(last_rank, rank)

    if dita_type == "task":
        ok(not topic.step_headings,
           "steps are written as headings; put the procedure in one ordered list under a Steps section",
           topic.step_headings[0][0] if topic.step_headings else None)
        steps_sections = [s for s in topic.sections if (element_for(s.heading, "task") or (0, {}))[1].get("element") == "steps"]
        rows = [row for s in steps_sections for row in s.lines] or topic.intro
        steps, lists, breakers = parse_steps(rows)
        ok(bool(steps) or bool(topic.step_headings), "no procedure: add numbered steps under a Steps section")
        if steps:
            ok(lists <= 1 or not spec["steps"]["single_list"],
               f"the procedure is split into {lists} lists; use one ordered list", steps[0].line)
            ok(not breakers, "a code block isn't indented under its step, so the numbered list restarts; "
               "indent code blocks by 4 spaces inside the step", breakers[0] if breakers else None)
            ok(len(steps) <= spec["steps"]["max_steps"],
               f"{len(steps)} steps (max {spec['steps']['max_steps']}); split the task", steps[0].line)
            for step in steps:
                problems = step_problems(step)
                ok(not problems, "; ".join(problems), step.line)
    elif spec.get("forbid_steps"):
        steps, _, _ = parse_steps([row for s in topic.sections for row in s.lines] + topic.intro)
        verbs = set(config()["imperative_verbs"])
        imperative = [s for s in steps if (re.findall(r"[a-z']+", LEADING_PHRASE.sub("", _first_sentence(s.text)).lower()) or [""])[0] in verbs]
        ok(len(imperative) < 3, f"contains a procedure ({len(imperative)} imperative steps); move it to a task topic and link to it",
           imperative[0].line if imperative else None)

    return findings, (passed / checks if checks else 1.0)


# --- maps ---------------------------------------------------------------------

def ditamap(plan: dict, map_dir: str = "maps") -> str:
    """A DITA map for the plan's included pages; Markdown topics are referenced as format="mdita"."""
    pages = sorted([p for p in plan["ia"]["pages"] if p.get("include")],
                   key=lambda p: (p["role"] != "overview", p.get("sequence") or 0, p["path"]))
    landing = next((p for p in pages if p["role"] == "overview"), None)
    children = [p for p in pages if p is not landing]

    def href(page: dict) -> str:
        return os.path.relpath(page["path"], map_dir).replace("\\", "/")

    def key(page: dict) -> str:
        return re.sub(r"^\d+-", "", Path(page["path"]).stem) if Path(page["path"]).stem != "index" else Path(page["path"]).parent.name

    def topicref(page: dict, indent: str, inner: str = "") -> str:
        attrs = (f"href={quoteattr(href(page))} format=\"mdita\" keys={quoteattr(key(page))} "
                 f"type={quoteattr(page.get('dita_type') or 'topic')} navtitle={quoteattr(page['title'])}")
        if not inner:
            return f"{indent}<topicref {attrs}/>"
        return f"{indent}<topicref {attrs}>\n{inner}\n{indent}</topicref>"

    title = (landing or {}).get("title") or (children[0]["title"] if children else plan["id"])
    body = "\n".join(topicref(p, "    ") for p in children)
    refs = topicref(landing, "  ", body) if landing else "\n".join(topicref(p, "  ") for p in children)
    related = []
    hierarchy = {p["path"] for p in pages}
    next_in_order = {a["path"]: b["path"] for a, b in zip(children, children[1:])}
    for page in children:
        for target in page.get("links_to") or []:
            # Sequence and parent links are already expressed by the map's order and nesting.
            if target in hierarchy and target != (landing or {}).get("path") and target != next_in_order.get(page["path"]):
                related.append((page, next(p for p in pages if p["path"] == target)))
    seen, rows = set(), []
    for a, b in related:
        pair = tuple(sorted((a["path"], b["path"])))
        if pair in seen:
            continue
        seen.add(pair)
        rows.append(f"    <relrow>\n      <relcell>{topicref(a, '').strip()}</relcell>\n"
                    f"      <relcell>{topicref(b, '').strip()}</relcell>\n    </relrow>")
    reltable = f"\n  <reltable>\n{chr(10).join(rows)}\n  </reltable>" if rows else ""
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
            "<!DOCTYPE map PUBLIC \"-//OASIS//DTD DITA Map//EN\" \"map.dtd\">\n"
            f"<!-- Generated by docflow from plans/{plan['id']}.yaml. Edit the plan, not this file. -->\n"
            f"<map id={quoteattr(plan['id'].lower())} xml:lang=\"en-US\">\n"
            f"  <title>{escape(plan['id'])}: {escape(title)}</title>\n"
            f"{refs}{reltable}\n</map>\n")
