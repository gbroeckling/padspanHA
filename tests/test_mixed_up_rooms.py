# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Rooms that get mixed up (ws_diagnostics.ws_system_critics): flicker, never people walking about their house.

The check read the moves between rooms. Once those counted only real ones (2026-12-14), an ordinary week between a kitchen
and a living room read as a critical fault. It reads the bounces now: shown in the other room for a moment, then straight
back (adaptive_store.record_bounce)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.padspan_ha import ws_diagnostics as WD
from custom_components.padspan_ha.adaptive_store import AdaptiveStore
from custom_components.padspan_ha.const import DATA_ADAPTIVE, DOMAIN


def _mixed(moves, bounces):
    ad = object.__new__(AdaptiveStore)
    ad.data = {"transition_counts": moves, "bounce_counts": bounces}
    ad.hass = None
    hass, conn = SimpleNamespace(data={DOMAIN: {DATA_ADAPTIVE: ad}}, states=SimpleNamespace(get=lambda e: None)), MagicMock()
    fn = WD.ws_system_critics
    asyncio.run(getattr(fn, "__wrapped__", fn)(hass, conn, {"id": 1, "type": "padspan_ha/system_critics"}))
    got = conn.send_result.call_args[0][1]
    return [(c["severity"], c["title"]) for c in got["critics"] if c["category"] == "room_confusion"], got["confusion_matrix"]


WEEK = {"Kitchen": {"Living Room": 70, "Hall": 20}, "Living Room": {"Kitchen": 68, "Bedroom": 14}, "Bedroom": {"Living Room": 15}}


def test_an_ordinary_week_of_walking_about_is_no_fault():
    assert _mixed(WEEK, {}) == ([], [])
    # Somebody fetching something now and then is not one either.
    assert _mixed(WEEK, {"Kitchen": {"Living Room": 25}, "Hall": {"Kitchen": 6}}) == ([], [])


def test_flicker_is():
    critics, rows = _mixed(WEEK, {"Office": {"Living Room": 180}, "Living Room": {"Office": 20}, "Bedroom": {"Hall": 12}})
    assert critics == [("critical", "Living Room and Office get mixed up"), ("warning", "Bedroom and Hall get mixed up")]
    assert [(r["room_a"], r["room_b"], r["count"]) for r in rows] == [("Living Room", "Office", 200), ("Bedroom", "Hall", 12)]


def test_a_bounce_is_kept_apart_from_a_move():
    ad = object.__new__(AdaptiveStore)
    ad.data = {}
    ad.record_bounce("Kitchen", "Hall")
    ad.record_bounce("Kitchen", "Kitchen")
    assert ad.data == {"bounce_counts": {"Kitchen": {"Hall": 1}}}
