# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Walk the integration's code for every function that reads some data, and hold each to a rule (test helper).

The walks of tests/test_contact_every_reader.py (a point's readings) and tests/test_clean_evidence_rule.py (a robovac
clean's records and files) start from the DATA: a function is a reader when it touches the data's own fields (or loads
it), whatever helper it calls. Each reader must ask the rule itself, or be listed:
- raw: it reads the data and needs no rule, with the reason;
- via: it takes the rule through one named function that asks it (checked: it refers to that function, which asks);
- handed: what it reads is handed to it by its callers, which ask (checked: every function that refers to it asks, or
  is listed itself). A function that turns the data into something else (a fingerprint, a summary) is listed so, and
  then its callers are walked too, though they never touch the data's fields.
Two functions of one name in a module are one key: it asks only if each of them that reads (or refers) asks.

The walk's limit: a function that asks the rule on one path and reads past it on another passes. Behaviour tests hold
those (one rule asked from one place keeps them few)."""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


@dataclass
class Fn:
    """One function: what it refers to and the string constants in it."""
    module: str
    name: str
    names: set[str] = field(default_factory=set)       # bare names it refers to
    attrs: set[str] = field(default_factory=set)       # attributes it refers to (x.name)
    consts: set[str] = field(default_factory=set)


def sources() -> dict[str, str]:
    """The integration's modules: {file name: its text}."""
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(CC.glob("*.py"))}


def _fn(module: str, node: ast.AST) -> Fn:
    f = Fn(module, node.name)
    todo = list(ast.iter_child_nodes(node))
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue                                     # a nested function is its own
        if isinstance(n, ast.Name):
            f.names.add(n.id)
        elif isinstance(n, ast.Attribute):
            f.attrs.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            f.consts.add(n.value)
        todo.extend(ast.iter_child_nodes(n))
    return f


class Code:
    """Every function of the modules given (by "module.py:name", each def of that name), and what each module imports
    from the others."""

    def __init__(self, srcs: dict[str, str]) -> None:
        self.fns: dict[str, list[Fn]] = {}
        self.imports: dict[str, tuple[set[str], set[str]]] = {}   # module: (modules it imports, names it imports)
        for module, text in srcs.items():
            stems, by_name = set(), set()
            for n in ast.walk(ast.parse(text)):
                if isinstance(n, ast.ImportFrom):
                    if n.module:
                        stems.add(n.module.split(".")[-1])
                        by_name |= {a.name for a in n.names}
                    else:                                # from . import x
                        stems |= {a.name for a in n.names}
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.fns.setdefault(f"{module}:{n.name}", []).append(_fn(module, n))
            self.imports[module] = (stems, by_name)

    def refers(self, f: Fn, key: str) -> bool:
        """Does f refer to the function key: in its own module by name or as an attribute (self.x), elsewhere through
        an import of its module (as an attribute) or of it by name."""
        module, name = key.split(":", 1)
        if f.module == module:
            return name in f.names or name in f.attrs
        stems, by_name = self.imports.get(f.module, (set(), set()))
        return module[:-3] in stems and (name in f.attrs or (name in by_name and name in f.names))

    def judge(self, reads: Callable[[Fn], bool], asks: Callable[[Fn], bool],
              raw: dict[str, str], via: dict[str, str], handed: dict[str, str]) -> dict[str, list[str]]:
        """What breaks the rule, each a list (all empty: it holds):
        unlisted  readers that neither ask nor are listed;
        stale     listed ones that are no reader past the rule (or no function) any more;
        via       a via that does not hold (the function does not refer to it, or that one does not ask);
        handed    functions that refer to a handed one and neither ask nor are listed."""
        def past(key: str, which: Callable[[Fn], bool]) -> bool:
            return any(which(f) and not asks(f) for f in self.fns.get(key, ()))

        def holds(key: str, seen: tuple = ()) -> bool:
            to = via.get(key)
            if to is None or to in seen or to not in self.fns or not any(self.refers(f, to) for f in self.fns[key]):
                return False
            return not past(to, lambda f: True) or holds(to, (*seen, key))

        readers = {k for k in self.fns if past(k, reads)}
        callers = {k: h for h in handed for k in self.fns if k != h and past(k, lambda f, h=h: self.refers(f, h))}
        listed = set(raw) | set(via) | set(handed)
        needs = readers | set(callers)
        links = set()                                    # a via's own via: a link of a chain, needed by it
        for k in needs & set(via):
            while via.get(k) in via and via[k] not in links:
                k = via[k]
                links.add(k)
        return {"unlisted": sorted(readers - listed),
                "stale": sorted((set(raw) | set(via)) - needs - links) + sorted(k for k in handed if k not in self.fns),
                "via": sorted(k for k in via if k in needs and not holds(k)),
                "handed": sorted(f"{k} -> {h}" for k, h in callers.items() if k not in listed)}
