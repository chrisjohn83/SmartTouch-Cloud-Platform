"""Export DITA-aligned Markdown pages as DITA 1.3 XML for DITA-OT.

Each page becomes a real <task>, <concept>, <reference>, or <troubleshooting> topic, and
reuse stays native DITA so DITA-OT does the work:

  {{ key.name }}            -> <ph keyref="key.name"/> plus <keydef> in keys.ditamap
  --8<-- "file.md[:sec]"    -> <div conref="reuse/library.dita#reuse/file--sec"/>
  <!-- if platform=x -->    -> platform/audience/product/otherprops attributes
  channel exclude list      -> <channel>.ditaval, passed to DITA-OT with --filter

Only the Markdown that docflow's DITA rules allow is mapped precisely; anything else is
kept readable (tool sections become steps-informal, raw HTML becomes a link to the web
page) and is listed in the export report.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from . import dita, reuse
from .common import page_url, read_front_matter

# Condition attributes -> DITA attributes. `environment` has no DITA attribute of its own,
# so it goes in otherprops, which DITAVAL filters the same way.
DITA_ATTR = {"platform": "platform", "audience": "audience", "product": "product", "environment": "otherprops"}
NOTE_TYPES = {"note": "note", "info": "note", "tip": "tip", "hint": "tip", "success": "tip", "important": "important",
              "warning": "warning", "caution": "caution", "danger": "danger", "attention": "attention", "bug": "trouble",
              "example": "other", "abstract": "note", "question": "other", "failure": "danger"}
LIST_ITEM = re.compile(r"^(?P<indent>[ ]{0,3})(?P<marker>[-*+]|\d+[.)])\s+(?P<text>.*)$")
FENCE = re.compile(r"^(?P<indent>\s*)(?P<fence>```+|~~~+)\s*(?P<lang>[\w+#.-]*)")
HEADING = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.+?)\s*#*\s*$")
ADMONITION = re.compile(r'^(?:!!!|\?\?\?\+?)\s+(?P<type>[\w-]+)(?:\s+"(?P<title>[^"]*)")?\s*$')
TAB = re.compile(r'^===\+?\s+"(?P<label>[^"]+)"\s*$')
COND_LINE = re.compile(r"^\s*<!--\s*if\s+(?P<expr>[^>]*?)\s*-->\s*$")
ENDIF_LINE = re.compile(r"^\s*<!--\s*endif\s*-->\s*$")


@dataclass
class Block:
    kind: str
    text: str = ""
    lang: str = ""
    ordered: bool = False
    items: list[list["Block"]] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    props: dict = field(default_factory=dict)
    level: int = 0
    title: str = ""


# --- block parser -------------------------------------------------------------

def _dedent(lines: list[str], width: int | None = None) -> list[str]:
    """Remove `width` leading spaces (default: the smallest indent among indented lines)."""
    if width is None:
        widths = [len(l) - len(l.lstrip(" ")) for l in lines if l.strip() and l.startswith(" ")]
        width = min(widths) if widths else 0
    return [l[width:] if l[:width].strip() == "" else l.lstrip(" ") for l in lines]


def parse_blocks(text: str) -> list[Block]:
    lines = text.replace("\t", "    ").split("\n")
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        m = FENCE.match(line)
        if m and not m.group("indent"):
            fence, body = m.group("fence"), []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                body.append(lines[i])
                i += 1
            blocks.append(Block("code", "\n".join(body), lang=m.group("lang")))
            i += 1
            continue
        cond = COND_LINE.match(line)
        if cond:
            depth, inner = 1, []
            i += 1
            while i < len(lines):
                if COND_LINE.match(lines[i]):
                    depth += 1
                elif ENDIF_LINE.match(lines[i]):
                    depth -= 1
                    if depth == 0:
                        break
                inner.append(lines[i])
                i += 1
            blocks.append(Block("cond", props=reuse.parse_condition(cond.group("expr")), children=parse_blocks("\n".join(inner))))
            i += 1
            continue
        if stripped.startswith("<!--"):
            while i < len(lines) and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        snippet = reuse.SNIPPET_LINE.match(line)
        if snippet:
            blocks.append(Block("snippet", text=snippet.group("file"), title=snippet.group("section") or ""))
            i += 1
            continue
        h = HEADING.match(line)
        if h:
            blocks.append(Block("heading", h.group("text"), level=len(h.group("hashes"))))
            i += 1
            continue
        container = ADMONITION.match(stripped) or TAB.match(stripped)
        if container:
            body = []
            i += 1
            while i < len(lines) and (not lines[i].strip() or lines[i].startswith("    ")):
                body.append(lines[i])
                i += 1
            kind = "tab" if TAB.match(stripped) else "admonition"
            blocks.append(Block(kind, lang=(container.groupdict().get("type") or ""),
                                title=container.groupdict().get("title") or container.groupdict().get("label") or "",
                                children=parse_blocks("\n".join(_dedent(body, 4)))))
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\s*\|?\s*:?-{2,}", lines[i]):
                    cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    rows.append(cells)
                i += 1
            blocks.append(Block("table", rows=rows))
            continue
        if stripped.startswith(">"):
            body = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                body.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            blocks.append(Block("quote", children=parse_blocks("\n".join(body))))
            continue
        item = LIST_ITEM.match(line)
        if item:
            ordered = item.group("marker")[0].isdigit()
            lst = Block("list", ordered=ordered)
            while i < len(lines):
                if not lines[i].strip():  # blank lines between items keep the list going
                    j = i
                    while j < len(lines) and not lines[j].strip():
                        j += 1
                    nxt = LIST_ITEM.match(lines[j]) if j < len(lines) else None
                    if nxt and nxt.group("marker")[0].isdigit() == ordered and not lines[j].startswith(" "):
                        i = j
                    else:
                        break
                item = LIST_ITEM.match(lines[i])
                if not item or item.group("marker")[0].isdigit() != ordered:
                    break
                content = [item.group("text")]
                width = len(item.group("indent")) + len(item.group("marker")) + 1
                i += 1
                while i < len(lines):
                    nxt = lines[i]
                    if nxt.strip() and not nxt.startswith(" ") and not LIST_ITEM.match(nxt):
                        if content and content[-1].strip():
                            content.append(nxt)  # lazy paragraph continuation
                            i += 1
                            continue
                        break
                    if nxt.strip() and LIST_ITEM.match(nxt) and not nxt.startswith(" "):
                        break
                    if not nxt.strip():
                        j = i + 1
                        while j < len(lines) and not lines[j].strip():
                            j += 1
                        if j >= len(lines) or not lines[j].startswith(" "):
                            break
                    content.append(nxt)
                    i += 1
                body = [content[0]] + _dedent(content[1:])
                lst.items.append(parse_blocks("\n".join(body)))
            blocks.append(lst)
            continue
        if stripped.startswith("<") and not stripped.startswith("<!--"):
            body = []
            while i < len(lines) and lines[i].strip():
                body.append(lines[i])
                i += 1
            blocks.append(Block("html", "\n".join(body)))
            continue
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            i += 1
            continue
        para = []
        while i < len(lines) and lines[i].strip() and not (
            HEADING.match(lines[i]) or FENCE.match(lines[i]) or LIST_ITEM.match(lines[i]) or COND_LINE.match(lines[i])
            or ADMONITION.match(lines[i].strip()) or TAB.match(lines[i].strip()) or lines[i].strip().startswith(("|", ">"))
            or reuse.SNIPPET_LINE.match(lines[i])):
            para.append(lines[i].strip())
            i += 1
        if para:
            blocks.append(Block("para", " ".join(para)))
        else:
            i += 1
    return blocks


# --- context ------------------------------------------------------------------

@dataclass
class Context:
    root: Path
    page: str                          # docs/... path of the page being converted
    exported: dict[str, str]           # docs/x.md -> topics/x.dita (relative to out dir)
    site_url: str
    keys: dict[str, str]
    report: list[str] = field(default_factory=list)
    snippets: dict[str, str] = field(default_factory=dict)  # snippet id -> docs/_reuse/... ref

    def topic_path(self) -> str:
        return self.exported[self.page]


def _attrs(props: dict) -> str:
    out = []
    for attr, values in props.items():
        out.append(f"{DITA_ATTR.get(attr, 'otherprops')}={quoteattr(' '.join(values))}")
    return (" " + " ".join(out)) if out else ""


# --- inline -------------------------------------------------------------------

def _resolve_link(target: str, ctx: Context) -> tuple[str, str]:
    """(href, extra attributes) for a Markdown link target."""
    if re.match(r"^[a-z]+:", target) or target.startswith("//"):
        return target, ' scope="external" format="html"'
    if target.startswith("#"):
        return "", ""
    path, _, _frag = target.partition("#")
    if path.startswith("/"):
        doc = "docs" + path
    else:
        doc = os.path.normpath(os.path.join(os.path.dirname(ctx.page), path)).replace("\\", "/")
    if doc in ctx.exported:
        rel = os.path.relpath(ctx.exported[doc], os.path.dirname(ctx.topic_path())).replace("\\", "/")
        return rel, ""
    if doc.endswith(".md"):
        return page_url(ctx.site_url, doc), ' scope="external" format="html"'
    return target, ' scope="external"'


def inline(text: str, ctx: Context, *, keyref: bool = True) -> str:
    codes: list[str] = []

    def keep(xml: str) -> str:
        codes.append(xml)
        return f"\u0000{len(codes) - 1}\u0000"

    def key_xml(name: str) -> str:
        if name in ctx.keys and keyref:
            return f'<ph keyref="{name}"/>'
        return escape(ctx.keys.get(name, "{{ " + name + " }}"))

    # inline conditions -> <ph> with profiling attributes
    def cond_sub(m):
        return keep(f"<ph{_attrs(reuse.parse_condition(m.group(1)))}>") + m.group(2) + keep("</ph>")

    text = re.sub(r"<!--\s*if\s+([^>]*?)\s*-->(.*?)<!--\s*endif\s*-->", cond_sub, text)
    text = re.sub(r"<!--.*?-->", "", text)

    def code_sub(m):
        body = m.group(1)
        parts = re.split(reuse.KEY_REF, body)
        xml = "".join(key_xml(p) if i % 2 else escape(p) for i, p in enumerate(parts))
        return keep(f"<codeph>{xml}</codeph>")

    text = re.sub(r"`([^`]+)`", code_sub, text)
    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)[^)]*\)", lambda m: keep(f'<image href={quoteattr(m.group(2))}><alt>{escape(m.group(1))}</alt></image>'), text)

    def link_sub(m):
        label, target = m.group(1), m.group(2)
        target = reuse.apply_keys(target, ctx.keys, strict=False)
        href, extra = _resolve_link(target, ctx)
        inner = inline(label, ctx, keyref=keyref)
        if not href:
            return keep(inner)
        return keep(f"<xref href={quoteattr(href)}{extra}>{inner}</xref>")

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", link_sub, text)
    text = reuse.KEY_REF.sub(lambda m: keep(key_xml(m.group(1))), text)
    text = re.sub(r"<(https?://[^>\s]+)>", lambda m: keep(f'<xref href={quoteattr(m.group(1))} scope="external" format="html"/>'), text)
    text = re.sub(r"<br\s*/?>", " ", text)
    text = escape(text)
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"<b>{m.group(1) or m.group(2)}</b>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])|(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])",
                  lambda m: f"<i>{m.group(1) or m.group(2)}</i>", text)
    return re.sub("\u0000(\\d+)\u0000", lambda m: codes[int(m.group(1))], text)


# --- blocks -------------------------------------------------------------------

def _snippet_id(name: str, section: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]", "-", Path(name).stem)
    return f"{base}--{section}" if section else base


def code_xml(block: Block, ctx: Context) -> str:
    parts = re.split(reuse.KEY_REF, block.text)
    body = "".join(f'<ph keyref="{p}"/>' if (i % 2 and p in ctx.keys) else escape(p if not i % 2 else "{{ " + p + " }}")
                   for i, p in enumerate(parts))
    cls = f' outputclass="language-{block.lang}"' if block.lang else ""
    return f"<codeblock{cls} xml:space=\"preserve\">{body}</codeblock>"


def blocks_xml(blocks: list[Block], ctx: Context, *, allow_div: bool = True) -> str:
    out = []
    for b in blocks:
        if b.kind == "para":
            out.append(f"<p>{inline(b.text, ctx)}</p>")
        elif b.kind == "heading":
            out.append(f'<p outputclass="heading{b.level}"><b>{inline(b.text, ctx)}</b></p>')
        elif b.kind == "code":
            out.append(code_xml(b, ctx))
        elif b.kind == "list":
            tag = "ol" if b.ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{blocks_xml(item, ctx, allow_div=False)}</li>" for item in b.items) + f"</{tag}>")
        elif b.kind == "table":
            if not b.rows:
                continue
            head, *body = b.rows
            width = len(head)
            norm = lambda row: (row + [""] * width)[:width]
            out.append("<simpletable><sthead>" + "".join(f"<stentry>{inline(c, ctx)}</stentry>" for c in head) + "</sthead>"
                       + "".join("<strow>" + "".join(f"<stentry>{inline(c, ctx)}</stentry>" for c in norm(r)) + "</strow>" for r in body)
                       + "</simpletable>")
        elif b.kind == "admonition":
            note_type = NOTE_TYPES.get(b.lang.lower(), "note")
            title = f"<p><b>{inline(b.title, ctx)}</b></p>" if b.title else ""
            type_attr = f' type="{note_type}"' if note_type != "note" else ""
            out.append(f"<note{type_attr}>{title}{blocks_xml(b.children, ctx, allow_div=False)}</note>")
        elif b.kind == "tab":
            out.append(f'<p outputclass="tab"><b>{inline(b.title, ctx)}</b></p>' + blocks_xml(b.children, ctx, allow_div=allow_div))
        elif b.kind == "quote":
            out.append(f"<note>{blocks_xml(b.children, ctx, allow_div=False)}</note>")
        elif b.kind == "cond":
            inner = blocks_xml(b.children, ctx, allow_div=allow_div)
            if allow_div:
                out.append(f"<div{_attrs(b.props)}>{inner}</div>")
            else:
                out.append(_stamp(inner, _attrs(b.props)))
        elif b.kind == "snippet":
            sid = _snippet_id(b.text, b.title)
            ctx.snippets[sid] = f"{b.text}:{b.title}" if b.title else b.text
            if allow_div:
                href = os.path.relpath("reuse/library.dita", os.path.dirname(ctx.topic_path())).replace("\\", "/")
                out.append(f'<div conref="{href}#reuse/{sid}"/>')
            else:  # conref to a div is not valid here; inline the resolved content instead
                lib = reuse.library(ctx.root)
                body = reuse.expand_snippets(reuse.snippet_text(lib, b.text, b.title or None), lib, ctx.page)
                out.append(blocks_xml(parse_blocks(body), ctx, allow_div=False))
        elif b.kind == "html":
            url = page_url(ctx.site_url, ctx.page)
            ctx.report.append(f"{ctx.page}: embedded HTML (API explorer or widget) replaced with a link to the web page")
            out.append(f'<p>This content is interactive. <xref href={quoteattr(url)} scope="external" format="html">Open it on the web</xref>.</p>')
    return "".join(out)


def _stamp(xml: str, attrs: str) -> str:
    """Put profiling attributes on each top-level element of an XML fragment."""
    if not attrs:
        return xml
    return re.sub(r"<(p|ul|ol|note|codeblock|simpletable|div)([ >])", lambda m: f"<{m.group(1)}{attrs}{m.group(2)}", xml)


# --- topics -------------------------------------------------------------------

DOCTYPES = {
    "task": ('task', '-//OASIS//DTD DITA Task//EN', 'task.dtd'),
    "concept": ('concept', '-//OASIS//DTD DITA Concept//EN', 'concept.dtd'),
    "reference": ('reference', '-//OASIS//DTD DITA Reference//EN', 'reference.dtd'),
    "troubleshooting": ('troubleshooting', '-//OASIS//DTD DITA Troubleshooting//EN', 'troubleshooting.dtd'),
    "topic": ('topic', '-//OASIS//DTD DITA Topic//EN', 'topic.dtd'),
}
BODY = {"task": "taskbody", "concept": "conbody", "reference": "refbody", "troubleshooting": "troublebody", "topic": "body"}


def topic_id(page: str, meta: dict) -> str:
    raw = str(meta.get("id") or Path(page).stem)
    if raw == "index":
        raw = Path(page).parent.name or "home"
    ident = re.sub(r"[^A-Za-z0-9_.-]", "-", raw)
    return ident if re.match(r"^[A-Za-z_]", ident) else f"t-{ident}"


def split_sections(blocks: list[Block]) -> tuple[str, list[Block], list[tuple[str, list[Block]]]]:
    title, intro, sections, current = "", [], [], None
    for b in blocks:
        if b.kind == "heading" and b.level == 1 and not title:
            title = b.text
            continue
        if b.kind == "heading" and b.level == 2:
            current = (b.text, [])
            sections.append(current)
            continue
        (current[1] if current else intro).append(b)
    return title, intro, sections


def _shortdesc(intro: list[Block], ctx: Context) -> tuple[str, list[Block]]:
    if intro and intro[0].kind == "para":
        return f"<shortdesc>{inline(intro[0].text, ctx)}</shortdesc>", intro[1:]
    return "", intro


def _section(title: str, blocks: list[Block], ctx: Context) -> str:
    return f"<section><title>{inline(title, ctx)}</title>{blocks_xml(blocks, ctx)}</section>"


class NotATask(Exception):
    """The page has no shape that fits DITA's strict task model."""


