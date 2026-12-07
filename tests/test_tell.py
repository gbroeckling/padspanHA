# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Tell a person (tell.py, views/tell.js; 2026-12-06, off by default).

"A more innovative approach to announcements", not whole-house paging: tap
someone on the map and type a message. PadSpan says it only on a speaker in the
room that person is in; not near a speaker that can speak without stopping the
music, it goes to their phone; out, it is held until they are home.

Held here:
- whose thing is whose, on one table for the map's rule and the server's
  (tests/fixtures/person_place_cases.json);
- off by default: with the switch off nothing is read, kept, asked or run;
- every rung of the ladder on a stand-in house: speak, an Assist satellite,
  a room still settling, quiet hours, no text-to-speech entity, a player that
  would stop the music, a speech that fails, no phone, held until home,
  expiry, the caps, one message per user in five seconds, cancel;
- what is kept and where: only what waits, saved at once, deleted when it is
  delivered, cancelled, expired, switched off or reset; over a restart;
- the message's words never in the log, the opt-in report or the diagnostics;
- the settings, the commands, the report's words, the tip, and the panel
  (tests/js/tell.mjs).
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import voluptuous as vol

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import tell as TL
from custom_components.padspan_ha import tips
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha import ws_companion, ws_occupancy
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_WWW = _CC / "www" / "padspan-ha"
_TABLE = Path(__file__).parent / "fixtures" / "person_place_cases.json"
_NODE = shutil.which("node")

# A message's words: nothing but the service call that says or sends them, and the file that holds them while they
# wait, may ever hold these.
SECRET = "the spare key is under the blue pot"
T0 = 1_800_000_000.0
SAM = SimpleNamespace(id="u_sam", name="Sam", is_admin=False)
KIM = SimpleNamespace(id="u_kim", name="Kim", is_admin=False)
ADMIN = SimpleNamespace(id="u_admin", name="Alex", is_admin=True)


# ── whose thing is whose: one table, both sides ─────────────────────────────

class _States:
    def __init__(self, states: dict) -> None:
        self.d = dict(states)

    def async_all(self, domain=None):
        return [s for e, s in self.d.items() if domain is None or e.startswith(domain + ".")]

    def get(self, eid):
        return self.d.get(eid)


def _st(eid: str, state: str, **attrs) -> SimpleNamespace:
    return SimpleNamespace(entity_id=eid, state=state, attributes=attrs)


def _table() -> dict:
    return json.loads(_TABLE.read_text(encoding="utf-8"))


def _key(o) -> str | None:
    return str(o.get("key") or o.get("address") or o.get("entity_id")) if o else None


def _py_answers(case: dict) -> dict:
    hass = SimpleNamespace(states=_States({e: _st(e, s.get("state"), **(s.get("attributes") or {})) for e, s in case["states"].items()}))
    return {eid: _key(o) for eid, o in TL.person_place(hass, case["objects"], case["carries"]).items()}


@pytest.fixture(scope="module")
def js() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "tell.mjs"), str(_WWW), str(_TABLE)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_the_servers_rule_answers_the_table() -> None:
    t = _table()
    assert len(t["cases"]) >= 15
    bad = [(c["why"], _py_answers(c)) for c in t["cases"] if _py_answers(c) != c["theirs"]]
    assert not bad, bad


def test_the_map_gives_the_same_answers(js) -> None:
    t = _table()
    assert js["table"] == [_py_answers(c) for c in t["cases"]] == [c["theirs"] for c in t["cases"]]


