# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Who an alert tells: chosen by the owner, saved, and shown. Never picked when it is sent.

Until 0.38.375 an alert with no target ("Auto-detect"), and the house's notices with no Follow target saved, worked out
whom to tell each time one was sent: the first notify target, one with "mail" in its name first, and an address typed
beside it handled by its own rules. So who was told changed when a notify target was added, renamed or removed, and
could be someone nobody named. The owner's decision (2026-12-24): freeze today's pick.

A RECIPIENT is a place the owner can name, kept as a pair (notify target, address):
  (target, "")        that target: a phone, a group, a mail service with its own list...
  ("", address)       that address. Which service mails it is chosen when it is sent, among the ones that mail who
                      they are told (presence_coordinator.async_send_to): the address is the recipient, the service is
                      not, so an address is still mailed when the service that was up at the update is not.
  (target, address)   that target told that address (an alert saved so before the update; SMTP or Google Mail now).

  alert_places(hass, cfg)    where a Follow alert goes now: its places (recipients), or, for one on Auto-detect not yet
                             saved with them, v0.38.374's rule at this send (todays_alert_pick). That rule ends for an
                             alert when it is saved, and nowhere else does anything pick.
  notice_places(hass, kind)  where the house's notices go now (alarms and the robovac's beacon: kind "alarm"; Vacation
                             Mode turned off: "vacation"): the places the Follow alerts are saved to send to, read now (an
                             owner's choice, so a phone changed in Follow changes them, as before), the ones an
                             administrator added in Settings (notice_targets), and, for an alarm in a house whose Follow
                             alerts have no place at all, the one saved at the update (notice_fallback). Vacation Mode
                             never had that stand-in, and has none. Before the house is saved: v0.38.374's rule.
  async_freeze(hass)         saves the old pick, once, when the house has settled: Home Assistant started, PadSpan's
                             stores loaded, no integration that may give a notify target still setting up or retrying,
                             and the same answer read twice a check apart. Worked out from what the house HAS (every
                             enabled notify entity, up or not; the services), never from what answers at that second. A
                             settled house with nobody to pick is saved to nobody, for good: the owner picks.
  problem(hass, pairs, kept) why a list can't be saved, or None. A place saved before is kept as it is; only a new or
                             changed one is checked, and only for what cannot work.

Nothing the update writes changes the fields an older PadSpan, or the update itself, reads: notify_service and email
stay as they were, so working anything out again (a restore of the settings alone, a save that half failed, a trip to
0.38.360 and back) gives the same answer, never "the saved ones plus the old pick".
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from .const import DATA_ALERTS, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

MAX_RECIPIENTS = 10      # one alert's list, and the notices' added ones: more rows than a form shows on one screen
_TEXT_MAX = 254          # the longest address (RFC 5321), and longer than any notify target's name
FOLLOW_TARGETS_MAX = 5   # the Follow alerts a notice of the house reads, as alert_store.follow_alert_targets always did
# How often an unsaved house is looked at again. It only sets how soon: the old pick is saved when two readings this
# far apart agree, and until then everything goes exactly as before. Home Assistant's own setup retry starts at seconds
# and grows; a minute is between its early tries.
CHECK_EVERY_S = 60
_DATA_SEEN = "_alert_recipients_seen"     # (the last reading, when): two readings agree only CHECK_EVERY_S / 2 apart or more
_DATA_TIMER = "_alert_recipients_timer"


def _pair(value: Any) -> tuple[str, str] | None:
    """(target, address) from a saved or sent pair; None when it is none."""
    if isinstance(value, dict):
        value = (value.get("target"), value.get("address"))
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(isinstance(v, str) or v is None for v in value):
        return None
    target, address = (str(v or "").strip() for v in value)
    if len(target) > _TEXT_MAX or len(address) > _TEXT_MAX:
        return None
    return target, address


def clean(value: Any) -> list[tuple[str, str]] | None:
    """A list of pairs as saved or sent, each once, in order, rows with nothing in them left out; None when it is not
    such a list at all."""
    if not isinstance(value, (list, tuple)):
        return None
    out: list[tuple[str, str]] = []
    for item in value:
        p = _pair(item)
        if p is None:
            return None
        if any(p) and p not in out:
            out.append(p)
    return out


def _once(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [p for i, p in enumerate(pairs) if p not in pairs[:i]]


def _old_fields(cfg: dict[str, Any]) -> tuple[str, str]:
    return str(cfg.get("notify_service") or "").strip(), str(cfg.get("email") or "").strip()


def decided(cfg: Any) -> bool:
    """Its places are saved (by the owner's form or at the update) and no older PadSpan changed the alert since."""
    return isinstance(cfg, dict) and isinstance(cfg.get("recipients"), list) and _pair(cfg.get("recipients_of")) == _old_fields(cfg)


def recipients(cfg: Any) -> list[tuple[str, str]]:
    """A Follow alert's saved places: its list, or its one chosen target; [] when nobody is chosen (saved so, or on
    Auto-detect and not saved yet)."""
    if not isinstance(cfg, dict):
        return []
    if decided(cfg):
        return clean(cfg.get("recipients")) or []
    old = _old_fields(cfg)
    return [old] if old[0] else []


def waiting(cfg: Any) -> bool:
    """On Auto-detect and not saved with its places yet: it goes by v0.38.374's rule until it is."""
    return isinstance(cfg, dict) and not decided(cfg) and not _old_fields(cfg)[0]


def with_recipients(cfg: dict[str, Any], pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """`cfg` saved by the owner to these places: the list, and in the fields an older PadSpan reads (notify_service,
    email) the first of them, all it can send to. Changes and returns `cfg`."""
    cfg["recipients"] = [list(p) for p in pairs]
    cfg["notify_service"], cfg["email"] = pairs[0] if pairs else ("", "")
    cfg["recipients_of"] = list(_old_fields(cfg))
    return cfg


def alert_places(hass: Any, cfg: Any) -> list[tuple[str, str]]:
    """Where this Follow alert goes now (see the module's words)."""
    if not waiting(cfg):
        return recipients(cfg)
    try:
        worked = todays_alert_pick(hass, cfg)
    except Exception:  # noqa: BLE001 — not worked out: nobody this time, as an error before
        _quiet_error("alert_recipients:old_rule")
        return []
    return worked[0] if worked else []


def _settings(hass: Any) -> dict[str, Any]:
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    data = getattr(st, "data", None)
    return data if isinstance(data, dict) else {}


def _configs(hass: Any) -> dict[str, Any] | None:
    store = (hass.data.get(DOMAIN) or {}).get(DATA_ALERTS)
    data = getattr(store, "data", None) if store is not None else None
    return data if isinstance(data, dict) else None


def _from_follow(hass: Any, cfg: dict[str, Any]) -> tuple[list[tuple[str, str]], Any]:
    """(what this Follow alert gives the house's notices, what counts it once among the first FOLLOW_TARGETS_MAX):
    the places it is saved to send to; for one saved at the update and not changed since, what the notices took from
    it then (notice_places: an address typed with Auto-detect gave them the old pick as well); for one still waiting,
    v0.38.374's rule for it."""
    orig = _old_fields(cfg)
    if decided(cfg):
        rows = clean(cfg.get("recipients")) or []
        if isinstance(cfg.get("picked_at_update"), list) and rows == (clean(cfg["picked_at_update"]) or []):
            return clean(cfg.get("notice_places")) or [], ("fields", orig)
        return rows, ("rows", tuple(rows))
    if orig[0]:
        return [orig], ("fields", orig)
    if not any(orig):
        return [], None
    return todays_notice_pick(hass, [orig]) or [], ("fields", orig)


def follow_places(hass: Any) -> list[tuple[str, str]] | None:
    """The places the Follow alerts give the house's notices now; None when the alerts are not loaded."""
    configs = _configs(hass)
    if configs is None:
        return None
    places: list[tuple[str, str]] = []
    counted: list[Any] = []
    for cfg in configs.values():
        if not isinstance(cfg, dict):
            continue
        rows, key = _from_follow(hass, cfg)
        if not rows or key in counted:
            continue
        if len(counted) >= FOLLOW_TARGETS_MAX:
            break
        counted.append(key)
        places += rows
    return _once(places)


def notice_places(hass: Any, kind: str = "alarm") -> list[tuple[str, str]]:
    """Where a notice of the house goes now (see the module's words). The alerts not loaded yet: nobody, so Home
    Assistant's own notification shows it, and an alarm is said again once they are and the house is saved."""
    data = _settings(hass)
    try:
        if data.get("notice_fallback") is None:
            if _configs(hass) is None:
                return []
            from .alert_store import follow_alert_targets  # noqa: PLC0415
            targets = follow_alert_targets(hass, FOLLOW_TARGETS_MAX)
            if not targets and kind == "vacation":
                return []
            return todays_notice_pick(hass, targets or [("", "")]) or []
        places = follow_places(hass) or []
        if not places and kind != "vacation":
            places = clean(data.get("notice_fallback")) or []
        return _once(places + (clean(data.get("notice_targets")) or []))
    except Exception:  # noqa: BLE001 — nobody: Home Assistant's own notification shows it
        _quiet_error("alert_recipients:notice_places")
        return []


# ── v0.38.374's rule ────────────────────────────────────────────────────────
# By the functions it used (presence_coordinator: _suggested_targets, address_targets, _told_by), from the same
# decisions: an alert's (async_send_follow_alert), and a notice's (async_send_follow_notice over Follow's targets, or
# the pick with none). An address is kept as the recipient ("", address), as it went: through the first that took it.
# `has`: the targets the house HAS, every enabled notify entity whatever its state (for saving it), else the ones with
# a state now (at a send). Whether one is up (a mailbox known, a target that took a notice) is read as it is: saving
# waits until the house has settled and two readings agree, so that is how v0.38.374 found it from then on.

def _as_pair(hass: Any, call: tuple[str, str, dict[str, Any]]) -> tuple[str, str]:
    """The old pick's call (service, its name or the entity, its data) as the chosen target that makes it. A legacy
    service is named "notify.<name>", as the picker saves it, unless a notify entity has that id: then by its bare
    name, which the chosen path sends to as the service."""
    svc, label, data = call
    if "entity_id" in data:
        return label, ""
    entities = {s.entity_id for s in hass.states.async_all("notify")}
    return (svc if f"notify.{svc}" in entities else f"notify.{svc}"), ""


def _chosen_label(hass: Any, target: str, has: bool = False) -> str | None:
    """What the chosen path (async_send_follow_notify) sends a target through, as it answers it; None: not here."""
    from .presence_coordinator import _registered_notify_entities  # noqa: PLC0415
    services = hass.services.async_services().get("notify", {})
    slug = target.split(".", 1)[1] if target.startswith("notify.") else target
    entities = {s.entity_id for s in hass.states.async_all("notify")} | (set(_registered_notify_entities(hass)) if has else set())
    if target in entities and "send_message" in services:
        return target
    if slug and slug != "send_message" and slug in services:
        return slug
    if "." in target and not target.startswith("notify.") and hass.services.has_service(*target.split(".", 1)):
        return target
    return None


def sends_today(cfg: dict[str, Any]) -> bool:
    """Whether v0.38.374 sent this alert to anyone at all: an arrival or a leaving, or a room change with an address
    or a target (a room change with neither was never sent, and still is not: the coordinator's gate)."""
    ns, email = _old_fields(cfg)
    return bool(cfg.get("on_arrive") or cfg.get("on_depart") or (cfg.get("on_room_change") and (email or ns)))


def todays_alert_pick(hass: Any, cfg: dict[str, Any], has: bool = False) -> tuple[list[tuple[str, str]], bool] | None:
    """(whom v0.38.374 sent this alert to, whether that told the address typed); None when it can't be worked out:
    Auto-detect with no notify target here at all."""
    from .presence_coordinator import _address_targets, _suggested_targets  # noqa: PLC0415
    preferred, email = _old_fields(cfg)
    if preferred:
        return [(preferred, email)], bool(email)
    picks = _suggested_targets(hass, has)
    if not picks:
        return None
    # The address through the first that can be told it; the old pick as well unless Home Assistant knew the address.
    reach, known = _address_targets(hass, email, has) if email else ([], False)
    out = [("", email)] if reach else []
    if not (reach and known):
        out.append(_as_pair(hass, picks[0]))
    return _once(out), bool(reach)


def todays_notice_pick(hass: Any, targets: list[tuple[str, str]], has: bool = False) -> list[tuple[str, str]] | None:
    """Whom v0.38.374 sent a notice of the house to (async_send_follow_notice over `targets`: Follow's saved (target,
    address) pairs, or the pick when there were none): each chosen target; for one on Auto-detect the old pick, unless
    that very target had it already; and an address typed beside it as well, unless it was known to have it. None when
    it can't be worked out: a pick is needed and there is no notify target here at all."""
    from .alert_link import is_up  # noqa: PLC0415
    from .presence_coordinator import _address_targets, _suggested_targets, _told_by, _typed_address  # noqa: PLC0415

    def typed(t: tuple[str, str]) -> bool:
        return bool(t[1] and not t[0])

    def took(label: str | None) -> bool:
        """It took it: a target away (unavailable) or not here raised, and counted for nobody."""
        return bool(label) and is_up(hass, label)
    some = any(map(typed, targets))
    told: set[str] = set()
    plain: set[str] = set()
    out: list[tuple[str, str]] = []
    picks: list[Any] | None = None
    for preferred, email in sorted(targets, key=typed):
        if not preferred:
            picks = _suggested_targets(hass, has) if picks is None else picks
            if not picks:
                return None
            label = picks[0][1]
            if not (typed((preferred, email)) and label in told | plain):
                out.append(_as_pair(hass, picks[0]))
                if some and took(label):
                    told |= _told_by(hass, label, "")
                    plain |= {label}
        else:
            out.append((preferred, email))
            label = _chosen_label(hass, preferred, has)
            if some and took(label):
                told |= _told_by(hass, label, email)
                plain |= set() if email else {label}
        if typed((preferred, email)) and _typed_address(email) not in told:
            reach = _address_targets(hass, email, has)[0]
            if reach:
                out.append(("", email))
                label = reach[0][1]
                told |= {_typed_address(email), *(_told_by(hass, label, "") if label.startswith("notify.") else ())}
    return _once(out)


# ── Saving it, once the house has settled ───────────────────────────────────

def _may_give_notify(hass: Any, entry: Any) -> bool:
    """Whether a config entry's integration may give a notify target. Not known: it may."""
    try:
        from homeassistant.loader import async_get_loaded_integration  # noqa: PLC0415
        return bool(async_get_loaded_integration(hass, entry.domain).platforms_exists(("notify",)))
    except Exception:  # noqa: BLE001 — not known: waited for
        _quiet_error("alert_recipients:may_give_notify")
        return True


def unsettled(hass: Any) -> list[str]:
    """Why the house can't be saved now ([] when it can): Home Assistant still starting, PadSpan's settings or
    alerts not loaded, an integration that may give a notify target still setting up or retrying its setup, or an SMTP
    notify entity that is not up. That is the one kind whose being up changed whom v0.38.374 told (it decided whether
    an address typed with Auto-detect was known, and so whether the old pick got the alert too); one down for good keeps
    the house on v0.38.374's rule, as it was, and Settings names it."""
    from .alert_link import is_up, notify_entry  # noqa: PLC0415
    from .presence_coordinator import _registered_notify_entities, ha_started  # noqa: PLC0415
    if not ha_started(hass):
        return ["starting"]
    if not _settings(hass) or _configs(hass) is None:
        return ["loading"]
    out = []
    try:
        for entry in hass.config_entries.async_entries():
            state = getattr(getattr(entry, "state", None), "value", getattr(entry, "state", None))
            if state in ("setup_in_progress", "setup_retry") and _may_give_notify(hass, entry):
                out.append(str(getattr(entry, "domain", "")))
        ids = [s.entity_id for s in hass.states.async_all("notify")]
        for eid in ids + [e for e in _registered_notify_entities(hass) if e not in ids]:
            if getattr(notify_entry(hass, eid), "platform", None) == "smtp" and not is_up(hass, eid):
                out.append(eid)
    except Exception:  # noqa: BLE001 — not known: waited for
        _quiet_error("alert_recipients:settled")
        return ["unknown"]
    return out


def work_out(hass: Any) -> dict[str, Any]:
    """What saving the house now would write, from what it has: {"fallback": the notices' stand-in, or None when they
    are saved already, "alerts": {key: (places, what the notices take from it, the address never told or "")}}. Nobody
    to pick: nobody ([]). Read only from the alerts' own fields, so it gives the same answer every time."""
    out: dict[str, Any] = {"fallback": None, "alerts": {}}
    if _settings(hass).get("notice_fallback") is None:
        out["fallback"] = [list(p) for p in todays_notice_pick(hass, [("", "")], True) or []]
    for key, cfg in (_configs(hass) or {}).items():
        if not waiting(cfg):
            continue
        orig = _old_fields(cfg)
        worked = todays_alert_pick(hass, cfg, True) if sends_today(cfg) else None
        places, told = worked if worked else ([], False)
        notices = (todays_notice_pick(hass, [orig], True) or []) if any(orig) else []
        out["alerts"][key] = ([list(p) for p in places], [list(p) for p in notices], orig[1] if orig[1] and not told else "")
    return out


def _apply(hass: Any, worked: dict[str, Any]) -> tuple[bool, bool]:
    """Write what work_out gave, in memory: (the settings changed, the alerts changed)."""
    settings_changed = worked["fallback"] is not None
    if settings_changed:
        _settings(hass)["notice_fallback"] = worked["fallback"]
    configs = _configs(hass) or {}
    for key, (places, notices, unused) in worked["alerts"].items():
        cfg = configs.get(key)
        if not waiting(cfg):
            continue
        cfg["recipients"] = places
        cfg["recipients_of"] = list(_old_fields(cfg))
        cfg["picked_at_update"] = places
        cfg["notice_places"] = notices
        if unused:
            cfg["address_not_used"] = unused
    return settings_changed, bool(worked["alerts"])


def freeze(hass: Any) -> tuple[bool, bool]:
    """Work the house out and write it in memory now, settled or not (async_freeze waits for that)."""
    if not _settings(hass) or _configs(hass) is None:
        return False, False
    return _apply(hass, work_out(hass))


def pending(hass: Any) -> bool:
    """Something is still to be saved: the notices' stand-in, or an alert on Auto-detect."""
    return _settings(hass).get("notice_fallback") is None or any(waiting(c) for c in (_configs(hass) or {}).values())


async def async_freeze(hass: Any) -> None:
    """Look at the house: settled, and the same answer as at the last look (CHECK_EVERY_S before), then save it. The
    settings first, then the alerts: both are worked out from the alerts' own fields, so a start after either save
    failed works the other out again to the same answer. Then the alarms that only Home Assistant's own notification
    showed meanwhile are said to their places (flood_latch._say_first_notices). Looked at again until nothing is left."""
    dom = hass.data.setdefault(DOMAIN, {})
    try:
        if not pending(hass):
            _stop_checks(hass)
            return
        if unsettled(hass):
            dom.pop(_DATA_SEEN, None)
            _keep_checking(hass)
            return
        worked = work_out(hass)
        seen, now = json.dumps(worked, sort_keys=True), _now()
        last = dom.get(_DATA_SEEN)
        # Half a check apart at least: the start and the stores loading can both look within a second of each other.
        if not last or last[0] != seen or now - last[1] < CHECK_EVERY_S / 2:
            if not last or last[0] != seen:
                dom[_DATA_SEEN] = (seen, now)
            _keep_checking(hass)
            return
        settings_changed, alerts_changed = _apply(hass, worked)
    except Exception:  # noqa: BLE001 — nothing was written: looked at again
        _quiet_error("alert_recipients:freeze")
        return
    dom.pop(_DATA_SEEN, None)
    for changed, key, what in ((settings_changed, DATA_SETTINGS, "the house's notices"), (alerts_changed, DATA_ALERTS, "alerts on Auto-detect")):
        if not changed:
            continue
        try:
            await dom[key].store.async_save(dom[key].data)
            _LOGGER.info("PadSpan: %s are saved to the targets they went to before the update", what)
        except Exception:  # noqa: BLE001 — written in memory; a file not written is worked out again, the same
            _quiet_error("alert_recipients:freeze_save")
    _stop_checks(hass)
    try:
        from .flood_latch import _say_first_notices  # noqa: PLC0415
        _say_first_notices(hass, only_shown=True)
    except Exception:  # noqa: BLE001 — said at the next start
        _quiet_error("alert_recipients:say_shown")


def _now() -> float:
    return time.monotonic()


def _keep_checking(hass: Any) -> None:
    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_DATA_TIMER):
        return
    try:
        from datetime import timedelta  # noqa: PLC0415
        from homeassistant.core import callback  # noqa: PLC0415
        from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
        dom[_DATA_TIMER] = async_track_time_interval(hass, callback(lambda _now: hass.async_create_task(
            async_freeze(hass), "padspan_ha alert recipients")), timedelta(seconds=CHECK_EVERY_S))
    except Exception:  # noqa: BLE001 — looked at again at the next start
        _quiet_error("alert_recipients:timer")


def _stop_checks(hass: Any) -> None:
    unsub = (hass.data.get(DOMAIN) or {}).pop(_DATA_TIMER, None)
    if unsub:
        unsub()


def async_setup_alert_recipients(hass: Any) -> None:
    """async_freeze once Home Assistant has started (now, if it has)."""
    from homeassistant.core import callback  # noqa: PLC0415
    from homeassistant.helpers import start as ha_start  # noqa: PLC0415
    ha_start.async_at_started(hass, callback(lambda _hass: hass.async_create_task(
        async_freeze(hass), "padspan_ha alert recipients")))


def async_stop_alert_recipients(hass: Any) -> None:
    _stop_checks(hass)


def notices_before(data: dict[str, Any], loaded: Any) -> None:
    """Settings from before notice_fallback (`loaded`, or none that could be read on an install that is not new): not
    saved yet (None), so the notices go by v0.38.374's rule until async_freeze saves them. A new install has nobody
    ([], the default). Changes `data`."""
    if not isinstance(loaded, dict) or "notice_fallback" not in loaded:
        data["notice_fallback"] = None


# ── The forms ───────────────────────────────────────────────────────────────

def suggestion(hass: Any) -> tuple[str, str] | None:
    """What Auto-detect would have picked, as a target: offered, never sent to by itself."""
    try:
        from .presence_coordinator import _suggested_targets  # noqa: PLC0415
        picks = _suggested_targets(hass, True)
        return _as_pair(hass, picks[0]) if picks else None
    except Exception:  # noqa: BLE001 — nothing is offered
        _quiet_error("alert_recipients:suggestion")
        return None


def can_take_address(hass: Any, target: str, address: str) -> bool:
    """Whether this target mails an address it is told: an SMTP or Google Mail service, or a group with one in it
    (a group hands it to each member), as the chosen path tells it; or a notify entity that is that mailbox (an entity
    takes none)."""
    from .alert_link import notify_owners  # noqa: PLC0415
    from .presence_coordinator import _mailboxes, _members, _typed_address  # noqa: PLC0415
    try:
        if _chosen_label(hass, target, True) == target and target.startswith("notify."):
            return _typed_address(address) in _mailboxes(hass, target, True)
        slug = target.split(".", 1)[1] if target.startswith("notify.") else target
        return bool(_members(hass, slug) & set(notify_owners(hass, "smtp", "google_mail")))
    except Exception:  # noqa: BLE001 — not known: not given it
        _quiet_error("alert_recipients:can_take_address")
        return False


def can_mail(hass: Any, address: str) -> bool:
    """Whether something here mails this address when told it (address_targets, as the house has its targets)."""
    from .presence_coordinator import _address_targets  # noqa: PLC0415
    return bool(_address_targets(hass, address, True)[0])


NOBODY = "Pick where to send this alert. Nobody gets it until you do."
OLD_PAGE = "This page is from before PadSpan was updated. Reload the page, then save again. Nothing was saved."


def problem(hass: Any, pairs: list[tuple[str, str]], *, needed: bool = True,
            kept: list[tuple[str, str]] = ()) -> tuple[str, dict[str, Any]] | None:
    """(code, the refusal: const.refusal, or {"message": NOBODY}) for a list that can't be saved; None when it can.
    `needed`: somebody must be on it (an alert with something ticked). `kept`: the places it was saved with: those
    stay as they are, whatever they are; only a new or changed one is checked, for what cannot work."""
    from .const import refusal  # noqa: PLC0415
    from .presence_coordinator import _typed_address, follow_target_allowed  # noqa: PLC0415
    if len(pairs) > MAX_RECIPIENTS and len(pairs) > len(kept):
        return "too_many", refusal("An alert can go to {n} places at most.", n=str(MAX_RECIPIENTS))
    if not pairs and needed:
        offered = suggestion(hass)
        if offered:
            return "no_target", refusal("Pick where to send this alert. Nobody gets it until you do. {target} is the one "
                                        "Auto-detect used.", target=offered[0])
        return "no_target", {"message": NOBODY}
    for target, address in pairs:
        if (target, address) in kept:
            continue
        if target and not follow_target_allowed(target):
            return "not_allowed", refusal("{target} is not a notification target: pick where to send from the list.", target=target)
        if address and not _typed_address(address):
            return "invalid_address", refusal("{address} is not one email address.", address=address)
        if address and not target and not can_mail(hass, address):
            return "no_mail_service", refusal("Nothing in your Home Assistant can mail {address}. Set up a mail service "
                                              "such as SMTP first, or pick where to send.", address=address)
        if address and target and not can_take_address(hass, target, address):
            return ("no_address_here", refusal("{target} can't mail an address. Put {address} on a row of its own: your "
                                               "mail service sends it.", target=target, address=address))
    return None


def send_problem(connection: Any, msg_id: Any, why: tuple[str, dict[str, Any]]) -> None:
    """problem's refusal, sent: a sentence with a value in it as its template, the one without as itself."""
    code, words = why
    if "translation_key" not in words:
        connection.send_error(msg_id, code, NOBODY)
        return
    connection.send_error(msg_id, code, **words)


def notices_view(hass: Any) -> dict[str, Any]:
    """Settings' "Where alarms go": {"follow": the Follow alerts' places, "fallback": the one saved for a house whose
    Follow alerts have none (None: not saved yet), "added": an administrator's, "unsettled": what it waits for}."""
    data = _settings(hass)
    fb = data.get("notice_fallback")
    return {"follow": [list(p) for p in (follow_places(hass) or [])], "fallback": None if fb is None else [list(p) for p in clean(fb) or []],
            "added": [list(p) for p in clean(data.get("notice_targets")) or []],
            "unsettled": unsettled(hass) if pending(hass) else []}
