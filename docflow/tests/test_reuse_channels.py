"""Content reuse (keys, snippets, conditions) and multi-channel output (web, rag, DITA-OT)."""
import os
import re
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

import pytest
import yaml

from docflow import channels, ditaxml, reuse

KEYS = {"product": {"short": "SmartTouch", "name": "SmartTouch Cloud"}, "api": {"v2": {"port": "8090", "base_url": "http://127.0.0.1:8090"}}}
CHANNELS = {
    "attributes": {"platform": ["windows", "linux"], "audience": ["developer", "internal"], "environment": ["dev", "prod"]},
    "channels": {
        "web": {"exclude": {"audience": ["internal"]}},
        "rag": {"exclude": {"audience": ["internal"]}},
        "html5": {"format": "html5", "exclude": {"audience": ["internal"], "platform": ["linux"]}},
        "internal-pdf": {"format": "pdf", "exclude": {}, "keys": {"product": {"name": "SmartTouch Cloud (internal)"}}},
    },
}
SNIPPET = """<!-- usage comment -->
--8<-- [start:api]
- The {{ product.short }} API runs on port {{ api.v2.port }}. See [Run it](/guide/run.md).
--8<-- [end:api]
--8<-- [start:token]
- The token is set.
--8<-- [end:token]
"""
TASK = """---
id: start-api
---
# Start the API

Start the {{ product.short }} API on port {{ api.v2.port }}.

## Prerequisites

--8<-- "prereq.md:api"

## Steps

1. Open a terminal.

    <!-- if platform=windows -->
    Use PowerShell.
    <!-- endif -->
    <!-- if platform=linux -->
    Use bash.
    <!-- endif -->

2. Start it:

    ```bash
    uvicorn app.main:app --port {{ api.v2.port }}
    ```

3. Open `{{ api.v2.base_url }}/health`.

## Verify the result

It returns `ok`. Vault paths keep {{env}} as written.

<!-- if audience=internal -->
INTERNAL NOTE
<!-- endif -->
"""


@pytest.fixture()
def site(tmp_path):
    reuse.clear_cache()
    (tmp_path / "docs/_reuse/snippets").mkdir(parents=True)
    (tmp_path / "docs/_reuse/keys.yml").write_text(yaml.safe_dump(KEYS))
    (tmp_path / "docs/_reuse/channels.yml").write_text(yaml.safe_dump(CHANNELS))
    (tmp_path / "docs/_reuse/snippets/prereq.md").write_text(SNIPPET)
    (tmp_path / "docs/guide").mkdir()
    (tmp_path / "docs/guide/start.md").write_text(TASK)
    (tmp_path / "docs/guide/run.md").write_text("# Run it\n\nRun the service.\n\n## Details\n\nMore.\n")
    (tmp_path / "docs/guide/index.md").write_text("# Guide\n\nTasks for the API.\n")
    (tmp_path / "mkdocs.yml").write_text(
        "site_name: Test\nsite_url: https://example.github.io/Test\nexclude_docs: |\n  _reuse/\n"
        "nav:\n  - Guide:\n    - guide/index.md\n    - Start: guide/start.md\n    - guide/run.md\n")
    yield tmp_path
    reuse.clear_cache()


# --- engine -------------------------------------------------------------------

def test_keys_resolve_and_leave_other_braces_alone(site):
    text = "port {{ api.v2.port }}, vault {{env}}, actions ${{ secrets.X }}"
    assert reuse.resolve(text, site) == "port 8090, vault {{env}}, actions ${{ secrets.X }}"
    with pytest.raises(reuse.ReuseError, match="unknown key `api.v2.prot`"):
        reuse.resolve("{{ api.v2.prot }}", site)


def test_snippet_sections_rewrite_root_links_and_keep_indent(site):
    out = reuse.resolve('1. Step\n\n    --8<-- "prereq.md:api"\n', site, page="docs/guide/start.md")
    assert "    - The SmartTouch API runs on port 8090. See [Run it](run.md)." in out
    assert "token" not in out and "usage comment" not in out
    with pytest.raises(reuse.ReuseError, match="section `nope` not found"):
        reuse.resolve('--8<-- "prereq.md:nope"', site)


