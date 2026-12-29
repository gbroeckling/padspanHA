# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The usage report's declaration is built on the event loop without a blocking call.

0.38.382 listed PadSpan's folder (pkgutil.iter_modules) the first time the report was pruned after a start, on the
event loop, and Home Assistant logged "Detected blocking call to listdir ... please create a bug report" in every
house with the report on. The module names are now listed when report_schema is imported, which Home Assistant does
in its executor with the rest of the integration. tests_ha/test_report_on_the_loop.py holds the same in a real Home
Assistant.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

from custom_components.padspan_ha import report_schema, telemetry

from tests.loop_io_guard import PACKAGE, on_the_loop

ROOT = PACKAGE.parents[1]


async def test_building_the_declaration_reads_nothing_on_the_loop() -> None:
    with on_the_loop() as blocking:
        report_schema.declaration.cache_clear()       # as after a start
        every_part = list(report_schema.declaration().paths(""))    # every Lazy part built
        kept, _left = telemetry.make_shareable({"errors": {"WARNING:telemetry": 2, "ERROR:__init__": 1}})
    assert every_part
    assert kept == {"errors": {"WARNING:telemetry": 2, "ERROR:__init__": 1}}
    assert blocking == [], blocking


def test_the_log_words_are_padspan_s_modules() -> None:
    """The listing moved, the words did not: a module of the package or the package's own logger, never another."""
    words = report_schema._log_words()
    for module in ("telemetry", "report_schema", "ws_common", "robot_home", "__init__"):
        assert words.fits(f"WARNING:{module}"), module
    for bad in ("WARNING:not_a_padspan_module", "INFO:telemetry", "telemetry", "WARNING:"):
        assert not words.fits(bad), bad
    on_disk = {p.stem[:32] for p in PACKAGE.glob("*.py") if p.stem != "__init__"}
    assert on_disk <= report_schema._MODULES


# A new Python, as a house's Home Assistant starts: the suite's Home Assistant stubs, PadSpan imported as Home Assistant
# imports it (in its executor), then setup's own build of the declaration (or none: "cold"), then the report's first
# build and prune on a running event loop under the guard. Its last line: what it found, as JSON.
_FRESH = """
import asyncio, json, sys
import tests.conftest
import custom_components.padspan_ha
loaded = "custom_components.padspan_ha.report_schema" in sys.modules
from custom_components.padspan_ha import report_schema, telemetry
from tests.loop_io_guard import on_the_loop

async def main(warm):
    if warm:
        await asyncio.get_running_loop().run_in_executor(None, report_schema.build_all)
    with on_the_loop(first_imports=True) as seen:
        list(report_schema.declaration().paths(""))
        telemetry.make_shareable({"errors": {"WARNING:telemetry": 2}})
    print(json.dumps({"loaded": loaded, "seen": seen}))
asyncio.run(main(sys.argv[1] == "warm"))
"""


def _fresh(mode: str) -> dict:
    out = subprocess.run([sys.executable, "-c", _FRESH, mode], cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_report_schema_is_imported_with_the_integration() -> None:
    """Its module list is read at import, so it must be imported when Home Assistant imports the integration (in
    its executor), not first on the event loop by a later function's import. Read at run time in a new Python, so
    an import only a type checker sees (review of 0.38.383, C2) is never taken for one."""
    assert _fresh("cold")["loaded"] is True
    assert Path(report_schema.__file__).parent == PACKAGE


def test_a_first_build_on_the_loop_imports_modules_and_the_guard_sees_it() -> None:
    """Review of 0.38.383, C3: the declaration's Lazy parts import the modules their words live in, so its first build
    on the event loop imports them there (disk on the loop, though Home Assistant does not log it)."""
    seen = _fresh("cold")["seen"]
    assert seen and all(s.startswith("import ") and " at report_schema.py:" in s for s in seen), seen


def test_built_at_setup_the_report_imports_nothing_on_the_loop() -> None:
    """Setup builds the whole declaration once in the executor (report_schema.build_all), so the report's first
    build and prune on the loop imports nothing and reads nothing."""
    assert _fresh("warm")["seen"] == []


def test_setup_builds_the_declaration_in_the_executor() -> None:
    """async_setup_entry awaits report_schema.build_all through Home Assistant's executor, before the report is set up."""
    tree = ast.parse((PACKAGE / "__init__.py").read_text(encoding="utf-8"))
    setup = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "async_setup_entry")
    calls = [n.value for n in ast.walk(setup) if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)]
    built = [c for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr == "async_add_executor_job"
             and c.args and isinstance(c.args[0], ast.Name) and c.args[0].id == "build_all"]
    telemetry_at = next(n.lineno for n in ast.walk(setup) if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Name) and n.func.id == "async_setup_telemetry")
    assert built and built[0].lineno < telemetry_at
