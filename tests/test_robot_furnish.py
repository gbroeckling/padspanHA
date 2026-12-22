"""Furniture from the robot vacuum's map (robot_furnish.py; the owner, 2026-11-30).

On a made-up house (tests/robot_furnish_fixture.py, never a real robot's map): what one render finds and what it
suggests each shape is, the history that offers only what two renders or more saw, the robot's own named furniture,
and the gate (the Robot vacuum add-on, the switch, a robot linked) on house3d_get and house3d_edit.
"""

from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.padspan_ha import licence
from custom_components.padspan_ha import robot_furnish as RF
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN, FREE_BASICS_FROM_TS
from tests import robot_furnish_fixture as FX
from tests.test_house3d_edit import disk  # noqa: F401  (the 3D house's on-disk store fixture)

LINK = {"enabled": True, "map_id": "m1", "floor_id": "main", "to_m": [0.001, 0.0, 0.0, 0.0, 0.001, 0.0],
        "read": "camera_attrs", "ref": "camera.robot_map", "vacuum_entity": "vacuum.robot"}


def _shapes(which: str = "a") -> list[dict]:
    return RF.ranked(RF.extract(FX.render(which), FX.TO_WORLD, FX.ROOMS), FX.ROOMS)


def _near(shapes: list[dict], x: float, y: float, r: float = 0.4) -> dict | None:
    got = [s for s in shapes if math.dist((s["cx"], s["cy"]), (x, y)) <= r]
    return got[0] if len(got) == 1 else None


def _top(s: dict) -> str:
    return s["kinds"][0]["kind"]


# ── one render ────────────────────────────────────────────────────────────────

def test_a_bed_enclosed_by_floor_in_a_bedroom_is_a_bed_its_foot_to_the_room() -> None:
    bed = _near(_shapes(), 2.3, 1.05)
    assert bed and bed["src"] == "hole" and _top(bed) == "bed" and bed["confidence"] == "likely"
    assert (bed["long"], bed["short"]) == (2.1, 1.6)
    assert bed["rot_short"] == 0.0, "the bed's foot faces the room (+y), its head on the wall"


def test_a_small_block_beside_the_bed_is_a_nightstand() -> None:
    ns = _near(_shapes(), 1.125, 0.275)
    assert ns and _top(ns) == "nightstand" and ns["confidence"] == "likely"


def test_an_l_block_is_a_sectional_sofa_with_its_return_on_the_side_the_shape_has() -> None:
    sofa = _near(_shapes(), 7.5, 2.35)
    assert sofa and sofa["fill"] < RF.L_FILL and _top(sofa) == "sofa"
    L = sofa["l"]
    assert (L["width_m"], L["depth_m"]) == (3.0, 2.3)
    assert L["params"] == {"sectional": "l_right", "run_d_m": 0.9, "return_w_m": 0.9}
    assert L["rotation"] == 180.0, "its front faces the empty corner (-y)"
    # The return is at the -x end; for a piece turned 180° the across axis u is -x, so the return is on +u: l_right.
    u = (math.cos(math.radians(L["rotation"])), math.sin(math.radians(L["rotation"])))
    assert u[0] < -0.99
    assert sofa["kinds"][0]["params"]["sectional"] == "l_right"


def test_the_mirrored_l_is_the_other_side() -> None:
    """The same house drawn the other way round (x' = 12 - x, through a mirrored link): its return on the other side."""
    to_world = [-FX.CELL, 0.0, 12 + FX.PAD, 0.0, FX.CELL, -FX.PAD]
    rooms = [{**r, "pts": [[12 - p[0], p[1]] for p in r["pts"]]} for r in FX.ROOMS]
    got = RF.ranked(RF.extract(FX.render("b"), to_world, rooms), rooms)
    sofa = _near(got, 12 - 7.5, 2.35)
    assert sofa and sofa["l"]["params"]["sectional"] == "l_left" and sofa["l"]["rotation"] == 180.0
    assert _top(_near(got, 12 - 2.3, 1.05)) == "bed" and _near(got, 12 - 8.1, 5.75)["kinds"][0]["label"] == "Island"


