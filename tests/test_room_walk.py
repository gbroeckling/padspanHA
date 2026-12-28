"""Walk a room (room_walk.py, setting calibration_room_walk, on by default since 2026-11-22).

The walk only ever adds points the user confirmed, marked source="room_walk";
replacing a walk touches only that room's room_walk points; every other
calibration point stays exactly as it was. Off, nothing changes anywhere.
"""

from __future__ import annotations

import asyncio
import copy
import json
import random
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import room_walk as RW
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_calibration as WC
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MAPS, DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"


class _Model:
    def map_frac_to_metres(self, x, y, map_id):
        return (x * 10.0, y * 10.0)

    def metres_to_map_frac(self, x, y, map_id):
        return (x / 10.0, y / 10.0)

    def room_geometry_m(self):
        return {"Lounge": {"type": "poly", "floor_id": "ground",
                           "points_m": [[0, 0], [4, 0], [4, 2], [0, 2], [0, 0]]},
                "Office": {"type": "circle", "floor_id": "ground", "cx_m": 7.0, "cy_m": 1.0, "r_m": 1.0}}

    def room_meta(self):
        return {}

    def floor_base_elevations_m(self):
        return {"ground": 0.0}


def _store(points):
    s = CalibrationStore.__new__(CalibrationStore)
    s.hass = SimpleNamespace(data={})
    s.store = AsyncMock()
    s.data = {"points": copy.deepcopy(points), "model": {"k": 1}}
    s._model = _Model()
    s._async_train_rf = AsyncMock()
    s.async_backup_first = AsyncMock(return_value="bk_test")   # a walk replaced or removed: tests/test_calibration_changes.py
    return s


def _pt(pid, room, readings, **extra):
    return {"id": pid, "map_id": "m", "x_frac": 0.2, "y_frac": 0.3, "x_m": 2.0, "y_m": 3.0,
            "floor_id": "ground", "room": room, "label": "", "device_id": "phone",
            "scanner_readings": [{"source": s, "name": s, "rssi_samples": [v] * 5, "mean_rssi": v,
                                  "std_rssi": 0.0, "sample_count": 5} for s, v in readings.items()],
            **extra}


EXISTING = [
    _pt("cp_kitchen", "Kitchen", {"a": -50.0, "b": -80.0}),
    _pt("cp_auto", "Office", {"a": -85.0, "b": -55.0}, label="[auto] tag"),
    _pt("cp_walk_office", "Office", {"a": -84.0, "b": -56.0}, source="room_walk", walk_id="rw_old"),
]


def _polls(base, n=90, seed=1):
    rnd = random.Random(seed)
    return [{s: v + rnd.uniform(-3, 3) for s, v in base.items()} for _ in range(n)]


def _run(coro):
    return asyncio.run(coro)


# ── The pure part, on synthetic walks ───────────────────────────────────────

def test_polls_are_cleaned_and_masked():
    polls = RW.clean_polls([{"a": -60, "b": "x", "c": True, "d": 5.0, "gone": -70}, "junk", {}],
                           excluded=frozenset({"gone"}))
    assert polls == [{"a": -60.0}, {}]


def test_summary_counts_and_says_how_distinct_the_room_is():
    walk = _polls({"a": -52.0, "b": -79.0})
    s = RW.summarize(walk, "Lounge", EXISTING)
    assert s["polls"] == 90 and s["samples"] == 180 and s["scanners"] == 2 and s["enough"]
    assert s["nearest_room"] == "Kitchen" and s["looks"] == "similar"   # it reads like the kitchen
    far = RW.summarize(_polls({"a": -70.0, "b": -70.0, "c": -60.0}), "Hall", EXISTING)
    assert far["looks"] == "distinct" and far["gap_db"] >= RW.DISTINCT_DB
    assert RW.summarize(walk, "Office", EXISTING)["previous_walk_points"] == 1
    assert not RW.summarize(walk[:5], "Lounge", EXISTING)["enough"]
    assert RW.summarize(walk, "Lounge", [])["looks"] == "unknown"


def test_the_walk_is_cut_into_consecutive_slices():
    walk = _polls({"a": -60.0}, n=60)
    sl = RW.slice_readings(walk)
    assert len(sl) == RW.WALK_SLICES
    assert sum(len(r[0]["rssi_samples"]) for r in sl) == 60
    assert sl[0][0]["rssi_samples"] == [p["a"] for p in walk[:10]]


# ── Saving: only room_walk points, only after confirm, nothing else touched ──

