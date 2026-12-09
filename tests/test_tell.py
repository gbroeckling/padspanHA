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
  (tests/fixtures/person_place_cases.json), and with it whether someone Home
  Assistant calls "unknown" is home: asked of the same thing as their room;
- off by default: with the switch off nothing is read, kept, asked or run;
  the same on a Home Assistant before 2024.10;
- every rung of the ladder on a stand-in house: speak, an Assist satellite,
  a room still settling, quiet hours, no text-to-speech entity, a player that
  would stop the music or cannot announce, a speech that fails, no phone,
  held until home, expiry, the caps, one message per user in five seconds,
  six to one person in a minute, cancel;
- delivering is never the poll's wait: a speaker that is slow or never
  answers, cancel and switching off while one is being said, one at a time
  for a person;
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


def _py_home(case: dict) -> dict | None:
    if "home" not in case:
        return None
    hass = SimpleNamespace(states=_States({e: _st(e, s.get("state"), **(s.get("attributes") or {})) for e, s in case["states"].items()}),
                           data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"atlas_3d_carries": case["carries"]})}})
    return {eid: w["home"] for eid, w in TL.places(hass, case["objects"], {}).items()}


def test_someone_unknown_is_home_by_the_thing_that_is_theirs_on_the_map_and_the_server_alike(js) -> None:
    """Home Assistant's "unknown" is home only while PadSpan places one of the person's own things in the house: that
    is asked of the very thing the table calls theirs, on both sides, so home and the room never come from two."""
    t = _table()
    told = [c.get("home") for c in t["cases"]]
    assert sum(h is not None for h in told) >= 3 and {v for h in told if h for v in h.values()} == {True, False}
    assert all(s["state"] == "unknown" for c in t["cases"] if "home" in c for e, s in c["states"].items() if e.startswith("person."))
    assert [_py_home(c) for c in t["cases"]] == told
    assert js["home"] == told


@pytest.mark.parametrize("prefix", ["table:", "off:", "card:", "sheet:", "announce:"])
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
    # It asks presence_rules' own helpers, and keeps no test of its own for a name or a link.
    tell = (_CC / "tell.py").read_text(encoding="utf-8")
    rule = tell[tell.index("def person_place("):tell.index("# ── where a message would go")]
    assert "person_identity(hass, st)[0]" in rule and "device_is_theirs(shown, trackers, names)" in rule
    assert "person_is_home(st, rooms=ctx[\"rooms\"], zones=ctx[\"zones\"], placed=any(o is obj for o in ctx[\"placed\"]))" in tell
    assert "person_home(" not in tell


# ── a stand-in house ────────────────────────────────────────────────────────

