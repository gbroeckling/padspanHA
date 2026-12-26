# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A phone's key never reaches a Home Assistant user who is not an administrator, in a real Home Assistant
(ws_common's phone-key rule, the owner's rule).

Every padspan_ha/* command Home Assistant holds is behind the guard (guard_every_command registered it again through
Home Assistant's own registration). Each one is then called over a real websocket by a household member who is not an
administrator, with its smallest valid message, Enhanced security off and on, in a house whose settings hold made-up
keys (a saved key, followed, who carries what, a setting by device) and whose log names one: no reply and no update
holds a key in any spelling. An administrator still reads the keys; a member who saves the followed list as it was
shown keeps every key in it.

The keys are made up at each run and never printed (PYTEST_DONT_REWRITE: a failed assert does not spell out what it
compared); a failure names the command and the spelling.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os

import pytest
from homeassistant.components import websocket_api

from . import commands as CMD
from .conftest import ANSWER_WITHIN_S, DOMAIN

KEYS = [os.urandom(16) for _ in range(3)]
K = [k.hex() for k in KEYS]


def _spellings(raw: bytes) -> dict[str, tuple[str, bool]]:
    out: dict[str, tuple[str, bool]] = {}
    for order, b in (("", raw), ("reversed ", raw[::-1])):
        out[f"{order}hex"] = (b.hex(), True)
        out[f"{order}hex with colons"] = (":".join(b.hex()[i:i + 2] for i in range(0, 32, 2)), True)
        out[f"{order}base64"] = (base64.b64encode(b).decode().rstrip("="), False)
        out[f"{order}base64 url-safe"] = (base64.urlsafe_b64encode(b).decode().rstrip("="), False)
    return out


def leaks(text: str) -> list[str]:
    low = text.lower()
    return sorted({f"key {i} as {name}" for i, raw in enumerate(KEYS) for name, (s, nocase) in _spellings(raw).items()
                   if (s.lower() in low if nocase else s in text)})


async def _house_with_keys(hass, on: bool) -> None:
    await hass.data[DOMAIN]["settings"].async_set(
        enhanced_security=on,
        irk_devices=[{"name": "Alex's phone", "irk_hex": K[0]}],
        followed_addrs=[f"IRK:{K[0].upper()}", f"IRK:{K[1].upper()}"],
        atlas_3d_carries={"person.alex": [f"irk:{K[0]}"]},
        device_heights={f"irk:{K[2]}": "carried"},
        locate_self_key=f"irk:{K[1]}")
    logging.getLogger("custom_components.padspan_ha.private_ble_resolver").warning(
        "No phone heard for irk:%s; Alex's phone is %s", K[2], K[0])
    await hass.async_block_till_done()


async def _ask(client, msg: dict) -> tuple[dict | None, list[dict]]:
    """Home Assistant's reply to one command and every update sent before it: (reply or None, updates)."""
    await client.send_json_auto_id(msg)
    updates: list[dict] = []
    try:
        async with asyncio.timeout(ANSWER_WITHIN_S):
            while True:
                reply = await client.receive_json()
                if reply.get("type") == "result":
                    return reply, updates
                updates.append(reply)
    except TimeoutError:
        return None, updates


def _registered(hass) -> dict:
    return {t[len(CMD.PREFIX):]: v for t, v in hass.data[websocket_api.DOMAIN].items() if t.startswith(CMD.PREFIX)}


async def test_every_command_is_behind_the_guard(hass, padspan):
    registered = _registered(hass)
    assert len(registered) > 300, "too few commands to mean anything"
    outside = sorted(c for c, (handler, _schema) in registered.items() if not getattr(handler, "keys_guarded", False))
    assert not outside, outside


@pytest.mark.parametrize("on", [False, True], ids=["enhanced security off", "enhanced security on"])
async def test_no_command_gives_a_member_a_phone_key(hass, padspan, admin, member, on):
    await _house_with_keys(hass, on)
    found, silent = {}, []
    for command, (_handler, schema) in sorted(_registered(hass).items()):
        reply, updates = await _ask(member, CMD.minimal_message(command, schema))
        if reply is None:
            silent.append(command)
        bad = leaks(json.dumps([reply, *updates]))
        if bad:
            found[command] = bad
    assert not found, found
    assert not silent, f"no answer within {ANSWER_WITHIN_S} s: {silent}"
    # An administrator's answers are what they were: the keys are there.
    reply, _updates = await _ask(admin, {"type": f"{DOMAIN}/settings_get"})
    assert reply["success"] and leaks(json.dumps(reply)), "an administrator no longer reads the keys"


async def test_a_member_saving_the_followed_list_it_was_shown_keeps_every_key(hass, padspan, member):
    await _house_with_keys(hass, False)
    before = list(hass.data[DOMAIN]["settings"].data["followed_addrs"])
    reply, _updates = await _ask(member, {"type": f"{DOMAIN}/settings_get"})
    shown = reply["result"]["settings"]["followed_addrs"]
    assert len(shown) == 2 and all("hidden-" in f.lower() for f in shown) and not leaks(json.dumps(reply))
    reply, _updates = await _ask(member, {"type": f"{DOMAIN}/settings_set", "followed_addrs": shown})
    assert reply["success"], reply.get("error")
    assert hass.data[DOMAIN]["settings"].data["followed_addrs"] == before, "a member's save lost a key"
    # One the house cannot turn back: refused, nothing saved where the key was.
    reply, _updates = await _ask(member, {"type": f"{DOMAIN}/settings_set",
                                          "followed_addrs": ["IRK:hidden-000000000000", *shown]})
    assert not reply["success"] and reply["error"]["code"] == "not_found", reply.get("error")
    assert hass.data[DOMAIN]["settings"].data["followed_addrs"] == before, "a refused save changed the list"


async def test_a_members_later_push_and_refusal_arrive_through_the_real_connection_without_keys(
        hass, padspan, admin, member):
    """Home Assistant's own ActiveConnection (2026.11 and later: slotted, its send_message a method nothing may replace;
    the guard replaced it until 2026-12-25 and every member's answer failed on the owner's 2026.12.2). A refusal
    made by the guard's send_error, a subscription's answer, and its LATER push (an administrator's announcement
    naming a phone by its key) all reach the member, each without a key."""
    await _house_with_keys(hass, False)
    # Screens are off by default: the join is refused, through the guard's send_error.
    reply, _updates = await _ask(member, {"type": f"{DOMAIN}/screens_join", "screen_id": "wall"})
    assert reply is not None, "the member's refusal never came"
    assert reply["success"] is False and reply["error"]["code"] == "screens_off", reply
    reply, _updates = await _ask(admin, {"type": f"{DOMAIN}/settings_set", "screens_remote_enabled": True})
    assert reply is not None and reply["success"], reply
    # The member's subscription, then a push to it later.
    reply, _updates = await _ask(member, {"type": f"{DOMAIN}/screens_join", "screen_id": "wall"})
    assert reply is not None and reply["success"], reply
    join_id = reply["id"]
    reply, _updates = await _ask(admin, {"type": f"{DOMAIN}/screens_command", "cmd": "announce",
                                         "message": f"Alex's phone irk:{K[0]} is home"})
    assert reply is not None and reply["success"], reply
    async with asyncio.timeout(ANSWER_WITHIN_S):
        push = await member.receive_json()
    assert push.get("id") == join_id and push.get("type") == "event", push
    text = json.dumps(push)
    assert not leaks(text), f"the push carried a key: {leaks(text)}"
    assert "hidden-" in text.lower(), "the key's stand-in should stand where the key was"