def test_conditions_follow_ditaval_rules(site):
    assert reuse.included({"platform": ["windows", "linux"]}, {"platform": ["linux"]})
    assert not reuse.included({"platform": ["linux"]}, {"platform": ["linux"]})
    assert not reuse.included({"platform": ["windows"], "audience": ["internal"]}, {"audience": ["internal"]})
    nested = "a<!-- if platform=windows -->b<!-- if audience=internal -->c<!-- endif -->d<!-- endif -->e"
    assert reuse.apply_conditions(nested, {"audience": ["internal"]}) == "abde"
    assert reuse.apply_conditions(nested, {"platform": ["windows"]}) == "ae"
    with pytest.raises(reuse.ReuseError, match="else"):
        reuse.apply_conditions("<!-- if platform=x -->a<!-- else -->b<!-- endif -->", {})
    with pytest.raises(reuse.ReuseError, match="without a matching"):
        reuse.apply_conditions("<!-- if platform=x -->a", {})


def test_channel_keys_override(site):
    assert reuse.library(site).keys_for("internal-pdf")["product.name"] == "SmartTouch Cloud (internal)"
    assert reuse.resolve("{{ product.name }}", site, channel="web") == "SmartTouch Cloud"


def test_check_reports_typos_unknown_values_and_bad_channels(site):
    problems = [p.message for p in reuse.check_text(
        "{{ api.v2.prot }} <!-- if os=x -->a<!-- endif --> <!-- if platform=bsd -->b<!-- endif -->", site, "p.md")]
    assert any("unknown key `api.v2.prot`" in m for m in problems)
    assert any("unknown condition attribute `os`" in m for m in problems)
    assert any("platform=bsd" in m for m in problems)
    assert reuse.check_library(site) == []
    bad = dict(CHANNELS, channels={"x": {"format": "epub", "exclude": {"tier": ["a"]}, "keys": {"nope": {"k": "v"}}}})
    (site / "docs/_reuse/channels.yml").write_text(yaml.safe_dump(bad))
    reuse.clear_cache()
    messages = " ".join(p.message for p in reuse.check_library(site))
    assert "unsupported format" in messages and "unknown attribute `tier`" in messages and "unknown key `nope.k`" in messages


def test_suggestions_find_hardcoded_keys_and_copied_snippets(site):
    text = "Run on port 8090 at http://127.0.0.1:8090.\n- The SmartTouch API runs on port 8090. See [Run it](/guide/run.md).\n"
    advice = " ".join(a for _, a in reuse.suggestions(text, site))
    assert "api.v2.base_url" in advice and "api.v2.port" in advice and "snippet `prereq.md`" in advice


def test_mkdocs_hook_resolves_pages_for_the_web_channel(site, monkeypatch):
    pytest.importorskip("mkdocs")  # installed in CI's docflow-tests job; skip where docs tooling is absent
    from docflow import mkdocs_hook

    monkeypatch.setattr(mkdocs_hook, "REPO_ROOT", site)

    class File:
        src_uri = "guide/start.md"

    class Page:
        file = File()

    out = mkdocs_hook.on_page_markdown(TASK, page=Page(), config={}, files=[])
    assert "port 8090" in out and "INTERNAL NOTE" not in out and "Use bash." in out
    from mkdocs.exceptions import PluginError
    with pytest.raises(PluginError, match="unknown key"):
        mkdocs_hook.on_page_markdown("{{ api.v2.nope }}", page=Page(), config={}, files=[])


# --- channels -------------------------------------------------------------------

def test_rag_channel_exports_resolved_markdown(site):
    result = channels.export(site, "rag")
    text = (result.out / "docs/guide/start.md").read_text()
    assert "port 8090" in text and "INTERNAL NOTE" not in text and "--8<--" not in text and "{{env}}" in text
    assert not (result.out / "docs/_reuse").exists()


