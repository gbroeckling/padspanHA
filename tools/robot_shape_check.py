"""Read-only shape check of a Dreame / MOVA robot in Home Assistant (robot plan 9.9, step 1).

    PADSPAN_HA_URL=http://<ha>:8123 PADSPAN_HA_TOKEN_FILE=<file> python tools/robot_shape_check.py

The token file holds a long-lived access token (HA profile -> Security). It is
read from outside the repo, sent only in the websocket's auth message and never
printed. The tool sends nothing but these reads: get_states, get_services,
config/entity_registry/list and config/device_registry/list. It calls no
service, so it writes nothing to Home Assistant and never moves the robot.

For each vacuum on the dreame_vacuum platform it prints:
  * its device's maker, model and firmware, and every entity on the device:
    domain, unique-id suffix, enabled or disabled;
  * for the vacuum, the live map camera and the battery sensor: every attribute
    key with the shape of its value (over the websocket the values arrive as
    JSON, so these are dicts and lists, not Home Assistant's in-process objects);
  * three reads 15 s apart: whether frame_id, updated_at, map_id, saved_map_id
    and the robot's place change, and the status words the vacuum showed;
  * the dreame_vacuum services with their fields, and the vacuum ones the card uses;
  * what the plan relies on, one line each, marked DIFFERS where it does not hold.

It prints no token, name, room, position or id. Unique ids show only as the
suffix after the robot's own prefix, and values only where they are closed
words (states, the status word, a disabled-by reason) or the
supported_features number. Exit 1 when something differs from the plan or
nothing could be read.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

# The only websocket commands sent: each one reads.
READS = ("get_states", "get_services", "config/entity_registry/list", "config/device_registry/list")
PLATFORM = "dreame_vacuum"
# Attributes keyed by data (segment ids, map names, picture labels): their keys are never printed.
KEYED = frozenset({"rooms", "obstacles", "cleaning_history_picture", "cruising_history_picture", "shortcuts"})
WORD = re.compile(r"[a-z][a-z0-9_]{0,39}")      # a field name: such dict keys are shown
# A closed word shown as a value (a state, the status word, a selector, a disabled-by reason).
SHOWN = re.compile(r"[A-Za-z][A-Za-z0-9_ ]{0,39}")
# Home Assistant's VacuumEntityFeature bits behind the card's Start, Pause and Dock (plan §3.6).
BUTTONS = {"start": 8192, "pause": 4, "return_to_base": 16}
# The live camera's values whose change between reads the plan's freshness rule rests on (§3.6 pose).
WATCHED = ("frame_id", "updated_at", "map_id", "saved_map_id", "vacuum_position")
# Dreame's calibration pairs come from these robot points, in mm (dreame/map.py).
CAL_ROBOT = [(0, 0), (1000, 0), (0, 1000)]


class HaError(Exception):
    """Home Assistant could not be read. The text never holds the token."""


def ws_url(url: str) -> str:
    u = url.rstrip("/")
    for http, ws in (("https://", "wss://"), ("http://", "ws://")):
        if u.startswith(http):
            return ws + u[len(http):] + "/api/websocket"
    raise HaError("PADSPAN_HA_URL must start with http:// or https://")


class Ha:
    """Home Assistant's websocket, signed in, for the READS only."""

    def __init__(self, url: str, token: str) -> None:
        if not token:
            raise HaError("the token file is empty")
        self.ws = connect(ws_url(url), max_size=None, open_timeout=15, proxy=None)
        try:
            if json.loads(self.ws.recv(timeout=15)).get("type") != "auth_required":
                raise HaError("that address is not Home Assistant's websocket")
            self.ws.send(json.dumps({"type": "auth", "access_token": token}))
            ok = json.loads(self.ws.recv(timeout=15))
            if ok.get("type") != "auth_ok":
                raise HaError("Home Assistant refused the token")
        except BaseException:
            self.ws.close()
            raise
        self.version = ok.get("ha_version")
        self._id = 0

    def call(self, kind: str):
        if kind not in READS:
            raise HaError(f"{kind} is not one of this tool's reads")
        self._id += 1
        self.ws.send(json.dumps({"id": self._id, "type": kind}))
        while True:
            msg = json.loads(self.ws.recv(timeout=60))
            if msg.get("id") == self._id:
                break
        if not msg.get("success"):
            raise HaError(f"{kind} failed: {(msg.get('error') or {}).get('code')}")
        return msg.get("result")

    def close(self) -> None:
        self.ws.close()


