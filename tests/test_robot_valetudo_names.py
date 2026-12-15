# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A robot running Valetudo at its address: its rooms named from PadSpan's, split and joined first where the owner
chose (robot_valetudo_names.py, ws_robot_setup "names", the status's top-level setup block; brief 2026-12-05 item 2).

Against test_robot_atlas's fake Valetudo, also answering MapSegmentEditCapability and MapSegmentRenameCapability as
Valetudo master does (ValetudoEdits): a split along its line, a join of two rooms that touch, each dropping the names
of the rooms it made (as Valetudo does), a rename, and a refusal as HTTP 500 with the robot's own sentence. What
matters most: nothing is changed on the robot but by the setup command (the card asks first); each change only where
its capability list has it; each split and join read back on its map before the next; the names after them, each
room followed by its floor even where the robot numbered its rooms again; the robot's refusals in a code the card
words; and the link's rooms the robot's rooms afterwards.

Not checked here: a real robot. Nothing in this file was run against Valetudo on a robot.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import robot_valetudo_names as rvn
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_setup as wrs
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.test_robot_atlas import CAPS_ALL, ValetudoAtlas
from tests.test_robot_ha import _wsc
from tests.test_vacuum_run import PS, _house_with, _ws

CAPS_EDIT = [*CAPS_ALL, vr.EDIT_CAP, vr.RENAME_CAP]
def _poly(x0, y0, x1, y1):
    return {"type": "poly", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "floor_id": "main"}



# test_vacuum_run's house (its link is the map's cm: world m = cm / 100) under PadSpan's rooms. The robot's Kitchen
# (x 0.05-4 m) is your Kitchen and Dining, a wall at x = 2 m between them; its Hall, Closet and Pantry as they are.
SPLIT = {"Kitchen": _poly(0, 0, 2, 4.05), "Dining": _poly(2, 0, 4, 4.05), "Hall": _poly(4, 0, 8, 4.05),
         "Pantry": _poly(1, 4.1, 2.2, 5.1)}
# The robot's Kitchen and Hall both in your Living room: two of its rooms in one of yours, touching.
JOIN = {"Living": _poly(0, 0, 8, 4.05), "Pantry": _poly(1, 4.1, 2.2, 5.1)}
ADJACENT = "Segment join failed. Can't join segments that aren't adjacent to each other."


def _runs(px) -> list[int]:
    out: list[int] = []
    for x, y in sorted(px, key=lambda q: (q[1], q[0])):
        if out and out[-2] == y and out[-3] + out[-1] == x:
            out[-1] += 1
        else:
            out += [x, y, 1]
    return out


class ValetudoEdits(ValetudoAtlas):
    """The Atlas card's fake Valetudo, its map's rooms changed as Valetudo master changes them: split_segment along
    its line (pA, pB in cm; the side to its right keeps the id, the other gets the next one), join_segments of two
    rooms within two pixels of each other into the first, both without a name after; rename_segment. renumber: each
    change also numbers every room again (Valetudo #1635). refuse: the robot's own sentence, sent with HTTP 500 for
    every change, or 400 (a request it can't read, no sentence). unseen: a change taken and never shown. late_names: a
    name shows on its map only from the read after the next one, as on a real robot (renameSegment in Valetudo master
    asks for a new map without waiting for it, and its map route serves the one it has)."""

    def __init__(self, *a, caps=CAPS_EDIT, renumber=0, refuse=None, unseen=False, late_names=False, **kw):
        super().__init__(*a, caps=caps, **kw)
        self.renumber, self.refuse, self.unseen, self.late_names = renumber, refuse, unseen, late_names
        self.named: dict[str, str] = {}

    def _name(self) -> None:
        rooms = self.rooms()
        for sid, name in self.named.items():
            rooms[sid] = (name, rooms[sid][1])
        self.named = {}
        keep, self.renumber = self.renumber, 0              # a name never numbers its rooms again
        self._put_rooms(rooms)
        self.renumber = keep

    def rooms(self) -> dict[str, tuple[str, set]]:
        return {str(lay["metaData"]["segmentId"]): (lay["metaData"].get("name") or "", set(vi._layer_pixels(lay)))
                for lay in self.vmap["layers"] if lay["type"] == "segment"}

    def _put_rooms(self, rooms: dict[str, tuple[str, set]]) -> None:
        if self.renumber:
            rooms = {str(int(k) + self.renumber): v for k, v in rooms.items()}
        other = [lay for lay in self.vmap["layers"] if lay["type"] != "segment"]
        segs = [{"type": "segment", "metaData": {"segmentId": k, **({"name": n} if n else {})}, "compressedPixels": _runs(px)}
                for k, (n, px) in sorted(rooms.items(), key=lambda kv: int(kv[0]))]
        self.vmap = {**self.vmap, "layers": other + segs}

    async def call(self, hass, base, method, path, body=None, auth=None):
        if path not in (vr.EDIT_PATH, vr.RENAME_PATH):
            out = await super().call(hass, base, method, path, body, auth)
            if path == vr.MAP_PATH and self.named:
                self._name()                                # shown from the next read on
            return out
        self.log.append((method, path, body))
        assert method == "PUT" and self.status == "docked"
        if self.refuse == 400:
            raise vr.RobotError("refused", "The robovac answered HTTP 400")
        if self.refuse:
            raise vr.RobotError("refused", "The robovac answered HTTP 500", self.refuse)
        if self.unseen:
            return None
        rooms = self.rooms()
        if body["action"] == "rename_segment":
            assert body["segment_id"] in rooms
            self.named[body["segment_id"]] = body["name"]
            if not self.late_names:
                self._name()
            return None
        if body["action"] == "split_segment":
            (ax, ay), (bx, by) = (body["pA"]["x"], body["pA"]["y"]), (body["pB"]["x"], body["pB"]["y"])
            _n, px = rooms[body["segment_id"]]
            right = {p for p in px if (bx - ax) * ((p[1] + 0.5) * PS - ay) - (by - ay) * ((p[0] + 0.5) * PS - ax) < 0}
            if not right or right == px:
                raise vr.RobotError("refused", "The robovac answered HTTP 500", "Failed to split segment. At least one "
                                    "of the resulting segments is too small.")
            rooms[body["segment_id"]] = ("", right)
            rooms[str(max(int(k) for k in rooms) + 1)] = ("", px - right)
        else:
            a, b = rooms[body["segment_a_id"]][1], rooms[body["segment_b_id"]][1]
            if not any((x + dx, y + dy) in b for x, y in a for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)):
                raise vr.RobotError("refused", "The robovac answered HTTP 500", ADJACENT)
            rooms[body["segment_a_id"]] = ("", a | b)
            del rooms[body["segment_b_id"]]
        self._put_rooms(rooms)
        return None

    def edits(self) -> list[dict]:
        return [b for m, p, b in self.log if p in (vr.EDIT_PATH, vr.RENAME_PATH)]


