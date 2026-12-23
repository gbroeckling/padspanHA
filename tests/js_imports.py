# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The panel's imports, read off its JavaScript (shared by tests/test_first_open.py and the tests that pin an import).

  * imports_at_load(src): the argument of every import( that runs as its module runs: outside any { } (a
    function's body, an object), not in a `const f = (...) =>` declaration and not a failed import's fallback
    (`.catch(() => import(...))`, run only if the one before it failed). Strings, template literals, comments and
    regular expressions are read only far enough to skip them, and the brackets between them.
  * heals(src): each panel module a 3D file asks for under the page's stamp and again, if that failed, under the
    file's own address (lights_map.js _laQ), as (the first import's argument, the fallback's).
  * loads_at_start(entry): every file `entry` loads as it starts, itself first, nearest first.
  * together(page): each `const [...] = await Promise.all([...])` of the page's own imports (graphics review
    item 9: started together, not one after another), as (name or pattern, the import, the file it names).
  * exports(path): the names a module exports.
"""

from __future__ import annotations

import re
from pathlib import Path

WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)

# A panel module asked for under the page's stamp, and under the 3D file's own address if that failed:
# import(`./x.js${_shared}`).catch(() => import(`./x.js${<own query>}`)), the same file both times (heals).
HEAL = re.compile(r"import\(\s*(`(\./[\w./-]+\.js)\$\{_shared\}`)\s*\)\s*\.catch\(\(\) => import\(\s*(`(\./[\w./-]+\.js)\$\{[^`]*\}`)\s*\)\)")
_FALLBACK = re.compile(r"\.catch\(\s*\(\s*\)\s*=>\s*$")


def heals(src: str) -> list[tuple[str, str]]:
    """(the import under the page's stamp, its fallback under the file's own address) for each heal in `src`."""
    return [(m.group(1), m.group(3)) for m in HEAL.finditer(src) if m.group(2) == m.group(4)]


_KW = {"return", "typeof", "case", "in", "of", "new", "delete", "void", "throw", "instanceof", "else", "do", "await", "yield"}
_FN_DECL = re.compile(r"^(?:export\s+)?(?:const|let|var)\s+[\w$]+\s*=\s*(?:async\s+)?(?:\([^)]*\)\s*=>|[\w$]+\s*=>|function\b)")


def _template_body(src: str, i: int, stack: list[str]) -> int:
    """From inside a template literal at i: to its closing backtick (popped) or into a ${ (pushed). → next index."""
    n = len(src)
    while i < n:
        if src[i] == "\\":
            i += 2
            continue
        if src[i] == "`":
            stack.pop()
            return i + 1
        if src.startswith("${", i):
            stack.append("${")
            return i + 2
        i += 1
    return i


def imports_at_load(src: str) -> list[str]:
    """The argument of every import( in `src` that runs as the module runs (see the header)."""
    out: list[str] = []
    i, n, stack, stmt, prev = 0, len(src), [], 0, ""
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "'\"":
            i += 1
            while i < n and src[i] != c:
                i += 2 if src[i] == "\\" else 1
            i, prev = i + 1, "a"
            continue
        if c == "`":
            stack.append("`")
            i, prev = _template_body(src, i + 1, stack), "a"
            continue
        if c == "/":
            if prev == "" or prev in "(,=:[!&|?{};+-*%<>~^" or prev in _KW:     # a regular expression
                i, cls = i + 1, False
                while i < n and src[i] != "\n":
                    if src[i] == "\\":
                        i += 2
                        continue
                    if src[i] == "[":
                        cls = True
                    elif src[i] == "]":
                        cls = False
                    elif src[i] == "/" and not cls:
                        break
                    i += 1
                i += 1
                while i < n and src[i].isalnum():
                    i += 1
                prev = "a"
                continue
            prev, i = "/", i + 1
            continue
        if c in "([{":
            stack.append(c)
            prev, i = c, i + 1
            continue
        if c in ")]}":
            if c == "}" and stack and stack[-1] == "${":
                stack.pop()
                i, prev = _template_body(src, i + 1, stack), "a"
                continue
            if stack:
                stack.pop()
            prev, i = c, i + 1
            if c == "}" and not stack:
                stmt = i
            continue
        if c == ";" and not stack:
            stmt, prev, i = i + 1, ";", i + 1
            continue
        if c.isalpha() or c in "_$":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            word = src[i:j]
            if word == "import" and (i == 0 or src[i - 1] not in ".$"):
                k = j
                while k < n and src[k] in " \t\r\n":
                    k += 1
                if k < n and src[k] == "(" and "{" not in stack and "`" not in stack \
                        and not _FN_DECL.match(COMMENTS.sub("", src[stmt:i]).strip()) \
                        and not _FALLBACK.search(src[max(0, i - 40):i]):
                    d, m = 1, k + 1
                    while m < n and d:
                        d += (src[m] == "(") - (src[m] == ")")
                        m += 1
                    out.append(src[k + 1:m - 1].strip())
            prev, i = word, j
            continue
        if not c.isspace():
            prev = c
        i += 1
    return out


def target(importer: Path, arg: str) -> Path | None:
    """The file an import's argument names (a literal path, relative), or None (a path made at run time)."""
    m = re.match(r"[`'\"](\.{1,2}/[^`'\"$?]+\.m?js)", arg)
    return (importer.parent / m.group(1)).resolve() if m else None


def rel(p: Path) -> str:
    return p.relative_to(WWW.resolve()).as_posix()


def loads_at_start(entry: str) -> list[str]:
    """Every file `entry` loads as it starts, itself first, nearest first (the import tree, breadth first)."""
    order: list[str] = []
    todo, seen = [(WWW / entry).resolve()], set()
    while todo:
        f = todo.pop(0)
        if f in seen or not f.is_file():
            continue
        seen.add(f)
        order.append(rel(f))
        if "vendor" in f.parts:
            continue                       # three.js is one file
        todo += [t for t in (target(f, a) for a in imports_at_load(f.read_text(encoding="utf-8"))) if t and t not in seen]
    return order


def split_top(s: str) -> list[str]:
    """`s` split at its top-level commas (none inside brackets, strings or templates); comments dropped."""
    s = COMMENTS.sub("", s)
    parts, depth, cur, quote = [], 0, "", ""
    for ch in s:
        if quote:
            cur += ch
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def exports(path: Path) -> set[str]:
    """The names `path` exports (export function / class / const, export const { a } =, export { a as b })."""
    src = path.read_text(encoding="utf-8")
    names = set(re.findall(r"^[ \t]*export\s+(?:async\s+)?(?:function\*?|class|const|let|var)\s+([\w$]+)", src, re.M))
    for rest in re.findall(r"^[ \t]*export\s+(?:const|let|var)\s+([\w$].*)$", src, re.M):   # export const A = 1, B = 2
        names.update(re.findall(r"(?:^|,\s*)([\w$]+)\s*=", rest))
    for group in (re.findall(r"^[ \t]*export\s+(?:const|let|var)\s+\{([^}]*)\}", src, re.M)
                  + re.findall(r"^[ \t]*export\s*\{([^}]*)\}", src, re.M)):
        for part in group.split(","):
            part = part.strip()
            if part:
                names.add(re.split(r"\s+as\s+|\s*:\s*", part)[-1].strip())
    return names


def together(page: str) -> list[tuple[str, str, Path]]:
    """Each `await Promise.all([...])` of `page`'s own imports: (pattern element, import, file imported), in order."""
    path = WWW / page
    src = path.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"^const \[\n(.*?)\n\] = await Promise\.all\(\[\n(.*?)\n\]\);", src, re.S | re.M):
        pats, imps = split_top(m.group(1)), split_top(m.group(2))
        assert len(pats) == len(imps), f"{page}: {len(pats)} names for {len(imps)} imports in one Promise.all"
        for pat, imp in zip(pats, imps):
            assert imp.startswith("import("), f"{page}: not an import in the list: {imp[:80]}"
            t = target(path, imp[len("import("):])
            assert t is not None and t.is_file(), f"{page}: {imp[:80]}"
            out.append((pat, imp, t))
    return out