def test_dita_channel_exports_native_keyref_conref_and_profiling(site):
    result = channels.export(site, "html5")
    topic = (result.out / "topics/guide/start.dita").read_text()
    for xml_file in result.out.rglob("*.dita*"):
        xml.dom.minidom.parse(str(xml_file))  # every file is well-formed
    assert "<!DOCTYPE task" in topic and "<shortdesc>Start the <ph keyref=\"product.short\"/>" in topic
    assert '<div conref="../../reuse/library.dita#reuse/prereq--api"/>' in topic
    assert '<p platform="windows">Use PowerShell.</p>' in topic and '<div audience="internal">' in topic
    assert re.search(r"<steps><step><cmd>Open a terminal\.</cmd>", topic)
    assert '<codeblock outputclass="language-bash" xml:space="preserve">uvicorn app.main:app --port <ph keyref="api.v2.port"/>' in topic
    assert "{{env}}" in topic
    library = (result.out / "reuse/library.dita").read_text()
    assert '<div id="prereq--api">' in library and '<xref href="../topics/guide/run.dita">' in library
    keys = (result.out / "keys.ditamap").read_text()
    assert '<keydef keys="api.v2.port"><topicmeta><keywords><keyword>8090</keyword>' in keys
    assert (result.out / "html5.ditaval").read_text().count('action="exclude"') == 2
    site_map = (result.out / "site.ditamap").read_text()
    assert '<topichead navtitle="Guide">' in site_map and 'navtitle="Start"' in site_map
    assert "topics/guide/index.dita" in site_map


def test_internal_channel_keeps_internal_content_and_overrides_keys(site):
    result = channels.export(site, "internal-pdf")
    assert (result.out / "internal-pdf.ditaval").read_text().count("prop") == 0
    assert "SmartTouch Cloud (internal)" in (result.out / "keys.ditamap").read_text()


def test_topic_types_cover_concept_reference_and_troubleshooting(site):
    ctx = ditaxml.Context(site, "docs/guide/run.md", {"docs/guide/run.md": "topics/guide/run.dita"}, "https://x/", {})
    concept = ditaxml.topic_xml("docs/guide/run.md", "# Run it\n\nRun the service.\n\n## Details\n\nMore.\n", "concept", ctx)
    assert "<concept" in concept and "<conbody><section><title>Details</title>" in concept
    reference = ditaxml.topic_xml("docs/guide/run.md", "# Fields\n\nAll fields.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n", "reference", ctx)
    assert "<refbody><section><simpletable>" in reference
    trouble = ditaxml.topic_xml("docs/guide/run.md", "# Fix it\n\nCommon errors.\n\n## Symptom: port in use\n\nIt fails.\n\n"
                                "## Cause\n\nAnother process.\n\n## Resolution\n\n1. Stop it.\n", "troubleshooting", ctx)
    assert "<troublebody><condition>" in trouble and "<troubleSolution><cause>" in trouble and "<remedy>" in trouble
    for text in (concept, reference, trouble):
        xml.dom.minidom.parseString(text.encode())


def test_task_without_a_procedure_falls_back_to_a_general_topic(site):
    ctx = ditaxml.Context(site, "docs/guide/run.md", {"docs/guide/run.md": "topics/guide/run.dita"}, "https://x/", {})
    out = ditaxml.topic_xml("docs/guide/run.md", "# Use it\n\nHow.\n\n## PowerShell\n\nRun a.\n\n## Portal\n\nClick b.\n", "task", ctx)
    assert "<!DOCTYPE topic" in out and any("general topic" in r for r in ctx.report)


def test_steps_written_as_headings_become_dita_steps(site):
    ctx = ditaxml.Context(site, "docs/guide/run.md", {"docs/guide/run.md": "topics/guide/run.dita"}, "https://x/", {})
    out = ditaxml.topic_xml("docs/guide/run.md", "# Set up\n\nSet up the tools.\n\n## 1. Open the repository\n\nOpen it.\n\n"
                            "## 2. Create the environment\n\nCreate it.\n", "task", ctx)
    assert "<steps><step><cmd>Open the repository</cmd><info><p>Open it.</p></info></step>" in out


@pytest.mark.skipif(not channels.dita_command(), reason="DITA-OT not installed (set DITA_HOME)")
def test_dita_ot_builds_and_filters_the_channel(site):
    result = channels.export(site, "html5")
    code, output = channels.build(result, dest=site / "out")
    assert code == 0, output[-2000:]
    html = (site / "out/topics/guide/start.html").read_text()
    assert "8090" in html and "INTERNAL NOTE" not in html and "Use PowerShell." in html and "Use bash." not in html
