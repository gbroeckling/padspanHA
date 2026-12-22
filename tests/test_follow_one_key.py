# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One Follow or Unfollow changes one key of the list the server holds.

The panel read settings.followed_addrs once per page and sent its whole copy
back with every Follow, Unfollow and Delete: a device followed from another
screen (the owner keeps a desktop, a wall screen and phones open) was missing
on an open screen and dropped from the server by that screen's next click.
Now a click sends follow_add or follow_remove with its one key, and
padspan_ha/settings_set merges it into the list as it is when it saves.
"""

from __future__ import annotations

import asyncio
from typing import Any

from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_OBJECTS, DOMAIN
from tests import golden_settings as gs

_A, _B, _C = "C0:FF:EE:00:00:01", "C0:FF:EE:00:00:02", "IBEACON:E2C56DB5:5:6"


def send(message: dict[str, Any], start: dict[str, Any], during=None, admin: bool = True,
         as_shown: bool = False) -> dict[str, Any]:
    """Send one message in the stand-in house; `during(st)` runs while the
    command waits on its follow step (another screen's save landing then).
    `as_shown`: the keys as the caller's screen has them (with Enhanced
    security on, a non-admin's screen has stand-ins, ws_common.trimmed_for)."""
    box: dict[str, list[str]] = {"effects": []}
    with gs._watched(box):
        hass, conn, st, (written, sent) = gs._house(start, admin, box["effects"])
        if during is not None:
            objs = hass.data[DOMAIN][DATA_OBJECTS]
            labelled = objs.async_set

            async def _label(key, label):
                during(st)
                await labelled(key, label)
            objs.async_set = _label
        loop = asyncio.new_event_loop()
        if as_shown:
            from custom_components.padspan_ha.ws_common import trimmed_for  # noqa: PLC0415
            message = loop.run_until_complete(trimmed_for(hass, conn, message))
        ok, msg = gs._through_schema(message)
        assert ok, f"the schema refuses {message!r}"
        try:
            loop.run_until_complete(WS.ws_settings_set(hass, conn, msg))
        finally:
            loop.close()
    return {"error": sent["error"], "written": written, "effects": box["effects"], "data": st.data}


def test_a_follow_joins_the_list_held_and_keeps_every_other_key() -> None:
    got = send({"follow_add": [_A.lower()]}, {"followed_addrs": [_B, _C]})
    assert got["error"] is None
    assert got["data"]["followed_addrs"] == [_B, _C, _A]
    assert f"object labelled: {_A} = 'Tile'" in got["effects"]


def test_an_unfollow_takes_out_its_key_only() -> None:
    got = send({"follow_remove": [_B.lower()]}, {"followed_addrs": [_A, _B, _C]})
    assert got["data"]["followed_addrs"] == [_A, _C]
    assert f"object state cleared: {_B}" in got["effects"]


def test_a_full_list_keeps_every_key_and_takes_no_more() -> None:
    """The merged list holds to the limit a whole list sent is held to (ws_common.SETTINGS_LIST_MAX)."""
    full = [f"D0:0D:00:{i // 65536:02X}:{i // 256 % 256:02X}:{i % 256:02X}" for i in range(WS.SETTINGS_LIST_MAX)]
    assert _A not in full
    got = send({"follow_add": [_A]}, {"followed_addrs": full})
    assert got["error"] is None
    assert got["data"]["followed_addrs"] == full
    got = send({"follow_remove": [full[0]], "follow_add": [_A]}, {"followed_addrs": full})
    assert got["data"]["followed_addrs"] == full[1:] + [_A]


def test_following_one_already_followed_changes_nothing() -> None:
    got = send({"follow_add": [_A]}, {"followed_addrs": [_A, _B]})
    assert got["data"]["followed_addrs"] == [_A, _B]
    assert not [e for e in got["effects"] if e.startswith(("object labelled", "object state cleared"))]


def test_a_follow_saved_by_another_screen_while_this_one_waits_is_kept() -> None:
    def other_screen(st):
        st.data = {**st.data, "followed_addrs": [*st.data["followed_addrs"], _C]}
    got = send({"follow_add": [_A]}, {"followed_addrs": [_B]}, during=other_screen)
    assert got["data"]["followed_addrs"] == [_B, _C, _A]


def test_a_whole_list_is_still_taken_as_sent() -> None:
    """Older panels (and Manage's reset) send the list: unchanged."""
    got = send({"followed_addrs": [_A.lower()]}, {"followed_addrs": [_B, _C]})
    assert got["data"]["followed_addrs"] == [_A]


def test_anyone_may_follow_with_enhanced_security_on() -> None:
    # The non-admin's screen shows the device's stand-in (Enhanced security's trim): the real key is followed.
    got = send({"follow_add": [_A]}, {"enhanced_security": True}, admin=False, as_shown=True)
    assert got["error"] is None and got["data"]["followed_addrs"] == [_A]
