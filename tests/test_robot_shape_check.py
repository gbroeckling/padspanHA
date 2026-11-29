"""tools/robot_shape_check.py (robot plan 9.9 step 1, WP8): a read-only look at a
Dreame / MOVA robot in Home Assistant that prints the shapes the robot drivers
rely on and nothing private.

It runs here against a fake Home Assistant websocket that answers from a
recorded session (tests/fixtures/vacuum/dreame_ws_session.json, in the shapes
Tasshack dreame_vacuum v2.0.3 gives); no live Home Assistant is touched.
"""

from __future__ import annotations

import copy
import json
import re
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

_TOOLS = Path(__file__).resolve().parents[1] / "tools"
if not (_TOOLS / "robot_shape_check.py").is_file():
    # A generated PadSpan Bright tree carries the integration and the tests, not tools/.
    pytest.skip("no tools/ in this tree (a Bright build)", allow_module_level=True)
sys.path.insert(0, str(_TOOLS))

from websockets.sync.server import serve  # noqa: E402

import robot_shape_check as rsc  # noqa: E402

SESSION = json.loads((Path(__file__).parent / "fixtures" / "vacuum" / "dreame_ws_session.json").read_text(encoding="utf-8"))
TOKEN = "eyJhbGciOiJIUzI1NiJ9.the-owners-long-lived-token.c2lnbmF0dXJl"
LIVE = "camera.p10_pro_ultra_map"
VAC = "vacuum.p10_pro_ultra"


@contextmanager
def _ha(session: dict):
    """A Home Assistant websocket answering from the session; it logs every command it gets."""
    got: list[str] = []

    def handler(ws):
        ws.send(json.dumps({"type": "auth_required", "ha_version": session["ha_version"]}))
        auth = json.loads(ws.recv())
        got.append(auth["type"])
        if auth.get("access_token") != TOKEN:
            ws.send(json.dumps({"type": "auth_invalid", "message": "Invalid access token or password"}))
            return
        ws.send(json.dumps({"type": "auth_ok", "ha_version": session["ha_version"]}))
        states = iter(session["get_states"])
        for raw in ws:
            msg = json.loads(raw)
            got.append(msg["type"])
            result = next(states) if msg["type"] == "get_states" else session[msg["type"]]
            ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": result}))

    with serve(handler, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.socket.getsockname()[1]}", got


def _run(url: str, tmp_path: Path, capsys, token: str = TOKEN) -> tuple[int, str, list[float]]:
    (tmp_path / "token").write_text(token + "\n", encoding="utf-8")
    waits: list[float] = []
    code = rsc.main(env={"PADSPAN_HA_URL": url, "PADSPAN_HA_TOKEN_FILE": str(tmp_path / "token")}, sleep=waits.append)
    out = capsys.readouterr()
    return code, out.out + out.err, waits


class _Replay:
    """The session without a socket, for the variants."""

    def __init__(self, session: dict) -> None:
        self.session, self.version = session, session["ha_version"]
        self.states = iter(session["get_states"])

    def call(self, kind: str):
        return next(self.states) if kind == "get_states" else self.session[kind]


def _report(session: dict) -> tuple[str, int]:
    lines, code = rsc.report(rsc.collect(_Replay(session), sleep=lambda s: None))
    return "\n".join(lines), code


def _states(session: dict, eid: str) -> list[dict]:
    return [next(s for s in read if s["entity_id"] == eid) for read in session["get_states"]]


def test_it_prints_the_shapes_the_plan_relies_on(tmp_path, capsys):
    with _ha(SESSION) as (url, _):
        code, out, waits = _run(url, tmp_path, capsys)
    assert code == 0, out
    assert waits == [15.0, 15.0], "three reads, 15 s apart"
    for line in ("vacuums: 1 on dreame_vacuum; other platforms: roborock 1",
                 "  vacuum_position: {x: int, y: int, a: int}",
                 "  charger_position: {x: int, y: int, a: int}",
                 "  calibration_points: [3x {vacuum: {x: int, y: int}, map: {x: int, y: int}}]",
                 "  map_id: int", "  saved_map_id: int", "  frame_id: int", "  updated_at: str",
                 "  status: str", "  supported_features: int",
                 "  frame_id: changed 1 of 2 times", "  updated_at: changed 1 of 2 times",
                 "  map_id: the same in every read", "  saved_map_id: the same in every read",
                 "  vacuum status words: charging (state docked)",
                 "  vacuum_goto [on vacuum]: x* number, y* number",
                 "RESULT: everything the plan relies on is there"):
        assert line in out.splitlines(), line
    assert "  rooms: {<3 ids>: {x0: int, y0: int, x1: int, y1: int, room_id: int, name: str," in out
    assert re.search(r"^  camera +map_map_data +disabled by integration$", out, re.M)
    assert re.search(r"^  sensor +battery_level +enabled$", out, re.M)
    assert "12.5 mm per pixel along x, 12.5 along y; robot x at 0 deg in the picture; robot y points up" in out
    assert "dreame_vacuum services: 46" in out
    assert "DIFFERS" not in out


