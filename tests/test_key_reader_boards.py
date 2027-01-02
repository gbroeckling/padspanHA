# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""An irk-capture ESP32 as the key reader, and a key pasted from anywhere (ws_key_reader.py, 2026-12-29: the owner's
picks "Key reader in Add a phone" and "PadSpan looks after the board").

key_reader_state lists every irk-capture board in Home Assistant (boards); key_reader_arm with a board_id readies that
board in the background (BLE Profile to Heart Sensor and the wait through its reboot, advertising on when it was off,
Refresh BLE Identity), watches its Status and IRK entities, offers each key it captures by the one offer function
irk_offer uses, presses Refresh BLE Identity after each phone, and on disarm (Disarm, the timer, PadSpan unloading)
puts back what it changed. irk_offer_text offers a pasted key: hex as written, base64 and the Mac's Keychain text
byte-reversed as Home Assistant reads them (ws_irk.best_key_reading). Made-up keys only; the key is in no answer, no
event and no log line."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import logging
import pathlib
from types import SimpleNamespace

import pytest
import voluptuous as vol

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_irk, ws_key_reader as KR
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_key_reader import _KEY, _OTHER, _SECRETS, _ws, rig  # noqa: F401  (rig: a fixture)

_CC = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
_DEV = "0a1b2c3d4e5f60718293a4b5c6d7e8f9"           # a made-up Home Assistant device id
# A made-up key, as the Mac's Keychain holds it (its Remote IRK, base64 of the bytes as stored): Home Assistant reads
# it reversed, so the key PadSpan offers is these bytes reversed.
_MAC_BYTES = bytes.fromhex("0f1e2d3c4b5a69788796a5b4c3d2e1f0")
_MAC_HEX = _MAC_BYTES[::-1].hex()
_MAC_B64 = base64.b64encode(_MAC_BYTES).decode()
_MAC_TEXT = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
\t<key>Local IRK</key>
\t<data>
\tAAECAwQFBgcICQoLDA0ODw==
\t</data>
\t<key>Remote IRK</key>
\t<data>
\t{_MAC_B64[:12]}
\t{_MAC_B64[12:]}
\t</data>
</dict>
</plist>"""
_ALL_SECRETS = (*_SECRETS, _MAC_HEX, _MAC_BYTES.hex(), _MAC_B64, _MAC_B64[:12], _MAC_B64[12:])


def _none_of_the_keys_in(*things) -> None:
    text = json.dumps(things, default=repr).lower()
    for s in _ALL_SECRETS:
        assert s.lower() not in text

_ENTS = {   # role: (entity id, original name), as irk-capture 1.8.2's base package names them
    "irk": ("sensor.irk_capture_hall_irk", "IRK"),
    "status": ("sensor.irk_capture_hall_status", "Status"),
    "advertising": ("switch.irk_capture_hall_ble_advertising", "BLE Advertising"),
    "profile": ("select.irk_capture_hall_ble_profile", "BLE Profile"),
    "refresh": ("button.irk_capture_hall_refresh_ble_identity", "Refresh BLE Identity"),
    "ble_name": ("text.irk_capture_hall_ble_device_name", "BLE Device Name"),
}


def _eid(role: str) -> str:
    return _ENTS[role][0]


class _Board:
    """One irk-capture board in the rig's Home Assistant: its registry entries, its states, the state-change listeners
    PadSpan holds on them, and the service calls it gets (a profile change reboots it: every entity unavailable, then
    back, advertising on as start_on_boot turns it on). As Home Assistant does, a call to an entity that is unavailable
    or not there is dropped without a word (`dropped`). `hold`: an Event a Refresh BLE Identity press waits for; a press
    cancelled while it waits is noted in `cancelled`. Tasks are kept as Home Assistant keeps them (`tracked`: its
    async_create_task; `background`: its async_create_background_task), its shutdown jobs too (`jobs`: its
    async_add_shutdown_job, one list for the rig, PadSpan's own job added as its start adds it), and stop() runs its
    stop as core.async_stop does. While Home Assistant stops (`stopping`:
    from homeassistant_stop on), a board that restarts is marked unavailable no more and its states come back unchanged,
    as ESPHome does then (`when`: whether Home Assistant was stopping at each call)."""

    def __init__(self, rig, monkeypatch, *, profile="Keyboard", advertising="off", status="advertising",
                 irk="unknown", missing=(), comes_back=True, renames=True) -> None:
        self.rig, self.calls, self.listeners, self.fail = rig, [], [], set()
        self.comes_back, self.renames, self.names = comes_back, renames, 0
        self.missing, self.saved, self.dropped, self.stop_listeners, self.hold = set(missing), {}, [], [], None
        self.cancelled, self.tracked, self.background, self.stopping, self.when = [], set(), set(), False, []
        if not hasattr(rig, "shutdown_jobs"):
            rig.shutdown_jobs = []
        self.jobs = rig.shutdown_jobs
        rig.reg.entities = {}
        for role, (eid, original) in _ENTS.items():
            if role in missing:
                continue
            rig.reg.entities[eid] = SimpleNamespace(entity_id=eid, device_id=_DEV, platform="esphome",
                                                    original_name=original)
        devices = {_DEV: SimpleNamespace(name="irk-capture-hall", name_by_user="Hall key reader")}
        from homeassistant.helpers import device_registry as dr_mod
        monkeypatch.setattr(dr_mod, "async_get", lambda h: SimpleNamespace(async_get=devices.get), raising=False)
        for role, value in (("irk", irk), ("status", status), ("advertising", advertising), ("profile", profile),
                            ("refresh", "unknown"), ("ble_name", "IRK HR 7F3A")):
            if role not in missing:
                self.put(_eid(role), value, fire=False)
        if "profile" not in missing:
            rig.states[_eid("profile")].attributes = {"options": ["Heart Sensor", "Keyboard"]}

        def _track(hass, eids, cb):
            entry = [list(eids), cb]
            self.listeners.append(entry)
            return lambda: self.listeners.remove(entry)
        monkeypatch.setattr(KR, "_track", _track)
        monkeypatch.setattr(KR, "BOARD_RESTART_S", 0.2)
        monkeypatch.setattr(KR, "BOARD_NAME_S", 0.2)
        def _kept(where):
            def _create(coro, name=None, **kw):
                task = asyncio.get_running_loop().create_task(coro)
                kept = getattr(self, where)                      # the set as it is now (stop() starts a new one)
                kept.add(task)
                task.add_done_callback(kept.discard)
                return task
            return _create
        rig.hass.async_create_background_task = _kept("background")
        rig.hass.async_create_task = _kept("tracked")

        def _listen_once(event, cb):
            entry = (event, cb)
            self.stop_listeners.append(entry)
            return lambda: self.stop_listeners.remove(entry)
        rig.hass.bus.async_listen_once = _listen_once
        monkeypatch.setattr(KR, "HassJob", lambda target, name=None: SimpleNamespace(target=target, name=name), raising=False)

        def _add_job(job, *args):
            entry = (job, args)
            self.jobs.append(entry)
            return lambda: self.jobs.remove(entry)        # as Home Assistant's: taken off twice, it raises
        rig.hass.async_add_shutdown_job = _add_job
        getattr(KR, "async_setup_key_reader", lambda h: None)(rig.hass)     # PadSpan's start

        async def _service(domain, service, data, blocking=False, **kw):
            assert blocking is True
            st = rig.states.get(data["entity_id"])
            if st is None or st.state == "unavailable":           # Home Assistant: only available entities are called
                self.dropped.append((domain, service, data["entity_id"]))
                return
            self.calls.append((domain, service, data["entity_id"], {k: v for k, v in data.items() if k != "entity_id"}))
            self.when.append(self.stopping)
            if (domain, service) == ("button", "press") and self.hold is not None:
                try:
                    await self.hold.wait()
                except asyncio.CancelledError:
                    self.cancelled.append((domain, service))
                    raise
            if (domain, service) in self.fail:
                raise RuntimeError("the board did not answer")
            if (domain, service) == ("switch", "turn_on"):
                self.put(data["entity_id"], "on")
            elif (domain, service) == ("switch", "turn_off"):
                self.put(data["entity_id"], "off")
            elif (domain, service) == ("button", "press") and self.renames:
                self.names += 1                           # a new identity, a new name: "IRK HR 7F3B", "IRK HR 7F3C"…
                asyncio.get_running_loop().call_soon(self.put, _eid("ble_name"), f"IRK HR 7F3{chr(65 + self.names)}")
            elif (domain, service) == ("select", "select_option"):
                self.put(data["entity_id"], data["option"])
                asyncio.get_running_loop().call_soon(self.reboot)
        rig.hass.services.async_call = _service

    def put(self, eid, state, fire=True) -> None:
        old = self.rig.states.get(eid)
        new = SimpleNamespace(entity_id=eid, state=state, attributes=dict(getattr(old, "attributes", {}) or {}),
                              last_changed=dt.datetime(2026, 12, 29, 18, 5, 7, 123456, tzinfo=dt.timezone.utc))
        self.rig.states[eid] = new
        if fire:
            for eids, cb in list(self.listeners):
                if eid in eids:
                    cb(SimpleNamespace(data={"entity_id": eid, "old_state": old, "new_state": new}))

    def _roles(self) -> list[str]:
        return [r for r in ("irk", "profile", "refresh", "ble_name", "advertising", "status") if r not in self.missing]

    def reboot(self) -> None:
        for role in self._roles():
            if self.rig.states[_eid(role)].state != "unavailable":
                self.saved[role] = self.rig.states[_eid(role)].state
            if not self.stopping:                 # ESPHome marks nothing unavailable while Home Assistant stops
                self.put(_eid(role), "unavailable")
        if self.comes_back:
            asyncio.get_running_loop().call_soon(self.back)

    def back(self) -> None:
        for role in self._roles():                # the Status last: what PadSpan waits on
            state = {"advertising": "on", "status": "advertising"}.get(role) or self.saved.get(role, "unknown")
            if not (self.stopping and self.rig.states[_eid(role)].state == state):   # a state unchanged: no event
                self.put(_eid(role), state)

    def did(self) -> list[tuple[str, str]]:
        return [(d, s) for d, s, _e, _x in self.calls]

    async def stop(self, budget: float = 100, first: float = 20) -> bool:
        """Home Assistant stopping, as core.async_stop runs it (checked in Home Assistant 2024.8.0 and 2026.12.3): its
        shutdown jobs are run one after another from its own list, each a coroutine started at once (create_eager_task),
        and waited for together, up to `first` (STOPPING_STAGE_SHUTDOWN_TIMEOUT, 20 s); then the tasks running are set
        aside, not waited for; background tasks are cancelled; it is stopping (ESPHome then marks nothing unavailable)
        and homeassistant_stop is fired (its once listeners then gone); every task made since is waited for
        (async_block_till_done), up to `budget` (STOP_STAGE_SHUTDOWN_TIMEOUT, 100 s); after the final writes, what was
        set aside and still runs is cancelled. Whether both waits ended within their time."""
        loop, jobs = asyncio.get_running_loop(), []
        for job, args in self.jobs:               # Home Assistant's own list, as it is as each job runs
            result = job.target(*args)
            if asyncio.iscoroutine(result):
                jobs.append(asyncio.Task(result, loop=loop, eager_start=True))
        within = True
        try:
            async with asyncio.timeout(first):
                if jobs:
                    await asyncio.gather(*jobs, return_exceptions=True)
        except TimeoutError:
            within = False
        aside, self.tracked = self.tracked, set()
        for task in list(self.background):
            task.cancel()
        self.stopping = True
        heard, self.stop_listeners[:] = [cb for e, cb in self.stop_listeners if e == "homeassistant_stop"], []
        for cb in heard:
            cb(SimpleNamespace(data={}))
        try:
            async with asyncio.timeout(budget):
                while self.tracked:
                    await asyncio.wait(set(self.tracked))
        except TimeoutError:
            within = False
        for task in list(aside):
            task.cancel()
        await _settle()
        return within


async def _settle(rounds: int = 30) -> None:
    for _ in range(rounds):
        await asyncio.sleep(0)


async def _arm(rig, **msg):
    c = await _ws(KR.ws_key_reader_arm, rig.hass, **msg)
    await _settle()
    return c


def _on(rig) -> None:
    rig.hass.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True


def _counted(rig) -> dict:
    return {k: v for k, v in (rig.hass.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items()  # noqa: SLF001
            if k.startswith("key_reader:")}


async def _state(rig) -> dict:
    return (await _ws(KR.ws_key_reader_state, rig.hass)).result


# ── the boards ──────────────────────────────────────────────────────────────

async def test_key_reader_state_lists_each_board_and_never_its_key(rig, monkeypatch):
    _Board(rig, monkeypatch, irk=_KEY)
    st = await _state(rig)
    assert st["boards"] == [{"board_id": _DEV, "name": "Hall key reader", "ble_name": "IRK HR 7F3A", "online": True,
                             "status": "advertising", "profile": "Keyboard", "advertising": False, "preparing": False,
                             "offline_since": None, "problem": None, "result": None}]
    _none_of_the_keys_in(st)


async def test_an_offline_board_says_since_when(rig, monkeypatch):
    _Board(rig, monkeypatch, status="unavailable", advertising="unavailable")
    row = (await _state(rig))["boards"][0]
    assert row["online"] is False and row["status"] == "offline" and row["advertising"] is None
    assert row["offline_since"] == "2026-12-29T18:05:07+00:00"


async def test_a_board_on_older_firmware_skips_what_it_lacks(rig, monkeypatch):
    """No Status entity: online when any of its other entities is (only what needs the Status is skipped). No
    advertising switch, profile or name: null and empty, its status unknown."""
    _Board(rig, monkeypatch, missing=("status", "advertising", "profile", "ble_name"))
    row = (await _state(rig))["boards"][0]
    assert row == {"board_id": _DEV, "name": "Hall key reader", "ble_name": None, "online": True, "status": "unknown",
                   "profile": "", "advertising": None, "preparing": False, "offline_since": None, "problem": None,
                   "result": None}


async def test_a_board_with_no_status_entity_is_offline_only_when_all_its_entities_are(rig, monkeypatch):
    b = _Board(rig, monkeypatch, missing=("status",))
    row = (await _state(rig))["boards"][0]
    assert row["online"] is True and row["status"] == "idle"         # from its advertising switch, as the firmware does
    for role in ("irk", "advertising", "profile", "refresh", "ble_name"):
        b.put(_eid(role), "unavailable", fire=False)
    row = (await _state(rig))["boards"][0]
    assert row["online"] is False and row["status"] == "offline" and row["offline_since"] == "2026-12-29T18:05:07+00:00"
    assert (await _arm(rig, board_id=_DEV)).error[0] == "board_offline"


def test_a_boards_entities_are_found_by_their_original_names_first(rig, monkeypatch):
    """Renamed entity ids are still found by irk-capture's names; without a name, by today's entity id endings. "IRK
    Check" is not the IRK sensor."""
    _Board(rig, monkeypatch)
    ents = rig.reg.entities
    ents.clear()
    for eid, original in (("sensor.hall_reader_key", "IRK"), ("sensor.hall_reader_irk_check", "IRK Check"),
                          ("sensor.hall_reader_state", "Status"), ("switch.hall_reader_radio", "BLE Advertising"),
                          ("button.irk_capture_hall_refresh_ble_identity", None),
                          ("select.hall_reader_looks_like", None)):
        ents[eid] = SimpleNamespace(entity_id=eid, device_id=_DEV, platform="esphome", original_name=original)
    rig.states["select.hall_reader_looks_like"] = SimpleNamespace(
        entity_id="select.hall_reader_looks_like", state="Heart Sensor", attributes={"options": ["Heart Sensor", "Keyboard"]})
    (board,) = ws_irk._irk_capture_devices(rig.hass)
    assert board["entities"] == {"irk": "sensor.hall_reader_key", "status": "sensor.hall_reader_state",
                                 "advertising": "switch.hall_reader_radio", "profile": "select.hall_reader_looks_like",
                                 "refresh": "button.irk_capture_hall_refresh_ble_identity"}
    assert board["board_id"] == _DEV and board["profile"] == "Heart Sensor"


# ── arming with a board ─────────────────────────────────────────────────────

async def test_an_unknown_board_is_not_found_and_an_offline_one_refused(rig, monkeypatch):
    _on(rig)
    b = _Board(rig, monkeypatch, status="unavailable")
    c = await _arm(rig, board_id="not_a_board")
    assert c.error[0] == "not_found"
    c = await _arm(rig, board_id=_DEV)
    assert c.error[0] == "board_offline"
    assert (await _state(rig))["armed"] is False and not b.calls and not b.listeners and rig.events == []
    assert _counted(rig) == {"key_reader:board_refused_offline": 1}


@pytest.mark.parametrize("profile,advertising,expected", [
    # Keyboard: Heart Sensor chosen, the reboot waited for (it comes back advertising: start_on_boot), a new identity.
    ("Keyboard", "off", [("select", "select_option"), ("button", "press")]),
    ("Heart Sensor", "off", [("switch", "turn_on"), ("button", "press")]),
    # The owner's own board: Heart Sensor, advertising left on ("leave it on", 12-13). Only a new identity.
    ("Heart Sensor", "on", [("button", "press")]),
])
async def test_arming_readies_the_board_in_order_only_what_it_needs(rig, monkeypatch, profile, advertising, expected):
    _on(rig)
    b = _Board(rig, monkeypatch, profile=profile, advertising=advertising)
    c = await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    assert c.error is None and set(c.result) == {"armed_until", "board"}
    assert c.result["board"]["board_id"] == _DEV and c.result["board"]["preparing"] is True
    await _settle()
    assert b.did() == expected
    assert all(e in {_eid("profile"), _eid("advertising"), _eid("refresh")} for _d, _s, e, _x in b.calls)
    if profile == "Keyboard":
        assert b.calls[0][3] == {"option": "Heart Sensor"}
    row = (await _state(rig))["boards"][0]
    assert row["preparing"] is False and row["status"] == "advertising" and row["profile"] == "Heart Sensor"
    assert row["advertising"] is True and row["ble_name"] == "IRK HR 7F3B" and row["problem"] is None
    words = {"key_reader:armed": 1, "key_reader:board_armed": 1, "key_reader:board_identity_refreshed": 1}
    words.update({"key_reader:board_profile_set": 1} if profile == "Keyboard" else {})
    words.update({"key_reader:board_advertising_on": 1} if (profile, advertising) == ("Heart Sensor", "off") else {})
    assert _counted(rig) == words


async def test_the_board_says_restarting_while_padspan_waits_for_its_reboot(rig, monkeypatch):
    """Restarting, and online (the panel and the app offer it), while PadSpan waits for the restart it caused."""
    b = _Board(rig, monkeypatch, comes_back=False)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle(5)
    row = (await _state(rig))["boards"][0]
    assert row["status"] == "restarting" and row["preparing"] is True and row["online"] is True
    assert row["offline_since"] is None
    b.back()
    await _settle()
    row = (await _state(rig))["boards"][0]
    assert row["status"] == "advertising" and row["preparing"] is False and b.did()[-1] == ("button", "press")


async def test_a_board_that_does_not_come_back_or_a_failed_call_is_said_and_counted(rig, monkeypatch):
    _on(rig)
    b = _Board(rig, monkeypatch, comes_back=False)
    c = await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    assert c.error is None
    await asyncio.sleep(0.3)
    row = (await _state(rig))["boards"][0]
    assert row["problem"] == "profile" and row["preparing"] is False
    assert b.did() == [("select", "select_option")]                 # nothing more for a board that is gone
    assert _counted(rig)["key_reader:board_problem"] == 1
    # Put back: the board is waited for, still not there, so nothing is called and nothing said to be put back (Home
    # Assistant would drop the calls without a word): its profile said and counted, its advertising left for after its
    # profile (a profile change turns it on again), and the board's put-back still owed.
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await asyncio.sleep(0.3)
    await _settle()
    assert b.did() == [("select", "select_option")] and b.dropped == []
    assert _counted(rig)["key_reader:board_problem"] == 2 and "key_reader:board_restored" not in _counted(rig)
    assert (await _state(rig))["boards"][0]["problem"] == "restore"
    b2 = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    b2.fail.add(("button", "press"))
    c = await _arm(rig, board_id=_DEV)
    assert c.error is None and (await _state(rig))["boards"][0]["problem"] == "identity"
    assert _counted(rig)["key_reader:board_problem"] == 3


async def test_arming_without_a_board_is_as_before(rig, monkeypatch):
    b = _Board(rig, monkeypatch)
    c = await _arm(rig)
    assert c.error is None and set(c.result) == {"armed_until"}
    assert not b.calls and not b.listeners
    assert (await _state(rig))["boards"][0]["preparing"] is False


# ── captures ────────────────────────────────────────────────────────────────

async def test_a_capture_after_arming_becomes_one_offer_then_a_new_identity(rig, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    _on(rig)
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV, minutes=10)
    assert b.did() == [("button", "press")]
    # As the firmware publishes it: pairing, the IRK sensor, then Status captured.
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("status"), "captured")
    await _settle()
    offers = (await _state(rig))["offers"]
    assert len(offers) == 1 and offers[0]["verified"] is True and offers[0]["name_hint"] == ""
    assert [e for e in rig.events if e[1]["state"] == "offer"] == [
        ("padspan_key_reader", {"state": "offer", "offer_id": offers[0]["offer_id"], "name_hint": "",
                                "matched_count": 1, "source": "irk_capture", "board_id": _DEV})]
    assert offers[0]["source"] == "irk_capture" and offers[0]["board_id"] == _DEV
    assert b.did() == [("button", "press"), ("button", "press")]
    assert _counted(rig)["key_reader:board_offer_verified"] == 1
    # Several phones in one sitting: the next one's key is its own offer.
    b.put(_eid("status"), "advertising")
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _OTHER)
    b.put(_eid("status"), "captured")
    await _settle()
    assert len((await _state(rig))["offers"]) == 2 and _counted(rig)["key_reader:board_offer"] == 1
    _none_of_the_keys_in(rig.events, await _state(rig), caplog.text)