def task_body(intro: list[Block], sections: list[tuple[str, list[Block]]], ctx: Context) -> str:
    """Strict DITA task: prereq?, context?, steps?, result?, tasktroubleshooting?, example*, postreq?"""
    prereq, context, result, trouble, examples, post = [], [], [], [], [], []
    steps: list[list[str]] = []          # [cmd xml, info xml]
    heading_steps: list[list[str]] = []  # steps written as numbered headings
    leftovers: list[tuple[str, list[Block]]] = []
    for title, blocks in sections:
        match = dita.element_for(title, "task")
        element = match[1]["element"] if match else None
        numbered = re.match(r"^(?:step\s*)?(\d+)[.):]?\s+(.*)$", title.strip(), re.I)
        if numbered and element is None:
            heading_steps.append([inline(numbered.group(2), ctx), blocks_xml(blocks, ctx, allow_div=False)])
            continue
        if element == "prereq":
            prereq.append((f'<p><b>{inline(title, ctx)}</b></p>' if prereq else "") + blocks_xml(blocks, ctx))
        elif element == "context":
            context.append(blocks_xml(blocks, ctx))
        elif element == "steps":
            lists = [b for b in blocks if b.kind == "list" and b.ordered]
            if lists and not steps:
                first = blocks.index(lists[0])
                if blocks[:first]:
                    context.append(blocks_xml(blocks[:first], ctx))
                for item in lists[0].items:
                    head, rest = (item[0], item[1:]) if item and item[0].kind == "para" else (Block("para", "Do the following."), item)
                    steps.append([inline(head.text, ctx), blocks_xml(rest, ctx, allow_div=False)])
                after = blocks[first + 1:]
                if after:  # content after the list belongs to the last step
                    steps[-1][1] += blocks_xml(after, ctx, allow_div=False)
            else:
                leftovers.append((title, blocks))
        elif element == "result":
            result.append(blocks_xml(blocks, ctx))
        elif element == "tasktroubleshooting":
            trouble.append(f'<p><b>{inline(title, ctx)}</b></p>{blocks_xml(blocks, ctx)}')
        elif element == "example":
            examples.append(f"<example><title>{inline(title, ctx)}</title>{blocks_xml(blocks, ctx)}</example>")
        elif element == "postreq":
            post.append(blocks_xml(blocks, ctx))
        else:
            leftovers.append((title, blocks))
    if not steps and heading_steps:
        steps = heading_steps
        ctx.report.append(f"{ctx.page}: steps written as headings were converted to DITA steps")
    if not steps:
        raise NotATask()
    if leftovers:
        ctx.report.append(f"{ctx.page}: sections that are not DITA task elements were moved to postreq: "
                          + ", ".join(t for t, _ in leftovers))
        post += [f'<p><b>{inline(t, ctx)}</b></p>{blocks_xml(b, ctx)}' for t, b in leftovers]
    lead = blocks_xml(intro, ctx)
    xml = f"<prereq>{''.join(prereq)}</prereq>" if prereq else ""
    if lead or context:
        xml += f"<context>{lead}{''.join(context)}</context>"
    xml += "<steps>" + "".join(f"<step><cmd>{c}</cmd>" + (f"<info>{i}</info>" if i else "") + "</step>" for c, i in steps) + "</steps>"
    xml += f"<result>{''.join(result)}</result>" if result else ""
    xml += f"<tasktroubleshooting>{''.join(trouble)}</tasktroubleshooting>" if trouble else ""
    xml += "".join(examples)
    xml += f"<postreq>{''.join(post)}</postreq>" if post else ""
    return xml


