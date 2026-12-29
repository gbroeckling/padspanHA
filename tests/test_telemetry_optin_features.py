"""The opt-in usage report's counts for the features of 2026-12-20 (owner: "Make sure opt in has info on these new
features to track there use and success").

  the room scan correction    scan_correct:<word> (telemetry.SCAN_CORRECT_EVENTS): the panel's words, once per check
                              opened (views/scan_correct.js TELL, run for real in tests/js/scan_correct.mjs and
                              scan_lineup.mjs); the server's on each correction made and each Undo (scan_correct.report_words)
  graphics switched off       house3d_gfx_off:<word> (HOUSE3D_EVENTS), sent by views/lights_map.js (tests/js/live_aboard_card.mjs)
  carry-along's new rule      plan_carry:held_back_receivers, the server's, once a move that held a receiver back
  a scan's guessed boxes      scan_guess:<word> (SCAN_GUESS_EVENTS), counted when the scan is saved; and each box placed
                              in the 3D house from the guess, later changed or removed, counted by the 3D Save
                              (ws_house3d_import.scan_guess_saved; the mark set by views/live_aboard_furnish.js placeGuess,
                              run in tests/js/live_aboard_furnish.mjs)

Held here: each list closed (a word not on it is dropped), each event counted where it happens and nowhere else, the
Install Base and the nightly summary naming every word, and nothing identifying able to ride in any of them: no room, no
plan, no size in metres, no id. A made-up house only: no real house data.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import plan_carry as C
from custom_components.padspan_ha import scan_correct as S
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_house3d_import as HI
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")
_NEW = T.SCAN_CORRECT_EVENTS | T.SCAN_GUESS_EVENTS | {f"house3d_gfx_off:{w}" for w in T.HOUSE3D_GFX_OFF} | {"plan_carry:held_back_receivers"}


def _counters(h) -> dict:
    return dict(h.data[DOMAIN].get(T._DATA_COUNTERS) or {})  # noqa: SLF001


def _ours(h, prefix: str) -> dict:
    return {k[len(prefix):]: v for k, v in _counters(h).items() if k.startswith(prefix)}


def _summary():
    path = _ROOT / "server" / "telemetry_summary.py"
    if not path.is_file():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ═══ the lists ════════════════════════════════════════════════════════════════

def test_each_list_is_closed_and_a_word_off_it_is_dropped():
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": True})}}
    for name in sorted(_NEW):
        assert T.event_allowed(name) and T.bump(h, name), name
    for bad in ("scan_correct:", "scan_correct:Kitchen", "scan_correct:applied_fit\n", "scan_correct:size_12", "scan_correct:refused_some_code",
                "scan_correct:applied_fit:Kitchen", "scan_guess:wardrobe", "scan_guess:bed:2", "house3d_gfx_off:Upstairs wall",
                "plan_carry:held_back_AA:BB:CC:DD:EE:FF"):
        assert not T.event_allowed(bad) and not T.bump(h, bad), bad
    assert set(_counters(h)) == _NEW
    assert T.SCAN_CORRECT_EVENTS == {f"scan_correct:{w}" for w in T.SCAN_CORRECT_JS + T.SCAN_CORRECT_SERVER}
    assert len(T.SCAN_CORRECT_WORDS) == len(set(T.SCAN_CORRECT_WORDS)), "no word twice"
    assert {f"house3d_gfx_off:{w}" for w in T.HOUSE3D_GFX_OFF} <= T.HOUSE3D_EVENTS and "held_back_receivers" in T.PLAN_CARRY_WORDS


def test_nothing_identifying_can_ride_in_the_new_words():
    """Every new word is a fixed lower-case word on its list: no room, no plan, no size in metres, no id. The report the
    words make passes the gate a send passes, and a house's own names never reach it."""
    for name in _NEW:
        assert re.fullmatch(r"[a-z0-9_]+:[a-z0-9_]+", name) and len(name) <= 64, name
        for rx in (T._MAC_RE, T._UUID_RE, T._HEX32_RE, T._KEY_RE, T._IPV4_RE, T._IPV6_RE, T._EMAIL_RE, T._ENTITY_RE):  # noqa: SLF001
            assert not rx.search(name), (name, rx.pattern)
    # Bands, never a number of metres: the server's words carry no digits but a band's edges.
    for w in T.SCAN_CORRECT_SERVER:
        assert not re.search(r"\d", w) or re.fullmatch(r"(rooms|size|stretch|match|miss)_(lt\d+|\d+_\d+|gt\d+|\d|3up)", w), w
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "usage": {n: 2 for n in _NEW}})