def test_nothing_private_is_printed(tmp_path, capsys):
    with _ha(SESSION) as (url, _):
        _, out, _ = _run(url, tmp_path, capsys)
    cam = _states(SESSION, LIVE)[0]["attributes"]
    secret = [TOKEN, cam["access_token"], "token=", "?token"]
    for d in SESSION["config/device_registry/list"]:
        secret += [d["id"], d["name"], d["name_by_user"] or d["name"], d["serial_number"] or d["id"]]
        secret += [str(v) for pair in d["identifiers"] + d["connections"] for v in pair[1:]]
    for e in SESSION["config/entity_registry/list"]:
        secret += [e["entity_id"], e["unique_id"], e["id"], e["entity_id"].split(".", 1)[1]]
    for read in SESSION["get_states"]:
        secret += [s["attributes"]["friendly_name"] for s in read if "friendly_name" in s["attributes"]]
    secret += [r["name"] for r in cam["rooms"].values()] + ["Ground Floor", "Hallway Robot"]
    hits = [s for s in secret if s.lower() in out.lower()]
    assert hits == [], f"printed: {hits}"
    # Places: the robot's, the dock's, the router's, the room boxes and the calibration's pixels.
    numbers = {cam["vacuum_position"]["x"], cam["vacuum_position"]["y"], cam["charger_position"]["y"],
               cam["router_position"]["x"], cam["router_position"]["y"]}
    numbers |= {v for r in cam["rooms"].values() for v in (r["x0"], r["y0"], r["x1"], r["y1"])}
    numbers |= {p["map"][k] for p in cam["calibration_points"] for k in "xy"}
    assert [n for n in numbers if re.search(rf"(?<![\d.]){n}(?![\d.])", out)] == []


def test_attributes_keyed_by_data_never_show_their_keys():
    # The owner may name a map with one lowercase word: Tasshack keys the vacuum's rooms by it, and it
    # looks like a field name, so only KEYED hides it. The other keyed attributes come keyed by ids or
    # dated labels; they get word keys here so KEYED is held to all of them.
    s = copy.deepcopy(SESSION)
    for st in _states(s, VAC):
        a = st["attributes"]
        a["rooms"] = {"upstairs": a["rooms"]["Ground Floor"]}
        a["shortcuts"] = {"nightly": {"id": 32, "name": "Nightly", "tasks": [[{"segment_id": 3}]]}}
        a["Basement Den"] = 1                                   # an attribute named by data, not a field name
    for st in _states(s, LIVE):
        a = st["attributes"]
        a["obstacles"] = {"sockpile": {"x": 1187, "y": 693, "type": "Sock"}}
        a["cleaning_history_picture"] = {"mondayrun": "/api/x?token=abc"}
        a["cruising_history_picture"] = {"patrolrun": "/api/x?token=abc&cruising=1"}
    out, code = _report(s)
    assert code == 0, out
    lines = out.splitlines()
    assert "  rooms: {<1 keys>: [3x {id: int, name: str, icon: str, type: int, index: int}]}" in lines
    assert "  <key>: int" in lines
    for word in ("upstairs", "nightly", "basement", "sockpile", "mondayrun", "patrolrun", "1187"):
        assert word not in out.lower(), word


def test_it_only_reads(tmp_path, capsys):
    with _ha(SESSION) as (url, got):
        _run(url, tmp_path, capsys)
        assert got == ["auth", "config/entity_registry/list", "config/device_registry/list", "get_services",
                       "get_states", "get_states", "get_states"]
        got.clear()
        ha = rsc.Ha(url, TOKEN)
        try:
            for kind in ("call_service", "execute_script", "fire_event", "config/entity_registry/update"):
                with pytest.raises(rsc.HaError, match="not one of this tool's reads"):
                    ha.call(kind)
        finally:
            ha.close()
        assert got == ["auth"], "a refused command never reaches Home Assistant"
    src = (_TOOLS / "robot_shape_check.py").read_text(encoding="utf-8")
    assert src.count(".send(") == 2, "the auth message and Ha.call are the only things sent"
    assert set(rsc.READS) == {"get_states", "get_services", "config/entity_registry/list", "config/device_registry/list"}