def _house(monkeypatch, rooms=SPLIT, **robot):
    rob = ValetudoEdits(**robot)
    h, vs, _cal, _ = _house_with(monkeypatch, rob)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: rooms)
    got: list = []
    monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: got.append(ev) or True)
    return h, vs, rob, got


def _caps(h, vs):
    asyncio.run(vr.driver_for(h, vs).capabilities())       # as the Atlas card's read keeps them


def _status(h, rooms=True):
    return asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=rooms)).result


def _names(h) -> dict:
    return {e["segment_id"]: e for e in _status(h)["setup"]["names"]}


def _set(h, **msg):
    return asyncio.run(_wsc(wrs.ws_robot_setup, h, action="names", **msg))


# ── the status: its Set up only where its Valetudo renames rooms, its rooms matched on a read with them ──

def test_the_status_has_a_setup_only_where_its_valetudo_renames_rooms_and_reads_no_capabilities(monkeypatch):
    h, vs, rob, _ = _house(monkeypatch)
    r = _status(h)
    assert "setup" not in r and "driver" not in r                  # its capabilities not read yet: none
    assert not [p for _m, p, _b in rob.log if p == vr.CAPS_PATH]   # the status never asks for them (contracts §5.8)
    _caps(h, vs)
    r = _status(h)
    assert r["setup"]["can"] == {"split": True, "join": True, "rename": True} and r["setup"]["names_from"] == "map"
    names = {e["segment_id"]: e for e in r["setup"]["names"]}
    assert (names["1"]["case"], names["1"]["rooms"], names["1"]["wall"]) == ("split", ["Dining", "Kitchen"], True)
    assert (names["2"]["room"], names["4"]["room"], names["3"]["case"]) == ("Hall", "Pantry", "none")
    assert names["1"]["robot_name"] == "Kitchen" and names["3"]["robot_name"] == "Closet"
    # A read without the rooms: what it can do, not its rooms (the card keeps the last).
    assert _status(h, rooms=False)["setup"] == {"can": {"split": True, "join": True, "rename": True}}
    # Renaming alone, or neither (Roborock V1 has neither): offered as it is, or no Set up at all.
    for caps, want in ((CAPS_ALL + [vr.RENAME_CAP], {"split": False, "join": False, "rename": True}),
                       (CAPS_ALL + [vr.EDIT_CAP], None), (CAPS_ALL, None)):
        h.data[DOMAIN].pop(vr.CAPS_KEPT, None)
        rob.caps = caps
        _caps(h, vs)
        got = _status(h).get("setup")
        assert (got or {}).get("can") == want, caps
    # Reading the status never changes the robot's map.
    assert rob.edits() == []