def test_the_server_receiver_needs_nothing_new():
    """telemetry.php checks the report's top-level keys and identifier shapes, never a usage key's name; stats.php sums
    every usage key it is given. So the new words need no server deploy."""
    php = _ROOT / "server" / "telemetry.php"
    if not php.is_file():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    src = php.read_text(encoding="utf-8")
    flat = json.dumps({"usage": {n: 3 for n in _NEW}})
    for p in re.findall(r"'(/.+?/i?)',", src[src.index("$shapes = array("):]):
        body, flags = p[1:p.rindex("/")], p[p.rindex("/") + 1:]
        assert not re.search(body.replace("\\'", "'"), flat, re.I if "i" in flags else 0), p
    assert "'usage'" in src and "scan_correct" not in src, "no list of usage names to extend"
    stats = (_ROOT / "server" / "stats.php").read_text(encoding="utf-8")
    assert "foreach (as_map(isset($r['usage']) ? $r['usage'] : null) as $ev => $n)" in stats


def test_every_refusal_the_server_can_answer_has_its_word():
    """A refusal is counted by its code, so a code the server answers with and the list lacks would be dropped unseen.
    Undo's own (nothing, moved_since) are the server's undo words; a warning's are warning_*."""
    src = (_ROOT / "custom_components" / "padspan_ha" / "scan_correct.py").read_text(encoding="utf-8")
    codes = set(re.findall(r'Refused\("([a-z_]+)"', src))
    if "store_refusal(" in src:                       # a store missing: its code by the one rule (ws_common)
        from types import SimpleNamespace
        from custom_components.padspan_ha.const import DOMAIN
        from custom_components.padspan_ha.ws_common import STORES_NOT_LOADED, store_refusal
        codes |= {store_refusal(SimpleNamespace(data={DOMAIN: marks}), "a_store")[0]
                  for marks in ({}, {STORES_NOT_LOADED: {"a_store"}})}
    assert codes - {"nothing", "moved_since"} == set(T.SCAN_CORRECT_REFUSALS) | set(T.SCAN_CORRECT_WARNINGS), sorted(codes ^ set(T.SCAN_CORRECT_REFUSALS))


def test_the_install_base_names_every_new_word():
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")

    def block(head: str) -> str:
        i = ib.index(head)
        return ib[i:ib.index("      if (a === ", i + len(head))]
    sc, guess, gfx, carry = (block('if (a === "scan_correct")'), block('if (a === "scan_guess")'), block('if (a === "house3d_gfx_off")'),
                             block('if (a === "plan_carry")'))
    assert all(f"{w}:" in sc for w in T.SCAN_CORRECT_WORDS), [w for w in T.SCAN_CORRECT_WORDS if f"{w}:" not in sc]
    assert all(f"{k}:" in guess for k in T.SCAN_GUESS_KINDS + T.SCAN_GUESS_LATER) and '"scan"' in guess
    assert all(f"{w}:" in gfx for w in T.HOUSE3D_GFX_OFF) and "held_back_receivers:" in carry