def test_legs_are_a_table_and_chairs() -> None:
    t = _near(_shapes(), 10.0, 1.5, 0.3)
    assert t and t["src"] == "legs" and t["legs"] == 10 and _top(t) == "table" and t["confidence"] == "likely"
    assert 1.7 <= t["short"] <= t["long"] <= 2.1


def test_a_strip_against_a_kitchen_wall_is_a_counter_run_out_to_the_wall() -> None:
    c = _near(_shapes(), 8.25, 7.7)
    assert c and c["src"] == "block" and c["against_wall"] and _top(c) == "base_cabinet" and c["confidence"] == "likely"
    assert (c["long"], c["short"]) == (4.5, 0.6)
    assert c["rot_long"] == 180.0, "its front faces into the kitchen"


def test_a_big_free_standing_block_by_the_kitchen_with_stools_at_one_end_is_an_island() -> None:
    isl = _near(_shapes(), 8.1, 5.75)
    assert isl and isl["kinds"][0] == {"kind": "base_cabinet", "label": "Island"} and isl["confidence"] == "likely"
    assert (isl["long"], isl["short"]) == (3.2, 1.5)


def test_without_the_stools_the_island_is_only_a_maybe() -> None:
    shapes = [s for s in RF.extract(FX.render("b"), FX.TO_WORLD, FX.ROOMS) if not (s["src"] == "legs" and s["cx"] > 10.1 and s["cy"] > 4)]
    isl = _near(RF.ranked(shapes, FX.ROOMS), 8.1, 5.75)
    assert isl and isl["kinds"][0]["label"] == "Island" and isl["confidence"] == "maybe"


def test_an_outdoor_room_and_a_room_never_reached_offer_nothing() -> None:
    assert _near(_shapes(), 2.5, 6.0, 0.6) is None, "the planter on the deck: an outdoor room"
    closed = [dict(r) for r in FX.ROOMS] + [{"name": "Store", "pts": [[13, 0], [14, 0], [14, 1], [13, 1]], "indoor": True}]
    assert not [s for s in RF.extract(FX.render("b"), FX.TO_WORLD, closed) if s["room"] == "Store"]


def test_the_ghost_is_in_its_one_render_only() -> None:
    assert _near(_shapes("a"), 11.05, 3.25) is not None and _near(_shapes("b"), 11.05, 3.25) is None


def test_a_map_picture_reads_back_as_its_cells() -> None:
    png, mpp = FX.png("a")
    g = RF.grid_of(png, mpp)
    assert (g["w"], g["h"], g["cell_px"]) == (FX.W, FX.H, 4)
    assert g["cells"] == FX.render("a")["cells"]
    assert vi.reached_of(png, mpp) is not None, "reached_of reads through the same masks (vacuum_import.map_masks)"


def test_a_render_end_to_end_through_the_link() -> None:
    png, mpp = FX.png("b")
    # The robot's units are millimetres from the picture's corner; the link puts them half a metre up and left.
    cand = {"png": png, "m_per_px": mpp, "to_m": [0.001, 0.0, 0.0, 0.0, 0.001, 0.0]}
    lk = {**LINK, "to_m": [0.001, 0.0, -FX.PAD, 0.0, 0.001, -FX.PAD]}
    sig, shapes, under = RF.render_shapes(cand, {}, lk, FX.ROOMS)
    assert len(sig) == 16 and _near(shapes, 2.3, 1.05) and _top(_near(shapes, 2.3, 1.05)) == "bed"
    assert under["w"] == FX.W // 2 and under["png_base64"] and under["to_m"][0] == pytest.approx(0.1)


# ── the robot's own furniture ─────────────────────────────────────────────────

def test_the_robots_named_furniture_and_leg_obstacles() -> None:
    attrs = {"furnitures": [{"type": "Double Bed", "x": 2300, "y": 1050, "width": 1600, "height": 2100, "angle": 0},
                            {"type": "Floor Mirror", "x": 1, "y": 1, "width": 300, "height": 50, "angle": 0}],
             "obstacles": {"a": {"type": "Leg", "x": 9200, "y": 1050}, "b": {"type": "Sock", "x": 1, "y": 1}}}
    named, legs = RF.robot_named(attrs, LINK["to_m"])
    assert [n["kind"] for n in named] == ["bed"] and legs == [pytest.approx((9.2, 1.05))]
    shapes = RF.ranked(RF.extract(FX.render("b"), FX.TO_WORLD, FX.ROOMS, legs, named), FX.ROOMS)
    robot = [s for s in shapes if s["src"] == "robot"]
    assert len(robot) == 1 and robot[0]["confidence"] == "named" and _top(robot[0]) == "bed"
    assert RF.robot_named({}, LINK["to_m"]) == ([], []), "a robot that publishes neither: nothing"