class _House:
    """Ann (home, her phone heard in the Kitchen, a Companion App phone) and
    Bob (home, nothing of his tracked). The Kitchen has a Sonos matched in
    Audio, the Den a Google Cast; Home Assistant (2024.10) has one
    text-to-speech entity."""

    def __init__(self, monkeypatch, *, on: bool = True, pro: bool = True, disk: dict | None = None,
                 ha: tuple[int, int] | None = (2024, 10), **settings) -> None:
        self.disk = {} if disk is None else disk
        self.calls: list[tuple] = []          # (domain, service, data, blocking)
        self.fail: set[tuple[str, str]] = set()
        self.gates: dict[tuple[str, str], asyncio.Semaphore] = {}   # a service that answers only when let (release())
        self.tasks: list[asyncio.Task] = []   # what hass.async_create_background_task started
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
            "media_player.kitchen": _st("media_player.kitchen", "playing", supported_features=TL.ANNOUNCE | 4),
            "media_player.den_cast": _st("media_player.den_cast", "playing"),   # a Cast playing: speech would stop it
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
                if (domain, service) in house.gates:
                    await house.gates[(domain, service)].acquire()

        def _task(coro, *_a, **_kw):
            self.tasks.append(asyncio.get_running_loop().create_task(coro))
            return self.tasks[-1]

        self.hass = SimpleNamespace(
            data={DOMAIN: {DATA_SETTINGS: st, "presence_coordinator": SimpleNamespace(data=self.objects, _last_candidate=self.cand)}},
            states=self.states, services=_Services(), async_create_background_task=_task)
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
        monkeypatch.setattr(TL, "_ha_version", lambda: ha)
        monkeypatch.setattr(TL, "_bump", lambda _h, w: self.words.append(w))
        monkeypatch.setattr(TL, "_platform", lambda _h, eid: self.platforms.get(eid, ""))
        monkeypatch.setattr(TL, "_area_id", lambda _h, room: self.areas.get(str(room).strip().lower()))
        self.area_names = ["Kitchen", "Den"]
        monkeypatch.setattr(TL, "_area_names", lambda _h: list(self.area_names))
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
        """One presence poll, and then what it started is let finish (the poll itself waits for none of it)."""
        self.clock += after

        async def _go() -> None:
            await TL.async_poll(self.hass, self.objects, self.cand)
            await self.finish()
        asyncio.run(_go())

    # for a scenario on one event loop, with a delivery still running between its polls and commands
    async def apoll(self, after: float = 5.0) -> None:
        """The poll alone, which must return although a speaker or a phone has not answered; then a moment for what
        it started to reach its call."""
        self.clock += after
        await asyncio.wait_for(TL.async_poll(self.hass, self.objects, self.cand), 1)
        await self.moment()

    async def acmd(self, handler, user=SAM, **msg):
        conn = MagicMock()
        conn.user = user
        await asyncio.wait_for(handler(self.hass, conn, {"id": 1, **msg}), 1)
        return {"error": conn.send_error.call_args.args[1]} if conn.send_error.called else conn.send_result.call_args.args[1]

    @staticmethod
    async def moment() -> None:
        for _ in range(20):
            await asyncio.sleep(0)

    async def finish(self) -> None:
        while self.tasks:
            await self.tasks.pop(0)

    @property
    def store(self):
        return self.hass.data[DOMAIN][TL.DATA_TELL]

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
        assert h.status() == {"enabled": False, "people": [], "rooms": [], "waiting": [], "last": {}}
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
    assert h.cancel("tm_1") == {"error": "tell_off"} and h.Store.made == 0, "cancel asks the licence too, before anything is read"
    h.poll()
    assert h.calls == [] and h.disk == {}
    # The real gate: the licence's own ladder (no key: free).
    monkeypatch.undo()
    plain = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"tell_enabled": True})}})
    assert TL.switched_on(plain) and not TL.allowed(plain) and not TL.enabled(plain)
    pro = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"tell_enabled": True, "forensics_license_key": "PSPAN-TEST-KEY"})}})
    monkeypatch.setattr(TL, "_ha_version", lambda: (2024, 10))     # the stubbed suite has no Home Assistant to read a version from
    assert TL.allowed(pro) and TL.enabled(pro)
    # The panel is told the answer, never the rung: one constant decides both.
    src = (_CC / "ws_common.py").read_text(encoding="utf-8")
    assert 'out["tell_allowed"] = _licence_tier_ok(out["tier"], _tell_tier)' in src and "from .tell import LICENCE_TIER as _tell_tier" in src


@pytest.mark.parametrize("version, has_it", [((2024, 9), False), ((2024, 10), True), ((2025, 1), True), (None, False)])
def test_it_needs_home_assistant_2024_10(house, version, has_it) -> None:
    """Before 2024.10 notify renders a message as a template, so anyone's words would be run as one: there Tell a
    person is not to be had, whatever the switch and the licence say. A version that cannot be read is not new enough."""
    assert TL.MIN_HA == (2024, 10)
    held = {"id": "tm_old", "to": "person.ann", "from": "Sam", "from_id": "u_sam", "text": SECRET, "at": T0, "until": T0 + 60, "why": "moving"}
    h = house(ha=version, disk={TL.STORE_KEY: {"queue": [held], "last": {}}}, forensics_license_key="PSPAN-TEST-KEY")
    assert TL.ha_ok() is has_it and TL.enabled(h.hass) is has_it
    payload = C._get_settings(h.hass)
    assert payload["tell_allowed"] is has_it and payload.get("tell_ha_old") is (None if has_it else True)
    if has_it:
        h.poll()
        assert h.spoken and h.send()["state"] == "spoken" and h.status()["enabled"] is True
        return
    for _ in range(3):
        h.poll()
    # Refused for the version, not "off": the switch is on, and its card says what is needed.
    old = {"error": TL.OLD_HA_CODE}
    assert h.send() == old and h.cancel("tm_old") == old and _room(h) == old
    assert not TL.OLD_HA_CODE.endswith("_off"), "tests_ha/test_commands.py reads a code ending in _off as a switch left off"
    assert h.status() == {"enabled": False, "people": [], "rooms": [], "waiting": [], "last": {}}
    assert h.calls == [] and h.words == [] and h.Store.made == 0, "nothing said, counted or read"
    assert h.disk == {TL.STORE_KEY: {"queue": [held], "last": {}}}, "nor written"
    assert TL.DATA_TELL not in h.hass.data[DOMAIN], "no store"