def _walk_pts(n=90):
    return [{"map_id": "m", "x_frac": 0.5, "y_frac": 0.5, "floor_id": "ground", "device_id": "phone",
             "duration_s": 15, "scanner_readings": r}
            for r in RW.slice_readings(_polls({"a": -60.0, "b": -65.0}, n=n))]


def test_save_adds_only_room_walk_points_and_leaves_the_rest_untouched():
    s = _store(EXISTING)
    res = _run(s.async_add_room_walk("Lounge", _walk_pts()))
    assert res["added"] == RW.WALK_SLICES and res["replaced"] == 0
    assert s.data["points"][:3] == EXISTING           # byte-for-byte as they were
    new = s.data["points"][3:]
    assert all(p["source"] == "room_walk" and p["room"] == "Lounge" and p["walk_id"] == res["walk_id"]
               and p["label"] == "[walk] Lounge" for p in new)
    assert s.data["model"] == {"k": 1}


def test_a_room_with_a_walk_is_refused_without_confirm():
    s = _store(EXISTING)
    try:
        _run(s.async_add_room_walk("Office", _walk_pts()))
        raise AssertionError("should refuse")
    except ValueError as e:
        assert "already has a walk" in str(e)
    assert s.data["points"] == EXISTING
    s.store.async_save.assert_not_called()


def test_replace_touches_only_that_rooms_walk_points():
    s = _store(EXISTING + [_pt("cp_walk_kitchen", "Kitchen", {"a": -49.0}, source="room_walk")])
    res = _run(s.async_add_room_walk("Office", _walk_pts(), replace=True))
    ids = [p["id"] for p in s.data["points"]]
    assert res["replaced"] == 1 and "cp_walk_office" not in ids
    assert ids[:3] == ["cp_kitchen", "cp_auto", "cp_walk_kitchen"]   # the Office [auto] point stays
    assert s.data["points"][0] == EXISTING[0] and s.data["points"][1] == EXISTING[1]


def test_remove_takes_only_that_rooms_walk():
    s = _store(EXISTING)
    assert _run(s.async_remove_room_walk("Kitchen")) == 0
    assert _run(s.async_remove_room_walk("Office")) == 1
    assert s.data["points"] == EXISTING[:2]


def test_an_ordinary_point_save_is_unchanged():
    s = _store([])
    p = _run(s.async_add_point({"map_id": "m", "x_frac": 0.5, "y_frac": 0.5, "room": "Den", "source": "room_walk",
                                "scanner_readings": [{"source": "a", "rssi_samples": [-60, -61, -62]}]}))
    assert "source" not in p and "walk_id" not in p


# ── Walk points train k-NN only, never the path-loss fits ─────────────────────

class _ScannerModel(_Model):
    def scanner_positions_m(self):
        return {"a": {"x_m": 0.0, "y_m": 0.0}}

    def scanner_absolute_z_m(self):
        return {}


def _surveyed():
    # Real spots along a line from scanner a, RSSI on a clean -59 - 25*log10(d).
    import math
    return [_pt(f"cp{i}", "Kitchen", {"a": -59.0 - 25.0 * math.log10(d)}, x_m=d, y_m=0.0)
            for i, d in enumerate((1.0, 2.0, 3.0, 5.0, 8.0))]


def _walked():
    # A walk sits at the room's middle but was heard all over it: its RSSI
    # says nothing about the distance from the middle to the scanner.
    return [_pt(f"rw{i}", "Office", {"a": -95.0 + i}, x_m=1.5, y_m=0.0, source="room_walk", walk_id="rw_x")
            for i in range(6)]


def test_walk_points_never_feed_the_path_loss_fit():
    from custom_components.padspan_ha.heldout import SpatialSite
    plain, walked = _store(_surveyed()), _store(_surveyed() + _walked())
    plain._model = walked._model = _ScannerModel()
    assert plain.fit_path_loss("a") is not None
    assert walked.fit_path_loss("a") == plain.fit_path_loss("a")
    site = SpatialSite(positions={"a": (0.0, 0.0, "ground")}, fit_sources={"a"}, ref=-59.0, n_exp=2.5)
    pts = _surveyed() + _walked()
    per, sums = site.fit_terms(pts, frozenset())["a"]
    assert set(per) == set(range(5)) and sums == site.fit_terms(_surveyed(), frozenset())["a"][1]