async def test_a_key_the_board_held_before_arming_is_not_offered(rig, monkeypatch):
    b = _Board(rig, monkeypatch, irk=_KEY)                          # a phone paired before Add a phone was pressed
    b.put(_eid("status"), "captured")                               # not watched yet: nothing
    await _arm(rig, board_id=_DEV)                                  # Keyboard: it reboots, the IRK sensor comes back
    b.put(_eid("irk"), "unavailable")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("status"), "idle")
    await _settle()
    assert (await _state(rig))["offers"] == [] and not [e for e in rig.events if e[1]["state"] == "offer"]
    # The same phone paired again, now: offered.
    b.put(_eid("status"), "pairing")
    b.put(_eid("status"), "captured")
    await _settle()
    assert len((await _state(rig))["offers"]) == 1


async def test_with_a_status_entity_only_captured_offers_a_key(rig, monkeypatch):
    """Firmware publishes the key before the Status, and republishes a bonded phone's old key when it comes back:
    with a Status entity, the IRK sensor alone offers nothing."""
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.put(_eid("irk"), _OTHER)                                      # a bonded phone reconnecting
    b.put(_eid("status"), "reconnected")
    await _settle()
    assert (await _state(rig))["offers"] == [] and b.did() == [("button", "press")]
    assert all(_eid("irk") not in eids for eids, _cb in b.listeners)