def troubleshooting_body(intro: list[Block], sections: list[tuple[str, list[Block]]], ctx: Context) -> str | None:
    condition, solutions, current = [], [], None
    for title, blocks in sections:
        match = dita.element_for(title, "troubleshooting")
        element = match[1]["element"] if match else None
        if element == "condition":
            condition.append(f'<p><b>{inline(title, ctx)}</b></p>{blocks_xml(blocks, ctx, allow_div=False)}')
            current = None
        elif element == "cause":
            current = {"cause": blocks_xml(blocks, ctx, allow_div=False), "remedy": ""}
            solutions.append(current)
        elif element == "remedy":
            if current is None:
                current = {"cause": "", "remedy": ""}
                solutions.append(current)
            current["remedy"] += blocks_xml(blocks, ctx, allow_div=False)
        else:
            return None
    if not solutions:
        return None
    xml = f"<condition>{blocks_xml(intro, ctx, allow_div=False)}{''.join(condition)}</condition>" if (condition or intro) else ""
    for s in solutions:
        cause = f"<cause>{s['cause']}</cause>" if s["cause"] else ""
        remedy = f"<remedy>{s['remedy']}</remedy>" if s["remedy"] else ""
        xml += f"<troubleSolution>{cause}{remedy}</troubleSolution>"
    return xml


