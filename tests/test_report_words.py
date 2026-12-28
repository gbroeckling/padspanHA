"""Every report word PadSpan counts is registered (telemetry.event_allowed), in Python and in the panel.

A word nobody registered is never counted (bump), so it never leaves the house. Before 2026-12-27 it was also
dropped without a trace: only the feature's own test, if it had one, noticed. These tests walk every counting call
in the integration's Python and the panel's JavaScript and fail on a word off the lists; and at run time such a word
is noted at its own quiet-error site (telemetry:unregistered_word), with the word as the text an administrator sees
in Diagnostics, and never in the report.

How a call's word is read:
  * a written-out word ("tab:maps") must be registered;
  * a word built from a fixed start and a value (f"tell:{word}", "tab:" + id) must start some registered word;
  * a word passed through from a caller (bump(hass, event)) is the caller's: the caller is checked where it is
    written out.
A function or lambda that hands its argument (or a fixed start and its argument) on to a counting call is itself a
counting call, with that start, wherever it is called in the same file (and, for a public Python function, in any
file that calls it by name).
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "padspan_ha"
WWW = PKG / "www" / "padspan-ha"

_ALL_WORDS: list[str] = []


def _registered_start(start: str) -> bool:
    """Whether some registered word starts with `start` (a word built from a fixed start and a value)."""
    if not _ALL_WORDS:
        from custom_components.padspan_ha.report_schema import declaration  # noqa: PLC0415
        declaration()          # loads every family
        sets = [v for k, v in vars(T).items() if k.endswith("_EVENTS") and isinstance(v, (set, frozenset))]
        _ALL_WORDS.extend(sorted({w for s in sets for w in s if isinstance(w, str) and T.event_allowed(w)}))
    if T.event_allowed(start) or any(w.startswith(start) for w in _ALL_WORDS):
        return True
    # ui_error_at:<module>:<line>, the one family made of a pattern (telemetry.ui_error_at_allowed)
    return T.ui_error_at_allowed(start + "1") or T.ui_error_at_allowed(start + ":1")


# ── Python ──────────────────────────────────────────────────────────────────

# The counting calls and the argument that is the word (bump(hass, word), robot_count(hass, word) with its start).
_PY_SINKS: dict[str, tuple[int, str]] = {"bump": (1, ""), "count_event": (1, ""), "count_event_daily": (1, ""),
                                         "robot_count": (1, "robot_drv:"), "robot_count_daily": (1, "robot_drv:")}


def _name(f: ast.AST) -> str | None:
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _word_parts(node: ast.AST) -> list[tuple[str, bool]]:
    """(text, whole) for each word a call's argument can be: whole = written out; else the fixed start of a built word.
    [] for a word passed through from a caller."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [(node.value, True)]
    if isinstance(node, ast.IfExp):
        return _word_parts(node.body) + _word_parts(node.orelse)
    if isinstance(node, ast.JoinedStr):
        head = node.values[0] if node.values else None
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            return [(head.value, len(node.values) == 1)]
        return []
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _word_parts(node.left)
        return [(t, False) for t, _w in left]
    return []


def _forwarded(arg: ast.AST, params: list[str]) -> tuple[str, str] | None:
    """(param, start) when `arg` is a parameter, f"start{param}" or "start" + param."""
    if isinstance(arg, ast.Name) and arg.id in params:
        return arg.id, ""
    if (isinstance(arg, ast.JoinedStr) and len(arg.values) == 2 and isinstance(arg.values[0], ast.Constant)
            and isinstance(arg.values[1], ast.FormattedValue) and isinstance(arg.values[1].value, ast.Name)
            and arg.values[1].value.id in params):
        return arg.values[1].value.id, arg.values[0].value
    if (isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add) and isinstance(arg.left, ast.Constant)
            and isinstance(arg.left.value, str) and isinstance(arg.right, ast.Name) and arg.right.id in params):
        return arg.right.id, arg.left.value
    return None