async def test_without_a_status_entity_the_irk_sensor_offers_the_key(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on", missing=("status",))
    c = await _arm(rig, board_id=_DEV)
    assert c.error is None and b.did() == [("button", "press")]
    b.put(_eid("irk"), _KEY)
    await _settle()
    offers = (await _state(rig))["offers"]
    assert len(offers) == 1 and offers[0]["source"] == "irk_capture" and offers[0]["board_id"] == _DEV
    assert b.did() == [("button", "press"), ("button", "press")]
    assert (await _state(rig))["boards"][0]["result"] is None       # no Status: nothing to say what came of it


async def test_advertising_that_went_off_after_a_capture_is_turned_on_again(rig, monkeypatch):
    """Firmware that stops advertising after a capture (1.7.x), or the owner: the next phone must still find it."""
    _on(rig)
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("advertising"), "off")
    b.put(_eid("status"), "captured")
    await _settle()
    assert b.did() == [("button", "press"), ("button", "press"), ("switch", "turn_on")]
    assert rig.states[_eid("advertising")].state == "on" and (await _state(rig))["boards"][0]["preparing"] is False
    assert _counted(rig)["key_reader:board_advertising_on"] == 1
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.calls == []                                            # it was on at arming: left on


async def test_a_step_still_running_when_the_arming_ends_is_cancelled(rig, monkeypatch):
    """A Refresh BLE Identity still going when the arming ends is stopped: nothing after it is pressed or turned on,
    and the board is put back without waiting for it."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.hold = asyncio.Event()                                        # the next press does not come back
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("advertising"), "off")
    b.put(_eid("status"), "captured")
    await _settle()
    assert b.did()[-1] == ("button", "press") and (await _state(rig))["boards"][0]["preparing"] is True
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.cancelled == [("button", "press")]                     # stopped by the disarm, its hold never set
    assert b.did() == [("select", "select_option"), ("switch", "turn_off")]
    b.hold.set()
    await _settle()
    assert b.did() == [("select", "select_option"), ("switch", "turn_off")]


async def test_a_phone_that_shares_no_key_is_said_and_the_board_refreshed(rig, monkeypatch):
    _on(rig)
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), "Failed: IRK not used")
    b.put(_eid("status"), "no_irk")
    await _settle()
    assert rig.events[-1] == ("padspan_key_reader", {"state": "no_irk", "board_id": _DEV})
    assert (await _state(rig))["offers"] == []
    assert b.did() == [("button", "press"), ("button", "press")]
    assert _counted(rig)["key_reader:board_no_irk"] == 1


async def test_nothing_is_watched_once_disarmed(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await _settle()
    assert not b.listeners
    b.put(_eid("irk"), _KEY)
    b.put(_eid("status"), "captured")
    await _settle()
    assert (await _state(rig))["offers"] == [] and b.did() == [("button", "press")]


# ── preparing until the board's new name shows ──────────────────────────────

async def test_preparing_lasts_until_the_new_name_shows(rig, monkeypatch):
    """The app connects by ble_name the moment preparing ends: never by the name from before the press."""
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    monkeypatch.setattr(KR, "BOARD_NAME_S", 5)
    b.renames = False                                               # the name comes later than the press
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle()
    row = (await _state(rig))["boards"][0]
    assert b.did() == [("button", "press")] and row["preparing"] is True and row["ble_name"] == "IRK HR 7F3A"
    b.put(_eid("ble_name"), "unavailable")                          # no name yet is not a new name
    await _settle()
    assert (await _state(rig))["boards"][0]["preparing"] is True
    b.put(_eid("ble_name"), "IRK HR 9C01")
    await _settle()
    row = (await _state(rig))["boards"][0]
    assert row["preparing"] is False and row["ble_name"] == "IRK HR 9C01" and row["problem"] is None


async def test_a_name_that_never_changes_stops_the_wait_after_its_seconds(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on", renames=False)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle()
    assert (await _state(rig))["boards"][0]["preparing"] is True
    await asyncio.sleep(0.3)
    row = (await _state(rig))["boards"][0]
    assert row["preparing"] is False and row["problem"] is None and row["ble_name"] == "IRK HR 7F3A"
    assert b.did() == [("button", "press")]


async def test_a_board_with_no_name_entity_does_not_wait(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on", missing=("ble_name",))
    monkeypatch.setattr(KR, "BOARD_NAME_S", 5)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle()
    row = (await _state(rig))["boards"][0]
    assert b.did() == [("button", "press")] and row["preparing"] is False and row["ble_name"] is None


async def test_a_failed_press_does_not_wait_for_a_name(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    monkeypatch.setattr(KR, "BOARD_NAME_S", 5)
    b.fail.add(("button", "press"))
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle()
    row = (await _state(rig))["boards"][0]
    assert row["preparing"] is False and row["problem"] == "identity"


async def test_after_a_capture_the_board_prepares_again_until_its_new_name_shows(rig, monkeypatch):
    """"Add another phone": the name the panel shows next is the board's new one."""
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    row = (await _state(rig))["boards"][0]
    assert row["preparing"] is False and row["ble_name"] == "IRK HR 7F3B"
    monkeypatch.setattr(KR, "BOARD_NAME_S", 5)
    b.renames = False
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("status"), "captured")
    await _settle()
    st = await _state(rig)
    assert len(st["offers"]) == 1 and b.did() == [("button", "press"), ("button", "press")]
    assert st["boards"][0]["preparing"] is True and st["boards"][0]["ble_name"] == "IRK HR 7F3B"
    b.put(_eid("ble_name"), "IRK HR 7F3C")
    await _settle()
    row = (await _state(rig))["boards"][0]
    assert row["preparing"] is False and row["ble_name"] == "IRK HR 7F3C"


