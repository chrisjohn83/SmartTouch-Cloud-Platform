"""Style-guide checks (eval E-STYLE): Microsoft Writing Style Guide for guides, Google developer
documentation style guide for API documentation. Configuration: styleguides.yaml.

Each finding names the guide's own rule id (MS-… or GG-…), the offending text, the preferred
wording when there is one, and a link to the guide page, so reviewers can calibrate each rule
in calibration.csv like any other eval.

Only prose is checked: front matter, fenced code, inline code, URLs, HTML comments (including
reuse conditions), and reuse keys are masked first. The code-related Google rules
(placeholders) look inside code instead.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

from .common import PACKAGE_DIR, Finding

MAX_PER_RULE = 5  # findings listed per rule per page; the score counts all of them

FENCE_OPEN = re.compile(r"^\s*(```+|~~~+)")
INLINE_CODE = re.compile(r"(`+)(.+?)\1")
KEYS = re.compile(r"\{\{.*?\}\}")
COMMENT = re.compile(r"<!--.*?-->")
MD_LINK = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]*)(?:\s+\"[^\"]*\")?\)")
BARE_URL = re.compile(r"https?://\S+")
BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
ATTR_LIST = re.compile(r"\{[#.:][^}]*\}\s*$")
WORD = re.compile(r"[A-Za-z][\w'’.-]*")

EXCLAMATION = re.compile(r"(?<=[A-Za-z0-9)\]])!(?=\s|$|[\"”')])")
EM_DASH = re.compile(r"\S(\s+—\s+|\s+--\s+)\S")
UNITS = re.compile(r"\b\d+(?:\.\d+)?(KB|MB|GB|TB|PB|KiB|MiB|GiB|TiB|kHz|MHz|GHz|Kbps|Mbps|Gbps|ms)\b")
LINK_TEXT_BAD = {"here", "click here", "this link", "link", "this page", "this", "more", "read more", "learn more", "go here"}
UI_ELEMENT = re.compile(r"\bthe\s+((?:[A-Z][\w&+-]*)(?:\s+(?:[A-Z][\w&+-]*|to|and|or|of|the|a)){0,4})\s+"
                        r"(button|tab|menu|dialog box|dialog|checkbox|check box|field|pane|window|link|option|icon|toggle|box)\b")
HTTP_CALL = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+/\S*")
API_PATH = re.compile(r"(?<![\w(\[/.:-])/(?:v\d+|api)(?:/[\w{}.-]+)+/?")
CAMEL = re.compile(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b")
SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
FILENAME = re.compile(r"(?<![\w/.-])[\w-]+\.(?:json|yaml|yml|py|md|txt|toml|ini|env|sh|ps1|xml|csv|log)\b")
CALL = re.compile(r"\b[A-Za-z_]\w*\(\)")
PLACEHOLDER = re.compile(r"<((?:your[-_]?)?[a-z][a-z0-9]*(?:[-_][a-z0-9]+)+|your[-_]?[a-z0-9]+)>|\{(your[-_]?[A-Za-z0-9_-]+)\}")
PASSIVE = re.compile(r"\b(is|are|was|were|be|been|being)\s+(?:not\s+)?([a-z]+(?:ed|en))\b", re.IGNORECASE)
STATIVE = {"required", "supported", "enabled", "disabled", "installed", "located", "connected", "expected", "needed",
           "based", "used", "allowed", "logged", "signed", "authenticated", "authorized", "configured", "deprecated",
           "interested", "involved", "listed", "named", "open", "often", "seen", "been", "even", "given", "written", "hidden"}


@lru_cache(maxsize=1)
def config() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "styleguides.yaml").read_text(encoding="utf-8"))


def guides() -> dict:
    return config()["guides"]


def guide_for(profile: str | None = None, path: str | None = None, front_matter: dict | None = None) -> str:
    """Front matter `style-guide:` wins, then the brief's profile, then the page's folder."""
    cfg = config()
    override = str((front_matter or {}).get("style-guide") or "").lower()
    if override in cfg["guides"]:
        return override
    for name, guide in cfg["guides"].items():
        if profile and profile in guide["profiles"]:
            return name
    if path:  # pages outside a brief: the style guide of the page's track (tracks.yaml paths)
        from . import tracks

        return tracks.tracks()[tracks.track_for(None, path, front_matter)]["style_guide"]
    return cfg["default"]


def rules_for(guide: str) -> list[dict]:
    """The rules that run for one guide, each with its guide-specific id, message, and link."""
    out = []
    for rule in config()["rules"]:
        entry = rule.get(guide)
        if not entry:
            continue
        patterns = rule.get(f"{guide}_patterns") or rule.get("patterns") or []
        out.append({**entry, "kind": rule["kind"], "level": rule.get("level", "warning"), "patterns": patterns,
                    "replace": rule.get(f"{guide}_replace") or rule.get("replace") or {}})
    return out


@lru_cache(maxsize=None)
def _word_regex(patterns: tuple[str, ...]) -> re.Pattern:
    alts = sorted(patterns, key=len, reverse=True)
    parts = [p.replace(" ", r"\s+") if any(ch in p for ch in "\\.") else re.escape(p).replace(r"\ ", r"\s+") for p in alts]
    return re.compile(r"(?<![\w-])(" + "|".join(parts) + r")(?![\w-])", re.IGNORECASE)


def _mask(text: str, pattern: re.Pattern, keep_group: int | None = None) -> str:
    def blank(m: re.Match) -> str:
        if keep_group is None:
            return " " * len(m.group(0))
        inner = m.group(keep_group) or ""
        start = m.start(keep_group) - m.start(0)
        return " " * start + inner + " " * (len(m.group(0)) - start - len(inner))
    return pattern.sub(blank, text)


def _proper(word: str, proper: set[str]) -> bool:
    bare = word.strip(".,:;!?()[]'’\"")
    return (bare in proper or bare.isupper() or any(c.isdigit() for c in bare)
            or any(c.isupper() for c in bare[1:]) or "." in bare.strip("."))


def heading_case_problem(text: str) -> str | None:
    """Return the title-cased words if a heading isn't in sentence case."""
    proper = set(config().get("proper_nouns") or [])
    words = WORD.findall(text)
    capitalized = []
    after_colon = False
    for i, word in enumerate(words):
        if i == 0 or after_colon:
            after_colon = word.endswith(":")
            continue
        after_colon = word.endswith(":")
        if _proper(word, proper):
            continue
        if word[0].isupper():
            capitalized.append(word.strip(".,:;!?"))
    return ", ".join(capitalized) if len(capitalized) >= 2 else None


