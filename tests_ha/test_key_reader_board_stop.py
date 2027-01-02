# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The key reader's board put back while Home Assistant stops, in a real Home Assistant (ws_key_reader.py).

Home Assistant's stop (core.async_stop) first runs its shutdown jobs and waits for them, up to 20 s, while every
integration still runs; only then does it fire homeassistant_stop. PadSpan's put-back is one of those jobs. From
homeassistant_stop on, ESPHome marks nothing unavailable (checked in Home Assistant 2024.8.0, 2025.6.0 and 2026.12.3:
esphome/manager.py on_disconnect, "if not hass.is_stopping"), so a board that restarts then is never seen to go and
come back. The main suite stands in for that stop (tests/test_key_reader_boards.py _Board.stop); here it is Home
Assistant's own: a board armed when the stop begins is put back in the stop's first stage, its profile and then its
advertising; a put-back already running when the stop begins (the owner left Add a phone a moment before, the board
restarting into its own profile) still gets the board's advertising back off; and the stop is not held past
BOARD_STOP_S by a board that does not come back.

The board is a made-up irk-capture ESP32: its entities in Home Assistant's registries under irk-capture's names, its
states set here, and its select, switch and button answered by services this test registers (a profile change
restarts it: every entity unavailable, then back with advertising on, as its start_on_boot does; while Home
Assistant stops, its states kept as they are, as ESPHome keeps them then).
"""

from __future__ import annotations

import asyncio

from homeassistant.core import CoreState
from pytest_homeassistant.common import MockConfigEntry

from custom_components.padspan_ha import ws_key_reader as KR

from .conftest import DOMAIN, call

ROLES = (  # role, domain, irk-capture's own name, first state
    ("irk", "sensor", "IRK", "unknown"),
    ("status", "sensor", "Status", "advertising"),
    ("advertising", "switch", "BLE Advertising", "off"),
    ("profile", "select", "BLE Profile", "Keyboard"),
    ("refresh", "button", "Refresh BLE Identity", "unknown"),
    ("ble_name", "text", "BLE Device Name", "IRK HR 7F3A"),
)


class _Board:
    """The made-up board: its entities, and the calls it got with Home Assistant's state at each."""

    def __init__(self, hass) -> None:
        from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
        self.hass, self.calls, self.comes_back, self.names, self.saved = hass, [], True, 0, {}
        esphome = MockConfigEntry(domain="esphome", title="irk-capture-hall", data={})
        esphome.add_to_hass(hass)
        dev = dr.async_get(hass).async_get_or_create(config_entry_id=esphome.entry_id,
                                                      identifiers={("esphome", "irk-capture-hall")},
                                                      name="irk-capture-hall")
        self.board_id = dev.id
        reg = er.async_get(hass)
        self.ents = {}
        for role, domain, original, state in ROLES:
            entry = reg.async_get_or_create(domain, "esphome", f"irk-capture-hall-{role}", config_entry=esphome,
                                            device_id=dev.id, original_name=original)
            self.ents[role] = entry.entity_id
            hass.states.async_set(entry.entity_id, state,
                                  {"options": ["Heart Sensor", "Keyboard"]} if role == "profile" else {})
        for domain, service in (("select", "select_option"), ("switch", "turn_on"), ("switch", "turn_off"),
                                ("button", "press")):
            hass.services.async_register(domain, service, self._service)

    def state(self, role: str) -> str:
        return self.hass.states.get(self.ents[role]).state

    def put(self, role: str, state: str) -> None:
        self.hass.states.async_set(self.ents[role], state, self.hass.states.get(self.ents[role]).attributes)

    async def _service(self, service_call) -> None:
        eid = service_call.data["entity_id"]
        self.calls.append((service_call.domain, service_call.service, dict(service_call.data), self.hass.state))
        if service_call.service == "turn_on":
            self.put("advertising", "on")
        elif service_call.service == "turn_off":
            self.put("advertising", "off")
        elif service_call.service == "press":
            self.names += 1
            self.hass.loop.call_soon(self.put, "ble_name", f"IRK HR 7F3{chr(65 + self.names)}")
        elif service_call.service == "select_option":
            assert eid == self.ents["profile"]
            self.put("profile", service_call.data["option"])
            self.hass.loop.call_soon(self.restart)

    def restart(self) -> None:
        for role, *_rest in ROLES:
            if self.state(role) != "unavailable":
                self.saved[role] = self.state(role)
            if not self.hass.is_stopping:         # as ESPHome: nothing marked unavailable while Home Assistant stops
                self.put(role, "unavailable")
        if self.comes_back:
            self.hass.loop.call_later(0.05, self.back)

    def back(self) -> None:
        for role, *_rest in ROLES:              # the Status last: what PadSpan waits on
            self.put(role, {"advertising": "on", "status": "advertising"}.get(role) or self.saved.get(role, "unknown"))

    def did(self) -> list[tuple[str, str]]:
        return [(d, s) for d, s, _data, _when in self.calls]


