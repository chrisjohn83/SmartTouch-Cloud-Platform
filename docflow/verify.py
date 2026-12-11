"""Post-publish verification: the page is live, and SmartTouch RAG cites it."""
from __future__ import annotations

import time
import urllib.error
import urllib.request

from .common import Finding, docs_relative, page_url
from .rag import RagClient, RagError


def fetch(url: str, timeout: float = 30.0) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "docflow-verify"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        return error.code, ""
    except Exception:
        return 0, ""


def check_live(brief: dict, site_url: str, attempts: int = 10, wait: float = 30.0) -> tuple[list[Finding], dict]:
    """Poll each page until it returns 200 (GitHub Pages can lag a deploy by a minute or two)."""
    findings: list[Finding] = []
    urls = {}
    expected_text = brief["verify"].get("expected_text")
    expected_page = brief["verify"]["expected_page"]
    for page in brief["pages"]:
        url = page_url(site_url, page["path"])
        urls[page["path"]] = url
        status, html = 0, ""
        for attempt in range(attempts):
            status, html = fetch(url)
            if status == 200 and (not expected_text or page["path"] != expected_page or expected_text in html):
                break
            if attempt < attempts - 1:
                time.sleep(wait)
        if status != 200:
            findings.append(Finding("error", f"{url} returned HTTP {status or 'no response'}", page["path"]))
        elif expected_text and page["path"] == expected_page and expected_text not in html:
            findings.append(Finding("error", f"live page does not contain the expected text {expected_text!r}", page["path"]))
    return findings, urls


def check_citation(brief: dict, rag: RagClient) -> tuple[list[Finding], dict]:
    question = brief["verify"]["question"]
    expected = docs_relative(brief["verify"]["expected_page"])
    try:
        answer = rag.answer(question)
    except RagError as error:
        return [Finding("error", f"RAG answer failed: {error}")], {}
    sources = answer.get("sources") or []
    cited = [docs_relative(s.get("source_path") or "") for s in sources]
    findings = []
    if not sources:
        findings.append(Finding("error", f"RAG gave no cited answer to {question!r}"))
    elif expected not in cited:
        findings.append(Finding("error", f"RAG answer cites {cited} but not `{expected}`"))
    return findings, {"question": question, "cited": cited, "answer": answer.get("answer", "")}


def report(brief: dict, urls: dict, rag_result: dict, findings: list[Finding]) -> str:
    status = "PASSED" if not any(f.level == "error" for f in findings) else "FAILED"
    lines = [f"Docflow verification {status} for {brief['id']}", ""]
    lines += [f"Live: {url}" for url in urls.values()]
    if rag_result:
        lines += ["", f"RAG question: {rag_result['question']}", f"Cited: {', '.join(rag_result['cited']) or 'nothing'}"]
    if findings:
        lines += ["", "Findings:"] + [f"- {f.message}" for f in findings]
    return "\n".join(lines)