# ── the history ───────────────────────────────────────────────────────────────

def test_only_what_two_renders_saw_is_offered() -> None:
    h = RF.record(None, LINK, "sig-a", _shapes("a"), 100.0)
    assert RF.offered(h) == [], "one render: nothing yet"
    h = RF.record(h, LINK, "sig-b", _shapes("b"), 200.0)
    got = RF.offered(h)
    assert len(got) == len(_shapes("b")) and all(t["seen"] == 2 for t in got)
    assert not [t for t in got if math.dist((t["shape"]["cx"], t["shape"]["cy"]), (11.05, 3.25)) < 0.4], "the ghost"


def test_the_same_render_twice_is_one_render() -> None:
    h = RF.record(None, LINK, "same", _shapes("a"), 100.0)
    h = RF.record(h, LINK, "same", _shapes("a"), 200.0)
    assert len(h["renders"]) == 1 and RF.offered(h) == [] and h["read_at"] == 200.0


def test_tracks_keep_their_ids_and_the_history_is_bounded() -> None:
    h = None
    for n in range(RF.RENDERS_KEPT + 3):
        h = RF.record(h, LINK, f"s{n}", _shapes("b"), float(n))
    assert len(h["renders"]) == RF.RENDERS_KEPT
    ids = {t["id"] for t in h["tracks"]}
    assert len(ids) == len(_shapes("b")), "one track a shape, its id kept across renders (dismissals stay dismissed)"


def test_a_new_link_starts_a_new_history() -> None:
    h = RF.record(None, LINK, "a", _shapes("a"), 1.0)
    h = RF.record(h, LINK, "b", _shapes("b"), 2.0)
    moved = {**LINK, "to_m": [0.001, 0.0, 0.5, 0.0, 0.001, 0.0]}
    h = RF.record(h, moved, "c", _shapes("b"), 3.0)
    assert len(h["renders"]) == 1 and RF.offered(h) == []


def test_a_guide_piece_is_scan_pieces_shape_with_what_furnish_offers() -> None:
    h = RF.record(None, LINK, "a", _shapes("a"), 1.0)
    h = RF.record(h, LINK, "b", _shapes("b"), 2.0)
    defaults = lambda kind: {"kind": kind, "params": {"x": 1}, "colors": ["#123456"], "width_m": 1, "depth_m": 1,  # noqa: E731
                             "height_m": 0.5}
    pieces = [RF.piece_of(t["id"], t["shape"], "main", t["seen"], defaults) for t in RF.offered(h)]
    bed = next(p for p in pieces if p["recipe"]["kind"] == "bed")
    assert bed["origin"] == "robot" and bed["floor_id"] == "main" and bed["recipe"]["height_m"] == 0.5
    assert (bed["recipe"]["width_m"], bed["recipe"]["depth_m"], bed["rotation"]) == (1.6, 2.1, 0.0)
    assert bed["robot"]["plain"] is True and bed["robot"]["seen"] == 2
    sofa = next(p for p in pieces if p["recipe"]["kind"] == "sofa")
    assert sofa["recipe"]["params"]["sectional"] == "l_right" and sofa["recipe"]["params"]["x"] == 1
    assert (sofa["recipe"]["width_m"], sofa["recipe"]["depth_m"], sofa["rotation"]) == (3.0, 2.3, 180.0)
    island = next(p for p in pieces if p["label"] == "Island")
    assert island["recipe"]["kind"] == "base_cabinet" and island["robot"]["plain"] is True
    ns = next(p for p in pieces if p["recipe"]["kind"] == "nightstand")
    assert ns["robot"]["plain"] is False, "a nightstand is never one of the plain ones"


# ── the gate: the Robot vacuum add-on, the switch, a robot linked ─────────────

