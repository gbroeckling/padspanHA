# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The rooms' connections in a house (room_connections.py): gathered from the stores, the owner's view that writes
nothing, his edits stored, derived again only while the setting is on, judged by the house's own test
(fabric_refresh.py) and carried through a renamed or removed room."""

from __future__ import annotations

import asyncio
import copy
from datetime import timedelta
from types import SimpleNamespace

import pytest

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
    assert out["connections"]["poll"] == {"fingerprints": False, "prefer_fingerprints": False, "forest": False,
                                          "floor_loss": False}


def test_the_test_is_told_what_the_live_vote_reads_beside_a_reading(monkeypatch):
    """fabric_refresh.live_poll reads what presence_coordinator._smooth_room reads: the receivers' rooms, the fingerprint
    match from KNN_MIN_POINTS points, preferred only with positioning_pick_better and the fingerprints found better,
    the random forest where chosen and trained, adaptive_floor_detection."""
    from custom_components.padspan_ha.presence_rules import KNN_MIN_POINTS
    hass, mdl = _hass(monkeypatch, on=True)
    mdl.get_scanner_mappings = lambda: ({"s1": "Hall"}, {"s1": "g"})
    cal = SimpleNamespace(data={"points": [{}] * (KNN_MIN_POINTS - 1)}, rf_trained=True)
    hass.data[DOMAIN][DATA_CALIBRATION] = cal
    coord = SimpleNamespace(hass=hass, _preferred_method="knn")
    st = hass.data[DOMAIN][DATA_SETTINGS].data
    p = fr.live_poll(coord)
    assert p.source_area == {"s1": "Hall"} and p.source_floor == {"s1": "g"} and not p.fingerprints and not p.forest
    cal.data["points"].append({})
    st.update(positioning_algorithm="rf", adaptive_floor_detection=True)
    p = fr.live_poll(coord)
    assert p.fingerprints and p.forest and p.floor_loss and not p.prefer_fingerprints
    st["positioning_pick_better"] = True
    assert fr.live_poll(coord).prefer_fingerprints and fr.live_poll(coord, mappings=False).source_area == {}


def test_links_changed_since_they_were_judged_are_judged_again(monkeypatch):
    links = rg.merge(None, rg.derive(rg.House(ROOMS, FLOORS, META), openings=OPENINGS))[0]
    hass, _mdl = _hass(monkeypatch, on=True, stored=links)
    poll = {"fingerprints": False, "prefer_fingerprints": False, "forest": False, "floor_loss": False}
    verdict = {"sig": rg.signature(links["links"]), "vote": [8, 5], "use": True, "poll": dict(poll)}
    hass.data[DOMAIN][DATA_CALIBRATION] = SimpleNamespace(data={"radio": {"connections": verdict}})
    coord = SimpleNamespace(hass=hass, update_interval=timedelta(seconds=5))
    hass.data[DOMAIN][DATA_SETTINGS].data["room_change_delay_s"] = 40
    assert fr._connections_judged(coord)
    hass.data[DOMAIN][DATA_SETTINGS].data["room_change_delay_s"] = 90         # another Room Change Delay: replayed again
    assert not fr._connections_judged(coord)
    hass.data[DOMAIN][DATA_SETTINGS].data["room_change_delay_s"] = 40
    # What the vote reads beside a reading changed (here the fingerprint match preferred by the owner's choice): the
    # spots' polls are other polls, judged again. Back as it was: the verdict stands.
    hass.data[DOMAIN][DATA_SETTINGS].data["positioning_pick_better"] = True
    coord._preferred_method = "knn"
    assert not fr._connections_judged(coord)
    coord._preferred_method = "spatial"
    assert fr._connections_judged(coord)
    # A verdict from v0.38.370 to 372 has no "poll": the test that made it replayed no spot's poll, so it is not this
    # test's answer, and is judged again. It stays in use until the new answer is in (room_connections.usable).
    del verdict["poll"]
    assert not fr._connections_judged(coord)
    assert RC.usable(hass) is not None
    verdict["poll"] = dict(poll)
    links["links"][0]["enabled"] = False
    assert not fr._connections_judged(coord)
    hass.data[DOMAIN][DATA_SETTINGS].data["positioning_room_connections"] = False
    assert fr._connections_judged(coord)                                      # off: nothing to judge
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


# ── the merged choices together ──────────────────────────────────────────────────────────────────────────────────────

def test_walls_shape_and_connections_together_each_judged_with_what_runs(monkeypatch):
    # The house's shape on the corrected walls with the same room lookup; the connections on the site the shape made,
    # with that lookup and the outdoor rooms the vote reads.
    from custom_components.padspan_ha import fabric_judge as fj
    from custom_components.padspan_ha import house_shape as hs
    from custom_components.padspan_ha import materials as mat
    drawn, corrected, shaped = SimpleNamespace(n="drawn"), SimpleNamespace(n="corrected"), SimpleNamespace(n="shaped")
    seen = {}

    def room_at(x, y, f):
        return ""
    monkeypatch.setattr(fj, "rooms", lambda geo, inner=False: seen.update(innermost=inner) or room_at)
    monkeypatch.setattr(mat, "judge", lambda pts, site, at, **k: seen.update(walls=(site, at)) or {"use": True, "corr": {"brick": 3.0}})
    monkeypatch.setattr(mat, "with_corrections", lambda site, corr: corrected if (site, corr) == (drawn, {"brick": 3.0}) else None)
    monkeypatch.setattr(fj, "judge", lambda pts, site, at, **k: seen.update(kinds=(site, at)) or {})
    monkeypatch.setattr(fj, "choose", lambda res, current: ("lines", "kept"))
    monkeypatch.setattr(hs, "judge_all", lambda pts, site, geo, rd, ex, kind, shape, res, cleans, room_at=None: (
        seen.update(shape=(site, room_at)) or ({"floor_loss": {"use": True}}, shaped)))
    monkeypatch.setattr(rg, "judge", lambda pts, site, geo, links, **k: seen.update(links=(site, k["room_at"], k["outdoor"])) or {
        "use": True, "why": "better", "sig": "s"})
    out = fr.work([{"id": "p"}], drawn, ROOMS, [], frozenset(), "lines", shape=SimpleNamespace(on=("floor_loss",)), cleans=[],
                  materials=True, innermost=True, links=[{"a": "x"}], outdoor=frozenset({"Yard"}))
    assert seen == {"innermost": True, "walls": (drawn, room_at), "kinds": (corrected, room_at),
                    "shape": (corrected, room_at), "links": (shaped, room_at, frozenset({"Yard"}))}
    assert out["materials"]["use"] and out["floor_loss"] == {"use": True} and out["connections"]["outdoor"] == ["Yard"]


def _robovac_house(monkeypatch, settings):
    """No calibration spot, one owner's link, a robovac spot; the connections' test stubbed (judged: its outdoor rooms)."""
    from custom_components.padspan_ha import house3d_store
    from custom_components.padspan_ha import robot_tighten
    from custom_components.padspan_ha import vacuum_import as vi
    from tests.test_radio_model import _house, _site
    h = _house([])
    h.now = 1000.0
    monkeypatch.setattr(fr.time, "monotonic", lambda: h.now)

    async def _robovac(_hass):
        return [{"id": "beacon:1"}]
    monkeypatch.setattr(fr, "_readings", _robovac)

    async def _nothing(*_a):
        return []
    monkeypatch.setattr(fr, "_cleans", _nothing)

    async def h3(_hass):
        return SimpleNamespace(data={"pieces": {}})
    monkeypatch.setattr(house3d_store, "async_get_store", h3)
    monkeypatch.setattr(vi, "count_event_daily", lambda hass, w: None)

    async def _told(_hass):
        return None
    monkeypatch.setattr(robot_tighten, "async_fabric_changed", _told)
    h.judged = []
    monkeypatch.setattr(rg, "judge", lambda points, site, geo, links, **kw: h.judged.append(kw["outdoor"]) or {
        "use": True, "why": "better", "sig": rg.signature(links)})
    h.coord.spatial_site = lambda src, walls=None, learned=True: _site()     # learned=False: the walls as drawn
    mdl = h.hass.data[DOMAIN][DATA_MODEL]
    mdl.room_meta, mdl.floor_base_elevations_m, mdl.floor_stack_index = (lambda: {}), (lambda: {"main": 0.0}), (lambda: {"main": 0})
    mdl.data = {rg.KEY: {"version": 1, "links": [rg._link("door", "Kitchen", "Hall", "main", "main", "owner", "o1")]}}
    h.hass.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"positioning_room_connections": True, **settings})
    return h


@pytest.mark.parametrize("switches", [("positioning_wall_materials",),
                                      ("positioning_floor_loss", "positioning_heights", "positioning_stairs"),
                                      ("positioning_wall_materials", "positioning_floor_loss", "positioning_heights",
                                       "positioning_stairs", "positioning_floor_choice")])
def test_a_house_with_only_its_robovacs_spots_and_the_walls_or_the_shape_on_is_made_once(monkeypatch, switches):
    # Neither is judged without calibration spots: what the watch compares must be what the run kept, or it would ask
    # again at every look.
    from tests.test_radio_model import _settle
    h = _robovac_house(monkeypatch, {s: True for s in switches})
    assert _run(_settle(h, fr.FIRST_S + fr.SETTLE_S + fr.LOOK_S)) == 1
    r = h.cal.data["radio"]
    assert r["why"] == "too_few" and r["connections"]["use"] is True and len(h.judged) == 1
    assert "materials" not in r and "floors" not in r and "floor_loss" not in r
    assert (r.get("shape") or "") == fr.shape_sig(h.hass, h.hass.data[DOMAIN][DATA_MODEL]) != ".?"
    assert _run(_settle(h, 1200)) == 0                               # made once, then left alone


def test_with_the_outdoor_rooms_on_the_connections_test_takes_their_moves_as_the_vote_does(monkeypatch):
    # Both switches on: the test is given the outdoor rooms the vote reads, keeps them with its answer, and asks again
    # when they change or the switch goes off.
    from tests.test_radio_model import _settle
    h = _robovac_house(monkeypatch, {"positioning_outdoor_rooms": True})
    outdoor = {"Hall": "open"}
    h.hass.data[DOMAIN][DATA_MODEL].outdoor_rooms = lambda: dict(outdoor)
    assert _run(_settle(h, fr.FIRST_S + fr.SETTLE_S + fr.LOOK_S)) == 1
    assert h.judged == [frozenset({"Hall"})] and h.cal.data["radio"]["connections"]["outdoor"] == ["Hall"]
    assert _run(_settle(h, 1200)) == 0
    outdoor["Office"] = "covered"
    assert _run(_settle(h, fr.SETTLE_S + fr.LOOK_S)) == 1 and h.judged[-1] == frozenset({"Hall", "Office"})
    h.hass.data[DOMAIN][DATA_SETTINGS].data["positioning_outdoor_rooms"] = False
    assert _run(_settle(h, fr.SETTLE_S + fr.LOOK_S)) == 1 and h.judged[-1] == frozenset()
    assert "outdoor" not in h.cal.data["radio"]["connections"]
    assert _run(_settle(h, 1200)) == 0


def test_drawn_links_name_rooms_as_live_positions_do(monkeypatch):
    # A closet drawn over the bedroom round it, a door in the closet's wall: the room through it is the closet only
    # while positioning_innermost_room is on, as the vote and the robovac's crossings name it.
    rooms = {"Bedroom": {"type": "poly", "floor_id": "g", "points_m": [[0, 0], [6, 0], [6, 4], [0, 4]]},
             "Closet": {"type": "poly", "floor_id": "g", "points_m": [[4, 0], [6, 0], [6, 2], [4, 2]]},
             "Hall": {"type": "poly", "floor_id": "g", "points_m": [[6, 0], [9, 0], [9, 4], [6, 4]]}}
    openings = {"door_00000001": {"kind": "door", "floor_id": "g", "a_m": [6, 0.5], "b_m": [6, 1.5]}}
    hass, mdl = _hass(monkeypatch, on=True)
    mdl.room_geometry_m = lambda: copy.deepcopy(rooms)
    from custom_components.padspan_ha import house3d_store

    async def h3(_hass):
        return SimpleNamespace(data={"openings": copy.deepcopy(openings), "pieces": {}})
    monkeypatch.setattr(house3d_store, "async_get_store", h3)
    monkeypatch.setattr(RC, "_passages", lambda _h: [])
    got = {}
    for inner in (False, True):
        hass.data[DOMAIN][DATA_SETTINGS].data["positioning_innermost_room"] = inner
        got[inner] = {frozenset((lk["a"], lk["b"])) for lk in _run(RC.async_derive(hass)) if lk["kind"] == "door"}
    assert got == {False: {frozenset(("Bedroom", "Hall"))}, True: {frozenset(("Closet", "Hall"))}}
