"""Multi-channel output from one Markdown source.

  web            MkDocs site (resolved by docflow/mkdocs_hook.py at build time)
  rag            resolved Markdown tree for the ai-docs index (Ask SmartTouch)
  pdf / html5    DITA XML (native keyref, conref, profiling) built with DITA-OT
  <custom>       any channel in docs/_reuse/channels.yml, e.g. internal-pdf

`export()` writes build/channels/<channel>/. For DITA channels that folder holds:
  topics/...        one .dita topic per published page (DITA type from plans or detection)
  reuse/library.dita  conref source for every snippet that is used
  keys.ditamap      <keydef> for every key, with the channel's overrides
  site.ditamap      the whole site, from the mkdocs.yml nav
  <KEY>.ditamap     one per plan in plans/ (and maps/), if any
  <channel>.ditaval the channel's exclusions, passed to DITA-OT with --filter
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import yaml

from . import dita, ditaxml, reuse
from .common import read_front_matter
from .maintain import published_pages
from .plan import _MkDocsLoader


@dataclass
class ExportResult:
    channel: str
    out: Path
    pages: int = 0
    maps: list[str] = field(default_factory=list)
    report: list[str] = field(default_factory=list)
    ditaval: str = ""
    format: str = ""


def mkdocs_config(root: Path) -> dict:
    return yaml.load((root / "mkdocs.yml").read_text(encoding="utf-8"), Loader=_MkDocsLoader) or {}


def detect_type(root: Path, page: str, plan_types: dict[str, str]) -> str:
    if page in plan_types:
        return plan_types[page]
    text = (root / page).read_text(encoding="utf-8")
    meta, body = read_front_matter(text)
    if meta.get("dita-type") in dita.config()["types"]:
        return str(meta["dita-type"])
    if page.endswith("/index.md") or page == "docs/index.md":
        return "concept"
    if "api-reference" in page or "reference" in Path(page).stem:
        return "reference"
    if "troubleshoot" in page:
        return "troubleshooting"
    topic = dita.parse(body)
    steps = dita.parse_steps([r for s in topic.sections for r in s.lines])[0]
    return "task" if steps or topic.step_headings else "concept"


def _plan_types(root: Path) -> dict[str, str]:
    types = {}
    for folder in (root / "plans",):
        for path in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for page in (data.get("ia") or {}).get("pages") or []:
                if page.get("include") and page.get("dita_type"):
                    types[page["path"]] = page["dita_type"]
    return types


def _nav_map(nav, exported: dict[str, str], titles: dict[str, str], indent: str = "  ") -> str:
    out = []
    for item in nav or []:
        if isinstance(item, str):
            item = {None: item}
        for title, value in item.items():
            if isinstance(value, str):
                doc = "docs/" + value
                if doc in exported:
                    nav_title = title or titles.get(doc, Path(value).stem)
                    out.append(f'{indent}<topicref href={quoteattr(exported[doc])} navtitle={quoteattr(str(nav_title))}/>')
            elif isinstance(value, list):
                inner = _nav_map(value, exported, titles, indent + "  ")
                if inner:
                    out.append(f"{indent}<topichead navtitle={quoteattr(str(title))}>\n{inner}\n{indent}</topichead>")
    return "\n".join(out)


def _map_shell(map_id: str, title: str, body: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">\n'
            f'<map id={quoteattr(map_id)} xml:lang="en-US">\n  <title>{escape(title)}</title>\n'
            '  <mapref href="keys.ditamap" processing-role="resource-only"/>\n'
            '  <topicref href="reuse/library.dita" processing-role="resource-only"/>\n'
            f"{body}\n</map>\n")


def export(root: Path, channel: str, out: Path | None = None) -> ExportResult:
    lib = reuse.library(root)
    cfg = lib.channel(channel)
    out = out or root / "build" / "channels" / channel
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    result = ExportResult(channel, out, format=cfg.get("format") or "")
    pages = [p.relative_to(root).as_posix() for p in published_pages(root)]

    if not cfg.get("format"):  # Markdown channels (web, rag): fully resolved Markdown tree
        for page in pages:
            text = reuse.resolve((root / page).read_text(encoding="utf-8"), root, channel=channel, page=page)
            dest = out / page
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
        result.pages = len(pages)
        return result

    keys = lib.keys_for(channel)
    site_url = str(mkdocs_config(root).get("site_url") or "").rstrip("/") + "/"
    exported = {p: "topics/" + p.removeprefix("docs/").removesuffix(".md") + ".dita" for p in pages}
    plan_types = _plan_types(root)
    titles, snippets = {}, {}
    for page in pages:
        text = (root / page).read_text(encoding="utf-8")
        dita_type = detect_type(root, page, plan_types)
        ctx = ditaxml.Context(root, page, exported, site_url, keys)
        xml = ditaxml.topic_xml(page, text, dita_type, ctx)
        dest = out / exported[page]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(xml, encoding="utf-8")
        snippets.update(ctx.snippets)
        result.report += ctx.report
        titles[page] = dita.parse(read_front_matter(text)[1]).title or Path(page).stem
    result.pages = len(pages)

    (out / "reuse").mkdir(exist_ok=True)
    (out / "reuse" / "library.dita").write_text(ditaxml.library_xml(snippets, root, exported, site_url, keys), encoding="utf-8")
    (out / "keys.ditamap").write_text(ditaxml.keys_map_xml(keys), encoding="utf-8")
    ditaval = out / f"{channel}.ditaval"
    ditaval.write_text(ditaxml.ditaval_xml(cfg.get("exclude") or {}), encoding="utf-8")
    result.ditaval = ditaval.name

    conf = mkdocs_config(root)
    site = _map_shell("site", str(conf.get("site_name") or "Documentation"), _nav_map(conf.get("nav"), exported, titles))
    (out / "site.ditamap").write_text(site, encoding="utf-8")
    result.maps.append("site.ditamap")

    for path in sorted((root / "plans").glob("*.yaml")) if (root / "plans").is_dir() else []:
        plan = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        refs = []
        for page in sorted([p for p in (plan.get("ia") or {}).get("pages") or [] if p.get("include")],
                           key=lambda p: (p.get("role") != "overview", p.get("sequence") or 0, p["path"])):
            if page["path"] in exported:
                refs.append(f'  <topicref href={quoteattr(exported[page["path"]])} keys={quoteattr(Path(page["path"]).stem)} '
                            f'navtitle={quoteattr(page["title"])}/>')
        if refs:
            name = f"{plan['id']}.ditamap"
            (out / name).write_text(_map_shell(plan["id"].lower(), plan["id"], "\n".join(refs)), encoding="utf-8")
            result.maps.append(name)
    return result


def dita_command() -> list[str] | None:
    home = os.environ.get("DITA_HOME")
    if home and (Path(home) / "bin" / "dita").is_file():
        return [str(Path(home) / "bin" / "dita")]
    found = shutil.which("dita")
    return [found] if found else None


def build(result: ExportResult, map_name: str = "site.ditamap", dest: Path | None = None) -> tuple[int, str]:
    """Run DITA-OT for an exported DITA channel. Returns (exit code, combined output)."""
    command = dita_command()
    if command is None:
        return 127, "DITA-OT not found: set DITA_HOME or put `dita` on PATH"
    dest = dest or result.out.parent.parent / "output" / result.channel
    args = command + ["--input", str(result.out / map_name), "--format", result.format,
                      "--filter", str(result.out / result.ditaval), "--output", str(dest),
                      "--processing-mode", "strict"]
    run = subprocess.run(args, capture_output=True, text=True)
    return run.returncode, (run.stdout + run.stderr)