def test_the_poll_and_the_card_ask_for_the_version_too() -> None:
    src = (_CC / "tell.py").read_text(encoding="utf-8")
    body = src[src.index("async def async_poll("):src.index("# ── the panel's commands")]
    code = [ln.strip() for ln in body.split('"""')[2].splitlines() if ln.strip()]
    assert code[2:5] == ["if not ha_ok():", "return", "store = await async_get_store(hass)"], "before anything is read"
    assert "from .ws_house3d_photo import _ha_version as read" in src, "the version is read as the photo reads read it"
    common = (_CC / "ws_common.py").read_text(encoding="utf-8")
    assert 'if not _tell_ha_ok():' in common and 'out["tell_allowed"], out["tell_ha_old"] = False, True' in common
    card = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    assert 'settings.tell_ha_old === true ? t("Needs Home Assistant 2024.10 or later.") : t("PadSpan Pro (Settings ' in card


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
    assert h.status(KIM)["last"] == {} and h.status(ADMIN)["last"] == {}, "how it ended is its sender's to see, nobody else's"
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
    assert TL.QUIET_STATES == ("off", "idle"), "the owner's pick, 2026-12-06: Speak only if idle"
    for state in ("playing", "paused", "buffering", "on"):           # the Den's only matched player is a Google Cast
        h = house()
        h.states.d["media_player.den_cast"].state = state
        h.moves("Den", "Den")
        assert h.send() == {"state": "phone", "room": None, "until": None}, state
        assert not h.spoken and h.words == ["sent", "skip_no_announce", "phone"], state
    # Off or idle it has no music to lose: it speaks.
    for state in TL.QUIET_STATES:
        h = house()
        h.states.d["media_player.den_cast"].state = state
        h.moves("Den", "Den")
        assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.den_cast", state
    for platform in TL.RESTORING:
        h = house()
        h.platforms["media_player.kitchen"] = platform
        assert h.send()["state"] == "spoken", platform
    # The second matched player speaks when the first cannot; one that is unavailable is passed over.
    h = house()
    h.settings["room_audio_matches"]["area_den"] = ["media_player.den_cast", "media_player.den_sonos", "media_player.gone"]
    h.platforms["media_player.den_sonos"] = "sonos"
    h.states.d["media_player.den_sonos"] = _st("media_player.den_sonos", "paused", supported_features=TL.ANNOUNCE)
    h.moves("Den", "Den")
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.den_sonos"
    h = house()
    h.states.d["media_player.kitchen"].state = "unavailable"
    assert h.send()["state"] == "phone" and "skip_no_announce" not in h.words
    # A player that gives the music back goes first, even after an idle Cast.
    h = house()
    h.settings["room_audio_matches"]["area_den"] = ["media_player.den_cast", "media_player.den_sonos"]
    h.platforms["media_player.den_sonos"] = "sonos"
    h.states.d["media_player.den_sonos"] = _st("media_player.den_sonos", "playing", supported_features=TL.ANNOUNCE)
    h.moves("Den", "Den")
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.den_sonos"
    # The one line: any matched player, playing or not.
    monkeypatch.setattr(TL, "SPEAK_ON_ANY_PLAYER", True)
    h = house()
    h.states.d["media_player.den_cast"].state = "playing"
    h.moves("Den", "Den")
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.den_cast"


def test_a_player_speaks_only_when_it_says_itself_that_it_can_announce(house, monkeypatch) -> None:
    """Its integration being one of the three is not enough: Squeezebox has no announcements on Home Assistant
    2025.1, and without them the speech would replace the music."""
    assert TL.ANNOUNCE == 1048576, "MediaPlayerEntityFeature.MEDIA_ANNOUNCE"
    for feats in (None, 0, 4 | 512 | 16384, TL.ANNOUNCE >> 1, TL.ANNOUNCE << 1):
        h = house()
        h.platforms["media_player.kitchen"] = "squeezebox"
        h.states.d["media_player.kitchen"] = _st("media_player.kitchen", "playing", **({} if feats is None else {"supported_features": feats}))
        assert h.send() == {"state": "phone", "room": None, "until": None}, feats
        assert not h.spoken and h.words == ["sent", "skip_no_announce", "phone"], feats
        assert h.status()["people"][0]["speak"] is False
    h = house()
    h.platforms["media_player.kitchen"] = "squeezebox"                # a Home Assistant whose Squeezebox announces
    assert h.send()["state"] == "spoken"
    # The player that cannot is passed over for the room's next matched player that can.
    h = house()
    h.settings["room_audio_matches"]["area_kitchen"] = ["media_player.squeeze", "media_player.kitchen"]
    h.platforms["media_player.squeeze"] = "squeezebox"
    h.states.d["media_player.squeeze"] = _st("media_player.squeeze", "playing", supported_features=4)
    assert h.send()["state"] == "spoken" and h.spoken[0][2]["media_player_entity_id"] == "media_player.kitchen"
    assert "skip_no_announce" not in h.words
    # Saying it can is not enough either: a Google Cast that announces still is not one of the three (while it plays).
    h = house()
    h.states.d["media_player.den_cast"] = _st("media_player.den_cast", "playing", supported_features=TL.ANNOUNCE)
    h.moves("Den", "Den")
    assert h.send()["state"] == "phone" and not h.spoken
    # The owner's one line speaks on any matched player, whatever it says.
    monkeypatch.setattr(TL, "SPEAK_ON_ANY_PLAYER", True)
    h = house()
    h.states.d["media_player.kitchen"] = _st("media_player.kitchen", "playing")
    assert h.send()["state"] == "spoken"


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