def _vs(h, link=LINK):
    vs = vi.VacuumStore.__new__(vi.VacuumStore)
    vs.hass = h
    vs.store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda *a: None)
    vs.data = vi._default_data()
    vs.data["link"] = dict(link) if link else None
    vs.live = vs.preview = vs._last_spot = vs._unsub = None
    h.data[DOMAIN][vi.DATA_VACUUM] = vs
    return vs


def _furnished(vs) -> None:
    h = RF.record(None, vs.data["link"], "a", _shapes("a"), 1.0, {"png_base64": "x", "w": 1, "h": 1, "to_m": [1, 0, 0, 0, 1, 0]})
    vs.data["furnish"] = {"main": RF.record(h, vs.data["link"], "b", _shapes("b"), 2.0)}


def _gate(monkeypatch, *, pro=True, licensed=True, la3d=True) -> None:
    from custom_components.padspan_ha import house3d_store
    monkeypatch.setattr(licence, "hass_tier_at_least", lambda hass, want: pro)
    monkeypatch.setattr(vi, "licensed", lambda hass: licensed)
    monkeypatch.setattr(house3d_store, "enabled", lambda hass: la3d)


@pytest.mark.parametrize("pro, la3d, licensed, switch, linked, offered", [
    (True, True, True, True, True, True), (False, True, True, True, True, False), (True, False, True, True, True, False),
    (True, True, False, True, True, False), (True, True, True, False, True, False), (True, True, True, True, False, False)])
def test_robot_pieces_only_where_furnish_can_show_them(monkeypatch, pro, la3d, licensed, switch, linked, offered) -> None:
    """PadSpan Pro with Live Aboard on (Furnish is Pro's), the add-on, the switch and a linked robot."""
    h = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"vacuum_import_enabled": switch})}})
    vs = _vs(h, {**LINK, "enabled": linked})
    _furnished(vs)
    _gate(monkeypatch, pro=pro, licensed=licensed, la3d=la3d)
    got = RF.robot_pieces(h, lambda kind: {"kind": kind, "params": {}, "colors": [], "height_m": 0.7})
    assert bool(got) is offered and (RF.robot_map(h) is not None) is offered
    if offered:
        assert all(p["origin"] == "robot" and p["id"].startswith("rb_") for p in got.values())


def test_nothing_is_read_without_the_gate(monkeypatch) -> None:
    h = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"vacuum_import_enabled": False})}})
    vs = _vs(h)
    read = AsyncMock()
    monkeypatch.setattr(vi, "read_link_map", read)
    _gate(monkeypatch)
    assert asyncio.run(RF.async_read(h, vs, force=True)) is False and not read.called
    h.data[DOMAIN][DATA_SETTINGS].data["vacuum_import_enabled"] = True
    _gate(monkeypatch, pro=False)
    assert asyncio.run(RF.async_read(h, vs, force=True)) is False and not read.called, "below Pro: never read"


def test_a_clean_that_ends_reads_the_map_once(monkeypatch) -> None:
    states = {"vacuum.robot": SimpleNamespace(state="cleaning")}
    made = []
    h = SimpleNamespace(data={DOMAIN: {}}, states=SimpleNamespace(get=states.get), async_create_task=lambda c: (made.append(c), c.close()))
    vs = _vs(h)
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    assert made == []
    states["vacuum.robot"] = SimpleNamespace(state="returning")
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    states["vacuum.robot"] = SimpleNamespace(state="docked")
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    assert len(made) == 1


def test_docked_to_recharge_mid_clean_is_not_the_end() -> None:
    """Tasshack's Dreame says a clean will go on after charging (cleaning_paused): read only once it really ends."""
    states = {"vacuum.robot": SimpleNamespace(state="cleaning", attributes={})}
    made = []
    h = SimpleNamespace(data={DOMAIN: {}}, states=SimpleNamespace(get=states.get), async_create_task=lambda c: (made.append(c), c.close()))
    vs = _vs(h)
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    states["vacuum.robot"] = SimpleNamespace(state="docked", attributes={"cleaning_paused": True})
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    assert made == []
    states["vacuum.robot"] = SimpleNamespace(state="cleaning", attributes={})
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    states["vacuum.robot"] = SimpleNamespace(state="docked", attributes={"cleaning_paused": False})
    asyncio.run(vs._furnish_after_clean(vs.data["link"]))
    assert len(made) == 1