def test_the_nightly_summary_shows_them():
    mod = _summary()
    assert set(mod._SCAN_CORRECT_JS) == {f"scan_correct:{w}" for w in T.SCAN_CORRECT_JS}  # noqa: SLF001
    assert set(mod._SCAN_CORRECT_SERVER) == {f"scan_correct:{w}" for w in T.SCAN_CORRECT_SERVER}  # noqa: SLF001
    assert set(mod._SCAN_GUESS) == T.SCAN_GUESS_EVENTS and set(mod._GFX_OFF) == {f"house3d_gfx_off:{w}" for w in T.HOUSE3D_GFX_OFF}  # noqa: SLF001
    assert "plan_carry:held_back_receivers" in mod._PLAN_UPLOAD  # noqa: SLF001
    reports = [{"install_id": "a", "usage": {"scan_correct:previewed": 3, "scan_correct:applied_fit": 3, "scan_correct:size_15_30": 2,
                                             "scan_correct:undone_within_day": 1, "scan_guess:scan": 1, "scan_guess:bed": 2,
                                             "scan_guess:placed": 4, "scan_guess:changed": 1, "house3d_gfx_off:shown": 1}},
               {"install_id": "b", "usage": {"scan_correct:applied_points": 1, "scan_correct:miss_lt10": 1, "scan_correct:previewed": 1}}]
    out = "\n".join(mod.scan_correct_section(reports))
    assert re.search(r"previewed\s+4\s+2 installs", out) and re.search(r"applied_points\s+1\s+1 installs", out) and re.search(r"bed\s+2\s+1 installs", out)
    assert "Corrections that didn't hold: 1 of 4 undone within a day (25%)" in out
    assert re.search(r"placed\s+4\s+1 installs", out) and ("Guessed boxes changed or removed while still as guessed: 1, set against 4 "
                                                             "placed in the same window (25%; ") in out
    # Changed or removed in the window, placed before it: never over 100 %.
    more = "\n".join(mod.scan_correct_section([{"install_id": "a", "usage": {"scan_guess:placed": 1, "scan_guess:changed": 2,
                                                                            "scan_guess:removed": 1}}]))
    assert "removed while still as guessed: 3, set against 1 placed in the same window (100%; " in more
    assert "back_tap" not in out and "none reported" not in out.split("graphics switched off")[0], "words not seen left out"
    assert "scan_correct_section(reports)" in (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")


# ═══ the panel's words: the same lists, and the harnesses ═══════════════════════

@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_panels_words_are_the_reports():
    """views/scan_correct.js counts from its lists, the server drops what is not on its own: the same words, or a count
    vanishes. The harness also holds each word to where it is said (tests/js/scan_correct.mjs "Report: ...")."""
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "scan_correct.mjs"), str(_WWW)], capture_output=True, text=True, timeout=180)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert not out["failures"], json.dumps(out["failures"], indent=1)
    assert tuple(out["lists"]["tell"]) == T.SCAN_CORRECT_JS
    assert tuple(out["lists"]["warnings"]) == T.SCAN_CORRECT_WARNINGS and tuple(out["lists"]["refusals"]) == T.SCAN_CORRECT_REFUSALS
    reported = [k for k in out["cases"] if k.startswith("Report: ")]
    assert len(reported) >= 14 and all(out["cases"][k] for k in reported), reported


def test_the_graphics_off_words_are_sent_from_one_place_once_a_page():
    """lights_map.js sends house3d_gfx_off:<word> through one helper, each word once per page load (as house3d_fallback);
    tests/js/live_aboard_card.mjs runs it ("graphics off: ...")."""
    js = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    assert js.count("telemetry(`house3d_gfx_off:${w}`)") == 1 and "_laGfxSent.has(w)" in js
    said = {w for ln in js.splitlines() if "_laGfxCount(" in ln for w in re.findall(r'"([a-z_]+)"', ln)} - {"no_webgl"}   # the reason it reads
    assert said == set(T.HOUSE3D_GFX_OFF), said
    house = (_WWW / "views" / "live_aboard_house.js").read_text(encoding="utf-8")
    assert 'export const GFX_OFF_WORDS = ["shown", "back_auto", "back_tap"];' in house and "GFX_OFF_WORDS.map(w => `house3d_gfx_off:${w}`)" in house
    card = (_ROOT / "tests" / "js" / "live_aboard_card.mjs").read_text(encoding="utf-8")
    assert all(f'"house3d_gfx_off:{w}"' in card for w in T.HOUSE3D_GFX_OFF)