@pytest.mark.parametrize("prefix", ["table:", "off:", "card:", "sheet:"])
def test_the_panel_harness_covers_each_part(js, prefix) -> None:
    got = {k: v for k, v in js["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(js['cases'])}"
    bad = [f for f in js["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def test_every_panel_case_passes(js) -> None:
    assert not js["failures"], json.dumps(js["failures"][:6], indent=2, ensure_ascii=False)


def test_occupancys_own_claim_rule_and_positionings_rules_are_untouched() -> None:
    """The new rule stands beside the people count's (which still asks device_is_theirs, as it did), and in tell.py:
    it reads the name a thing is shown under, which positioning's own rules never do (tests/test_device_detail.py)."""
    src = (_CC / "ws_occupancy.py").read_text(encoding="utf-8")
    assert "if device_is_theirs(obj, person[\"trackers\"], person[\"match_names\"]):" in src and "person_place" not in src
    assert "person_place" not in (_CC / "presence_rules.py").read_text(encoding="utf-8")


# ── a stand-in house ────────────────────────────────────────────────────────

class _House:
    """Ann (home, her phone heard in the Kitchen, a Companion App phone) and
    Bob (home, nothing of his tracked). The Kitchen has a Sonos matched in
    Audio, the Den a Google Cast; Home Assistant has one text-to-speech entity."""

    def __init__(self, monkeypatch, *, on: bool = True, pro: bool = True, disk: dict | None = None, **settings) -> None:
        self.disk = {} if disk is None else disk
        self.calls: list[tuple] = []          # (domain, service, data, blocking)
        self.fail: set[tuple[str, str]] = set()
        self.have = {("tts", "speak"), ("notify", "mobile_app_ann_phone")}
        self.words: list[str] = []
        self.platforms = {"media_player.kitchen": "sonos", "media_player.den_cast": "cast"}
        self.areas = {"kitchen": "area_kitchen", "den": "area_den"}
        self.entity_areas: dict[str, str] = {}
        self.phones = {"device_tracker.ann_phone": SimpleNamespace(identifiers={("mobile_app", "x1")}, name="Ann Phone", name_by_user=None)}
        self.obj = {"key": "irk:ann", "kind": "private_ble", "room": "Kitchen", "x_m": 1.0, "y_m": 2.0, "age_s": 3,
                    "linked_entities": ["device_tracker.ann_phone"]}
        self.objects = {"irk:ann": self.obj}
        self.cand = {"irk:ann": {"candidate": "Kitchen"}}
        self.states = _States({
            "person.ann": _st("person.ann", "home", friendly_name="Ann", device_trackers=["device_tracker.ann_phone"]),
            "person.bob": _st("person.bob", "home", friendly_name="Bob"),
            "device_tracker.ann_phone": _st("device_tracker.ann_phone", "home", friendly_name="Ann Phone"),
            "media_player.kitchen": _st("media_player.kitchen", "playing"),
            "media_player.den_cast": _st("media_player.den_cast", "idle"),
            "tts.piper": _st("tts.piper", "unknown"),
        })
        st = SimpleNamespace(data={"tell_enabled": on, "room_audio_matches": {"area_kitchen": ["media_player.kitchen"],
                                                                              "area_den": ["media_player.den_cast"]}, **settings})
        house = self

        class _Services:
            def has_service(self, domain, service):
                return (domain, service) in house.have

            def async_services(self):
                return {"notify": {s: True for d, s in house.have if d == "notify"}}

            async def async_call(self, domain, service, data, blocking=False, context=None, **_kw):
                house.calls.append((domain, service, dict(data), blocking))
                if (domain, service) in house.fail:
                    raise RuntimeError(f"{domain}.{service} could not send: {data.get('message')}")

        self.hass = SimpleNamespace(
            data={DOMAIN: {DATA_SETTINGS: st, "presence_coordinator": SimpleNamespace(data=self.objects, _last_candidate=self.cand)}},
            states=self.states, services=_Services())
        self.settings = st.data
        disk_ = self.disk

        class _Store:
            made = 0

            def __init__(self, _hass, _version, key) -> None:
                type(self).made += 1
                self.key = key

            async def async_load(self):
                return copy.deepcopy(disk_.get(self.key))

            async def async_save(self, data) -> None:
                disk_[self.key] = json.loads(json.dumps(data))       # as it is written: plain JSON

        self.Store = _Store

        async def _written(_hass, key) -> bool:
            return key in disk_

        monkeypatch.setattr(TL, "Store", _Store)
        monkeypatch.setattr(C, "_store_file_written", _written)
        monkeypatch.setattr(TL, "allowed", lambda _h: pro)
        monkeypatch.setattr(TL, "_bump", lambda _h, w: self.words.append(w))
        monkeypatch.setattr(TL, "_platform", lambda _h, eid: self.platforms.get(eid, ""))
        monkeypatch.setattr(TL, "_area_id", lambda _h, room: self.areas.get(str(room).strip().lower()))
        monkeypatch.setattr(TL, "_phone_device", lambda _h, tracker: self.phones.get(tracker))
        monkeypatch.setattr(ws_occupancy, "_entity_area_name", lambda _h, eid: self.entity_areas.get(eid))
        from homeassistant.util import dt as dt_util
        monkeypatch.setattr(dt_util, "now", lambda: datetime(2026, 12, 6, 15, 0))
        self.clock = T0
        monkeypatch.setattr(TL, "time", SimpleNamespace(time=lambda: self.clock))

    # what the panel does
    def send(self, text: str = SECRET, *, user=SAM, person: str = "person.ann"):
        conn = MagicMock()
        conn.user = user
        asyncio.run(TL.ws_tell_send(self.hass, conn, {"id": 1, "person": person, "message": text}))
        if conn.send_error.called:
            return {"error": conn.send_error.call_args.args[1]}
        return conn.send_result.call_args.args[1]

    def status(self, user=SAM):
        conn = MagicMock()
        conn.user = user
        asyncio.run(TL.ws_tell_status(self.hass, conn, {"id": 1}))
        return conn.send_result.call_args.args[1]

    def cancel(self, message_id: str, user=SAM):
        conn = MagicMock()
        conn.user = user
        asyncio.run(TL.ws_tell_cancel(self.hass, conn, {"id": 1, "message_id": message_id}))
        return {"error": conn.send_error.call_args.args[1]} if conn.send_error.called else conn.send_result.call_args.args[1]

    def poll(self, after: float = 5.0) -> None:
        self.clock += after
        asyncio.run(TL.async_poll(self.hass, self.objects, self.cand))

    # what the house does
    def moves(self, shown: str, this_poll: str | None) -> None:
        self.obj["room"] = shown
        self.cand["irk:ann"] = {"candidate": this_poll}

    def ann_is(self, state: str) -> None:
        self.states.d["person.ann"].state = state

    @property
    def spoken(self) -> list[tuple]:
        return [c for c in self.calls if c[:2] in (("tts", "speak"), ("assist_satellite", "announce"))]

    @property
    def phoned(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "notify"]

    @property
    def kept(self) -> str:
        """Everything the house holds outside a service call: the file and what is in memory."""
        st = self.hass.data[DOMAIN].get(TL.DATA_TELL)
        return json.dumps([self.disk, st.queue if st else None, st.last if st else None, self.settings], default=str)


@pytest.fixture
def house(monkeypatch):
    return lambda **kw: _House(monkeypatch, **kw)


# ── off by default ──────────────────────────────────────────────────────────

def test_off_on_every_install_until_turned_on_and_nothing_runs_while_off(house) -> None:
    assert DEFAULT_SETTINGS["tell_enabled"] is False
    assert DEFAULT_SETTINGS["tell_tts_entity"] == "" and DEFAULT_SETTINGS["tell_quiet"] == ""
    for h in (house(on=False), house(on=False, pro=False)):
        for _ in range(3):
            h.poll()
        assert h.send() == {"error": "tell_off"} and h.cancel("tm_1") == {"error": "tell_off"}
        assert h.status() == {"enabled": False, "people": [], "waiting": [], "last": {}}
        assert h.calls == [] and h.words == [] and h.disk == {} and h.Store.made == 0, "nothing asked, counted, read or written"
        assert TL.DATA_TELL not in h.hass.data[DOMAIN], "no store"
    # An install that never saved the key (an existing one) is off the same way.
    h = house()
    del h.settings["tell_enabled"]
    h.poll()
    assert h.send() == {"error": "tell_off"} and h.Store.made == 0


def test_the_poll_calls_in_and_gets_an_immediate_return_while_off() -> None:
    src = (_CC / "presence_coordinator.py").read_text(encoding="utf-8")
    at = src.index("# ── Tell a person (tell.py): returns at once while it is off")
    hook = src[at:src.index("# ── Adjacency co-visibility learning", at)]
    assert "await _tell_poll(self.hass, result, self._last_candidate)" in hook
    assert "type(_tell_err).__name__" in hook and "%s\", _tell_err)" not in hook, "an error there is logged by its type alone"
    poll = (_CC / "tell.py").read_text(encoding="utf-8")
    body = poll[poll.index("async def async_poll("):poll.index("# ── the panel's commands")]
    code = [ln.strip() for ln in body.split('"""')[2].splitlines() if ln.strip()]
    assert code[:2] == ["if not switched_on(hass):", "return"], "the switch is the first thing read, and the last while it is off"


def test_it_is_pro_and_the_switch_alone_does_nothing_without_the_licence(house, monkeypatch) -> None:
    assert TL.LICENCE_TIER == "pro"
    h = house(pro=False)
    assert not TL.enabled(h.hass) and h.send() == {"error": "tell_off"} and h.status()["enabled"] is False
    h.poll()
    assert h.calls == [] and h.disk == {}
    # The real gate: the licence's own ladder (no key: free).
    monkeypatch.undo()
    plain = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"tell_enabled": True})}})
    assert TL.switched_on(plain) and not TL.allowed(plain) and not TL.enabled(plain)
    pro = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"tell_enabled": True, "forensics_license_key": "PSPAN-TEST-KEY"})}})
    assert TL.allowed(pro) and TL.enabled(pro)
    # The panel is told the answer, never the rung: one constant decides both.
    src = (_CC / "ws_common.py").read_text(encoding="utf-8")
    assert 'out["tell_allowed"] = _licence_tier_ok(out["tier"], _tell_tier)' in src and "from .tell import LICENCE_TIER as _tell_tier" in src