async def _until(check, seconds: float = 15) -> None:
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.02)


async def _row(admin, board_id: str) -> dict:
    st = await call(admin, {"type": f"{DOMAIN}/key_reader_state"})
    assert st["success"], st
    return next(b for b in st["result"]["boards"] if b["board_id"] == board_id)


async def _armed_then_left(hass, admin) -> _Board:
    """Armed with the board (Heart Sensor chosen, its restart, a new identity), then left while the board restarts
    into its own profile: the put-back is running."""
    board = _Board(hass)
    armed = await call(admin, {"type": f"{DOMAIN}/key_reader_arm", "board_id": board.board_id, "minutes": 5})
    assert armed["success"], armed
    await _until(lambda: board.did()[-1:] == [("button", "press")])
    assert board.did() == [("select", "select_option"), ("button", "press")]
    assert board.calls[0][2]["option"] == "Heart Sensor"
    board.comes_back = False
    left = await call(admin, {"type": f"{DOMAIN}/key_reader_disarm"})
    assert left["success"], left
    await _until(lambda: board.state("status") == "unavailable")
    assert board.did()[2:] == [("select", "select_option")] and board.calls[2][2]["option"] == "Keyboard"
    row = await _row(admin, board.board_id)
    assert (row["status"], row["online"]) == ("restarting", True)
    await admin.close()                       # the panel gone too: its connection's heartbeat outlives no stop
    await asyncio.sleep(0.05)
    return board


async def test_a_board_armed_as_home_assistant_stops_is_put_back_in_its_first_stage(hass, padspan, admin, monkeypatch):
    monkeypatch.setattr(KR, "BOARD_STOP_S", 5)
    board = _Board(hass)
    armed = await call(admin, {"type": f"{DOMAIN}/key_reader_arm", "board_id": board.board_id, "minutes": 5})
    assert armed["success"], armed
    await _until(lambda: board.did()[-1:] == [("button", "press")])
    await admin.close()
    await asyncio.sleep(0.05)
    loop = asyncio.get_running_loop()
    started = loop.time()
    async with asyncio.timeout(30):
        await hass.async_stop()
    assert loop.time() - started < 4, "the put-back waited for a restart it could not see"
    assert board.did()[2:] == [("select", "select_option"), ("switch", "turn_off")]
    assert board.calls[2][2]["option"] == "Keyboard"
    # Both before homeassistant_stop: Home Assistant is still running then, in its stop's first stage.
    assert [when for *_rest, when in board.calls[2:]] == [CoreState.running, CoreState.running]
    assert board.state("profile") == "Keyboard" and board.state("advertising") == "off"


async def test_home_assistants_stop_waits_for_a_put_back_already_running(hass, padspan, admin):
    board = await _armed_then_left(hass, admin)
    stopping = asyncio.ensure_future(hass.async_stop())         # not a task Home Assistant keeps
    await asyncio.sleep(0.3)
    # Held in its first stage, its shutdown jobs, before homeassistant_stop.
    assert not stopping.done(), "Home Assistant's stop did not wait for the put-back"
    assert hass.state is CoreState.running
    board.back()                                                    # back in Keyboard, advertising on
    async with asyncio.timeout(30):
        await stopping
    assert board.did()[3:] == [("switch", "turn_off")]
    assert board.calls[3][3] is CoreState.running                   # in the stop's first stage, waited for
    assert board.state("profile") == "Keyboard" and board.state("advertising") == "off"


async def test_home_assistants_stop_is_not_held_past_its_seconds_by_a_board_that_does_not_come_back(
        hass, padspan, admin, monkeypatch, caplog):
    monkeypatch.setattr(KR, "BOARD_STOP_S", 1)
    board = await _armed_then_left(hass, admin)
    loop = asyncio.get_running_loop()
    started = loop.time()
    async with asyncio.timeout(30):
        await hass.async_stop()
    assert loop.time() - started < 10
    assert board.did()[3:] == []
    assert "Home Assistant stopped before the board irk-capture-hall was put back" in caplog.text
