"""Executable examples (digest pick #2): run documented code blocks and check what the page promises.

The API track runs every documented call to the local V2 API (and the blocks that only set
variables for them) against a fresh reference service. The General track runs only the
blocks a writer marks with <!-- exec -->. Each page runs in one shell session, in order, so
variables carry from block to block; pages run in navigation order, so a quickstart that
registers a device comes before the one that inspects it. Configuration: exec.yaml.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import maintain, reuse, tracks
from .common import PACKAGE_DIR, read_front_matter

FENCE = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>```+|~~~+)\s*(?P<lang>[\w+-]*)[^\n]*$")
MARK = re.compile(r"^\s*<!--\s*exec\b:?(?P<args>.*?)-->\s*$")
MARK_ARG = re.compile(r'(?P<key>[\w-]+)(?:=(?:"(?P<q>[^"]*)"|(?P<v>\S+)))?')
ASSIGNMENT = re.compile(r"^\s*(?:\$[\w:]+\s*=|export\s+\w+=|\w+=\S|[}\])]|\w+\s*=|#|$)")
OUTPUT_MARK = re.compile(r"^<<docflow:(\d+):(start|error|end)>>\s?(.*)$")


@dataclass
class Block:
    index: int
    lang: str
    code: str
    line: int
    run: bool | None = None          # True: marked <!-- exec -->; False: marked skip
    expect: list[str] = field(default_factory=list)
    expect_fail: bool = False
    timeout: int | None = None


@dataclass
class BlockResult:
    line: int
    lang: str
    status: str                       # passed, failed, timeout
    message: str = ""
    output: str = ""


def config() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "exec.yaml").read_text(encoding="utf-8"))


# --- reading pages ---------------------------------------------------------------------

def parse_blocks(text: str) -> list[Block]:
    """Fenced code blocks, de-indented, with the <!-- exec --> mark on the line before."""
    lines = text.splitlines()
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        m = FENCE.match(lines[i])
        if not m:
            i += 1
            continue
        indent, fence, lang = m.group("indent"), m.group("fence"), (m.group("lang") or "").lower()
        start = i
        body = []
        i += 1
        while i < len(lines) and not lines[i].strip().startswith(fence[:3]):
            body.append(lines[i][len(indent):] if lines[i].startswith(indent) else lines[i].lstrip())
            i += 1
        block = Block(len(blocks) + 1, lang, "\n".join(body), start + 1)
        prev = start - 1
        while prev >= 0 and not lines[prev].strip():
            prev -= 1
        mark = MARK.match(lines[prev]) if prev >= 0 else None
        if mark:
            block.run = True
            for arg in MARK_ARG.finditer(mark.group("args")):
                key, value = arg.group("key"), arg.group("q") if arg.group("q") is not None else arg.group("v")
                if key == "skip":
                    block.run = False
                elif key == "expect" and value is not None:
                    block.expect.append(value)
                elif key == "expect-fail":
                    block.expect_fail = True
                elif key == "timeout" and value and value.isdigit():
                    block.timeout = int(value)
        blocks.append(block)
        i += 1
    return blocks


def _calls_api(code: str, hosts: list[str]) -> bool:
    return any(host in code for host in hosts)


def _only_sets_variables(code: str) -> bool:
    return bool(code.strip()) and all(ASSIGNMENT.match(line) or line.startswith((" ", "\t")) for line in code.splitlines())


def select(blocks: list[Block], track: str, cfg: dict | None = None) -> list[Block]:
    """The blocks to run: marked ones on any track; on the API track also every API call and its setup."""
    cfg = cfg or config()
    shells = cfg["shells"]
    hosts = cfg["api"]["hosts"]
    chosen = []
    api_page = track == "api" and any(_calls_api(b.code, hosts) for b in blocks if b.lang in shells)
    for block in blocks:
        if block.run is False or block.lang not in shells:
            continue
        if block.run or (api_page and (_calls_api(block.code, hosts) or _only_sets_variables(block.code))):
            chosen.append(block)
    return chosen


def substitute(code: str, values: dict[str, str]) -> str:
    """Replace Google-style placeholders (API_TOKEN), never environment variables ($env:API_TOKEN)."""
    for name, value in values.items():
        code = re.sub(rf"(?<![\w$:%{{.-]){re.escape(name)}(?![\w}}=-])", str(value), code)
    return code


def page_order(root: Path) -> list[str]:
    """Published pages in navigation order, then the rest alphabetically."""
    config_path = root / "mkdocs.yml"
    nav = (yaml.load(config_path.read_text(encoding="utf-8"), Loader=maintain._MkDocsLoader) or {}).get("nav") if config_path.is_file() else None
    ordered: list[str] = []

    def walk(node) -> None:
        if isinstance(node, str) and node.endswith(".md"):
            ordered.append("docs/" + node)
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(nav or [])
    published = [p.relative_to(root).as_posix() for p in maintain.published_pages(root)]
    seen = set()
    out = []
    for page in ordered + sorted(published):
        if page in published and page not in seen:
            seen.add(page)
            out.append(page)
    return out


# --- running ---------------------------------------------------------------------------

def _family(lang: str, cfg: dict) -> str:
    return "pwsh" if cfg["shells"][lang][0] == "pwsh" else "bash"


def build_script(blocks: list[Block], family: str, api: bool) -> str:
    out = []
    if family == "pwsh":
        out += ["$ErrorActionPreference = 'Stop'", "$ProgressPreference = 'SilentlyContinue'",
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8", "$OutputEncoding = [System.Text.Encoding]::UTF8"]
        for b in blocks:
            out += [f"Write-Output '<<docflow:{b.index}:start>>'",
                    "try {", ". {", b.code, "} | Out-String -Width 4096",
                    f"}} catch {{ Write-Output ('<<docflow:{b.index}:error>> ' + $_.Exception.Message) }}",
                    f"Write-Output '<<docflow:{b.index}:end>>'"]
    else:
        out += ["exec 2>&1", "set -o errtrace"]
        if api:  # an HTTP error status must fail the block, as Invoke-RestMethod does
            out += ['curl() { command curl -sS --fail-with-body "$@" || return $?; }']
        for b in blocks:
            code = re.sub(r"\bcurl\.exe\b", "curl", b.code)
            out += [f"docflow_block_{b.index}() {{", "trap 'trap - ERR; return 1' ERR", code, "}",
                    f"echo '<<docflow:{b.index}:start>>'",
                    f"docflow_block_{b.index}; docflow_rc=$?; trap - ERR",
                    f"[ $docflow_rc -ne 0 ] && printf '\\n<<docflow:{b.index}:error>> exited with status %s\\n' \"$docflow_rc\"",
                    f"printf '\\n<<docflow:{b.index}:end>>\\n'"]
    return "\n".join(out) + "\n"


def parse_output(stdout: str) -> dict[int, dict]:
    results: dict[int, dict] = {}
    current = None
    lines = []
    for raw in stdout.splitlines():  # a response body without a final newline puts a mark mid-line
        while "<<docflow:" in raw[1:]:
            cut = raw.index("<<docflow:", 1)
            lines.append(raw[:cut])
            raw = raw[cut:]
        lines.append(raw)
    for line in lines:
        m = OUTPUT_MARK.match(line.strip())
        if m:
            index, kind, rest = int(m.group(1)), m.group(2), m.group(3)
            entry = results.setdefault(index, {"output": [], "error": None, "ended": False})
            if kind == "start":
                current = index
            elif kind == "error":
                entry["error"] = rest.strip() or "failed"
            else:
                entry["ended"] = True
                current = None
        elif current is not None:
            results[current]["output"].append(line)
    return results


def run_page(root: Path, page: str, track: str, cfg: dict | None = None, env: dict | None = None) -> list[BlockResult]:
    cfg = cfg or config()
    text = (root / page).read_text(encoding="utf-8")
    try:
        text = reuse.resolve(text, root, "web", page, strict=False)
    except Exception:  # an unresolvable key is the reuse check's job, not this one's
        pass
    blocks = select(parse_blocks(text), track, cfg)
    if not blocks:
        return []
    results: list[BlockResult] = []
    for family in ("pwsh", "bash"):
        group = [Block(b.index, b.lang, substitute(b.code, cfg.get("vars") or {}), b.line, b.run, b.expect, b.expect_fail, b.timeout)
                 for b in blocks if _family(b.lang, cfg) == family]
        if not group:
            continue
        command = list(cfg["shells"]["pwsh" if family == "pwsh" else "bash"])
        if command[0] == "pwsh" and not shutil.which("pwsh") and shutil.which("powershell"):
            command[0] = "powershell"  # Windows PowerShell 5.1, on Windows machines without PowerShell 7
        suffix = ".ps1" if family == "pwsh" else ".sh"
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / f"page{suffix}"
            # PowerShell 5.1 reads a .ps1 without a byte-order mark as the ANSI code page
            script.write_text(build_script(group, family, track == "api"), encoding="utf-8-sig" if family == "pwsh" else "utf-8")
            limit = sum(b.timeout or cfg.get("timeout", 60) for b in group)
            try:
                proc = subprocess.run(command + [str(script)], cwd=tmp, capture_output=True, text=True, timeout=limit,
                                      encoding="utf-8", errors="replace",
                                      env={**os.environ, **(env or {})})
                stdout, timed_out = proc.stdout, False
            except FileNotFoundError:
                results += [BlockResult(b.line, b.lang, "failed", f"`{command[0]}` is not installed on this machine") for b in group]
                continue
            except subprocess.TimeoutExpired as exc:
                stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                timed_out = True
        parsed = parse_output(stdout)
        for b in group:
            entry = parsed.get(b.index)
            output = "\n".join(entry["output"]).strip() if entry else ""
            if entry is None or (timed_out and not entry["ended"]):
                results.append(BlockResult(b.line, b.lang, "timeout" if timed_out else "failed",
                                           "timed out" if timed_out else "did not run (an earlier block stopped the session)", output))
                continue
            error = entry["error"]
            missing = [e for e in b.expect if e not in output]
            if error and not b.expect_fail:
                last = output.splitlines()[-1].strip() if output else ""
                results.append(BlockResult(b.line, b.lang, "failed", (error + (f": {last[:200]}" if last and last not in error else "")), output))
            elif b.expect_fail and not error:
                results.append(BlockResult(b.line, b.lang, "failed", "expected this block to fail, but it succeeded", output))
            elif missing:
                results.append(BlockResult(b.line, b.lang, "failed", "output does not contain " + ", ".join(f"“{e}”" for e in missing), output))
            else:
                results.append(BlockResult(b.line, b.lang, "passed", "", output))
    return sorted(results, key=lambda r: r.line)


@contextmanager
def service(root: Path, name: str, install: bool = False, cfg: dict | None = None):
    """Start a disposable instance of a documented service and wait until it is healthy."""
    cfg = cfg or config()
    spec = cfg["services"][name]
    env = {**os.environ, **{k: str(v) for k, v in (spec.get("env") or {}).items()}}
    if install and spec.get("install"):
        subprocess.run(shlex.split(spec["install"]), cwd=root, check=True, env=env)
    proc = subprocess.Popen(shlex.split(spec["start"]), cwd=root / spec.get("cwd", "."), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.time() + 60
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"{name} exited while starting:\n{proc.stdout.read() if proc.stdout else ''}")
            try:
                with urllib.request.urlopen(spec["health"], timeout=2) as response:
                    if response.status < 500:
                        break
            except OSError:
                pass
            if time.time() > deadline:
                raise RuntimeError(f"{name} did not become healthy at {spec['health']}")
            time.sleep(0.5)
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def run(root: Path, pages: list[str] | None, track: str = "all", start_services: bool = False, install: bool = False) -> dict:
    cfg = config()
    order = page_order(root)
    wanted = [p for p in order if pages is None or p in pages] + [p for p in (pages or []) if p not in order]
    report = {"pages": [], "passed": 0, "failed": 0}

    def page_track(page: str) -> str:
        text = (root / page).read_text(encoding="utf-8") if (root / page).is_file() else ""
        front, _ = read_front_matter(text)
        return tracks.track_for(None, page, front)

    def run_all(selected: list[str]) -> None:
        for page in selected:
            t = page_track(page)
            results = run_page(root, page, t, cfg)
            if results:
                report["pages"].append({"page": page, "track": t, "blocks": [vars(r) for r in results]})
                report["passed"] += sum(r.status == "passed" for r in results)
                report["failed"] += sum(r.status != "passed" for r in results)

    selected = [p for p in wanted if (root / p).is_file() and (track == "all" or page_track(p) == track)]
    needs_api = any(page_track(p) == "api" for p in selected)
    if start_services and needs_api:
        with service(root, cfg["api"]["service"], install, cfg):
            run_all(selected)
    else:
        run_all(selected)
    return report


def markdown(report: dict) -> str:
    lines = ["### Executable examples", ""]
    if not report["pages"]:
        return "\n".join(lines + ["No runnable examples on these pages. API calls to the local service run automatically; mark other blocks with `<!-- exec -->`."]) + "\n"
    lines += [f"{report['passed']} block(s) passed, {report['failed']} failed, on {len(report['pages'])} page(s).", "",
              "| Page | Track | Result |", "|---|---|---|"]
    for p in report["pages"]:
        bad = [b for b in p["blocks"] if b["status"] != "passed"]
        result = "✅ all passed" if not bad else "❌ " + "<br>".join(f"line {b['line']}: {b['message']}" for b in bad)
        lines.append(f"| `{p['page']}` | {tracks.tracks()[p['track']]['name']} | {result} |")
    return "\n".join(lines) + "\n"
