# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One preset changed in the list as the server holds it NOW (review 2026-12-24, A1 and B1).

The preset bars sent their screen's whole copy of the list, and the server stored it as sent: a screen whose copy was
old (Mapping never reads it again while open) deleted presets another screen had saved, and said "Set ✓". Now the bars
send one preset or one name (padspan_ha/preset_save, padspan_ha/preset_delete), for Whole house presets and the
looks; the server changes its own list and answers with it. A name already saved is replaced only when the caller says
so; a full list refuses a new name instead of dropping the oldest. settings_set takes the whole lists as before (old
cached panels, backups)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_telemetry import _hass

_ON = {"light.kitchen": {"state": "on", "brightness": 120}}


def _house(presets=None, looks=None, secure=None):
    h = _hass()
    d = h.data[DOMAIN][DATA_SETTINGS].data
    d["whole_house_presets"] = list(presets or [])
    d["lights_showcase_presets"] = list(looks or [])
    if secure is not None:
        d["enhanced_security"] = secure
    return h, d


def _conn(admin=True):
    c = MagicMock()
    c.user = SimpleNamespace(is_admin=admin)
    return c


def _call(handler, h, admin=True, **msg):
    c = _conn(admin)
    asyncio.run(handler(h, c, {"id": 1, **msg}))
    return c


def _err(c):
    return c.send_error.call_args.args[1] if c.send_error.call_args else None


def _p(name, n=1):
    return {"name": name, "created_at": 1, "entities": {f"light.l{i}": {"state": "on"} for i in range(n)}}


def test_a_set_keeps_a_preset_another_screen_saved_meanwhile():
    h, d = _house([_p("First")])
    d["whole_house_presets"].append(_p("Movie"))          # saved on another screen after this one last read
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="Night", entities=_ON)
    assert _err(c) is None
    assert [p["name"] for p in d["whole_house_presets"]] == ["First", "Movie", "Night"]
    sent = c.send_result.call_args.args[1]["settings"]["whole_house_presets"]
    assert [p["name"] for p in sent] == ["First", "Movie", "Night"], "the answer carries the list as stored"


def test_a_delete_takes_out_that_name_only():
    h, d = _house([_p("First"), _p("Movie")])
    c = _call(WS.ws_preset_delete, h, kind="whole_house", name="First")
    assert _err(c) is None and [p["name"] for p in d["whole_house_presets"]] == ["Movie"]
    # Already gone (another screen deleted it): nothing changes, and the answer says what is stored.
    c = _call(WS.ws_preset_delete, h, kind="whole_house", name="First")
    assert _err(c) is None and [p["name"] for p in c.send_result.call_args.args[1]["settings"]["whole_house_presets"]] == ["Movie"]


def test_a_name_already_saved_is_replaced_only_when_asked():
    h, d = _house([_p("Movie", 3)])
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="Movie", entities=_ON)
    assert _err(c) == "preset_exists" and len(d["whole_house_presets"][0]["entities"]) == 3
    c.send_result.assert_not_called()
    c = _call(WS.ws_preset_save, h, kind="whole_house", name=" Movie ", entities=_ON, replace=True)
    assert _err(c) is None
    assert [list(p["entities"]) for p in d["whole_house_presets"]] == [["light.kitchen"]]


def test_a_full_list_refuses_a_new_name_and_keeps_every_preset():
    full = [_p(f"P{i}") for i in range(WS._WHP_MAX_PRESETS)]
    h, d = _house(full)
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="One more", entities=_ON)
    assert _err(c) == "presets_full"
    assert c.send_error.call_args.kwargs["message"] == "20 presets are saved; delete one first"
    assert [p["name"] for p in d["whole_house_presets"]] == [p["name"] for p in full]
    # Replacing one of them is still fine.
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="P0", entities=_ON, replace=True)
    assert _err(c) is None and len(d["whole_house_presets"]) == WS._WHP_MAX_PRESETS