# ── what came of the last phone (result) ────────────────────────────────────

async def _row(rig) -> dict:
    return (await _state(rig))["boards"][0]


async def test_no_irk_is_kept_after_the_board_advertises_again_with_the_name_the_phone_saw(rig, monkeypatch):
    """The refresh after no_irk puts Status back to advertising at once, maybe before a 2 s poll sees no_irk."""
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    assert (await _row(rig))["result"] is None and (await _row(rig))["ble_name"] == "IRK HR 7F3B"
    rig.clock.t += 42
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), "Failed: IRK not used")
    b.put(_eid("status"), "no_irk")
    await _settle()
    b.put(_eid("status"), "advertising")
    row = await _row(rig)
    assert row["status"] == "advertising" and row["ble_name"] == "IRK HR 7F3C"      # refreshed since
    assert row["result"] == {"kind": "no_irk", "at": KR._iso(rig.clock.t), "ble_name": "IRK HR 7F3B"}


async def test_captured_is_kept_until_the_next_phone_connects(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("status"), "captured")
    await _settle()
    b.put(_eid("status"), "advertising")
    assert (await _row(rig))["result"]["kind"] == "captured" and (await _row(rig))["result"]["ble_name"] == "IRK HR 7F3B"
    b.put(_eid("status"), "pairing")
    assert (await _row(rig))["result"] is None
    b.put(_eid("status"), "failed")
    assert (await _row(rig))["result"]["kind"] == "failed"
    _none_of_the_keys_in(await _state(rig))


