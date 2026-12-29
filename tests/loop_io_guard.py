# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Blocking calls on the event loop, caught as Home Assistant catches them in a house.

Home Assistant (homeassistant/block_async_io.py) wraps a list of blocking calls and, when one runs on the event loop's
thread from an integration, logs "Detected blocking call to <name> ... inside the event loop by custom integration
'padspan_ha' ... please create a bug report". Its test harness never turns that on (bootstrap does, a test's Home
Assistant does not), and even turned on it skips listdir, scandir, open, the Path reads and writes and import_module
whenever unittest is loaded, which pytest always does. So no test saw what a house logs (0.38.382: the report's
declaration listed PadSpan's folder on the event loop).

`on_the_loop()` watches the same calls in a test: each one made on the event loop's thread, while that loop runs,
from inside PadSpan's package, is noted with the PadSpan line that made it. Used by tests/ and tests_ha/ alike.
"""

from __future__ import annotations

import asyncio
import builtins
import functools
import glob
import importlib
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
_PREFIX = os.path.normcase(str(PACKAGE)) + os.sep

# What Home Assistant watches (block_async_io._BLOCKING_CALLS), less the network and certificate ones.
WATCHED = ((time, "sleep"), (glob, "glob"), (glob, "iglob"), (os, "walk"), (os, "listdir"), (os, "scandir"),
           (builtins, "open"), (importlib, "import_module"), (Path, "open"), (Path, "read_text"),
           (Path, "read_bytes"), (Path, "write_text"), (Path, "write_bytes"))


def _allowed(name: str, args: tuple) -> bool:
    """What Home Assistant lets through: a module already imported, a file under /proc."""
    if name == "import_module":
        return bool(args) and args[0] in sys.modules
    if name in ("open", "read_text", "read_bytes", "write_text", "write_bytes") and args:
        return str(args[0]).startswith("/proc")
    return False


def _padspan_line(frame) -> str | None:
    """The innermost PadSpan line on the stack ("report_schema.py:420"), None when PadSpan made no part of the call.
    Plain string work: nothing here may read a file."""
    while frame is not None:
        path = os.path.normcase(frame.f_code.co_filename)
        if path.startswith(_PREFIX):
            return f"{path[len(_PREFIX):]}:{frame.f_lineno}"
        frame = frame.f_back
    return None


@contextmanager
def on_the_loop(first_imports: bool = False) -> Iterator[list[str]]:
    """Inside: the list of PadSpan's blocking calls on the event loop ("listdir at report_schema.py:420"), each place
    once. Enter it on the loop's thread (an async test).

    first_imports: also each of PadSpan's modules imported for the first time on the loop by an import statement
    ("import energy at report_schema.py:439"). Home Assistant does not watch those (an import reads its files through
    importlib's own os and io), but it is disk on the event loop all the same; off by default, since a lazy import in
    a command is common and harmless once the module is loaded."""
    loop_thread = threading.get_ident()
    seen: list[str] = []
    depth = [0]

    def on_loop() -> bool:
        return threading.get_ident() == loop_thread and asyncio._get_running_loop() is not None

    def importer(real):
        @functools.wraps(real)
        def guarded(name, globals=None, locals=None, fromlist=(), level=0):
            if depth[0] or not on_loop():
                return real(name, globals, locals, fromlist, level)
            before = set(sys.modules)
            depth[0] += 1                                    # what this import imports in turn is its own doing
            try:
                return real(name, globals, locals, fromlist, level)
            finally:
                depth[0] -= 1
                where = _padspan_line(sys._getframe(1))
                for mod in sorted(set(sys.modules) - before):
                    path = os.path.normcase(str(getattr(sys.modules.get(mod), "__file__", None) or ""))
                    note = f"import {mod.rsplit('.', 1)[-1]} at {where}"
                    if where is not None and path.startswith(_PREFIX) and note not in seen:
                        seen.append(note)
        return guarded

    def guard(func, name):
        @functools.wraps(func)
        def guarded(*args, **kwargs):
            if on_loop() and not _allowed(name, args):
                where = _padspan_line(sys._getframe(1))
                if where is not None and f"{name} at {where}" not in seen:
                    seen.append(f"{name} at {where}")
            return func(*args, **kwargs)
        return guarded

    real = [(owner, name, getattr(owner, name)) for owner, name in WATCHED]
    real_import = builtins.__import__
    try:
        for owner, name, func in real:
            setattr(owner, name, guard(func, name))
        if first_imports:
            builtins.__import__ = importer(real_import)
        yield seen
    finally:
        builtins.__import__ = real_import
        for owner, name, func in real:
            setattr(owner, name, func)
