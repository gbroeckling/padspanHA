# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
Flood/water-leak alarm latching.

2026-09-18/19: "the alarm has to stay on for 2 days, or until reset."
A moisture binary_sensor's raw HA state is not enough on its own to build
that on — verified live the same day: the Kitchen Sink sensor
(binary_sensor.flood_kitchen_sink_0xa4c138cc861a9e67_water_leak) flapped
on/off in a tight, regular ~0.55s rhythm, three separate bursts over about
ten minutes (2026-09-18, ~13:37/13:43/13:46 PDT) — a genuine, sustained wet
event, but shorter and more intermittent than any reasonable poll interval
or point-in-time state check would reliably catch. Only an event listener
catching every transition, not a poller, sees a burst that short.

Researched against how life-safety/industrial alarm systems handle a
triggered-then-cleared condition (fire panels — NFPA 72; SCADA/BMS —
ISA-18.2): none auto-clear a genuine alarm on a timer with no human
acknowledgment, and a still-active alarm that re-triggers keeps its
ORIGINAL occurrence time rather than resetting the clock — only a genuinely
new event after a real return to normal starts a fresh one. This module
follows that second convention (see async_trigger below) even though the
2-day auto-expiry itself is a deliberate, scoped exception to the "always
require a human" norm — appropriate here only because nobody is watching a
console 24/7 for a domestic leak sensor.

Persisted in SettingsStore ("flood_latches": {entity_id: {"triggered_at":
epoch-s, "expires_at": epoch-s}}) rather than a new store class — low volume
(one entry per moisture sensor that has ever tripped, realistically a
handful in any house), so it rides the store PadSpan already loads and
saves through. Exposed to the frontend for free: every settings_get
response is dict(st.data), so this needs no new GET command.

"Active" (still alarming) is time math computed at read time against the
stored expires_at — the same shape as readingFresh's "no reading within
the window" freshness gate elsewhere in this codebase, not a separate boolean
this code would have to remember to flip. is_active() below is the one
place that check lives server-side; views/light_codes.js's
floodLatchActive() is its JS mirror and must be kept in the same shape —
change one, change both.