def test_someone_home_assistant_calls_unknown_is_home_and_in_their_room_by_one_and_the_same_thing(house) -> None:
    """Home was asked of a thing labelled as they are, the room of the thing the map calls theirs: the two could
    differ, and a message was held for someone the map showed in the Kitchen, or said to be for the phone of someone
    who was not there."""
    # Hers by the name it is shown under (no label of its own), and by nothing else: home, and in the Kitchen.
    h = house()
    h.ann_is("unknown")
    del h.obj["linked_entities"]
    h.obj["best_name"] = "Ann"
    assert h.status()["people"][0] == {"id": "person.ann", "name": "Ann", "home": True, "room": "Kitchen", "speak": True, "phone": True}
    assert h.send() == {"state": "spoken", "room": "Kitchen", "until": None}
    # What was picked for her is not heard; a tag labelled "Ann" is: not hers, so she is out and the message waits.
    h = house(atlas_3d_carries={"person.ann": ["ble:gone"]})
    h.ann_is("unknown")
    h.obj.update(user_label="Ann", linked_entities=[])
    assert h.status()["people"][0] == {"id": "person.ann", "name": "Ann", "home": False, "room": None, "speak": False, "phone": True}
    assert h.send()["state"] == "held"
    # Hers, and last heard longer ago than the away timeout: out. Heard over a minute ago: home, no room, the phone.
    h = house()
    h.ann_is("unknown")
    h.obj["age_s"] = 301
    assert h.send()["state"] == "held"
    h = house()
    h.ann_is("unknown")
    h.obj["age_s"] = TL.ROOM_FRESH_S + 1
    assert h.send()["state"] == "phone" and h.status()["people"][0]["home"] is True


# ── delivering is never the poll's wait ─────────────────────────────────────

def _waiting(h) -> str:
    """Ann moving, a message for her waiting, and then her room settled: the next poll finds it due."""
    h.moves("Den", "Kitchen")
    mid = h.send()["message_id"]
    h.moves("Kitchen", "Kitchen")
    return mid


def test_a_speaker_that_takes_long_does_not_lengthen_the_poll(house) -> None:
    h = house()
    mid = _waiting(h)

    async def scenario() -> None:
        gate = h.gates[("tts", "speak")] = asyncio.Semaphore(0)
        await h.apoll()                                             # back at once: the speech has only been started
        assert len(h.spoken) == 1 and h.store.going == {mid} and SECRET in h.kept, "being said: still the message that waits"
        for _ in range(3):
            await h.apoll()
        assert len(h.calls) == 1, "and not started again while it is being said"
        assert (await h.acmd(TL.ws_tell_status))["waiting"][0]["id"] == mid
        await h.apoll(TL.HOLD_S)                                    # nor is one that is being said expired under it
        assert h.words == ["sent"] and h.store.going == {mid} and SECRET in h.kept
        gate.release()                                              # the speaker answers
        await h.finish()
        assert h.store.going == set() and SECRET not in h.kept and h.disk[TL.STORE_KEY]["queue"] == []
        assert h.words == ["sent", "spoken"] and (await h.acmd(TL.ws_tell_status))["last"]["person.ann"]["state"] == "spoken"
    asyncio.run(scenario())
    src = (_CC / "tell.py").read_text(encoding="utf-8")
    poll = src[src.index("async def async_poll("):src.index("# ── the panel's commands")]
    assert "_async_deliver" not in poll.replace("hass.async_create_background_task(_async_deliver_waiting(", "").split('"""')[2], \
        "the poll awaits no delivery: it starts a task"