def test_a_preset_with_nothing_storable_is_refused_and_changes_nothing():
    h, d = _house([_p("Movie")])
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="Movie", entities={"lock.door": {"state": "on"}}, replace=True)
    assert _err(c) == "invalid" and [p["name"] for p in d["whole_house_presets"]] == ["Movie"]
    assert len(d["whole_house_presets"][0]["entities"]) == 1


def test_the_vacation_entry_s_value_is_not_a_name():
    h, d = _house()
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="__vacation__", entities=_ON)
    assert _err(c) == "invalid" and d["whole_house_presets"] == []


def test_looks_the_same_way_with_their_own_cap():
    look = {"lights_showcase": True, "lights_showcase_theme": "hygge"}
    h, d = _house(looks=[{"name": "Warm", "values": look}])
    d["lights_showcase_presets"].append({"name": "Cool", "values": look})
    c = _call(WS.ws_preset_save, h, kind="look", name="Night", values=look)
    assert _err(c) is None and [p["name"] for p in d["lights_showcase_presets"]] == ["Warm", "Cool", "Night"]
    assert _err(_call(WS.ws_preset_save, h, kind="look", name="Warm", values=look)) == "preset_exists"
    c = _call(WS.ws_preset_delete, h, kind="look", name="Cool")
    assert _err(c) is None and [p["name"] for p in d["lights_showcase_presets"]] == ["Warm", "Night"]
    h, d = _house(looks=[{"name": f"L{i}", "values": look} for i in range(50)])
    c = _call(WS.ws_preset_save, h, kind="look", name="One more", values=look)
    assert _err(c) == "presets_full" and c.send_error.call_args.kwargs["message"] == "50 presets are saved; delete one first"
    assert len(d["lights_showcase_presets"]) == 50


@pytest.mark.parametrize("handler,msg", [(WS.ws_preset_save, {"kind": "whole_house", "name": "Movie", "entities": _ON}),
                                         (WS.ws_preset_delete, {"kind": "whole_house", "name": "First"})])
def test_who_may_call_them_is_who_may_set_these_keys(handler, msg):
    """As settings_set for these keys: anyone with Enhanced security off, an administrator only with it on."""
    for secure, admin, refused in ((None, False, False), (False, False, False), (True, False, True), (True, True, False)):
        h, d = _house([_p("First")], secure=secure)
        c = _call(handler, h, admin=admin, **msg)
        assert (_err(c) == "admin_only") is refused, (secure, admin)
        changed = [p["name"] for p in d["whole_house_presets"]] != ["First"]
        assert changed is not refused, (secure, admin)


def test_settings_set_takes_the_whole_list_as_before():
    """Old cached panels and backups still send the whole list, and an over-long one keeps the newest 20 as before."""
    h, d = _house([_p("First")])
    _call(WS.ws_settings_set, h, whole_house_presets=[_p(f"P{i}") for i in range(25)])
    assert [p["name"] for p in d["whole_house_presets"]] == [f"P{i}" for i in range(5, 25)]


def test_a_house_with_more_lights_than_a_preset_keeps_saves_the_first_300_and_says_so():
    """The review's B-R2: the command declared 300 entries at most, so a house with more could never Set; settings_set
    kept the first 300. Now the message is taken, the one sanitizer keeps the first 300, and the answer says so."""
    import voluptuous as vol
    many = {f"light.l{i:03d}": {"state": "on"} for i in range(400)}
    schema = vol.Schema({vol.Required("id"): int, **WS.ws_preset_save.ws_schema})
    schema({"id": 1, "type": "padspan_ha/preset_save", "kind": "whole_house", "name": "Big", "entities": many})
    h, d = _house()
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="Big", entities=many)
    assert _err(c) is None
    kept = d["whole_house_presets"][0]["entities"]
    assert list(kept) == list(many)[:WS._WHP_MAX_ENTITIES] == list(WS._sanitize_whole_house_presets([{"name": "Big", "entities": many}])[0]["entities"])
    assert c.send_result.call_args.args[1]["trimmed"] == {"kept": 300, "of": 400}
    c = _call(WS.ws_preset_save, h, kind="whole_house", name="Small", entities=_ON)
    assert "trimmed" not in c.send_result.call_args.args[1]
