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


# ── a refresh beside the owner's edits, a newer PadSpan's value, the robovac's tracks ─────────────────────────────────

def test_an_edit_made_while_it_is_worked_out_is_never_saved_over(monkeypatch):
    hass, mdl = _hass(monkeypatch, on=True)
    view, _ = _run(RC.async_view(hass))
    mdl.data[rg.KEY] = view
    door = next(lk for lk in view["links"] if lk["kind"] == "door" and {lk["a"], lk["b"]} == {"Hall", "Kitchen"})
    real = RC.async_derive

    async def slow(h):
        out = await real(h)
        # The owner turns the door off while the refresh works the links out; something new is derived as well.
        mdl.data[rg.KEY] = rg.edit(mdl.data[rg.KEY], {"do": "set", "id": door["id"], "enabled": False}, {})[0]
        return out + [rg._link("opening", "Office", "Loft", "u", "u", "drawn", "opening:new")]
    monkeypatch.setattr(RC, "async_derive", slow)
    assert _run(RC.async_refresh(hass)) is True
    kept = next(lk for lk in mdl.data[rg.KEY]["links"] if lk["id"] == door["id"])
    assert kept["enabled"] is False and kept["edited"] is True
    assert any(lk.get("from") == "opening:new" for lk in mdl.data[rg.KEY]["links"])


def test_back_to_worked_out_is_what_is_worked_out_at_once(monkeypatch):
    hass, mdl = _hass(monkeypatch)
    c = _Conn()
    _run(RC.ws_room_connections_get(hass, c, {"id": 1}))
    door = next(lk for lk in c.result["links"] if lk["kind"] == "door" and lk["source"] == "drawn")
    _run(RC.ws_room_connections_set(hass, _Conn(), {"id": 2, "do": "set", "link": door["id"], "enabled": False}))
    c = _Conn()
    _run(RC.ws_room_connections_set(hass, c, {"id": 3, "do": "reset", "link": door["id"]}))
    back = next(lk for lk in c.result["links"] if lk["id"] == door["id"])
    assert back["enabled"] is True and "edited" not in back
    assert next(lk for lk in mdl.data[rg.KEY]["links"] if lk["id"] == door["id"])["enabled"] is True


def test_a_newer_padspans_links_are_shown_and_never_written_over(monkeypatch):
    future = {"version": rg.VERSION + 1, "links": [
        {"id": "rc_future0001", "a": "Hall", "b": "Kitchen", "kind": "door", "source": "owner", "enabled": False},
        {"id": "rc_future0002", "a": "Hall", "b": "Living", "kind": "teleporter", "source": "owner", "colour": "red"}]}
    hass, mdl = _hass(monkeypatch, on=True, stored=copy.deepcopy(future))
    assert _run(RC.async_refresh(hass)) is False and mdl.saved == 0 and mdl.data[rg.KEY] == future
    c = _Conn()
    _run(RC.ws_room_connections_set(hass, c, {"id": 1, "do": "set", "link": "rc_future0001", "enabled": True}))
    assert c.error[0] == "newer" and mdl.saved == 0 and mdl.data[rg.KEY] == future
    c = _Conn()
    _run(RC.ws_room_connections_get(hass, c, {"id": 2}))
    assert any(lk["id"] == "rc_future0001" for lk in c.result["links"]) and mdl.saved == 0


def test_the_robovacs_tracks_are_read_while_on_and_again_only_once_they_change(monkeypatch):
    real = RC._crossings
    hass, _mdl = _hass(monkeypatch)
    monkeypatch.setattr(RC, "_crossings", real)
    from custom_components.padspan_ha import robot_beacon_store as BS
    calls = []

    async def records(kinds=None, since=0.0):
        calls.append(kinds)
        return []
    store = SimpleNamespace(data={"rev": 1}, async_records=records)

    async def store_for(_h):
        return store
    monkeypatch.setattr(BS, "store_for", store_for)
    _run(RC.async_view(hass))
    _run(RC.ws_room_connections_get(hass, _Conn(), {"id": 1}))
    assert calls == []                                                        # off: never read
    hass.data[DOMAIN][DATA_SETTINGS].data[RC.SETTING] = True
    _run(RC.async_view(hass))
    _run(RC.async_view(hass))
    assert calls == [("outing",)]                                             # its clean records alone, once
    store.data["rev"] = 2
    _run(RC.async_view(hass))
    assert calls == [("outing",), ("outing",)]


