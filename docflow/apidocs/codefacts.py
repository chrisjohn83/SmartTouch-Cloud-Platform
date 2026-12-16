"""What the code says each operation does: read from the FastAPI routers with `ast`, never by
importing or running them.

For each route: its method and path, its success code, and the error codes it can return,
each with the reason found in the code:

  401  the route depends on get_principal (security.py raises 401)
  400  the route, or a function it calls, raises ValueError (main.py turns it into 400)
  4xx  the route, or a function it calls, raises HTTPException(status_code=4xx)
  422  FastAPI validates something: a request body, an enum, a number, a constrained or
       required query parameter

The source of the route and of every function it calls is kept as evidence for E-GROUND.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROUTE_METHODS = {"get", "post", "put", "patch", "delete"}
PLAIN = {"str", "Request", "Response", "Principal"}


@dataclass
class RouteFacts:
    key: str
    function: str
    file: str
    line: int
    success: int
    errors: dict[int, str] = field(default_factory=dict)  # code -> reason
    source: str = ""
    docstring: str = ""


def _int_status(node) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.Attribute):
        match = re.search(r"HTTP_(\d{3})_", node.attr)
        return int(match.group(1)) if match else None
    return None


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _annotation_names(node) -> set[str]:
    if node is None:
        return set()
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


@lru_cache(maxsize=16)
def _module(path: str) -> tuple[ast.Module, str]:
    text = Path(path).read_text(encoding="utf-8")
    return ast.parse(text), text


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def _raises(fn: ast.FunctionDef, local: dict, store: dict, seen: set[str], text_of) -> tuple[dict[int, str], list[str]]:
    """Error codes raised by fn and the functions it calls, and their source texts."""
    codes: dict[int, str] = {}
    sources = [text_of(fn)]
    for node in ast.walk(fn):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            name = _call_name(node.exc)
            if name == "HTTPException":
                for kw in node.exc.keywords:
                    if kw.arg == "status_code" and _int_status(kw.value):
                        codes.setdefault(_int_status(kw.value), f"raises HTTPException in {fn.name}()")
                if node.exc.args and _int_status(node.exc.args[0]):
                    codes.setdefault(_int_status(node.exc.args[0]), f"raises HTTPException in {fn.name}()")
            elif name == "ValueError":
                codes.setdefault(400, f"raises ValueError in {fn.name}() (main.py returns 400)")
        if isinstance(node, ast.Call):
            callee = _call_name(node)
            if callee and callee not in seen and (callee in local or callee in store):
                seen.add(callee)
                target = local[callee] if callee in local else store[callee]
                more, texts = _raises(target, local, store, seen, text_of)
                for code, why in more.items():
                    codes.setdefault(code, why)
                sources += texts
    return codes, sources


def _validated(fn: ast.FunctionDef, path_params: set[str], model_names: set[str]) -> str | None:
    args = fn.args.args
    defaults = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
    for arg, default in zip(args, defaults):
        if arg.arg in path_params or arg.arg in {"request", "_", "principal"}:
            continue
        names = _annotation_names(arg.annotation)
        if isinstance(default, ast.Call) and _call_name(default) == "Depends":
            continue
        if names & model_names:
            return f"`{arg.arg}` is validated against a model"
        if isinstance(default, ast.Call) and _call_name(default) == "Query":
            if any(kw.arg in {"ge", "le", "gt", "lt", "pattern", "min_length", "max_length"} for kw in default.keywords):
                return f"`{arg.arg}` has a constrained Query()"
        if names - PLAIN - {"None"}:
            return f"`{arg.arg}` must parse as {', '.join(sorted(names - PLAIN - {'None'}))}"
        if default is None:
            return f"`{arg.arg}` is a required query parameter"
    return None


def routes(router_file: Path, store_file: Path | None = None, models_file: Path | None = None) -> dict[str, RouteFacts]:
    tree, text = _module(str(router_file))
    local = _functions(tree)
    store = _functions(_module(str(store_file))[0]) if store_file and store_file.is_file() else {}
    store_text = _module(str(store_file))[1] if store_file and store_file.is_file() else ""
    model_names: set[str] = set()
    if models_file and models_file.is_file():
        model_names = {n.name for n in _module(str(models_file))[0].body if isinstance(n, ast.ClassDef)}

    def text_of(fn: ast.FunctionDef) -> str:
        source = ast.get_source_segment(text, fn) or ast.get_source_segment(store_text, fn) or ""
        return source

    prefix = ""
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and _call_name(node.value) == "APIRouter":
            for kw in node.value.keywords:
                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                    prefix = kw.value.value

    found: dict[str, RouteFacts] = {}
    for fn in local.values():
        for deco in fn.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.func.attr in ROUTE_METHODS):
                continue
            sub = deco.args[0].value if deco.args and isinstance(deco.args[0], ast.Constant) else ""
            path = prefix + sub
            success = 200
            for kw in deco.keywords:
                if kw.arg == "status_code" and _int_status(kw.value):
                    success = _int_status(kw.value)
            key = f"{deco.func.attr.upper()} {path}"
            codes, sources = _raises(fn, local, store, {fn.name}, text_of)
            uses_auth = any(isinstance(d, ast.Call) and _call_name(d) == "Depends"
                            and any(isinstance(a, ast.Name) and a.id == "get_principal" for a in d.args)
                            for d in fn.args.defaults)
            errors: dict[int, str] = {}
            if uses_auth:
                errors[401] = "depends on get_principal() (security.py returns 401 without a valid bearer token)"
            why = _validated(fn, set(re.findall(r"\{(\w+)\}", path)), model_names)
            if why:
                errors[422] = f"FastAPI validates the request: {why}"
            for code, reason in codes.items():
                errors.setdefault(code, reason)
            found[key] = RouteFacts(key, fn.name, router_file.as_posix(), fn.lineno, success,
                                    dict(sorted(errors.items())), "\n\n".join(sources), ast.get_docstring(fn) or "")
    return found


def for_api(root: Path, cfg: dict, api_cfg: dict) -> dict[str, RouteFacts]:
    common = {Path(p).name: root / p for p in cfg.get("code_common", [])}
    return routes(root / api_cfg["code"], common.get("store.py"), common.get("models.py"))