def test_a_speaker_that_never_answers_holds_up_neither_the_next_poll_nor_anyone_else(house, monkeypatch) -> None:
    monkeypatch.setattr(TL, "CALL_TIMEOUT_S", 0.05)
    h = house()
    h.states.d["person.bob"] = _st("person.bob", "not_home", friendly_name="Bob", device_trackers=["device_tracker.bob_phone"])
    h.phones["device_tracker.bob_phone"] = SimpleNamespace(identifiers={("mobile_app", "x2")}, name="Bob Phone", name_by_user=None)
    h.have.add(("notify", "mobile_app_bob_phone"))
    assert h.send("for Bob", user=KIM, person="person.bob")["state"] == "held"
    h.states.d["person.bob"].state = "home"
    h.poll()                                                        # Bob is home: a minute and a half for a speaking room
    mid = _waiting(h)

    async def scenario() -> None:
        h.gates[("tts", "speak")] = stuck = asyncio.Semaphore(0)    # never released: the Kitchen's speaker never answers
        await h.apoll(TL.ARRIVE_S)                                  # Ann's is said in the Kitchen, Bob's goes to his phone
        assert len(h.spoken) == 1 and h.store.going == {mid}
        assert h.phoned == [("notify", "mobile_app_bob_phone", {"title": "Kim", "message": "for Bob"}, True)], "Bob's did not wait for Ann's speaker"
        assert [m["to"] for m in h.store.queue] == ["person.ann"]
        await h.apoll()                                             # and the next poll comes back as well
        # A message sent now for someone else is answered with what came of it.
        assert (await h.acmd(TL.ws_tell_send, KIM, person="person.bob", message="again"))["state"] == "phone"
        await asyncio.sleep(0.2)                                    # past the wait for the call
        call = next(t for t in h.tasks if "_async_speak" in repr(t.get_coro()))
        assert not call.done() and not call.cancelled(), "the speech is left to finish, never cut off"
        assert h.store.going == set() and h.store.queue == [] and SECRET not in h.kept, "taken as said: nothing waits on it"
        assert h.words.count("spoken") == 1 and (await h.acmd(TL.ws_tell_status))["last"]["person.ann"]["state"] == "spoken"
        # Sent straight to a speaker that never answers: the command itself answers after the same wait.
        h.clock += TL.RATE_S
        assert (await h.acmd(TL.ws_tell_send, person="person.ann", message=SECRET))["state"] == "spoken"
        stuck.release()
        stuck.release()
        await h.finish()
    asyncio.run(scenario())


def test_a_phone_that_never_answers_is_taken_as_sent(house, monkeypatch) -> None:
    monkeypatch.setattr(TL, "CALL_TIMEOUT_S", 0.05)
    h = house()
    h.moves("Den", "Den")                                           # no speaker there: her phone

    async def scenario() -> None:
        stuck = h.gates[("notify", "mobile_app_ann_phone")] = asyncio.Semaphore(0)
        assert (await h.acmd(TL.ws_tell_send, person="person.ann", message=SECRET)) == {"state": "phone", "room": None, "until": None}
        stuck.release()
        await h.finish()
    asyncio.run(scenario())
    assert h.words == ["sent", "skip_no_announce", "phone"]


def test_cancel_while_it_is_being_said_is_too_late_and_changes_nothing(house, caplog) -> None:
    """It answered "cancelled", the message was said anyway, and the poll's hook ended in a ValueError."""
    caplog.set_level(logging.DEBUG)
    h = house()
    mid = _waiting(h)

    async def scenario() -> None:
        gate = h.gates[("tts", "speak")] = asyncio.Semaphore(0)
        await h.apoll()
        before = h.kept
        assert await h.acmd(TL.ws_tell_cancel, KIM, message_id=mid) == {"error": "unauthorized"}, "still nobody else's to ask about"
        assert await h.acmd(TL.ws_tell_cancel, message_id=mid) == {"error": "too_late"}
        assert await h.acmd(TL.ws_tell_cancel, ADMIN, message_id=mid) == {"error": "too_late"}
        assert h.kept == before and h.store.going == {mid} and "cancelled" not in h.words
        gate.release()
        await h.finish()
        assert await h.acmd(TL.ws_tell_cancel, message_id=mid) == {"error": "not_found"}
    asyncio.run(scenario())
    assert h.words == ["sent", "spoken"] and h.status()["last"]["person.ann"]["state"] == "spoken" and SECRET not in h.kept
    assert "ended early" not in caplog.text and "ValueError" not in caplog.text
    src = (_CC / "tell.py").read_text(encoding="utf-8")
    assert 'connection.send_error(msg["id"], "too_late", "That message is being delivered now.")' in src