async def test_a_phone_that_comes_back_is_recorded_with_nothing_pressed_or_offered(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on", irk=_KEY)
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.put(_eid("status"), "reconnected")
    await _settle()
    row = await _row(rig)
    assert row["result"]["kind"] == "reconnected" and row["result"]["ble_name"] == "IRK HR 7F3B"
    assert b.calls == [] and (await _state(rig))["offers"] == []


async def test_the_result_goes_with_disarm_and_a_new_arming(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.put(_eid("status"), "no_irk")
    await _settle()
    assert (await _row(rig))["result"]["kind"] == "no_irk"
    await _arm(rig, board_id=_DEV)                                  # "Add another phone"
    assert (await _row(rig))["result"] is None
    b.put(_eid("status"), "advertising")
    b.put(_eid("status"), "no_irk")
    await _settle()
    assert (await _row(rig))["result"]["kind"] == "no_irk"
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    assert (await _row(rig))["result"] is None


# ── where an offer came from ────────────────────────────────────────────────

async def test_each_offer_says_where_it_came_from_and_never_the_key(rig, monkeypatch, caplog):
    """A board's own capture, a pasted key and the Mac reader's, told apart in the state and the event."""
    caplog.set_level(logging.DEBUG)
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.put(_eid("status"), "pairing")
    b.put(_eid("irk"), _KEY)
    b.put(_eid("status"), "captured")
    await _settle()
    pasted = (await _ws(KR.ws_irk_offer_text, rig.hass, text=_MAC_TEXT)).result
    mac = (await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_OTHER, source="iphone_reader", reader_name="Hall reader")).result
    st = await _state(rig)
    by_id = {o["offer_id"]: (o["source"], o["board_id"]) for o in st["offers"]}
    board_offer = next(o for o in by_id if o not in (pasted["offer_id"], mac["offer_id"]))
    assert by_id == {board_offer: ("irk_capture", _DEV), pasted["offer_id"]: ("pasted", None),
                     mac["offer_id"]: ("iphone_reader", None)}
    fired = {e[1]["offer_id"]: (e[1]["source"], e[1]["board_id"]) for e in rig.events if e[1]["state"] == "offer"}
    assert fired == by_id
    assert "source" not in pasted and "board_id" not in mac                 # the answers are as before
    _none_of_the_keys_in(st, rig.events, pasted, mac, caplog.text)


# ── putting back what PadSpan changed ───────────────────────────────────────

def _disarm_by(how):
    async def _go(rig):
        if how == "disarm":
            await _ws(KR.ws_key_reader_disarm, rig.hass)
        elif how == "timer":
            rig.clock.t += 600
            rig.timers[-1].cb()
        else:
            KR.async_stop_key_reader(rig.hass)
        await _settle(60)
    return _go


@pytest.mark.parametrize("how", ["disarm", "timer", "unload"])
async def test_the_end_of_an_arming_puts_back_what_padspan_changed(rig, monkeypatch, how):
    _on(rig)
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    assert b.did() == [("select", "select_option"), ("button", "press")]
    b.calls.clear()
    await _disarm_by(how)(rig)
    # The profile back (one more reboot, waited for), then advertising off again: it was off at arming.
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("switch", "turn_off", _eid("advertising"), {})]
    assert rig.states[_eid("profile")].state == "Keyboard" and rig.states[_eid("advertising")].state == "off"
    assert not b.listeners and _counted(rig)["key_reader:board_restored"] == 1
    assert (await _state(rig))["boards"][0]["preparing"] is False


@pytest.mark.parametrize("how", ["disarm", "timer", "unload"])
async def test_a_board_padspan_did_not_change_is_left_as_it_is(rig, monkeypatch, how):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    await _disarm_by(how)(rig)
    assert b.calls == [] and rig.states[_eid("advertising")].state == "on"


async def test_advertising_padspan_turned_on_goes_off_again(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.did() == [("switch", "turn_off")]


async def test_arming_again_with_the_same_board_keeps_it_and_another_arming_ends_it(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    c = await _arm(rig, board_id=_DEV)                              # "Add another phone"
    assert c.error is None and b.calls == [] and len(b.listeners) == 1
    await _arm(rig)                                                 # the Mac's reader now: the board gets its own back
    await _settle(60)
    assert b.did() == [("select", "select_option"), ("switch", "turn_off")] and not b.listeners


async def test_an_arming_ended_while_the_board_restarts_still_puts_it_back(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off", comes_back=False)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle(5)
    b.comes_back = True
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await _settle(5)
    b.back()
    await _settle(60)
    # The board put back only once it is there again: no call dropped as Home Assistant drops one to a board away.
    assert b.did() == [("select", "select_option"), ("select", "select_option"), ("switch", "turn_off")]
    assert b.calls[1][3] == {"option": "Keyboard"} and b.dropped == []
    assert rig.states[_eid("profile")].state == "Keyboard" and rig.states[_eid("advertising")].state == "off"


def _owed(rig) -> dict:
    return rig.hass.data[DOMAIN][KR.DATA_KEY_READER]["put_back"]


async def test_a_board_being_put_back_is_restarting_and_offered_until_its_seconds_pass(rig, monkeypatch):
    """Leaving puts the board back, which restarts it: the next phone's Setup lists it as restarting and online, so
    both clients offer it, until BOARD_RESTART_S passes without it coming back. Then it is offline, and the put-back it
    still owes is the problem "restore"."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.comes_back = False
    await _ws(KR.ws_key_reader_disarm, rig.hass)                    # leaving: its put-back restarts it into Keyboard
    await _settle(10)
    assert rig.states[_eid("status")].state == "unavailable"
    row = await _row(rig)
    assert (row["status"], row["online"], row["preparing"], row["problem"]) == ("restarting", True, False, None)
    await asyncio.sleep(0.3)
    await _settle()
    row = await _row(rig)
    assert (row["status"], row["online"], row["problem"]) == ("offline", False, "restore")


async def test_a_new_arming_takes_over_the_put_back_and_puts_back_the_boards_own_state(rig, monkeypatch):
    """The next phone's Start while the board's put-back waits for the restart its arming caused: never refused as
    offline, the put-back stopped before it changes anything, the board waited for (restarting, preparing) and then
    prepared as usual. No profile change back and forth, and this arming's end puts back the board's own profile and
    advertising, not Heart Sensor."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off", comes_back=False)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle(5)                                                # Heart Sensor chosen: the board restarts
    await _ws(KR.ws_key_reader_disarm, rig.hass)                    # leaving: its put-back waits for that restart
    await _settle(5)
    assert (await _row(rig))["status"] == "restarting" and len(_owed(rig)) == 1
    c = await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    assert c.error is None and c.result["board"]["status"] == "restarting" and c.result["board"]["preparing"] is True
    assert _owed(rig) == {}                                         # one put-back a board: this arming's own end
    b.comes_back = True
    b.back()                                                        # back on Heart Sensor, advertising on
    await _settle(60)
    assert b.did() == [("select", "select_option"), ("button", "press")] and b.dropped == []
    row = await _row(rig)
    assert row["preparing"] is False and row["profile"] == "Heart Sensor" and row["status"] == "advertising"
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("switch", "turn_off", _eid("advertising"), {})]
    assert _owed(rig) == {}


async def test_a_taken_over_restart_that_never_ends_is_said(rig, monkeypatch):
    """The restart the arming took over from the put-back does not end within BOARD_RESTART_S: said as the profile
    problem, as when the arming's own profile change does not come back, and the board offline."""
    _on(rig)
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off", comes_back=False)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle(5)
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await _settle(5)
    assert (await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)).error is None
    await asyncio.sleep(0.3)
    await _settle()
    row = await _row(rig)
    assert (row["problem"], row["preparing"], row["status"]) == ("profile", False, "offline")
    assert b.did() == [("select", "select_option")] and _counted(rig)["key_reader:board_problem"] == 1