def _py_modules() -> list[tuple[Path, ast.AST]]:
    return [(p, ast.parse(p.read_text(encoding="utf-8"))) for p in sorted(PKG.rglob("*.py"))]


def _methods(tree: ast.AST) -> dict[ast.AST, str]:
    """Each method's function node -> its class's name (a method is known as Class.method: two classes' _err differ)."""
    return {fn: cls.name for cls in ast.walk(tree) if isinstance(cls, ast.ClassDef)
            for fn in cls.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _py_wrappers(tree: ast.AST, sinks: dict[str, tuple[int, str]]) -> dict[str, tuple[int, str]]:
    """Functions in `tree` that hand an argument on to a counting call: name (Class.method for a method) -> (its
    index, start)."""
    out: dict[str, tuple[int, str]] = {}
    methods = _methods(tree)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name in sinks or fn.name == "bump":
            continue
        cls = methods.get(fn)
        params = [a.arg for a in fn.args.args]
        for c in ast.walk(fn):
            if not isinstance(c, ast.Call) or _name(c.func) not in sinks:
                continue
            idx, start = sinks[_name(c.func)]
            if len(c.args) <= idx:
                continue
            got = _forwarded(c.args[idx], params)
            if got is None:
                continue
            pos = params.index(got[0]) - (1 if params and params[0] in ("self", "cls") else 0)
            out[f"{cls}.{fn.name}" if cls else fn.name] = (pos, start + got[1])
    return out


def _imported(tree: ast.AST) -> tuple[dict[str, str], dict[str, str]]:
    """(name -> module, alias -> module) for what a file imports from the package (from .x import name; from . import x)."""
    names: dict[str, str] = {}
    mods: dict[str, str] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level:
            for a in n.names:
                if n.module:
                    names[a.asname or a.name] = n.module.split(".")[-1]
                else:
                    mods[a.asname or a.name] = a.name
    return names, mods


def _py_calls() -> list[tuple[str, int, str, bool]]:
    """(file, line, text, whole) for every word a counting call in the integration's Python can count."""
    mods = _py_modules()
    by_module: dict[str, dict[str, tuple[int, str]]] = {p.stem: {} for p, _t in mods}
    by_module["telemetry"].update({"bump": (1, "")})
    for _ in range(3):                        # wrappers of wrappers, across files
        for p, tree in mods:
            names, aliases = _imported(tree)
            sinks = {**_PY_SINKS, **by_module[p.stem]}
            sinks.update({n: by_module[m][n] for n, m in names.items() if n in by_module.get(m, {})})
            by_module[p.stem].update(_py_wrappers(tree, sinks))
    found = []
    for p, tree in mods:
        names, aliases = _imported(tree)
        local = {**_PY_SINKS, **by_module[p.stem]}
        local.update({n: by_module[m][n] for n, m in names.items() if n in by_module.get(m, {})})
        owner = {n: m for fn, m in _methods(tree).items() for n in ast.walk(fn)}     # node -> the class it is in
        for c in ast.walk(tree):
            if not isinstance(c, ast.Call):
                continue
            f = c.func
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in aliases:
                sink = by_module.get(aliases[f.value.id], {}).get(f.attr) or (_PY_SINKS.get(f.attr) if f.attr == "bump" else None)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "self":
                sink = by_module[p.stem].get(f"{owner.get(c)}.{f.attr}")
            else:
                sink = local.get(_name(f)) if isinstance(f, ast.Name) else None
            if sink is None or len(c.args) <= sink[0]:
                continue
            idx, start = sink
            for text, whole in _word_parts(c.args[idx]):
                found.append((p.name, c.lineno, start + text, whole))
    return found


def test_every_word_a_python_counting_call_counts_is_registered():
    calls = _py_calls()
    assert len(calls) > 300, f"the walk found {len(calls)} counting calls: too few to mean anything"
    bad = [f"{f}:{line} {text!r}" for f, line, text, whole in calls
           if not (T.event_allowed(text) if whole else _registered_start(text))]
    assert not bad, "report words nobody registered (add them to their family in telemetry.py):\n" + "\n".join(bad)


def test_house_notices_count_only_their_listed_kinds():
    """count_house_notice builds its word from two parts (house_notice:<kind>:<result>): its callers' kinds are
    written out and on the list."""
    kinds = []
    for p, tree in _py_modules():
        for c in ast.walk(tree):
            if isinstance(c, ast.Call) and _name(c.func) == "count_house_notice" and len(c.args) >= 2:
                parts = _word_parts(c.args[1])
                assert parts and all(whole for _t, whole in parts), f"{p.name}:{c.lineno}: the kind is written out"
                kinds += [t for t, _w in parts]
    assert kinds and set(kinds) <= set(T.HOUSE_NOTICE_KINDS)


# ── the panel's JavaScript ──────────────────────────────────────────────────

_STR = r"""(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`[^`$]*`)"""
_KEYWORDS = {"if", "for", "while", "switch", "catch", "function", "return", "with", "else"}
# The panel's counting calls: telemetryEvent (and the panel's own _telemetryEvent), and a message sent straight to
# padspan_ha/telemetry_event (the Atlas page and the map do) whose `event` is the word.
_WS_SINK = "event:"
_WS_RE = r"""type\s*:\s*["']padspan_ha/telemetry_event["']\s*,\s*event\s*:\s*"""


def _js_arg_words(arg: str) -> list[tuple[str, bool]]:
    """(text, whole) for the words a call's argument (its source text) can be; [] when it is passed through."""
    arg = arg.strip()
    m = re.fullmatch(r"String\((.*)\)", arg, re.S)
    if m:
        arg = m.group(1).strip()
    # a ? "x" : "y", each branch on its own
    tern = re.fullmatch(rf"[^?\"'`]*\?\s*({_STR})\s*:\s*({_STR})\s*", arg, re.S)
    if tern:
        return [(tern.group(1)[1:-1], True), (tern.group(2)[1:-1], True)]
    m = re.match(rf"({_STR})(\s*\+)?", arg)
    if m and not (m.group(1).startswith("`") and "${" in m.group(1)):
        return [(m.group(1)[1:-1], not m.group(2) and m.end() == len(arg))]
    if arg.startswith("`") and "${" in arg:
        return [(arg[1:arg.index("${")], False)]
    return []


def _scan(src: str, at: int, stop: str) -> int:
    """Where the expression starting at `at` ends: at a closing bracket, or one of `stop`, outside any bracket or string."""
    depth, i, quote = 0, at, None
    while i < len(src):
        ch = src[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                return i
            depth -= 1
        elif ch in stop and depth == 0:
            return i
        i += 1
    return i


def _nth_arg(src: str, at: int, n: int) -> str:
    """The source text of a call's n-th argument, `at` just inside its opening parenthesis."""
    for _ in range(n):
        end = _scan(src, at, ",")
        if end >= len(src) or src[end] != ",":
            return ""
        at = end + 1
    return src[at:_scan(src, at, ",")]


def _js_defs(src: str) -> list[tuple[str, list[str], str, str]]:
    """(name, params, body, how) for each function in a file: how is "prop" for `name: (p) => ...` (handed to other
    files' code as a callback), else "local"."""
    out = []
    for m in re.finditer(r"(?:\b(?:const|let|var)\s+)?\b(\w+)\s*([:=])\s*(?:async\s*)?(?:\(([^()]*)\)|(\w+))\s*=>\s*", src):
        name, how, params = m.group(1), "prop" if m.group(2) == ":" else "local", (m.group(3) or m.group(4) or "")
        body_at = m.end()
        end = _scan(src, body_at + 1, "") + 1 if src[body_at:body_at + 1] == "{" else _scan(src, body_at, ",;\n")
        out.append((name, params, src[body_at:end], how))
    for m in re.finditer(r"(?:\bfunction\s+|^[ \t]*(?:async\s+)?)(\w+)\s*\(([^()]*)\)\s*\{", src, re.M):
        if m.group(1) in _KEYWORDS:
            continue
        end = _scan(src, m.end(), "")
        out.append((m.group(1), m.group(2), src[m.end():end], "local"))
    return [(n, [p.split("=")[0].strip() for p in ps.split(",") if re.fullmatch(r"\s*\w+\s*(=.*)?", p)], body, how)
            for n, ps, body, how in out]


def _sink_res(name: str) -> str:
    return _WS_RE if name == _WS_SINK else rf"\b{re.escape(name)}\s*(?:\?\.)?\s*\(\s*"


def _js_forwarders(files: dict[Path, str]) -> tuple[dict[Path, dict[str, tuple[int, str]]], dict[str, tuple[int, str]]]:
    """Each file's own names that hand an argument on to a counting call -> (which argument, the fixed start), called
    there by name; and the callbacks (`name: (p) => ...`) handed to other files' code, called as obj.name(...). A name
    that hands on with different starts in different places (a `count` callback for the Atlas, another for Energy) is
    no one's: its calls are passed through."""
    base = {"telemetryEvent": (0, ""), "_telemetryEvent": (0, ""), _WS_SINK: (0, "")}
    defs = {p: _js_defs(src) for p, src in files.items()}
    local: dict[Path, dict[str, tuple[int, str]]] = {p: dict(base) for p in files}
    props: dict[str, tuple[int, str]] = {}
    for _ in range(4):
        seen_local: dict[Path, dict[str, set]] = {p: {} for p in files}
        seen_props: dict[str, set] = {}
        for p in files:
            for name, params, body, how in defs[p]:
                if not params or name in base:
                    continue
                alias = {q: q for q in params}
                for m in re.finditer(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(?:String\(\s*)?(\w+)\b", body):
                    if m.group(2) in alias:
                        alias[m.group(1)] = alias[m.group(2)]
                fwd = None
                for sink, (idx, start), pre in ([(k, v, "") for k, v in local[p].items()]
                                                + [(k, v, r"\.") for k, v in props.items()]):
                    for m in re.finditer(pre + _sink_res(sink), body):
                        arg = re.sub(r"^String\((.*)\)$", r"\1", _nth_arg(body, m.end(), idx).strip(), flags=re.S).strip()
                        got = re.fullmatch(rf"(?:({_STR})\s*\+\s*)?(\w+)", arg)
                        if got and got.group(2) in alias:
                            fwd = (params.index(alias[got.group(2)]), start + (got.group(1)[1:-1] if got.group(1) else ""))
                            break
                    if fwd:
                        break
                if fwd:
                    (seen_props.setdefault(name, set()) if how == "prop"
                     else seen_local[p].setdefault(name, set())).add(fwd)
        local = {p: {**base, **{n: next(iter(f)) for n, f in seen_local[p].items() if len(f) == 1}} for p in files}
        props = {n: next(iter(f)) for n, f in seen_props.items() if len(f) == 1}
    return local, props


def _js_calls(www: Path = WWW) -> list[tuple[str, int, str, bool]]:
    files = {p: p.read_text(encoding="utf-8") for p in sorted(www.rglob("*.js")) if "vendor" not in p.parts}
    local, props = _js_forwarders(files)
    found = []
    for p, src in files.items():
        seen: set[int] = set()
        # A callback taken out of an options object ({ root, send }) is called by its bare name in that file.
        taken = {w.split(":")[0].split("=")[0].strip() for m in re.finditer(r"\(\s*\{([^(){}]*)\}\s*(?:=\s*\{\s*\})?\s*[,)]", src)
                 for w in m.group(1).split(",")}
        for name, (idx, start), pre in ([(k, v, "") for k, v in local[p].items()]
                                        + [(k, v, "" if k in taken else r"\.") for k, v in props.items()]):
            for m in re.finditer(pre + _sink_res(name), src):
                if m.start() in seen:
                    continue
                seen.add(m.start())
                for text, whole in _js_arg_words(_nth_arg(src, m.end(), idx)):
                    found.append((p.name, src.count("\n", 0, m.start()) + 1, start + text, whole))
    return found


def test_every_word_the_panel_counts_is_registered():
    calls = _js_calls()
    assert len(calls) > 150, f"the walk found {len(calls)} counting calls in the panel: too few to mean anything"
    bad = [f"{f}:{line} {text!r}" for f, line, text, whole in calls
           if not (T.event_allowed(text) if whole else _registered_start(text))]
    assert not bad, "words the panel counts that nobody registered (add them to their family in telemetry.py):\n" + "\n".join(bad)


@pytest.mark.parametrize("src, words", [
    ('ctx.actions.telemetryEvent("tab:maps")', [("tab:maps", True)]),
    ('this._telemetryEvent("tab:" + id)', [("tab:", False)]),
    ("ctx.actions.telemetryEvent?.(on ? 'a:on' : 'a:off')", [("a:on", True), ("a:off", True)]),
    ('const tel = (n) => { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(n); };\ntel("x:y");',
     [("x:y", True)]),
    ('const send = (w) => ctx.actions.telemetryEvent("tip:" + w);\nsend("z");', [("tip:", False), ("tip:z", True)]),
    ('function tel(ctx, name) { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(name); }\ntel(ctx, "a:b");',
     [("a:b", True)]),
    ('  _send(name){\n    const s = String(name);\n    this._ws({ type:"padspan_ha/telemetry_event", event:s });\n  }\n'
     '  go(){ this._send("w:x"); this._ws({ type:"padspan_ha/telemetry_event", event:"w:" + y }); }', [("w:", False), ("w:x", True)]),
    ('const o = { telemetry: (n) => A.telemetryEvent(n) };\nother.telemetry("p:q"); telemetry("not:counted");', [("p:q", True)]),
    ('start({ send: (w) => A.telemetryEvent(w) });\nfunction start({ root, send }) { send("c:d"); }', [("c:d", True)]),
], ids=["written", "built", "either", "forwarder", "forwarder-with-start", "second-argument", "method-and-message",
        "callback", "callback-taken-out"])
def test_the_panel_walk_reads_each_call_shape(tmp_path, src, words):
    """The walk itself, on the shapes the panel uses: each word found, as written or as a start."""
    (tmp_path / "x.js").write_text(src, encoding="utf-8")
    assert [(t, w) for _f, _l, t, w in _js_calls(tmp_path)] == words


# ── at run time ─────────────────────────────────────────────────────────────

def test_a_word_nobody_registered_is_noted_never_counted_and_never_sent():
    from tests.test_telemetry import _hass
    h = _hass()
    Q.reset()
    assert T.bump(h, "Nicole bedroom:entered") is False
    assert "Nicole bedroom:entered" not in (h.data[DOMAIN].get(T._DATA_COUNTERS) or {})
    assert Q.COUNTS["telemetry:unregistered_word"] == 1
    row = next(r for r in Q.listing() if r["site"] == "telemetry:unregistered_word")
    assert "Nicole bedroom:entered" in row["text"], "an administrator sees which word, in Diagnostics"
    payload = T.build_payload(h)
    assert payload["health"]["quiet_errors"]["telemetry:unregistered_word"] == 1
    assert "Nicole" not in json.dumps(payload), "the word itself never goes"
    T.assert_shareable(payload)
    # Off, the word is still noted (it is the code's mistake, not the house's choice); a registered word is not.
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    assert T.bump(h, "made_up_word") is False and T.bump(h, "tab:maps") is False
    assert Q.COUNTS["telemetry:unregistered_word"] == 2