def test_a_read_records_a_render(monkeypatch) -> None:
    png, mpp = FX.png("b")
    h = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"vacuum_import_enabled": True})}})

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    vs = _vs(h, {**LINK, "to_m": [0.001, 0.0, -FX.PAD, 0.0, 0.001, -FX.PAD]})
    vs.basic_auth = lambda: None
    _gate(monkeypatch)
    monkeypatch.setattr(vi, "read_link_map", AsyncMock(return_value=({"png": png, "m_per_px": mpp,
                                                                         "to_m": [0.001, 0, 0, 0, 0.001, 0]}, {})))
    monkeypatch.setattr(RF, "rooms_for", lambda hass, fid: FX.ROOMS)
    assert asyncio.run(RF.async_read(h, vs, force=True)) is True
    hist = vs.data["furnish"]["main"]
    assert len(hist["renders"]) == 1 and hist["underlay"]["png_base64"]
    assert asyncio.run(RF.async_read(h, vs)) is False, "read again within the hour: not asked"


def test_a_failed_read_is_not_tried_again_on_every_file_read(monkeypatch) -> None:
    """An offline robot: the 3D view reads its file several times a page, and the map is tried once per RETRY_S."""
    h = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"vacuum_import_enabled": True})}})
    vs = _vs(h)
    vs.basic_auth = lambda: None
    _gate(monkeypatch)
    read = AsyncMock(side_effect=OSError("offline"))
    monkeypatch.setattr(vi, "read_link_map", read)
    clock = [1000.0]
    monkeypatch.setattr(RF.time, "time", lambda: clock[0])
    for _ in range(4):
        assert asyncio.run(RF.async_read(h, vs)) is False
    assert read.call_count == 1
    read.side_effect = None
    read.return_value = None                          # no map yet: a failure too
    clock[0] += RF.RETRY_S - 1
    asyncio.run(RF.async_read(h, vs))
    assert read.call_count == 1
    clock[0] += 2
    asyncio.run(RF.async_read(h, vs))
    asyncio.run(RF.async_read(h, vs))
    assert read.call_count == 2
    asyncio.run(RF.async_read(h, vs, force=True))      # a clean just ended: read
    assert read.call_count == 3


def _vacuum_house(tmp_path, monkeypatch, who: str):
    from tests.test_house3d_edit import _on
    monkeypatch.setattr(licence, "_clock", lambda: float(FREE_BASICS_FROM_TS + 10))      # the add-on on sale
    h, conn = _on(tmp_path, tier="free" if who == "free" else "pro", admin=True)
    st = h.data[DOMAIN][DATA_SETTINGS].data
    st["vacuum_import_enabled"] = True
    if who in ("vacuum", "maps"):
        st.update(license_tier="free", license_addons=[who])
    vs = _vs(h)
    _furnished(vs)
    return h, conn


# Furnish is Pro's, so a robot piece saves as any piece does: with Pro, or as Advanced map creation's own work (an
# "import" piece, _maps_edit). The Robot vacuum add-on alone has no save of its own (it has no Furnish yet).
@pytest.mark.parametrize("who, saves", [("pro", True), ("vacuum", False), ("maps", True), ("free", False)])
def test_a_robot_piece_saves_as_any_piece_does(disk, tmp_path, monkeypatch, who, saves) -> None:
    from tests.test_house3d_edit import _edit
    from tests.test_house3d_pieces import _sofa
    h, conn = _vacuum_house(tmp_path, monkeypatch, who)
    got = _edit(h, conn, pieces={"fur_00000001": _sofa(id="fur_00000001", origin="import", source="robot")})
    assert ("error" not in got) is saves, got
    if saves:
        assert got["data"]["pieces"]["fur_00000001"]["source"] == "robot", "the extra key is kept (no new origin)"
    h, conn = _vacuum_house(tmp_path, monkeypatch, who)
    built = _edit(h, conn, pieces={"fur_00000002": _sofa(id="fur_00000002", origin="build")})
    assert ("error" not in built) is (who == "pro"), built