def collect(ha: Ha, reads: int = 3, every: float = 15.0, sleep=time.sleep) -> dict:
    data = {"version": ha.version, "every": every,
            "entities": ha.call("config/entity_registry/list"),
            "devices": ha.call("config/device_registry/list"),
            "services": ha.call("get_services"),
            "reads": []}
    for n in range(reads):
        if n:
            sleep(every)
        data["reads"].append({s["entity_id"]: s for s in ha.call("get_states")})
    return data


def shape(v, keyed: bool = False) -> str:
    """The shape of a JSON value: types and field names, never a value.
    A dict keyed by data (ids, names) shows only how many keys it has."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return f"[{len(v)}x {_merged(v)}]" if v else "[]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        if keyed or not _fields(v):
            kind = "ids" if all(k.isdigit() for k in v) else "keys"
            return f"{{<{len(v)} {kind}>: {_merged(list(v.values()))}}}"
        return "{" + ", ".join(f"{k}: {shape(x)}" for k, x in v.items()) + "}"
    return "?"


def _fields(d: dict) -> bool:
    return all(isinstance(k, str) and WORD.fullmatch(k) for k in d)


def _merged(items: list) -> str:
    """One shape for many items; for records, a key missing from some is marked '?'."""
    if all(isinstance(x, dict) and x and _fields(x) for x in items):
        keys = list(dict.fromkeys(k for d in items for k in d))
        parts = []
        for k in keys:
            alts = " | ".join(dict.fromkeys(shape(d[k]) for d in items if k in d))
            parts.append(f"{k}{'' if all(k in d for d in items) else '?'}: {alts}")
        return "{" + ", ".join(parts) + "}"
    return " | ".join(dict.fromkeys(shape(x) for x in items))


def _word(v) -> str:
    if isinstance(v, str) and SHOWN.fullmatch(v):
        return v
    try:
        float(v)
        return "<number>"
    except (TypeError, ValueError):
        return "<text>" if v is not None else "none"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _point(v, heading: bool = False) -> bool:
    return (isinstance(v, dict) and _num(v.get("x")) and _num(v.get("y"))
            and (not heading or v.get("a") is None or _num(v.get("a"))))


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


class _Report:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.differs = 0

    def add(self, line: str = "") -> None:
        self.lines.append(line)

    def check(self, ok: bool, what: str, got: str | None = None) -> None:
        self.lines.append(f"  {'ok' if ok else 'DIFFERS':7} {what}" + ("" if ok or got is None else f" (got {got})"))
        self.differs += not ok

    def note(self, what: str) -> None:
        self.lines.append(f"  {'note':7} {what}")

    def attrs(self, label: str, st: dict | None) -> None:
        if st is None:
            self.add(f"{label}: no state (disabled, or not loaded)")
            return
        attrs = st.get("attributes") or {}
        self.add(f"{label}: state {_word(st.get('state'))}, {len(attrs)} attributes")
        for k, v in attrs.items():
            self.add(f"  {k if WORD.fullmatch(k) else '<key>'}: {shape(v, keyed=k in KEYED)}")


def report(data: dict) -> tuple[list[str], int]:
    r = _Report()
    v = str(data.get("version") or "")
    r.add(f"Home Assistant {v if re.fullmatch(r'[0-9][0-9a-z.]{0,23}', v) else '?'}")
    vacs = [e for e in data["entities"] if str(e.get("entity_id", "")).startswith("vacuum.")]
    robots = [e for e in vacs if e.get("platform") == PLATFORM]
    others = Counter(_word(e.get("platform")) for e in vacs if e.get("platform") != PLATFORM)
    r.add(f"vacuums: {len(robots)} on {PLATFORM}"
          + ("; other platforms: " + ", ".join(f"{p} {n}" for p, n in sorted(others.items())) if others else ""))
    if not robots:
        r.add(f"RESULT: no vacuum on {PLATFORM} here: is the integration added and the robot paired in its app?")
        return r.lines, 1
    for n, vac in enumerate(robots, 1):
        _robot(r, n, vac, data)
    _services(r, data.get("services") or {})
    r.add("")
    r.add("RESULT: " + ("everything the plan relies on is there" if not r.differs else
                        f"{r.differs} difference(s) from the plan: fix FakeDreame (tests/robot_fakes.py) first"))
    return r.lines, 1 if r.differs else 0


def _robot(r: _Report, n: int, vac: dict, data: dict) -> None:
    uid = str(vac.get("unique_id") or "")
    prefix = uid[:-len("_" + PLATFORM)] if uid.endswith("_" + PLATFORM) else None
    dev_id = vac.get("device_id")
    on_dev = [e for e in data["entities"] if dev_id and e.get("device_id") == dev_id] or [vac]

    def suffix(e: dict) -> str | None:
        u = str(e.get("unique_id") or "")
        return u[len(prefix) + 1:] if prefix and u.startswith(prefix + "_") else None

    dev = next((d for d in data["devices"] if dev_id and d.get("id") == dev_id), {})
    r.add("")
    r.add(f"== robot {n}: vacuum.<name> on {PLATFORM}")
    r.add(f"device: maker {dev.get('manufacturer')!r}, model {dev.get('model')!r}, firmware {dev.get('sw_version')!r}, "
          f"configuration_url {'set' if dev.get('configuration_url') else 'none'}")
    r.add(f"entities on its device: {len(on_dev)} (domain, unique id after the robot's prefix, enabled)")
    for e in sorted(on_dev, key=lambda e: (e["entity_id"].split(".", 1)[0], suffix(e) or "~")):
        dis = f"disabled by {_word(e['disabled_by'])}" if e.get("disabled_by") else "enabled"
        plat = "" if e.get("platform") == PLATFORM else f", platform {_word(e.get('platform'))}"
        r.add(f"  {e['entity_id'].split('.', 1)[0]:14} {suffix(e) or '<not under the prefix>':30} {dis}{plat}")

    by_sfx = {s: e for e in on_dev if (s := suffix(e))}
    live, json_cam = by_sfx.get("map_map"), by_sfx.get("map_map_data")
    saved = [s for s in by_sfx if re.fullmatch(r"map_\d+", s)]
    wifi = [s for s in by_sfx if "wifi_" in s]
    reads = data["reads"]
    first = reads[0]
    vst = first.get(vac["entity_id"])
    lst = first.get(live["entity_id"]) if live else None
    bats = [e for e in on_dev if e["entity_id"].startswith("sensor.")
            and ((first.get(e["entity_id"]) or {}).get("attributes") or {}).get("device_class") == "battery"]
    bst = first.get(bats[0]["entity_id"]) if bats else None

    r.add("")
    r.attrs("vacuum", vst)
    r.attrs("live map camera (map_map)", lst)
    r.attrs(f"battery sensor ({suffix(bats[0]) or '<not under the prefix>'})" if bats else "battery sensor", bst)

    r.add("")
    r.add(f"{len(reads)} reads, {data.get('every', 15.0):g} s apart:")
    cams = [((s.get(live["entity_id"]) or {}).get("attributes") or {}) if live else {} for s in reads]
    for k in WATCHED:
        have = [a for a in cams if k in a]
        if not have:
            r.add(f"  {k}: absent")
            continue
        steps = sum(not _same(a.get(k), b.get(k)) for a, b in zip(cams, cams[1:]))
        r.add(f"  {k}: {'changed ' + str(steps) + ' of ' + str(len(cams) - 1) + ' times' if steps else 'the same in every read'}"
              + ("" if len(have) == len(cams) else f" (present in {len(have)} of {len(cams)})"))
    seen = []
    for s in reads:
        st = s.get(vac["entity_id"]) or {}
        pair = f"{_word((st.get('attributes') or {}).get('status'))} (state {_word(st.get('state'))})"
        if pair not in seen:
            seen.append(pair)
    r.add(f"  vacuum status words: {', '.join(seen)}")

    r.add("")
    r.add("against the plan (its sections 3.3, 3.6 and 9.9):")
    r.check(prefix is not None, f"the vacuum's unique id ends _{PLATFORM}")
    va = (vst or {}).get("attributes") or {}
    r.check(isinstance(va.get("status"), str), "the vacuum has a status attribute, a word", shape(va.get("status")))
    feats = va.get("supported_features")
    for svc, bit in BUTTONS.items():
        r.check(_num(feats) and bool(int(feats) & bit), f"supported_features has the bit for vacuum.{svc} ({bit})")
    r.check(bool(bats), "a battery sensor on its device (device_class battery)")
    if bst is not None:
        r.check(_word(bst.get("state")) == "<number>", "the battery sensor's state is a number", _word(bst.get("state")))
    r.check(live is not None, "a live map camera, unique id ending map_map")
    if live is not None:
        r.check(not live.get("disabled_by"), "the live map camera is enabled", f"disabled by {_word(live.get('disabled_by'))}")
    if json_cam is None:
        r.note("no Map data camera (map_map_data): runs on its own walls would not be offered")
    else:
        r.note("Map data camera (map_map_data): " + (f"disabled by {_word(json_cam['disabled_by'])}, as it comes"
                                                     if json_cam.get("disabled_by") else "enabled"))
    r.note(f"saved map cameras: {len(saved)}; Wi-Fi map cameras (ignored): {len(wifi)}")
    if lst is not None:
        _camera(r, lst.get("attributes") or {}, cams)


def _camera(r: _Report, ca: dict, cams: list[dict]) -> None:
    cal = ca.get("calibration_points")
    cal_ok = (isinstance(cal, list) and len(cal) == 3
              and all(isinstance(p, dict) and _point(p.get("vacuum")) and _point(p.get("map")) for p in cal))
    r.check(cal_ok, "calibration_points: 3 pairs of {vacuum: {x, y}, map: {x, y}}", shape(cal))
    if cal_ok:
        robot = [(p["vacuum"]["x"], p["vacuum"]["y"]) for p in cal]
        r.check(robot == CAL_ROBOT, "its robot points are (0,0), (1000,0) and (0,1000) mm")
        (x0, y0), (x1, y1), (x2, y2) = [(p["map"]["x"], p["map"]["y"]) for p in cal]
        if robot == CAL_ROBOT and math.hypot(x1 - x0, y1 - y0) and math.hypot(x2 - x0, y2 - y0):
            r.note(f"{1000 / math.hypot(x1 - x0, y1 - y0):g} mm per pixel along x, {1000 / math.hypot(x2 - x0, y2 - y0):g} along y; "
                   f"robot x at {math.degrees(math.atan2(y1 - y0, x1 - x0)):g} deg in the picture; "
                   f"robot y points {'up' if y2 < y0 else 'down'} in the picture")
    if "vacuum_position" not in ca and "rooms" not in ca:
        default = cal_ok and all(p["map"]["x"] == 0 and p["map"]["y"] == 0 for p in cal)
        r.note("not located yet: the camera has no vacuum_position and no rooms"
               + (" (only the default calibration)" if default else "")
               + "; the plan's map_not_ready. Read again once it is paired and has mapped the house")
        return
    if "vacuum_position" in ca:
        r.check(_point(ca["vacuum_position"], heading=True), "vacuum_position {x, y, a}: numbers (a may be null)",
                shape(ca["vacuum_position"]))
    else:
        r.note("no vacuum_position: the robot has not located itself on this map")
    if "charger_position" in ca:
        r.check(_point(ca["charger_position"]), "charger_position {x, y}: numbers", shape(ca["charger_position"]))
    else:
        r.note("no charger_position: an import brings no dock, so a run's map check falls back to rooms")
    rooms = ca.get("rooms")
    if rooms is None:
        r.note("no rooms: they come only with a saved map")
    else:
        boxes = isinstance(rooms, dict) and bool(rooms) and all(
            k.isdigit() and isinstance(v, dict) and all(_num(v.get(c)) for c in ("x0", "y0", "x1", "y1"))
            for k, v in rooms.items())
        r.check(boxes, "rooms keyed by segment id, each with numbers x0, y0, x1, y1", shape(rooms, keyed=True))
        if boxes:
            named = sum(bool(v.get("custom_name") or v.get("name")) for v in rooms.values())
            r.note(f"{len(rooms)} rooms, {named} with a name")
    for k in ("map_id", "saved_map_id", "frame_id"):
        if k in ca:
            r.check(isinstance(ca[k], int) and not isinstance(ca[k], bool), f"{k} is an int", shape(ca[k]))
        else:
            r.note(f"no {k}")
    if "updated_at" in ca:
        r.check(isinstance(ca["updated_at"], str), "updated_at is a string (a date)", shape(ca["updated_at"]))
    r.check("frame_id" in ca or "updated_at" in ca, "frame_id or updated_at is there for the plan's sample id")
    moved = any(not _same(a.get("vacuum_position"), b.get("vacuum_position")) for a, b in zip(cams, cams[1:]))
    if moved:
        fresh = all(not (_same(a.get("frame_id"), b.get("frame_id")) and _same(a.get("updated_at"), b.get("updated_at")))
                    for a, b in zip(cams, cams[1:]) if not _same(a.get("vacuum_position"), b.get("vacuum_position")))
        r.check(fresh, "each time the robot's place changed, frame_id or updated_at changed too")


def _services(r: _Report, services: dict) -> None:
    dv = services.get(PLATFORM) or {}
    r.add("")
    r.add(f"{PLATFORM} services: {len(dv)} (fields: * required, then the selector)")
    for name, d in sorted(dv.items()):
        fields = ", ".join(_field_list(d.get("fields") or {}))
        target = ((d.get("target") or {}).get("entity") or {})
        target = target[0] if isinstance(target, list) and target else target
        on = f" [on {_word(target.get('domain'))}]" if isinstance(target, dict) and target.get("domain") else ""
        r.add(f"  {name if WORD.fullmatch(name) else '<name>'}{on}: {fields or 'no fields described'}"
              + (" (gives a response)" if d.get("response") else ""))
    r.add("")
    r.add("services against the plan:")
    goto = (dv.get("vacuum_goto") or {}).get("fields") or {}
    r.check("vacuum_goto" in dv, f"{PLATFORM}.vacuum_goto exists")
    for f in ("x", "y"):
        r.check(bool((goto.get(f) or {}).get("required")), f"vacuum_goto has a required field {f}",
                "not required" if f in goto else "no such field")
    vs = services.get("vacuum") or {}
    for svc in BUTTONS:
        r.check(svc in vs, f"vacuum.{svc} exists")


def _field_list(fields: dict) -> list[str]:
    out = []
    for f, spec in fields.items():
        spec = spec or {}
        if "fields" in spec and "selector" not in spec:      # a collapsible section of fields
            out += _field_list(spec["fields"] or {})
            continue
        sel = next(iter(spec.get("selector") or {}), None)
        out.append(f"{f if WORD.fullmatch(f) else '<field>'}{'*' if spec.get('required') else ''} {_word(sel)}")
    return out


def main(env=None, sleep=time.sleep) -> int:
    env = os.environ if env is None else env
    url = env.get("PADSPAN_HA_URL", "").strip()
    token_file = env.get("PADSPAN_HA_TOKEN_FILE", "").strip()
    if not url or not token_file:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        token = Path(os.path.expanduser(token_file)).read_text(encoding="utf-8").strip()
        ha = Ha(url, token)
        try:
            data = collect(ha, sleep=sleep)
        finally:
            ha.close()
    except (HaError, OSError, TimeoutError, ValueError, WebSocketException) as exc:
        # The token goes out only inside the auth message, so no error here can carry it.
        print(f"could not read Home Assistant: {type(exc).__name__}: {exc}")
        return 1
    lines, code = report(data)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