def test_a_refused_token_is_said_without_the_token(tmp_path, capsys):
    wrong = "eyJ.a-wrong-token.sig"
    with _ha(SESSION) as (url, _):
        code, out, _ = _run(url, tmp_path, capsys, token=wrong)
    assert code == 1
    assert "Home Assistant refused the token" in out
    assert wrong not in out and TOKEN not in out


def test_without_the_address_or_token_file_it_says_how_to_run_it(capsys):
    assert rsc.main(env={}) == 2
    assert "PADSPAN_HA_TOKEN_FILE" in capsys.readouterr().err


def test_an_unpaired_robot_reads_as_map_not_ready():
    s = copy.deepcopy(SESSION)
    default = [{"vacuum": {"x": x, "y": y}, "map": {"x": 0, "y": 0}} for x, y in rsc.CAL_ROBOT]
    for st in _states(s, LIVE):
        a = st["attributes"]
        st["attributes"] = {"access_token": a["access_token"], "calibration_points": default,
                            "color_scheme": a["color_scheme"], "entity_picture": a["entity_picture"],
                            "friendly_name": a["friendly_name"]}
    out, code = _report(s)
    assert code == 0, out
    assert "not located yet: the camera has no vacuum_position and no rooms (only the default calibration)" in out
    assert "  vacuum_position: absent" in out and "mm per pixel" not in out


def test_a_shape_the_plan_does_not_expect_is_flagged():
    s = copy.deepcopy(SESSION)
    for st in _states(s, LIVE):
        st["attributes"]["vacuum_position"] = "(1187, 693, a = 87)"      # a Point that went out as its str()
    for st in _states(s, VAC):
        st["attributes"]["supported_features"] -= 8192                    # no START
    goto = s["get_services"]["dreame_vacuum"]["vacuum_goto"]["fields"]
    goto["x_coord"] = goto.pop("x")
    out, code = _report(s)
    assert code == 1
    assert "  DIFFERS vacuum_position {x, y, a}: numbers (a may be null) (got str)" in out
    assert "  DIFFERS supported_features has the bit for vacuum.start (8192)" in out
    assert "  DIFFERS vacuum_goto has a required field x (got no such field)" in out
    assert "RESULT: 3 difference(s) from the plan: fix FakeDreame (tests/robot_fakes.py) first" in out
    assert "1187" not in out


def test_a_place_that_moves_while_the_sample_id_stands_still_is_flagged():
    s = copy.deepcopy(SESSION)
    first, *rest = _states(s, LIVE)
    for n, st in enumerate(rest, 1):
        st["attributes"].update(frame_id=first["attributes"]["frame_id"], updated_at=first["attributes"]["updated_at"])
        st["attributes"]["vacuum_position"] = {"x": 1187 + 400 * n, "y": 693, "a": 87}
    out, code = _report(s)
    assert code == 1
    assert "  vacuum_position: changed 2 of 2 times" in out
    assert "  DIFFERS each time the robot's place changed, frame_id or updated_at changed too" in out


def test_no_dreame_robot_says_so():
    s = copy.deepcopy(SESSION)
    s["config/entity_registry/list"] = [e for e in s["config/entity_registry/list"] if e["platform"] != "dreame_vacuum"]
    out, code = _report(s)
    assert code == 1
    assert "RESULT: no vacuum on dreame_vacuum here" in out


def test_shapes_never_show_keys_that_are_data():
    assert rsc.shape({"3": {"x0": 1, "name": "Den"}, "7": {"x0": 2}}) == "{<2 ids>: {x0: int, name?: str}}"
    # The vacuum's rooms are keyed by map name; a lowercase one still looks like a field name.
    assert rsc.shape({"upstairs": [{"id": 1}]}, keyed=True) == "{<1 keys>: [1x {id: int}]}"
    assert rsc.shape({"1: 11/26 18:05 - Room Cleaning": "/api/x?token=abc"}) == "{<1 keys>: str}"
    assert rsc.shape([1, None, 2.5, True]) == "[4x int | null | float | bool]"
    assert rsc.shape({"x": 1, "y": -2, "a": None}) == "{x: int, y: int, a: null}"


def test_the_tool_stays_out_of_the_integration():
    pkg = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    assert not (pkg / "robot_shape_check.py").exists()
    assert not [p for p in pkg.rglob("*.py") if "robot_shape_check" in p.read_text(encoding="utf-8")]