async def test_starting_again_after_the_put_back_restarted_the_board_waits_for_it_then_prepares_it(rig, monkeypatch):
    """Start again after the minutes ran out, while the put-back's own profile change restarts the board: taken over,
    not refused, the board waited for (restarting) and then prepared as usual; the put-back's advertising step never
    runs, and this arming's own end puts the owner's profile and advertising back."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.comes_back = False
    rig.clock.t += 600
    rig.timers[-1].cb()                                             # the minutes are up: the put-back starts
    await _settle(10)
    assert b.did() == [("select", "select_option")] and rig.states[_eid("status")].state == "unavailable"
    c = await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)    # restarting: not refused as offline
    assert c.error is None and c.result["board"]["preparing"] is True
    await _settle(10)
    row = await _row(rig)
    assert row["preparing"] is True and row["status"] == "restarting" and b.did() == [("select", "select_option")]
    b.comes_back = True
    b.back()                                                        # back in Keyboard, advertising on (start_on_boot)
    await _settle(80)
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("select", "select_option", _eid("profile"), {"option": "Heart Sensor"}),
                       ("button", "press", _eid("refresh"), {})]
    assert (await _row(rig))["preparing"] is False and b.dropped == []
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("switch", "turn_off", _eid("advertising"), {})]


async def test_one_put_back_a_board_whatever_the_armings_in_between(rig, monkeypatch):
    """Leave (put-back R1 restarts the board), Start (A2 takes it over), "← Other ways" (A2 ends, its put-back keeps
    waiting for the same restart), Start again (A3): never refused as offline, nothing read from a board still on its
    way, and one profile change for A3 once the board is back."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.comes_back = False
    await _ws(KR.ws_key_reader_disarm, rig.hass)                    # R1: Keyboard chosen, the board restarting
    await _settle(10)
    assert (await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)).error is None        # A2
    await _settle(10)
    await _ws(KR.ws_key_reader_disarm, rig.hass)                    # A2 ends: nothing called, the same restart waited for
    await _settle(10)
    assert b.did() == [("select", "select_option")] and len(_owed(rig)) == 1
    assert (await _row(rig))["status"] == "restarting"
    c = await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)    # A3
    assert c.error is None and c.result["board"]["status"] == "restarting" and _owed(rig) == {}
    b.comes_back = True
    b.back()                                                        # back in Keyboard
    await _settle(80)
    assert b.did() == [("select", "select_option"), ("select", "select_option"), ("button", "press")]
    assert b.calls[1][3] == {"option": "Heart Sensor"} and b.dropped == []
    assert (await _row(rig))["preparing"] is False and rig.states[_eid("profile")].state == "Heart Sensor"
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("switch", "turn_off", _eid("advertising"), {})]


async def test_a_put_back_that_fails_is_shown_and_tried_again_at_a_disarm(rig, monkeypatch):
    """The board went away during its put-back: what is still owed stays, shown as the problem "restore", and the
    next disarm (the panel's leave sends one) tries again once it is there: only what is left."""
    _on(rig)
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.comes_back = False
    await _ws(KR.ws_key_reader_disarm, rig.hass)                    # its put-back's restart does not come back in time
    await asyncio.sleep(0.3)
    await _settle()
    assert b.did() == [("select", "select_option")] and (await _row(rig))["problem"] == "restore"
    assert "key_reader:board_restored" not in _counted(rig)
    b.back()                                                        # back later, in Keyboard, advertising on
    assert (await _row(rig))["problem"] == "restore"
    b.calls.clear()
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await _settle(60)
    assert b.did() == [("switch", "turn_off")]                      # its profile is back already: its advertising
    row = await _row(rig)
    assert row["problem"] is None and row["profile"] == "Keyboard" and row["advertising"] is False
    assert _owed(rig) == {} and _counted(rig)["key_reader:board_restored"] == 1


async def test_a_put_back_that_fails_is_carried_into_the_boards_next_arming(rig, monkeypatch):
    """The board unplugged after its arming, so its put-back fails, then back on Heart Sensor: its next arming takes
    the board's own profile and advertising from what is owed, not from Heart Sensor, and its end puts them back."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.comes_back = False
    b.reboot()                                                      # unplugged
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await asyncio.sleep(0.3)
    await _settle()
    assert b.calls == [] and (await _row(rig))["problem"] == "restore"
    b.comes_back = True
    b.back()                                                        # plugged in again: Heart Sensor, advertising on
    await _arm(rig, board_id=_DEV)
    assert b.did() == [("button", "press")] and _owed(rig) == {}
    assert (await _row(rig))["problem"] is None
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("switch", "turn_off", _eid("advertising"), {})]


async def test_home_assistant_stopping_puts_the_board_back(rig, monkeypatch):
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    assert len(b.jobs) == 1 and b.stop_listeners == []              # a shutdown job, no homeassistant_stop listener
    b.calls.clear()
    assert await b.stop() is True
    assert b.did() == [("select", "select_option"), ("switch", "turn_off")]
    assert (await _state(rig))["armed"] is False and not b.listeners


async def test_home_assistants_stop_waits_for_a_put_back_already_running(rig, monkeypatch):
    """Leaving just before Home Assistant stops: the put-back is running, the board restarting into its own profile.
    Home Assistant's stop cancels background tasks and does not wait for the tasks already running; it waits for one
    PadSpan makes when the stop begins, so the board still gets its advertising back off."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    monkeypatch.setattr(KR, "BOARD_RESTART_S", 5)
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.comes_back = False
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await _settle(10)
    assert b.did() == [("select", "select_option")]
    stopping = asyncio.ensure_future(b.stop())
    await _settle(10)
    assert not stopping.done()                                      # the stop waits for the put-back
    b.back()
    assert await stopping is True
    assert b.did() == [("select", "select_option"), ("switch", "turn_off")]
    assert rig.states[_eid("profile")].state == "Keyboard" and rig.states[_eid("advertising")].state == "off"


@pytest.mark.parametrize("when", ["armed", "put back"])
async def test_at_home_assistants_stop_a_put_back_gets_its_seconds_at_most(rig, monkeypatch, caplog, when):
    """A board that does not come back from its restart: Home Assistant's stop is not held past BOARD_STOP_S (well
    within its 100 s), whether the stop came during the arming or just after it ended."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off", comes_back=when == "put back")
    monkeypatch.setattr(KR, "BOARD_RESTART_S", 3)
    monkeypatch.setattr(KR, "BOARD_STOP_S", 0.2)
    await _ws(KR.ws_key_reader_arm, rig.hass, board_id=_DEV)
    await _settle(10)
    if when == "put back":
        b.comes_back = False
        await _ws(KR.ws_key_reader_disarm, rig.hass)
        await _settle(10)
    assert rig.states[_eid("status")].state == "unavailable"
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await b.stop(budget=2) is True
    assert loop.time() - started < 1
    assert "Home Assistant stopped before the board Hall key reader was put back" in caplog.text


async def test_one_shutdown_job_added_at_the_start_and_never_taken_off(rig, monkeypatch):
    """PadSpan adds one shutdown job when it starts. Armings, put-backs and PadSpan set up again add none and take none
    off: it runs from inside Home Assistant's loop over its jobs, where taking one off would skip the next."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    assert len(b.jobs) == 1
    await _arm(rig, board_id=_DEV)
    await _disarm_by("disarm")(rig)
    await _arm(rig, board_id=_DEV)
    await _disarm_by("unload")(rig)
    KR.async_setup_key_reader(rig.hass)                             # PadSpan set up again
    assert len(b.jobs) == 1 and _owed(rig) == {} and not b.tracked


