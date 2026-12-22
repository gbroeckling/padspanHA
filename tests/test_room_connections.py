# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The rooms' connections in a house (room_connections.py): gathered from the stores, the owner's view that writes
nothing, his edits stored, derived again only while the setting is on, judged by the house's own test
(fabric_refresh.py) and carried through a renamed or removed room."""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace


from custom_components.padspan_ha import area_rename
from custom_components.padspan_ha import fabric_refresh as fr
from custom_components.padspan_ha import room_connections as RC
from custom_components.padspan_ha import room_graph as rg
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MAPS, DATA_MODEL, DATA_SETTINGS, DOMAIN
from tests.test_room_graph import BARRIERS, FLOORS, META, OPENINGS, PIECES, ROOMS


def _run(coro):
    return asyncio.run(coro)


class _Model:
    def __init__(self, data=None):
        self.data = {"floors": [{"id": f, "floor_to_floor_m": v.get("h")} for f, v in FLOORS.items()],
                     "room_meta": copy.deepcopy(META), **(data or {})}
        self.saved = 0
        self.store = SimpleNamespace(async_save=self._save)

    async def _save(self, data):
        self.saved += 1

    def floor_base_elevations_m(self):
        return {f: v["elev"] for f, v in FLOORS.items()}

    def floors(self):
        return self.data["floors"]

    def room_geometry_m(self):
        return copy.deepcopy(ROOMS)

    def room_meta(self):
        return self.data["room_meta"]

    def rf_barriers_m(self):
        return copy.deepcopy(BARRIERS)

    def map_frac_to_metres(self, fx, fy, map_id):
        return (fx * 10.0, fy * 10.0) if map_id == "scan1" else None


class _Conn:
    def __init__(self):
        self.result, self.error = None, None

    def send_result(self, _id, r):
        self.result = r

    def send_error(self, _id, code, text):
        self.error = (code, text)


def _hass(monkeypatch, on=False, stored=None, maps=None):
    mdl = _Model({rg.KEY: stored} if stored is not None else None)
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"positioning_room_connections": on}),
                                          DATA_MODEL: mdl, DATA_MAPS: SimpleNamespace(data={"maps": maps or []})}})

    async def job(fn, *a):
        return fn(*a)
    hass.async_add_executor_job = job
    from custom_components.padspan_ha import house3d_store

    async def h3(_hass):
        return SimpleNamespace(data={"openings": copy.deepcopy(OPENINGS), "pieces": copy.deepcopy(PIECES)})
    monkeypatch.setattr(house3d_store, "async_get_store", h3)
    monkeypatch.setattr(RC, "_passages", lambda _h: [("g", [1, 4, 2, 4])])

    async def none(_h, _r):
        return []
    monkeypatch.setattr(RC, "_crossings", none)
    return hass, mdl


def test_the_view_is_what_is_drawn_and_writes_nothing(monkeypatch):
    hass, mdl = _hass(monkeypatch)
    c = _Conn()
    _run(RC.ws_room_connections_get(hass, c, {"id": 1}))
    kinds = {(lk["kind"], lk["source"]) for lk in c.result["links"]}
    assert {("door", "drawn"), ("stairs", "drawn"), ("passage", "robovac"), ("loft", "drawn")} <= kinds
    assert c.result["changed"] is True and c.result["enabled"] is False and c.result["test"] is None
    assert mdl.saved == 0 and rg.KEY not in mdl.data
    assert {r["name"]: r["known"] for r in c.result["rooms"]}["Office"] is False   # only stairs: as before on its floor


def test_a_scans_passages_are_read_in_metres(monkeypatch):
    scan = {"id": "scan1", "floor_id": "g", "scan": {"passages": [{"a": [0.8, 0.1], "b": [0.8, 0.2], "width_m": 1.0, "confirm": False}]}}
    hass, _mdl = _hass(monkeypatch, maps=[scan])
    view, _ = _run(RC.async_view(hass))
    lk = next(lk for lk in view["links"] if lk["source"] == "scan")
    assert {lk["a"], lk["b"]} == {"Kitchen", "Atrium"} and lk["enabled"] is True and lk["from"] == "scan:scan1:0"


def test_the_owners_edit_is_stored_and_kept(monkeypatch):
    hass, mdl = _hass(monkeypatch)
    c = _Conn()
    _run(RC.ws_room_connections_set(hass, c, {"id": 1, "do": "add", "a": "Kitchen", "b": "Living", "kind": "divider"}))
    assert c.error is None and mdl.saved == 1
    stored = mdl.data[rg.KEY]
    assert any(lk["source"] == "owner" and lk["kind"] == "divider" for lk in stored["links"])
    assert any(lk["source"] == "drawn" for lk in stored["links"])                 # the rest stored with it
    c2 = _Conn()
    _run(RC.ws_room_connections_set(hass, c2, {"id": 2, "do": "add", "a": "Kitchen", "b": "Nowhere", "kind": "door"}))
    assert c2.error[0] == "bad_room" and mdl.saved == 1
    door = next(lk for lk in stored["links"] if lk["kind"] == "door" and lk["source"] == "drawn")
    c3 = _Conn()                              # a link is named by "link": "id" is Home Assistant's message number
    _run(RC.ws_room_connections_set(hass, c3, {"id": 3, "do": "set", "link": door["id"], "enabled": False}))
    assert c3.error is None and next(lk for lk in mdl.data[rg.KEY]["links"] if lk["id"] == door["id"])["enabled"] is False


def test_derived_again_only_while_the_setting_is_on(monkeypatch):
    tasks = []
    for on in (False, True):
        hass, _mdl = _hass(monkeypatch, on=on)
        hass.async_create_background_task = lambda coro, name: (tasks.append(name), coro.close())
        coord = SimpleNamespace(hass=hass)
        hass.data[DOMAIN][RC.DATA_STATE] = {"from": -1e9}
        RC.watch(coord)
        RC.watch(coord)                       # again at once: not before REFRESH_S
    assert tasks == ["padspan_ha room connections"]


def test_a_refresh_never_changes_what_the_owner_edited(monkeypatch):
    hass, mdl = _hass(monkeypatch)
    view, _ = _run(RC.async_view(hass))
    door = next(lk for lk in view["links"] if lk["kind"] == "door" and {lk["a"], lk["b"]} == {"Hall", "Kitchen"})
    edited, _ = rg.edit(view, {"do": "set", "id": door["id"], "enabled": False}, {})
    mdl.data[rg.KEY] = edited
    assert _run(RC.async_refresh(hass)) is False                              # nothing new: nothing written
    kept = next(lk for lk in mdl.data[rg.KEY]["links"] if lk["id"] == door["id"])
    assert kept["enabled"] is False and kept["edited"] is True


# ── judged by the house's own test, as the floor choice is ───────────────────────────────────────────────────────────

def test_the_radio_model_run_judges_the_links_only_while_on(monkeypatch):
    called = []
    monkeypatch.setattr(rg, "judge", lambda *a, **k: called.append(a[3]) or {"use": True, "why": "better", "sig": "x"})
    from custom_components.padspan_ha import fabric_judge as fj
    monkeypatch.setattr(fj, "judge", lambda *a, **k: {"own": {"lines": {"spots": 0, "loss": None}}, "robot": {"lines": {"spots": 0, "loss": None}}})
    out = fr.work([], SimpleNamespace(), ROOMS, [], frozenset(), "lines", links=None)
    assert "connections" not in out and not called
    out = fr.work([], SimpleNamespace(), ROOMS, [], frozenset(), "lines", links=[{"a": "x"}])
    assert out["connections"]["why"] == "better" and called == [[{"a": "x"}]]


def test_links_changed_since_they_were_judged_are_judged_again(monkeypatch):
    links = rg.merge(None, rg.derive(rg.House(ROOMS, FLOORS, META), openings=OPENINGS))[0]
    hass, _mdl = _hass(monkeypatch, on=True, stored=links)
    hass.data[DOMAIN][DATA_CALIBRATION] = SimpleNamespace(data={"radio": {"connections": {"sig": rg.signature(links["links"])}}})
    assert fr._connections_judged(hass)
    links["links"][0]["enabled"] = False
    assert not fr._connections_judged(hass)
    hass.data[DOMAIN][DATA_SETTINGS].data["positioning_room_connections"] = False
    assert fr._connections_judged(hass)                                       # off: nothing to judge
    assert fr.moved_on({"connections": {"use": False}}, {"connections": {"use": True}}, False)


# ── a renamed or removed room ────────────────────────────────────────────────────────────────────────────────────────

def test_a_renamed_room_keeps_its_links():
    data = {rg.KEY: {"version": 1, "links": [{"id": "rc_1", "a": "Den", "b": "Hall", "kind": "door", "source": "owner"}]}}
    assert area_rename.rename_in_model(data, "Den", "Study") == 1
    assert data[rg.KEY]["links"][0]["a"] == "Study"


def test_a_removed_room_takes_its_links(monkeypatch):
    from custom_components.padspan_ha.model_store import ModelStore
    m = ModelStore.__new__(ModelStore)
    m.data = {"room_meta": {}, "scanners": {}, "room_adjacency": {},
              rg.KEY: {"version": 1, "links": [{"id": "rc_1", "a": "Den", "b": "Hall", "kind": "door", "source": "owner"},
                                               {"id": "rc_2", "a": "Hall", "b": "Kitchen", "kind": "door", "source": "owner"}]}}

    async def save(_d):
        return None
    m.store = SimpleNamespace(async_save=save)
    m.fabric = None
    _run(m.async_remove_room("Den"))
    assert [lk["id"] for lk in m.data[rg.KEY]["links"]] == ["rc_2"]
    assert m.room_connections()["links"][0]["b"] == "Kitchen"
