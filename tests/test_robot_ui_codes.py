# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every robot code the backend can send has words in the panel (robot_contracts.md §13.3).

The codes come from the contract's fixtures (tests/fixtures/robot/errors.json and the status_*.json rows), not from
the Python, so the two lanes meet on the files: a refusal or row code the UI cannot word fails here. errors.json puts
every code in one of three maps: `worded` (the panel has words for it: the card's REFUSED in views/robovac_card.js,
robovac_works.js's REFUSED_MORE, robovac_atlas.js's ATLAS_REFUSED, robovac_link.js's LINK_REFUSED), `server_text`
(the server's own sentence is shown) and `asked` (the card asks, and shows no words).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_VIEWS = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
_FIX = _ROOT / "tests" / "fixtures" / "robot"

# robot_contracts.md §6.2: each row field's closed list.
# beacon and names: Valetudo over MQTT (names, 2026-12-06: its address unlocks naming its rooms, brief 2026-12-05 item 2)
# rooms: its rooms in Home Assistant tied to your areas, where it cleans areas (brief 2026-12-05 item 9)
FEATURES = {"controls", "map", "live", "runs", "find", "wifi_stop", "wifi_moving", "beacon", "names", "rooms"}
WHY_NO = {"no_position_in_ha", "no_goto_in_ha", "no_map_in_ha", "no_wifi_in_ha"}
WHY_STEP = {"import_map", "map_not_ready", "live_off", "give_address", "needs_custom_map", "first_run", "rooms_untied",
            "needs_extractor"}
ROW_NOTES = {"json_camera_hint", "map_other"}
DRIVER_NOTES = {"cloud", "schedules", "patrol"}   # patrol: it goes to a run's spots in its camera patrol (2026-12-15)

# Worded by the surface that shows them, a file a later package adds (WP11's Atlas card, RL's link part): required
# from the moment that file exists.
LATER = {"no_robot": "robovac_atlas.js", "no_preset": "robovac_atlas.js", "no_fit": "robovac_link.js", "no_link": "robovac_link.js"}


def _src(name: str) -> str:
    return (_VIEWS / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def js_keys(src: str, name: str) -> set[str]:
    """The keys of `const NAME = { key: (...) => ..., ... }` in a view (string literals blanked first, so a brace in
    a sentence cannot end the object early)."""
    m = re.search(r"(?:export )?const " + name + r" = \{", src)
    assert m, f"no const {name} = {{ … }}"
    body = re.sub(r'"(?:[^"\\]|\\.)*"', '""', src[m.end():])
    depth, j = 1, 0
    while depth:
        depth += {"{": 1, "}": -1}.get(body[j], 0)
        j += 1
    return set(re.findall(r"(?:^|[\s,{])(\w+):\s*\(", body[:j - 1]))


def _surfaces() -> dict[str, set[str]]:
    out = {"REFUSED": js_keys(_src("robovac_card.js"), "REFUSED"),
           "REFUSED_MORE": js_keys(_src("robovac_works.js"), "REFUSED_MORE")}
    if (_VIEWS / "robovac_atlas.js").is_file():
        out["ATLAS_REFUSED"] = js_keys(_src("robovac_atlas.js"), "ATLAS_REFUSED")
    if (_VIEWS / "robovac_link.js").is_file():
        out["LINK_REFUSED"] = js_keys(_src("robovac_link.js"), "LINK_REFUSED")
    return out


def _errors() -> dict[str, dict[str, str]]:
    return json.loads((_FIX / "errors.json").read_text(encoding="utf-8"))


def _statuses() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(_FIX.glob("status_*.json"))}


def test_the_parser_reads_a_map_with_braces_in_its_words():
    src = 'const X = {\n  a: () => t("{n} rooms"),\n  b: (d) => t("from {camera}", { camera: d.camera }),\n};\nconst Y = { c: () => 1 };'
    assert js_keys(src, "X") == {"a", "b"} and js_keys(src, "Y") == {"c"}


def test_each_code_is_in_exactly_one_list():
    e = _errors()
    assert set(e) == {"worded", "server_text", "asked"}
    w, s, a = set(e["worded"]), set(e["server_text"]), set(e["asked"])
    assert not (w & s) and not (w & a) and not (s & a)


def test_every_worded_code_has_words():
    worded = set().union(*_surfaces().values())
    left = set(_errors()["worded"]) - worded - set(LATER)
    assert not left, f"no words for {sorted(left)}: add them to robovac_works.js REFUSED_MORE (EN, and DE in i18n/de/robot.json)"
    for code, file in LATER.items():
        assert code in _errors()["worded"]
        if (_VIEWS / file).is_file():
            assert code in worded, f"{file} exists now: word {code} there"


def test_each_surface_words_its_own_set():
    """REFUSED_MORE words only codes the contract lists as worded; the Atlas's and the link part's sets are exact."""
    e, s = _errors(), _surfaces()
    assert s["REFUSED_MORE"] <= set(e["worded"]), sorted(s["REFUSED_MORE"] - set(e["worded"]))
    assert not (s["REFUSED_MORE"] & s["REFUSED"]), "a code the card words itself never falls back to REFUSED_MORE"
    if "ATLAS_REFUSED" in s:
        atlas = set(json.loads((_FIX / "atlas_errors.json").read_text(encoding="utf-8"))["codes"])
        assert s["ATLAS_REFUSED"] == atlas
    if "LINK_REFUSED" in s:
        assert s["LINK_REFUSED"] == {"no_fit", "no_link"}
    works = _src("robovac_works.js")
    assert js_keys(works, "HA_REFUSED") <= set(e["worded"]) and js_keys(works, "HA_ENDED") == {"taken_over"}


def test_every_row_and_note_code_has_words():
    works = _src("robovac_works.js")
    assert js_keys(works, "FEATURE") == FEATURES
    assert js_keys(works, "WHY") == WHY_NO
    assert js_keys(works, "STEP") == WHY_STEP
    assert js_keys(works, "NOTE") == ROW_NOTES
    assert js_keys(works, "NOTES") == DRIVER_NOTES
    assert js_keys(works, "TIER") == {"runs", "live", "card"}


def test_the_fixture_rows_use_only_the_closed_lists():
    seen = 0
    for name, st in _statuses().items():
        d = st.get("driver")
        if not d:
            continue
        for r in d["rows"]:
            seen += 1
            assert r["feature"] in FEATURES, (name, r)
            assert r["state"] in {"yes", "step", "no"}, (name, r)
            if r["state"] == "no":
                assert r["why"] in WHY_NO, (name, r)
            elif r["state"] == "step":
                assert r["why"] in WHY_STEP, (name, r)
            else:
                assert r["why"] is None, (name, r)
            assert r["note"] in ROW_NOTES | {None}, (name, r)
            link = r["link"]
            assert link is None or link == "padspan:import" or link.startswith(("/config/", "https://")), (name, r)
        for n in d["notes"]:
            assert n["code"] in DRIVER_NOTES, (name, n)
        assert FEATURES - {"beacon", "names", "rooms"} <= {r["feature"] for r in d["rows"]} <= FEATURES, name
    assert seen >= 28
    for r in _statuses()["status_unset"]["robots"]:
        assert r["tier"] in {"runs", "live", "card"}