def test_the_stop_job_is_added_before_the_key_readers_commands_can_arm_a_board():
    """In PadSpan's own setup (once a Home Assistant process), before its commands are registered: a board armed in
    Home Assistant's first seconds is covered too, whatever the slower start-up steps after it do."""
    src = (_CC / "__init__.py").read_text(encoding="utf-8")
    setup = src[src.index("async def async_setup(hass"):src.index("async def _background_init")]
    assert setup.index("async_setup_key_reader(hass)") < setup.index("async_register_websockets(hass)")
    assert src.count("async_setup_key_reader(hass)") == 1


@pytest.mark.parametrize("armed", [False, True])
async def test_a_stop_with_nothing_to_put_back_only_marks_the_stop(rig, monkeypatch, armed):
    """Nothing armed, or a board armed that PadSpan left as it was (Heart Sensor, advertising on): the job returns at
    once, calls nothing, counts and writes nothing, and marks the stop, so a Start with a board is refused after it."""
    _on(rig)
    saved = []

    async def _save(h):
        saved.append(1)
    monkeypatch.setattr(T, "async_save_counters_now", _save)
    b = _Board(rig, monkeypatch, profile="Heart Sensor", advertising="on")
    if armed:
        await _arm(rig, board_id=_DEV)
    b.calls.clear()
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await b.stop() is True
    assert loop.time() - started < 0.2 and b.calls == [] and saved == []
    assert not any(k.startswith("key_reader:board_stop") for k in _counted(rig))
    assert (await _arm(rig, board_id=_DEV)).error[0] == "stopping"


async def test_the_stops_counts_are_written_before_its_job_ends(rig, monkeypatch):
    """The counts of a put-back at the stop are written, and waited for, before the job ends (still the stop's first
    stage): a write left running would be cancelled with Home Assistant's background tasks in its second stage."""
    _on(rig)
    gate, written = asyncio.Event(), []

    class _Store:
        async def async_save(self, data):
            await gate.wait()
            written.append(data["counters"])
    monkeypatch.setattr(T, "_counters_store", lambda h: _Store())
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    stopping = asyncio.ensure_future(b.stop())
    await _settle(40)
    assert b.did() == [("select", "select_option"), ("switch", "turn_off")]
    assert not stopping.done() and b.stopping is False              # still in its first stage, the write waited for
    gate.set()
    assert await stopping is True
    assert written and written[-1]["key_reader:board_stop_put_back"] == 1


async def test_restore_shows_only_while_the_board_shows_what_its_put_back_would_change(rig, monkeypatch):
    """A put-back that failed after its profile select went out: back in Keyboard with advertising on, the board still
    owes its advertising ("restore"). Once the owner turns advertising off by hand nothing is owed, and the card says
    nothing of it; back on Heart Sensor, it is owed again."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.comes_back = False
    await _ws(KR.ws_key_reader_disarm, rig.hass)                    # its put-back's restart does not come back in time
    await asyncio.sleep(0.3)
    await _settle()
    b.back()                                                        # back in Keyboard, advertising on
    assert (await _row(rig))["problem"] == "restore"
    b.put(_eid("advertising"), "off")                               # the owner, by hand
    assert (await _row(rig))["problem"] is None
    b.put(_eid("profile"), "Heart Sensor")
    assert (await _row(rig))["problem"] == "restore"


async def test_an_armed_board_is_put_back_before_homeassistant_stop_while_esphome_still_says_it_restarts(
        rig, monkeypatch):
    """Home Assistant stopping while a board is armed: its put-back runs in the stop's first stage, a shutdown job,
    while ESPHome still marks a board that restarts unavailable, so the put-back sees it come back from its profile
    change and turns its advertising off: both calls before homeassistant_stop. From homeassistant_stop on ESPHome
    marks nothing unavailable, and a put-back made then waited for a restart it never saw, the advertising left on. The
    job never takes itself off Home Assistant's list while it runs from it: the job after it still runs. The put-back
    is counted and the counts saved at once."""
    _on(rig)
    saved = []

    async def _save(h):
        saved.append(dict(_counted(rig)))
    monkeypatch.setattr(T, "async_save_counters_now", _save)
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    # As on a real board, the wait for a restart (90 s) is longer than what a put-back gets at the stop (15 s).
    monkeypatch.setattr(KR, "BOARD_RESTART_S", 5)
    monkeypatch.setattr(KR, "BOARD_STOP_S", 1)
    await _arm(rig, board_id=_DEV)
    after = []
    b.jobs.append((SimpleNamespace(target=lambda: after.append("ran")), ()))   # another integration's job, after ours
    b.calls.clear()
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await b.stop() is True
    assert loop.time() - started < 0.5
    assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Keyboard"}),
                       ("switch", "turn_off", _eid("advertising"), {})]
    assert b.when[-2:] == [False, False] and after == ["ran"]
    assert rig.states[_eid("profile")].state == "Keyboard" and rig.states[_eid("advertising")].state == "off"
    assert _owed(rig) == {} and (await _state(rig))["armed"] is False
    words = _counted(rig)
    assert words["key_reader:board_stop_put_back"] == 1 and "key_reader:board_stop_cut" not in words
    assert words["key_reader:board_restored"] == 1 and saved[-1]["key_reader:board_stop_put_back"] == 1


async def test_a_put_back_cut_short_at_the_stop_is_counted_saved_and_still_owed(rig, monkeypatch, caplog):
    _on(rig)
    saved = []

    async def _save(h):
        saved.append(dict(_counted(rig)))
    monkeypatch.setattr(T, "async_save_counters_now", _save)
    monkeypatch.setattr(KR, "BOARD_STOP_S", 0.2)
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.comes_back = False                                            # its put-back's restart does not end in time
    b.calls.clear()
    assert await b.stop() is True
    assert b.did() == [("select", "select_option")] and (await _row(rig))["problem"] == "restore"
    assert "Home Assistant stopped before the board Hall key reader was put back" in caplog.text
    assert "tries again" not in caplog.text                         # the restart forgets what is owed
    words = _counted(rig)
    assert words["key_reader:board_stop_put_back"] == 1 and words["key_reader:board_stop_cut"] == 1
    assert saved[-1]["key_reader:board_stop_cut"] == 1


async def test_once_home_assistant_is_stopping_no_board_is_armed_or_put_back_again(rig, monkeypatch):
    """Its stop waits on the put-backs there when it began. A Start with a board after that would take the put-back
    over and leave the board readied as the stop cancels its steps: refused, and a disarm (the panel leaving) starts no
    put-back the stop would not wait for. An arming with no board touches no board and goes on as before."""
    monkeypatch.setattr(KR, "BOARD_STOP_S", 0.2)
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.comes_back = False
    assert await b.stop() is True
    assert (await _row(rig))["problem"] == "restore"                # cut short: still owed
    b.comes_back = True
    b.back()                                                        # there again, in Keyboard
    b.calls.clear()
    c = await _arm(rig, board_id=_DEV)
    assert c.error[0] == "stopping" and b.calls == [] and not b.listeners
    assert (await _arm(rig)).error is None
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await _settle(20)
    assert b.calls == [] and not b.tracked and (await _row(rig))["problem"] == "restore"


@pytest.mark.parametrize("then", ["disarm", "arming"])
async def test_a_profile_the_owner_chose_while_a_put_back_was_owed_stays(rig, monkeypatch, then):
    """The board unplugged during its put-back, so its profile stays owed; plugged in again (still Heart Sensor), the
    owner picks Mouse for it in Home Assistant. Neither the retry at a disarm nor the board's next arming puts Keyboard
    back over it: a profile other than Heart Sensor is the board's own, and the one an arming's end puts back."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="off")
    await _arm(rig, board_id=_DEV)
    b.calls.clear()
    b.comes_back = False
    b.reboot()                                                      # unplugged
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    await asyncio.sleep(0.3)
    await _settle()
    assert b.calls == [] and (await _row(rig))["problem"] == "restore"
    b.comes_back = True
    b.back()                                                        # plugged in again: Heart Sensor, advertising on
    b.put(_eid("profile"), "Mouse")                                 # the owner's own choice, in Home Assistant
    b.calls.clear()
    if then == "disarm":
        await _ws(KR.ws_key_reader_disarm, rig.hass)
        await _settle(60)
        assert b.calls == [("switch", "turn_off", _eid("advertising"), {})]      # its advertising, still owed
    else:
        await _arm(rig, board_id=_DEV)
        assert b.calls[0] == ("select", "select_option", _eid("profile"), {"option": "Heart Sensor"})
        b.calls.clear()
        await _disarm_by("disarm")(rig)
        assert b.calls == [("select", "select_option", _eid("profile"), {"option": "Mouse"}),
                           ("switch", "turn_off", _eid("advertising"), {})]
    assert rig.states[_eid("profile")].state == "Mouse" and _owed(rig) == {}