def test_in_use_is_what_the_vote_reads(monkeypatch):
    hass, mdl = _hass(monkeypatch, on=True)
    view, _ = _run(RC.async_view(hass))
    stored = {"version": 1, "links": [lk for lk in view["links"] if lk["kind"] != "passage"]}   # one link not stored yet
    mdl.data[rg.KEY] = stored
    cal = SimpleNamespace(data={"radio": {"connections": {"use": True, "why": "better", "sig": rg.signature(stored["links"])}}})
    hass.data[DOMAIN][DATA_CALIBRATION] = cal
    c = _Conn()
    _run(RC.ws_room_connections_get(hass, c, {"id": 1}))
    assert c.result["changed"] is True and c.result["in_use"] is True
    assert RC.usable(hass) == (rg.clean(stored)["links"], rg.signature(stored["links"]))
    cal.data["radio"]["connections"]["sig"] = rg.signature(view["links"])     # judged for the view, not what is stored
    _run(RC.ws_room_connections_get(hass, c, {"id": 2}))
    assert c.result["in_use"] is False and RC.usable(hass) is None
    hass.data[DOMAIN][DATA_SETTINGS].data[RC.SETTING] = False
    assert RC.usable(hass) is None


def test_where_the_robovacs_spots_decided_the_vote_reads_no_robovac_way(monkeypatch):
    hass, mdl = _hass(monkeypatch, on=True)
    view, _ = _run(RC.async_view(hass))
    mdl.data[rg.KEY] = view
    assert any(lk["source"] == "robovac" for lk in view["links"])
    verdict = {"use": True, "why": "better", "sig": rg.signature(view["links"])}
    hass.data[DOMAIN][DATA_CALIBRATION] = SimpleNamespace(data={"radio": {"connections": {**verdict, "by": "robot"}}})
    links, sig = RC.usable(hass)
    assert sig == verdict["sig"] and links == [lk for lk in rg.clean(view)["links"] if lk["source"] != "robovac"]
    hass.data[DOMAIN][DATA_CALIBRATION].data["radio"]["connections"]["by"] = "own"
    assert RC.usable(hass)[0] == rg.clean(view)["links"]


def test_an_edit_made_while_the_set_command_works_them_out_is_kept(monkeypatch):
    hass, mdl = _hass(monkeypatch)
    view, _ = _run(RC.async_view(hass))
    mdl.data[rg.KEY] = view
    door = next(lk for lk in view["links"] if lk["kind"] == "door" and {lk["a"], lk["b"]} == {"Hall", "Kitchen"})
    stairs = next(lk for lk in view["links"] if lk["kind"] == "stairs")
    real = RC.async_derive

    async def slow(h):
        out = await real(h)
        mdl.data[rg.KEY] = rg.edit(mdl.data[rg.KEY], {"do": "set", "id": door["id"], "enabled": False}, {})[0]
        return out
    monkeypatch.setattr(RC, "async_derive", slow)
    c = _Conn()
    _run(RC.ws_room_connections_set(hass, c, {"id": 1, "do": "set", "link": stairs["id"], "enabled": False}))
    got = {lk["id"]: lk["enabled"] for lk in mdl.data[rg.KEY]["links"]}
    assert c.error is None and got[door["id"]] is False and got[stairs["id"]] is False