def test_its_rooms_are_not_matched_on_a_map_that_moved_or_without_its_link(monkeypatch):
    h, vs, _rob, _ = _house(monkeypatch)
    _caps(h, vs)
    vs.data["link"]["dock"] = {"x_m": 1.0, "y_m": 1.0}             # its dock no longer where the link has it
    r = _status(h)
    assert r["map_check"] == "map_changed" and r["setup"]["names"] == [] and r["setup"]["names_from"] is None
    vs.data["robot"]["url"], vs.data["link"] = "http://192.168.1.50", None     # its address given, its map not imported
    assert _status(h)["setup"]["names"] == []


# ── naming, splitting and joining, through the setup command only ──

def test_a_room_over_two_of_yours_is_split_along_your_wall_read_back_then_each_part_named(monkeypatch):
    h, vs, rob, got = _house(monkeypatch)
    vs.data["link"]["room_match"] = [{"segment_id": "1", "robot_name": "Kitchen", "room": "Kitchen"}]   # the import's
    _caps(h, vs)
    _names(h)
    conn = _set(h, names=[{"segment_id": "3", "name": "Storage"}], splits=["1"])
    assert conn.error is None, conn.error
    edits = rob.edits()
    # The split first, along PadSpan's wall at x = 2 m (200 cm), past both ends of it; then the names.
    split = edits[0]
    assert split["action"] == "split_segment" and split["segment_id"] == "1"
    assert split["pA"]["x"] == split["pB"]["x"] == 200 and sorted([split["pA"]["y"], split["pB"]["y"]]) == [-30, 435]
    assert all(isinstance(v, int) for p in ("pA", "pB") for v in split[p].values())
    assert [e["action"] for e in edits] == ["split_segment", "rename_segment", "rename_segment", "rename_segment"]
    # Read back on its map before anything more was sent.
    i = next(n for n, (m, p, b) in enumerate(rob.log) if p == vr.EDIT_PATH)
    assert any(p == vr.MAP_PATH for _m, p, _b in rob.log[i + 1:i + 4])
    names = {k: n for k, (n, _px) in rob.rooms().items()}
    assert names["3"] == "Storage" and sorted([names["1"], names["5"]]) == ["Dining", "Kitchen"]
    assert (names["2"], names["4"]) == ("Hall", "Pantry")             # never sent: the owner kept them
    assert got.count("robot_drv:segment_split") == 1 and got.count("robot_drv:segment_renamed") == 3
    # The link's rooms are the robot's now: each with the room it lies in, under its name now.
    match = {m["segment_id"]: (m["robot_name"], m["room"]) for m in vs.data["link"]["room_match"]}
    assert match == {"1": (names["1"], names["1"]), "5": (names["5"], names["5"]), "2": ("Hall", "Hall"),
                     "3": ("Storage", ""), "4": ("Pantry", "Pantry")}
    assert vs.store.async_save.await_count >= 1


def test_two_of_its_rooms_in_one_of_yours_are_joined_then_named_or_numbered(monkeypatch):
    h, vs, rob, got = _house(monkeypatch, rooms=JOIN)
    _caps(h, vs)
    names = _names(h)
    assert names["1"]["case"] == names["2"]["case"] == "several" and names["1"]["group"] == ["2", "1"]
    assert names["1"]["merge"] is True and names["1"]["merge_order"] == ["2", "1"]
    # Numbered: names only.
    conn = _set(h, names=[{"segment_id": "2", "name": "Living"}, {"segment_id": "1", "name": "Living 2"}])
    assert conn.error is None and [e["action"] for e in rob.edits()] == ["rename_segment"] * 2
    rob.log.clear()
    # Joined: the two into one, read back, then named after your room (Valetudo dropped its name).
    conn = _set(h, merges=[["2", "1"]])
    assert conn.error is None, conn.error
    assert rob.edits() == [{"action": "join_segments", "segment_a_id": "2", "segment_b_id": "1"},
                           {"action": "rename_segment", "segment_id": "2", "name": "Living"}]
    assert set(rob.rooms()) == {"2", "3", "4"} and rob.rooms()["2"][0] == "Living"
    assert got.count("robot_drv:segment_merged") == 1