def _prose_lines(text: str):
    """Yield (line_number, kind, masked_prose, raw) for each line: kind is prose, heading, or code."""
    lines = text.splitlines()
    i = 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() in ("---", "..."):
                i = j + 1
                break
    fence = None
    in_comment = False
    for n in range(i, len(lines)):
        raw = lines[n]
        if fence:
            if raw.strip().startswith(fence):
                fence = None
            else:
                yield n + 1, "code", "", raw
            continue
        m = FENCE_OPEN.match(raw)
        if m:
            fence = m.group(1)[:3]
            continue
        line = raw
        if in_comment:
            if "-->" in line:
                line = " " * (line.index("-->") + 3) + line[line.index("-->") + 3:]
                in_comment = False
            else:
                continue
        line = _mask(line, COMMENT)
        if "<!--" in line:
            line = line[: line.index("<!--")]
            in_comment = True
        code_spans = [m.group(2) for m in INLINE_CODE.finditer(line)]
        for span in code_spans:
            yield n + 1, "code", "", span
        masked = _mask(line, INLINE_CODE)
        masked = _mask(masked, KEYS)
        masked = _mask(masked, MD_LINK, keep_group=2)
        masked = _mask(masked, BARE_URL)
        masked = _mask(masked, HTML_TAG)
        if re.match(r"^\s*(!!!|\?\?\?)", masked):  # admonition marker line: check only its title
            masked = re.sub(r"^\s*(!!!|\?\?\?\+?)\s+\S+", lambda m: " " * len(m.group(0)), masked)
        heading = HEADING.match(masked)
        if heading:
            yield n + 1, "heading", ATTR_LIST.sub("", heading.group(2)), raw
        else:
            yield n + 1, "prose", masked, raw


def check_text(text: str, guide: str, *, path: str = "", only_lines: set[int] | None = None) -> tuple[list[Finding], int]:
    """Findings for one page, and the number of prose lines checked."""
    rules = rules_for(guide)
    findings: list[Finding] = []
    counted = 0
    for number, kind, prose, raw in _prose_lines(text):
        if only_lines is not None and number not in only_lines:
            continue
        where = f"{path}:{number}" if path else f"line {number}"
        if kind == "code":
            for rule in rules:
                if rule["kind"] == "placeholders":
                    for m in PLACEHOLDER.finditer(raw):
                        name = (m.group(1) or m.group(2)).upper().replace("-", "_")
                        findings.append(_finding(rule, f"“{m.group(0)}” → “{name}”", where))
            continue
        if not prose.strip():
            continue
        counted += 1
        for rule in rules:
            for message in _apply(rule, kind, prose, raw):
                findings.append(_finding(rule, message, where))
    return findings, counted