def test_a_licence_that_lapses_with_a_message_waiting_takes_its_text_with_it(house, monkeypatch) -> None:
    h = house()
    h.ann_is("not_home")
    assert h.send()["state"] == "held" and SECRET in h.kept
    monkeypatch.setattr(TL, "allowed", lambda _h: False)
    h.ann_is("home")
    h.poll()
    assert SECRET not in h.kept and h.calls == [] and h.disk[TL.STORE_KEY] == {"queue": [], "last": {}}


# ── the ladder: speak ───────────────────────────────────────────────────────

def test_home_and_settled_it_is_said_on_the_rooms_speaker_and_nothing_is_kept(house) -> None:
    h = house()
    assert h.send() == {"state": "spoken", "room": "Kitchen", "until": None}
    assert h.calls == [("tts", "speak", {"entity_id": "tts.piper", "media_player_entity_id": "media_player.kitchen",
                                         "message": f"Sam: {SECRET}", "cache": False}, True)], "by the sender's name, never from the cache, and waited for"
    assert h.words == ["sent", "spoken"] and h.disk == {}, "no file for a message that did not wait"
    assert SECRET not in h.kept
    assert h.status()["last"] == {"person.ann": {"state": "spoken", "at": T0}}
    h.clock += TL.OUTCOME_KEEP_S + 1
    assert h.status()["last"] == {}, "how it ended is forgotten after a day"


def test_the_text_to_speech_entity_chosen_is_the_one_used_and_one_that_is_gone_is_not_replaced(house) -> None:
    h = house(tell_tts_entity="tts.cloud")
    h.states.d["tts.cloud"] = _st("tts.cloud", "unknown")
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["entity_id"] == "tts.cloud"
    h = house(tell_tts_entity="tts.removed")
    assert h.send()["state"] == "phone" and not h.spoken, "never said in a voice nobody chose"
    h = house()
    del h.states.d["tts.piper"]
    assert TL.tts_entity(h.hass) is None and h.send()["state"] == "phone" and not h.spoken


def test_an_assist_satellite_in_the_room_announces_it_instead(house) -> None:
    h = house()
    h.states.d["assist_satellite.kitchen"] = _st("assist_satellite.kitchen", "idle")
    h.states.d["assist_satellite.den"] = _st("assist_satellite.den", "idle")
    h.entity_areas.update({"assist_satellite.kitchen": "Kitchen", "assist_satellite.den": "Den"})
    assert h.send()["state"] == "spoken" and h.spoken[0][:2] == ("tts", "speak"), "an older Home Assistant has no announce: the player"
    h.calls.clear()
    h.clock += 10
    h.have.add(("assist_satellite", "announce"))
    assert h.send()["state"] == "spoken"
    assert h.calls == [("assist_satellite", "announce", {"entity_id": "assist_satellite.kitchen", "message": f"Sam: {SECRET}"}, True)]
    # One that is unavailable is passed over.
    h.calls.clear()
    h.clock += 10
    h.states.d["assist_satellite.kitchen"].state = "unavailable"
    assert h.send()["state"] == "spoken" and h.spoken[0][:2] == ("tts", "speak")


def test_a_player_that_would_stop_the_music_is_not_spoken_on(house, monkeypatch) -> None:
    assert TL.RESTORING == ("sonos", "music_assistant", "squeezebox") and TL.SPEAK_ON_ANY_PLAYER is False
    h = house()
    h.moves("Den", "Den")                                           # the Den's only matched player is a Google Cast
    assert h.send() == {"state": "phone", "room": None, "until": None}
    assert not h.spoken and h.words == ["sent", "skip_no_announce", "phone"]
    for platform in TL.RESTORING:
        h = house()
        h.platforms["media_player.kitchen"] = platform
        assert h.send()["state"] == "spoken", platform
    # The second matched player speaks when the first cannot; one that is unavailable is passed over.
    h = house()
    h.settings["room_audio_matches"]["area_den"] = ["media_player.den_cast", "media_player.den_sonos", "media_player.gone"]
    h.platforms["media_player.den_sonos"] = "sonos"
    h.states.d["media_player.den_sonos"] = _st("media_player.den_sonos", "paused")
    h.moves("Den", "Den")
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.den_sonos"
    h = house()
    h.states.d["media_player.kitchen"].state = "unavailable"
    assert h.send()["state"] == "phone" and "skip_no_announce" not in h.words
    # The owner's open choice, one line: any matched player.
    monkeypatch.setattr(TL, "SPEAK_ON_ANY_PLAYER", True)
    h = house()
    h.moves("Den", "Den")
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.den_cast"