@pytest.mark.parametrize("how", ["switched off", "the licence lapsed", "a factory reset"])
def test_switching_it_off_while_one_is_being_said_raises_nothing_and_leaves_no_text(house, monkeypatch, caplog, how) -> None:
    caplog.set_level(logging.DEBUG)
    h = house()
    _waiting(h)

    async def scenario() -> None:
        gate = h.gates[("tts", "speak")] = asyncio.Semaphore(0)
        await h.apoll()
        assert len(h.spoken) == 1 and SECRET in h.kept
        if how == "the licence lapsed":
            monkeypatch.setattr(TL, "allowed", lambda _h: False)
            await h.apoll()                                         # the poll finds it lapsed, with one being said
        else:
            if how == "switched off":
                h.settings["tell_enabled"] = False                  # as the settings command does: the switch, then async_clear
            assert await TL.async_clear(h.hass) is True
            await h.apoll()
        assert SECRET not in h.kept and h.disk[TL.STORE_KEY] == {"queue": [], "last": {}}
        gate.release()                                              # the speaker answers after all
        await h.finish()
        await h.apoll()
    asyncio.run(scenario())
    assert SECRET not in h.kept and h.disk[TL.STORE_KEY] == {"queue": [], "last": {}} and h.store.going == set()
    assert len(h.calls) == 1 and h.words == ["sent"], "nothing more said, nothing written back or counted"
    assert "ended early" not in caplog.text and "ValueError" not in caplog.text and SECRET not in caplog.text


def test_switching_it_off_while_one_sent_at_once_is_being_said_keeps_nothing_of_it(house) -> None:
    h = house()

    async def scenario() -> None:
        gate = h.gates[("tts", "speak")] = asyncio.Semaphore(0)
        sending = asyncio.ensure_future(h.acmd(TL.ws_tell_send, person="person.ann", message=SECRET))
        await h.moment()
        assert len(h.spoken) == 1 and not sending.done()
        h.settings["tell_enabled"] = False
        await TL.async_clear(h.hass)
        gate.release()
        assert (await sending)["state"] == "spoken", "it was said: the answer says so"
    asyncio.run(scenario())
    assert h.store.last == {} and h.store.queue == [] and SECRET not in h.kept and h.disk == {}


def test_many_held_messages_for_one_person_are_said_in_order_one_at_a_time(house) -> None:
    h = house()
    h.ann_is("not_home")
    for i in range(TL.PER_PERSON_MAX):
        h.clock += TL.RATE_S
        assert h.send(f"note {i}")["state"] == "held"
    h.ann_is("home")

    async def scenario() -> None:
        gate = h.gates[("tts", "speak")] = asyncio.Semaphore(0)
        for i in range(TL.PER_PERSON_MAX):
            for _ in range(3):                                      # however many polls pass while one is being said
                await h.apoll()
                assert [c[2]["message"] for c in h.spoken] == [f"Sam: note {n}" for n in range(i + 1)], "the oldest first, and one at a time"
            assert len(h.store.going) == 1 and len(h.store.queue) == TL.PER_PERSON_MAX - i
            # The ones behind it still wait, and can still be cancelled; here they are left to be said.
            gate.release()
            await h.finish()
            assert len(h.store.queue) == TL.PER_PERSON_MAX - i - 1 and h.store.going == set()
        await h.apoll()
        assert len(h.calls) == TL.PER_PERSON_MAX
    asyncio.run(scenario())
    assert h.words == ["sent", "held"] * 5 + ["spoken"] * 5 and h.disk[TL.STORE_KEY]["queue"] == []


def test_a_message_sent_while_another_is_being_said_to_them_waits_its_turn(house) -> None:
    """One at a time for a person, whoever sends: two speeches never talk over each other on one speaker."""
    h = house()

    async def scenario() -> None:
        gate = h.gates[("tts", "speak")] = asyncio.Semaphore(0)
        first = asyncio.ensure_future(h.acmd(TL.ws_tell_send, SAM, person="person.ann", message="first"))
        await h.moment()
        second = asyncio.ensure_future(h.acmd(TL.ws_tell_send, KIM, person="person.ann", message="second"))
        await h.moment()
        assert [c[2]["message"] for c in h.spoken] == ["Sam: first"] and not first.done() and not second.done()
        gate.release()
        assert (await first)["state"] == "spoken"
        await h.moment()
        assert [c[2]["message"] for c in h.spoken] == ["Sam: first", "Kim: second"] and not second.done()
        gate.release()
        assert (await second)["state"] == "spoken"
    asyncio.run(scenario())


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
    assert h.send(person="person.nobody") == {"error": "not_found"} and h.send("   ") == {"error": "invalid_format"}
    assert h.send(person="light.kitchen") == {"error": "not_found"}
    # Only a person is written to: an entity Home Assistant has, and that is no person, is refused as well.
    said = len(h.calls)
    for not_a_person in ("device_tracker.ann_phone", "media_player.kitchen", "tts.piper"):
        assert h.states.get(not_a_person) is not None and h.send(person=not_a_person) == {"error": "not_found"}
    assert len(h.calls) == said
    assert h.send()["state"] == "spoken"


