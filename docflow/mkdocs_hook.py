"""MkDocs hook: resolve docflow content reuse for the web channel.

Registered in mkdocs.yml under `hooks:`. For every page it expands snippets, applies
conditional text for the channel, and replaces {{ dotted.keys }}. Set DOCFLOW_CHANNEL to
build the site for another channel (default: web). An unknown key, missing snippet, or
unbalanced condition fails the build, which `mkdocs build --strict` reports.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mkdocs.exceptions import PluginError  # noqa: E402

from docflow import reuse  # noqa: E402


def on_pre_build(config, **kwargs):
    reuse.clear_cache()


def on_page_markdown(markdown, page, config, files, **kwargs):
    channel = os.environ.get("DOCFLOW_CHANNEL", "web")
    try:
        return reuse.resolve(markdown, REPO_ROOT, channel=channel, page=f"docs/{page.file.src_uri}")
    except reuse.ReuseError as error:
        raise PluginError(f"docflow reuse in {page.file.src_uri}: {error}") from error
