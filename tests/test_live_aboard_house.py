# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Live Aboard P1, part A: the house read from the map, as numbers.

tests/js/live_aboard_house.mjs runs views/live_aboard_house.js and
views/fabric_compass.js for real: floors at their real heights, walls
derived from the room outlines with the barriers spliced in (glass a window,
open a gap), the whole-house cut-away rule, the Auto / Low / High pick, the
fixtures by the Atlas's own shape and their mount heights, the sun (sun.sun,
else worked out from hass.config, day / twilight / night), north from the
y-down fabric's bearing, and the usage report's words. The rest is held
here: those words equal telemetry.py's, closed, never an id, and an uncaught
throw in either file is credited to it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def house() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "live_aboard_house.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def _case(h: dict, prefix: str) -> None:
    got = {k: v for k, v in h["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(h['cases'])}"
    bad = [f for f in h["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


@pytest.mark.parametrize("prefix,least", [
    ("floors:", 3), ("floorsTop:", 1), ("walls:", 6), ("cutaway:", 2), ("quality:", 3), ("lights:", 5),
    ("sun:", 5), ("compass:", 1), ("north:", 1), ("spin:", 4), ("room height:", 5), ("telemetry:", 1),
])
def test_the_house_harness_covers_each_part(house, prefix, least) -> None:
    got = [k for k in house["cases"] if k.startswith(prefix)]
    assert len(got) >= least, (prefix, got)
    _case(house, prefix)


def test_every_house_case_passes(house) -> None:
    assert not house["failures"], json.dumps(house["failures"][:6], indent=2, ensure_ascii=False)


def test_north_is_one_line_in_one_place() -> None:
    """fabric_compass.js is the only place the bearing becomes a direction and
    back: a redefined setting (say, the bearing the TOP of the plan faces) is
    its one marked constant, read by both directions. Nothing copies
    geo_bridge.py's y-up formula."""
    src = (_VIEWS / "fabric_compass.js").read_text(encoding="utf-8")
    marked = [ln for ln in src.splitlines() if "// the setting's meaning" in ln]
    assert len(marked) == 1 and marked[0].startswith("const OF_FABRIC_Y = 0;"), marked
    fwd = src[src.index("export function fabricCompass("):src.index("export function bearingOfNorth(")]
    inv = src[src.index("export function bearingOfNorth("):src.index("export function compassDir(")]
    assert "OF_FABRIC_Y" in fwd and "OF_FABRIC_Y" in inv
    for name in ("live_aboard_house.js", "live_aboard.js", "settings.js"):
        p = _VIEWS / name
        if not p.exists():
            continue
        code = "\n".join(ln for ln in p.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith(("//", "*")))
        assert not re.search(r"(sin|cos)\(\s*\(?\s*(bearing|b)\b[^)]*\)", code.replace("Math.", "")), name


# ── the usage report ─────────────────────────────────────────────────────────

def test_the_report_words_are_the_frontends(house) -> None:
    """The frontend counts from its lists, the backend drops what is not on
    its own: the two must be the same words or counts vanish silently."""
    assert tuple(house["lists"]["fallbacks"]) == T.HOUSE3D_FALLBACK_KINDS
    assert set(house["lists"]["events"]) == set(T.HOUSE3D_EVENTS)
    assert set(T.HOUSE3D_EVENTS) == {"house3d_scan_size", "house3d_scan_fill", "house3d_opened", "house3d_fallback:no_webgl", "house3d_fallback:slow_gpu",
                                     "house3d_fallback:context_lost", "house3d_fallback:error",
                                     "house3d_fallback:load",   # 2026-12-22: the 3D files never arrived (G4)
                                     # 2026-12-20: the "graphics switched off" line shown, and gone by itself or after a tap
                                     *(f"house3d_gfx_off:{w}" for w in ("shown", "back_auto", "back_tap")),
                                     "house3d_wet_window",   # 0.38.127: the open-window-in-the-rain alert showed
                                     "house3d_loft_rail", "house3d_mezzanine",   # 0.38.147: a railing on an open edge, a mezzanine
                                     "house3d_wall_capped",   # 0.38.164: a wall stopped under a floor above
                                     # 0.38.193: the house's size beside each fallback
                                     *(f"house3d_fallback_size:{b}" for b in T.HOUSE_SIZE_BANDS),
                                     *T.STAIR_USE_EVENTS,   # 0.38.194: stairs drawn, how they come out, shapes and styles
                                     # How a wall screen ended up drawing
                                     *(f"house3d_wall_draw:{k}" for k in ("high", "high_still", "high_capped", "low")),
                                     *T.HOUSE3D_SHOW_EVENTS,   # 2026-11-07: the ⋯ list (tests/test_live_aboard_show.py)
                                     "house3d_rest:bars_back",   # 2026-12-24: a wall back home by itself, its bars shown again
                                     # 2026-11-19: a Look's kind picked, a room gone to by Rooms ▾ or a chip, a Furnish room set
                                     *(f"house3d_look:{k}" for k in ("classic", "studio", "theme", "sun")),
                                     "house3d_rooms:list", "house3d_rooms:chip", "house3d_room_set",
                                     # 2026-11-24: Furnish's floors and walls (a floor by its material, walls, a house drawn with them)
                                     *T.HOUSE3D_FINISH_EVENTS,
                                     # 2026-11-24: a walk-through started, and how it moved (keys, stick, drag, stairs)
                                     *(f"house3d_walk:{w}" for w in ("start", "keys", "stick", "drag", "stairs")),
                                     # 2026-11-30: furniture from the robot vacuum's map (robot_furnish.py)
                                     *T.HOUSE3D_ROBOT_EVENTS,
                                     # 2026-12-22: Where your house is, the card a hold on the compass opens
                                     *T.HOUSE3D_COMPASS_EVENTS,
                                     # 2026-12-24: each bottom-bar button, and How it works opened (tests/test_live_aboard_readable.py)
                                     *T.HOUSE3D_BAR_EVENTS,
                                     # 2026-12-24: the tracked things' names laid out, a chip, one opened, names it could not keep apart
                                     *(f"house3d_names:{w}" for w in ("laid", "grouped", "opened", "crowded"))}


def _hass(on: bool = True):
    from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": on})}}
    return h


def test_only_the_house3d_words_count_and_never_an_id() -> None:
    from custom_components.padspan_ha.const import DOMAIN
    h = _hass()
    for name in T.HOUSE3D_EVENTS:
        assert T.bump(h, name), name
        assert len(name) <= 64
    for bad in ("house3d_fallback:", "house3d_fallback:light.kitchen", "house3d_fallback:Jordan's Office",
                "house3d_opened:main", "house3d_fallback:no_webgl\n", "house3d_shown"):
        assert not T.bump(h, bad), bad
    assert set(h.data[DOMAIN][T._DATA_COUNTERS]) == set(T.HOUSE3D_EVENTS)
    T.assert_shareable(T.build_payload(h))
    assert not T.bump(_hass(on=False), "house3d_opened"), "nothing counted while the report is off"


def test_house3d_counts_pass_the_shareable_gate() -> None:
    usage = {n: 1 for n in T.HOUSE3D_EVENTS}
    for key in usage:
        for rx in (T._MAC_RE, T._UUID_RE, T._HEX32_RE, T._KEY_RE, T._IPV4_RE, T._IPV6_RE, T._EMAIL_RE, T._ENTITY_RE):
            assert not rx.search(key), (key, rx.pattern)
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "usage": usage})


def test_the_server_receiver_needs_nothing_new() -> None:
    """telemetry.php checks the shape of what arrives, never the names."""
    path = _ROOT / "server" / "telemetry.php"
    if not path.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    php = path.read_text(encoding="utf-8")
    pats = re.findall(r"'(/.+?/i?)',", php[php.index("$shapes = array("):])
    assert len(pats) >= 6
    flat = json.dumps({"usage": {n: 3 for n in T.HOUSE3D_EVENTS}})
    for p in pats:
        body, flags = p[1:p.rindex("/")], p[p.rindex("/") + 1:]
        assert not re.search(body.replace("\\'", "'"), flat, re.I if "i" in flags else 0), p


def test_an_uncaught_throw_is_attributed_to_its_module() -> None:
    for m in ("live_aboard_house", "fabric_compass"):
        assert m in T.UI_ERROR_HELPERS and T.event_allowed(f"ui_error:{m}"), m


def test_the_house_is_plain_numbers() -> None:
    """No three.js below the 3D view: these two run anywhere, node included."""
    for name in ("live_aboard_house.js", "fabric_compass.js"):
        code = re.sub(r"//.*", "", (_VIEWS / name).read_text(encoding="utf-8"))
        assert "three" not in code.lower(), name
    assert "import" not in re.sub(r"//.*", "", (_VIEWS / "fabric_compass.js").read_text(encoding="utf-8"))


def test_the_view_draws_each_wall_by_the_one_corner_rule() -> None:
    """A wall is lengthened only at its own corners (drawnSpan): the view
    draws every piece by that rule and has no other, so a door, window or
    gap cut into a wall keeps the width it was drawn (the walls case)."""
    la = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    assert la.count("HOUSE.drawnSpan(pc)") == 1 and "len: span.len" in la
    assert "2 * ext" not in la and "len: L + " not in la
    draft = (_VIEWS / "live_aboard_draft.js").read_text(encoding="utf-8")
    assert "splitPiece(W, WL, wx, wy, t0, t1, mine)" in draft
    assert "DRAFT.splitPiece(W, WL, wx, wy, t0, t1, { kind, mat, barrier: b })" in (_VIEWS / "live_aboard_house.js").read_text(encoding="utf-8")


def test_the_open_edge_help_gives_the_rises_to_setup() -> None:
    """0.38.164: the Open (Loft) help says what Floor Heights says: keep the
    floor's normal height and give the tall room its full height: Ceiling
    height on the Rooms page (Basic has it) or Rises to on Mapping → Layout,
    the same value (the tab is called Layout; it said "in Rooms" until
    0.38.207) (a hall floor made tall makes every room on it tall)."""
    for path in (_VIEWS / "maps.js", _WWW / "help_content.js"):
        src = path.read_text(encoding="utf-8")
        assert "given its full height in Floor Heights" not in src, path.name
        assert ("with the floor kept at its normal height in Floor Heights and the hall given its full height "
                "on the Rooms page (Ceiling height) or with Rises to on Mapping → Layout") in src, path.name


def test_hidden_floors_cut_a_tall_rooms_walls() -> None:
    """0.38.164: with the floor stepper hiding the floors above, a tall room's
    walls stop under the lowest hidden floor (applyTop sets F.clip); a wall no
    more than a slab's worth past it, and every wall with all floors showing,
    is placed as before."""
    la = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    top = la[la.index("  function applyTop(){"):la.index("  /** Walls or floors changed:")]
    assert "const hid = floorsUi.filter(F => !F.fl.outdoor && !F.group.visible).map(F => F.fl.elev);" in top
    assert "clip = over.length ? Math.min(...over) - F.fl.elev - HOUSE.SLAB_T : null;" in top
    assert "for (const P of F.pieces) placePiece(F, P, P.cut);" in top
    place = la[la.index("  function placePiece(F, P, cut){"):la.index("    if (P.open && P.open.wet) placeWet(F, P, cut && !glass);")]
    # The wall as drawn, and (Walls: Glass) the whole wall its glass reaches up to, both stop there.
    assert "if (F.clip !== undefined && F.clip !== null) {" in place
    assert "if (z1 > F.clip + 0.3) z1 = Math.max(e.z0, F.clip);" in place
    assert "if (full > F.clip + 0.3) full = Math.max(e.z0, F.clip);" in place