@pytest.mark.parametrize("landed", [False, True])
async def test_a_profile_call_that_failed_keeps_the_boards_own_profile_to_put_back(rig, monkeypatch, landed):
    """Heart Sensor refused by the board: nothing is changed back at the end while the board still shows its own
    profile; should it show Heart Sensor by then after all (the call went through unseen), its own profile goes back."""
    b = _Board(rig, monkeypatch, profile="Keyboard", advertising="on")
    b.fail.add(("select", "select_option"))
    await _arm(rig, board_id=_DEV)
    assert b.did() == [("select", "select_option"), ("button", "press")]
    b.fail.clear()
    if landed:
        b.put(_eid("profile"), "Heart Sensor")
    b.calls.clear()
    await _disarm_by("disarm")(rig)
    assert b.calls == ([("select", "select_option", _eid("profile"), {"option": "Keyboard"})] if landed else [])
    assert rig.states[_eid("profile")].state == "Keyboard" and _owed(rig) == {}


async def test_the_counts_are_written_at_once_only_while_counting_is_on_and_never_raise(rig, monkeypatch):
    written = []

    class _Store:
        async def async_save(self, data):
            written.append(data)
    monkeypatch.setattr(T, "_counters_store", lambda h: _Store())
    await T.async_save_counters_now(rig.hass)
    assert written == []
    _on(rig)
    T.bump(rig.hass, "key_reader:board_stop_cut")
    await T.async_save_counters_now(rig.hass)
    assert written and written[-1]["counters"]["key_reader:board_stop_cut"] == 1

    class _Broken:
        async def async_save(self, data):
            raise OSError("the disk is full")
    monkeypatch.setattr(T, "_counters_store", lambda h: _Broken())
    await T.async_save_counters_now(rig.hass)                       # said in quiet_errors, never raised


# ── a key pasted from anywhere (irk_offer_text) ─────────────────────────────

async def test_the_macs_keychain_text_is_read_reversed_as_home_assistant_reads_it(rig, caplog):
    caplog.set_level(logging.DEBUG)
    _on(rig)
    rig.ads.clear()                                                 # nothing on the air decides
    c = await _ws(KR.ws_irk_offer_text, rig.hass, text=_MAC_TEXT)   # not armed: none needed
    assert c.error is None and c.result == {"offer_id": c.result["offer_id"], "matched_count": 0, "verified": False}
    held = rig.hass.data[DOMAIN][KR.DATA_KEY_READER]["offers"][c.result["offer_id"]]["irk"]
    assert held.hex() == _MAC_HEX                                   # the Remote IRK, not the Local IRK
    v = await _ws(ws_irk.ws_irk_validate, rig.hass, irk_hex=_MAC_TEXT)
    assert v.result["irk_hex"] == _MAC_HEX and v.result["candidates_tried"] == 2
    assert _counted(rig) == {"key_reader:pasted_offer": 1, "key_reader:pasted_offer_keychain": 1}
    _none_of_the_keys_in(c.result, v.result["matched_format"], rig.events, caplog.text, await _state(rig))


async def test_bare_base64_is_reversed_first_and_hex_kept_as_written(rig):
    rig.ads.clear()
    c = await _ws(KR.ws_irk_offer_text, rig.hass, text=_MAC_B64)
    offers = rig.hass.data[DOMAIN][KR.DATA_KEY_READER]["offers"]
    assert offers[c.result["offer_id"]]["irk"].hex() == _MAC_HEX
    c = await _ws(KR.ws_irk_offer_text, rig.hass, text=_OTHER)
    assert offers[c.result["offer_id"]]["irk"].hex() == _OTHER
    # The same key heard on the air now: verified, whichever order it is pasted in.
    rig.ads.append({"address": "70:81:94:0D:FB:AA", "name": "", "rssi": -60, "manufacturer_data": {}})
    c = await _ws(KR.ws_irk_offer_text, rig.hass, text=base64.b64encode(bytes.fromhex(_KEY)).decode())
    assert c.result["verified"] is True


async def test_irk_add_reads_the_keychain_text_too_and_base64_as_home_assistant_does(rig):
    rig.ads.clear()
    c = await _ws(ws_irk.ws_irk_add, rig.hass, name="Sam's iPhone", irk_hex=_MAC_TEXT, force=True)
    assert c.error is None and rig.settings.data["irk_devices"] == [{"name": "Sam's iPhone", "irk_hex": _MAC_HEX}]


async def test_what_is_no_key_is_refused_and_counted(rig):
    _on(rig)
    for text in ("not a key", "<key>Remote IRK</key><data>c2hvcnQ=</data>"):
        c = await _ws(KR.ws_irk_offer_text, rig.hass, text=text)
        assert c.error[0] == "invalid"
    uuid = "c0ffee00c0ffee00c0ffee00c0ffee01"           # a made-up beacon id
    rig.hass.states.async_all = lambda domain=None: [SimpleNamespace(
        entity_id="sensor.pixel_ble_transmitter", state="Transmitting",
        attributes={"id": f"{uuid}_100_1", "friendly_name": "Pixel BLE Transmitter"})]
    rig.ads.clear()
    c = await _ws(KR.ws_irk_offer_text, rig.hass, text=uuid)
    assert c.error[0] == "not_an_irk"
    assert _counted(rig) == {"key_reader:pasted_refused": 3}
    assert rig.hass.data[DOMAIN][KR.DATA_KEY_READER]["offers"] == {}
    for bad in ("", "x" * 8001):
        with pytest.raises(vol.Invalid):
            vol.Schema(KR.ws_irk_offer_text.ws_schema)({"type": "padspan_ha/irk_offer_text", "text": bad})


# ── one offer function, the words, the rules ────────────────────────────────

def test_every_key_reader_offers_by_the_one_offer_function():
    src = (_CC / "ws_key_reader.py").read_text(encoding="utf-8")
    assert src.count("best_key_reading(") == 1 and src.count('kr["offers"][oid] = ') == 1
    for fn in ("async def ws_irk_offer(", "async def ws_irk_offer_text(", "def _capture("):
        body = src[src.index(fn):]
        body = body[:body.index("\n\n\n")]
        assert "await offer(hass, " in body, fn


def test_each_new_word_is_counted_where_it_happens_and_declared():
    src = (_CC / "ws_key_reader.py").read_text(encoding="utf-8")
    new = [w for w in T.KEY_READER_WORDS if w.startswith(("board_", "pasted_"))]
    assert len(new) == 15
    for w in new:
        assert f'"{w}"' in src, w
        assert T.event_allowed(f"key_reader:{w}"), w


def test_the_board_calls_go_through_one_place_to_the_armed_boards_own_entities():
    src = (_CC / "ws_key_reader.py").read_text(encoding="utf-8")
    assert src.count("hass.services.async_call(") == 1
    call = src[src.index("async def _call("):src.index("class _Watch")]
    assert "eid = sess.ents.get(role)" in call and "blocking=True" in call and "BOARD_CALL_S" in call
