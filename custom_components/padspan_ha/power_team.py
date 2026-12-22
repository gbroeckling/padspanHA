# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Power teams: a wall dimmer or switch and the smart bulbs it feeds, as one light.

2026-11-14: colour Zigbee bulbs in sockets fed by a Control4 dimmer.
"They can be off, but when needed they turn on thru control4, wait for boot
up, then do the color shift requirements." A team is one power source (a
light or a switch entity) and its bulbs; Home Assistant gets one light for
it (light.py) and everything goes through that:

  on      the power goes on, FULL (a dimmer never dims smart bulbs: they need
          the whole wave), the bulbs are sent what is wanted again and again
          until each one answers with it (they are starting up and joining
          their network; BOOT_DEADLINE_S at most), then it is ready
  off     the power is cut; the bulbs are told nothing (a bulb told "off"
          could stay dark at the next press of the wall button). Or, with
          `off` "bulbs" (2026-11-21: "when controlling the team with a single
          button press, use hue, but when pressing to get the card, give
          control4 power as an option"), the bulbs are told off and the power
          is left on, so the next on is at once, in the right colour; the
          power is then cut only by hand (the wall, or the card's power row)
  hand    (2026-11-22) a brightness set by hand stops the day leading the
          brightness only, and a colour set by hand the colour only: a hold at
          the wall dimmer at four o'clock no longer keeps four o'clock's colour
          all evening. Both come back at the next turn-on, on Follow the day,
          or `resume` minutes after the last change by hand
  night   between `night.from` and `night.to`, a team switched on (the wall,
          a tap, an automation) comes on in Sleep, not the day's light
  bedtime on its days at its time, a team that is on fades over its minutes
          to Sleep, then stays there or goes off (its own off); the card's
          "Sleep in 30 min" is the same, once
  fade    a turn on or off can carry a fade (`transition`), as long as it
          likes: half an hour from dim and warm is a wake-up light. While a
          long fade runs, the day does not move the light and a bulb partway
          there is not someone's hand
  colour  (2026-12-11, the owner, two uplights on plugs of their own: "Add them
          to the team. Off and on seperately, but color teamed") `colour_only`
          lights share the team's colour and nothing else: while one is on it
          shows the colour the team shows (the day's, a hand's, Sleep's), or
          would come on with, and the day's brightness with
          `colour_brightness`; the team never switches one. The plug or switch
          that feeds it, when there is one, is watched, so its colour is set
          as it comes back on (ColourLight)
  kept    (2026-12-11: "If the lights get a color from the circadian program,
          and something else changes the color, that stays for the day") with
          `keep_colour`, a colour set by hand outlasts an off and an on, and a
          restart of Home Assistant, until the day turns (DAY_TURNS_AT)
  wall    the wall button turning the power on is seen and answered the same
          way; a dimmer held down to a level at the wall is read as "this
          bright", sent to the bulbs, and the dimmer is put back to full
  theirs  (2026-12-21, the owner: a team should "always let someone else's
          off stand") someone else's Home Assistant command that turns one of
          its lights off (an automation's, a script's, a scene's, the app's:
          Manager hears each as it runs, before the light says anything, and
          works out which way it switches each light it reaches) is answered
          then, not taken later for the echo of the team's own send: a team
          whose off is its bulbs' goes off with it, and one that cuts its power
          holds that light off (no send of the team's lights it again) until the
          team is next switched on, or they turn it on. A change Home Assistant
          ran no command for is read as before (in the moments after a send of
          ours it is ours: a bulb starting up says what it shows in pieces);
          so are their on (an automation's on just after the team's own off
          still gives way to that off) and their brightness and colour (an
          automation's own values right after a turn-on give way to the day's
          light)
  day     with `adaptive` on, what is wanted follows the day
          (adaptive_curve.py, adapted from Adaptive Lighting): at each turn
          on, and every ADAPT_EVERY_S while on, with a slow fade. A colour or
          a brightness someone chose stops that until the team is next
          turned on (or its effect is set back to "Adaptive"); the effect
          "Sleep" is one fixed dim, warm setting

Power teams are Advanced smart lighting's (2026-11-25, the owner): PadSpan Pro,
the add-on, or a Bright key (io.licensed). Without it nobody makes, changes or
removes a team (power_teams_set refuses), and a team already made keeps
working as one light; the day (its curve), Sleep (the night light, bedtime,
Sleep in N min) and the wake-up need it too. Without it a team is still one light
(on, off, dimming, its power, each bulb, Try again) and nothing follows the day,
sleeps or wakes: the curve is not applied and no wake-up or bedtime runs,
whatever is stored. Lost while a wake-up or bedtime fades, the lights keep what
they were last sent (a fade already sent runs out on the bulbs), nothing more is
sent for it and nothing turns them off later; back, the day leads again by itself.

The logic (Team) knows no Home Assistant: its `io` is handed in, so tests
drive it with a fake clock. The glue at the bottom (async_setup_power_teams)
is the only part that imports Home Assistant. Teams live in the settings
(`power_teams`), changed only through padspan_ha/power_teams_set. None
exists until someone makes one, and until then nothing here runs.
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable

from . import adaptive_curve as CURVE
from .const import DOMAIN, NOT_LOADED_MESSAGE
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

FULL = 250                 # a dimmer at or over this (of 255) is feeding its bulbs the whole wave
BOOT_DEADLINE_S = 25.0     # bulbs that have not answered by now are said to be missing
BOOT_MIN_S = 8.0           # after a power-on, keep sending this long whatever Home Assistant shows (it may show the last state of a bulb still starting)
RETRY_S = 2.0              # between sends while waiting
SETTLE_S = 2.0             # a dimmer level must hold this long to be a hand on the wall (a ramp passes through levels)
OWN_S = 6.0                # a power change this soon after our own command is ours
ECHO_S = 30.0              # ... and a power-on this soon after our own power-on (nobody presses on what is already on)
ADAPT_EVERY_S = 60
ADAPT_FADE_S = 30
QUIET_S = ADAPT_FADE_S + 10   # a bulb still moving to what we sent is not someone's hand
MAX_BULBS = 16
MAX_COLOUR_ONLY = 16       # lights that share a team's colour and keep their own on and off
DAY_TURNS_AT = 4           # a colour kept for its day is let go at this hour: an evening past midnight is still its day
BLIP_S = 600.0             # a colour-only light out of reach for less than this was never off: it keeps what it was doing
START_KELVIN = 2700        # the white most bulbs start in, at full, when their power comes back
KEEP_WRITE_S = 4           # a colour kept for its day is written this long after it last changed (one dragged on the card changes often)
OFF_MODES = ("power", "bulbs")   # what turning a team off does: cut its power, or turn its bulbs off with the power left on
MAX_FADE_S = 6000                # the longest fade a team passes on (a Zigbee transition is at most 6553.5 s)
# The wake-up (2026-11-21: "a bit of control over using the lights as a morning alarm"): on the chosen days, a team
# that is off comes on at its dimmest and warmest `minutes` before `time` and fades to `brightness` % and `kelvin`
# by then. A team already on is left alone: someone is up.
WAKE_DEFAULT = {"on": False, "time": "06:30", "days": [0, 1, 2, 3, 4], "minutes": 30, "brightness": 100, "kelvin": 4000,
                # 2026-11-22: a time of its own on Saturday and Sunday ("" is the same time), one morning skipped
                # ("YYYY-MM-DD"), and how long its light is kept before the day leads again (0: until turned off).
                "weekend_time": "", "skip": "", "back_after": 60,
                # 2026-12-20, the owner: "the day can be set, and the time, but not the time per day, needed the expanded
                # flexability": each day's own time, Monday first ("" is `time`). clean_wake makes a weekend time
                # stored before them Saturday's and Sunday's own, and keeps `weekend_time` while those two share one.
                "day_times": [""] * 7}
# Bedtime (2026-11-22): on its days at its time, a team that is on fades over `minutes` to Sleep (dim, warm), then
# stays in Sleep or goes off. A team that is off is left off.
BEDTIME_DEFAULT = {"on": False, "time": "22:30", "days": [0, 1, 2, 3, 4, 5, 6], "minutes": 30, "end": "off"}
BEDTIME_MINUTES = (1, 120)
# The night light (2026-11-22): a team switched on between `from` and `to` comes on in Sleep.
NIGHT_DEFAULT = {"on": False, "from": "23:00", "to": "06:00"}
RESUME_MAX_MIN = 1440            # a change by hand kept at most a day before the day leads again (0: until the next on)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WAKE_MINUTES = (1, 90)
WAKE_START = 3                   # of 255: where a wake-up starts, the dimmest a bulb shows steadily
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
EFFECT_ADAPTIVE, EFFECT_SLEEP = "Adaptive", "Sleep"
# The day, Sleep and the wake-up are this add-on's (licence.ADDONS): PadSpan Pro, the add-on, or a Bright key.
ADDON = "lighting"
LIGHTING_CODE = "addon_required"
LIGHTING_MESSAGE = ("Sleep and the day's light need PadSpan Pro or the Advanced smart lighting add-on. Enter a key in "
                    "Settings → Features → PadSpan licence, or get one at https://padspan.traks.ca/#addons")
# Making, changing and removing a team: the add-on's too. A team already made keeps switching without it.
TEAMS_MESSAGE = ("Making and changing power teams needs PadSpan Pro or the Advanced smart lighting add-on. The teams "
                 "already made keep switching. Enter a key in Settings → Features → PadSpan licence, or get one at "
                 "https://padspan.traks.ca/#addons")
SIGNAL_TEAMS = "padspan_ha_power_teams"
# What a light command asks for, by the names Home Assistant gives it (Manager: whose command changed a light, and what of it).
_ASKS = {**dict.fromkeys(("hs_color", "xy_color", "rgb_color", "rgbw_color", "rgbww_color", "color_name", "color_temp",
                          "color_temp_kelvin", "kelvin", "white", "effect", "profile"), "colour"),
         **dict.fromkeys(("brightness", "brightness_pct", "brightness_step", "brightness_step_pct"), "brightness")}


def _switch(service: str, data: Any, st: Any) -> str | None:
    """Which way a light command switches a light that shows `st` now, as Home Assistant runs it (2026.12,
    components/light/services.py and helper.py): "off", "on", or None for a command that is not a switch. A turn_on whose
    brightness comes to 0 (brightness or brightness_pct 0, or a step down from what it shows) is its turn_off; a toggle
    goes the other way from what it shows."""
    on = getattr(st, "state", None) == "on"
    if service == "turn_off":
        return "off"
    if service == "toggle":
        return "off" if on else "on"
    if service != "turn_on":
        return None
    d = data if isinstance(data, dict) else {}

    def num(k: str, whole: bool = False) -> float | None:
        try:
            v = d.get(k)
            if v is None or isinstance(v, bool):
                return None
            return float(int(float(v))) if whole else float(v)    # (as its schema coerces it; a template may make text)
        except (TypeError, ValueError):
            return None
    if num("white", True) == 0:
        return "off"
    bri, step, step_pct = num("brightness", True), num("brightness_step", True), num("brightness_step_pct")
    if num("brightness_pct") is not None:
        bri = round(255 * num("brightness_pct") / 100)
    if step is not None or step_pct is not None:
        shown = _num((getattr(st, "attributes", None) or {}).get("brightness"))
        b = shown if on and shown else 0
        if step is not None:
            bri = b + max(-255, min(255, step))
        else:
            bri = round((round(b / 255 * 100) + max(-100, min(100, step_pct))) / 100 * 255)
    return "off" if bri is not None and max(0, min(255, bri)) == 0 else "on"


def _targets(data: Any) -> list[str]:
    """The entity ids a light command names (one, a list, or a comma list; "all" is every one)."""
    ids = data.get("entity_id") if isinstance(data, dict) else None
    if isinstance(ids, str):
        ids = ids.split(",")
    return [str(e).strip() for e in ids] if isinstance(ids, (list, tuple)) else []


def _reached(hass: Any, data: Any, members: Any) -> set[str]:
    """The team lights (of `members`) a light command reaches: those it names ("all": every one), and those of the
    groups, areas, devices, floors and labels it names, as Home Assistant itself reads a target. Its reading moved
    between versions (helpers.target since 2025; helpers.service before); where neither reads it, what the command
    names."""
    named = set(_targets(data))
    if "all" in named:
        return set(members)
    if isinstance(data, dict) and any(data.get(k) for k in ("entity_id", "area_id", "device_id", "floor_id", "label_id")):
        try:
            try:
                from homeassistant.helpers.target import (  # noqa: PLC0415
                    TargetSelection, async_extract_referenced_entity_ids)
                sel = async_extract_referenced_entity_ids(hass, TargetSelection(data))
            except ImportError:
                from homeassistant.helpers.service import async_extract_referenced_entity_ids  # noqa: PLC0415
                from types import SimpleNamespace  # noqa: PLC0415
                sel = async_extract_referenced_entity_ids(hass, SimpleNamespace(data=data))   # it reads only .data
            named |= set(sel.referenced) | set(sel.indirectly_referenced)
        except Exception as err:  # noqa: BLE001 - Home Assistant could not read it: what the command names
            _quiet_error("power_team:target")
            _LOGGER.debug("Power teams: could not read a light command's target: %s", err)
    return {e for e in named if e in members}


_ENTITY = re.compile(r"^(light|switch)\.[a-z0-9_]+$")
_FALLBACK = {"brightness": 255, "kelvin": 2700}


# ── the stored list ─────────────────────────────────────────────────────────
def sanitize_teams(raw: Any) -> list[dict] | str:
    """The teams as stored, or what is wrong with them, in words."""
    if not isinstance(raw, list):
        return "The teams must be a list"
    out: list[dict] = []
    used: set[str] = set()
    for t in raw:
        if not isinstance(t, dict):
            return "Each team must be an object"
        name = str(t.get("name") or "").strip()[:60]
        power = str(t.get("power") or "")
        bulbs = t.get("bulbs")
        if not name:
            return "Each team needs a name"
        # No power source: lights that always have power (LED strings on their own supply). The team is then its
        # lights alone: on and off are theirs, and one switched from outside takes the others with it.
        if power and not _ENTITY.match(power):
            return f"{name}: choose the wall dimmer or switch that powers the bulbs, or none"
        if not isinstance(bulbs, list) or not bulbs or len(bulbs) > MAX_BULBS:
            return f"{name}: choose 1 to {MAX_BULBS} bulbs"
        bulbs = [str(b) for b in bulbs]
        if any(not b.startswith("light.") or not _ENTITY.match(b) for b in bulbs) or len(set(bulbs)) != len(bulbs):
            return f"{name}: each bulb must be a different light"
        only = _clean_colour_only(t.get("colour_only"))
        if isinstance(only, str):
            return f"{name}: {only}"
        tid = str(t.get("id") or "")
        if not re.match(r"^[a-z0-9]{4,16}$", tid):
            tid = uuid.uuid4().hex[:8]
        if tid in {o["id"] for o in out}:
            return f"{name}: two teams have the same id"
        for e in [*([power] if power else []), *bulbs, *(c["light"] for c in only)]:
            if e in used:
                return f"{name}: {e} is already in a team"
            used.add(e)
        # Turning it off: "power" cuts the power (every team made before 0.38.275 does), "bulbs" turns the bulbs off
        # and leaves the power on. Lights that always have power are only ever switched themselves.
        off = "bulbs" if not power else (t.get("off") if t.get("off") in OFF_MODES else "power")
        resume = _num(t.get("resume"))
        out.append({"id": tid, "name": name, "power": power, "bulbs": bulbs, "off": off,
                    "adaptive": t.get("adaptive") is not False, "curve": CURVE.clean(t.get("curve")),
                    "wake": clean_wake(t.get("wake")), "bedtime": clean_bedtime(t.get("bedtime")),
                    "night": clean_night(t.get("night")),
                    "resume": int(max(0, min(RESUME_MAX_MIN, round(resume)))) if resume is not None else 0,
                    "colour_only": only, "colour_brightness": t.get("colour_brightness") is True,
                    "keep_colour": t.get("keep_colour") is True})
    return out


def _clean_colour_only(raw: Any) -> list[dict[str, str]] | str:
    """A team's colour-only lights as stored ([{"light", "power"}]), or what is wrong with them, in words. `power` is
    the plug or switch that feeds the light ("" when nothing does): watched, never switched, so two lights may share
    one, and it may be anything that is also a team's."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_COLOUR_ONLY or any(not isinstance(c, dict) for c in raw):
        return f"choose at most {MAX_COLOUR_ONLY} lights that share its colour"
    out = [{"light": str(c.get("light") or ""), "power": str(c.get("power") or "")} for c in raw]
    out = list({c["light"]: c for c in reversed(out)}.values())[::-1]      # one light once (a swapped Zigbee copy may name it twice)
    for c in out:
        if not c["light"].startswith("light.") or not _ENTITY.match(c["light"]):
            return "each light that shares its colour must be a light"
        if c["power"] and (not _ENTITY.match(c["power"]) or c["power"] == c["light"]):
            return f"choose the plug or switch that powers {c['light']}, or none"
    return out


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _has_colour(a: dict) -> bool:
    """Can a light with these attributes show a colour, not only whites? (One that does not say is taken to.)"""
    modes = a.get("supported_color_modes")
    return not modes or any(str(getattr(m, "value", m)) in ("hs", "xy", "rgb", "rgbw", "rgbww") for m in modes)


def _hs(v: Any) -> tuple[float, float] | None:
    """A hue and saturation as Home Assistant gives them, or None."""
    ok = isinstance(v, (list, tuple)) and len(v) == 2 and all(_num(x) is not None for x in v)
    return (float(v[0]), float(v[1])) if ok else None


def _within(k: float, a: dict) -> float:
    """The nearest white to `k` a light with these attributes can show: one whose warmest is 2700 K shows 2200 as 2700."""
    return min(max(k, _num(a.get("min_color_temp_kelvin")) or k), _num(a.get("max_color_temp_kelvin")) or k)


def _colour_of(a: dict) -> dict[str, Any] | None:
    """What colour a light with these attributes shows: {"kelvin"} for a white it reads, else {"hs"}, or None."""
    k, hs = _num(a.get("color_temp_kelvin")), _hs(a.get("hs_color"))
    return {"kelvin": int(k)} if k is not None else {"hs": hs} if hs is not None else None


def clean_wake(raw: Any) -> dict[str, Any]:
    """A team's wake-up as stored: every field within its limits, the defaults for what is missing or wrong."""
    w = raw if isinstance(raw, dict) else {}
    out = dict(WAKE_DEFAULT)
    out["on"] = w.get("on") is True
    if isinstance(w.get("time"), str) and _HHMM.match(w["time"]):
        out["time"] = w["time"]
    if isinstance(w.get("days"), list):
        out["days"] = sorted({int(d) for d in w["days"] if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6})
    for k, lo, hi in (("minutes", *WAKE_MINUTES), ("brightness", 1, 100), ("kelvin", 1500, 9000), ("back_after", 0, 720)):
        v = _num(w.get(k))
        if v is not None:
            out[k] = int(max(lo, min(hi, round(v))))
    weekend = w["weekend_time"] if isinstance(w.get("weekend_time"), str) and _HHMM.match(w["weekend_time"]) else ""
    out["skip"] = w["skip"] if isinstance(w.get("skip"), str) and _DATE.match(w["skip"]) else ""
    given = w.get("day_times") if isinstance(w.get("day_times"), list) and len(w["day_times"]) == 7 else [""] * 7
    own = [v if isinstance(v, str) and _HHMM.match(v) else "" for v in given]
    # A weekend time other than the one written below (Saturday's and Sunday's shared time) is from before the days'
    # own times: stored then, or typed into a card from then still open in a tab. Its "Saturday and Sunday at" is both.
    if weekend and not own[5] == own[6] == weekend:
        own[5] = own[6] = weekend
    out["day_times"] = ["" if v == out["time"] else v for v in own]
    # Saturday's and Sunday's time while the two share one: what a PadSpan from before the days' own times reads.
    out["weekend_time"] = out["day_times"][5] if out["day_times"][5] == out["day_times"][6] else ""
    return out


def _days_of(raw: Any, default: list[int]) -> list[int]:
    if not isinstance(raw, list):
        return list(default)
    return sorted({int(d) for d in raw if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6})


def clean_bedtime(raw: Any) -> dict[str, Any]:
    """A team's bedtime as stored, each field within its limits."""
    b = raw if isinstance(raw, dict) else {}
    out = dict(BEDTIME_DEFAULT)
    out["on"] = b.get("on") is True
    if isinstance(b.get("time"), str) and _HHMM.match(b["time"]):
        out["time"] = b["time"]
    out["days"] = _days_of(b.get("days"), BEDTIME_DEFAULT["days"])
    v = _num(b.get("minutes"))
    if v is not None:
        out["minutes"] = int(max(BEDTIME_MINUTES[0], min(BEDTIME_MINUTES[1], round(v))))
    out["end"] = "sleep" if b.get("end") == "sleep" else "off"
    return out


def clean_night(raw: Any) -> dict[str, Any]:
    """A team's night-light hours as stored."""
    n = raw if isinstance(raw, dict) else {}
    out = dict(NIGHT_DEFAULT)
    out["on"] = n.get("on") is True
    for k in ("from", "to"):
        if isinstance(n.get(k), str) and _HHMM.match(n[k]):
            out[k] = n[k]
    return out


def _mins(hhmm: str) -> int:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return hh * 60 + mm


def night_active(night: dict, now: datetime) -> bool:
    """Is `now` (local) inside the night-light hours? They may run past midnight (23:00 to 06:00)."""
    n = clean_night(night)
    if not n["on"]:
        return False
    f, t, m = _mins(n["from"]), _mins(n["to"]), now.hour * 60 + now.minute
    return f <= m < t if f <= t else (m >= f or m < t)


def _wake_time(w: dict, day: Any) -> str:
    """The wake-up's time on that day: the day's own, when it has one (`w` as clean_wake gives it)."""
    return w["day_times"][day.weekday()] or w["time"]


def wake_next(wake: dict, now: datetime) -> tuple[str, str] | None:
    """(day, "HH:MM") of the next wake-up's full light from `now` (local), a skipped one included (the card shows it
    as skipped), or None when it is off or has no days."""
    w = clean_wake(wake)
    if not w["on"] or not w["days"]:
        return None
    for n in range(0, 8):
        day = now.date() + timedelta(days=n)
        if day.weekday() not in w["days"]:
            continue
        hh, mm = (int(x) for x in _wake_time(w, day).split(":"))
        full = datetime.combine(day, datetime.min.time(), now.tzinfo).replace(hour=hh, minute=mm)
        if full > now:
            return day.isoformat(), _wake_time(w, day)
    return None


def bedtime_due(bed: dict, now: datetime) -> tuple[str, float] | None:
    """(the day it belongs to, ISO; the seconds of its fade left) for a bedtime that should be running at `now`, or
    None. Due from its time for its minutes: Home Assistant busy at its start still runs it, over what is left."""
    b = clean_bedtime(bed)
    if not b["on"]:
        return None
    hh, mm = (int(x) for x in b["time"].split(":"))
    for day in (now.date(), now.date() - timedelta(days=1)):    # 23:50 for 30 minutes is still the evening's at 00:05
        if day.weekday() not in b["days"]:
            continue
        start = datetime.combine(day, datetime.min.time(), now.tzinfo).replace(hour=hh, minute=mm)
        end = start + timedelta(minutes=b["minutes"])
        if start <= now < end:
            return day.isoformat(), (end - now).total_seconds()
    return None


def wake_due(wake: dict, now: datetime) -> tuple[str, float] | None:
    """(the day it belongs to, ISO; the seconds left until its full light) for a wake-up that should be running at
    `now`, or None. `now` is local time; a wake-up runs from `minutes` before its `time` until its time, on one of its
    `days` (Monday 0). Due all that while, not only at its start: Home Assistant restarted or busy at the start still
    wakes the room, fading over what is left (the caller runs each day's once)."""
    w = clean_wake(wake)
    if not w["on"]:
        return None
    hh, mm = (int(x) for x in w["time"].split(":"))
    for day in (now.date(), now.date() + timedelta(days=1)):     # a 00:10 alarm starts the evening before
        if day.weekday() not in w["days"] or day.isoformat() == w["skip"]:
            continue
        hh, mm = (int(x) for x in _wake_time(w, day).split(":"))
        full = datetime.combine(day, datetime.min.time(), now.tzinfo).replace(hour=hh, minute=mm)
        if full - timedelta(minutes=w["minutes"]) <= now < full:
            return day.isoformat(), (full - now).total_seconds()
    return None


def _fade(v: Any) -> float | None:
    """A fade in seconds, as a team passes it on: over 0 and at most MAX_FADE_S, else none."""
    f = _num(v)
    return min(float(MAX_FADE_S), f) if f is not None and f > 0 else None


# ── one team ────────────────────────────────────────────────────────────────
class Team:
    """One team's logic. io: call(domain, service, data) (awaited), state(eid)
    → an object with .state and .attributes, or None, sleep(seconds)
    (awaited), now() → seconds, target(curve, sleep) → {"brightness",
    "kelvin"} for this moment, changed() (its light writes its state)."""

    def __init__(self, cfg: dict, io: Any) -> None:
        self.cfg = cfg
        self.io = io
        self.want: dict[str, Any] = dict(_FALLBACK)
        self._manual_at = -1e9         # the last change by hand (a team's `resume` counts from it)
        self.manual_bri = False        # a brightness set by hand: the day no longer leads the brightness
        self.manual_colour = False     # a colour set by hand: the day no longer leads the colour
        self.sleep = False
        self.phase = "off"             # off | starting | ready | failed
        self.missing: list[str] = []
        self._gen = 0
        self._power_cmd_at = -1e9
        self._power_cmd_on = False     # which way our last power command went: only a change that way is its echo
        st = io.state(cfg["power"]) if cfg.get("power") else None
        self._last_power = st.state if st is not None and st.state in ("on", "off") else None   # its last real reading
        self._sent_at = -1e9
        self._quiet_until = -1e9       # a long fade we sent runs until then: the day waits, and what the bulbs show is ours
        self.waking = False            # the light is the wake-up's (its fade, then its brightness and colour)
        self._was_fading = False       # so the light is written again when a long fade ends
        self.woke_day: str | None = None   # the day the last wake-up ran, so it runs once
        self.slept_day: str | None = None  # the day the last bedtime ran, so it runs once
        self.bed_ran_here: str | None = None   # ... and in this run of Home Assistant (a restart mid-bedtime runs it again)
        self._back_at: float | None = None # when a wake-up's light hands back to the day
        self._off_at: float | None = None  # when a bedtime (or Sleep in N min) that ends off turns the team off
        self._dim_seen: tuple[int, float] | None = None
        self._rgb: dict[str, tuple] = {}   # each bulb's colour as it showed it after our last send (lights with no colour temperature to read)
        self._licensed_seen: bool | None = None   # Advanced smart lighting as the last tick saw it (its light is written when it changes)
        self._heard_at = -1e9          # when a bulb was last first heard from (a new one says what it shows in pieces)
        self._colour_day: str | None = None   # the day a colour was set by hand (`keep_colour` keeps it for that day)
        self._whole = False            # that colour is the team's: set on its light, or on most of its bulbs, not on one alone
        self._told = False             # its bulbs were sent a look since this team was made: until then `want` is nobody's
        self.colour_only: list[ColourLight] = []   # the lights that share its colour and keep their own on and off
        self._held: dict[str, bool] = {}   # lights someone else turned off that it cuts the power of: never lit by its sends
        #                                   (heard; the value: a send was held back, counted once)
        self._their_off = False        # its off now under way is someone else's (heard): their on stops it
        self._off_task: Any = None     # that off, as it runs (a reference kept)
        self._their_on: dict[str, float] = {}   # a light whose on stopped their own off: when (its report is theirs)
        self._sent_to: dict[str, float] = {}    # when each light was last sent anything by the team

    _HEARS = ("ready",)                # the phases in which a change that is not ours is a hand's
    _GUARDED = True                    # its sends never light a bulb while it is off, or one held off (_call)

    @property
    def _cares(self) -> bool:
        """Does it matter here whose colour the bulbs show? (Lights share it, or it is kept for its day.)"""
        return bool(self.cfg.get("keep_colour") or self.colour_only)

    # what Home Assistant shows
    @property
    def licensed(self) -> bool:
        """Advanced smart lighting here (PadSpan Pro, the add-on, or a Bright key): the day, Sleep and the wake-up.
        An io that doesn't say (the tests' own, before the add-on) has it."""
        fn = getattr(self.io, "licensed", None)
        return True if fn is None else bool(fn())

    @property
    def adaptive(self) -> bool:
        """Does the day lead this team? Its own switch (`adaptive`), and only with Advanced smart lighting."""
        return bool(self.cfg.get("adaptive")) and self.licensed

    @property
    def powerless(self) -> bool:
        """No power source: its lights always have power, and on and off are theirs."""
        return not self.cfg.get("power")

    @property
    def by_bulbs(self) -> bool:
        """On and off are the bulbs' own: lights that always have power, or a team whose off leaves the power on."""
        return self.powerless or self.cfg.get("off") == "bulbs"

    def _power(self) -> Any:
        return None if self.powerless else self.io.state(self.cfg["power"])

    def _powered(self) -> bool:
        """Do the bulbs have power now? (Always, with no power source.)"""
        if self.powerless:
            return True
        st = self._power()
        return bool(st and st.state == "on")

    def _power_cut(self) -> bool:
        """Does the power source read off? (Out of reach is not off: the bulbs may well have power.)"""
        st = self._power()
        return bool(st is not None and st.state == "off")

    def _quiet(self, now: float) -> bool:
        """Is what the bulbs show still ours (just sent, or a long fade still running)?"""
        return now - self._sent_at < QUIET_S or now < self._quiet_until or now - self._heard_at < QUIET_S

    def _bulb_on(self, eid: str) -> bool:
        st = self.io.state(eid)
        return bool(st and st.state == "on")

    @property
    def is_on(self) -> bool:
        if self.by_bulbs:
            st = self._power()
            if st is not None and st.state == "off":
                return False                           # no power, nothing lit (Zigbee2MQTT goes on showing a cut bulb's last state)
            return self.phase == "starting" or any(self._bulb_on(b) for b in self.cfg["bulbs"])
        st = self._power()
        return bool(st and st.state == "on")

    @property
    def manual(self) -> bool:
        """Is anything set by hand (the brightness, the colour, or both)?"""
        return self.manual_bri or self.manual_colour

    @manual.setter
    def manual(self, v: bool) -> None:
        self.manual_bri = self.manual_colour = bool(v)
        self._colour_day, self._whole = None, False
        if v:
            self._manual_at = self.io.now()

    def _hand(self, bri: bool = False, colour: bool = False) -> None:
        """A change by hand to the brightness, the colour, or both: the day stops leading that one."""
        if bri:
            self.manual_bri = True
        if colour:
            self.manual_colour = True
            self._colour_day = self._day()
        if bri or colour:
            self._manual_at = self.io.now()

    # a colour set by hand, kept for its day (`keep_colour`)
    def _day(self) -> str | None:
        """Today (it turns at DAY_TURNS_AT), or None with no local clock to ask."""
        clock = getattr(self.io, "local", None)
        return (clock() - timedelta(hours=DAY_TURNS_AT)).date().isoformat() if clock is not None else None

    def _kept_today(self) -> bool:
        """Is there a colour a hand gave the team today, to be kept? (The wake-up's own colour is nobody's hand: it has
        no day. One set on a single bulb is not the team's: the others never showed it.)"""
        return bool(self.cfg.get("keep_colour") and self.adaptive and self.manual_colour and self._whole
                    and self._colour_day and self._colour_day == self._day())

    def _let_go(self) -> None:
        """Off: what a hand set ends here and the next turn-on is the day's, but for a colour kept for its day."""
        if self._kept_today():
            self.manual_bri = False
        else:
            self.manual = False

    def _shows(self, eid: str, c: dict) -> bool:
        """Does this bulb show that colour ({"kelvin"} or {"hs"})? As near as bulbs of different makes come to it."""
        a = getattr(self.io.state(eid), "attributes", None) or {}
        if c.get("hs") is not None:
            hs = _hs(a.get("hs_color"))
            if hs is None:
                return False
            turn = abs(hs[0] - c["hs"][0]) % 360
            return abs(hs[1] - c["hs"][1]) <= 15 and (min(turn, 360 - turn) <= 15 or max(hs[1], c["hs"][1]) < 20)   # near white, any hue is the same
        k = _num(a.get("color_temp_kelvin"))
        return k is not None and c.get("kelvin") is not None and abs(k - _within(c["kelvin"], a)) <= 300

    def _mostly(self, c: dict) -> bool:
        """Do most of the bulbs that are on show that colour? (Of those that can: a white bulb never shows a red.)"""
        on = [b for b in self.cfg["bulbs"] if self._bulb_on(b)
              and (c.get("hs") is None or _has_colour(getattr(self.io.state(b), "attributes", None) or {}))]
        return bool(on) and 2 * sum(self._shows(b, c) for b in on) > len(on)

    def _set_colour(self, c: dict) -> None:
        for k in ("hs", "kelvin"):
            self.want.pop(k, None)
        self.want.update({k: c[k] for k in ("hs", "kelvin") if c.get(k) is not None})

    @property
    def key(self) -> str:
        return str(self.cfg.get("id") or "")

    def kept(self) -> dict[str, dict]:
        """{its key: the colour kept for its day}, its colour-only lights' too, as the settings store them."""
        out: dict[str, dict] = {}
        for t in (self, *self.colour_only):
            if t._kept_today():
                hs, k = t.want.get("hs"), t.want.get("kelvin")
                if hs is not None or k is not None:
                    out[t.key] = {"day": t._colour_day, **({"hs": [round(float(x), 2) for x in hs]} if hs is not None else {"kelvin": int(k)})}
        return out

    def restore(self, kept: Any) -> None:
        """After a restart of Home Assistant: the colour a hand set earlier the same day."""
        if not isinstance(kept, dict) or not self.cfg.get("keep_colour") or not kept.get("day") or kept["day"] != self._day():
            return
        hs, k = _hs(kept.get("hs")), _num(kept.get("kelvin"))
        if hs is None and k is None:
            return
        self._set_colour({"hs": hs} if hs is not None else {"kelvin": int(k)})
        self.manual_colour, self._whole, self._colour_day = True, True, kept["day"]

    def _night(self) -> bool:
        """Is it the team's night-light hours now (local time)?"""
        clock = getattr(self.io, "local", None)
        return bool(self.adaptive and clock is not None and night_active(self.cfg.get("night") or {}, clock()))

    def _merged(self) -> dict[str, Any]:
        """What is wanted now: the day's light, with whatever was set by hand kept."""
        t = self._target()
        if self.sleep:
            return t
        if self.manual_bri and "brightness" in t:
            t["brightness"] = int(self.want.get("brightness") or t["brightness"])
        if self.manual_colour:
            if self.want.get("hs") is not None:
                t["hs"] = self.want["hs"]
                t.pop("kelvin", None)
            elif self.want.get("kelvin") is not None:
                t["kelvin"] = int(self.want["kelvin"])
        return t

    @property
    def brightness_follows(self) -> bool:
        """Does the day lead its brightness now?"""
        return bool(self.adaptive and not self.sleep and not self.manual_bri)

    @property
    def fading(self) -> bool:
        """Is a long fade (a wake-up) still running?"""
        return self.io.now() < self._quiet_until

    @property
    def effect(self) -> str | None:
        if self.sleep:
            return EFFECT_SLEEP
        # The day leads the colour: it is the team's Adaptive (its brightness may be one set by hand).
        return EFFECT_ADAPTIVE if self.adaptive and not self.manual_colour else None

    def _follows(self) -> bool:
        """Does the day (or Sleep) lead anything: the brightness, the colour, or both?"""
        return self.sleep or (self.adaptive and not (self.manual_bri and self.manual_colour))

    def _target(self) -> dict[str, Any]:
        t = self.io.target(self.cfg.get("curve"), self.sleep)
        return {"brightness": int(t["brightness"]), "kelvin": int(t["kelvin"])}

    def look(self, sleep: bool) -> dict[str, Any]:
        """What its colour-only lights show: the team's colour now (a hand's, Sleep's, or the day's; off, the one it
        would come on with) and, with `colour_brightness`, the day's brightness. Its own brightness set by hand is its
        own. A team that does not follow the day shares the colour it was last given, and none until it has been."""
        if not self.adaptive and not self._told:
            return {}
        t = self.io.target(self.cfg.get("curve"), sleep)
        out: dict[str, Any] = {"kelvin": int(t["kelvin"])}
        hand = self.manual_colour and (self._whole or self.waking or self._mostly(self.want))   # not one bulb's own colour
        if not sleep and (hand or not self.adaptive):
            out = {k: self.want[k] for k in ("hs", "kelvin") if self.want.get(k) is not None} or out
        if self.cfg.get("colour_brightness") and self.adaptive:
            out["brightness"] = int(t["brightness"])
        return out

    @staticmethod
    def _alike(a: dict, b: dict) -> bool:
        """The same light, near enough that there is nothing to send?"""
        ba, bb = a.get("brightness"), b.get("brightness")
        if (ba is None) != (bb is None) or (ba is not None and abs(ba - bb) >= 3):
            return False
        if a.get("hs") is not None or b.get("hs") is not None:
            return a.get("hs") == b.get("hs")
        return abs((a.get("kelvin") or 0) - (b.get("kelvin") or 0)) < 25

    # ── commands ──
    async def turn_on(self, *, brightness: int | None = None, kelvin: int | None = None,
                      hs: tuple[float, float] | None = None, effect: str | None = None,
                      transition: float | None = None) -> None:
        was_on = self.is_on
        powered = self._powered()
        chosen = brightness is not None or kelvin is not None or hs is not None
        if was_on and not chosen and effect is None and transition is None:
            # On already, and nothing asked for (a presence rule, Try again): what it shows is sent again, a fade
            # running goes on over what is left of it, and a bedtime's off or a wake-up's hand-back still comes.
            if self._follows() and not self.fading:
                self.want = self._merged()
            left = self._quiet_until - QUIET_S - self.io.now() if self.fading else 0
            await self._go(boot=not powered, fade=left if left > 1 else None)
            return
        self.waking, self._back_at, self._off_at = False, None, None
        if effect in (EFFECT_SLEEP, EFFECT_ADAPTIVE) and not self.licensed:
            effect = None                              # the day and Sleep are Advanced smart lighting's: a plain on
        if effect == EFFECT_SLEEP:
            self.sleep, self.manual = True, False
        elif effect == EFFECT_ADAPTIVE:
            self.sleep, self.manual = False, False
        if not was_on and not chosen and effect is None and self._night():
            self.sleep, self.manual = True, False       # the night light: Sleep, not the day's light
        if chosen:
            self.sleep = False
            if not was_on and self.adaptive:
                self.want = self._merged() if self._kept_today() else self._target()   # what was not chosen is the day's (or the colour kept for today)
            if brightness is not None:
                self.want["brightness"] = max(1, min(255, int(brightness)))
            if kelvin is not None:
                self.want["kelvin"] = int(kelvin)
                self.want.pop("hs", None)
            if hs is not None:
                self.want["hs"] = (float(hs[0]), float(hs[1]))
                self.want.pop("kelvin", None)
            # Each channel by itself: a brightness set leaves the colour to the day, and a colour the brightness.
            self._hand(bri=brightness is not None, colour=kelvin is not None or hs is not None)
            self._whole = self._whole or kelvin is not None or hs is not None
        elif self._follows():
            self.want = self._merged()
        # Only bulbs that had no power have anything to start (lights that always have power, and bulbs left on
        # their power by an off of their own, answer at once).
        await self._go(boot=not powered, fade=_fade(transition), chosen=kelvin is not None or hs is not None or effect is not None)

    async def wake(self, fade_s: float | None = None) -> bool:
        """The morning alarm: a team that is off comes on at its dimmest and warmest and fades over the wake-up's
        minutes to its brightness and colour, which it then keeps (as one chosen by hand) until turned off or set
        back to the day (or `back_after` minutes after its full light). A team already on is left alone, unless it was
        left in Sleep: then it fades up from there. True when it ran."""
        if not self.licensed:
            return False                               # the wake-up is Advanced smart lighting's
        lit = self.is_on
        if lit and not self.sleep:
            return False
        w = clean_wake(self.cfg.get("wake"))
        c = CURVE.clean(self.cfg.get("curve"))
        self.sleep, self.manual = False, True
        self._off_at = None
        if not lit:
            self.want = {"brightness": WAKE_START, "kelvin": c["sleep_kelvin"]}
            await self._go(boot=not self._powered())
            if (self.phase not in ("ready", "failed") or not self.manual or self.sleep or self.want.get("brightness") != WAKE_START
                    or not self.licensed):
                return False                           # turned off, switched or set by someone, or the licence gone, while it started
        self.want = {"brightness": max(1, round(w["brightness"] * 255 / 100)), "kelvin": w["kelvin"]}
        self.waking = True
        fade = max(60.0, fade_s if fade_s is not None else w["minutes"] * 60.0)
        self._back_at = self.io.now() + fade + w["back_after"] * 60 if w["back_after"] > 0 else None
        await self._go(boot=False, fade=fade)
        return True

    async def go_to_sleep(self, minutes: float, end: str = "off") -> bool:
        """Bedtime: a team that is on fades over `minutes` to Sleep (dim and warm: it warms as it dims), then stays
        there (`end` "sleep") or goes off as its own off does. A team that is off is left off. True when it ran."""
        if not self.is_on or not self.adaptive:
            return False
        self.sleep, self.manual, self.waking, self._back_at = True, False, False, None
        self.want = self._target()
        fade = max(60.0, min(float(MAX_FADE_S), float(minutes) * 60.0))
        self._off_at = self.io.now() + fade if end == "off" else None
        await self._go(boot=False, fade=fade, chosen=True)
        return True

    async def turn_off(self, transition: float | None = None, *, theirs: bool = False) -> None:
        """Off. `theirs`: carrying out someone else's off (heard): their on before or while it is sent stops it (heard)."""
        if theirs and not self._their_off:
            # Their on came before this began: nothing of their off is left to carry out, and the team is as its bulbs are.
            self.phase = "ready" if any(self._bulb_on(b) for b in self.cfg["bulbs"]) else "off"
            self.io.changed()
            return
        self._gen += 1
        self._their_off = theirs
        if not theirs:
            self._their_on.clear()
        self._let_go()
        self.sleep = False                             # Sleep is for now: the next turn-on is the day's (or the night light's)
        self.waking, self._back_at, self._off_at = False, None, None
        self.phase, self.missing = "off", []
        self._quiet_until = -1e9
        if self.by_bulbs and self._power_cut() and not (self._power_cmd_on and self.io.now() - self._power_cmd_at < ECHO_S):
            self.io.changed()                          # no power: already dark, and a cut bulb could never answer
            return
        if self.by_bulbs:
            # Each light told off, again and again until it shows off (a string on weak Wi-Fi drops a command).
            g, t0 = self._gen, self.io.now()
            left = list(self.cfg["bulbs"])
            fade = _fade(transition)
            while left and self._gen == g:
                self._sent_at = self.io.now()
                for b in left:
                    if self._gen != g:
                        break                          # their on (heard) mid-round: not one more off after it
                    await self._call(b, False, {"transition": fade} if fade else None)
                self.io.changed()
                await self.io.sleep(RETRY_S)
                left = [b for b in left if self._bulb_on(b)]
                if self.io.now() - t0 >= BOOT_DEADLINE_S:
                    break
            if left and self._gen == g:
                _LOGGER.warning("Power team %s: still on after %d s: %s", self.cfg.get("name"), int(BOOT_DEADLINE_S), ", ".join(left))
            elif theirs and self._their_on and not self._their_off and self.phase == "off" and any(
                    self._bulb_on(b) for b in self.cfg["bulbs"]):
                # Their on stopped it (heard) before Home Assistant ever showed a bulb off: no change for on_bulb to see.
                # The team is as its bulbs are, on, and the day leads it from the next minute.
                self.phase = "ready"
                self.io.changed()
            return
        self._power_cmd_at, self._power_cmd_on = self.io.now(), False
        await self._call(self.cfg["power"], False)
        self.io.changed()

    async def _call(self, eid: str, on: bool, data: dict | None = None) -> None:
        if on and self._GUARDED and eid in self.cfg["bulbs"] and (self.phase == "off" or eid in self._held):
            # Every send of the team's comes through here: none lights a team that is off (a send still under way when
            # someone else's off came: heard), and none a light they turned off and it holds off.
            if self._held.get(eid) is False:
                self._held[eid] = True
                self._note("bulb_left_off")            # once a hold: its send would have lit it before
            return
        self._sent_to[eid] = self.io.now()
        try:
            await self.io.call(eid.split(".")[0], "turn_on" if on else "turn_off", {"entity_id": eid, **(data or {})})
        except Exception as err:  # noqa: BLE001 - a bulb still starting refuses; the next send asks again
            _quiet_error("power_team:call")
            _LOGGER.debug("Power team %s: %s did not take the command: %s", self.cfg.get("name"), eid, err)

    def _bulb_data(self, fade: float | None = None, follow_only: bool = False) -> dict:
        """What a bulb is sent. `follow_only`: only what the day leads (the minute's look): a brightness or a colour
        set by hand, perhaps at the bulb itself, is left as the bulb has it."""
        d: dict[str, Any] = {}
        if "brightness" in self.want and not (follow_only and self.manual_bri):   # (a colour-only light's may be its own)
            d["brightness"] = int(self.want["brightness"] or 255)
        if not (follow_only and self.manual_colour):
            if self.want.get("hs") is not None:
                d["hs_color"] = list(self.want["hs"])
            elif self.want.get("kelvin") is not None:
                d["color_temp_kelvin"] = int(self.want["kelvin"])
        if fade:
            d["transition"] = fade
        return d

    def _answered(self, eid: str, follow_only: bool = False) -> bool:
        """Does the bulb show what is wanted? (Its brightness; its colour temperature where it reports one.) While
        a long fade runs, on is all it can show: it is partway there. A light that is only on or off (a plug) never
        shows a brightness: on is its answer (2026-12-14: a team of five such plugs, all on, read "5 bulbs have not
        answered" and was sent on again every minute)."""
        st = self.io.state(eid)
        if not st or st.state != "on":
            return False
        if self.io.now() < self._quiet_until:
            return True
        a = st.attributes or {}
        modes = a.get("supported_color_modes")
        if modes and all(str(m) == "onoff" for m in modes):
            return True
        bri, want = _num(a.get("brightness")), self.want.get("brightness")
        # What was sent is what is checked. Only the minute's look (`follow_only`) leaves alone what was set by hand,
        # perhaps at the bulb itself, which the team never sent.
        if want is not None and not (follow_only and self.manual_bri) and (bri is None or abs(bri - want) > (4 if want < 64 else 8)):   # dim lights told apart more finely
            return False
        if follow_only and self.manual_colour:
            return True
        hs = self.want.get("hs")
        if hs is not None:
            # A colour, and the bulb plainly shows another: still its white, or a hue far off. (Any nearer may be as near
            # as its make can come.)
            shown = _hs(a.get("hs_color"))
            turn = abs(shown[0] - hs[0]) % 360 if shown else 0
            other = a.get("color_mode") == "color_temp" or (shown is not None and shown[1] >= 20 and min(turn, 360 - turn) > 60)
            return not (other and hs[1] >= 20 and _has_colour(a))
        k, wk = _num(a.get("color_temp_kelvin")), self.want.get("kelvin")
        return k is None or wk is None or abs(k - _within(wk, a)) <= 150

    async def _go(self, boot: bool, fade: float | None = None, chosen: bool = False) -> None:
        """Its bulbs' run, and at the same time its colour-only lights', each while it is on. `chosen`: the colour was
        chosen on the team (or Sleep, or the day again), which ends one set on such a light itself."""
        self._told = True
        if self.colour_only:
            await asyncio.gather(self._run(boot, fade), *(c.take(fade, chosen) for c in self.colour_only))
        else:
            await self._run(boot, fade)

    async def _feed(self) -> bool:
        """The power on, and full: smart bulbs need the whole wave. False when there is nothing to send to."""
        st = self._power()
        dimmer = str(self.cfg.get("power") or "").startswith("light.")
        level = _num((st.attributes or {}).get("brightness")) if st else None
        if not self.powerless and (not st or st.state != "on" or (dimmer and level is not None and level < FULL)):
            self._power_cmd_at, self._power_cmd_on = self.io.now(), True
            await self._call(self.cfg["power"], True, {"brightness": 255} if dimmer and self._dims(st) else None)
        return True

    async def _run(self, boot: bool, fade: float | None = None) -> None:
        """The power on and full, then the bulbs sent what is wanted until each answers. A fade longer than the
        day's own is a long one (a wake-up): until it has run, the day waits and the bulbs partway there are ours. A
        light someone else turned off is not sent (heard): switched on from off, the team lights all of them again."""
        if self.phase == "off":
            self._held.clear()
        self._their_off = False
        self._their_on.clear()
        self._gen += 1
        g = self._gen
        self._quiet_until = self.io.now() + fade + QUIET_S if fade and fade > ADAPT_FADE_S else -1e9
        self._was_fading = self._was_fading or self._quiet_until > 0
        if not await self._feed() or self._gen != g:
            return                                     # (switched while its power came on: someone else's off, say)
        self.phase, self.missing = "starting", []
        self.io.changed()
        t0 = self.io.now()
        pending = list(self.cfg["bulbs"])
        while pending and self._gen == g:
            self._sent_at = self.io.now()
            for b in pending:
                if self._gen != g:
                    return                             # someone else's off (heard), or a run since: not one more send
                await self._call(b, True, self._bulb_data(fade))     # (one held off is not sent: _call)
            pending = [b for b in pending if b not in self._held]   # theirs now, not the team's to start
            if not pending:
                break
            await self.io.sleep(RETRY_S)
            if self._gen != g:
                return
            age = self.io.now() - t0
            if not (boot and age < BOOT_MIN_S):
                pending = [b for b in pending if not self._answered(b)]
            if age >= BOOT_DEADLINE_S:
                break
        if self._gen != g:
            return
        self.phase, self.missing = ("failed" if pending else "ready"), pending
        if pending:
            _LOGGER.warning("Power team %s: no answer from %s after %d s", self.cfg.get("name"), ", ".join(pending), int(BOOT_DEADLINE_S))
        self.io.changed()

    @staticmethod
    def _dims(st: Any) -> bool:
        """Can the power source be given a level? (A light that is only on or off is switched, nothing more.)"""
        modes = ((st.attributes or {}).get("supported_color_modes") if st else None) or []
        return any(m != "onoff" for m in modes)

    # ── what is seen ──
    async def on_power(self, new: Any, old: Any) -> None:
        """The power source changed in Home Assistant."""
        self.io.changed()                              # its light is on while the power is
        if not new or new.state in ("unavailable", "unknown"):
            return
        now = self.io.now()
        if new.state != "on":
            self.waking, self._quiet_until, self._back_at, self._off_at = False, -1e9, None, None
        # What it last really read: across a spell out of reach (or Home Assistant starting), off then on is still
        # the wall; nothing known is not.
        was = old.state if old is not None and old.state in ("on", "off") else self._last_power
        if new.state in ("on", "off"):
            self._last_power = new.state
        # Ours: soon after our own command AND the way it went (the wall button pressed on a moment after we cut
        # the power is a person, found on a real Home Assistant, 2026-11-14). Our power-on reported late (Control4,
        # up to ECHO_S) is ours too, but only as the switch on itself: a level held at the wall is a hand, at once.
        same_way = self._power_cmd_on == (new.state == "on")
        ours = same_way and now - self._power_cmd_at < OWN_S
        echo = same_way and new.state == "on" and was != "on" and now - self._power_cmd_at < ECHO_S
        if was != new.state and not (ours or echo):
            self._power_cmd_at = -1e9                  # someone else switched it: what follows is never our echo
        if new.state != "on":
            if self.phase != "off":
                self._gen += 1
                self._let_go()
                self.phase, self.missing, self.sleep = "off", [], False
                self.io.changed()
            return
        if was != "on":
            if self.phase == "starting" or ours or echo:
                return                                 # our own power-on (we are starting the bulbs, or it came late)
            if was is None and self.by_bulbs:
                # Never read before (Home Assistant starting): nobody pressed anything, and a team that leaves its
                # power on is off with its dimmer on. Taken as it is, nothing sent.
                self.phase = "ready" if self.is_on else "off"
                self.io.changed()
                return
            if self._night():                          # the wall in the night-light hours: Sleep
                self.sleep, self.manual = True, False
            if self._follows():                        # the wall button: answered as a turn-on
                self.want = self._merged()
            await self._go(boot=True)
            return
        level = _num((new.attributes or {}).get("brightness"))
        if level is None or level >= FULL or ours or not self.cfg["power"].startswith("light."):
            self._dim_seen = None
            return
        # A level under full: a hand on the wall once it has held SETTLE_S (a ramp passes through levels).
        self._dim_seen = (int(level), now)
        g = self._gen
        await self.io.sleep(SETTLE_S)
        st = self._power()
        if (self._gen != g or self._dim_seen != (int(level), now) or not st or st.state != "on"
                or _num((st.attributes or {}).get("brightness")) != level):
            return
        self._dim_seen = None
        self.want["brightness"] = max(3, int(level))
        self.sleep, self._off_at = False, None
        if self.adaptive:
            self._hand(bri=True)                       # the brightness only: the colour goes on following the day
        await self._go(boot=True)                      # under-fed bulbs may have dropped out: as after a power-on

    async def on_bulb(self, eid: str, new: Any, old: Any = None) -> None:
        """A bulb changed. With no power source, one switched from outside is the team switched (an automation's
        turn-on is answered with the day's light, on all of them; one turned off takes the rest with it: in the moments
        after our own send too, when Home Assistant ran someone else's command for it, heard). And a colour or brightness
        that is not ours is someone's hand: the day stops leading."""
        if not new or new.state in ("unavailable", "unknown"):
            return
        now = self.io.now()
        if (eid in self._held and new.state == "on" and old is not None and old.state == "off"
                and now - self._sent_to.get(eid, -1e9) >= OWN_S):
            self._held.pop(eid, None)                  # on again, by whatever (the app, a remote bound to it): ours to light
        if self.by_bulbs and not self._power_cut():
            self.io.changed()
            ours = now - self._sent_at < OWN_S and not (new.state == "on" and self._their_on.get(eid, -1e9) >= self._sent_at)
            was = old.state if old else None
            if new.state == "on" and was == "off" and self.phase == "off" and not ours:
                if self._night():
                    self.sleep, self.manual = True, False
                if self._follows():
                    self.want = self._merged()
                await self._go(boot=False)
                return
            if new.state == "off" and was == "on" and self.phase != "off" and not ours:
                await self.turn_off()
                return
            if new.state == "on" and was in (None, "unavailable", "unknown") and self.phase == "off" and self._sent_at < 0:
                # Home Assistant has just started and this light, on all along, is only now heard from: the team
                # is on, as it was (found 2026-11-15: after a restart the lights stayed on and nothing led them).
                # Nothing is sent here; the next minute's look puts the day's light back.
                self.phase = "ready"
                self._heard_at = now                   # a light new here says what it shows in pieces: none of it a hand
                if self._follows():
                    self.want = self._merged()
                return
        a = new.attributes or {}
        rgb = a.get("rgb_color")
        rgb = tuple(rgb) if isinstance(rgb, (list, tuple)) and len(rgb) == 3 else None
        theirs = self._theirs(new)
        if self._quiet(now) and not theirs:
            if rgb and new.state == "on":
                self._rgb[eid] = rgb                   # still moving to what we sent: this is ours
            return
        if self.phase == "starting" and self._cares and not self.sleep and new.state == "on" and "colour" in (self._asked(new) or ()):
            # Someone else's colour while its bulbs are still being sent ours (an automation its coming on set off, say).
            c = _colour_of(a)
            if c and not self._shows(eid, self.want) and self._mostly(c):
                await self._adopt(c)
            return
        led = self._follows()                          # (not led, or both channels a hand's: only whose colour it is now matters)
        if self.phase not in self._HEARS or self.sleep or new.state != "on" or not (led or self._cares):
            return
        if not old or old.state in ("unavailable", "unknown"):
            return                                     # only now heard from: what it shows is no one's hand
        bri, k, c = _num(a.get("brightness")), _num(a.get("color_temp_kelvin")), _colour_of(a)
        want, wk, seen = self.want.get("brightness"), self.want.get("kelvin"), self._rgb.get(eid)
        far = bool(rgb) and bool(seen) and max(abs(x - y) for x, y in zip(rgb, seen)) > 40      # from what it made of our last send
        bri_moved = bri is not None and want is not None and abs(bri - want) > max(6, want * 0.1)
        colour_moved = ((wk is not None and k is not None and abs(k - _within(wk, a)) > 300) or (k is None and far)
                        or ((self._cares or theirs) and self._other_colour(eid, a, c, far or not seen)))
        asked = self._asked(new)
        if asked is not None:                          # the command that did it says what was chosen: a dim is no colour
            bri_moved, colour_moved = bri_moved and "brightness" in asked, colour_moved and "colour" in asked
        if self._cares and colour_moved and self._shows(eid, self.want):
            colour_moved = False                       # it shows the team's colour, late
        most = bool(colour_moved and c and self._cares and self._mostly(c))
        team = self.manual_colour and self._whole
        if led and (bri_moved or colour_moved):
            if bri_moved:
                self.want["brightness"] = int(bri)     # what the hand set is what is kept; one bulb's colour is its own
            if colour_moved and not most and k is not None and (not team if self._cares else wk is not None):
                self._set_colour({"kelvin": int(k)})
            self._hand(bri=bri_moved, colour=colour_moved)   # each channel by itself
            self._whole = team
            self.io.changed()
        if most:
            await self._adopt(c)

    async def _adopt(self, c: dict) -> None:
        """Most of its bulbs show a colour someone gave them (a scene, a room's colour set light by light): the team's."""
        self._set_colour(c)
        self._hand(colour=True)
        self._whole = True
        self.io.changed()
        await asyncio.gather(*(x.take() for x in self.colour_only))

    def _other_colour(self, eid: str, a: dict, c: dict | None, moved: bool) -> bool:
        """Does a bulb that has moved since our last send (or was not seen since one) plainly show a colour that is not
        the team's: a colour while the team shows a white, or, over a colour chosen on the team, another or a white?"""
        if not moved or c is None or not _has_colour(a):
            return False
        if self.want.get("hs") is not None:
            return not self._shows(eid, {"hs": self.want["hs"]})
        return c.get("hs") is not None and self.want.get("kelvin") is not None and "color_temp" in (a.get("supported_color_modes") or [])

    def _theirs(self, st: Any) -> bool:
        """Does Home Assistant say someone else's command changed it: a person's, and where whose colour it is matters
        (_cares) any automation's, scene's or schedule's too? Then it is a hand even in the moments after a send of ours."""
        c = getattr(st, "context", None)
        if c is None or getattr(c, "user_id", None):
            return c is not None
        return self._asked(st) is not None or bool(self.cfg.get("keep_colour") and getattr(c, "parent_id", None))

    def _asked(self, st: Any) -> set[str] | None:
        """What the command that changed a light asked of it ("colour", "brightness"; neither for a plain on), when it was
        one Home Assistant ran lately and not ours (Manager)."""
        others = getattr(self.io, "others", None) if self._cares else None
        return others(getattr(getattr(st, "context", None), "id", None)) if others is not None else None

    def heard(self, eid: str, way: str, transition: Any = None, *, own_too: bool = False) -> None:
        """Someone else's Home Assistant command switches one of its lights `way` ("off" or "on"), heard as it runs
        (Manager: before the light says anything, and before any send of ours can come after it). Their off stands
        (2026-12-21, the owner: a team should "always let someone else's off stand"; a remote's off had been lit again
        within a second, three times in a row, while the team was starting its bulb): a team whose off is its bulbs'
        goes off with it, in their fade, as one turned off from outside always has (on_bulb), now also in the moments
        after its own send; a team that cuts its power holds that light off, so that none of its sends lights it, until
        the team is next switched on from off, or they turn it on. Their on lets a held light go, and stops their own
        off while it is still being sent; everything else they do with a light is read as before (on_bulb). `own_too`:
        the same command reaches the team's own light, which turns the team off anyway (not counted as kept)."""
        if way == "on":
            self._held.pop(eid, None)
            if self.by_bulbs and self.phase == "off" and (self._their_off or self._their_on) and eid in self.cfg["bulbs"]:
                if self._their_off:
                    self._their_off = False
                    self._gen += 1                     # their off, still to be sent or being sent: it stops, their on stands
                self._their_on[eid] = self.io.now()    # and its report is theirs, not the echo of that off (on_bulb)
            return
        if way != "off" or eid not in self.cfg["bulbs"]:
            return
        if not self.by_bulbs:
            self._held.setdefault(eid, False)
            return
        if self.phase == "off" or self._power_cut():
            return
        spawn = getattr(self.io, "spawn", None) or asyncio.get_running_loop().create_task   # first: nothing changes without
        if not own_too and (self.phase == "starting" or self.io.now() - self._sent_at < OWN_S):
            self._note("off_kept")                     # the moments its echo window would have undone it in
        self._their_off = True
        self._gen += 1                                 # its sends stop now; its off follows, for all of them
        self.phase = "off"
        self._off_task = spawn(self.turn_off(transition=transition, theirs=True))

    def _note(self, word: str) -> None:
        """One of telemetry.TEAM_SWITCH_WORDS, counted for the opt-in report where the house sends one."""
        noted = getattr(self.io, "noted", None)
        if noted is not None:
            noted(word)

    def licence_lost(self) -> None:
        """Advanced smart lighting is gone: the lights stay as they are, steady. A fade already sent runs out on the
        bulbs; the wake-up's hand-back, a bedtime's off and Sleep end here, and the wake-up's (or Sleep's) light is no
        longer held as one chosen by hand, so the day leads again by itself once the licence is back (tick). A light
        someone set by hand stays theirs, as it would with the licence."""
        if self.sleep or self.waking or self._back_at is not None or self._off_at is not None:
            if self.waking or self.sleep:
                self.manual = False                    # the wake-up's (or Sleep's) light, not one chosen by hand
            self.sleep, self.waking, self._back_at, self._off_at = False, False, None, None
            self.io.changed()

    async def tick(self) -> None:
        """Every ADAPT_EVERY_S: the day moves what is wanted; a bulb that never answered is asked again."""
        ok = self.licensed
        if not ok:
            self.licence_lost()
        if ok != self._licensed_seen:
            self._licensed_seen = ok
            self.io.changed()                          # its light's effects (the day, Sleep) come and go with the licence
        fading = self.fading
        if self._was_fading and not fading:
            self.io.changed()                          # the fade has run: its light says so
        self._was_fading = fading
        now = self.io.now()
        if self.cfg.get("keep_colour") and self.manual_colour and self._colour_day and self._colour_day != self._day():
            self.manual_colour, self._colour_day, self._whole = False, None, False   # its day is over: the day leads again
            self.io.changed()
        if self._off_at is not None and now >= self._off_at:
            self._off_at = None
            if self.is_on and self.sleep:
                await self.turn_off()                  # a bedtime that ends off: as the team's own off does
                return                                 # (the Manager runs each team's tick on its own: nothing waits)
        if self.waking and self._back_at is not None and now >= self._back_at:
            self.waking, self._back_at = False, None   # the wake-up's light hands back to the day
            if self._kept_today():
                self.manual_bri = False                # (but for a colour picked since, kept for its day)
            else:
                self.manual = False
            self.io.changed()
        resume = int(self.cfg.get("resume") or 0)
        keep = self._kept_today()                      # a colour kept for its day: only the brightness is handed back
        if (resume and (self.manual_bri if keep else self.manual) and not self.waking and not self.sleep
                and now - self._manual_at >= resume * 60):
            self.manual_bri = False                    # long enough since the last change by hand: the day leads again
            if not keep:
                self.manual = False
            self.io.changed()
        if not self.is_on or self.phase not in ("ready", "failed"):
            return
        g = self._gen                                  # switched meanwhile (someone else's off among others): not ours to finish
        if self.missing:
            left = self._quiet_until - QUIET_S - self.io.now() if fading else 0
            self.missing = [b for b in self.missing if b not in self._held]      # someone else's off is no failure (heard)
            for b in list(self.missing):
                await self._call(b, True, self._bulb_data(left if left > 1 else None))   # with the others, mid-fade
                if self._gen != g:
                    return
            self.missing = [b for b in self.missing if not self._answered(b)]
            if not self.missing:
                self.phase = "ready"
            self.io.changed()
        if not self._follows() or self.io.now() < self._quiet_until:
            return                                     # a long fade (a wake-up) is still running: the day waits for it
        t = self._merged()
        if self._alike(t, self.want):
            # Nothing to move. A light that does not show what was last sent (it dropped the command, or something
            # set it again within moments of ours) is sent it once more; so is a team's light found off while the
            # others are on (no power source: they are one).
            if self.phase == "ready" and not self._quiet(self.io.now()):
                def off(b: str) -> bool:
                    st = self.io.state(b)
                    return bool(self.by_bulbs and st and st.state == "off")
                stray = [b for b in self.cfg["bulbs"] if b not in self._held
                         and ((self._bulb_on(b) and not self._answered(b, follow_only=True)) or off(b))]
                if stray:
                    self._sent_at = self.io.now()      # before the sends: what they change is ours as it happens
                for b in stray:
                    if self._gen != g:
                        return
                    await self._call(b, True, self._bulb_data(follow_only=True))
            return
        self.want = t
        self._sent_at = self.io.now()
        for b in self.cfg["bulbs"]:
            if self._gen != g:
                return
            if b not in self.missing:
                await self._call(b, True, self._bulb_data(ADAPT_FADE_S, follow_only=True))
        self.io.changed()


class ColourLight(Team):
    """A light in a team for its colour alone (2026-12-11, the owner, two uplights on plugs of their own: "Add them to
    the team. Off and on seperately, but color teamed"). Its on and off are its own: its plug's, its wall switch's, an
    app's. Nothing here switches it or its plug, and nothing is sent to it while it is off, since a colour would light it
    (its plug having just come on is on: on_power). While it is on it shows its team's colour, whether or not the team is.

    It is a team of one whose day is its team's look: the sends until it answers, a colour set on the light itself
    (its own until it is next on, or for the day with `keep_colour`), and the minute's move are Team's."""

    _HEARS = ("ready", "failed")       # it has controls of its own: a hand on it counts though it never answered us
    _GUARDED = False                   # it never switches its light: what it sends is only ever while that is on

    def __init__(self, parent: Team, light: str, power: str) -> None:
        self.parent, self.light = parent, light
        super().__init__({"power": power, "bulbs": [light], "off": "bulbs"}, parent.io)
        self.want = {}                 # its team's look, once asked for
        self._fresh = False            # its plug has just come on: the "off" Home Assistant may show is from before
        self._again = False            # ... and its colour goes once more at the next minute
        self._unheard = 0              # minutes it has not shown what it was sent
        self._gone_at: float | None = None             # when it went out of reach
        st = parent.io.state(light)                    # the colour and brightness it last showed, on
        a = (st.attributes or {}) if st is not None and st.state == "on" else {}
        self._shown: tuple[dict | None, float | None] = (_colour_of(a), _num(a.get("brightness")))
        self.follow(parent)

    def follow(self, parent: Team) -> None:
        """Its team's settings as they are now."""
        self.parent = parent
        self.cfg = {"id": f"{parent.key}/{self.light}", "name": f"{parent.cfg.get('name')}: {self.light}", "power": self.cfg["power"],
                    "bulbs": [self.light], "off": "bulbs", "resume": parent.cfg.get("resume"), "keep_colour": parent.cfg.get("keep_colour")}

    @property
    def adaptive(self) -> bool:
        return True                                    # its team's look is its day, whatever leads the team

    @property
    def _cares(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return not self._power_cut() and (self._fresh or self._bulb_on(self.light))

    def _target(self) -> dict[str, Any]:
        return self.parent.look(self.sleep)

    def _night(self) -> bool:
        """Does it come on in Sleep? As its team is now, or would come on (the night light's hours)."""
        return self.parent.sleep or (not self.parent.is_on and self.parent._night())

    def view(self) -> dict[str, Any]:
        """What the team's card says of it."""
        return {"light": self.light, "power": self.cfg["power"] or None, "phase": self.phase, "own_colour": self.manual_colour}

    # ── what is sent ──
    async def _feed(self) -> bool:
        return not self._power_cut()                   # its plug is watched, never switched

    async def _call(self, eid: str, on: bool, data: dict | None = None) -> None:
        if self.is_on and any(k in (data or {}) for k in ("brightness", "hs_color", "color_temp_kelvin")):
            self._sent_at = self.io.now()              # what it shows next is ours, the minute's asking again too
            await super()._call(eid, on, data)         # only while it is on, and only with something to say

    async def _run(self, boot: bool, fade: float | None = None) -> None:
        if not self.want:
            return                                     # its team has no colour to give yet
        self._again = self._again or boot
        await super()._run(boot, fade)
        if self.phase != "starting" and self._fresh:
            self._fresh = False                        # its plug came on and it has had time to speak: what is shown is so
            if not self.is_on:
                self.phase, self.missing = "off", []

    async def came_on(self, boot: bool, as_it_was: bool = False) -> None:
        """It is on (its plug, its own switch, an app, back in reach, or just added to the team): its team's colour."""
        self.sleep = self.sleep if as_it_was else self._night()
        self.want = self._merged()
        await self._run(boot=boot)

    async def take(self, fade: float | None = None, chosen: bool = False) -> None:
        """Its team's light changed. A colour chosen there (Sleep, or the day again, too) ends one set on this light."""
        if chosen:
            self.manual_colour, self._colour_day, self._whole = False, None, False
        if not self.is_on:
            if self._gone_at is not None:
                self.sleep = self.parent.sleep         # only out of reach: in step with its team when it is back
            return
        self.sleep = self.parent.sleep
        t = self._merged()
        if not chosen and self._alike(t, self.want):
            return
        self.want = t
        await self._run(boot=self.phase == "starting", fade=fade)

    async def turn_off(self, transition: float | None = None) -> None:
        """It went off, by its own switch: nothing is sent, and what was being sent stops."""
        self._gen += 1
        self._let_go()
        self.phase, self.missing, self.sleep, self._quiet_until = "off", [], False, -1e9
        self.io.changed()

    def heard(self, eid: str, way: str, transition: Any = None, *, own_too: bool = False) -> None:
        """Its on and off are anyone's but the team's, and nothing is sent to it while it is off: its own off is read
        from the light itself (on_bulb)."""

    # ── what is seen ──
    async def on_power(self, new: Any, old: Any) -> None:
        if not new or new.state not in ("on", "off"):
            return
        was = old.state if old is not None and old.state in ("on", "off") else self._last_power
        self._last_power = new.state
        if new.state == "off":
            self._fresh = False
            if self.phase != "off":
                await self.turn_off()
        elif was != "on":                              # (on all along: its dimmer moved, or it is back in reach)
            # A light whose power comes back comes on with it, whatever Home Assistant still shows of it, unless it is
            # set to stay off, or as it was: then only what it shows counts.
            self._fresh = was == "off" and not getattr(self.io, "stays_off", lambda eid: False)(self.light)
            if self.is_on:
                await self.came_on(boot=True)

    async def on_bulb(self, eid: str, new: Any, old: Any = None) -> None:
        if not new or self._power_cut():
            return                                     # a last word after its plug went off
        now = self.io.now()
        if new.state not in ("on", "off"):
            self._gone_at = now if self._gone_at is None else self._gone_at
            return
        away, self._gone_at = None if self._gone_at is None else now - self._gone_at, None
        self._fresh = False
        if new.state == "off":
            if self.phase != "off":
                await self.turn_off()
            return
        a = new.attributes or {}
        shows, shown, was = (_colour_of(a), _num(a.get("brightness"))), self._shown, old.state if old else None
        self._shown = shows
        theirs, busy = self._theirs(new), self.phase == "starting"
        if (busy or self._quiet(now)) and not theirs and isinstance(a.get("rgb_color"), (list, tuple)) and len(a["rgb_color"]) == 3:
            self._rgb[eid] = tuple(a["rgb_color"])     # what it makes of what it is being sent
        if was == "on" and not busy and self._just_powered(new, *shows):
            await self.came_on(boot=False)             # switched on at the lamp itself, which nobody told Home Assistant
        elif was == "on" and not busy and not self.sleep:
            await super().on_bulb(eid, new, old)       # on, and changed: a hand's, or ours
        elif was == "on" or (was == "off" and not busy):
            # It comes on, or it is being sent its colour, or it was left in Sleep. What someone chose with it or for it is
            # its own (its card is the only control it has), and takes it out of Sleep.
            ref = self.want if was == "on" else {**(shown[0] or {}), "brightness": shown[1]}
            own = (theirs or (was == "on" and not busy and not self._quiet(now))) and self._take_own(new, was == "off", ref, *shows)
            if own:
                self.sleep = False
            if was == "off" or own:
                self._gen += 1
                await self.came_on(boot=False, as_it_was=own)
        elif not busy and (self.powerless or self._last_power == "on"):
            # Back in reach, or Home Assistant has just started. (There a light whose plug is off still shows its last
            # state, often before the plug says it is off: until the plug has spoken, or for a minute, nothing is sent.)
            await self.came_on(boot=True, as_it_was=away is not None and away < BLIP_S)

    def _take_own(self, st: Any, came: bool, ref: dict, c: dict | None, bri: float | None) -> bool:
        """Someone set it: keep as its own the colour and the brightness they chose, each by itself. That is what their
        command asked for, where Home Assistant ran it; else what differs from `ref` (what it last showed, or is being
        sent). `came`: it has just come on. The look most bulbs start in is nobody's choice unless it was asked for: a
        light just given its power shows it, whatever it was told meanwhile."""
        asked = self._asked(st)
        if self._start_look(c, bri) and not (came and asked):
            return False
        lit = ref.get("brightness")
        colour = not self._shows(self.light, ref)
        dim = bri is not None and lit is not None and abs(bri - lit) > max(6, lit * 0.1)
        if asked is not None:
            colour, dim = "colour" in asked and (came or colour), "brightness" in asked and (came or dim)
        else:
            colour = colour and any(ref.get(k) is not None for k in ("hs", "kelvin"))
        colour, dim = colour and c is not None, dim and bri is not None and "brightness" in self._target()
        if colour:
            self._set_colour(c)
        if dim:
            self.want["brightness"] = int(bri)
        self._hand(bri=dim, colour=colour)
        self._whole = self._whole or colour
        return dim or colour

    @staticmethod
    def _start_look(c: dict | None, bri: float | None) -> bool:
        """The look most bulbs start in: 2700 K, at full."""
        return bool(c and c.get("kelvin") is not None and abs(c["kelvin"] - START_KELVIN) <= 100 and bri is not None and bri >= 250)

    def _just_powered(self, new: Any, c: dict | None, bri: float | None) -> bool:
        """Does it show the look most bulbs start in when nobody asked for it and its team shows another? Then it has
        just been switched on at the lamp."""
        asked = self._asked(new)
        chosen = self._theirs(new) and (asked is None or "colour" in asked)
        return self._start_look(c, bri) and not chosen and not self._quiet(self.io.now()) and not self._answered(self.light)

    async def tick(self) -> None:
        # One that does not show what it was sent is most likely switched off at the lamp, which nobody tells Home
        # Assistant: asked every minute for ten, then every ten (a message to a light that is not there costs a Zigbee
        # network a search).
        deaf = self.is_on and self.phase in ("ready", "failed") and not self._quiet(self.io.now()) and not self._answered(self.light, follow_only=True)
        self._unheard = self._unheard + 1 if deaf else 0
        if self._unheard > 10 and self._unheard % 10:
            return
        if self.phase == "off" and self.is_on:
            await self.came_on(boot=False)             # on, and its plug silent since a start of Home Assistant
            return
        if self._again and self.phase != "starting":
            # A light slow to start, whose last state Home Assistant went on showing meanwhile, has it now.
            self._again = False
            if not self.fading:
                await self._call(self.light, True, self._bulb_data())
        await super().tick()


# ── Home Assistant ──────────────────────────────────────────────────────────
class Manager:
    """The house's teams, live: built from the settings, rebuilt when they change."""

    def __init__(self, hass: Any) -> None:
        self.hass = hass
        self.teams: dict[str, Team] = {}
        self.listeners: dict[str, Callable[[], None]] = {}     # team id -> its light's write
        self.lights: dict[str, str] = {}                       # team id -> its light's entity id
        self._unsub: list[Callable[[], None]] = []
        self._sun: tuple[str, list[tuple[float, float]]] | None = None
        self._kept: dict[str, dict] | None = None              # the colours kept for their day, as last noted (None: not looked yet)
        self._kept_wait: Callable[[], None] | None = None      # a write of them still to come
        # The light commands Home Assistant ran lately, by their context: ours, and everyone else's with what each asked
        # for. A state one of the others changed is a hand's (Team._theirs, _asked). Every command is heard while there
        # is a team (one that switches a team's light is told to it as it runs: Team.heard); what each asked for is
        # noted only while a team keeps a hand's colour for its day, or shares its own.
        self._ours: deque[str] = deque(maxlen=256)
        self._others: dict[str, set[str]] = {}

    def _days(self) -> list[tuple[float, float]]:
        """(sunrise, sunset) of yesterday, today and tomorrow, worked out once a day."""
        from datetime import timedelta  # noqa: PLC0415

        from homeassistant.helpers.sun import get_astral_event_date  # noqa: PLC0415
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        today = dt_util.now().date()
        if self._sun and self._sun[0] == today.isoformat():
            return self._sun[1]
        days = []
        for off in (-1, 0, 1):
            d = today + timedelta(days=off)
            rise, set_ = get_astral_event_date(self.hass, "sunrise", d), get_astral_event_date(self.hass, "sunset", d)
            if rise is None or set_ is None:             # no sunrise or sunset there today: 6 and 18 o'clock
                base = dt_util.start_of_local_day(dt_util.now().replace(year=d.year, month=d.month, day=d.day))
                rise, set_ = base + timedelta(hours=6), base + timedelta(hours=18)
            days.append((rise.timestamp(), set_.timestamp()))
        self._sun = (today.isoformat(), days)
        return days

    def _day_at(self, i: int, hhmm: str) -> float:
        """That time ("HH:MM") on the i-th of the days _days works out (yesterday, today, tomorrow), local."""
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        d = dt_util.now().date() + timedelta(days=i - 1)
        hh, mm = (int(x) for x in hhmm.split(":"))
        return datetime(d.year, d.month, d.day, hh, mm, tzinfo=dt_util.get_default_time_zone()).timestamp()

    def _target(self, curve: dict | None, sleep: bool) -> dict:
        import time  # noqa: PLC0415
        days = CURVE.shift_days(self._days(), curve, self._day_at)
        s = CURVE.settings_at(CURVE.sun_position(time.time(), days), curve, sleep)
        return {"brightness": max(1, round(s["brightness_pct"] * 255 / 100)), "kelvin": s["kelvin"]}

    def _io(self, tid: str) -> Any:
        import asyncio  # noqa: PLC0415
        import time  # noqa: PLC0415
        from types import SimpleNamespace  # noqa: PLC0415
        hass = self.hass

        async def call(domain: str, service: str, data: dict) -> None:
            if domain not in ("light", "switch") or service not in ("turn_on", "turn_off"):
                return                                   # a team switches its own lights and nothing else, ever
            from homeassistant.core import Context  # noqa: PLC0415
            ours = Context()
            self._ours.append(ours.id)
            await hass.services.async_call(domain, service, data, blocking=True, context=ours)

        def stays_off(eid: str) -> bool:
            """Is this light set to stay off, or as it was, when its power comes back? (Zigbee2MQTT, ZHA and Matter give
            its device a choice for that: a select named for its power-on or start-up behaviour.)"""
            from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
            reg = er.async_get(hass)
            e = reg.async_get(eid)
            for x in er.async_entries_for_device(reg, e.device_id) if e and e.device_id else ():
                # (by its integration's own name for it: an entity id is in the house's language)
                own = f"{x.unique_id} {x.translation_key} {x.entity_id}".lower().replace("_", "").replace("-", "")
                if x.entity_id.startswith("select.") and ("poweron" in own or "startup" in own):
                    st = hass.states.get(x.entity_id)
                    return bool(st) and st.state.lower().replace("_", "") in ("off", "previous", "previousvalue")
            return False

        def changed() -> None:
            self._note_kept()
            cb = self.listeners.get(tid)
            if cb:
                cb()
        from homeassistant.util import dt as dt_util  # noqa: PLC0415

        def licensed() -> bool:
            from .licence import hass_addon_or_bright  # noqa: PLC0415
            return hass_addon_or_bright(hass, ADDON)

        def noted(word: str) -> None:
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, f"team_switch:{word}")
        return SimpleNamespace(call=call, state=hass.states.get, sleep=asyncio.sleep, now=time.monotonic,
                               target=self._target, changed=changed, local=dt_util.now, licensed=licensed,
                               stays_off=stays_off, others=self._others.get, noted=noted, spawn=hass.async_create_task)

    def reload(self, stored: list[dict]) -> None:
        """The teams as the settings have them now: kept ones keep what they were doing."""
        from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval  # noqa: PLC0415
        for u in self._unsub:
            u()
        self._unsub = []
        was = self.teams
        self.teams = {}
        for cfg in stored or []:
            t = was.get(cfg["id"])
            if t and t.cfg.get("power") == cfg["power"] and t.cfg.get("bulbs") == cfg["bulbs"]:
                if t.cfg.get("off") != cfg.get("off"):
                    t._held.clear()                    # its off now works the other way: nothing held from before
                dark_powered = t.by_bulbs and not t.is_on and t._powered() and cfg.get("power")
                t.cfg = cfg
                if dark_powered and not t.by_bulbs:
                    # Off with its power left on, now a team whose off cuts the power: it is cut, so off is off.
                    self.hass.async_create_task(t.turn_off())
            else:
                t = Team(cfg, self._io(cfg["id"]))
                if t.is_on:
                    t.phase = "ready"
                t.woke_day = _woke(self.hass).get(cfg["id"])
                t.slept_day = _woke(self.hass, "power_teams_slept").get(cfg["id"])
                if cfg.get("keep_colour"):
                    t.restore(_woke(self.hass, "power_teams_colour").get(t.key))
            self._colour_only(t, was.get(cfg["id"]))
            self.teams[cfg["id"]] = t
        if not self.teams:
            return
        hass = self.hass
        members = [m for t in self.teams.values() for m in (t, *t.colour_only)]
        by_power: dict[str, list[Team]] = {}                 # one plug may feed two lights
        for m in members:
            if m.cfg.get("power"):
                by_power.setdefault(m.cfg["power"], []).append(m)
        by_bulb = {b: m for m in members for b in m.cfg["bulbs"]}

        async def seen(event: Any) -> None:
            eid, new, old = event.data.get("entity_id"), event.data.get("new_state"), event.data.get("old_state")
            if eid in by_power:
                await asyncio.gather(*(m.on_power(new, old) for m in by_power[eid]))
            if eid in by_bulb:
                await by_bulb[eid].on_bulb(eid, new, old)

        async def tick(_now: Any) -> None:
            from homeassistant.util import dt as dt_util  # noqa: PLC0415
            local = dt_util.now()
            for t in list(self.teams.values()):
                try:
                    due = wake_due(t.cfg.get("wake") or {}, local) if t.licensed else None   # Advanced smart lighting's
                    if due and t.woke_day != due[0]:
                        t.woke_day = due[0]                # once a day, lit or not (lit: someone is up already)
                        hass.async_create_task(self._keep_woke())   # and across a restart: never woken twice
                        if not t.is_on or t.sleep:         # off, or left in Sleep: wake it
                            hass.async_create_task(t.wake(due[1]))   # its fade runs for minutes: never held up by the tick
                    bed = bedtime_due(t.cfg.get("bedtime") or {}, local) if t.adaptive else None
                    if bed and t.bed_ran_here != bed[0]:
                        t.bed_ran_here = bed[0]
                        first = t.slept_day != bed[0]
                        t.slept_day = bed[0]               # once a day; a team that is off is left off
                        hass.async_create_task(self._keep_woke())
                        # Home Assistant restarted mid-bedtime (the day is kept, its fade and off were not): a lit team
                        # not yet in Sleep is put to sleep over what is left.
                        if t.is_on and (first or not t.sleep):
                            hass.async_create_task(t.go_to_sleep(bed[1] / 60, clean_bedtime(t.cfg.get("bedtime"))["end"]))
                    for m in (t, *t.colour_only):
                        hass.async_create_task(_safe_tick(m))   # each on its own: one slow off never holds up another
                except Exception as err:  # noqa: BLE001 - one team's trouble never stops the others
                    _quiet_error("power_team:tick")
                    _LOGGER.debug("Power team tick failed: %s", err)

        async def _safe_tick(t: Team) -> None:
            try:
                await t.tick()
            except Exception as err:  # noqa: BLE001 - one team's trouble never stops the others
                _quiet_error("power_team:team_tick")
                _LOGGER.debug("Power team tick failed: %s", err)
        from datetime import timedelta  # noqa: PLC0415
        self._unsub = [async_track_state_change_event(hass, list({**by_power, **by_bulb}), seen),
                       async_track_time_interval(hass, tick, timedelta(seconds=ADAPT_EVERY_S))]
        from homeassistant.core import callback  # noqa: PLC0415
        cares = any(t._cares for t in self.teams.values())

        @callback
        def command(event: Any) -> None:
            if event.data.get("domain") != "light" or event.context.id in self._ours:
                return
            data = event.data.get("service_data") or {}
            service = str(event.data.get("service") or "")
            if service in ("turn_on", "turn_off", "toggle"):
                # Someone else switching a team's light: told to its team now, as Home Assistant runs the command, with
                # the way it goes for that light as it shows now (a toggle of one that is on is its off), and whether
                # the same command reaches the team's own light too (which then switches the team itself).
                own = {self.lights.get(k) for k in self.teams} - {None}
                reached = _reached(hass, data, {**by_bulb, **dict.fromkeys(own)})
                for e in reached & by_bulb.keys():
                    way = _switch(service, data, hass.states.get(e))
                    if way:
                        m = by_bulb[e]
                        team = getattr(m, "parent", m)
                        by_bulb[e].heard(e, way, data.get("transition") if isinstance(data, dict) else None,
                                         own_too=self.lights.get(team.key) in reached)
            if cares:
                asked = self._others.setdefault(event.context.id, set())
                asked.update(w for k in data if (w := _ASKS.get(str(k))))
                if len(self._others) > 256:
                    self._others.pop(next(iter(self._others)))
        self._unsub.append(hass.bus.async_listen("call_service", command))

    def _colour_only(self, t: Team, was: Team | None) -> None:
        """The team's colour-only lights as its settings have them: kept ones keep what they were doing, one that is new
        and on gets the team's colour at once."""
        had = {(c.light, c.cfg["power"]): c for c in (was.colour_only if was else [])}
        t.colour_only = []
        for e in t.cfg.get("colour_only") or []:
            c = had.get((e["light"], e["power"]))
            if c:
                c.follow(t)
            else:
                c = ColourLight(t, e["light"], e["power"])
                c.restore(_woke(self.hass, "power_teams_colour").get(c.key))
                if c.is_on:
                    self.hass.async_create_task(c.came_on(boot=False))
            t.colour_only.append(c)

    def _note_kept(self) -> None:
        """A colour set by hand and kept for its day outlasts a restart of Home Assistant: written a few seconds after
        it last changed (one dragged on the card changes many times)."""
        now = {k: v for t in self.teams.values() for k, v in t.kept().items()}
        if self._kept is None:
            self._kept = dict(_woke(self.hass, "power_teams_colour"))
        if now == self._kept:
            return
        self._kept = now
        from homeassistant.helpers.event import async_call_later  # noqa: PLC0415
        if self._kept_wait:
            self._kept_wait()

        async def write(_now: Any) -> None:
            self._kept_wait = None
            await self._write_kept()
        self._kept_wait = async_call_later(self.hass, KEEP_WRITE_S, write)

    async def _write_kept(self) -> None:
        from .const import DATA_SETTINGS  # noqa: PLC0415
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st:
            await st.async_set(power_teams_colour=dict(self._kept or {}))

    async def _keep_woke(self) -> None:
        """Each team's last wake-up and bedtime day, in the settings (power_teams_woke, power_teams_slept), so a
        restart mid-window never runs either a second time (someone may have turned it off since)."""
        from .const import DATA_SETTINGS  # noqa: PLC0415
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st:
            await st.async_set(power_teams_woke={tid: t.woke_day for tid, t in self.teams.items() if t.woke_day},
                               power_teams_slept={tid: t.slept_day for tid, t in self.teams.items() if t.slept_day})

    def stop(self) -> None:
        for u in self._unsub:
            u()
        self._unsub = []
        if self._kept_wait:                            # PadSpan is being reloaded: a colour just picked is written now
            self._kept_wait()
            self._kept_wait = None
            self.hass.async_create_task(self._write_kept())


def team_light_of(hass: Any, eid: str) -> str:
    """The light of the power team `eid` belongs to (its power source or one of its bulbs), else `eid` itself.
    Whatever PadSpan switches by entity id (vacation mode, presence automations, the emergency lighting test, and on
    the map power_team_card.js) switches a team member through its team: a dimmer already on with its bulbs told off
    reads as on, and turning it on would change nothing."""
    m = manager(hass)
    if m is None or not isinstance(eid, str):
        return eid
    for tid, t in m.teams.items():
        if eid == t.cfg.get("power") or eid in t.cfg.get("bulbs", ()):
            return m.lights.get(tid) or eid             # its light not in Home Assistant yet: as it is
    return eid


_RULE_DOMAINS = ("light", "switch", "scene", "script")


async def async_switch(hass: Any, eid: str, on: bool, *, source: str) -> str:
    """Switch `eid` on or off the way PadSpan's rules do (presence automations, Lights follow people): a team
    member through its team (team_light_of), a WLED light PadSpan runs with its remembered look (wled_exact.py),
    anything else by its own domain's turn_on / turn_off. Only a light, switch, scene or script: anything else is
    refused here, at the one place the call is made, whatever was stored. Returns what was switched."""
    target = team_light_of(hass, eid)
    domain = target.split(".", 1)[0]
    if domain not in _RULE_DOMAINS:
        raise ValueError(f"not a light, switch, scene or script: {target}")
    from .wled_exact import async_power, is_exact_entity  # noqa: PLC0415
    if domain == "light" and is_exact_entity(hass, target):
        await async_power(hass, target, on, source=source)
    else:
        await hass.services.async_call(domain, "turn_on" if on else "turn_off", {"entity_id": target})
    return target


def manager(hass: Any) -> Manager | None:
    return hass.data.get(DOMAIN, {}).get("power_team_manager")


def _woke(hass: Any, key: str = "power_teams_woke") -> dict:
    from .const import DATA_SETTINGS  # noqa: PLC0415
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    v = (st.data if st else {}).get(key)
    return v if isinstance(v, dict) else {}


def _stored(hass: Any) -> list[dict]:
    from .const import DATA_SETTINGS  # noqa: PLC0415
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return [t for t in ((st.data if st else {}).get("power_teams") or []) if isinstance(t, dict)]


def async_setup_power_teams(hass: Any) -> Manager:
    """Start the house's teams (none: nothing listens, nothing ticks)."""
    m = manager(hass)
    if m is None:
        m = hass.data.setdefault(DOMAIN, {})["power_team_manager"] = Manager(hass)
    m.reload(_stored(hass))
    return m


def async_stop_power_teams(hass: Any) -> None:
    m = hass.data.get(DOMAIN, {}).pop("power_team_manager", None)
    if m:
        m.stop()


# ── websocket ───────────────────────────────────────────────────────────────
def _ws_commands() -> list:
    import voluptuous as vol  # noqa: PLC0415
    from homeassistant.components import websocket_api  # noqa: PLC0415

    def view(hass: Any) -> dict:
        m = manager(hass)
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        local = dt_util.now()
        live = {tid: {"phase": t.phase, "missing": t.missing, "manual": t.manual, "sleep": t.sleep, "waking": t.waking,
                      "next_wake": wake_next(t.cfg.get("wake") or {}, local) if t.licensed else None}
                for tid, t in (m.teams.items() if m else [])}
        from .licence import hass_addon_or_bright  # noqa: PLC0415
        # Advanced smart lighting here: the card and Settings offer the day, Sleep and the wake-up only then.
        return {"teams": _stored(hass), "live": live, "lighting": hass_addon_or_bright(hass, ADDON), "defaults": dict(CURVE.DEFAULTS), "limits": {k: list(v) for k, v in CURVE.LIMITS.items()},
                "wake_default": dict(WAKE_DEFAULT), "wake_minutes": list(WAKE_MINUTES),
                "bedtime_default": dict(BEDTIME_DEFAULT), "bedtime_minutes": list(BEDTIME_MINUTES),
                "night_default": dict(NIGHT_DEFAULT), "resume_max": RESUME_MAX_MIN, "colour_only_max": MAX_COLOUR_ONLY}

    @websocket_api.websocket_command({"type": "padspan_ha/power_teams_get"})
    @websocket_api.async_response
    async def ws_power_teams_get(hass: Any, connection: Any, msg: dict) -> None:
        connection.send_result(msg["id"], view(hass))

    @websocket_api.websocket_command({"type": "padspan_ha/power_teams_set", vol.Required("teams"): list})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_power_teams_set(hass: Any, connection: Any, msg: dict) -> None:
        from .const import DATA_SETTINGS  # noqa: PLC0415
        from .licence import hass_addon_or_bright  # noqa: PLC0415
        if not hass_addon_or_bright(hass, ADDON):
            connection.send_error(msg["id"], LIGHTING_CODE, TEAMS_MESSAGE)
            return
        teams = sanitize_teams(msg["teams"])
        if isinstance(teams, str):
            connection.send_error(msg["id"], "invalid", teams)
            return
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if not st:
            connection.send_error(msg["id"], "no_settings", NOT_LOADED_MESSAGE)
            return
        await st.async_set(power_teams=teams)
        async_setup_power_teams(hass)
        try:
            from homeassistant.helpers.dispatcher import async_dispatcher_send  # noqa: PLC0415
            async_dispatcher_send(hass, SIGNAL_TEAMS)
        except Exception as err:  # noqa: BLE001
            _quiet_error("power_team:power_teams_set")
            _LOGGER.debug("Power teams: the light platform was not told: %s", err)
        connection.send_result(msg["id"], view(hass))

    @websocket_api.websocket_command({"type": "padspan_ha/power_team_sleep", vol.Required("entity_id"): str,
                                      vol.Optional("minutes", default=30): vol.All(vol.Coerce(float), vol.Range(min=1, max=120)),
                                      vol.Optional("end", default="off"): vol.In(["off", "sleep"])})
    @websocket_api.async_response
    async def ws_power_team_sleep(hass: Any, connection: Any, msg: dict) -> None:
        """The card's "Sleep in 30 min": the team fades to Sleep over the minutes, then goes off (or stays)."""
        m = manager(hass)
        tid = next((t for t, e in (m.lights.items() if m else []) if e == msg["entity_id"]), None)
        t = m.teams.get(tid) if m and tid else None
        if t is None:
            connection.send_error(msg["id"], "not_found", "That light is not a power team")
            return
        if not t.licensed:
            connection.send_error(msg["id"], LIGHTING_CODE, LIGHTING_MESSAGE)
            return
        if not t.is_on:
            connection.send_result(msg["id"], {"ran": False})
            return
        hass.async_create_task(t.go_to_sleep(msg["minutes"], msg["end"]))
        connection.send_result(msg["id"], {"ran": True})

    return [ws_power_teams_get, ws_power_teams_set, ws_power_team_sleep]


def async_register(hass: Any) -> None:
    from homeassistant.components import websocket_api  # noqa: PLC0415

    from .licence import edition  # noqa: PLC0415
    if edition() != "full":        # Bright has no entities (PLATFORMS is empty there): no team light, so no teams
        return
    for cmd in _ws_commands():
        websocket_api.async_register_command(hass, cmd)
