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
from pathlib import Path

from custom_components.padspan_ha import report_schema, telemetry

from tests.loop_io_guard import PACKAGE, on_the_loop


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


def _module_level_imports(name: str) -> set[str]:
    """The package's modules `name` imports when it is imported (its top-level statements, not its functions)."""
    tree = ast.parse((PACKAGE / f"{name}.py").read_text(encoding="utf-8"))
    found: set[str] = set()
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            found.update([node.module.split(".")[0]] if node.module else [a.name for a in node.names])
        elif isinstance(node, (ast.If, ast.Try)):
            stack.extend(ast.iter_child_nodes(node))
        elif isinstance(node, (ast.ExceptHandler,)):
            stack.extend(node.body)
    return {m for m in found if (PACKAGE / f"{m}.py").is_file()}


def test_report_schema_is_imported_with_the_integration() -> None:
    """Its module list is read at import, so it must be imported when Home Assistant imports the integration (in
    its executor), not first on the event loop by a later function's import."""
    seen, todo = set(), ["__init__"]
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(_module_level_imports(name) - seen)
    assert "report_schema" in seen
    assert Path(report_schema.__file__).parent == PACKAGE