def test_at_most_six_messages_reach_one_person_in_a_minute_whoever_sends_them(house) -> None:
    """The five seconds are each sender's own: without this, a few accounts (or one, every five seconds) could make
    a room speak without end."""
    assert (TL.TO_ONE_MAX, TL.TO_ONE_S) == (6, 60)
    h = house()
    users = [SimpleNamespace(id=f"u_{n}", name=f"User {n}", is_admin=False) for n in range(8)]
    for u in users[:6]:
        h.clock += 1
        assert h.send(user=u)["state"] == "spoken"
    h.clock += 1
    assert h.send(user=users[6]) == {"error": "too_many_to_one"} and len(h.calls) == 6
    assert h.send(user=ADMIN) == {"error": "too_many_to_one"}, "an administrator too"
    assert h.send(user=users[6], person="person.bob")["state"] == "no_route", "someone else can still be written to"
    # One sender alone, every five seconds, is stopped the same way.
    h.clock = T0 + 1 + TL.TO_ONE_S - 0.1
    assert h.send(user=users[7]) == {"error": "too_many_to_one"}
    h.clock += 0.1                                                  # a minute after the first of the six
    assert h.send(user=users[7])["state"] == "spoken"
    assert h.send(user=users[6]) == {"error": "too_many_to_one"}, "a message refused did not count, one delivered does"
    # A held message counts as it is sent, not as it is delivered; switching off forgets the count.
    h = house()
    h.ann_is("not_home")
    for u in users[:5]:
        assert h.send(user=u)["state"] == "held"
    assert h.send(user=users[5]) == {"error": "too_many"} and h.send(user=users[6]) == {"error": "too_many"}
    assert h.cancel(h.status(users[0])["waiting"][0]["id"], users[0]) == {"cancelled": True}
    assert h.send(user=users[5])["state"] == "held" and h.send(user=users[6]) == {"error": "too_many_to_one"}
    asyncio.run(TL.async_clear(h.hass))
    assert TL._DATA_GOT not in h.hass.data[DOMAIN]
    src = (_CC / "tell.py").read_text(encoding="utf-8")
    assert 'connection.send_error(msg["id"], "too_many_to_one", "Too many messages for one person in a minute. Wait a little.")' in src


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


def test_the_words_say_what_home_assistant_itself_keeps() -> None:
    """They said a message said at once is "kept nowhere". PadSpan keeps none of it, but Home Assistant's recorder
    stores the call that said or sent it, words and all, as it does any automation's: every place that says what is
    kept says that too, and none says nothing is."""
    manual = _ROOT / "docs" / "manual"
    card = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    texts = {name: " ".join((manual / name).read_text(encoding="utf-8").split())
             for name in ("13-alerts.md", "24-privacy.md", "de/13-alerts.md", "de/24-privacy.md")}
    texts["the card"] = card[card.index("// ── Tell a person (tell.py, 2026-12-06)"):card.index("// ── Fabric source")]
    note = _ROOT / "changelog.d" / "tell-a-person.md"
    if note.exists():                                              # until the release gathers it
        texts["the release note"] = note.read_text(encoding="utf-8")
    for name, text in texts.items():
        assert "recorder" in text.lower() and ("10 days" in text or "10 Tage" in text), name
        for never in ("kept nowhere", "What is kept: nothing", "Was aufbewahrt wird: nichts"):
            assert never not in text, (name, never)
    for name in ("13-alerts.md", "de/13-alerts.md"):
        assert "Home Assistant 2024.10" in texts[name], name
    assert "Home Assistant 2024.10 or later" in texts.get("the release note", "Home Assistant 2024.10 or later")


# ── the opt-in report: counts only ──────────────────────────────────────────

def test_the_report_gets_words_and_counts_and_never_a_word_of_a_message(house, monkeypatch) -> None:
    assert T.TELL_WORDS == ("sent", "spoken", "phone", "held", "expired", "cancelled", "no_route", "failed",
                            "skip_no_announce", "skip_quiet", "room_sent", "room_spoken")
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
    assert {c: cmds[c] for c in ("tell_send", "tell_room", "tell_status", "tell_cancel")} == {
        "tell_send": ("tell", False, False), "tell_room": ("tell", False, False), "tell_status": ("tell", False, False),
        "tell_cancel": ("tell", False, False)}
    assert "tell_status" in READ and {"tell_send", "tell_room", "tell_cancel"} <= EVERYDAY
    assert TL.WS_COMMANDS == (TL.ws_tell_send, TL.ws_tell_room, TL.ws_tell_status, TL.ws_tell_cancel)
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


# ── announce in a room (the owner, 2026-12-06: "Add it. The room feature") ──────────────────────────────────────────

