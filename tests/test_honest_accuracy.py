# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Honest accuracy (0.38.165): held-out score, the better method, "unsure",
and motion sensors + usual moves as a tie-breaker.

The score the Calibration tab has always shown is leave-one-out: one point
out, every other point in, including the dozens of near-copies a pinned
beacon records at the same spot. A near-copy answers for the point left out,
so the score reads close to perfect on the spots that were walked and says
nothing about the spots that were not. The held-out score takes out every
point within 1.5 m of the test spot (and the rest of a beacon's own points),
which is the test the evidence asks for.

The three new settings are off by default and, off, the pipeline must give
exactly what 0.38.164 gave: the golden digest below was recorded from
0.38.164's code on the same synthetic walk.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from custom_components.padspan_ha import presence_coordinator as pc_mod
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import (
    DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN,
)
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
from custom_components.padspan_ha.random_forest import RandomForestLocator


# ── a small house: Kitchen | Hall | Office along one floor ───────────────────

SCANNERS = {
    "k1": (1.0, 1.0), "k2": (4.0, 3.0), "h1": (6.5, 2.0),
    "o1": (10.0, 1.0), "o2": (12.0, 3.0),
}
S2A = {"k1": "Kitchen", "k2": "Kitchen", "h1": "Hall", "o1": "Office", "o2": "Office"}
S2F = {s: "main" for s in SCANNERS}
ROOMS = {"Kitchen", "Hall", "Office"}


def room_at(x: float, y: float, _floor: str = "main") -> str:
    if not (0.0 <= y <= 4.0) or not (0.0 <= x <= 13.0):
        return ""
    return "Kitchen" if x < 5.0 else "Hall" if x < 8.0 else "Office"


def rssi_at(x: float, y: float, rng: random.Random, sd: float = 2.0) -> dict[str, float]:
    out = {}
    for s, (sx, sy) in SCANNERS.items():
        d = max(0.5, math.hypot(x - sx, y - sy))
        out[s] = round(-59.0 - 25.0 * math.log10(d) + rng.gauss(0.0, sd), 1)
    return out


def cal_point(i: int, x: float, y: float, readings: dict[str, float], **extra) -> dict:
    p = {
        "id": f"p{i}", "map_id": "m", "floor_id": "main", "x_m": x, "y_m": y,
        "room": room_at(x, y), "label": "",
        "scanner_readings": [
            {"source": s, "name": s, "rssi_samples": [v], "mean_rssi": v,
             "std_rssi": 0.0, "sample_count": 5}
            for s, v in readings.items()
        ],
    }
    p.update(extra)
    return p


def calibration_points(seed: int = 3) -> list[dict]:
    """A walked grid, plus a pinned beacon's pile of near-copies."""
    rng = random.Random(seed)
    pts: list[dict] = []
    i = 0
    for x in (1.0, 3.0, 6.0, 7.5, 9.5, 11.5):
        for y in (1.0, 3.0):
            pts.append(cal_point(i, x, y, rssi_at(x, y, rng)))
            i += 1
    for _ in range(40):
        pts.append(cal_point(i, 2.0, 2.0, rssi_at(2.0, 2.0, rng, sd=0.5),
                             label="[auto] Beacon", device_id="b1"))
        i += 1
    return pts


def make_store(points: list[dict]) -> CalibrationStore:
    store = CalibrationStore.__new__(CalibrationStore)
    store.hass = MagicMock()
    store.hass.data = {DOMAIN: {}}
    store.store = MagicMock()
    store.data = {"points": list(points), "model": {}}
    store._rf = RandomForestLocator()
    store._model = None
    return store


def make_coord(settings: dict[str, Any] | None = None) -> PresenceCoordinator:
    hass = MagicMock()
    st = MagicMock()
    st.data = {"kalman_q": 0.125, "kalman_r": 8.0, **(settings or {})}
    model = MagicMock()
    model.beacon_room_from_geometry.side_effect = lambda x, y, f: room_at(x, y, f)
    cal = make_store(calibration_points())
    cal.hass = hass
    hass.data = {DOMAIN: {DATA_SETTINGS: st, DATA_MODEL: model, DATA_CALIBRATION: cal}}
    c = PresenceCoordinator(hass)
    c.update_interval = timedelta(seconds=10)
    c._pending_room_changes = []
    c._use_metres = True
    c._scanner_positions = {s: (x, y, "main") for s, (x, y) in SCANNERS.items()}
    c._floor_stack_idx = {"main": 0}
    c._floor_bases = {"main": 0.0}
    c._scanner_abs_z = {s: 2.3 for s in SCANNERS}
    c._floor_bounds = {"main": (0.0, 0.0, 13.0, 4.0)}
    c._room_centroids = {"Kitchen": (2.5, 2.0, "main"), "Hall": (6.5, 2.0, "main"),
                         "Office": (10.5, 2.0, "main")}
    return c


def walk(coord: PresenceCoordinator, seed: int = 11) -> list[Any]:
    """Two devices, 60 polls: one walks Kitchen -> Office and back, one sits
    in the Hall; every seventh poll only two scanners hear the walker."""
    rng = random.Random(seed)
    clock = [1000.0]
    rows: list[Any] = []
    with patch.object(pc_mod.time, "monotonic", lambda: clock[0]):
        for t in range(60):
            clock[0] += 10.0
            x = 1.0 + 11.0 * (t / 30.0) if t < 30 else 12.0 - 11.0 * ((t - 30) / 30.0)
            r1 = rssi_at(x, 2.0, rng, sd=3.0)
            if t % 7 == 3:
                r1 = dict(sorted(r1.items(), key=lambda kv: -kv[1])[:2])
            r2 = rssi_at(6.5, 1.5, rng, sd=3.0)
            for key, addr, r in (("walker", "AA:00:00:00:00:01", r1),
                                 ("sitter", "AA:00:00:00:00:02", r2)):
                room = coord._smooth_room(key, addr, {addr: r}, S2A, 3, 2, S2F, ROOMS)
                rows.append([
                    key, room, coord._room_confidence.get(key),
                    coord._rssi_margin_confidence.get(key),
                    coord._knn_position.get(key), coord._spatial_position.get(key),
                    coord._last_candidate.get(key),
                ])
    return rows


def digest(rows: list[Any]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


# Recorded from 0.38.164's presence_coordinator on walk() above, and again
# when room changes got faster (November 2026: the Kalman stage follows a move
# at once and discounts a lone fade, a seldom-heard scanner is held for its own
# gaps, a clear move next door takes half the vote), and once more when
# receiver reliability stopped marking a receiver wrong for every object in
# another room: every room, confidence and position of the walk is what it
# was, and only the per-room signal scores kept for diagnostics moved (they no
# longer carry the weakening of receivers that had done nothing wrong), and once
# more on 2026-12-11 when a pinned beacon's copies of one spot became one
# fingerprint: every room and solver position of the walk is what it was; only the
# fingerprint's own position moved, in 9 of 120 rows. With the three settings off,
# the pipeline must give exactly this.
GOLDEN_0_38_164 = "f398742bf700f3c5bc3fed87212094f1b1cd553b850c41b13fa11864392bb030"


def test_settings_off_give_exactly_what_0_38_164_gave():
    assert digest(walk(make_coord())) == GOLDEN_0_38_164


def test_settings_explicitly_off_are_the_same_as_absent():
    off = {"positioning_pick_better": False, "positioning_unsure": False,
           "positioning_sensor_fusion": False}
    assert digest(walk(make_coord(off))) == GOLDEN_0_38_164


def test_a_preferred_method_chosen_while_the_setting_is_off_changes_nothing():
    # The hourly held-out run also feeds the opt-in report, so it can pick a
    # method in a house that never turned Pick the better method on.
    c = make_coord()
    c._preferred_method = "knn"
    assert digest(walk(c)) == GOLDEN_0_38_164
    assert c._prefer_knn_now() is False


def test_each_setting_on_does_something():
    assert digest(walk(make_coord({"positioning_unsure": True}))) != GOLDEN_0_38_164
    c = make_coord({"positioning_pick_better": True})
    c._preferred_method = "knn"
    rows = walk(c)
    assert digest(rows) != GOLDEN_0_38_164
    assert any((r[6] or {}).get("source") == "knn" for r in rows)


# ── defaults and plumbing ────────────────────────────────────────────────────

from pathlib import Path  # noqa: E402

from custom_components.padspan_ha import heldout as H  # noqa: E402
from custom_components.padspan_ha import telemetry as T  # noqa: E402

_WWW = Path(H.__file__).resolve().parent / "www" / "padspan-ha"
NEW_KEYS = ("positioning_pick_better", "positioning_unsure", "positioning_sensor_fusion")


def test_all_three_are_off_by_default_and_accepted():
    from custom_components.padspan_ha import ws_settings as WS
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    src = Path(WS.__file__).read_text(encoding="utf-8")
    for k in NEW_KEYS:
        assert DEFAULT_SETTINGS[k] is False
        assert f'vol.Optional("{k}"): bool' in src
    assert ('for _hk in ("positioning_pick_better", "positioning_unsure", '
            '"positioning_sensor_fusion")') in src


def test_the_settings_card_offers_them_and_says_they_are_off():
    js = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    card = js[js.index("// ── Honest accuracy"):js.index("// ── Presence Poll Interval")]
    for k in NEW_KEYS:
        assert f'"{k}"' in card
    assert "Pick the better method for this house" in card
    assert "settings[key] === true" in card and "All off by default" in card


def test_the_held_out_line_sits_beside_the_existing_score():
    cal = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    assert 'statGrid.appendChild(stat(t("Est. Accuracy")' in cal          # unchanged
    assert "Tested on spots it hasn't seen" in cal
    qa = (_WWW / "views" / "qa.js").read_text(encoding="utf-8")
    assert '_propBar("Distance Accuracy"' in qa and "Tested on spots it hasn't seen" in qa


# ── the held-out score ───────────────────────────────────────────────────────

def _site() -> H.SpatialSite:
    return H.SpatialSite(positions={s: (x, y, "main") for s, (x, y) in SCANNERS.items()},
                         fit_sources=set(SCANNERS), ref=-59.0, n_exp=2.5,
                         abs_z={s: 2.3 for s in SCANNERS}, floor_bases={"main": 0.0})


def test_held_out_reads_worse_than_leave_one_out_on_duplicate_heavy_data():
    pts = calibration_points()
    loo = make_store(pts).loo_accuracy()
    ho = H.evaluate(pts, room_at=room_at, site=_site(), source_area=S2A)
    # Leave-one-out: a near-copy answers for every beacon point left out.
    assert loo["median_error_m"] < 0.1
    assert ho["knn"]["median_error_m"] > loo["median_error_m"] + 1.0
    assert ho["knn"]["rooms_right_pc"] / 100 < loo["room_confusion"]["overall_accuracy"]


def test_the_beacon_pile_is_one_test_spot_and_is_held_out_whole():
    pts = calibration_points()
    ho = H.evaluate(pts, room_at=room_at)
    assert ho["knn"]["spots"] == 12 + 1
    beacon = next(i for i, p in enumerate(pts) if p.get("device_id") == "b1")
    train = H.held_in(pts, beacon)
    assert not any(p.get("device_id") == "b1" for p in train)
    assert all(math.hypot(p["x_m"] - 2.0, p["y_m"] - 2.0) > H.HELDOUT_RADIUS_M for p in train)


def test_the_held_out_test_never_changes_calibration_data():
    import copy
    pts = calibration_points()
    before = copy.deepcopy(pts)
    H.evaluate(pts, room_at=room_at, site=_site(), source_area=S2A)
    assert pts == before
    c = make_coord()
    cal = c.hass.data[DOMAIN][DATA_CALIBRATION]
    snap = copy.deepcopy(cal.data)
    c._last_source_to_area = dict(S2A)
    res = c.heldout_compute()
    assert res and res["knn"] and res["spatial"]
    assert cal.data == snap


def test_too_few_points_is_no_score():
    assert H.evaluate(calibration_points()[:3]) is None


def _res(kr, sr, km=1.0, sm=1.0, n=20):
    return {"knn": {"rooms_right_pc": kr, "median_error_m": km, "median_all_m": km, "room_spots": n},
            "spatial": {"rooms_right_pc": sr, "median_error_m": sm, "median_all_m": sm, "room_spots": n}}


def test_better_needs_a_clear_win_and_a_tie_keeps_what_is_in_use():
    assert H.better_method(_res(90, 80)) == "knn"
    assert H.better_method(_res(80, 90)) == "spatial"
    assert H.better_method(_res(85, 83)) == "tie"
    assert H.better_method(_res(85, 83, km=1.0, sm=2.0)) == "knn"
    assert H.better_method(_res(90, 80, n=5)) is None
    assert H.next_preferred("spatial", _res(90, 80)) == "knn"
    assert H.next_preferred("knn", _res(85, 83)) == "knn"      # no flip on noise
    assert H.next_preferred("knn", None) == "knn"
    assert H.next_preferred("knn", _res(70, 90)) == "spatial"


def test_a_spot_not_placed_is_a_miss_in_the_verdict():
    """2026-12-22: the median the two methods are compared by is over every spot tested, one not placed the furthest
    off of all; the median shown stays over the spots placed. On the owner's 96 spots (2026-12-16) the spatial solve
    placed 65 and was called better at 5.3 m against k-NN's 6.5 m; over all 96 it was 10.7 m."""
    knn = H._summary([2.0] * 20, 10, 20, 20)
    sp = H._summary([0.5] * 8 + [4.0] * 4, 10, 20, 20)                    # 12 of 20 placed
    assert (sp["placed"], sp["median_error_m"], sp["median_all_m"]) == (12, 0.5, 4.0)
    assert knn["median_all_m"] == knn["median_error_m"] == 2.0, "every spot placed: the same median, the same verdict"
    assert H.better_method({"knn": knn, "spatial": sp}) == "knn"         # by the median shown it was spatial
    # Half or more not placed: further off than any distance.
    half = H._summary([0.1] * 10, 10, 20, 20)
    assert half["median_all_m"] is None and half["median_error_m"] == 0.1
    assert H.better_method({"knn": knn, "spatial": half}) == "knn"
    assert H.better_method({"knn": half, "spatial": knn}) == "spatial"
    assert H.better_method({"knn": half, "spatial": dict(half)}) == "tie"
    # Rooms right still first: the unplaced spots already count against it there.
    assert H.better_method({"knn": knn, "spatial": {**half, "rooms_right_pc": 60}}) == "spatial"


def test_the_refresh_runs_only_while_something_uses_it():
    c = make_coord()
    c.hass.async_create_task = MagicMock()
    c._maybe_refresh_heldout()
    c.hass.async_create_task.assert_not_called()
    for key in ("positioning_pick_better", "telemetry_enabled"):
        c = make_coord({key: True})
        c.hass.async_create_task = MagicMock()
        c._maybe_refresh_heldout()
        assert c.hass.async_create_task.call_count == 1
        c.hass.async_create_task.call_args.args[0].close()


def test_the_tabs_never_wait_for_a_held_out_run():
    c = make_coord()
    c.hass.async_create_task = MagicMock()
    clock = [5000.0]
    with patch.object(pc_mod.time, "monotonic", lambda: clock[0]):
        assert c.heldout_cached() is None                    # none yet: start one
        assert c.hass.async_create_task.call_count == 1
        c.hass.async_create_task.call_args.args[0].close()
        c._heldout_running = True
        assert c.heldout_cached() is None                    # one at a time
        assert c.hass.async_create_task.call_count == 1
        c._heldout_running = False
        c._heldout, c._heldout_mono = {"knn": {"spots": 13}}, clock[0]
        clock[0] += 30.0
        assert c.heldout_cached() == {"knn": {"spots": 13}, "age_s": 30}
        assert c.hass.async_create_task.call_count == 1      # fresh: nothing to do
        clock[0] += 600.0
        assert c.heldout_cached()["age_s"] == 630            # stale: the old one now,
        assert c.hass.async_create_task.call_count == 2      # a new one behind it
        c.hass.async_create_task.call_args.args[0].close()
    pkg = Path(H.__file__).parent
    for name in ("ws_calibration.py", "ws_diagnostics.py"):
        src = (pkg / name).read_text(encoding="utf-8")
        assert "heldout_cached()" in src and "await coord.async_heldout" not in src \
            and "await _pc.async_heldout" not in src


def test_a_failing_run_waits_like_a_good_one_instead_of_every_poll():
    import asyncio
    c = make_coord({"positioning_pick_better": True})
    calls = []

    async def boom(fn, *a):
        calls.append(fn)
        raise RuntimeError("no")
    c.hass.async_add_executor_job = boom
    asyncio.run(c.async_heldout(3600.0))
    assert len(calls) == 1 and c._heldout is None and c._heldout_mono > 0
    asyncio.run(c.async_heldout(3600.0))
    assert len(calls) == 1 and not c._heldout_running
    c.hass.async_create_task = MagicMock()
    c._maybe_refresh_heldout()
    c.hass.async_create_task.assert_not_called()


def test_the_executor_gets_copies_taken_on_the_event_loop():
    import asyncio
    c = make_coord()
    c._last_source_to_area = dict(S2A)
    seen = []

    async def run(fn, *a):
        # The loop goes on changing the coordinator while the job runs.
        c._scanner_positions.clear()
        c._last_source_to_area.clear()
        c.hass.data[DOMAIN][DATA_CALIBRATION].data["points"] = []
        seen.append(fn)
        return fn(*a)
    c.hass.async_add_executor_job = run
    res = asyncio.run(c.async_heldout())
    assert getattr(seen[0], "func", None) is H.evaluate     # not a bound method reading self
    assert res and res["knn"]["spots"] == 13 and res["spatial"]


def _big_house(n: int, seed: int = 5) -> list[dict]:
    """n points over two floors of the small house, two thirds of them in
    beacon piles of fifty."""
    rng = random.Random(seed)
    pts: list[dict] = []
    for i in range(n // 3):
        x, y = rng.uniform(0.0, 13.0), rng.uniform(0.0, 4.0)
        fl = "main" if i % 2 else "up"
        pts.append(cal_point(i, x, y, rssi_at(x, y, rng), floor_id=fl))
    b = 0
    while len(pts) < n:
        x, y = rng.uniform(0.0, 13.0), rng.uniform(0.0, 4.0)
        for _ in range(min(50, n - len(pts))):
            pts.append(cal_point(len(pts), x, y, rssi_at(x, y, rng, sd=0.5),
                                 label="[auto] B", device_id=f"b{b}"))
        b += 1
    return pts


def test_a_big_calibration_is_sampled_across_rooms_the_same_way_every_run():
    import time as _t
    from custom_components.padspan_ha.calibration_store import KNN_K
    pts = _big_house(5000)
    site = _site()
    # What made it fast, counted (the same on any machine): the spatial sums built once, not once per spot, and each
    # spot's k-NN run over its few nearest held-in prints, never the whole house.
    real_knn, knn_sizes = CalibrationStore.knn_locate, []
    def knn_locate(store, *a, **kw):
        knn_sizes.append(len(store.data["points"]))
        return real_knn(store, *a, **kw)
    # The time is this process's CPU time, not the wall clock: a machine busy with the rest of the suite (-n auto)
    # took 11.5 s of wall clock for what is about 3 s of work.
    t0 = _t.process_time()
    with (patch.object(CalibrationStore, "knn_locate", knn_locate),
          patch.object(site, "fit_terms", wraps=site.fit_terms) as fit_terms):
        ho = H.evaluate(pts, room_at=room_at, site=site, source_area=S2A)
    took = _t.process_time() - t0
    assert ho["knn"]["spots"] <= H.MAX_TEST_SPOTS == 400
    assert fit_terms.call_count == 1
    assert 0 < len(knn_sizes) <= H.MAX_TEST_SPOTS and max(knn_sizes) <= KNN_K + H._KNN_SPARE, knn_sizes[:10]
    assert took < 10.0         # was ~20 s for 5000 points before the sample + sums (60 spots then, 400 now)
    assert H.evaluate(pts, room_at=room_at, site=_site(), source_area=S2A) == ho
    spots = list(range(len(pts)))
    picked = H.sample_spots(pts, spots)
    assert picked == H.sample_spots(pts, spots)
    groups = {(p["floor_id"], p["room"]) for p in pts}
    assert {(pts[i]["floor_id"], pts[i]["room"]) for i in picked} == groups
    assert H.sample_spots(pts, spots[:40]) == spots[:40]          # under the cap: all


def test_the_quick_k_nn_pass_finds_what_knn_locate_over_every_held_in_point_finds():
    for pts in (calibration_points(), _big_house(900, seed=8)):
        fps = [CalibrationStore._readings_to_map(p, frozenset()) for p in pts]
        prints = H._Fingerprints(fps)
        for i in H.sample_spots(pts, list(range(len(pts))), 40):
            train = H.held_in(pts, i)
            kept = {id(p) for p in train}
            out = {j for j, p in enumerate(pts) if id(p) not in kept}
            cand = prints.nearest(fps[i], out, 3 + H._KNN_SPARE)
            full = CalibrationStore.knn_locate(H._HeldIn(train, frozenset()), fps[i])
            quick = CalibrationStore.knn_locate(
                H._HeldIn([pts[j] for j in cand], frozenset()), fps[i])
            assert quick == full


def test_spatial_fits_off_the_sums_match_fits_rebuilt_from_the_held_in_points():
    pts = _big_house(600, seed=9)
    site = _site()
    terms = site.fit_terms(pts, frozenset())
    for i in (0, 150, 420):
        train = H.held_in(pts, i)
        kept = {id(p) for p in train}
        out = {j for j, p in enumerate(pts) if id(p) not in kept}
        rebuilt = site.fits_without(site.fit_terms(train, frozenset()), set())
        assert site.fits_without(terms, out) == rebuilt


# ── unsure ───────────────────────────────────────────────────────────────────

def test_unsure_keeps_the_room_and_says_why():
    c = make_coord({"positioning_unsure": True})
    addr = "AA:00:00:00:00:09"
    with patch.object(pc_mod.time, "monotonic", lambda: 5000.0):
        for _ in range(4):
            c._smooth_room("d", addr, {addr: rssi_at(1.5, 2.0, random.Random(1), 0.5)},
                           S2A, 3, 2, S2F, ROOMS)
        assert c._confirmed_room["d"] == "Kitchen" and "d" not in c._room_unsure
        office = dict(sorted(rssi_at(11.5, 2.0, random.Random(2), 0.5).items(),
                             key=lambda kv: -kv[1])[:2])
        for _ in range(6):
            c._smooth_room("d", addr, {addr: office}, S2A, 3, 2, S2F, ROOMS)
    assert c._room_unsure["d"] == "few_scanners"
    assert c._confirmed_room["d"] == "Kitchen"


def test_unsure_lets_go_when_the_same_new_room_keeps_coming():
    # A device in a corner only two scanners hear must still change rooms.
    c = make_coord({"positioning_unsure": True})
    addr = "AA:00:00:00:00:09"
    office = dict(sorted(rssi_at(11.5, 2.0, random.Random(2), 0.5).items(),
                         key=lambda kv: -kv[1])[:2])
    with patch.object(pc_mod.time, "monotonic", lambda: 5000.0):
        for _ in range(4):
            c._smooth_room("d", addr, {addr: rssi_at(1.5, 2.0, random.Random(1), 0.5)},
                           S2A, 3, 2, S2F, ROOMS)
        held = []
        for _ in range(12):
            c._smooth_room("d", addr, {addr: office}, S2A, 3, 2, S2F, ROOMS)
            held.append(c._confirmed_room["d"])
    assert held[:pc_mod._UNSURE_HOLD_POLLS - 1] == ["Kitchen"] * (pc_mod._UNSURE_HOLD_POLLS - 1)
    assert held[-1] == "Office" and c._room_unsure["d"] == "few_scanners"


def test_unsure_reaches_the_entity_and_the_snapshot_only_when_set():
    pkg = Path(H.__file__).parent
    sensor = (pkg / "sensor.py").read_text(encoding="utf-8")
    assert 'if obj.get("room_unsure"):\n            attrs["room_unsure"] = obj["room_unsure"]' in sensor
    assert '"room_unsure",' in (pkg / "snapshot_builder.py").read_text(encoding="utf-8")


# ── sensor fusion + the transition prior ─────────────────────────────────────

def _fusion_coord(corr: dict[str, Any], prior: dict[str, float] | None = None):
    from custom_components.padspan_ha.const import DATA_ADAPTIVE
    c = make_coord({"positioning_sensor_fusion": True})
    c._room_corroborated = lambda r: corr.get(r)
    ad = MagicMock()
    ad.transition_prior.return_value = prior or {}
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = ad
    return c


def test_fusion_breaks_a_near_tie_toward_the_room_with_motion():
    c = _fusion_coord({"Hall": True, "Kitchen": False})
    assert c._fusion_nudge("Kitchen", "Kitchen", {"Kitchen": -60.0, "Hall": -62.0}) == "Hall"


def test_fusion_never_picks_a_room_the_radios_put_far_behind_or_do_not_hear():
    c = _fusion_coord({"Office": True, "Garden": True, "Kitchen": False})
    assert c._fusion_nudge("Kitchen", None, {"Kitchen": -60.0, "Office": -70.0}) == "Kitchen"


def test_fusion_keeps_the_candidate_on_an_even_score():
    c = _fusion_coord({})
    assert c._fusion_nudge("Kitchen", "Kitchen", {"Kitchen": -60.0, "Hall": -61.0}) == "Kitchen"


def test_fusion_uses_the_learned_moves():
    # From the Hall this device has gone to the Office, never to the Kitchen.
    c = _fusion_coord({}, prior={"Office": 1.0, "Kitchen": 0.0})
    assert c._fusion_nudge("Kitchen", "Hall", {"Kitchen": -60.0, "Office": -61.0}) == "Office"


def test_fusion_on_in_a_house_with_no_sensors_changes_nothing():
    c = make_coord({"positioning_sensor_fusion": True})
    c._room_corroborated = lambda r: None
    assert digest(walk(c)) == GOLDEN_0_38_164


# ── the opt-in report: buckets only, only where they apply ───────────────────

def test_report_buckets_are_words_from_the_list():
    pts = calibration_points()
    b = H.report_buckets(H.evaluate(pts, room_at=room_at, site=_site(), source_area=S2A))
    assert set(b) <= {"knn_room", "knn_med", "sp_room", "sp_med", "better", "untest", "disagree", "knn_unplaced", "sp_unplaced"}
    assert b["knn_unplaced"] in H.COUNT_BUCKETS and b["sp_unplaced"] in H.COUNT_BUCKETS     # spots each could not place
    assert b["better"] in H.BETTER_WORDS and b["knn_room"] in H.ROOM_BUCKETS
    assert H.report_buckets(None) is None
    assert H.room_bucket(94.9) == "85_95" and H.median_bucket(0.4) == "lt1"


def test_the_report_refuses_a_heldout_word_off_the_list():
    import pytest
    T.assert_shareable({"install_id": "", "env": {"heldout": {"knn_room": "ge95", "better": "knn", "untest": "3_5", "disagree": "0"}}})
    with pytest.raises(ValueError):
        T.assert_shareable({"install_id": "", "env": {"heldout": {"knn_room": "97"}}})
    with pytest.raises(ValueError):
        T.assert_shareable({"install_id": "", "env": {"heldout": {"untest": "Garage"}}})


def test_the_settings_are_reported_as_on_only():
    for k, w in (("positioning_pick_better", "pick_better"), ("positioning_unsure", "unsure"),
                 ("positioning_sensor_fusion", "fusion")):
        assert T._FEATURE_ON_ONLY[k] == w
    assert T.PERF_METRICS["pos_unsure_pc"] == ("pos_unsure", ("p50", "p95"))
    assert T.PERF_METRICS["fusion_changes"] == ("fusion_chg", ("per_h",))