# ═══ the room scan correction: the server's words ═══════════════════════════════

def _fit(kx: float, ky: float, match: float | None = 0.97, via: str | None = None) -> dict:
    return {"factor": [kx, ky], "match": match, **({"hand": {"via": via}} if via else {})}


def test_the_words_of_a_correction_are_how_it_was_made_and_bands():
    w = S.report_words
    # The automatic fit: 15 % and 25 % too big (overall 1/sqrt(.85*.8) - 1 = 21 %), a 6 % stretch, a good match, one room.
    assert w({"fit": _fit(0.85, 0.8)}, None, False) == ["applied_fit", "rooms_1", "size_15_30", "stretch_3_10", "match_gt95"]
    # A warning accepted, the room picked at upload, several rooms (one unticked).
    p = {"fit": _fit(1.0, 1.0, 0.6), "warning": {"code": "poor_match"}, "pick": {"room": "Kitchen", "state": "traced"},
         "joint": {"rooms_used": [{"used": True}, {"used": True}, {"used": False}]}}
    assert w(p, None, True) == ["applied_fit", "anyway_poor_match", "pick_used", "rooms_joint", "rooms_2", "size_lt5", "stretch_lt3", "match_lt85"]
    assert "anyway_poor_match" not in w(p, None, False), "a warning shown but not accepted is no 'anyway'"
    assert "rooms_3up" in w({**p, "joint": {"rooms_used": [{"used": True}] * 4}}, None, False)
    assert "pick_used" not in w({**p, "pick": {"room": "Kitchen", "state": "gone"}}, None, False)
    # By hand: tie points (the worst miss of those used or kept as a check; one left out is the owner's to say), an overlay.
    pts = {"fit": _fit(1.3, 1.3, None, "points"), "misses": [0.02, 0.18, 0.9, None],
           "hand_in": {"pairs": [((0, 0), (0, 0), True), ((1, 0), (1, 0), "check"), ((1, 1), (1, 1), False), ((0, 1), (0, 1), True)]}}
    assert w(pts, {"with": "n1"}, False) == ["applied_points", "size_15_30", "stretch_lt3", "miss_10_30"]
    assert w({**pts, "misses": [None, None]}, {"with": "n1"}, False)[-1] == "stretch_lt3", "two pairs: no miss yet, no band"
    assert w({"fit": _fit(0.5, 0.6, 0.9, "overlay")}, {"with": "n1"}, False) == ["applied_overlay", "size_gt30", "stretch_gt10", "match_85_95"]
    # The scan alone placed on a measured map: no size, its points' worst miss.
    assert w({"mode": "place", "misses": [0.05, 0.4], "pairs": [((0, 0), (0, 0), True), ((1, 1), (1, 1), True)]}, True, False) == ["placed", "miss_gt30"]
    assert w({"mode": "place", "misses": None, "pairs": None}, True, False) == ["placed"]
    # Either side of each band's edge.
    assert w({"fit": _fit(1 / 1.051, 1 / 1.051, 0.851)}, None, False)[2:] == ["size_5_15", "stretch_lt3", "match_85_95"]
    assert w({"fit": _fit(1 / 1.049, 1 / 1.049, 0.849)}, None, False)[2:] == ["size_lt5", "stretch_lt3", "match_lt85"]
    assert w({"fit": _fit(1.0, 1.031, 0.951)}, None, False)[3:] == ["stretch_3_10", "match_gt95"]
    assert w({"fit": _fit(1.0, 1.029, 0.949)}, None, False)[3:] == ["stretch_lt3", "match_85_95"]