def _room(h, room: str = "Kitchen", text: str = SECRET, user=SAM):
    conn = MagicMock()
    conn.user = user
    asyncio.run(TL.ws_tell_room(h.hass, conn, {"id": 1, "room": room, "message": text}))
    return {"error": conn.send_error.call_args.args[1]} if conn.send_error.called else conn.send_result.call_args.args[1]


def test_an_announcement_is_said_in_the_room_whoever_is_in_it(house) -> None:
    assert TL.ws_tell_room in TL.WS_COMMANDS
    h = house()
    h.moves("Den", "Den")                                           # Ann is in the Den: the Kitchen is still spoken in
    assert _room(h) == {"state": "spoken", "room": "Kitchen"}
    assert [c[2]["media_player_entity_id"] for c in h.spoken] == ["media_player.kitchen"]
    assert h.spoken[0][2]["message"] == f"Sam: {SECRET}" and not h.phoned
    assert h.words == ["room_sent", "room_spoken"]
    assert SECRET not in json.dumps(h.disk), "nothing of an announcement is kept"
    # The room's Assist satellite first, where announce exists (the Kitchen's reclaimed Echo Show).
    h = house()
    h.states.d["assist_satellite.kitchen"] = _st("assist_satellite.kitchen", "idle")
    h.entity_areas["assist_satellite.kitchen"] = "Kitchen"
    h.have.add(("assist_satellite", "announce"))
    assert _room(h, "kitchen")["state"] == "spoken"
    assert h.calls == [("assist_satellite", "announce", {"entity_id": "assist_satellite.kitchen", "message": f"Sam: {SECRET}"}, True)]


def test_the_rail_offers_the_rooms_an_announcement_can_be_said_in_now(house, monkeypatch) -> None:
    """tell_status's rooms: the Announce sheet's buttons from the rail (the owner, 2026-12-07, after taps on a room's
    floor switched its lights instead of opening it). The same rule as tell_room (_speaker), by Home Assistant area."""
    h = house()
    assert h.status()["rooms"] == ["Kitchen"], "the Den's only player is a Cast that is playing"
    h.states.d["media_player.den_cast"].state = "idle"
    assert h.status()["rooms"] == ["Den", "Kitchen"]
    h.area_names.append("Hall")                                     # a satellite of its own, where announce exists
    h.states.d["assist_satellite.hall"] = _st("assist_satellite.hall", "idle")
    h.entity_areas["assist_satellite.hall"] = "Hall"
    assert h.status()["rooms"] == ["Den", "Kitchen"]
    h.have.add(("assist_satellite", "announce"))
    assert h.status()["rooms"] == ["Den", "Hall", "Kitchen"]
    assert house(on=False).status()["rooms"] == []

    def broken(_h):
        raise RuntimeError("registry not ready")
    monkeypatch.setattr(TL, "_area_names", broken)
    assert h.status()["rooms"] == [] and h.status()["enabled"] is True


def test_an_announcement_where_nothing_can_speak_is_refused_at_once(house) -> None:
    h = house()                                                     # the Den's only player is a Cast that is playing
    assert _room(h, "Den") == {"error": "no_speaker"} and not h.spoken and h.words == []
    h.states.d["media_player.den_cast"].state = "idle"              # idle it has no music to lose
    assert _room(h, "Den")["state"] == "spoken"
    assert _room(house(), "Attic") == {"error": "not_found"}         # not a room of this house
    assert _room(house(), "Kitchen", "   ") == {"error": "invalid_format"}
    h = house()
    h.settings["tell_quiet"] = "14:00-16:00"                        # the test house's clock is 15:00
    assert _room(h) == {"error": "quiet_hours"} and not h.spoken
    h = house(on=False)
    assert _room(h) == {"error": TL.OFF_CODE} and not h.spoken
    h = house(pro=False)
    assert _room(h) == {"error": TL.OFF_CODE} and not h.spoken


def test_announcements_keep_tell_a_persons_limits(house, monkeypatch) -> None:
    h = house()
    assert _room(h)["state"] == "spoken"
    assert _room(h) == {"error": "too_fast"}, "one message per user in RATE_S"
    for i in range(TL.TO_ONE_MAX - 1):
        h.clock += TL.RATE_S
        assert _room(h, user=SimpleNamespace(id=f"u{i}", name="Wall", is_admin=False))["state"] == "spoken"
    h.clock += TL.RATE_S
    assert _room(h, user=SimpleNamespace(id="u_more", name="Wall", is_admin=False)) == {"error": "too_many_to_one"}
    monkeypatch.setattr(TL, "SEND_NEEDS_ADMIN", True)
    h = house()
    assert _room(h) == {"error": "unauthorized"}