def test_walk_points_still_train_knn():
    from custom_components.padspan_ha.heldout import _HeldIn
    pts = [_pt(f"cp{i}", "Kitchen", {"a": -50.0 - i, "b": -80.0}) for i in range(4)] +         [_pt(f"rw{i}", "Office", {"a": -82.0 - i, "b": -52.0}, x_m=7.0, y_m=1.0, source="room_walk")
         for i in range(6)]
    hit = CalibrationStore.knn_locate(_HeldIn(pts, frozenset()), {"a": -83.0, "b": -53.0}, k=3)
    assert hit and hit["nearest_room"] == "Office"


def test_before_and_after_a_walk_are_scored_on_the_same_spots():
    from custom_components.padspan_ha import heldout as H
    base = [_pt(f"cp{i}", "Kitchen" if i % 2 else "Office",
                {"a": -50.0 - 4 * i, "b": -80.0 + 4 * i}, x_m=2.0 * i, y_m=0.0) for i in range(8)]
    before = H.evaluate(base)
    after = H.evaluate(base + _walked())
    assert before and after and after["knn"]["spots"] == before["knn"]["spots"] == 8
    assert after["knn"]["room_spots"] == before["knn"]["room_spots"]


# ── The websocket commands ──────────────────────────────────────────────────

def _house(on, points=EXISTING, maps=({"id": "m", "floor_id": "ground"},)):
    st = SimpleNamespace(data={**DEFAULT_SETTINGS, "calibration_room_walk": on})
    cal = _store(points)
    coord = SimpleNamespace(_heldout={"knn": {"rooms_right_pc": 70, "spots": 30}}, heldout_cached=MagicMock(),
                            heldout_rerun=MagicMock(return_value=3), async_heldout=AsyncMock())
    cal.hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st}})
    ms = SimpleNamespace(list_maps=lambda: [dict(m) for m in maps])
    return SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st, DATA_CALIBRATION: cal, DATA_MODEL: _Model(),
                                          DATA_MAPS: ms, "presence_coordinator": coord}}), cal


def _conn():
    return MagicMock(user=SimpleNamespace(is_admin=True))


def _save_msg(**kw):
    return {"id": 1, "room": "Lounge", "map_id": "m", "device_id": "phone", "duration_s": 90,
            "polls": _polls({"a": -60.0}), "replace": False, **kw}


def test_off_the_commands_do_nothing():
    for handler, msg in ((WC.ws_calibration_room_walk_preview, {"id": 1, "room": "Lounge", "polls": []}),
                         (WC.ws_calibration_room_walk_save, _save_msg())):
        hass, cal = _house(False)
        conn = _conn()
        _run(handler(hass, conn, msg))
        assert conn.send_error.call_args.args[1] == "off"
        assert cal.data["points"] == EXISTING
        cal.store.async_save.assert_not_called()


def test_save_puts_the_walk_at_the_fabric_rooms_middle_and_never_waits_on_a_retest():
    hass, cal = _house(True)
    conn = _conn()
    _run(WC.ws_calibration_room_walk_save(hass, conn, _save_msg()))
    r = conn.send_result.call_args.args[1]
    assert r["ok"] and r["added"] == RW.WALK_SLICES and r["heldout_before"]["knn"]["rooms_right_pc"] == 70
    assert r["heldout_seq"] == 3
    assert cal.data["points"][:3] == EXISTING
    assert cal.data["room_walk"] == {"before": {"knn": {"rooms_right_pc": 70}}, "walk_id": r["walk_id"]}
    new = cal.data["points"][3:]
    assert all((p["x_m"], p["y_m"], p["floor_id"], p["map_id"]) == (2.0, 1.0, "ground", "m") for p in new)
    assert new[0]["x_frac"] == 0.2 and new[0]["y_frac"] == 0.1
    coord = hass.data[DOMAIN]["presence_coordinator"]
    coord.heldout_rerun.assert_called_once_with()         # the re-test starts in the background
    coord.async_heldout.assert_not_called()             # and is never waited for


def test_a_walk_off_the_picked_plans_picture_is_kept_in_metres_alone():
    """A room beyond the plan picked in Beacon and floor (a floor of several plans): the walk keeps no plan, never that
    plan with its place pulled to the picture's edge (the store clamps a fraction to 0..1)."""
    class _Wide(_Model):
        def room_geometry_m(self):
            return {**super().room_geometry_m(),
                    "Porch": {"type": "circle", "floor_id": "ground", "cx_m": 14.0, "cy_m": 1.0, "r_m": 1.0}}
    hass, cal = _house(True)
    hass.data[DOMAIN][DATA_MODEL] = _Wide()
    conn = _conn()
    _run(WC.ws_calibration_room_walk_save(hass, conn, _save_msg(room="Porch")))
    assert conn.send_result.call_args.args[1]["ok"] and cal.data["points"][:3] == EXISTING
    new = cal.data["points"][3:]
    assert new and all((p["map_id"], p["x_m"], p["y_m"], p["floor_id"]) == ("", 14.0, 1.0, "ground") for p in new)