def test_the_links_rooms_hold_the_names_sent_though_its_map_shows_them_a_read_later(monkeypatch):
    """Valetudo's renameSegment asks for a new map without waiting for it (master 08162e53: Roborock, Dreame, Viomi),
    so the map read right after the names still has the old ones. The link keeps each room PadSpan named under the
    name it sent, so its match still holds once the robot shows that name (review 2026-12-06)."""
    h, vs, rob, _ = _house(monkeypatch, rooms=JOIN, late_names=True)
    vs.data["link"]["room_match"] = []
    conn = _set(h, names=[{"segment_id": "2", "name": "Living"}, {"segment_id": "1", "name": "Living 2"}])
    assert conn.error is None, conn.error
    match = {m["segment_id"]: (m["robot_name"], m["room"]) for m in vs.data["link"]["room_match"]}
    assert match["1"] == ("Living 2", "Living") and match["2"] == ("Living", "Living")
    assert match["4"] == ("Pantry", "Pantry")                         # not named here: as its map has it
    segs = vr.segments_of(asyncio.run(vr.driver_for(h, vs).plan_map()))
    assert {s["id"]: s["name"] for s in segs}["1"] == "Living 2"     # the robot shows the names now
    got = {s["id"]: s["room"] for s in rp.segment_rooms(segs, vs.data["link"], JOIN)}
    assert (got["1"], got["2"], got["4"]) == ("Living", "Living", "Pantry")


def test_rooms_numbered_again_by_the_robot_are_followed_by_their_floor(monkeypatch):
    """Valetudo may number its rooms again on a split or join (#1635): a name goes to the room that holds the floor it
    was asked for, never to whatever room has its old id now."""
    h, vs, rob, _ = _house(monkeypatch, renumber=10)
    _caps(h, vs)
    _names(h)
    conn = _set(h, names=[{"segment_id": "3", "name": "Storage"}, {"segment_id": "2", "name": "Hallway"}], splits=["1"])
    assert conn.error is None, conn.error
    names = {k: n for k, (n, _px) in rob.rooms().items()}
    assert set(names) == {"11", "12", "13", "14", "15"}
    assert (names["12"], names["13"], names["14"]) == ("Hallway", "Storage", "Pantry")
    assert sorted([names["11"], names["15"]]) == ["Dining", "Kitchen"]


def test_each_change_only_where_its_valetudo_has_it_and_only_on_its_dock(monkeypatch):
    h, vs, rob, _ = _house(monkeypatch, caps=CAPS_ALL + [vr.RENAME_CAP])
    _caps(h, vs)
    for msg in ({"splits": ["1"]}, {"merges": [["2", "1"]]}):
        conn = _set(h, **msg)
        assert conn.error[0] == "not_supported", (msg, conn.error)
    assert rob.edits() == []
    assert _set(h, names=[{"segment_id": "3", "name": "Storage"}]).error is None
    h, vs, rob, _ = _house(monkeypatch, caps=CAPS_ALL + [vr.EDIT_CAP])
    assert _set(h, names=[{"segment_id": "3", "name": "Storage"}]).error[0] == "not_supported" and rob.edits() == []
    # Valetudo's own editor changes a docked robot's rooms only, and so does PadSpan.
    h, vs, rob, _ = _house(monkeypatch)
    rob.status = "cleaning"
    assert _set(h, names=[{"segment_id": "3", "name": "Storage"}]).error[0] == "robot_busy" and rob.edits() == []
    rob.status = "idle"
    assert _set(h, splits=["1"]).error[0] == "robot_busy" and rob.edits() == []


def test_everything_is_checked_before_anything_is_sent(monkeypatch):
    h, vs, rob, _ = _house(monkeypatch)
    for msg, code in (({"splits": ["2"]}, "rooms_changed"),                      # one room: nothing to split
                      ({"merges": [["2", "4"]]}, "rooms_changed"),               # not one of your rooms
                      ({"splits": ["9"]}, "segment_gone"),
                      ({"names": [{"segment_id": "9", "name": "X"}]}, "segment_gone"),
                      ({"names": []}, "segment_gone")):
        conn = _set(h, **msg)
        assert conn.error is not None and conn.error[0] == code, (msg, conn.error)
    vs.data["link"]["dock"] = {"x_m": 1.0, "y_m": 1.0}
    assert _set(h, splits=["1"]).error[0] == "map_changed"
    vs.data["robot"]["url"], vs.data["link"] = "http://192.168.1.50", None     # its address given, its map not imported
    assert _set(h, names=[{"segment_id": "3", "name": "X"}]).error[0] == "no_map"
    assert rob.edits() == []
    # A Valetudo robot at its address has no other setup step.
    for action in ("map", "backup", "restore", "lineup", "link", "make_floor", "undo"):
        assert asyncio.run(_wsc(wrs.ws_robot_setup, h, action=action)).error[0] == "not_supported", action
    assert rob.edits() == []