@pytest.mark.parametrize("p,hand,accepted", [
    ({"fit": _fit(0.85, 0.8)}, None, False), ({"fit": _fit(3.9, 0.26, 0.1), "warning": {"code": "not_this_room"}}, None, True),
    ({"fit": _fit(1.0, 1.0, None, "points"), "misses": [9.0, 0.0], "hand_in": {"pairs": [((0, 0), (0, 0), True)] * 2}}, {"with": "x"}, False),
    ({"mode": "place", "misses": [0.0, 99.0], "pairs": [((0, 0), (0, 0), "check")] * 2}, True, False),
])
def test_whatever_a_correction_did_its_words_are_on_the_list(p, hand, accepted):
    assert all(f"scan_correct:{w}" in T.SCAN_CORRECT_EVENTS for w in S.report_words(p, hand, accepted))


def test_a_correction_and_its_undo_are_counted_by_the_server_and_a_preview_never(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_correct import _apply, _house, _preview
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _preview(h, conn)
    assert _apply(h, conn)["code"] == "pick_outline"
    assert _ours(h, "scan_correct:") == {}, "a preview, and a correction refused, are the panel's to say"
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    assert _ours(h, "scan_correct:") == {"applied_fit": 1, "rooms_1": 1, "size_15_30": 1, "stretch_3_10": 1, "match_gt95": 1}
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    got = _ours(h, "scan_correct:")
    assert got["undone"] == 1 and got["undone_within_day"] == 1, "undone the moment it was made: it didn't hold"
    # Corrected again, and undone more than a day later: undone, and no more.
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    mdl.data[S.LEDGER]["n1"]["at"] = "2026-01-02T03:04:05Z"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    got = _ours(h, "scan_correct:")
    assert (got["applied_fit"], got["undone"], got["undone_within_day"]) == (2, 2, 1)
    # Moved since: the Undo refused, and counted so.
    from custom_components.padspan_ha import ws_fabric as F
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    from tests.test_house3d_store import _run
    _run(F.async_write_measured_transform(h, "n1", {"scale_x_m": 8.0, "scale_y_m": 6.4, "floor_id": "main"}))
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["code"] == "moved_since"
    assert _ours(h, "scan_correct:")["undo_refused"] == 1


def test_a_warning_accepted_is_counted_by_its_code(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_correct import _apply, _house
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("n1")["room_bounds"]["Pantry"] = {"type": "poly", "points": [[0.6, 0.125], [0.7, 0.125], [0.7, 0.5], [0.6, 0.5]]}   # 1 x 3 m
    assert _apply(h, conn, room="Pantry", outline="drawn")["code"] == "not_this_room"
    assert _apply(h, conn, room="Pantry", outline="drawn", accept_warning=True)["ok"] is True
    got = _ours(h, "scan_correct:")
    assert got["applied_fit"] == 1 and got["anyway_not_this_room"] == 1 and "anyway_poor_match" not in got


def test_tie_points_an_overlay_and_a_placing_are_counted_by_how(monkeypatch, tmp_path, disk):  # noqa: F811
    import math

    from tests.test_scan_correct import _CORNERS, _SCAN_AT, _hand_apply, _house, _measured_maps, _tie
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _hand_apply(h, conn, {"with": "n1", "pairs": _tie(*_CORNERS)}, room="Kitchen", outline="rectangle")["ok"] is True
    got = _ours(h, "scan_correct:")
    # The scan's bay lies outside the rectangle traced: 8.16 of its 8.56 m2, just over 95 % (taken to the micrometre,
    # never a float's noise off a grid line: review 2026-12-29 B1).
    assert got == {"applied_points": 1, "size_15_30": 1, "stretch_3_10": 1, "match_gt95": 1, "miss_lt10": 1}, got
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    ms.get_map("n1")["room_bounds"] = {}
    assert _hand_apply(h, conn, {"with": "n1", "overlay": {"factor": [0.85, 0.8], "turn_rad": 0.0, "at": [0.3, 0.3125]}})["ok"] is True
    got = _ours(h, "scan_correct:")
    assert got["applied_overlay"] == 1 and got["size_15_30"] == 2 and got["match_gt95"] == 1, "no room traced: no match to band"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    _measured_maps(h, mdl, ms)
    true = lambda x, y: (1.3 + x * math.cos(0.1) - y * math.sin(0.1), 1.3 + x * math.sin(0.1) + y * math.cos(0.1))  # noqa: E731
    hand = {"with": "rv1", "pairs": [[_SCAN_AT(x, y), list(S._frac(mdl.map_transform("rv1"), true(x, y)))] for x, y in _CORNERS]}  # noqa: SLF001
    assert _hand_apply(h, conn, hand)["ok"] is True
    got = _ours(h, "scan_correct:")
    assert got["placed"] == 1 and got["miss_lt10"] == 2 and got["undone"] == 2, got


def test_several_rooms_are_counted_with_how_many(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_correct import _apply
    from tests.test_scan_correct_rooms import _two_rooms
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk)
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    got = _ours(h, "scan_correct:")
    assert got["rooms_joint"] == 1 and got["rooms_2"] == 1 and "rooms_1" not in got, got


def test_nothing_is_counted_while_the_report_is_off(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_correct import _apply, _house
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    assert _counters(h) == {}


# ═══ carry-along's new rule ════════════════════════════════════════════════════

def test_a_move_that_held_a_receiver_back_is_counted_once(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_plan_carry import _POSE, _house, _move, _second_plan
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _second_plan(mdl, ms)
    _move(mdl, ms, cal, **_POSE)
    assert C.carry_plan(h, "n1")["receivers_held"] == 2, "the hall's receiver and the one in no room another plan reaches"
    assert _call(C.ws_plan_carry_list, h, conn)["plans"] and _ours(h, "plan_carry:") == {}, "listing it is no move"
    out = _call(C.ws_plan_carry_apply, h, conn, map_id="n1", kinds=["rooms"])
    assert out["ok"] is True and _ours(h, "plan_carry:") == {"held_back_receivers": 1}, "once a move, whatever was ticked"


def test_a_move_with_nothing_held_back_says_nothing_new(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_plan_carry import _POSE, _house, _move
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _move(mdl, ms, cal, **_POSE)
    assert "receivers_held" not in C.carry_plan(h, "n1")
    assert _call(C.ws_plan_carry_apply, h, conn, map_id="n1", kinds=["receivers"])["ok"] is True
    assert _ours(h, "plan_carry:") == {}


# ═══ a scan's furniture guessed as boxes ═══════════════════════════════════════

def test_guessed_boxes_are_counted_by_kind_and_measured_pieces_not():
    guessed = lambda kind: {"recipe": {"kind": kind}, "height_guessed": True}  # noqa: E731
    got = HI.scan_guess_counts([guessed("bed"), guessed("dresser"), guessed("box"), guessed("chair"), guessed("chair"), guessed("sofa"),
                                guessed("table"), {"recipe": {"kind": "bed"}}])
    assert got == {"bed": 1, "storage": 1, "other": 1, "chair": 2, "sofa": 1, "table": 1}, "a measured bed (no guess) is not counted"
    assert set(got) <= set(T.SCAN_GUESS_KINDS) and HI.scan_guess_counts([{"recipe": {"kind": "bed"}}]) == {} and HI.scan_guess_counts(None) == {}


def test_a_dxf_scan_that_brought_guessed_boxes_is_counted_when_saved(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_plan_file_import import _dxf, _scan_dxf
    from tests.test_scale_nudge import _house
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.maps_dir = tmp_path
    rooms = {"Spare room": {"floor_id": "main", "points_m": [[20, 13.5], [24, 13.5], [24.01, 10.5], [21.5, 10.5], [21.5, 10], [20, 10]]}}
    monkeypatch.setattr(mdl, "room_geometry_m", lambda: rooms)
    b64 = base64.b64encode(_dxf(_scan_dxf())).decode("ascii")
    assert _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=b64, name="", room="Nowhere")["code"] == "unknown_room"
    assert _ours(h, "scan_guess:") == {}, "nothing saved, nothing counted"
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=b64, name="")
    assert out["ok"] is True
    assert _ours(h, "scan_guess:") == {"scan": 1, "bed": 1, "chair": 1}, _counters(h)


# ═══ whether a scan's guessed boxes held, in the 3D house ═════════════════════

def _guessed(kind: str = "bed", w: float = 2.0, d: float = 1.6, h: float = 0.55, **recipe) -> dict:
    """A box as Furnish's "Place the scan's guess" puts it in the 3D house: its guess as placed in scan_guess."""
    return {"recipe": {"kind": kind, "params": {}, "colors": [], "width_m": w, "depth_m": d, "height_m": h, **recipe},
            "origin": "import", "floor_id": "main", "x_m": 1.0, "y_m": 2.0,
            "scan_guess": {"kind": kind, "width_m": w, "depth_m": d, "height_m": h}}


def _marked(p: dict) -> dict:
    """The box as the Save that counted it changed wrote it: its guess marked so."""
    return {**p, "scan_guess": {**p["scan_guess"], "changed": True}}


def test_a_guess_counts_placed_once_then_changed_or_removed_once():
    # Saved for the first time: placed, even where changed before that Save (then changed too, and marked). No guess,
    # no word.
    first = {"fur_00000001": _guessed(), "fur_00000002": _guessed("chair", 0.5, 0.5, 0.85, height_m=0.95),
             "fur_00000003": {**_guessed(), "scan_guess": True}, "fur_00000004": {k: v for k, v in _guessed().items() if k != "scan_guess"}}
    assert HI.scan_guess_saved({}, first) == (["placed", "placed", "changed"], ["fur_00000002"])
    stored = {"fur_00000001": _guessed(), "fur_00000002": _marked(first["fur_00000002"]), "fur_00000005": _guessed("table", 1.2, 0.8, 0.75)}
    # Moved, turned, recoloured, or a size off by a rounding: still the guess, and nothing counted.
    same = {"fur_00000001": {**_guessed(w=2.0004, colors=["#5b6b7a"]), "x_m": 3.0, "rotation": 90.0}}
    assert HI.scan_guess_saved(stored, same) == ([], [])
    # Its kind, or any of its sizes, changed: changed, and marked.
    for change in ({"kind": "sofa"}, {"width_m": 2.1}, {"depth_m": 1.5}, {"height_m": 0.45}):
        p = _guessed()
        p["recipe"].update(change)
        assert HI.scan_guess_saved(stored, {"fur_00000001": p}) == (["changed"], ["fur_00000001"]), change
    # Marked: changed again, set back to the guess, or sent by a draft from before the mark (without it), nothing more,
    # and the mark kept.
    for again in (_guessed("chair", 0.5, 0.5, 0.85, height_m=1.05), _guessed("chair", 0.5, 0.5, 0.85), _marked(_guessed("chair", 0.5, 0.5, 0.85))):
        assert HI.scan_guess_saved(stored, {"fur_00000002": again}) == ([], ["fur_00000002"]), again
    # Removed while still the guess: removed; the owner's own since (marked), or never a guess: nothing.
    assert HI.scan_guess_saved(stored, {"fur_00000005": None, "fur_00000002": None, "fur_00000009": None}) == (["removed"], [])


def test_a_3d_save_counts_whether_the_guesses_held(tmp_path, disk):  # noqa: F811
    from tests.test_house3d_edit import _edit, _on
    h, conn = _on(tmp_path)
    bed, table = _guessed(), _guessed("table", 1.2, 0.8, 0.75)
    assert "data" in _edit(h, conn, pieces={"fur_00000001": bed, "fur_00000002": table})
    assert _ours(h, "scan_guess:") == {"placed": 2}
    out = _edit(h, conn, pieces={"fur_00000001": {**bed, "x_m": 4.0}, "fur_00000002": _guessed("table", 1.2, 0.8, 0.75, height_m=0.9)})
    assert _ours(h, "scan_guess:") == {"placed": 2, "changed": 1}
    assert out["data"]["pieces"]["fur_00000002"]["scan_guess"]["height_m"] == 0.75, "the guess as placed stays in the file"
    assert "error" in _edit(h, conn, pieces={"fur_00000001": _guessed(width_m=99.0)})          # refused: nothing written
    assert _ours(h, "scan_guess:") == {"placed": 2, "changed": 1}
    conn.send_error.reset_mock()
    _edit(h, conn, pieces={"fur_00000001": None, "fur_00000002": None})
    assert _ours(h, "scan_guess:") == {"placed": 2, "changed": 1, "removed": 1}, "the changed table, removed, is the owner's own"


def test_a_box_set_back_to_its_guess_and_changed_again_counts_changed_once(tmp_path, disk):  # noqa: F811
    """Resize, Save, slide back within 5 mm, Save, resize, Save: one box, changed once; removed after, nothing more. The
    mark is in the file and in the answer the panel's draft starts from, and a draft from before it doesn't lose it."""
    from tests.test_house3d_edit import _edit, _on
    h, conn = _on(tmp_path)
    _edit(h, conn, pieces={"fur_00000001": _guessed()})
    out = _edit(h, conn, pieces={"fur_00000001": _guessed(width_m=2.3)})
    assert _ours(h, "scan_guess:") == {"placed": 1, "changed": 1}
    p = out["data"]["pieces"]["fur_00000001"]
    assert p["scan_guess"] == {"kind": "bed", "width_m": 2.0, "depth_m": 1.6, "height_m": 0.55, "changed": True}
    out = _edit(h, conn, pieces={"fur_00000001": {**p, "recipe": {**p["recipe"], "width_m": 2.004}}})   # slid back
    assert out["data"]["pieces"]["fur_00000001"]["scan_guess"]["changed"] is True
    out = _edit(h, conn, pieces={"fur_00000001": _guessed(width_m=2.2)})          # resized, sent without the mark
    assert out["data"]["pieces"]["fur_00000001"]["scan_guess"]["changed"] is True
    assert "error" not in _edit(h, conn, pieces={"fur_00000001": None})
    assert _ours(h, "scan_guess:") == {"placed": 1, "changed": 1}, "changed once, and never removed too"


def test_the_count_never_fails_a_save(tmp_path, disk, monkeypatch):  # noqa: F811
    """A hand-made guess whose size is no number (an int too big for a float: OverflowError), and a count that fails
    for any reason: the Save is written and answered as saved, and a failure is noted quietly."""
    from custom_components.padspan_ha import quiet_errors as Q
    from tests.test_house3d_edit import _edit, _on
    h, conn = _on(tmp_path)
    odd = _guessed()
    odd["scan_guess"]["width_m"] = 10 ** 400
    out = _edit(h, conn, pieces={"fur_00000001": odd})
    assert "fur_00000001" in out["data"]["pieces"] and _ours(h, "scan_guess:") == {"placed": 1, "changed": 1}
    for pid, broken in (("fur_00000002", (HI, "scan_guess_saved")), ("fur_00000003", (T, "bump"))):
        with monkeypatch.context() as m:
            m.setattr(*broken, lambda *a, **k: 1 / 0)
            out = _edit(h, conn, pieces={pid: _guessed("table", 1.2, 0.8, 0.75)})
        assert "error" not in out and pid in out["data"]["pieces"], broken
    assert (Q.COUNTS["ws_house3d:scan_guess"], Q.COUNTS["ws_house3d:bump"]) == (1, 1) and _ours(h, "scan_guess:") == {"placed": 1, "changed": 1}