# Two plans side by side on the ground floor (m 0..10 m across, b 10..20 m), a third (c) over m's left half with the
# Lounge traced on it, a LiDAR scan (s) over all of it with the Lounge too, a plan with no scale (u) and one upstairs.
_PLACE = {"m": (0.0, 10.0), "b": (10.0, 10.0), "c": (0.0, 5.0), "s": (-5.0, 40.0), "o": (0.0, 30.0)}
_TFS = {k: {"origin_x_m": ox, "origin_y_m": 0.0, "scale_x_m": w, "scale_y_m": 10.0, "rotation_rad": 0.0, "shear_rad": 0.0}
        for k, (ox, w) in _PLACE.items()}
_PLANS = ({"id": "s", "floor_id": "ground", "kind": "scan", "room_bounds": {"Lounge": {}}}, {"id": "m", "floor_id": "ground"},
          {"id": "b", "floor_id": "ground"}, {"id": "c", "floor_id": "ground", "room_bounds": {"Lounge": {"type": "poly"}}},
          {"id": "u", "floor_id": "ground", "room_bounds": {"Porch": {}}}, {"id": "o", "floor_id": "upper"})


def _to_frac(x, y, mid):
    from custom_components.padspan_ha.model_store import ModelStore
    return ModelStore.metres_to_map_frac(SimpleNamespace(data={"map_transforms": _TFS}), x, y, mid)


