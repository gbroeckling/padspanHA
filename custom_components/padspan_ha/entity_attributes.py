# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""What PadSpan's own entities carry while Enhanced security is on.

Home Assistant gives every entity's state and attributes to everyone signed in, and to every automation and
dashboard alike, so this is decided for everyone, an administrator too: an administrator still sees all of it in
PadSpan's own screens. With the switch on and the home's choice of it on record (ws_common.entities_hidden: a home
that has it on without anyone choosing it is asked first, and nothing is cut until it answers), an entity's attributes
are cut to the names its class lists with @shown_to_everyone, the ones safe for anyone: where a thing is, when it was
heard, how sure PadSpan is, and names.
Everything else is left out, so an attribute added later stays out until somebody lists it, and
tests/test_entity_attributes_secure.py fails until each one is listed or named as left out. A name "x.y" lets
attribute x through holding only its key y: of a dict, or of each dict in a list; "x.*.y" lets each value of dict
x through holding only its key y (a dict by room, say). An attribute holding dicts is listed by its keys, so a key
added to them later stays out the same way.

The state is never touched (a room, or a distance), and with the switch off every attribute goes out as it always
did, but for a phone's key: none is in any entity's attributes, switch on or off (ws_common.keys_hidden_everywhere,
the rule every answer to someone who is not an administrator goes by). Attributes are worked out again at each write,
so an entity follows the switch at its next update; the owner's press or answer, a restore or a factory reset that
changes whether they are cut writes every PadSpan entity at once (rewrite_if_switched).
"""
from __future__ import annotations

import functools
from typing import Any, Callable

from .const import DOMAIN
from .quiet_errors import note as _quiet_error
from .ws_common import entities_hidden, keys_hidden_everywhere


def shown_to_everyone(*names: str) -> Callable[[Callable[[Any], dict[str, Any]]], Callable[[Any], dict[str, Any]]]:
    """For an entity's extra_state_attributes, under its @property: while entities_hidden, only `names` pass.
    An entity with no Home Assistant to ask is cut too: the switch can't be read, so it is taken as on."""
    allowed = frozenset(names)

    def wrap(fn: Callable[[Any], dict[str, Any]]) -> Callable[[Any], dict[str, Any]]:
        @functools.wraps(fn)
        def attributes(self: Any) -> dict[str, Any]:
            attrs = fn(self)
            hass = getattr(self, "hass", None) or getattr(getattr(self, "coordinator", None), "hass", None)
            if not attrs:
                return attrs
            # A phone's key in no entity, switch on or off: everyone signed in reads them (ws_common's phone-key rule).
            attrs = keys_hidden_everywhere(hass, attrs)
            if hass is not None and not entities_hidden(hass):
                return attrs
            return only(attrs, allowed)
        attributes.shown_to_everyone = allowed   # type: ignore[attr-defined]  # read by the test
        return attributes
    return wrap


def only(attrs: dict[str, Any], allowed: frozenset[str]) -> dict[str, Any]:
    """`attrs` with only the names `allowed` lists (see above); a new dict, `attrs` is left as it is."""
    return _cut(attrs, {tuple(n.split(".")) for n in allowed})


def _cut(value: dict[str, Any], paths: set[tuple[str, ...]]) -> dict[str, Any]:
    """`value`'s keys that `paths` name ("*" any key), each whole when a path ends there, else cut by the rest
    of its paths: a dict as `value` is, a list as each dict in it. Anything else where keys are named is left out."""
    out: dict[str, Any] = {}
    for k, v in value.items():
        rest = {p[1:] for p in paths if p[0] in (k, "*")}
        if not rest:
            continue
        if () in rest:
            out[k] = v
        elif isinstance(v, dict):
            out[k] = _cut(v, rest)
        elif isinstance(v, list):
            out[k] = [_cut(item, rest) for item in v if isinstance(item, dict)]
    return out


def rewrite_if_switched(hass: Any, was_on: bool) -> None:
    """rewrite_all when entities_hidden is no longer `was_on`, as it was before a press in Settings, the one
    question's answer, a restore or a factory reset: each changes what every PadSpan entity shows (a distance sensor
    for one receiver is unavailable while they are hidden), and Home Assistant shows it at once."""
    if entities_hidden(hass) != was_on:
        rewrite_all(hass)


def rewrite_all(hass: Any) -> None:
    """Every PadSpan entity writes its state again, now: the switch was just flipped, and Home Assistant shows
    each one's attributes as they now are at once rather than at its next update."""
    from homeassistant.helpers.entity_platform import async_get_platforms  # noqa: PLC0415
    for platform in async_get_platforms(hass, DOMAIN):
        for entity in list(platform.entities.values()):
            try:
                entity.async_write_ha_state()
            except Exception:  # noqa: BLE001 - this one follows the switch at its next update
                _quiet_error("entity_attributes:rewrite")
