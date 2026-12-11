"""Check API examples in Markdown against the versioned OpenAPI contract.

Finds PowerShell `Invoke-RestMethod` / `Invoke-WebRequest` calls and `curl` calls in fenced
code blocks, then checks that:
  * the method + path exists in the contract,
  * request-body fields exist in the schema (when the schema is closed),
  * required request-body fields are present.
This catches documentation drift without needing a live service.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .common import Finding
from .openapi import Operation, match, path_exists

FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.DOTALL | re.MULTILINE)
PS_CALL = re.compile(r"Invoke-(?:RestMethod|WebRequest)\b(?P<args>(?:[^\n]*`\s*\n)*[^\n]*)", re.IGNORECASE)
PS_URI = re.compile(r"-Uri\s+[\"']?(?P<url>https?://[^\s\"'`]+)", re.IGNORECASE)
PS_METHOD = re.compile(r"-Method\s+[\"']?(?P<method>[A-Za-z]+)", re.IGNORECASE)
PS_BODY_VAR = re.compile(r"-Body\s+\$(?P<var>\w+)", re.IGNORECASE)
CURL_CALL = re.compile(r"\bcurl(?:\.exe)?\b(?P<args>(?:[^\n]*(?:\\|`)\s*\n)*[^\n]*)")
CURL_URL = re.compile(r"[\"']?(?P<url>https?://[^\s\"'`\\]+)")
CURL_METHOD = re.compile(r"(?:-X|--request)\s+[\"']?(?P<method>[A-Za-z]+)")
CURL_DATA = re.compile(r"(?:-d|--data(?:-raw)?)\s+'(?P<data>\{.*?\})'", re.DOTALL)


@dataclass
class ApiCall:
    method: str
    path: str
    body_keys: set[str] | None
    line: int


def _hashtable_keys(block: str, var: str) -> set[str] | None:
    """Top-level keys of `$var = @{ ... }` in a PowerShell block."""
    start = re.search(rf"\${var}\s*=\s*@\{{", block)
    if not start:
        return None
    depth, keys, i = 1, set(), start.end()
    token = ""
    while i < len(block) and depth:
        ch = block[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 1 and ch in "\n;":
            token = ""
        elif depth == 1:
            token += ch
            key = re.match(r"^\s*([A-Za-z_][\w-]*)\s*=", token)
            if key and ch == "=":
                keys.add(key.group(1))
        i += 1
    return keys


def extract_calls(markdown: str) -> list[ApiCall]:
    calls: list[ApiCall] = []
    for fence in FENCE.finditer(markdown):
        block = fence.group(1)
        base_line = markdown[: fence.start()].count("\n") + 2
        for m in PS_CALL.finditer(block):
            args = m.group("args")
            uri = PS_URI.search(args)
            if not uri:
                continue
            method_m = PS_METHOD.search(args)
            method = method_m.group("method") if method_m else "GET"
            body_var = PS_BODY_VAR.search(args)
            keys = _hashtable_keys(block, body_var.group("var")) if body_var else None
            line = base_line + block[: m.start()].count("\n")
            calls.append(ApiCall(method.upper(), urlparse(uri.group("url")).path, keys, line))
        for m in CURL_CALL.finditer(block):
            args = m.group("args")
            url = CURL_URL.search(args)
            if not url:
                continue
            method_m = CURL_METHOD.search(args)
            data = CURL_DATA.search(args)
            keys = None
            if data:
                try:
                    parsed = json.loads(data.group("data"))
                    keys = set(parsed) if isinstance(parsed, dict) else None
                except json.JSONDecodeError:
                    keys = None
            method = method_m.group("method").upper() if method_m else ("POST" if data else "GET")
            line = base_line + block[: m.start()].count("\n")
            calls.append(ApiCall(method, urlparse(url.group("url")).path, keys, line))
    return calls


def check_page(page: Path, operations: list[Operation], path_prefixes: tuple[str, ...]) -> list[Finding]:
    findings: list[Finding] = []
    text = page.read_text(encoding="utf-8")
    for call in extract_calls(text):
        if path_prefixes and not call.path.startswith(path_prefixes):
            continue  # an API this contract set does not cover
        where = f"{page.as_posix()}:{call.line}"
        op = match(operations, call.method, call.path)
        if op is None:
            if path_exists(operations, call.path):
                findings.append(Finding("error", f"{call.method} is not allowed on `{call.path}` in the contract", where))
            else:
                findings.append(Finding("error", f"`{call.method} {call.path}` is not in the contract", where))
            continue
        if call.body_keys is None:
            if op.body_required and call.method in {"POST", "PUT", "PATCH"}:
                findings.append(Finding("info", f"could not read the request body for `{op.operation_id}`; check it by hand", where))
            continue
        if op.body_closed:
            for key in sorted(call.body_keys - op.body_properties):
                findings.append(Finding("error", f"body field `{key}` is not in the `{op.operation_id}` schema", where))
        for key in sorted(op.body_required - call.body_keys):
            findings.append(Finding("error", f"required body field `{key}` is missing for `{op.operation_id}`", where))
    return findings