def test_one_reader_of_the_setting():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    import re
    read = re.compile(r"""(get|_choice_on)\(\s*["']positioning_room_connections["']""")
    assert [p.name for p in root.glob("*.py") if read.search(p.read_text(encoding="utf-8"))] == []
    assert "def connections_on" not in (root / "fabric_refresh.py").read_text(encoding="utf-8")
    assert 'get(SETTING) is True' in (root / "room_connections.py").read_text(encoding="utf-8")


def test_a_house_with_only_its_robovacs_spots_is_judged_by_the_real_test(monkeypatch):
    # Nothing stubbed between the radio model's run and room_graph.judge: no calibration spot, one robovac clean.
    from custom_components.padspan_ha import fabric_judge as fj
    from custom_components.padspan_ha import robot_tighten
    from custom_components.padspan_ha import vacuum_import as vi
    from tests.test_radio_model import _house, _robot, _settle
    h = _house([])
    h.now = 1000.0
    monkeypatch.setattr(fr.time, "monotonic", lambda: h.now)
    clean = [{**p, "collected_at": f"2026-11-01T10:{i:02d}:00+00:00", "outing": "bo_1"} for i, p in enumerate(_robot(n=40))]

    async def _robovac(_hass):
        return copy.deepcopy(clean)
    monkeypatch.setattr(fr, "_readings", _robovac)
    monkeypatch.setattr(vi, "count_event_daily", lambda hass, w: None)

    async def _told(_hass):
        return None
    monkeypatch.setattr(robot_tighten, "async_fabric_changed", _told)
    links = [rg._link("door", "Kitchen", "Hall", "main", "main", "owner", "o1"),
             rg._link("door", "Office", "Bedroom", "main", "main", "owner", "o2")]
    h.hass.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"positioning_room_connections": True})
    h.hass.data[DOMAIN][DATA_MODEL].data = {rg.KEY: {"version": 1, "links": links}}
    assert _run(_settle(h, fr.FIRST_S + fr.SETTLE_S + fr.LOOK_S)) == 1
    r = h.cal.data["radio"]
    v = r["connections"]
    assert r["why"] == "too_few" and v["by"] == "robot" and v["moves"] >= fj.ROBOT_MIN and v["why"] in ("better", "kept")
    assert v["sig"] == rg.signature(rg.clean({"links": links})["links"])


def test_a_house_with_only_its_robovacs_spots_gets_the_connections_judged(monkeypatch):
    from tests.test_radio_model import _house, _settle
    for on in (False, True):
        h = _house([])
        h.now = 1000.0
        monkeypatch.setattr(fr.time, "monotonic", lambda h=h: h.now)

        async def _robovac(_hass):
            return [{"id": "beacon:1"}]
        monkeypatch.setattr(fr, "_readings", _robovac)
        from custom_components.padspan_ha import robot_tighten
        from custom_components.padspan_ha import vacuum_import as vi
        monkeypatch.setattr(vi, "count_event_daily", lambda hass, w: None)

        async def _told(_hass):
            return None
        monkeypatch.setattr(robot_tighten, "async_fabric_changed", _told)
        judged = []
        monkeypatch.setattr(rg, "judge", lambda points, site, geo, links, **kw: judged.append((points, kw["readings"])) or {
            "use": True, "why": "better", "sig": rg.signature(links)})
        h.hass.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"positioning_room_connections": on,
                                                                   "positioning_floor_choice": True})
        h.cal.data["radio"] = {"kind": "lines"}
        made = _run(_settle(h, fr.FIRST_S + fr.SETTLE_S + fr.LOOK_S))
        if not on:
            assert made == 0 and not judged and h.cal.data["radio"] == {"kind": "lines"}
            continue
        r = h.cal.data["radio"]
        assert made == 1 and judged == [([], [{"id": "beacon:1"}])]
        assert r["kind"] == "lines" and r["why"] == "too_few" and r["connections"]["use"] is True and "floors" not in r
        assert _run(_settle(h, 1200)) == 0                                    # judged: not again until something changes