Found by the week-review workflow, 2026-09-19: the read-modify-write into
flood_latches must be serialized (see _async_latch's lock) — two different
sensors triggering back-to-back used to read the same pre-update snapshot
and silently clobber each other's write.

Same review, 2026-09-19: deleting a moisture sensor's entity used to leave
its flood_latches entry behind forever — nothing here listened for the
entity going away. _on_entity_registry_updated below closes that; a rename
(HA's "update" action) is deliberately left alone, since migrating the key
to a new entity_id is a different, bigger feature nobody has asked for.

Issue #112, 2026-12-02 (the owner's decisions, by form):

Not every moisture sensor is a leak sensor. A WeatherFlow station's "Is
Raining" (device_class moisture) set off a "Leak alarm" and its notice. A
moisture sensor is no leak sensor here (not_counted below, the one rule; the
panel reads its answer from settings_get, panel_latches) when it is the
Atlas's rain sensor (atlas_weather_rain_entity, rain_wet.py), a rain sensor
of an integration that exposes rain as moisture (RAIN_SENSORS), or one an
admin marked "Not a leak sensor" (leak_not_sensors). Nothing else is left out
by itself: where a sensor is says nothing (the owner, 2026-12-02: a real leak
sensor in a shed on a floor named Outside). An admin's "Count it as a leak
sensor" (leak_count_anyway) beats both automatic rules; each choice is one
change (settings_set leak_sensor_choice), listed in Settings with its undo.
Smoke, gas and carbon monoxide are never skipped. The rules apply to new
triggers: an alarm already on stays until it ends (with its notice) or is reset.

Kept while wet: the 2 days only end an alarm once its sensor has gone dry.
At the 2-day mark a sensor that still reads on, or gives no reading
(unavailable/unknown: no reading is not dry, rain_wet.py's rule), keeps its
alarm ("held": is_active says so), with one "still" notice; its first reading
of off ends it, with the ended notice. A Reset in the Atlas clears it, as
before. The ISA-18.2 rule above is unchanged: a re-trigger while latched or
held keeps the original time.
"""

import asyncio
import functools
import time
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback as ha_callback

from .const import DOMAIN, DATA_SETTINGS
from .quiet_errors import note as _quiet_error
from .rain_wet import ENTITY_KEY as _RAIN_ENTITY_KEY, reading as _reading


# 2 days (2026-09-19: "the alarm has to stay on for 2 days, or until
# reset"). The panel reads the expires_at written from it (views/light_codes.js
# floodLatchActive), so it is set here alone.
ACTIVE_WINDOW_S = 2 * 24 * 60 * 60

_DATA_UNSUB = "_flood_latch_unsub"
_DATA_UNSUB_REGISTRY = "_flood_latch_unsub_registry"
_DATA_UNSUB_STARTED = "_flood_latch_unsub_started"
_DATA_LOCK = "_flood_latch_lock"
_DATA_SAYING = "_flood_latch_saying"      # the sensors whose first notice is being said right now
# The first check after a start that finds no reading (unavailable/unknown)
# waits this long once: ESPHome and MQTT sensors say unavailable for a few
# seconds after Home Assistant has started (review of issue #112).
NO_READING_GRACE_S = 120


def _check_due(rec: Any) -> bool:
    """Its 2-day check is still to come: not ended, and announced, made since
    issue #112 (end_said written), held, or still inside its 2 days. A record
    from before with no notice whose 2 days are over ended on time alone."""
    return (isinstance(rec, dict) and rec.get("end_said") is not True
            and bool(rec.get("notified") or "end_said" in rec or rec.get("held") is True or is_active(rec)))


def is_active(rec: Any, now_ts: float | None = None) -> bool:
    """True while `rec` (a {"triggered_at", "expires_at"} dict, or anything
    else = never triggered/already reset) hasn't reached its expires_at, or
    is held past it because its sensor had not gone dry (issue #112)."""
    if not isinstance(rec, dict):
        return False
    if rec.get("held") is True:
        return True
    expires_at = rec.get("expires_at")
    if not isinstance(expires_at, (int, float)) or isinstance(expires_at, bool):
        return False
    now = now_ts if now_ts is not None else time.time()
    return now < expires_at


def _new_record(st: Any, now: float, state: Any = None) -> dict[str, Any]:
    """A fresh latch. end_said False, written: the 2-day check is still to
    come, with or without a notice (a record from before issue #112 has no
    end_said and no notice: its 2 days ended it, as they always did). The
    sensor's kind and name kept with it, so its notice still says "Leak
    alarm" and names it once the sensor is disabled or gone (no state)."""
    rec: dict[str, Any] = {"triggered_at": now, "expires_at": now + ACTIVE_WINDOW_S, "end_said": False}
    attrs = getattr(state, "attributes", None) or {}
    if attrs.get("device_class") in EMERGENCY_DEVICE_CLASSES:
        rec["device_class"] = attrs["device_class"]
    if isinstance(attrs.get("friendly_name"), str) and attrs["friendly_name"]:
        rec["name"] = attrs["friendly_name"]
    if _notify_on(st):
        rec["notified"] = True
        rec["said"] = ""            # the first notice still to say (_async_first_notice)
    return rec


async def _async_latch(hass: HomeAssistant, entity_id: str, state: Any = None) -> None:
    """The actual read-check-write for one trigger, serialized behind a
    lock. Two DIFFERENT moisture sensors can fire 'on' back-to-back with no
    await between the two _on_state_changed calls (a normal HA pattern —
    e.g. RestoreEntity restoring several entities in one synchronous loop
    at startup). If each computed its own new flood_latches dict from a
    snapshot taken at trigger time, the later write would silently replace
    the earlier one's addition (SettingsStore.async_set replaces the whole
    key, it doesn't merge) — so the snapshot is taken here, at write time,
    under the lock, not in the synchronous callback. `state`: the sensor's
    state that triggered it (its kind and name go into the record)."""
    dom = hass.data.get(DOMAIN)
    if not dom:
        return
    st = dom.get(DATA_SETTINGS)
    if not st:
        return
    lock = dom.setdefault(_DATA_LOCK, asyncio.Lock())
    async with lock:
        latches = dict(st.data.get("flood_latches") or {})
        existing = latches.get(entity_id)
        # A sensor that re-triggers (still wet, or wets again) while
        # already latched is a no-op on purpose — see the module
        # docstring's ISA-18.2 note. Without this, a chattering sensor
        # would never expire.
        if is_active(existing):
            return
        # Its 2 days are over but their check has not run (Home Assistant was
        # off over the mark): that check first. Still wet, it is the same alarm
        # still on; dry by now, the old one ends and this "on" is a new alarm
        # (_async_ended's seen_on).
        pending = existing.get("triggered_at") if _check_due(existing) else None
        if pending is None:
            now = time.time()
            rec = _new_record(st, now, state)
            latches[entity_id] = rec
            await st.async_set(flood_latches=latches)
    if pending is not None:
        if await _async_ended(hass, entity_id, pending, seen_on=True) is False:
            # That check ran meanwhile (its timer took the lock first): this
            # "on" is still to be answered, as a new alarm if none is on.
            await _async_latch(hass, entity_id, state)
        return
    if rec.get("notified"):
        await _async_first_notice(hass, entity_id, rec["triggered_at"])
    _schedule_end(hass, entity_id, rec)


def _first_due(rec: Any) -> bool:
    """Its first notice is still to reach a target: still to say (said ""), or only Home Assistant's own notification
    took it (said "shown"), on an alarm still showing. A record from before "said" has none: said as it was then."""
    return (isinstance(rec, dict) and bool(rec.get("notified")) and rec.get("said") in ("", "shown")
            and rec.get("end_said") is not True and is_active(rec))


async def _async_first_notice(hass: HomeAssistant, entity_id: str, triggered_at: Any) -> None:
    """The alarm's first notice, said once to the Follow targets. Not before Home Assistant has finished starting
    (presence_coordinator.ha_started): its start (async_setup_flood_latch's _started) says it then. "said" keeps what
    happened, so a restart says nothing twice: "sent" a target took it; "shown" only Home Assistant's own notification
    did, and it is said again to the same targets when one may take it (the next start, a notify entity coming up:
    _on_notify_up), until one does. Nobody could see it, not even there: "notified" taken back, so no clear is said
    for an alarm nobody was told of (one shown before stays shown)."""
    from .presence_coordinator import ha_started  # noqa: PLC0415
    if not ha_started(hass):
        return
    dom = hass.data[DOMAIN]
    st = dom[DATA_SETTINGS]
    lock = dom.setdefault(_DATA_LOCK, asyncio.Lock())
    saying = dom.setdefault(_DATA_SAYING, set())
    async with lock:
        rec = (st.data.get("flood_latches") or {}).get(entity_id)
        if entity_id in saying or not _first_due(rec) or rec.get("triggered_at") != triggered_at:
            return
        was = rec.get("said")
        saying.add(entity_id)
    try:
        said = await _async_say(hass, entity_id, "latched", triggered_at, again=was == "shown")
    finally:
        saying.discard(entity_id)
    if said not in ("sent", "shown") and was == "shown":
        return
    async with lock:
        latches = dict(st.data.get("flood_latches") or {})
        now = latches.get(entity_id)
        if not (isinstance(now, dict) and now.get("triggered_at") == triggered_at and now.get("notified")):
            return
        if said in ("sent", "shown") and now.get("said") == said:
            return                  # shown again, as it was: nothing to write
        latches[entity_id] = ({**now, "said": said} if said in ("sent", "shown")
                              else {k: v for k, v in now.items() if k not in ("notified", "said")})
        await st.async_set(flood_latches=latches)


def _say_first_notices(hass: HomeAssistant, only_shown: bool = False) -> None:
    """Each alarm whose first notice is still to reach a target (_first_due) says it now; `only_shown`: only those
    Home Assistant's own notification took."""
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    for eid, rec in list((((getattr(st, "data", None) or {}).get("flood_latches")) or {}).items()):
        if _first_due(rec) and (rec.get("said") == "shown" or not only_shown):
            hass.async_create_task(_async_first_notice(hass, eid, rec.get("triggered_at")))


# ── The phone notification (emergency_notify, on by default, 2026-11-22) ────
# One notice when an alarm latches, never again while it stays latched, and
# one when it clears: reset in the Atlas, or the 2 days over (said even when
# Home Assistant was off at that moment, at its next start). A sensor still
# wet (or giving no reading) at the 2 days gets one "still" notice instead,
# and the clear when it reads dry (issue #112; "still_said" keeps it to one).
# Sent where the house's
# notices go (alert_recipients.notice_recipients: chosen and shown in Settings,
# beside this switch; at the update, whom they went to before), through the
# same dispatch (presence_coordinator.async_send_follow_notice). When none of
# them could take it (unavailable, refused, gone, or none chosen), Home
# Assistant's own notification shows it, and the log says why. The latch record keeps
# "notified" (someone can see the first notice: taken back when not even that
# went), "said" (what the first notice did: "" not yet, "shown" only Home
# Assistant's notification, "sent" a target) and "end_said" (the clear went),
# so a restart says nothing twice. No notice is judged before Home Assistant
# has finished starting (presence_coordinator.ha_started); a first notice that
# was only shown is said to the same targets at the next start or when a
# notify entity comes up, until one takes it (_async_first_notice).

_DATA_TIMERS = "_flood_latch_timers"
_ALARM_WORD = {"moisture": "Leak alarm", "smoke": "Smoke alarm", "gas": "Gas alarm",
               "carbon_monoxide": "Carbon monoxide alarm"}
# What its sensor reads when quiet, and while still going off (issue #112).
_QUIET_WORD = {"moisture": "dry"}
_STILL_WORD = {"moisture": "still reads wet"}


def _notify_on(st: Any) -> bool:
    return (getattr(st, "data", None) or {}).get("emergency_notify") is True


def notice(hass: HomeAssistant, entity_id: str, what: str, ts: float, rec: Any = None) -> tuple[str, str]:
    """(title, message) for "latched", "reset", "ended", "still" (still
    alarming at the 2 days) or "dried" (ended once it read dry after that).
    `rec`: the latch record, when it is no longer in the store (deleted)."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    state = hass.states.get(entity_id)
    attrs = getattr(state, "attributes", None) or {}
    # No state (disabled or gone): the kind and name its latch kept.
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    kept = rec if rec is not None else (((getattr(st, "data", None) or {}).get("flood_latches")) or {}).get(entity_id)
    kept = kept if isinstance(kept, dict) else {}
    dc = attrs.get("device_class") or kept.get("device_class")
    kind = _ALARM_WORD.get(dc, "Alarm")
    quiet = _QUIET_WORD.get(dc, "clear")
    name = str(attrs.get("friendly_name") or kept.get("name") or entity_id)
    from .ws_occupancy import _entity_area_name  # noqa: PLC0415
    area = _entity_area_name(hass, entity_id)
    where = f"{name} in the {area}" if area else name
    at = dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime("%H:%M")
    if what == "latched":
        return (f"PadSpan: {kind}",
                f"{kind}: {where}, at {at}. The Atlas shows it until you reset it there, or for 2 days "
                f"and after that until the sensor reads {quiet}. "
                "You get this once, however often the sensor goes off again until then.")
    if what == "reset":
        return f"PadSpan: {kind} cleared", f"{kind} from {where}: reset in PadSpan at {at}."
    if what == "still":
        still = _STILL_WORD.get(dc, "is still going off") if _reading(state) is True else "gives no reading"
        return (f"PadSpan: {kind} still on",
                f"{kind} from {where}: after 2 days the sensor {still}, so the Atlas keeps showing it. "
                f"It ends when the sensor reads {quiet}, or when you reset it in the Atlas.")
    if what == "dried":
        return (f"PadSpan: {kind} ended",
                f"{kind} from {where}: the sensor reads {quiet} again at {at}, so PadSpan stopped showing it. "
                "If the sensor goes off again, that is a new alarm.")
    return (f"PadSpan: {kind} ended",
            f"{kind} from {where}: PadSpan stopped showing it after 2 days without a reset. "
            "If the sensor goes off again, that is a new alarm.")


async def _async_say(hass: HomeAssistant, entity_id: str, what: str, ts: float, rec: Any = None, *,
                     again: bool = False) -> str:
    """Send one notice to where the house's notices go, else to Home Assistant's own notifications: what
    presence_coordinator.async_send_follow_notice answers ("sent", "shown", "later"), "" if nobody can see it.
    `again`: the first notice said again after it was shown (the opt-in report counts it at its first say only)."""
    try:
        title, message = notice(hass, entity_id, what, ts, rec)
        from .alert_link import atlas_page  # noqa: PLC0415
        from .presence_coordinator import async_send_follow_notice  # noqa: PLC0415
        # The first notice, when where it goes is not known yet, is said again by this latch (_say_first_notices);
        # every other notice is kept by the sender to be said once it is.
        return str(await async_send_follow_notice(hass, title, message, "Emergency alarm notice", atlas_page(hass),
                                                  notification_id=f"padspan_ha_alarm_{entity_id}",
                                                  held=what != "latched", again=again) or "")
    except Exception:  # noqa: BLE001 — a notice must never stop the latch
        _quiet_error("flood_latch:notify")
        return ""


def _cancel_end(hass: HomeAssistant, entity_id: str) -> None:
    unsub = (hass.data.get(DOMAIN) or {}).get(_DATA_TIMERS, {}).pop(entity_id, None)
    if unsub:
        unsub()


def _schedule_end(hass: HomeAssistant, entity_id: str, rec: dict[str, Any], *,
                  after_start: bool = False, delay: float | None = None) -> None:
    """The 2-day check once its 2 days are up (now, if they already are), or
    after `delay`. `after_start`: the first check after a start, which gives
    a sensor with no reading NO_READING_GRACE_S before that counts."""
    _cancel_end(hass, entity_id)
    try:
        from homeassistant.helpers.event import async_call_later  # noqa: PLC0415
        trig = rec.get("triggered_at")
        timers = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_TIMERS, {})

        # async def: Home Assistant runs it on the loop (a plain function would
        # go to a worker thread; tests/test_scheduled_callbacks.py).
        async def _due(_now: Any = None) -> None:
            timers.pop(entity_id, None)
            await _async_ended(hass, entity_id, trig, after_start=after_start)
        wait = delay if delay is not None else max(0.0, float(rec["expires_at"]) - time.time())
        timers[entity_id] = async_call_later(hass, wait, _due)
    except Exception:  # noqa: BLE001
        _quiet_error("flood_latch:schedule_end")


def _still_alarming(hass: HomeAssistant, entity_id: str) -> bool:
    """On, or no reading (unavailable, unknown, not there): not dry."""
    return _reading(hass.states.get(entity_id)) is not False


def _ended(rec: dict[str, Any]) -> dict[str, Any]:
    return {**{k: v for k, v in rec.items() if k != "held"}, "end_said": True}


def _sensor_gone(hass: HomeAssistant, entity_id: str, state: Any) -> bool:
    """Disabled in the entity registry, or neither in it nor in the states:
    its "no reading" is not a wet sensor, and an alarm on it would never end."""
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        ent = er.async_get(hass).async_get(entity_id)
    except Exception:  # noqa: BLE001 — the registry missing early in a start
        _quiet_error("flood_latch:sensor_gone")
        return False
    if ent is None:
        return state is None
    return isinstance(getattr(ent, "disabled_by", None), str)   # RegistryEntryDisabler is a StrEnum


async def _async_ended(hass: HomeAssistant, entity_id: str, triggered_at: Any, *, after_start: bool = False,
                       seen_on: bool = False) -> bool | None:
    """The 2-day mark, and a held alarm's sensor reading off: ends the alarm
    once its sensor reads dry, else holds it (issue #112). A sensor that is no
    leak sensor now (a rain sensor latched before the rule, say), or one
    disabled or gone, ends at its mark as any alarm does, with its ended
    notice: never silently, never held forever. `seen_on`: run for an "on"
    that came while this check was still due; if the old alarm ends as dry
    (the "on" was short and is over), that "on" is a new alarm, latched here
    under the same lock. False: the record had already ended or changed
    (nothing done here)."""
    dom = hass.data.get(DOMAIN) or {}
    st = dom.get(DATA_SETTINGS)
    if not st:
        return
    say = None
    new_rec = None
    async with dom.setdefault(_DATA_LOCK, asyncio.Lock()):
        latches = dict(st.data.get("flood_latches") or {})
        rec = latches.get(entity_id)
        if (not isinstance(rec, dict) or rec.get("triggered_at") != triggered_at
                or rec.get("end_said") is True):
            return False
        held = rec.get("held") is True
        if not held and is_active(rec):          # the timer came a moment early
            _schedule_end(hass, entity_id, rec)
            return
        state = hass.states.get(entity_id)
        dc = (getattr(state, "attributes", None) or {}).get("device_class")
        if _sensor_gone(hass, entity_id, state) or not_counted(hass, entity_id, dc):
            latches[entity_id] = _ended(rec)
            if rec.get("notified"):
                say = "ended"
        elif after_start and not held and _reading(state) is None:
            # Just started: its integration may not have said yet. Once more, a little later.
            _schedule_end(hass, entity_id, rec, delay=NO_READING_GRACE_S)
            return
        elif _still_alarming(hass, entity_id):
            if held:
                return
            latches[entity_id] = {**rec, "held": True}
            if rec.get("notified") and not rec.get("still_said"):
                latches[entity_id]["still_said"] = True
                say = "still"
            from .telemetry import bump  # noqa: PLC0415
            bump(hass, "alarm_still_wet_kept")
        else:
            latches[entity_id] = _ended(rec)
            if rec.get("notified"):
                say = "dried" if held else "ended"
            if seen_on:
                new_rec = latches[entity_id] = _new_record(st, time.time(), state)
        await st.async_set(flood_latches=latches)
    if say and _notify_on(st):
        await _async_say(hass, entity_id, say, time.time())
    if new_rec is not None:
        if new_rec.get("notified"):
            await _async_first_notice(hass, entity_id, new_rec["triggered_at"])
        _schedule_end(hass, entity_id, new_rec)


# The device classes that latch: the Atlas's Emergency class (light_codes.js
# EMERGENCY_CLASSES holds the same).
EMERGENCY_DEVICE_CLASSES: frozenset[str] = frozenset({"moisture", "smoke", "gas", "carbon_monoxide"})

# ── Which moisture sensors are leak sensors (issue #112) ─────────────────────
# Rain sensors that integrations expose with device_class moisture, by the
# entity registry's platform (the integration's domain). None: every moisture
# sensor of that platform is rain. Else ("translation_key", k) or
# ("unique_id_suffix", s) picks out its rain sensor, because the same
# integration also has real leak detectors. Each checked in its source,
# 2026-12-02:
#  weatherflow_forecast (HACS, github.com/briis/weatherflow_forecast):
#    binary_sensor.py's only moisture sensor is is_raining ("Is Raining");
#    const.py ATTR_ATTRIBUTION "Weather data delivered by WeatherFlow", the
#    attribution on issue #112's sensor.
#  velux (core homeassistant/components/velux/binary_sensor.py): its only
#    binary sensor is VeluxRainSensor, a roof window's rain sensor.
#  ecowitt (core components/ecowitt/binary_sensor.py; home-assistant-libs/
#    aioecowitt sensor.py): RAIN_STATE is "srain_piezo", the unique_id
#    "{station key}-{sensor key}" (ecowitt/entity.py). Its LEAK sensors
#    (leak_ch1-4, the WH55 detector) are real leaks and stay counted.
#  homematicip_cloud (core components/homematicip_cloud/binary_sensor.py):
#    RAIN_DESCRIPTION, translation_key "raining". Its water sensor
#    (moistureDetected / waterlevelDetected) is a real leak: counted.
#  rachio (core components/rachio/binary_sensor.py): the controller's rain
#    sensor, translation_key "rain".
#  hydrawise (core components/hydrawise/binary_sensor.py): the controller's
#    rain sensor, translation_key "rain_sensor".
# Not here: core weatherflow and weatherflow_cloud have no binary_sensor
# platform at all (their folders hold sensor/event and sensor/weather);
# ambient_station's only moisture sensors are its leak detectors (leak1-4,
# real leaks); weatherflow2mqtt publishes sensors only, never a binary sensor.
RAIN_SENSORS: dict[str, tuple[str, str] | None] = {
    "weatherflow_forecast": None,
    "velux": None,
    "ecowitt": ("unique_id_suffix", "-srain_piezo"),
    "homematicip_cloud": ("translation_key", "raining"),
    "rachio": ("translation_key", "rain"),
    "hydrawise": ("translation_key", "rain_sensor"),
}
LEAK_CLASS = "moisture"
# An administrator's choice for one moisture sensor (settings_set
# leak_sensor_choice): "not_leak" (leak_not_sensors), "count" (count it as a
# leak sensor whatever the automatic rules say: leak_count_anyway) or "auto".
LEAK_CHOICES = ("not_leak", "count", "auto")


def _listed(st: Any, key: str) -> list[str]:
    v = (getattr(st, "data", None) or {}).get(key)
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def not_sensor_list(st: Any) -> list[str]:
    """The entities an admin marked "Not a leak sensor" (leak_not_sensors)."""
    return _listed(st, "leak_not_sensors")


def count_anyway_list(st: Any) -> list[str]:
    """The entities an admin counts as leak sensors whatever the automatic rules say (leak_count_anyway)."""
    return _listed(st, "leak_count_anyway")


def choice_of(st: Any, entity_id: str) -> str:
    """The administrator's choice for this sensor (LEAK_CHOICES)."""
    if entity_id in not_sensor_list(st):
        return "not_leak"
    return "count" if entity_id in count_anyway_list(st) else "auto"


def choice_lists(st: Any, entity_id: str, choice: str) -> tuple[list[str], list[str]]:
    """(leak_not_sensors, leak_count_anyway) with this sensor's choice made:
    in at most one of them, the rest as stored now (one change, never a
    whole list from a panel's older copy)."""
    not_l = [x for x in not_sensor_list(st) if x != entity_id]
    anyway = [x for x in count_anyway_list(st) if x != entity_id]
    if choice == "not_leak":
        not_l.append(entity_id)
    elif choice == "count":
        anyway.append(entity_id)
    return not_l, anyway


def _rain_platform(ent: Any) -> bool:
    platform = getattr(ent, "platform", None)
    if platform not in RAIN_SENSORS:
        return False
    rule = RAIN_SENSORS[platform]
    if rule is None:
        return True
    how, value = rule
    if how == "translation_key":
        return getattr(ent, "translation_key", None) == value
    return str(getattr(ent, "unique_id", "") or "").endswith(value)


def not_counted(hass: HomeAssistant, entity_id: str, device_class: Any) -> str | None:
    """Why a sensor is no leak sensor, or None: "not_sensor" (an admin said
    so), "rain_entity" (the Atlas's rain sensor) or "weather_platform" (a rain
    sensor by RAIN_SENSORS).
    Moisture only: a smoke, gas or carbon monoxide alarm is always counted.
    One an admin counts as a leak sensor (leak_count_anyway) is counted
    whatever the automatic rules say."""
    if device_class != LEAK_CLASS:
        return None
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    choice = choice_of(st, entity_id)
    if choice != "auto":
        return "not_sensor" if choice == "not_leak" else None
    rain = (getattr(st, "data", None) or {}).get(_RAIN_ENTITY_KEY)
    if isinstance(rain, str) and rain.strip() == entity_id:
        return "rain_entity"
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        if _rain_platform(er.async_get(hass).async_get(entity_id)):
            return "weather_platform"
    except Exception:  # noqa: BLE001 — the registry missing early in a start
        _quiet_error("flood_latch:not_counted")
    return None


def panel_latches(hass: HomeAssistant, latches: Any) -> dict[str, Any]:
    """flood_latches as settings_get sends it: each moisture sensor that is
    no leak sensor carries {"not_counted": why}, so the panel
    (light_codes.js floodAlarming) never makes an alarm of it going wet and
    Settings lists it with its reason. A latch it had from before stays
    beside it and shows until it ends or is reset. Never written to the store."""
    out = dict(latches) if isinstance(latches, dict) else {}
    try:
        for state in hass.states.async_all("binary_sensor"):
            dc = (getattr(state, "attributes", None) or {}).get("device_class")
            why = not_counted(hass, state.entity_id, dc) if dc == LEAK_CLASS else None
            if why:
                rec = out.get(state.entity_id)
                out[state.entity_id] = {**(rec if isinstance(rec, dict) else {}), "not_counted": why}
    except Exception:  # noqa: BLE001 — the settings read never fails on it
        _quiet_error("flood_latch:panel_latches")
    return out

@ha_callback
def _on_state_changed(hass: HomeAssistant, event: Event) -> None:
    new_state = event.data.get("new_state")
    if new_state is not None and new_state.entity_id.startswith("notify."):
        _on_notify_up(hass, event)
        return
    if new_state is None or new_state.state not in ("on", "off"):
        return
    if not new_state.entity_id.startswith("binary_sensor."):
        return
    # A leak, and since 0.38.131 smoke, gas and carbon monoxide alarms: the
    # Atlas's Emergency class (light_codes.js EMERGENCY_CLASSES).
    dc = new_state.attributes.get("device_class")
    if dc not in EMERGENCY_DEVICE_CLASSES:
        return
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        return
    eid = new_state.entity_id
    if new_state.state == "off":
        # A held alarm (still wet at its 2 days) ends at its sensor's first dry reading.
        rec = ((getattr(st, "data", None) or {}).get("flood_latches") or {}).get(eid)
        if isinstance(rec, dict) and rec.get("held") is True and rec.get("end_said") is not True:
            hass.async_create_task(_async_ended(hass, eid, rec.get("triggered_at")))
        return
    why = not_counted(hass, eid, dc)
    if why:
        # Counted by why, once each time it goes on from off (not an
        # attribute update, a restart's replay or first state, or back from
        # unavailable or unknown); one an admin marked is counted once, when marked
        # (leak_not_sensor_set).
        if getattr(event.data.get("old_state"), "state", None) in ("on", "unavailable", "unknown", None):
            return
        from .telemetry import bump  # noqa: PLC0415
        if why == "rain_entity":
            bump(hass, "leak_skipped_rain_entity")
        elif why == "weather_platform":
            bump(hass, "leak_skipped_weather_platform")
        return
    hass.async_create_task(_async_latch(hass, eid, new_state))


def _on_notify_up(hass: HomeAssistant, event: Event) -> None:
    """A notify entity that comes up (from unavailable, or new) may take what only Home Assistant's own notification
    showed: each such alarm's first notice is said again to its targets (_say_first_notices)."""
    if getattr(event.data.get("old_state"), "state", "unavailable") != "unavailable":
        return
    if getattr(event.data.get("new_state"), "state", "unavailable") == "unavailable":
        return
    _say_first_notices(hass, only_shown=True)


@ha_callback
def _on_entity_registry_updated(hass: HomeAssistant, event: Event) -> None:
    """Keep each alarm with its sensor (review of issue #112):
    - renamed ("update" with old_entity_id): the latch record and the
      sensor's leak choice move to the new id, its timer with it;
    - disabled (disabled_by now set): an alarm still inside its 2 days is
      left to its mark, where _async_ended ends it with its ended notice; a
      held one (its sensor wet at the mark) ends now, with that notice;
    - deleted: a held alarm ends with its notice; any other one is dropped
      quietly, as since 0.38.x (a sensor deleted is not an alarm cleared)."""
    action = event.data.get("action")
    entity_id = event.data.get("entity_id")
    if not entity_id or action not in ("remove", "update"):
        return
    if action == "remove":
        hass.async_create_task(_async_gone(hass, entity_id, remove=True))
        return
    old = event.data.get("old_entity_id")
    if old and old != entity_id:
        hass.async_create_task(_async_renamed(hass, old, entity_id))
    if "disabled_by" in (event.data.get("changes") or {}) and _disabled(hass, entity_id):
        hass.async_create_task(_async_gone(hass, entity_id, remove=False))


def _disabled(hass: HomeAssistant, entity_id: str) -> bool:
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        return isinstance(getattr(er.async_get(hass).async_get(entity_id), "disabled_by", None), str)
    except Exception:  # noqa: BLE001
        _quiet_error("flood_latch:disabled")
        return False


async def _async_gone(hass: HomeAssistant, entity_id: str, *, remove: bool) -> None:
    """A sensor disabled (remove False) or deleted: see _on_entity_registry_updated."""
    dom = hass.data.get(DOMAIN) or {}
    st = dom.get(DATA_SETTINGS)
    if not st:
        return
    async with dom.setdefault(_DATA_LOCK, asyncio.Lock()):
        latches = dict(st.data.get("flood_latches") or {})
        rec = latches.get(entity_id)
        if not isinstance(rec, dict):
            if remove and entity_id in latches:
                latches.pop(entity_id)
                await st.async_set(flood_latches=latches)
            return
        held = rec.get("held") is True and rec.get("end_said") is not True
        if not held and not remove:
            return
        if remove:
            latches.pop(entity_id)
        else:
            latches[entity_id] = _ended(rec)
        await st.async_set(flood_latches=latches)
    _cancel_end(hass, entity_id)
    if held and rec.get("notified") and _notify_on(st):
        await _async_say(hass, entity_id, "ended", time.time(), rec)


async def _async_renamed(hass: HomeAssistant, old: str, new: str) -> None:
    """A sensor renamed: its latch record, its leak choice and, if it is
    the Atlas's rain sensor, that choice move to the new id. Whatever the
    new id had (a record or choice left by an older rename) gives way. The
    rain sensor's wet-since time stays as it is (rain_wet.py keys on the
    chosen id; settings_set's "another sensor chosen" restart is not this)."""
    dom = hass.data.get(DOMAIN) or {}
    st = dom.get(DATA_SETTINGS)
    if not st:
        return
    moved = None
    async with dom.setdefault(_DATA_LOCK, asyncio.Lock()):
        changes: dict[str, Any] = {}
        latches = dict(st.data.get("flood_latches") or {})
        if old in latches:
            latches[new] = moved = latches.pop(old)
            changes["flood_latches"] = latches
        for key in ("leak_not_sensors", "leak_count_anyway"):
            listed = _listed(st, key)
            renamed = [new if x == old else x for x in listed if x != new]
            if renamed != listed:
                changes[key] = renamed
        if str(st.data.get(_RAIN_ENTITY_KEY) or "").strip() == old:
            changes[_RAIN_ENTITY_KEY] = new
        if changes:
            await st.async_set(**changes)
    _cancel_end(hass, old)
    if moved is not None:
        _cancel_end(hass, new)
    if isinstance(moved, dict) and _check_due(moved):
        _schedule_end(hass, new, moved)


def async_setup_flood_latch(hass: HomeAssistant) -> None:
    """Idempotent across config-entry reloads — same shape as
    forensics_store.async_setup_forensics's sampler registration."""
    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_DATA_UNSUB):
        return
    # functools.partial, NOT a lambda: HA's dispatcher unwraps partial to find
    # the @callback marker on _on_state_changed and runs it straight on the
    # event loop. A lambda wrapper is a distinct, unmarked function — HA then
    # hands it to a worker thread instead, where the async_create_task below
    # is illegal and raises (verified live, 2026-09-18: every trigger threw
    # "calls hass.async_create_task from a thread other than the event loop"
    # and silently never wrote the latch — this is why nothing ever latched).
    dom[_DATA_UNSUB] = hass.bus.async_listen(
        "state_changed", functools.partial(_on_state_changed, hass)
    )
    dom[_DATA_UNSUB_REGISTRY] = hass.bus.async_listen(
        "entity_registry_updated", functools.partial(_on_entity_registry_updated, hass)
    )
    # Each alarm's 2-day check still to come (_check_due), scheduled once Home
    # Assistant has started: before that a sensor's integration may not have
    # given its state, and no reading is not dry. The records are read then,
    # not now, so one made or changed during the start keeps its own check.
    from homeassistant.helpers import start as ha_start  # noqa: PLC0415

    @ha_callback
    def _started(_hass: Any = None) -> None:
        dom.pop(_DATA_UNSUB_STARTED, None)
        if not dom.get(_DATA_UNSUB):
            return
        st = dom.get(DATA_SETTINGS)
        timers = dom.get(_DATA_TIMERS) or {}
        for eid, rec in list((((getattr(st, "data", None) or {}).get("flood_latches")) or {}).items()):
            if _check_due(rec) and eid not in timers:
                # The no-reading wait only for a check due now, at the start;
                # one due days later finds its sensor long since reporting.
                _schedule_end(hass, eid, rec, after_start=not is_active(rec))
        # Every first notice still to reach a target: one asked while Home Assistant started, one a stop came
        # before, one only its own notification took. Its targets have loaded now.
        _say_first_notices(hass)
    dom[_DATA_UNSUB_STARTED] = ha_start.async_at_started(hass, _started)


def async_stop_flood_latch(hass: HomeAssistant) -> None:
    dom = hass.data.get(DOMAIN, {})
    for unsub in list((dom.pop(_DATA_TIMERS, None) or {}).values()):
        unsub()
    for key in (_DATA_UNSUB, _DATA_UNSUB_REGISTRY, _DATA_UNSUB_STARTED):
        unsub = dom.pop(key, None)
        if unsub:
            try:
                unsub()
            except Exception:
                _quiet_error("flood_latch:stop_flood_latch")
                pass


async def async_counted_now(hass: HomeAssistant, entity_id: str, was_counted: bool) -> None:
    """A sensor that has just become counted as a leak sensor (Count it
    again, Count it as a leak sensor, no longer the Atlas's rain sensor)
    while it reads on latches at once: the Atlas draws it wet, and an alarm
    must be behind that (review of issue #112)."""
    if was_counted:
        return
    state = hass.states.get(entity_id)
    dc = (getattr(state, "attributes", None) or {}).get("device_class")
    if dc in EMERGENCY_DEVICE_CLASSES and _reading(state) is True and not not_counted(hass, entity_id, dc):
        await _async_latch(hass, entity_id, state)


async def async_choice_saved(hass: HomeAssistant, entity_id: str, was_counted: bool, before: str, after: str) -> None:
    """leak_sensor_choice saved (ws_settings.py settings_set): counted once
    per real change; "Not a leak sensor" ends the sensor's alarm at once with
    no "cleared" notice; one now counted while wet latches."""
    if before == after:
        return
    from .telemetry import bump  # noqa: PLC0415
    if after == "not_leak":
        bump(hass, "leak_not_sensor_set")
        await async_reset_latch(hass, entity_id, announce=False)
    if before == "not_leak":
        bump(hass, "leak_not_sensor_undo")
    if after == "count":
        bump(hass, "leak_count_anyway_set")
    if before == "count":
        bump(hass, "leak_count_anyway_undo")
    await async_counted_now(hass, entity_id, was_counted)


async def async_reset_latch(hass: HomeAssistant, entity_id: str, announce: bool = True) -> bool:
    """Clear one sensor's latch (the Atlas Reset button). Returns True if it
    existed. Resetting is unconditional — the underlying HA entity's real,
    current state is untouched; this only dismisses PadSpan's own memory
    that it was recently triggered. Shares _async_latch's lock: a reset
    racing a fresh trigger for a DIFFERENT entity is the same
    read-modify-write hazard the module docstring describes, just from a
    second caller. An alarm that was announced and is still showing gets
    its one "cleared" notice (`announce`)."""
    dom = hass.data.get(DOMAIN)
    if not dom:
        return False
    st = dom.get(DATA_SETTINGS)
    if not st:
        return False
    lock = dom.setdefault(_DATA_LOCK, asyncio.Lock())
    async with lock:
        latches = dict(st.data.get("flood_latches") or {})
        if entity_id not in latches:
            return False
        rec = latches.pop(entity_id)
        await st.async_set(flood_latches=latches)
    _cancel_end(hass, entity_id)
    if (announce and isinstance(rec, dict) and rec.get("notified") and not rec.get("end_said")
            and is_active(rec) and _notify_on(st)):
        await _async_say(hass, entity_id, "reset", time.time())
    return True