@pytest.mark.parametrize("who, gets", [("pro", True), ("vacuum", False), ("free", False)])
def test_house3d_get_hands_the_robot_furniture_only_to_pro(disk, tmp_path, monkeypatch, who, gets) -> None:
    from custom_components.padspan_ha import ws_house3d as W3
    from tests.test_house3d_store import _run
    h, conn = _vacuum_house(tmp_path, monkeypatch, who)
    _run(W3.ws_house3d_get(h, conn, {"id": 1, "type": "padspan_ha/house3d_get"}))
    out = conn.send_result.call_args[0][1]
    assert ("robot_pieces" in out) is gets and ("robot_map" in out) is gets
    if gets:
        bed = next(p for p in out["robot_pieces"].values() if p["recipe"]["kind"] == "bed")
        assert bed["recipe"]["height_m"] > 0.3, "the kind's own height (house3d_builders.recipe_defaults)"


def test_a_big_badly_filled_block_in_a_living_room_is_a_maybe_sofa() -> None:
    """A curved or angled sectional is no clean L: still offered as a sofa, a maybe."""
    shape = {"src": "hole", "cx": 7.0, "cy": 2.0, "long": 4.9, "short": 2.8, "axis": 40.0, "fill": 0.41, "room": "Living Room",
             "rot_long": 0.0, "rot_short": 90.0, "against_wall": False, "free_standing": True}
    kinds, conf = RF.rank(shape, [shape], FX.ROOMS)
    assert kinds[0] == {"kind": "sofa"} and conf == "maybe"


def test_leg_clusters_match_across_renders_as_chairs_move() -> None:
    a = {"src": "legs", "cx": 10.0, "cy": 1.5, "long": 2.0, "short": 1.8}
    b = {"src": "legs", "cx": 10.6, "cy": 1.8, "long": 1.4, "short": 1.0}
    assert RF._same_shape(a, b) and not RF._same_shape({**a, "src": "hole"}, {**b, "src": "hole"})


def _track_shape(n: int, x: float) -> dict:
    return {"src": "hole", "cx": x, "cy": float(n % 7), "long": 1.0, "short": 0.6, "fill": 1.0, "n": n}


def test_steady_furniture_outlives_noisy_renders_and_dismissals_hold() -> None:
    """15 pieces in every render and 12 one-off shapes each time, over 10 renders: more tracks than TRACKS_MAX, and
    the steady ones (and their ids, which a browser may have been told to forget) stay."""
    steady = [_track_shape(n, 2.0 * n) for n in range(15)]
    h, first_ids = None, None
    for r in range(10):
        noise = [_track_shape(100 + r * 12 + k, 100.0 + 2.0 * (r * 12 + k)) for k in range(12)]
        h = RF.record(h, LINK, f"r{r}", steady + noise, float(r))
        if r == 1:
            first_ids = {t["id"] for t in RF.offered(h)}
        assert len(h["tracks"]) <= RF.TRACKS_MAX
    got = RF.offered(h)
    assert len(got) == 15 and {t["id"] for t in got} == first_ids, "the same 15, by the same ids"


def test_a_refitted_link_is_a_new_frame() -> None:
    """A link fitted again by a small turn differs past the fourth decimal of its coefficients: a new history."""
    turned = {**LINK, "to_m": [0.0009999, 0.0000141, 0.0, -0.0000141, 0.0009999, 0.0]}
    assert RF.link_sig(turned) != RF.link_sig(LINK)


def test_a_big_grid_is_quick() -> None:
    """400 × 400 cells (20 m × 20 m) of the made-up house tiled: well under a second on the dev PC (a loose bound here)."""
    import time
    src = FX.render("b")
    w = h = 400
    cells = bytearray(w * h)
    for j in range(h):
        for i in range(w):
            cells[j * w + i] = src["cells"][(j % FX.H) * FX.W + (i % FX.W)]
    rooms = [{"name": "Living Room", "pts": [[0, 0], [19.5, 0], [19.5, 19.5], [0, 19.5]], "indoor": True}]
    t0 = time.process_time()    # this process's CPU time, not the wall clock: a busy CI runner runs many times slower
    RF.extract({"w": w, "h": h, "cells": cells, "cell_px": 1}, FX.TO_WORLD, rooms)
    assert time.process_time() - t0 < 4.0