@pytest.mark.parametrize("room, picked, want", [
    ("Lounge", "m", ("c", 0.4, 0.1)),     # its room's plan first, where it holds the middle (never the scan)
    ("Office", "m", ("m", 0.7, 0.1)),     # traced nowhere: the picked plan
    ("Office", "b", ("m", 0.7, 0.1)),     # the picked plan doesn't hold it: any that does
    ("Porch", "m", ("b", 0.4, 0.1)),      # beyond the picked plan, on the next one (u has no scale, o is upstairs)
    ("Deck", "o", None),                  # on no ground floor plan but the scan: metres alone
])
def test_a_walk_is_kept_on_the_plan_that_holds_its_rooms_middle(room, picked, want):
    """Walk a room kept the plan picked in Beacon and floor only (0.38.370: pulled to that plan's edge, then in metres
    alone): on a floor of several plans the room's own plan, or the one that holds it, is passed over. Now the same rule
    as Pin & Listen's and Roam's (calibration.js _planFrac)."""
    class _Floor(_Model):
        def metres_to_map_frac(self, x, y, map_id):
            return _to_frac(x, y, map_id)

        def room_geometry_m(self):
            return {"Lounge": {"type": "circle", "floor_id": "ground", "cx_m": 2.0, "cy_m": 1.0, "r_m": 1.0},
                    "Office": {"type": "circle", "floor_id": "ground", "cx_m": 7.0, "cy_m": 1.0, "r_m": 1.0},
                    "Porch": {"type": "circle", "floor_id": "ground", "cx_m": 14.0, "cy_m": 1.0, "r_m": 1.0},
                    "Deck": {"type": "circle", "floor_id": "ground", "cx_m": 25.0, "cy_m": 1.0, "r_m": 1.0}}
    hass, cal = _house(True, points=[], maps=_PLANS)
    hass.data[DOMAIN][DATA_MODEL] = _Floor()
    conn = _conn()
    _run(WC.ws_calibration_room_walk_save(hass, conn, _save_msg(room=room, map_id=picked)))
    assert conn.send_result.call_args.args[1]["ok"]
    got = {(p["map_id"], round(p["x_frac"], 6), round(p["y_frac"], 6)) for p in cal.data["points"]}
    assert got == {want or ("", 0.5, 0.5)}, got
    assert all((p["x_m"], p["floor_id"]) == (geo["cx_m"], "ground") for p in cal.data["points"]
               for geo in [_Floor().room_geometry_m()[room]])


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_walks_plan_rule_is_calibrations(tmp_path):
    """room_walk.plan_frac and calibration.js _planFrac, on one table: the same plan and place, or none, for each."""
    cal_js = _WWW / "views" / "calibration.js"
    src = cal_js.read_text(encoding="utf-8")
    cases = [(p, f, x, y, r) for p in ("m", "b", "c", "s", "u", "")
             for (f, x, y, r) in (("ground", 2.0, 1.0, "Lounge"), ("ground", 7.0, 5.0, "Office"), ("ground", 14.0, 1.0, "Porch"),
                                  ("ground", 25.0, 1.0, ""), ("ground", -2.0, 1.0, "Lounge"), ("upper", 20.0, 3.0, ""),
                                  ("ground", 10.0, 10.0, "Hall"))]
    want = [RW.plan_frac(_PLANS, _to_frac, f, x, y, r, p) for (p, f, x, y, r) in cases]
    want = [[w[0], round(w[1], 6), round(w[2], 6)] if w else None for w in want]
    views = cal_js.parent
    script = (f"const FD = await import({json.dumps((views / 'robovac_link.js').as_uri())});\n"
              f"const PV = await import({json.dumps((views / 'plan_viewer.js').as_uri())});\n"
              f"const {{ metresToMapFrac, mapFracToMetres }} = await import({json.dumps((views / 'stack_transform.js').as_uri())});\n"
              + src[src.index("function _measuredPlans("):src.index("/** The floor's rooms (FD.roomShapes)")]
              + src[src.index("function _planFrac("):src.index("/** The house's held-out room scoreboard")]
              + f"const ctx = {{ state: {{ model: {{ map_transforms: {json.dumps(_TFS)} }}, maps: {{ list: {json.dumps(list(_PLANS))} }} }} }};\n"
              + f"const cases = {json.dumps(cases)};\n"
              + "console.log(JSON.stringify(cases.map(([p, f, x, y, r]) => { const g = _planFrac(ctx, p, f, x, y, r);"
                " return g ? [g.id, Math.round(g.x * 1e6) / 1e6, Math.round(g.y * 1e6) / 1e6] : null; })));\n")
    (tmp_path / "run.mjs").write_text(script, encoding="utf-8")
    r = subprocess.run([shutil.which("node"), str(tmp_path / "run.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == want, [(c, g, w) for c, g, w in zip(cases, got, want) if g != w]
    assert sum(1 for w in want if w) >= 15 and sum(1 for w in want if not w) >= 8, want


def test_a_room_with_no_fabric_shape_is_refused():
    hass, cal = _house(True)
    conn = _conn()
    _run(WC.ws_calibration_room_walk_save(hass, conn, _save_msg(room="Attic")))
    assert conn.send_error.call_args.args[1] == "no_room" and cal.data["points"] == EXISTING


def test_room_centre():
    assert RW.room_centre_m({"points_m": [[0, 0], [4, 0], [4, 2], [0, 2], [0, 0]]}) == (2.0, 1.0)
    assert RW.room_centre_m({"cx_m": 1, "cy_m": 2}) == (1.0, 2.0)
    assert RW.room_centre_m({"points_m": [[0, 0]]}) is None and RW.room_centre_m(None) is None


def test_save_without_confirm_on_a_walked_room_asks_first():
    hass, cal = _house(True)
    conn = _conn()
    _run(WC.ws_calibration_room_walk_save(hass, conn, _save_msg(room="Office")))
    assert conn.send_error.call_args.args[1] == "exists" and cal.data["points"] == EXISTING


def test_a_short_walk_is_not_saved():
    hass, cal = _house(True)
    conn = _conn()
    _run(WC.ws_calibration_room_walk_save(hass, conn, _save_msg(polls=_polls({"a": -60.0}, n=3))))
    assert conn.send_error.call_args.args[1] == "too_short" and cal.data["points"] == EXISTING


# ── Field signal ─────────────────────────────────────────────────────────────

def test_report_buckets_only_when_on_and_walked():
    on = {"calibration_room_walk": True}
    assert RW.report_buckets({}, EXISTING, "up") is None
    assert RW.report_buckets(on, EXISTING[:2], "up") is None
    assert RW.report_buckets(on, EXISTING, "up") == {"walks": "1", "change": "up"}
    assert RW.report_buckets(on, EXISTING, None) == {"walks": "1"}
    assert RW.change_word({"knn": {"rooms_right_pc": 80}}, {"knn": {"rooms_right_pc": 81}}) == "same"
    assert RW.change_word(None, {"knn": {"rooms_right_pc": 81}}) is None


def test_the_report_vocabulary_is_closed():
    T.assert_shareable({"env": {"room_walk": {"walks": "2_3", "change": "down"}}})
    for bad in ({"walks": "3"}, {"rooms": "1"}, {"walks": "1", "change": "Kitchen"}):
        try:
            T.assert_shareable({"env": {"room_walk": bad}})
            raise AssertionError(bad)
        except ValueError:
            pass
    assert T._FEATURE_ON_ONLY["calibration_room_walk"] == "room_walk"


# ── On by default (2026-11-22), once for an install from before ─────────────

def test_on_by_default():
    assert DEFAULT_SETTINGS["calibration_room_walk"] is True
    assert DEFAULT_SETTINGS["room_walk_default_v1_applied"] is False


_WALK_PT = {"source": RW.SOURCE, "room": "Lounge"}


@pytest.mark.parametrize("stored, points, want", [
    (False, [], True),                                  # off only because it was the default
    (False, [{"source": "manual", "room": "Lounge"}], True),
    (False, [_WALK_PT], False),                         # a walk saved: it was on, someone turned it off
    (True, [_WALK_PT], True),
    (True, [], True),
])
def test_the_one_time_default_keeps_a_chosen_off(stored, points, want):
    from custom_components.padspan_ha.settings_store import room_walk_default_stamp
    data = {**DEFAULT_SETTINGS, "calibration_room_walk": stored}
    assert room_walk_default_stamp(data, points) is True
    assert data["calibration_room_walk"] is want and data["room_walk_default_v1_applied"] is True
    # Once: an off chosen after it stays off, walks or not.
    data["calibration_room_walk"] = False
    assert room_walk_default_stamp(data, []) is False and data["calibration_room_walk"] is False


async def test_the_one_time_default_is_saved_once_calibration_loads():
    from custom_components.padspan_ha.settings_store import SettingsStore
    saved: list = []
    st = SettingsStore.__new__(SettingsStore)
    st.data = {**DEFAULT_SETTINGS, "calibration_room_walk": False}
    st.store = SimpleNamespace(async_save=AsyncMock(side_effect=lambda d: saved.append(dict(d))))
    await st.async_room_walk_default_once([])
    await st.async_room_walk_default_once([])
    assert len(saved) == 1 and saved[0]["calibration_room_walk"] is True and saved[0]["room_walk_default_v1_applied"]
    init = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "__init__.py").read_text(encoding="utf-8")
    # The start's load goes through calibration's one loader (calibration_store.async_get_store); whichever load makes
    # the store asks it with the points as read, before the store is in hass.data (its own mark makes it once).
    at = init.index("async def _init_calibration")
    assert "await _cal_store(hass)" in init[at:init.index("return (DATA_CALIBRATION", at)]
    cal_src = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "calibration_store.py").read_text(encoding="utf-8")
    steps = cal_src[cal_src.index("async def _async_once_steps"):cal_src.index("async def async_get_store")]
    assert "async_room_walk_default_once(cal_store.data" in steps
    getter = cal_src[cal_src.index("async def async_get_store"):]
    assert "await cal_store.async_setup_fast()\n        await _async_once_steps(hass, cal_store)" in getter


@pytest.mark.parametrize("pressed", [False, True], ids=["owner_off", "owner_on"])
def test_the_one_time_default_never_overrides_the_owners_press(pressed):
    """The once applies only while the setting was never the owner's: a press of Walk a room, on or off, before the
    once ran (it runs when calibration loads, which can be long after the start) is kept at the next calibration
    load and every start after it."""
    from tests.test_settings_refusals import send
    from custom_components.padspan_ha.settings_store import room_walk_default_stamp
    # A house from before the default: the switch stored off, the once not run yet.
    got = send({"calibration_room_walk": pressed},
               start={"calibration_room_walk": False, "room_walk_default_v1_applied": False})
    assert not got["error"] and got["written"] and got["written"][-1].get("room_walk_default_v1_applied") is True
    data = dict(got["data"])
    room_walk_default_stamp(data, [])            # the next calibration load
    assert data["calibration_room_walk"] is pressed


def test_restore_and_bright_import_keep_the_stamp():
    cc = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    for name in ("ws_backup.py", "bright_import.py"):
        assert 'data["room_walk_default_v1_applied"] = True' in (cc / name).read_text(encoding="utf-8"), name


def test_the_tab_and_the_module_only_load_when_on():
    src = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert "const _walkOn = ctx.state.settings?.calibration_room_walk === true;" in src
    assert 'if (_walkOn) TABS.push(["walk", t("Walk a room")]);' in src
    assert 'if (cs.tab === "walk" && _walkOn)' in src
    assert 'import(`./calibration_walk.js${' in src and 'from "./calibration_walk.js' not in src


# ── The panel module, run under node ────────────────────────────────────────

_NODE = shutil.which("node")


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_walk_module_samples_and_draws(tmp_path):
    shutil.copy(_WWW / "views" / "calibration_walk.js", tmp_path / "calibration_walk.mjs")
    (tmp_path / "run.mjs").write_text(r"""
const W = await import('./calibration_walk.mjs');
const ok = (c, m) => { if (!c) { console.error('FAIL ' + m); process.exit(1); } };
// a stand-in for calibration.js's _acceptCalSample: drop a repeat of the same ad
const accept = (last, src, info) => { const p = last[src]; last[src] = info.rssi; return p !== info.rssi; };
const last = {};
ok(JSON.stringify(W.walkRow({a: {rssi: -60}, b: {rssi: -70}}, last, accept)) === '{"a":-60,"b":-70}', 'row');
ok(JSON.stringify(W.walkRow({a: {rssi: -60}, b: {rssi: -71}}, last, accept)) === '{"b":-71}', 'dedup');
ok(W.ringSvg(0.5, '45').includes('>45</text>') && W.ringSvg(2, 'x').includes('stroke-dashoffset="0.0"'), 'ring');
ok(W.summaryText({samples: 9, scanners: 1, polls: 9, looks: 'similar', nearest_room: 'Den', gap_db: 2.1})
   .startsWith('9 samples from 1 receiver over 9 polls. Reads much like Den'), 'summary');  // "receiver": review 2026-11-11, C7
// a tiny el(): text of the tree, enough to see what each state draws
const el = (tag, attrs, kids) => ({ tag, attrs: attrs || {}, kids: [].concat(kids ?? []), appendChild(k) { this.kids.push(k); },
  addEventListener() {}, set innerHTML(v) { this.kids.push(v); } });
const text = (n) => typeof n === 'string' ? n : (n && n.kids ? n.kids.map(text).join(' ') : '');
const geo = { Den: { floor_id: 'f1', points_m: [[0,0],[1,0],[1,1]] }, Hall: { floor_id: 'f2', points_m: [[0,0],[1,0],[1,1]] },
              Shed: { floor_id: 'f1', points_m: [] } };
ok(JSON.stringify(W.walkRooms(geo, 'f1')) === '["Den"]' && W.walkRooms(geo, '').length === 2, 'rooms');
ok(W.coversSave({seq: 3}, 3) && W.coversSave({seq: 4}, 3) && !W.coversSave({seq: 2}, 3)
   && !W.coversSave({age_s: 0}, 3) && !W.coversSave(null, 3) && !W.coversSave({seq: 3}, null), 'covers');
ok(!W.walkLeft({state: {view: 'calibration'}}, {tab: 'walk'}) && W.walkLeft({state: {view: 'live'}}, {tab: 'walk'})
   && W.walkLeft({state: {view: 'calibration'}}, {tab: 'model'}), 'left');
ok(W.changeWord({knn: {rooms_right_pc: 70}}, {knn: {rooms_right_pc: 80}}) === 'up' && W.changeWord(null, {}) === null, 'change');
const ctx = { state: { maps: { list: [{ id: 'm', floor_id: 'f1' }] }, model: { room_geometry_m: geo } }, actions: {},
              helpers: { helpBtn: () => el('button', {}, '?') } };
const h = { heldoutLine: () => null };
ok(text(W.renderWalk(ctx, el, {}, {points: []}, h)).includes('Setup required'), 'needs setup');
const idle = text(W.renderWalk(ctx, el, {deviceId: 'p', mapId: 'm'}, {points: [{source: 'room_walk', room: 'Den'}]}, h));
ok(idle.includes('Den (walked)') && !idle.includes('Hall') && idle.includes('Start walking'), 'idle ' + idle);
// the carry and moved-receiver tips come in from calibration.js (h.tips), before Start
const tipped = text(W.renderWalk(ctx, el, {deviceId: 'p', mapId: 'm'}, {points: []}, {...h, tips: (e) => e('ul', {}, 'TIPS')}));
ok(tipped.indexOf('TIPS') >= 0 && tipped.indexOf('TIPS') < tipped.indexOf('Start walking'), 'tips ' + tipped);
const walking = text(W.renderWalk(ctx, el, {deviceId: 'p', mapId: 'm', _walk: {phase: 'walking', room: 'Den', polls: []}}, {points: []}, h));
ok(walking.includes('screen off') && !walking.includes('hand'), 'walking ' + walking);
console.log('ok');
""", encoding="utf-8")
    r = subprocess.run([_NODE, str(tmp_path / "run.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr + r.stdout


def test_a_walk_saved_mid_run_gets_a_rerun_and_the_stale_run_does_not_count():
    from tests.test_honest_accuracy import make_coord
    c = make_coord()
    tasks = []
    c.hass.async_create_task = lambda coro: tasks.append(coro)
    started = []

    async def run(fn, *a):
        started.append(fn)
        if len(started) == 1:
            assert c.heldout_rerun() == 1        # the walk is saved while this run goes
            assert not tasks                     # queued behind it, not started beside it
        return fn(*a)
    c.hass.async_add_executor_job = run
    _run(c.async_heldout(0.0))
    assert c.heldout_cached(1e9)["seq"] == 0     # the run that read the old points
    assert len(tasks) == 1
    _run(tasks.pop())
    assert len(started) == 2 and c.heldout_cached(1e9)["seq"] == 1 and not tasks
    assert c.heldout_rerun() == 2 and len(tasks) == 1   # idle: starts straight away
    tasks.pop().close()


def test_no_seq_until_a_rerun_is_asked_for():
    from tests.test_honest_accuracy import make_coord
    c = make_coord()
    c._heldout, c._heldout_mono = {"knn": {"spots": 1}}, 1.0
    c.hass.async_create_task = MagicMock()
    assert "seq" not in c.heldout_cached(1e12)


def test_the_report_change_is_the_pair_stored_at_walk_time():
    from tests.test_honest_accuracy import make_coord
    c = make_coord()
    c.hass.async_create_task = MagicMock()
    cal = c.hass.data[DOMAIN][DATA_CALIBRATION]
    cal.store.async_save = AsyncMock()

    async def run(fn, *a):
        return fn(*a)
    c.hass.async_add_executor_job = run
    rw = {"before": {"knn": {"rooms_right_pc": 0}}, "walk_id": "rw_x"}
    cal.data["room_walk"] = rw
    _run(c.async_heldout(0.0))                     # the walk's points are not in yet
    assert "after" not in rw and cal.store.async_save.call_count == 0
    cal.data["points"] = cal.data["points"] + [{**cal.data["points"][0], "id": "w", "source": "room_walk",
                                                "walk_id": "rw_x"}]
    _run(c.async_heldout(0.0))
    after = rw["after"]["knn"]["rooms_right_pc"]
    assert isinstance(after, (int, float)) and cal.store.async_save.call_count == 1
    c._heldout = {"knn": {"rooms_right_pc": -50}}  # weeks later the score moves; the record does not
    _run(c.async_heldout(0.0))
    assert rw["after"]["knn"]["rooms_right_pc"] == after and cal.store.async_save.call_count == 1
    src = Path(T.__file__).read_text(encoding="utf-8")
    seg = src[src.index("from .room_walk import change_word"):][:300]
    assert '_rwd.get("after")' in seg and "_heldout" not in seg


def test_the_card_and_changelog_say_off_keeps_saved_walks():
    card = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    assert "keeps saved walks in positioning" in card and "use Remove on that room's walk" in card
    from custom_components.padspan_ha.build_info import EDITION
    if EDITION != "full":       # a Bright tree carries its own changelog
        return
    log = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
    sec = log[log.index("## 0.38.167"):log.index("## 0.38.166")]
    assert "keeps saved walks in positioning" in sec and "Remove on that room's walk" in sec


def test_remove_finds_a_long_room_name_the_way_save_stored_it():
    long = "R" * 150
    s = _store(EXISTING)
    _run(s.async_add_room_walk(long, _walk_pts()))
    assert s.data["points"][-1]["room"] == long[:120]
    assert _run(s.async_remove_room_walk(long)) == RW.WALK_SLICES
    assert s.data["points"] == EXISTING


def test_leaving_calibration_stops_the_walk_loop():
    src = (_WWW / "views" / "calibration_walk.js").read_text(encoding="utf-8")
    loop = src[src.index("const loop = async"):]
    assert loop.index("walkLeft(ctx, cs)") < loop.index("refreshSnapshot")