def topic_xml(page: str, text: str, dita_type: str, ctx: Context) -> str:
    meta, body = read_front_matter(text)
    blocks = parse_blocks(body)
    title, intro, sections = split_sections(blocks)
    shortdesc, intro = _shortdesc(intro, ctx)
    tid = topic_id(page, meta)
    kind = dita_type
    if kind == "task":
        try:
            inner = task_body(intro, sections, ctx)
        except NotATask:
            ctx.report.append(f"{page}: no procedure that fits the DITA task model (for example tool-specific "
                              "sections); exported as a general topic")
            kind = "topic"
    elif kind == "troubleshooting":
        inner = troubleshooting_body(intro, sections, ctx)
        if inner is None:
            ctx.report.append(f"{page}: not in Symptom/Cause/Resolution form; exported as a concept")
            kind = "concept"
    if kind in ("concept", "reference", "topic"):
        lead = blocks_xml(intro, ctx)
        if lead and kind == "reference":
            lead = f"<section>{lead}</section>"  # refbody allows sections, not bare paragraphs
        inner = lead + "".join(_section(t, b, ctx) for t, b in sections)
    root, public, system = DOCTYPES[kind]
    keywords = ""
    tags = [str(t) for t in (meta.get("tags") or [])]
    if tags:
        keywords = "<prolog><metadata><keywords>" + "".join(f"<keyword>{escape(t)}</keyword>" for t in tags) + "</keywords></metadata></prolog>"
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE {root} PUBLIC "{public}" "{system}">\n'
            f'<{root} id={quoteattr(tid)} xml:lang="en-US"><title>{inline(title or Path(page).stem, ctx)}</title>'
            f"{shortdesc}{keywords}<{BODY[kind]}>{inner}</{BODY[kind]}></{root}>\n")


