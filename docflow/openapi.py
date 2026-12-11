"""Index OpenAPI operations so briefs and examples can be checked against the contract."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

METHODS = {"get", "put", "post", "patch", "delete", "head", "options"}


@dataclass
class Operation:
    operation_id: str
    method: str
    path: str
    summary: str
    spec: str
    body_properties: set[str] = field(default_factory=set)
    body_required: set[str] = field(default_factory=set)
    body_closed: bool = False  # additionalProperties: false
    params: list[str] = field(default_factory=list)  # "limit (query)", "device_id (path, required)"
    responses: list[str] = field(default_factory=list)

    def describe(self) -> str:
        text = f"{self.method.upper()} {self.path} — {self.summary or self.operation_id}"
        if self.params:
            text += f". Parameters: {', '.join(self.params)}"
        if self.body_properties:
            req = ", ".join(sorted(self.body_required)) or "none"
            opt = ", ".join(sorted(self.body_properties - self.body_required)) or "none"
            text += f". Request body required fields: {req}; optional fields: {opt}"
        if self.responses:
            text += f". Responses: {', '.join(self.responses)}"
        return text

    def path_regex(self) -> re.Pattern[str]:
        pattern = re.sub(r"\\\{[^}]+\\\}", r"[^/]+", re.escape(self.path))
        return re.compile(f"^{pattern}/?$")

    def mentioned_in(self, text: str) -> bool:
        """True if this operation's path (with any parameter value) appears in `text`."""
        pattern = re.sub(r"\\\{[^}]+\\\}", r"[^/\\s\"'`)]+", re.escape(self.path))
        return re.search(pattern + r"(?![\w/-])", text) is not None


def _resolve(spec: dict, node: dict, depth: int = 0) -> dict:
    if depth > 10 or not isinstance(node, dict):
        return node if isinstance(node, dict) else {}
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        target = spec
        for part in ref[2:].split("/"):
            target = target.get(part, {})
        return _resolve(spec, target, depth + 1)
    return node


@lru_cache(maxsize=32)
def load_operations(spec_path: str) -> dict[str, Operation]:
    spec = yaml.safe_load(Path(spec_path).read_text(encoding="utf-8")) or {}
    operations: dict[str, Operation] = {}
    for path, item in (spec.get("paths") or {}).items():
        for method, op in (item or {}).items():
            if method not in METHODS or not isinstance(op, dict):
                continue
            op_id = op.get("operationId") or f"{method}_{path}"
            operation = Operation(op_id, method, path, op.get("summary", ""), spec_path)
            for raw in (item.get("parameters") or []) + (op.get("parameters") or []):
                param = _resolve(spec, raw)
                if param.get("name"):
                    flags = [param.get("in", "?")] + (["required"] if param.get("required") else [])
                    operation.params.append(f"{param['name']} ({', '.join(flags)})")
            operation.responses = [str(code) for code in (op.get("responses") or {})]
            schema = (
                ((op.get("requestBody") or {}).get("content") or {})
                .get("application/json", {})
                .get("schema")
            )
            if schema:
                resolved = _resolve(spec, schema)
                operation.body_properties = set((resolved.get("properties") or {}).keys())
                operation.body_required = set(resolved.get("required") or [])
                operation.body_closed = resolved.get("additionalProperties") is False
            operations[op_id] = operation
    return operations


def load_all(spec_paths: list[str]) -> list[Operation]:
    ops: list[Operation] = []
    for spec in spec_paths:
        ops.extend(load_operations(spec).values())
    return ops


def match(operations: list[Operation], method: str, url_path: str) -> Operation | None:
    for op in operations:
        if op.method == method.lower() and op.path_regex().match(url_path):
            return op
    return None


def path_exists(operations: list[Operation], url_path: str) -> bool:
    return any(op.path_regex().match(url_path) for op in operations)