# ── the ladder: a room still settling ───────────────────────────────────────

def test_a_room_not_settled_yet_waits_and_is_said_once_it_is(house) -> None:
    h = house()
    h.moves("Den", "Kitchen")                                       # shown in the Den still, heard in the Kitchen this poll
    r = h.send()
    assert r["state"] == "waiting" and r["until"] == T0 + TL.SETTLE_S and not h.calls
    assert SECRET in json.dumps(h.disk), "what waits is on the disk at once"
    assert h.status()["waiting"] == [{"id": r["message_id"], "to": "person.ann", "at": T0, "until": T0 + 45, "why": "moving"}]
    h.poll()
    assert not h.calls, "still moving"
    h.moves("Kitchen", "Kitchen")
    h.poll()
    assert [c[:2] for c in h.calls] == [("tts", "speak")] and h.spoken[0][2]["message"] == f"Sam: {SECRET}"
    assert SECRET not in h.kept and h.disk[TL.STORE_KEY]["queue"] == [] and h.words == ["sent", "spoken"]
    h.poll()
    assert len(h.calls) == 1, "once"


def test_still_moving_after_45_seconds_it_goes_to_the_phone(house) -> None:
    h = house()
    h.moves("Den", "Kitchen")
    assert h.send()["state"] == "waiting"
    for _ in range(8):                                              # 40 s: heard in the Kitchen, shown in the Den still
        h.poll()
    assert not h.calls
    h.poll()                                                        # 45 s
    assert h.phoned == [("notify", "mobile_app_ann_phone", {"title": "Sam", "message": SECRET}, True)]
    assert not h.spoken and SECRET not in h.kept and h.words == ["sent", "phone"]


def test_one_poll_that_hears_them_nearer_the_next_room_is_not_a_move(house) -> None:
    """A poll's own room wanders between neighbours while the room shown stays: that is waited out, never taken for
    a room with nothing to speak on."""
    h = house()
    h.moves("Kitchen", "Hall")                                      # shown in the Kitchen (a Sonos), heard nearer the Hall this once
    assert h.send()["state"] == "waiting" and not h.calls
    h.moves("Kitchen", "Kitchen")
    h.poll()
    assert [c[:2] for c in h.calls] == [("tts", "speak")] and SECRET not in h.kept
    # Really gone to the Hall: once that is the room shown, the phone.
    h = house()
    h.moves("Kitchen", "Hall")
    h.send()
    h.moves("Hall", "Hall")
    h.poll()
    assert not h.spoken and len(h.phoned) == 1 and h.words == ["sent", "phone"]
    # Between two rooms with nothing to speak on there is nothing to wait for.
    h = house()
    h.moves("Den", "Hall")
    assert h.send()["state"] == "phone" and h.disk == {}
    # A poll in which nothing heard them (no room of its own) waits on the room shown.
    h = house()
    h.moves("Kitchen", None)
    assert h.send()["state"] == "waiting"


# ── the ladder: the phone ───────────────────────────────────────────────────

def test_quiet_hours_send_it_to_the_phone(house, monkeypatch) -> None:
    from homeassistant.util import dt as dt_util
    h = house(tell_quiet="22:00-07:00")
    assert h.send()["state"] == "spoken", "15:00 is outside them"
    h = house(tell_quiet="22:00-07:00")
    monkeypatch.setattr(dt_util, "now", lambda: datetime(2026, 12, 6, 23, 30))
    assert h.send() == {"state": "phone", "room": None, "until": None}
    assert not h.spoken and h.words == ["sent", "skip_quiet", "phone"]
    # A message that waits for a room is not said once the quiet hours begin.
    monkeypatch.setattr(dt_util, "now", lambda: datetime(2026, 12, 6, 21, 59))
    h = house(tell_quiet="22:00-07:00")
    h.moves("Den", "Kitchen")
    assert h.send()["state"] == "waiting"
    monkeypatch.setattr(dt_util, "now", lambda: datetime(2026, 12, 6, 22, 0))
    h.moves("Kitchen", "Kitchen")
    h.poll()
    assert not h.spoken and len(h.phoned) == 1


def test_a_room_known_only_from_a_home_assistant_tracker_or_an_old_reading_goes_to_the_phone(house) -> None:
    h = house()
    h.obj.update(kind="entity", entity_id="device_tracker.ann_phone")   # an entity's room is not PadSpan placing it
    assert h.send()["state"] == "phone" and not h.spoken
    h = house()
    h.obj["age_s"] = TL.ROOM_FRESH_S + 1                                # last heard over a minute ago
    assert h.send()["state"] == "phone" and not h.spoken
    h = house()
    h.obj["age_s"] = TL.ROOM_FRESH_S
    assert h.send()["state"] == "spoken"
    h = house()
    h.objects.clear()                                                   # nothing of hers tracked at all
    assert h.send()["state"] == "phone"
    assert h.status()["people"][0] == {"id": "person.ann", "name": "Ann", "home": True, "room": None, "speak": False, "phone": True}