def library_xml(ctx_snippets: dict[str, str], root: Path, exported: dict[str, str], site_url: str, keys: dict[str, str]) -> str:
    """The conref source topic: one <div id> per snippet (or snippet section) that is used."""
    lib = reuse.library(root)
    divs = []
    for sid, ref in sorted(ctx_snippets.items()):
        name, _, section = ref.partition(":")
        body = reuse.snippet_text(lib, name, section or None)
        ctx = Context(root, "docs/_reuse/snippets/" + name, {**exported, "docs/_reuse/snippets/" + name: "reuse/library.dita"}, site_url, keys)
        divs.append(f'<div id="{sid}">{blocks_xml(parse_blocks(body), ctx)}</div>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">\n'
            '<topic id="reuse" xml:lang="en-US"><title>Reuse library</title><body>' + "".join(divs) + "</body></topic>\n")


def keys_map_xml(keys: dict[str, str]) -> str:
    defs = "".join(f'<keydef keys="{k}"><topicmeta><keywords><keyword>{escape(v)}</keyword></keywords></topicmeta></keydef>'
                   for k, v in sorted(keys.items()))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">\n'
            f'<map id="keys" xml:lang="en-US"><title>Keys</title>{defs}</map>\n')


def ditaval_xml(exclude: dict[str, list[str]]) -> str:
    props = "".join(f'<prop att="{DITA_ATTR.get(attr, "otherprops")}" val="{v}" action="exclude"/>'
                    for attr, values in sorted((exclude or {}).items()) for v in values)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<val>{props}</val>\n'
