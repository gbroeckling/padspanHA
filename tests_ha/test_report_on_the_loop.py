# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The usage report is built on Home Assistant's event loop without a blocking call.

0.38.382 listed PadSpan's own folder there the first time a report was built after a start (report_schema's words
for the log counts), so every house with the report on logged "Detected blocking call to listdir ... please create
a bug report". This harness never shows that line: Home Assistant's own watch is off in tests and skips listdir
there (tests/loop_io_guard.py says why), so the test watches the same calls itself, around the Preview's websocket
command and the daily send, both on the real loop.
"""

from __future__ import annotations

from tests.loop_io_guard import on_the_loop

from .conftest import call


async def test_the_report_is_built_without_a_blocking_call(hass, padspan, admin, everything_on, network):
    from custom_components.padspan_ha import report_schema, telemetry  # noqa: PLC0415

    assert telemetry.enabled(hass)
    with on_the_loop() as blocking:
        # As after a start: the declaration not built yet (an earlier test in this process may have built it).
        report_schema.declaration.cache_clear()
        reply = await call(admin, {"type": "padspan_ha/telemetry_preview"})
        report_schema.declaration.cache_clear()
        sent = await telemetry.send_now(hass, force=True)
        await hass.async_block_till_done()
    assert reply["success"], reply
    # Built and checked: only the network, blocked in tests, kept it from going.
    assert sent["reason"] == "network", sent
    assert any(t.startswith("POST ") for t in network), network
    assert blocking == [], f"PadSpan blocked Home Assistant's event loop: {blocking}"