def test_a_name_is_sent_at_most_23_characters(monkeypatch):
    h, _vs, rob, _ = _house(monkeypatch)
    assert _set(h, names=[{"segment_id": "3", "name": "A" * 30}]).error is None
    assert rob.edits() == [{"action": "rename_segment", "segment_id": "3", "name": "A" * rvn.NAME_MAX}]
    assert rvn.NAME_MAX == 23                                       # Roborock's limit in Valetudo


@pytest.mark.parametrize("said, code", [
    (ADJACENT, "not_adjacent"),
    ("Segments must be adjacent!", "not_adjacent"),                              # Viomi
    (("Failed to split segment. Both ends of the cutting line need to be connected with a wall surrounding the chosen "
      "segment."), "split_not_at_wall"),                                         # Dreame's error 5
    ("Failed to split segment. At least one of the resulting segments is too small.", "split_too_small"),  # Dreame 6
    ("Split segment is too small!", "split_too_small"),                          # Viomi
    ("Got error 3 while splitting segments.", "map_edit_failed"),
    (400, "map_edit_failed"),                                                    # a 4xx, no sentence
])
def test_what_the_robot_refused_is_a_code_the_card_words_and_nothing_more_is_sent(monkeypatch, said, code):
    h, vs, rob, _ = _house(monkeypatch, refuse=said)
    vs.data["link"]["room_match"] = []
    conn = _set(h, names=[{"segment_id": "3", "name": "Storage"}], splits=["1"])
    assert conn.error[0] == code and conn.error[1] == rvn.WORDS[code], conn.error
    assert [b["action"] for b in rob.edits()] == ["split_segment"]               # no name after a refused split
    assert vs.data["link"]["room_match"] == []                                    # nothing changed on the robot


def test_a_robot_that_never_shows_the_change_stops_the_rest(monkeypatch):
    h, _vs, rob, got = _house(monkeypatch, unseen=True)
    monkeypatch.setattr(rvn, "EDIT_WAIT_S", 0.0)
    conn = _set(h, names=[{"segment_id": "3", "name": "Storage"}], splits=["1"])
    assert conn.error[0] == "map_edit_unseen" and "robot_drv:map_edit_unseen" in got
    assert [b["action"] for b in rob.edits()] == ["split_segment"]


def test_a_map_that_cant_be_read_after_the_names_leaves_the_link_as_it_was_and_the_names_stand(monkeypatch):
    h, vs, rob, _ = _house(monkeypatch)
    vs.data["link"]["room_match"] = [{"segment_id": "3", "robot_name": "Closet", "room": ""}]
    real = rob.call

    async def call(hass, base, method, path, body=None, auth=None):
        out = await real(hass, base, method, path, body, auth)
        if path == vr.RENAME_PATH:
            rob.map_fails = True                                      # its map can't be read from here on
        return out
    rob.call = call
    before = Q.COUNTS["robot_valetudo_names:refresh"]
    conn = _set(h, names=[{"segment_id": "3", "name": "Storage"}])
    assert conn.error is None and rob.rooms()["3"][0] == "Storage"
    assert vs.data["link"]["room_match"] == [{"segment_id": "3", "robot_name": "Closet", "room": ""}]
    assert Q.COUNTS["robot_valetudo_names:refresh"] == before + 1


def test_the_robots_own_sentence_comes_with_a_500_and_is_read_as_a_string_only():
    assert vr.said_of(b'"Segments must be adjacent!"') == "Segments must be adjacent!"
    assert vr.said_of(b'"  "') is None and vr.said_of(b"{}") is None and vr.said_of(b"\xff") is None
    assert vr.said_of(b"not json") is None and len(vr.said_of(('"' + "x" * 900 + '"').encode())) == vr.SAID_MAX
    e = vr.RobotError("refused", "The robovac answered HTTP 500", ADJACENT)
    assert rvn.refused_as(e).code == "not_adjacent" and vr.RobotError("auth", "x").said is None
    assert rvn.refused_as(vr.RobotError("unreachable", "x")).code == "unreachable"   # not answering stays as it is
    # Only robot_call reads it, inside the REST driver's requests; the edits go through edit_map alone.
    drv = vr.ValetudoRestDriver(SimpleNamespace(data={}), None, "http://192.168.1.50")
    with pytest.raises(vr.RobotError) as exc:
        asyncio.run(drv.edit_map(vr.CONTROL_PATH, {"action": "start"}))
    assert exc.value.code == "not_supported"