def _finding(rule: dict, detail: str, where: str) -> Finding:
    return Finding(rule["level"], f"{rule['message']}: {detail} ({rule['link']})", where, rule=rule["id"])


def _apply(rule: dict, kind: str, prose: str, raw: str) -> list[str]:
    k = rule["kind"]
    if k == "heading_case":
        if kind == "heading":
            words = heading_case_problem(prose)
            if words:
                return [f"“{prose.strip()}” capitalizes {words}"]
        return []
    if k == "words":
        out = []
        for m in _word_regex(tuple(rule["patterns"])).finditer(prose):
            found = m.group(1)
            if found.isupper() and len(found) > 1:  # acronyms such as US
                continue
            key = re.sub(r"\s+", " ", found.lower())
            better = rule["replace"].get(key)
            out.append(f"“{found}”" + (f" → “{better}”" if better else ""))
        return out
    if kind == "heading" and k not in ("exclamation", "units", "link_text", "code_in_text"):
        return []
    if k == "exclamation":
        return ["“!”"] * len(EXCLAMATION.findall(prose))
    if k == "em_dash":
        return [f"“{m.group(1)}” → “{m.group(1).strip()}”" for m in EM_DASH.finditer(prose)]
    if k == "units":
        return [f"“{m.group(0)}” → “{m.group(0)[: -len(m.group(1))]} {m.group(1)}”" for m in UNITS.finditer(prose)]
    if k == "link_text":
        return [f"“[{m.group(2)}]”" for m in MD_LINK.finditer(raw)
                if not m.group(1) and m.group(2).strip().lower().strip(".") in LINK_TEXT_BAD]
    if k == "ui_bold":
        plain = _mask(raw, INLINE_CODE)
        plain = BOLD.sub(lambda m: "X" * len(m.group(0)), plain)
        plain = _mask(plain, MD_LINK, keep_group=2)
        return [f"“{m.group(1)}” → “**{m.group(1)}** {m.group(2)}”" for m in UI_ELEMENT.finditer(plain)
                if not m.group(1).isupper()]
    if k == "code_in_text":
        hits: list[str] = []
        spans: list[tuple[int, int]] = []
        for pattern in (HTTP_CALL, API_PATH, CAMEL, SNAKE, FILENAME, CALL):
            for m in pattern.finditer(prose):
                if any(s <= m.start() < e for s, e in spans):
                    continue
                spans.append((m.start(), m.end()))
                hits.append(f"`{m.group(0)}`")
        return hits
    if k == "passive":
        return [f"“{m.group(0)}”" for m in PASSIVE.finditer(prose) if m.group(2).lower() not in STATIVE]
    return []


def cap(findings: list[Finding]) -> list[Finding]:
    """Keep at most MAX_PER_RULE findings per rule and page, with a count of the rest."""
    seen: dict[tuple[str, str], int] = {}
    out = []
    for f in findings:
        key = (f.rule, f.where.split(":")[0])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= MAX_PER_RULE:
            out.append(f)
    for (rule, page), count in seen.items():
        if count > MAX_PER_RULE:
            level = next(f.level for f in findings if f.rule == rule)
            out.append(Finding(level, f"{count - MAX_PER_RULE} more {rule} finding(s)", page, rule=rule))
    return out


def score(findings: list[Finding], lines: int) -> float | None:
    if lines == 0:
        return None
    warnings = sum(1 for f in findings if f.level == "warning")
    return max(0.0, 1 - 2 * warnings / max(lines, 1))


def check_files(root: Path, paths: list[str], *, profile: str | None = None) -> dict[str, dict]:
    """Whole-page report per file: guide, findings, and score (used by `docflow style`)."""
    from .common import read_front_matter

    report = {}
    for rel in paths:
        text = (root / rel).read_text(encoding="utf-8")
        front, _ = read_front_matter(text)
        guide = guide_for(profile, rel, front)
        found, lines = check_text(text, guide, path=rel)
        report[rel] = {"guide": guide, "findings": found, "score": score(found, lines), "lines": lines}
    return report


def drafting_guidance(guide: str) -> str:
    """Short style instructions for the drafting prompt."""
    g = guides()[guide]
    lines = [f"Follow the {g['name']} ({g['url']}). {g['voice']}"]
    for rule in rules_for(guide):
        if rule["level"] == "warning":
            lines.append(f"- {rule['message']}.")
    return "\n".join(lines)