def test_a_speech_that_fails_goes_to_the_phone_and_its_words_reach_no_log(house, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    h = house()
    h.fail.add(("tts", "speak"))
    assert h.send() == {"state": "phone", "room": None, "until": None}
    assert [c[:2] for c in h.calls] == [("tts", "speak"), ("notify", "mobile_app_ann_phone")]
    assert h.words == ["sent", "failed", "phone"]
    # The phone fails as well: nothing was delivered, said plainly, and nothing is kept to try again.
    h2 = house()
    h2.fail.update({("tts", "speak"), ("notify", "mobile_app_ann_phone")})
    assert h2.send()["state"] == "failed" and h2.words == ["sent", "failed", "failed"] and SECRET not in h2.kept
    assert h2.status()["last"]["person.ann"]["state"] == "failed"
    assert "RuntimeError" in caplog.text and "send_failed" in caplog.text, "a failure is logged by what kind it was"
    assert SECRET not in caplog.text and "blue pot" not in caplog.text, "never by the message"
    assert all(c[3] is True for c in h.calls + h2.calls), "every call is waited for, so its failure is PadSpan's to log"


def test_home_with_neither_a_speaker_nor_a_phone_is_refused_at_once_and_nothing_is_kept(house) -> None:
    h = house()
    assert h.send(person="person.bob") == {"state": "no_route", "room": None, "until": None}
    assert h.calls == [] and h.disk == {} and h.words == ["sent", "no_route"] and SECRET not in h.kept
    # A phone Home Assistant no longer has a notify service for is no phone.
    h = house()
    h.have.discard(("notify", "mobile_app_ann_phone"))
    h.moves("Den", "Den")
    assert h.send()["state"] == "no_route"


def test_the_phone_is_the_companion_apps_behind_one_of_their_trackers(house, monkeypatch) -> None:
    h = house()
    ann = h.states.get("person.ann")
    assert TL.phone_of(h.hass, ann) == "notify.mobile_app_ann_phone"
    assert TL.phone_of(h.hass, h.states.get("person.bob")) is None
    seen = []
    monkeypatch.setattr(ws_companion, "mobile_app_notify_service", lambda _h, dev: seen.append(dev) or "mobile_app_pixel")
    assert TL.phone_of(h.hass, ann) == "notify.mobile_app_pixel" and seen == [h.phones["device_tracker.ann_phone"]], \
        "the one lookup Track a phone uses"
    src = (_CC / "tell.py").read_text(encoding="utf-8")
    assert "await async_send_follow_notify(hass, target, \"\", title, text, blocking=True)" in src, "sent by the alerts' own sender"


def test_the_alerts_sender_waits_only_when_asked_to() -> None:
    """blocking is Tell a person's: an alert is sent exactly as it was."""
    from custom_components.padspan_ha.presence_coordinator import async_send_follow_notify
    calls = []

    async def _call(*a, **kw):
        calls.append(kw)
    hass = SimpleNamespace(services=SimpleNamespace(async_services=lambda: {"notify": {"mobile_app_p": True}}, async_call=_call,
                                                    has_service=lambda *_a: False),
                           states=SimpleNamespace(async_all=lambda _d: []))
    asyncio.run(async_send_follow_notify(hass, "notify.mobile_app_p", "", "t", "m"))
    asyncio.run(async_send_follow_notify(hass, "notify.mobile_app_p", "", "t", "m", blocking=True))
    assert calls == [{"context": None}, {"context": None, "blocking": True}]


# ── the ladder: held until home ─────────────────────────────────────────────

def test_out_it_is_held_and_said_once_they_are_home_and_their_room_has_settled(house) -> None:
    h = house()
    h.ann_is("not_home")
    r = h.send()
    assert r["state"] == "held" and r["until"] == T0 + TL.HOLD_S == T0 + 12 * 3600 and not h.calls
    assert h.disk[TL.STORE_KEY]["queue"] == [{"id": r["message_id"], "to": "person.ann", "from": "Sam", "from_id": "u_sam",
                                              "text": SECRET, "at": T0, "until": T0 + 12 * 3600, "why": "out"}]
    assert h.words == ["sent", "held"]
    for _ in range(100):
        h.poll(60)
    assert not h.calls
    # Home: heard in the Hall first, then the Kitchen, where the room shown catches up.
    h.ann_is("home")
    h.moves("Hall", "Hall")
    h.poll()
    assert not h.calls and h.disk[TL.STORE_KEY]["queue"][0]["why"] == "arrived"
    h.moves("Hall", "Kitchen")
    h.poll()
    assert not h.calls
    h.moves("Kitchen", "Kitchen")
    h.poll()
    assert [c[:2] for c in h.calls] == [("tts", "speak")] and SECRET not in h.kept
    assert h.words == ["sent", "held", "spoken"]
    assert h.status()["last"]["person.ann"]["state"] == "spoken" and h.status()["waiting"] == []


def test_home_again_with_no_speaking_room_within_90_seconds_it_goes_to_the_phone(house) -> None:
    h = house()
    h.ann_is("not_home")
    h.send()
    h.ann_is("home")
    h.moves("Hall", "Hall")
    h.poll()                                                        # arrived: 90 s from here
    for _ in range(17):                                             # 85 s
        h.poll()
    assert not h.calls
    h.poll()
    assert [c[:2] for c in h.calls] == [("notify", "mobile_app_ann_phone")] and SECRET not in h.kept


def test_a_held_message_expires_after_12_hours_and_its_text_is_deleted(house) -> None:
    h = house()
    h.ann_is("not_home")
    h.send()
    h.poll(TL.HOLD_S - 10)
    assert SECRET in h.kept
    h.poll(10)
    assert SECRET not in h.kept and h.calls == [] and h.words == ["sent", "held", "expired"]
    assert h.status()["last"] == {"person.ann": {"state": "expired", "at": T0 + TL.HOLD_S}}
    # How it ended is kept a day, then that goes too.
    h.ann_is("not_home")
    h.clock += 10
    h.send("another")
    h.poll(TL.OUTCOME_KEEP_S)
    assert h.disk[TL.STORE_KEY] == {"queue": [], "last": {"u_sam|person.ann": {"state": "expired", "at": h.clock}}}


def test_out_again_before_it_was_delivered_it_is_held_as_it_was(house) -> None:
    h = house()
    h.ann_is("not_home")
    h.send()
    h.ann_is("home")
    h.moves("Hall", "Hall")
    h.poll()
    h.ann_is("not_home")                                            # in and straight out again
    h.poll()
    m = h.disk[TL.STORE_KEY]["queue"][0]
    assert m["why"] == "out" and m["until"] == T0 + TL.HOLD_S and not h.calls
    h.poll(TL.HOLD_S)
    assert h.words[-1] == "expired", "its 12 hours run from when it was sent"


def test_a_person_home_assistant_no_longer_has_takes_their_message_with_them(house) -> None:
    h = house()
    h.ann_is("not_home")
    h.send()
    del h.states.d["person.ann"]
    h.poll()
    assert SECRET not in h.kept and h.words[-1] == "expired"


# ── caps, the rate, cancel ──────────────────────────────────────────────────

def test_at_most_5_wait_for_one_person_and_20_in_all(house) -> None:
    h = house()
    h.ann_is("not_home")
    for i in range(TL.PER_PERSON_MAX):
        h.clock += TL.RATE_S
        assert h.send(f"note {i}")["state"] == "held"
    h.clock += TL.RATE_S
    assert h.send("one too many") == {"error": "too_many"}
    assert len(h.disk[TL.STORE_KEY]["queue"]) == 5 and "one too many" not in h.kept
    # Twenty in all, whoever they are for.
    for n in range(1, 4):
        h.states.d[f"person.p{n}"] = _st(f"person.p{n}", "not_home", friendly_name=f"P{n}")
        for i in range(TL.PER_PERSON_MAX):
            h.clock += TL.RATE_S
            assert h.send(f"note {n}.{i}", person=f"person.p{n}")["state"] == "held"
    h.states.d["person.p4"] = _st("person.p4", "not_home", friendly_name="P4")
    h.clock += TL.RATE_S
    assert len(h.disk[TL.STORE_KEY]["queue"]) == TL.QUEUE_MAX == 20 and h.send("21", person="person.p4") == {"error": "too_many"}
    # A message that needs no waiting is still delivered.
    h.states.d["person.p4"].state = "home"
    h.states.d["person.p4"].attributes["device_trackers"] = ["device_tracker.ann_phone"]
    h.clock += TL.RATE_S
    assert h.send("now", person="person.p4")["state"] == "phone"


def test_one_message_per_user_in_five_seconds(house) -> None:
    h = house()
    assert h.send()["state"] == "spoken"
    h.clock += TL.RATE_S - 0.1
    assert h.send() == {"error": "too_fast"} and len(h.calls) == 1
    assert h.send(user=KIM)["state"] == "spoken", "each user their own five seconds"
    h.clock += 0.1
    assert h.send()["state"] == "spoken"
    # A message refused for what it is does not start the wait.
    h.clock += TL.RATE_S
    assert h.send(person="person.nobody") == {"error": "invalid_format"} and h.send("   ") == {"error": "invalid_format"}
    assert h.send(person="light.kitchen") == {"error": "invalid_format"}
    assert h.send()["state"] == "spoken"


def test_a_message_is_1_to_300_characters_with_no_nul() -> None:
    schema = {str(getattr(k, "schema", k)): v for k, v in TL.ws_tell_send.ws_schema.items()}
    message, person = vol.Schema(schema["message"]), vol.Schema(schema["person"])
    assert message("x" * 300) and TL.MESSAGE_MAX == 300
    for bad in ("", "x" * 301, "a\x00b", 5, None, ["x"]):
        with pytest.raises(vol.Invalid):
            message(bad)
    with pytest.raises(vol.Invalid):
        person("p" * 201)
    from custom_components.padspan_ha import screens
    assert TL.MESSAGE_MAX is screens.MESSAGE_MAX, "the open screens' own limit"


def test_its_sender_or_an_administrator_cancels_and_the_text_goes(house) -> None:
    h = house()
    h.ann_is("not_home")
    mid = h.send()["message_id"]
    assert h.status(KIM)["waiting"] == [] and h.status(KIM)["last"] == {}, "another user sees nothing of it"
    assert h.cancel(mid, KIM) == {"error": "unauthorized"} and SECRET in h.kept
    assert h.cancel("tm_nope") == {"error": "not_found"}
    assert h.cancel(mid) == {"cancelled": True}
    assert SECRET not in h.kept and h.disk[TL.STORE_KEY]["queue"] == [] and h.words == ["sent", "held", "cancelled"]
    assert h.cancel(mid) == {"error": "not_found"}
    h.ann_is("home")
    h.poll()
    assert h.calls == [], "a cancelled message is never delivered"
    # An administrator cancels anyone's.
    h.ann_is("not_home")
    h.clock += TL.RATE_S
    mid = h.send()["message_id"]
    assert h.cancel(mid, ADMIN) == {"cancelled": True} and SECRET not in h.kept


def test_anyone_signed_in_may_send_under_their_own_name_unless_the_one_line_says_administrators(house, monkeypatch) -> None:
    assert TL.SEND_NEEDS_ADMIN is False
    h = house()
    wall = SimpleNamespace(id="u_wall", name="Kitchen wall", is_admin=False)
    assert h.send(user=wall)["state"] == "spoken" and h.spoken[0][2]["message"] == f"Kitchen wall: {SECRET}"
    monkeypatch.setattr(TL, "SEND_NEEDS_ADMIN", True)
    h = house()
    assert h.send(user=wall) == {"error": "unauthorized"} and not h.calls
    assert h.send(user=ADMIN)["state"] == "spoken"


# ── what is kept, and where ─────────────────────────────────────────────────

def test_a_held_message_is_delivered_after_a_restart(house, monkeypatch) -> None:
    h = house()
    h.ann_is("not_home")
    h.send()
    disk = h.disk
    assert list(disk) == [TL.STORE_KEY]
    # Home Assistant restarts: nothing in memory, the same disk.
    h2 = _House(monkeypatch, disk=disk)
    h2.clock = T0 + 3600
    h2.poll()
    assert h2.spoken and h2.spoken[0][2]["message"] == f"Sam: {SECRET}", "home when it came back up: said (the room is settled)"
    assert disk[TL.STORE_KEY]["queue"] == [] and SECRET not in h2.kept
    # A file that is not what this version keeps there starts empty, and a message in it with no person is dropped.
    h3 = _House(monkeypatch, disk={TL.STORE_KEY: {"queue": [{"id": "tm_x"}, "junk", {"id": "tm_y", "to": "person.ann", "text": "t", "at": T0}],
                                                    "last": {"a|b": "junk"}}})
    st = asyncio.run(TL.async_get_store(h3.hass))
    assert [m["id"] for m in st.queue] == ["tm_y"] and st.last == {}


def test_switching_it_off_deletes_what_waits(house) -> None:
    h = house()
    h.ann_is("not_home")
    h.send()
    assert asyncio.run(TL.async_clear(h.hass)) is True
    assert SECRET not in h.kept and h.disk[TL.STORE_KEY] == {"queue": [], "last": {}}
    # A house that never held one gets no file from switching it off.
    h = house()
    assert asyncio.run(TL.async_clear(h.hass)) is False and h.disk == {}
    # The settings command does it as the switch goes off, and a factory reset through the same function.
    src = (_CC / "ws_settings.py").read_text(encoding="utf-8")
    assert 'if payload.get("tell_enabled") is False:\n            from .tell import async_clear as _tell_clear' in src.replace("\r\n", "\n")
    reset = (_CC / "ws_factory_reset.py").read_text(encoding="utf-8")
    assert "from .tell import async_clear as _tell_clear" in reset and "if await _tell_clear(hass):" in reset
    rows = [json.loads(ln) for ln in (_ROOT / "tests" / "golden" / "settings" / "settings_set.jsonl").read_text(encoding="utf-8").splitlines()
            if '"key":"tell_enabled"' in ln]
    off = [r for r in rows if r.get("sent") == {"tell_enabled": False} and r.get("error") is None and r["schema"] == "accepted"]
    on = [r for r in rows if r.get("sent") == {"tell_enabled": True} and r.get("error") is None]
    assert off and all("Tell a person: what waited deleted" in r["effects"] for r in off)
    assert on and all("Tell a person: what waited deleted" not in r["effects"] for r in on)


def test_it_is_in_no_backup_of_padspans_no_setting_and_no_diagnostics(house) -> None:
    assert TL.STORE_KEY == "padspan_ha.tell"
    assert TL.STORE_KEY not in C._ALL_STORE_KEYS and TL.STORE_KEY not in C._DATA_KEY_MAP
    for name in ("ws_backup.py", "ws_common.py", "diagnostics.py", "ws_diagnostics.py", "telemetry.py", "addon_report.py"):
        src = (_CC / name).read_text(encoding="utf-8")
        assert "padspan_ha.tell" not in src and "_tell_store" not in src and "DATA_TELL" not in src, name
    assert not [k for k in DEFAULT_SETTINGS if k.startswith("tell_") and k not in ("tell_enabled", "tell_tts_entity", "tell_quiet")]
    # Home Assistant's "Download diagnostics", with a message waiting.
    from custom_components.padspan_ha import diagnostics as D
    h = house()
    h.ann_is("not_home")
    h.send()
    h.hass.data[DOMAIN]["coordinator"] = None
    entry = SimpleNamespace(entry_id="e1", title="PadSpan", data={}, options={})
    assert SECRET not in json.dumps(asyncio.run(D.async_get_config_entry_diagnostics(h.hass, entry)), default=str)


# ── the opt-in report: counts only ──────────────────────────────────────────

def test_the_report_gets_words_and_counts_and_never_a_word_of_a_message(house, monkeypatch) -> None:
    assert T.TELL_WORDS == ("sent", "spoken", "phone", "held", "expired", "cancelled", "no_route", "failed",
                            "skip_no_announce", "skip_quiet")
    assert all(T.event_allowed(f"tell:{w}") for w in T.TELL_WORDS)
    for never in (SECRET, "Kitchen", "Ann", "person.ann"):
        assert not T.event_allowed(f"tell:{never}")
    assert T._FEATURE_ON_ONLY["tell_enabled"] == "tell"
    # Every word the module counts is one of them: the literal ones, and how a delivery ended.
    src = (_CC / "tell.py").read_text(encoding="utf-8")
    assert set(re.findall(r'_bump\(hass, "([a-z_]+)"\)', src)) | {"spoken", "phone", "no_route"} == set(T.TELL_WORDS)
    assert set(re.findall(r"_bump\(hass, ([a-z_.]+)\)", src)) == {"state"}
    # A real report from a house that used it, with a message still waiting.
    from tests.test_telemetry import _hass
    th = _hass()
    th.data[DOMAIN][DATA_SETTINGS].data.update(tell_enabled=True, tell_quiet="22:00-07:00", tell_tts_entity="tts.piper")
    st = TL.TellStore.__new__(TL.TellStore)
    st.queue = [{"id": "tm_1", "to": "person.ann", "from": "Sam", "from_id": "u_sam", "text": SECRET, "at": T0, "until": T0 + 60, "why": "out"}]
    st.last, st.loaded = {"u_sam|person.ann": {"state": "spoken", "at": T0}}, True
    th.data[DOMAIN][TL.DATA_TELL] = st
    monkeypatch.undo()                                             # the real counter
    for w in ("sent", "sent", "held", "spoken"):
        assert T.bump(th, f"tell:{w}")
    payload = T.build_payload(th)
    T.assert_shareable(payload)
    text = json.dumps(payload)
    assert payload["features"]["tell"] is True
    assert {k: v for k, v in payload["usage"].items() if k.startswith("tell:")} == {"tell:sent": 2, "tell:held": 1, "tell:spoken": 1}
    for never in (SECRET, "blue pot", "tm_1", "u_sam", "person.ann", "tts.piper", "22:00"):
        assert never not in text, never
    # Off, the report says nothing of it.
    th.data[DOMAIN][DATA_SETTINGS].data["tell_enabled"] = False
    assert "tell" not in T.build_payload(th)["features"]


# ── the settings, the commands, the tip ─────────────────────────────────────

def test_the_three_settings_are_an_administrators() -> None:
    keys = {str(getattr(k, "schema", k)) for k in WS.ws_settings_set.ws_schema}
    assert {"tell_enabled", "tell_tts_entity", "tell_quiet"} <= keys
    assert not {"tell_enabled", "tell_tts_entity", "tell_quiet"} & set(WS._EVERYONE_KEYS)
    rows = [json.loads(ln) for ln in (_ROOT / "tests" / "golden" / "settings" / "settings_set.jsonl").read_text(encoding="utf-8").splitlines()
            if '"key":"tell_' in ln]
    by = {(r["key"], r["case"], r["as"], bool(r.get("from", {}).get("enhanced_security"))): r for r in rows}
    for key, case in (("tell_enabled", "on"), ("tell_tts_entity", "as meant"), ("tell_quiet", "as meant")):
        assert by[(key, case, "admin", False)]["error"] is None and by[(key, case, "admin", False)]["written"]
        assert by[(key, case, "user", False)]["error"] == ["unauthorized", "Only an administrator can change Tell a person"]
        assert by[(key, case, "user", False)]["written"] == []
        assert by[(key, case, "user", True)]["error"][0] == "admin_only"
    assert by[("tell_tts_entity", "not a text-to-speech entity", "admin", False)]["error"] == ["invalid_format", "That is not a text-to-speech entity"]
    assert by[("tell_quiet", "not a time span", "admin", False)]["error"] == ["invalid_format", "Quiet hours are HH:MM-HH:MM."]
    assert by[("tell_quiet", "none", "admin", False)]["after"] == "" and by[("tell_tts_entity", "none: the first one", "admin", False)]["after"] == ""


def test_the_commands_are_registered_and_on_their_side_of_enhanced_security() -> None:
    from tests.test_enhanced_security import EVERYDAY, READ, _commands
    cmds = _commands()
    assert {c: cmds[c] for c in ("tell_send", "tell_status", "tell_cancel")} == {
        "tell_send": ("tell", False, False), "tell_status": ("tell", False, False), "tell_cancel": ("tell", False, False)}
    assert "tell_status" in READ and {"tell_send", "tell_cancel"} <= EVERYDAY
    assert TL.WS_COMMANDS == (TL.ws_tell_send, TL.ws_tell_status, TL.ws_tell_cancel)
    src = (_CC / "websocket.py").read_text(encoding="utf-8")
    assert "from .tell import WS_COMMANDS as _tell_commands" in src
    # The websocket's own "id" is the command's: a message is named by message_id.
    assert "message_id" in {str(getattr(k, "schema", k)) for k in TL.ws_tell_cancel.ws_schema}


def test_the_status_says_where_a_message_for_each_person_would_go(house) -> None:
    h = house()
    h.states.d["person.cy"] = _st("person.cy", "not_home", friendly_name="Cy")
    s = h.status()
    assert s["enabled"] is True and s["people"] == [
        {"id": "person.ann", "name": "Ann", "home": True, "room": "Kitchen", "speak": True, "phone": True},
        {"id": "person.bob", "name": "Bob", "home": True, "room": None, "speak": False, "phone": False},
        {"id": "person.cy", "name": "Cy", "home": False, "room": None, "speak": False, "phone": False}]
    assert h.calls == [] and h.disk == {}, "asking says nothing and writes nothing"
    h.moves("Den", "Den")
    assert h.status()["people"][0]["speak"] is False


def test_the_tip_is_for_a_house_with_people_on_the_map_and_somewhere_for_a_message_to_go() -> None:
    assert "tell" in tips.IDS
    js_src = (_WWW / "views" / "tips.js").read_text(encoding="utf-8")
    listed = re.search(r"export const TELL_SPEAKERS = Object\.freeze\(\[([^\]]*)\]\);", js_src)
    assert listed and tuple(re.findall(r'"([a-z_]+)"', listed.group(1))) == TL.RESTORING, "the tip's speakers are the ones spoken on"
    tip = js_src[js_src.index('{ id: "tell", need: "pro"'):js_src.index('{ id: "atlas_overview"')]
    assert 'used: { settings: ["tell_enabled"] }' in tip and 'part: "tell", reveal: "phones"' in tip and "admin: true" in tip
    settings = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    assert '"data-focus-part":"tell"' in settings, "Show me lands on its card"


# ── the panel: off is what it was ───────────────────────────────────────────

def test_the_panel_fetches_tell_js_only_from_the_atlas_page_and_only_while_it_is_on() -> None:
    users = [p.relative_to(_WWW).as_posix() for p in _WWW.rglob("*.js")
             if "vendor" not in p.parts and re.search(r"import\(`[^`]*tell\.js", p.read_text(encoding="utf-8"))]
    assert users == ["lights_panel.js"], users
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "if(this.state._tellOn !== true) return null;" in lp
    assert "if (s.tell_enabled !== undefined) this.state._tellOn = s.tell_enabled === true && s.tell_allowed === true;" in lp
    assert lp.count("import(`./views/tell.js${STAMP}`)") == 1 and "const load = ()=>import(`./views/tell.js${STAMP}`);" in lp
    # The cards take the host's word for it: none handed in, nothing drawn or asked.
    flat = (_WWW / "views" / "atlas_aboard.js").read_text(encoding="utf-8")
    assert "if (P && d.tell) it.card = {" in flat
    three_d = (_WWW / "views" / "live_aboard_panel.js").read_text(encoding="utf-8")
    assert "tell = host().tell || null;" in three_d and "...(tell ? { opened: (el) => tell.card(key, el) } : {})" in three_d
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    assert "tell: host.house3d.tell || null," in lm and "tell: h3.tell || null," in lm


def test_the_settings_card_is_with_the_phones_and_asks_the_backend_whether_the_licence_has_it() -> None:
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    card = src[src.index("// ── Tell a person (tell.py, 2026-12-06)"):src.index("// ── Fabric source")]
    assert 'put("phones", el("div",{class:"card","data-focus-part":"tell"' in card
    assert "tMay = settings.tell_allowed === true" in card and "tToggle.disabled = !tMay;" in card
    assert "tierAtLeast" not in card, "the rung is the backend's to name (tell.LICENCE_TIER)"
    for words in ("Tell a person", "Send a message to someone, where they are", "Speak with", "Quiet hours (the phone instead)"):
        assert f't("{words}")' in card, words
    assert "save({ tell_tts_entity: tVoice.value })" in card and "save({ tell_quiet:" in card
