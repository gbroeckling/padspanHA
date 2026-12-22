"""The opt-in usage report's words for the rooms you can walk between (room_graph.py, 2026-12-21).

  env.room_connections        room_graph.report: how many links of each kind, derived and the owner's, edited and turned
                              off, as count bands; and, only while positioning_room_connections is on, the house's own
                              test of it (better, kept, too_few) with the rooms right before and after as room bands
  room_connections:<word>     telemetry.ROOM_CONNECTIONS_EVENTS: the test's answers once a day each (fabric_refresh._count),
                              a move held back (presence_coordinator._count_room_links), the owner's changes
                              (room_connections.ws_room_connections_set)
  features.room_connections   the setting, on only

Held here: the list closed (a word not on it is dropped), the owner's changes and the test's answers counted where they
happen, the env section built from what is stored and refused when anything off its vocabulary is in it, the Install
Base and the nightly summary naming every word, and nothing identifying able to ride in any of it: no room, no place, no
link, no device. A made-up house only: no real house data.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import fabric_refresh as FR
from custom_components.padspan_ha import room_connections as RC
from custom_components.padspan_ha import room_graph as rg
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.heldout import COUNT_BUCKETS, ROOM_BUCKETS
from tests.test_telemetry import _FLOOR, _ROOM, _SECRETS, _hass

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_TESTS = ("better", "kept", "too_few")
_GOOD = {"door": "3_5", "stairs": "1_2", "divider": "1_2", "derived": "3_5", "owner": "1_2", "edited": "0", "off": "0",
         "test": "better", "before": "50_70", "after": "70_85"}


def _counters(h) -> dict:
    return dict(h.data[DOMAIN].get(T._DATA_COUNTERS) or {})  # noqa: SLF001


def _summary():
    path = _ROOT / "server" / "telemetry_summary.py"
    if not path.is_file():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _lk(a: str, b: str, kind: str, source: str = "derived", fa: str = "main", fb: str = "main", **kw) -> dict:
    return {"id": rg.link_id(a, b, kind, source), "a": a, "b": b, "a_floor": fa, "b_floor": fb, "kind": kind, "source": source,
            "enabled": True, **kw}


# ═══ the list ═════════════════════════════════════════════════════════════════

def test_the_list_is_closed_and_every_word_is_allowed():
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": True})}}
    assert T.ROOM_CONNECTIONS_WORDS == ("better", "kept", "too_few", "held_far", "held_see", "add", "add_divider", "set", "remove", "reset")
    assert T.ROOM_CONNECTIONS_EVENTS == {f"room_connections:{w}" for w in T.ROOM_CONNECTIONS_WORDS}
    assert len(T.ROOM_CONNECTIONS_WORDS) == len(set(T.ROOM_CONNECTIONS_WORDS)), "no word twice"
    for name in sorted(T.ROOM_CONNECTIONS_EVENTS):
        assert T.event_allowed(name) and T.bump(h, name), name
    for bad in ("room_connections:", "room_connections", "room_connections:Kitchen", "room_connections:better\n", "room_connections:held_near",
                "room_connections:held_divider", "room_connections:add_door", "room_connections:add:Kitchen", "room_connections:rc_0123456789",
                f"room_connections:{_ROOM}", "room_connections:held_far:AA:BB:CC:DD:EE:FF", "room_connection:add", "room_graph:add"):
        assert not T.event_allowed(bad) and not T.bump(h, bad), bad
    assert set(_counters(h)) == T.ROOM_CONNECTIONS_EVENTS


def test_nothing_else_under_the_prefix_is_on_any_list():
    listed = {n for v in vars(T).values() if isinstance(v, (set, frozenset)) for n in v
              if isinstance(n, str) and n.startswith(("room_connections:", "room_graph:"))}
    assert listed == T.ROOM_CONNECTIONS_EVENTS


def test_nothing_identifying_can_ride_in_the_words():
    for name in T.ROOM_CONNECTIONS_EVENTS:
        assert re.fullmatch(r"[a-z_]+:[a-z_]+", name) and len(name) <= 64, name
        for rx in (T._MAC_RE, T._UUID_RE, T._HEX32_RE, T._KEY_RE, T._IPV4_RE, T._IPV6_RE, T._EMAIL_RE, T._ENTITY_RE):  # noqa: SLF001
            assert not rx.search(name), (name, rx.pattern)
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "usage": {n: 2 for n in T.ROOM_CONNECTIONS_EVENTS}})


def test_the_setting_is_reported_on_only():
    assert T._FEATURE_ON_ONLY["positioning_room_connections"] == "room_connections"  # noqa: SLF001
    h = _hass()
    assert "room_connections" not in T.build_payload(h)["features"]
    h.data[DOMAIN][DATA_SETTINGS].data["positioning_room_connections"] = True
    assert T.build_payload(h)["features"]["room_connections"] is True


# ═══ counted where it happens ═══════════════════════════════════════════════════

@pytest.mark.parametrize("why", [*_TESTS, None, "something_else"])
def test_the_house_s_test_is_counted_by_its_answer_once_a_day(monkeypatch, why):
    got = []
    monkeypatch.setattr(vi, "count_event_daily", lambda _h, e: got.append(e))
    FR._count(None, {"why": "chosen", "kind": "lines", **({"connections": {"why": why}} if why else {})})  # noqa: SLF001
    ours = [e for e in got if e.startswith("room_connections:")]
    assert ours == ([f"room_connections:{why}"] if why in _TESTS else [])
    assert all(e in T.ROOM_CONNECTIONS_EVENTS for e in ours)


def test_the_owner_s_changes_are_counted_and_a_refused_one_never(monkeypatch):
    rooms = {"Kitchen": {"floor_id": "main"}, "Living": {"floor_id": "main"}, "Den": {"floor_id": "main"}}
    derived = _lk("Kitchen", "Den", "door")

    async def _derive(_h):
        return [dict(derived)]
    monkeypatch.setattr(RC, "async_derive", _derive)
    mdl = SimpleNamespace(data={}, store=SimpleNamespace(async_save=AsyncMock()), room_geometry_m=lambda: rooms,
                          floor_base_elevations_m=lambda: {"main": 0.0})
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": True}), DATA_MODEL: mdl}}
    conn = MagicMock()

    def call(**kw):
        conn.send_result.reset_mock()
        conn.send_error.reset_mock()
        asyncio.new_event_loop().run_until_complete(RC.ws_room_connections_set(h, conn, {"id": 5, "type": "x", **kw}))
        return not conn.send_error.called
    assert not call(do="add", a="Kitchen", b="Nowhere", kind="door")
    assert _counters(h) == {}, "a change refused is not counted"
    assert call(do="add", a="Kitchen", b="Living", kind="door")
    assert call(do="add", a="Kitchen", b="Living", kind="divider")
    assert call(do="set", link=derived["id"], enabled=False)
    assert call(do="reset", link=derived["id"])
    own = next(lk["id"] for lk in mdl.data[rg.KEY]["links"] if lk["source"] == "owner" and lk["kind"] == "door")
    assert call(do="remove", link=own)
    got = {k.split(":", 1)[1]: v for k, v in _counters(h).items()}
    assert got == {"add": 1, "add_divider": 1, "set": 1, "reset": 1, "remove": 1}
    assert {f"room_connections:{w}" for w in got} <= T.ROOM_CONNECTIONS_EVENTS


# ═══ env.room_connections ═══════════════════════════════════════════════════════

def _payload_with(h) -> dict:
    p = T.build_payload(h)
    T.assert_shareable(p)
    return p


def _stored(h, links: list[dict], verdict: dict | None = None) -> None:
    h.data[DOMAIN][DATA_MODEL].data[rg.KEY] = {"version": rg.VERSION, "links": links}
    if verdict is not None:
        if isinstance(verdict, dict) and "sig" not in verdict:      # made for these links (room_graph.report asks)
            verdict = {**verdict, "sig": rg.signature(rg.clean({"links": links})["links"])}
        h.data[DOMAIN][DATA_CALIBRATION].data["radio"] = {"connections": verdict}


_HOUSE_LINKS = [_lk(_ROOM, "Kitchen", "door", line_m=[[1.0, 2.0], [1.9, 2.0]], width_m=0.9, **{"from": f"opening:{_ROOM}"}),
                _lk("Kitchen", _FLOOR, "stairs", fb="up"),
                _lk(_ROOM, "Kitchen", "divider", "owner"),
                _lk(_FLOOR, rg.OUTSIDE, "exterior", fa="up", fb=rg.OUTSIDE, enabled=False, edited=True)]
_VERDICT = {"use": True, "why": "better", "by": "own", "moves": 40, "before": 20, "after": 31, "won": 12, "lost": 1}


def test_the_section_is_built_from_what_is_stored_with_the_test_only_while_on():
    h = _hass()
    assert "room_connections" not in _payload_with(h)["env"], "no links stored: nothing"
    _stored(h, _HOUSE_LINKS, _VERDICT)
    off = _payload_with(h)["env"]["room_connections"]
    assert off == {"door": "1_2", "stairs": "1_2", "exterior": "1_2", "divider": "1_2",
                   "derived": "3_5", "owner": "1_2", "edited": "1_2", "off": "1_2"}, "off: the links, never the test"
    h.data[DOMAIN][DATA_SETTINGS].data["positioning_room_connections"] = True
    on = _payload_with(h)["env"]["room_connections"]
    assert on == {**off, "test": "better", "before": "50_70", "after": "70_85"}
    assert on == rg.report(h.data[DOMAIN][DATA_MODEL].data[rg.KEY], h.data[DOMAIN][DATA_CALIBRATION].data["radio"]["connections"])
    h.data[DOMAIN][DATA_CALIBRATION].data["radio"]["connections"]["sig"] = "stale"     # links changed since the test
    assert _payload_with(h)["env"]["room_connections"] == off


@pytest.mark.parametrize("verdict,want", [
    ({"why": "kept", "moves": 10, "before": 10, "after": 9}, {"test": "kept", "before": "ge95", "after": "85_95"}),
    ({"why": "too_few", "moves": 0}, {"test": "too_few"}),
    ({"why": "too_few"}, {"test": "too_few"}),
    ({"why": "maybe", "moves": 10, "before": 5, "after": 5}, {}),
    ("not a dict", {}),
])
def test_whatever_the_test_said_the_section_keeps_to_its_words(verdict, want):
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["positioning_room_connections"] = True
    _stored(h, _HOUSE_LINKS[:1], verdict)
    got = _payload_with(h)["env"]["room_connections"]
    assert got == {"door": "1_2", "derived": "1_2", "owner": "0", "edited": "0", "off": "0", **want}


def test_nothing_of_the_house_rides_in_it():
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["positioning_room_connections"] = True
    _stored(h, _HOUSE_LINKS * 3 + [_lk(_ROOM, f"Room {i}", "opening") for i in range(12)], _VERDICT)
    p = _payload_with(h)
    sec = p["env"]["room_connections"]
    assert sec["opening"] == "gt10"
    flat = json.dumps(sec)
    for s in [*_SECRETS, "Kitchen", "Room 1", "main", "up", rg.OUTSIDE, "rc_", "opening:", "1.9", "0.9", "0123456789ab"]:
        assert s not in flat, s
    whole = json.dumps(p)
    assert not any(s in whole for s in _SECRETS), [s for s in _SECRETS if s in whole]
    assert set(sec) <= {*rg.KINDS, "derived", "owner", "edited", "off", "test", "before", "after"}
    assert all(v in COUNT_BUCKETS + ROOM_BUCKETS + _TESTS for v in sec.values())


@pytest.mark.parametrize("raw", [None, {}, {"links": "junk"}, {"links": [{"a": _ROOM}, "x", 3]}, ["not", "a", "dict"]])
def test_a_house_with_nothing_readable_stored_sends_nothing(raw):
    h = _hass()
    h.data[DOMAIN][DATA_MODEL].data[rg.KEY] = raw
    assert "room_connections" not in _payload_with(h)["env"]


def test_a_failure_is_counted_quietly_and_the_report_still_goes(monkeypatch):
    from custom_components.padspan_ha import quiet_errors as Q
    h = _hass()
    _stored(h, _HOUSE_LINKS)
    monkeypatch.setattr(rg, "report", lambda *_a, **_k: 1 / 0)
    before = Q.COUNTS["telemetry:payload_room_connections"]
    p = _payload_with(h)
    assert "room_connections" not in p["env"] and p["env"]
    assert Q.COUNTS["telemetry:payload_room_connections"] == before + 1
    src = (_ROOT / "custom_components" / "padspan_ha" / "telemetry.py").read_text(encoding="utf-8")
    assert src.count('"telemetry:payload_room_connections"') == 1


def _env(rc) -> dict:
    return {"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "env": {"room_connections": rc}}


def test_the_check_takes_every_word_and_band():
    T.assert_shareable(_env(_GOOD))
    for k in rg.KINDS + ("derived", "owner", "edited", "off"):
        for b in COUNT_BUCKETS:
            T.assert_shareable(_env({k: b}))
    for w in _TESTS:
        T.assert_shareable(_env({"test": w}))
    for k in ("before", "after"):
        for b in ROOM_BUCKETS:
            T.assert_shareable(_env({k: b}))


@pytest.mark.parametrize("bad", [
    "door", ["door"], 3, None,
    {"door": "7"}, {"door": 3}, {"door": ["1_2"]}, {"door": {"n": "1_2"}}, {"door": "ge95"}, {"derived": "lt50"},
    {"kitchen": "1_2"}, {_ROOM: "1_2"}, {"lift": "1_2"}, {"links": "1_2"},
    {"test": "worse"}, {"test": "1_2"}, {"test": True},
    {"before": "1_2"}, {"after": "Kitchen"}, {"after": 0.71},
    {**_GOOD, "room": "Kitchen"}, {**_GOOD, "before": "70"},
])
def test_the_check_refuses_anything_off_its_vocabulary(bad):
    with pytest.raises(ValueError, match="room_connections"):
        T.assert_shareable(_env(bad))


# ═══ the Install Base and the nightly summary ═══════════════════════════════════

def test_the_install_base_names_every_word_the_setting_and_the_field():
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")

    def table(head: str) -> str:
        i = ib.index(head)
        return ib[i:ib.index("\n};", i)]
    for e in sorted(T.ROOM_CONNECTIONS_EVENTS):
        assert re.search(rf'"{re.escape(e)}": "[^"]+"', ib), e
    assert re.search(r'\n  room_connections: "[^"]+"', table("const W_FEATURE = {"))
    assert re.search(r'\n  room_connections: "[^"]+"', table("const W_FIELD = {"))
    said = [ln for ln in ib.splitlines() if "room_connections" in ln]
    assert said and not any(re.search(r"\brobots?\b", ln, re.I) for ln in said), "a robovac, never a robot, in what a person reads"


def test_the_nightly_summary_lists_every_word_and_band():
    mod = _summary()
    assert set(mod._ROOM_CONNECTIONS) == T.ROOM_CONNECTIONS_EVENTS  # noqa: SLF001
    assert mod._RC_KINDS == rg.KINDS and mod._RC_COUNT_BANDS == COUNT_BUCKETS and mod._RC_ROOM_BANDS == ROOM_BUCKETS  # noqa: SLF001
    assert mod._RC_TESTS == _TESTS and mod._RC_SOURCES == ("derived", "owner", "edited", "off")  # noqa: SLF001


def _reports():
    a = {"install_id": "a", "env": {"room_connections": _GOOD},
         "usage": {"room_connections:better": 2, "room_connections:held_far": 7, "room_connections:add": 1}}
    b = {"install_id": "b", "env": {"room_connections": {"door": "1_2", "divider": "6_10", "derived": "0", "owner": "6_10", "edited": "0", "off": "0",
                                                         "test": "better", "before": "50_70", "after": "70_85"}},
         "usage": {"room_connections:held_far": 3, "room_connections:add_divider": 4}}
    c = {"install_id": "c", "env": {"room_connections": {"door": "gt10", "derived": "gt10", "owner": "0", "edited": "1_2", "off": "1_2",
                                                         "test": "kept", "before": "lt50", "after": "lt50"}}, "usage": {}}
    d = {"install_id": "d", "env": {"room_connections": ["not", "a", "dict"]}, "usage": {"room_connections:held_see": "x"}}
    e = {"install_id": "e", "env": {"room_connections": {"door": ["1_2"], "test": {"x": 1}, "before": "Kitchen"}}}
    f = {"install_id": "f", "env": {}}
    return [a, b, c, d, e, f]


def test_the_nightly_summary_prints_the_section_from_the_reports():
    mod = _summary()
    reps = _reports()
    out = mod.room_connections_section({r["install_id"]: r for r in reps}, reps)
    text = "\n".join(out)
    assert "installs with links: 4 of 6" in text, "a broken section is still an install with something"
    assert re.search(r"door\s+3 installs\s+1_2 1, 3_5 1, gt10 1", text), text
    assert re.search(r"divider\s+2 installs\s+1_2 1, 6_10 1", text) and re.search(r"stairs\s+1 installs\s+1_2 1", text)
    assert re.search(r"derived\s+2 installs\s+3_5 1, gt10 1", text) and re.search(r"owner\s+2 installs\s+1_2 1, 6_10 1", text)
    assert re.search(r"edited\s+1 installs\s+1_2 1", text) and re.search(r"off\s+1 installs\s+1_2 1", text)
    assert "loft " not in text and "passage " not in text, "a kind nobody has is left out"
    assert "the house's own test (setting on): 3 installs, better 2, kept 1, too_few 0" in text
    assert "better   rooms right 50_70 -> 70_85: 2 installs" in text and "kept     rooms right lt50 -> lt50: 1 installs" in text
    assert re.search(r"held_far\s+10\s+2 installs", text) and re.search(r"add_divider\s+4\s+1 installs", text)
    assert re.search(r"better\s+2\s+1 installs", text) and "held_see" not in text and "reset" not in text, "words not seen left out"
    for s in ("Kitchen", "'x'", "dict"):
        assert s not in text, "an untrusted report's junk is never printed"


def test_the_nightly_summary_with_nothing_told():
    mod = _summary()
    text = "\n".join(mod.room_connections_section({"a": {"install_id": "a", "env": {}}}, [{"install_id": "a", "usage": {}}]))
    assert "installs with links: 0 of 1" in text and "none reported" in text and "by kind" not in text


def test_the_nightly_summary_prints_it(tmp_path):
    if not (_ROOT / "server" / "telemetry_summary.py").is_file():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    data = tmp_path / "telemetry"
    data.mkdir()
    today = date.today().isoformat()
    rows = [{**r, "day": today, "version": "0.38.365", "edition": "full", "tier": "free"} for r in _reports()[:3]]
    (data / f"{today}.jsonl").write_text("\n".join(json.dumps({"report": r, "recv_day": today}) for r in rows) + "\n", encoding="utf-8")
    res = subprocess.run([sys.executable, str(_ROOT / "server" / "telemetry_summary.py"), str(data), "--days", "30"],
                         capture_output=True, text=True, encoding="utf-8", timeout=120,
                         env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    assert res.returncode == 0, res.stderr[-3000:]
    assert "Room connections: the rooms you can walk between" in res.stdout and "installs with links: 3 of 3" in res.stdout
