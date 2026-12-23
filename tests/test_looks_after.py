# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Does someone look after this device? One answer (merge_guard.py).

The merges, the big crowd's hold (#91), the throwaway-address eviction, the
history's expiry and cap, the presence coordinator's background objects and
Lost & Found each kept a list of their own of what makes a device someone's,
and the lists differed: an alert set in Manage on a device nobody named or
followed was in none of them, so a quiet spell let its room go and its next
move sent no alert.

Held here:
  * every Store PadSpan saves is read by the answer, or says why not;
  * every store the answer reads keeps the device it names, however its id
    is written, and still does once a build has taken its copy (#118);
  * the name links keep a row listed and change no other answer;
  * through the coordinator's own polls: a device with only an alert keeps
    its room through a quiet spell, and its move is sent.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import merge_guard as MG
from custom_components.padspan_ha.alert_store import AlertStore
from custom_components.padspan_ha.const import (
    DATA_ALERTS,
    DATA_CALIBRATION,
    DATA_DEVICE_REGISTRY,
    DATA_HOUSE3D,
    DATA_LABEL_LINKS,
    DATA_MODEL,
    DATA_OBJECTS,
    DATA_SETTINGS,
    DOMAIN,
)
from custom_components.padspan_ha.guest_tags import DATA_GUESTS
from custom_components.padspan_ha.label_follow import LabelLinks
from custom_components.padspan_ha.merge_guard import MergeGuard, kept_keys, looked_after
from custom_components.padspan_ha.vacuum_import import DATA_VACUUM

_PKG = Path(MG.__file__).parent
A, B = "C4:EE:00:00:00:41", "C4:EE:00:00:00:42"
SPELLINGS = (A, A.lower(), f"ble:{A}", f"BLE:{A.lower()}", f" {A} ")


def _store_sites() -> set[str]:
    """Every place PadSpan makes a Store, as "file.py:<its key>"."""
    sites = set()
    for path in sorted(_PKG.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and len(node.args) >= 3:
                f = node.func
                if (f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None) == "Store":
                    sites.add(f"{path.relative_to(_PKG).as_posix()}:{ast.unparse(node.args[2])}")
    return sites


def test_every_store_padspan_saves_is_read_by_the_answer_or_says_why_not() -> None:
    """A store added later that can name a device is either read (KEEPERS,
    LOOKED_UP, SHOWN_ONLY) or listed in NOT_READ with why. Each once."""
    lists = [{s for _read, stores in MG.KEEPERS for s in stores}, set(MG.LOOKED_UP), set(MG.SHOWN_ONLY),
             set(MG.NOT_READ)]
    named = set().union(*lists)
    assert sum(len(x) for x in lists) == len(named), "a store in two lists"
    sites = _store_sites()
    assert len(sites) > 30
    assert sites - named == set(), "a new Store: read it in merge_guard.KEEPERS, or say in NOT_READ why not"
    assert named - sites == set(), "listed in merge_guard but no longer made anywhere"
    assert all(why.strip() for why in MG.NOT_READ.values())


# ── Each store keeps the device it names ─────────────────────────────────────

def _house(**dom) -> NS:
    settings: dict = {}
    base = {
        DATA_SETTINGS: NS(data=settings),
        DATA_OBJECTS: NS(get=lambda k: None, all=dict),
        DATA_DEVICE_REGISTRY: NS(resolve=lambda k: None, get=lambda p: None, index_keys=list),
        DATA_CALIBRATION: NS(data={"points": []}),
        DATA_MODEL: NS(beacon_positions_m=dict),
    }
    base.update(dom)
    return NS(data={DOMAIN: base})


def _settings(**data) -> dict:
    return {DATA_SETTINGS: NS(data=data)}


def _alerts(data: dict) -> dict:
    store = AlertStore.__new__(AlertStore)
    store.data = data
    return {DATA_ALERTS: store}


# One way each store names a device, and the KEYED_SETTINGS each in the shape it is saved in.
CASES = {
    MG._pins: lambda k: {DATA_MODEL: NS(beacon_positions_m=lambda: {k: {"x_m": 1.0, "y_m": 1.0}})},
    MG._calibration_points: lambda k: {DATA_CALIBRATION: NS(data={"points": [{"id": "cp", "device_id": k}]})},
    MG._settings: lambda k: _settings(followed_addrs=[k]),
    MG._alerts: lambda k: _alerts({k: {"on_room_change": True, "notify_service": "notify.x"}}),
    MG._robovac_tags: lambda k: {DATA_VACUUM: NS(data={"walker": {"tag": k}})},
    MG._guest_tags: lambda k: {DATA_GUESTS: NS(data={"tags": {"ps_g": {"pid": "ps_g", "key": k, "keys": [k]}}})},
    MG._looks_3d: lambda k: {DATA_HOUSE3D: NS(data={"devices": {k: {"recipe": {"kind": "puck"}}}})},
}
KEYED = {
    "atlas_3d_carries": lambda k: {"person.someone": [k]},
    "atlas_3d_director_people": lambda k: [{"key": f"beacon:{k}", "rooms": []}],
    "beacon_group_overrides": lambda k: {k: "model_x"},
    "beacon_tune_disabled": lambda k: [k],
    "device_heights": lambda k: {k: "floor"},
    "locate_self_key": lambda k: k,
    "padspan_automations": lambda k: [{"trigger": "enter", "device_key": k, "device_label": "", "enabled": True}],
    "parked_things": lambda k: {k: ""},
    "room_tag_map": lambda k: {"Kitchen": [k]},
}
_ALL = [*((r.__name__, make) for r, make in CASES.items()),
        *((f"settings.{n}", (lambda n, make: lambda k: _settings(**{n: make(k)}))(n, make)) for n, make in KEYED.items())]


def test_every_store_read_has_a_case_here() -> None:
    assert set(CASES) == {read for read, _stores in MG.KEEPERS}
    assert set(KEYED) == set(MG.KEYED_SETTINGS)


@pytest.mark.parametrize("name,make", _ALL, ids=[n for n, _m in _ALL])
@pytest.mark.parametrize("spelling", SPELLINGS)
def test_a_store_that_names_a_device_keeps_it_however_its_id_is_written(name, make, spelling) -> None:
    hass = _house(**make(spelling))
    obj, other = {"key": f"ble:{A}", "address": A}, {"key": f"ble:{B}", "address": B}
    guard = MergeGuard(hass)
    assert guard.ready
    assert guard.looks_after(obj) and guard.keeps_listed(obj)
    assert not guard.looks_after(other) and not guard.keeps_listed(other)
    # By any of its ids (an address it had before).
    assert guard.looks_after({"key": f"ble:{B}", "address": B, "all_addresses": [B, A]})
    # The coordinator's and Lost & Found's form of it.
    assert looked_after(obj, kept_keys(hass)) and not looked_after(other, kept_keys(hass))


@pytest.mark.parametrize("name,make", _ALL, ids=[n for n, _m in _ALL])
def test_a_builds_copy_holds_the_answer_after_the_stores_are_gone(name, make) -> None:
    """MergeGuard.frozen reads every store on the loop, once (#118): the
    build asks off the loop, after a store may have changed or gone."""
    hass = _house(**make(A))
    guard = MergeGuard.frozen(hass, hass.data[DOMAIN][DATA_OBJECTS], hass.data[DOMAIN][DATA_DEVICE_REGISTRY])
    hass.data[DOMAIN] = {}
    assert guard.looks_after({"key": f"ble:{A}", "address": A})
    assert not guard.looks_after({"key": f"ble:{B}", "address": B})


def test_an_alert_by_padspan_id_keeps_the_device_that_id_is() -> None:
    guard = MergeGuard(_house(**_alerts({"OTHER": {"on_room_change": True, "padspan_id": "ps_000000000007"}})))
    assert guard.looks_after({"key": f"ble:{A}", "address": A, "canonical_id": "ps_000000000007"})


def test_a_store_still_loading_names_nothing_and_breaks_nothing() -> None:
    """The stores loaded on first use (guest tags, Live Aboard, a robovac)
    and ones of an odd shape: nothing named, no error."""
    odd = {DATA_ALERTS: NS(data=None), DATA_VACUUM: None, DATA_GUESTS: NS(data={}), DATA_HOUSE3D: NS(data=[]),
           DATA_LABEL_LINKS: MagicMock()}
    guard = MergeGuard(_house(**odd))
    assert not guard.looks_after({"key": f"ble:{A}", "address": A})
    assert kept_keys(MagicMock(data={})) == frozenset() and kept_keys(None) == frozenset()


def test_until_the_four_stores_have_loaded_everything_is_someones() -> None:
    hass = _house(**_alerts({A: {}}))
    del hass.data[DOMAIN][DATA_CALIBRATION]
    guard = MergeGuard(hass)
    assert not guard.ready and guard.looks_after({"key": f"ble:{B}", "address": B})
    # The history's caps let strangers go meanwhile, and keep what is known.
    assert looked_after({"key": f"ble:{A}", "address": A}, guard.listed)
    assert not looked_after({"key": f"ble:{B}", "address": B}, guard.listed)


def test_a_name_link_keeps_its_row_listed_and_changes_no_other_answer() -> None:
    """label_follow.py: a link is on screen only. It keeps the row it shows a
    name on in the update and the history (keeps_listed, listed); the
    merges, the coordinator and Lost & Found do not see it."""
    links = LabelLinks()
    links.links[A] = {"path": [{"a": B, "by": "you", "ts": 1.0}]}
    links.asks["C4:EE:00:00:00:43"] = {"a": "C4:EE:00:00:00:44", "why": "late", "ts": 1.0}
    hass = _house(**{DATA_LABEL_LINKS: links})
    guard = MergeGuard.frozen(hass, hass.data[DOMAIN][DATA_OBJECTS], hass.data[DOMAIN][DATA_DEVICE_REGISTRY])
    for a in (A, B, "C4:EE:00:00:00:43", "C4:EE:00:00:00:44"):
        row = {"key": f"ble:{a}", "address": a}
        assert guard.keeps_listed(row) and looked_after(row, guard.listed), a
        assert not guard.looks_after(row) and not looked_after(row, kept_keys(hass)), a
    assert not guard.keeps_listed({"key": "ble:C4:EE:00:00:00:45", "address": "C4:EE:00:00:00:45"})


def test_shared_beacons_moves_the_same_settings_the_answer_reads() -> None:
    from custom_components.padspan_ha import shared_beacons
    assert shared_beacons._KEYED_SETTINGS is MG.KEYED_SETTINGS


# ── Through the coordinator's own polls ──────────────────────────────────────

@pytest.mark.parametrize("away_m,quiet_s", [
    (5, 180.0),            # past the 60 s background age, not away: any house
    (30, 16 * 60.0),       # past the big crowd's 15 minutes, with a longer away time
])
def test_a_device_with_only_an_alert_keeps_its_room_through_a_quiet_spell_and_its_move_is_sent(away_m, quiet_s):
    """Nobody named or followed it; a room-change alert was set in Manage. It
    sits in the Office, goes quiet, and is next heard on the Landing. Its
    state was let go as a stranger's after a minute, so the move came from
    no room and sent nothing."""
    from tests.test_poll_room_and_presence_fixes import POLL_S, RADIOS, TAG, _House
    h = _House()
    try:
        dom = h.coord.hass.data[DOMAIN]
        dom[DATA_SETTINGS].data["away_timeout_m"] = away_m
        dom.update(_alerts({TAG: {"on_room_change": True, "notify_service": "notify.mobile_app_phone"}}))
        h.coord.hass.services.async_services.return_value = {"notify": {"mobile_app_phone": True}}
        h.coord.hass.services.async_call = AsyncMock()

        def poll(age: float, heard: dict | None = None) -> None:
            h.clock.t = h.n * POLL_S
            h.n += 1
            ads = [{"address": TAG, "source": s, "rssi": r, "age_s": 1.0, "last_seen": f"advert {h.n} {s}"}
                   for s, r in (heard or {}).items()]
            h._snap[0] = {"objects": {"list": [{"key": TAG, "address": TAG, "kind": "ble", "name": "", "age_s": age}]},
                          "ble": {"advertisements": ads, "radios": RADIOS}}
            h._loop.run_until_complete(h.coord._async_update_data())

        for _ in range(8):
            poll(1.0, {"office": -60, "landing": -88})
        assert h.coord._confirmed_room[TAG] == "Office"
        for n in range(3):
            poll(quiet_s + n * POLL_S)
        for _ in range(8):
            poll(1.0, {"landing": -55})
        sent = [c.args[2]["message"] for c in h.coord.hass.services.async_call.call_args_list]
        assert sent == [f"{TAG} moved from Office to Landing"], sent
    finally:
        h.close()
