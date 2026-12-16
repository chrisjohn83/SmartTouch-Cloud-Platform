"""Grounding (eval E-GROUND) and Google style (E-STYLE) for the prose in the docs layer.

E-GROUND checks every sentence that writers put into the contract against four kinds of
evidence, in this order:

  code       the route's source and every function it calls, plus models, security, store,
             and main (codefacts.py)
  contract   the generated contract without its prose: types, limits, defaults, enums, paths
  examples   the playground's steps and the responses the service really returned
  docs       the sources the docs layer cites, then the RAG index (RAG_URL) or, offline, a
             local index of the published pages; and the reference facts in apidocs.yaml

A sentence's *specifics*—code-font text, numbers, snake_case names, IDs such as sensor-001,
and METHOD /path—must each appear in the code, the contract, or the examples. One that
appears nowhere is the typical invented detail, so it is an error. A sentence with no
specifics is supported when a cited source or a docs passage shares most of its words;
otherwise an SME has to confirm it, in the operation's review (reviews.py).

Statuses: grounded, supported, label (too short to claim anything), sme-approved,
needs-sme (warning), unsupported (error).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from .. import style
from ..common import Finding
from . import api, apis, codefacts, config, contract, operations, read_yaml, resolve, spec

SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`(\"])")
BACKTICK = re.compile(r"`([^`]+)`")
METHOD_PATH = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[\w{}./-]*[\w}])")
NUMBER = re.compile(r"(?<![\w.-])(\d+(?:\.\d+)*)(?![\w-])")
SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
DIGIT_ID = re.compile(r"\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-\d+\b")
QUOTED = re.compile(r"[\"“]([^\"”\s]+)[\"”]")
WORDS = re.compile(r"[a-z][a-z0-9]+")
STOP = set("""a an the and or but if then than so that this these those it its it's is are was were be been being of
to in on at by for from with as into onto about over under up down out off you your yours can can't cannot
not no do does doesn't don't isn't aren't has have had there their them they which who whom what when where
why how all any each every some such only also more most other another one same own just until before after
use used using set send sends get gets returns return shows show see""".split())
SUPPORT_OVERLAP = 0.6
LABEL_WORDS = 6


@dataclass
class Atom:
    text: str
    found_in: str = ""


@dataclass
class SentenceResult:
    where: str
    unit: str
    key: str | None
    sentence: str
    status: str
    atoms: list[Atom] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    detail: str = ""

    def as_dict(self) -> dict:
        return {"where": self.where, "unit": self.unit, "key": self.key, "sentence": self.sentence, "status": self.status,
                "atoms": [{"text": a.text, "found_in": a.found_in} for a in self.atoms], "evidence": self.evidence,
                "detail": self.detail}


def sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text or "").strip()
    return [s.strip() for s in SENTENCE.split(flat) if s.strip()]


def atoms(sentence: str) -> list[str]:
    found: list[str] = []
    rest = sentence
    for m in BACKTICK.finditer(sentence):
        found.append(m.group(1).strip())
    rest = BACKTICK.sub(" ", rest)
    for m in METHOD_PATH.finditer(rest):
        found.append(f"{m.group(1)} {m.group(2)}")
    rest = METHOD_PATH.sub(" ", rest)
    for m in QUOTED.finditer(rest):
        found.append(m.group(1))
    for pattern in (SNAKE, DIGIT_ID, NUMBER):
        for m in pattern.finditer(rest):
            found.append(m.group(0))
        rest = pattern.sub(" ", rest)
    seen, out = set(), []
    for a in found:
        if a.lower() not in seen:
            seen.add(a.lower())
            out.append(a)
    return out


def content_words(text: str) -> set[str]:
    words = set()
    for w in WORDS.findall(text.lower().replace("_", " ")):
        if w in STOP or len(w) < 3:
            continue
        words.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return words


def _present(atom: str, pool: str) -> bool:
    if re.fullmatch(r"\d+(?:\.\d+)*", atom):
        return re.search(rf"(?<![\w.]){re.escape(atom)}(?![\w])", pool) is not None
    return atom.lower() in pool


def _find(atom: str, pools: list[tuple[str, str]]) -> str:
    for name, pool in pools:
        if _present(atom, pool):
            return name
    parts = [p for p in re.split(r"[\s.:{}/=,()]+", atom) if len(p) >= 2]
    if len(parts) > 1:
        hits = [_find(p, pools) for p in parts]
        if all(hits):
            return " + ".join(dict.fromkeys(hits))
    return ""


@lru_cache(maxsize=4)
def _local_index(root: str):
    from ..coverage import LocalIndex

    return LocalIndex(Path(root))


def _docs_passages(root: Path, query: str, rag_url: str | None) -> list[tuple[str, str]]:
    """Top passages for a sentence: the RAG index when RAG_URL is set, else the local index."""
    hits = None
    if rag_url:
        try:
            from ..rag import RagClient

            hits = RagClient(rag_url).search(query, limit=3)
        except Exception:
            hits = None
    if hits is None:
        hits = _local_index(str(root)).search(query, 3)
    return [(f"{h.get('source_path', 'RAG')} › {h.get('heading', '')}".strip(" ›"), h.get("content") or h.get("text") or "")
            for h in hits]


def _dump(value) -> str:
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=200).lower()


TOKEN = re.compile(r"\\.|\[[^\]]*\]|[^\\\[{}+*?]")
QUANT = re.compile(r"\{(\d+)(?:,(\d*))?\}|[+*?]")


def pattern_length(pattern: str) -> tuple[int, int | None] | None:
    """The length range a simple anchored pattern allows, such as 3 to 64 for
    ^[a-z0-9][a-z0-9-]{2,63}$. None when the pattern is too complex to say."""
    if not (pattern.startswith("^") and pattern.endswith("$")) or "|" in pattern or "(" in pattern:
        return None
    body, low, high, i = pattern[1:-1], 0, 0, 0
    while i < len(body):
        token = TOKEN.match(body, i)
        if not token:
            return None
        i = token.end()
        quant = QUANT.match(body, i)
        if quant:
            i = quant.end()
            text = quant.group(0)
            if text == "+":
                low, high = low + 1, None
            elif text == "*":
                high = None
            elif text == "?":
                high = None if high is None else high + 1
            else:
                a = int(quant.group(1))
                b = a if quant.group(2) is None else (int(quant.group(2)) if quant.group(2) else None)
                low += a
                high = None if high is None or b is None else high + b
        else:
            low += 1
            high = None if high is None else high + 1
    return low, high


def derived_facts(node) -> list[str]:
    """Facts that follow from the contract but aren't written in it, such as a pattern's length."""
    out: list[str] = []
    if isinstance(node, dict):
        if isinstance(node.get("pattern"), str):
            span = pattern_length(node["pattern"])
            if span and span[1] is not None:
                out.append(f"pattern {node['pattern']} allows {span[0]} to {span[1]} characters")
        for value in node.values():
            out += derived_facts(value)
    elif isinstance(node, list):
        for value in node:
            out += derived_facts(value)
    return out


class Evidence:
    """The evidence pools for one API."""

    def __init__(self, root: Path, name: str):
        cfg, a = config(), api(name)
        self.root, self.name = root, name
        self.common = {p: (root / p).read_text(encoding="utf-8").lower() for p in cfg.get("code_common", []) if (root / p).is_file()}
        self.router = (root / a["code"]).read_text(encoding="utf-8").lower()
        self.router_file = a["code"]
        self.facts = codefacts.for_api(root, cfg, a)
        self.doc = spec(root, name)
        self.structure = contract.code_only(self.doc)
        self.ops = {key: op for key, _, _, op in operations(self.structure)}
        self.steps = read_yaml(root, a["examples"]).get("steps") or []
        self.references = " ".join(cfg.get("references") or []).lower()
        self.all_operations: dict[str, str] = {}
        for other in apis():
            for key, _, _, _ in operations(spec(root, other)):
                self.all_operations[key] = api(other)["spec"]

    def pools(self, unit: dict) -> list[tuple[str, str]]:
        key = unit.get("key")
        pools: list[tuple[str, str]] = []
        if key and key in self.facts:
            facts = self.facts[key]
            pools.append((f"code: {facts.file}:{facts.line} {facts.function}()", facts.source.lower()))
        else:
            pools.append((f"code: {self.router_file}", self.router))
        pools += [(f"code: {p}", t) for p, t in self.common.items()]
        if key and key in self.ops:
            op = self.ops[key]
            names = contract.schema_names(self.structure, op)
            schemas = {n: self.structure.get("components", {}).get("schemas", {}).get(n) for n in names}
            pools.append((f"contract: {key}", (key.lower() + "\n" + _dump(op) + _dump(schemas))))
            derived = derived_facts([op, schemas])
            steps = [s for s in self.steps if s.get("operation") == key]
        else:
            pools.append(("contract", _dump(self.structure)))
            derived = derived_facts(self.structure)
            steps = self.steps
        if derived:
            pools.append(("contract (derived)", "\n".join(derived).lower()))
        pools.append(("examples", _dump(steps)))
        if self.references:
            pools.append(("reference facts (apidocs.yaml)", self.references))
        return pools


def check_unit(ev: Evidence, unit: dict, rag_url: str | None, reviewed: set[str]) -> list[SentenceResult]:
    results = []
    pools = ev.pools(unit)
    source_texts = []
    for src in unit.get("sources") or []:
        path = ev.root / src
        if path.is_file():
            source_texts.append((src, path.read_text(encoding="utf-8")))
    for sentence in sentences(unit["text"]):
        found = atoms(sentence)
        result = SentenceResult(unit["where"], unit["unit"], unit.get("key"), sentence, "")
        if unit["unit"] == "response":
            found = [a for a in found if a != str(unit.get("code"))]
        if found:
            for text in found:
                op = re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) (/\S+)", text)
                if op:
                    result.atoms.append(Atom(text, f"contract: {ev.all_operations[text]}" if text in ev.all_operations else ""))
                else:
                    result.atoms.append(Atom(text, _find(text, pools)))
            missing = [a.text for a in result.atoms if not a.found_in]
            if missing:
                docs = source_texts + _docs_passages(ev.root, sentence, rag_url)
                still = []
                for m in missing:
                    page = next((name for name, text in docs if _present(m, text.lower())), "")
                    if page:
                        next(a for a in result.atoms if a.text == m).found_in = f"docs: {page}"
                    else:
                        still.append(m)
                missing = still
            result.evidence = sorted({a.found_in for a in result.atoms if a.found_in})
            if missing:
                result.status = "unsupported"
                result.detail = "not in the code, the contract, the examples, or the docs: " + ", ".join(f"`{m}`" for m in missing)
            else:
                result.status = "grounded"
        else:
            words = content_words(sentence)
            if len(words) < LABEL_WORDS and len(sentence.split()) <= LABEL_WORDS + 2:
                result.status = "label"
            else:
                best, best_name = 0.0, ""
                for name, text in source_texts + _docs_passages(ev.root, sentence, rag_url):
                    overlap = len(words & content_words(text)) / max(len(words), 1)
                    if overlap > best:
                        best, best_name = overlap, name
                if best >= SUPPORT_OVERLAP:
                    result.status = "supported"
                    result.evidence = [f"docs: {best_name}"]
                    result.detail = f"{round(best * 100)}% of its key words are in that passage"
                elif unit.get("key") in reviewed:
                    result.status = "sme-approved"
                    result.detail = "confirmed in the operation's SME review"
                else:
                    result.status = "needs-sme"
                    result.detail = "no specifics to check and no docs passage says it; the SME confirms it in the review"
        results.append(result)
    return results


def ground(root: Path, name: str, rag_url: str | None = None, reviewed: set[str] | None = None) -> dict:
    ev = Evidence(root, name)
    units = list(contract.overlay_texts(root, name))
    for step in ev.steps:
        if step.get("summary") and step.get("document") is not False:
            units.append({"where": f"{Path(api(name)['examples']).name} › {step['name']}", "unit": "example",
                          "key": step.get("operation"), "text": step["summary"], "sources": []})
    results = [r for unit in units for r in check_unit(ev, unit, rag_url, reviewed or set())]
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    findings = []
    for r in results:
        if r.status == "unsupported":
            findings.append(Finding("error", f"“{r.sentence}”: {r.detail}", r.where, rule="E-GROUND"))
        elif r.status == "needs-sme":
            findings.append(Finding("info", f"“{r.sentence}”: an SME needs to confirm this", r.where, rule="E-GROUND"))
    ok = sum(counts.get(s, 0) for s in ("grounded", "supported", "label", "sme-approved"))
    return {"api": name, "sentences": [r.as_dict() for r in results], "counts": counts,
            "score": round(ok / len(results), 3) if results else None, "findings": findings,
            "rag": "RAG index" if rag_url else "local index of the published pages"}


def style_check(root: Path, name: str) -> dict:
    """Google developer documentation style on every description in the docs layer."""
    guide = "google"
    findings: list[Finding] = []
    lines = 0
    units = list(contract.overlay_texts(root, name))
    a = api(name)
    for step in read_yaml(root, a["examples"]).get("steps") or []:
        if step.get("summary") and step.get("document") is not False:
            units.append({"where": f"{Path(a['examples']).name} › {step['name']}", "text": step["summary"]})
    for unit in units:
        found, counted = style.check_text(unit["text"], guide, path=unit["where"])
        findings += [Finding(f.level, f.message, unit["where"], rule=f.rule) for f in found]
        lines += counted
    return {"api": name, "guide": guide, "findings": style.cap(findings), "score": style.score(findings, lines), "lines": lines}


def all_grounding(root: Path, rag_url: str | None = None, reviewed: set[str] | None = None) -> dict[str, dict]:
    return {name: ground(root, name, rag_url, reviewed) for name in apis()}
