# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Who an alert tells: chosen by the owner, saved, and shown. Never decided when it is sent.

Until 0.38.375 an alert with no target ("Auto-detect"), and the house's notices with no Follow target saved, worked out
whom to tell each time one was sent: the first notify target, one with "mail" in its name first, and an address typed
beside it handled by its own rules. So who was told changed when a notify target was added, renamed or removed, and
could be someone nobody named. The owner's decision (2026-12-24): freeze today's pick.

A recipient is a pair (notify target, address): one call through the chosen-target path every alert already has
(presence_coordinator.async_send_follow_notify), the address handed to that target as the one it mails. An alert and
the house's notices each keep a list of them:

  recipients(cfg)           a Follow alert's: cfg["recipients"], else its one chosen target (notify_service, email);
                            [] when nothing is chosen. An older PadSpan that changed notify_service or email since the
                            list was written (cfg["recipients_of"] no longer matches them) is believed instead.
  notice_recipients(hass)   the house's notices' (leak, smoke, gas and CO alarms, the robovac's beacon, Vacation Mode
                            turned off): settings notice_targets. [] when nothing is chosen: they show in Home
                            Assistant's own notifications, which only the house's people see.
  async_freeze(hass)        once, after Home Assistant has started: every alert on Auto-detect that sends something,
                            and the house's notices where nothing is saved yet (notice_targets None: a house from
                            before), saved with exactly whom the code before the update sent to (todays_alert_pick,
                            todays_notice_pick). A house with no notify target at all has nobody to work out: it is
                            looked at again at the next start, and sends nothing meanwhile, as the old code did.
  suggestion(hass)          what Auto-detect would have picked: OFFERED in the forms and in a refusal, never sent to.
  problem(hass, pairs)      why a list can't be saved, in plain words, or None. A typed address goes only to a
                            target that mails who it is told (SMTP, Google Mail, or the mail entity that is that
                            mailbox): it is one more recipient, told as well, never instead.
"""
from __future__ import annotations

import logging
from typing import Any

from .const import DATA_ALERTS, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

MAX_RECIPIENTS = 10      # one alert's list, and the notices': more rows than a form shows on one screen
_TEXT_MAX = 254          # the longest address (RFC 5321), and longer than any notify target's name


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


def _old_fields(cfg: dict[str, Any]) -> tuple[str, str]:
    return str(cfg.get("notify_service") or "").strip(), str(cfg.get("email") or "").strip()


def recipients(cfg: Any) -> list[tuple[str, str]]:
    """A Follow alert's chosen recipients. [] when nobody is chosen (an alert from before the update still to be
    worked out, or one nobody could be worked out for)."""
    if not isinstance(cfg, dict):
        return []
    old = _old_fields(cfg)
    saved = clean(cfg.get("recipients"))
    if saved and _pair(cfg.get("recipients_of")) == old:
        return saved
    return [old] if old[0] else []


def with_recipients(cfg: dict[str, Any], pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """`cfg` saved to these recipients: the list, and in the fields an older PadSpan reads (notify_service, email) the
    first of them, which is all it can send to. Changes and returns `cfg`."""
    cfg["recipients"] = [list(p) for p in pairs]
    cfg["notify_service"], cfg["email"] = pairs[0] if pairs else ("", "")
    cfg["recipients_of"] = list(_old_fields(cfg))
    return cfg


def notice_recipients(hass: Any) -> list[tuple[str, str]]:
    """Where the house's notices go: settings notice_targets; [] when nothing is chosen, or not yet worked out."""
    st = (hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
    return clean((getattr(st, "data", None) or {}).get("notice_targets")) or []


# ── What the code before the update sent to ─────────────────────────────────
# Worked out once, by the same functions it used (presence_coordinator: _suggested_targets, address_targets, _told_by),
# from the same decisions: an alert's (async_send_follow_alert, and the room alert that never went with neither an
# address nor a target), and a notice's (async_send_follow_notice over follow_alert_targets, or the pick with none). The
# one it tried first is the one: a target away now is still the one it would have gone to.

def _as_pair(hass: Any, call: tuple[str, str, dict[str, Any]], address: str) -> tuple[str, str]:
    """One of the old pick's calls (service, its name or the entity, its data) as the chosen pair that makes the same
    call. A legacy service is named "notify.<name>", as the picker saves it, unless a notify entity has that id: then
    by its bare name, which the chosen path sends to as the service."""
    svc, label, data = call
    if "entity_id" in data:
        return label, ""
    entities = {s.entity_id for s in hass.states.async_all("notify")}
    target = svc if f"notify.{svc}" in entities else f"notify.{svc}"
    return target, address.strip() if "target" in data else ""


def _chosen_label(hass: Any, target: str) -> str | None:
    """What the chosen path (async_send_follow_notify) sends a target through, as it answers it; None: not here."""
    services = hass.services.async_services().get("notify", {})
    slug = target.split(".", 1)[1] if target.startswith("notify.") else target
    if target in {s.entity_id for s in hass.states.async_all("notify")} and "send_message" in services:
        return target
    if slug and slug != "send_message" and slug in services:
        return slug
    if "." in target and not target.startswith("notify.") and hass.services.has_service(*target.split(".", 1)):
        return target
    return None


def _once(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [p for i, p in enumerate(pairs) if p not in pairs[:i]]


def sends_today(cfg: dict[str, Any]) -> bool:
    """Whether the code before the update sent this alert to anyone at all: an arrival or a leaving, or a room change
    with an address or a target (a room change with neither was never sent)."""
    ns, email = _old_fields(cfg)
    return bool(cfg.get("on_arrive") or cfg.get("on_depart") or (cfg.get("on_room_change") and (email or ns)))


def todays_alert_pick(hass: Any, cfg: dict[str, Any]) -> tuple[list[tuple[str, str]], bool] | None:
    """(whom the code before the update sent this alert to, whether that told the address typed); None when it can't
    be worked out: Auto-detect with no notify target here at all."""
    from .presence_coordinator import _address_targets, _suggested_targets  # noqa: PLC0415
    preferred, email = _old_fields(cfg)
    if preferred:
        return [(preferred, email)], bool(email)
    picks = _suggested_targets(hass)
    if not picks:
        return None
    # async_send_follow_alert: the address through the first that can be told it; the old pick as well unless Home
    # Assistant knew the address (then the address alone).
    reach, known = _address_targets(hass, email) if email else ([], False)
    out = [_as_pair(hass, reach[0], email)] if reach else []
    if not (reach and known):
        out.append(_as_pair(hass, picks[0], ""))
    return _once(out), bool(reach)


def todays_notice_pick(hass: Any, targets: list[tuple[str, str]]) -> list[tuple[str, str]] | None:
    """Whom the code before the update sent a notice of the house to (async_send_follow_notice over `targets`: Follow's
    saved (target, address) pairs, or the pick when there were none): each chosen target; for one on Auto-detect the
    old pick, unless that very target had it already; and an address typed beside it as well, unless it was known to
    have it. None when it can't be worked out: a pick is needed and there is no notify target here at all."""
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
            picks = _suggested_targets(hass) if picks is None else picks
            if not picks:
                return None
            label = picks[0][1]
            if not (typed((preferred, email)) and label in told | plain):
                out.append(_as_pair(hass, picks[0], ""))
                if some and took(label):
                    told |= _told_by(hass, label, "")
                    plain |= {label}
        else:
            out.append((preferred, email))
            label = _chosen_label(hass, preferred)
            if some and took(label):
                told |= _told_by(hass, label, email)
                plain |= set() if email else {label}
        if typed((preferred, email)) and _typed_address(email) not in told:
            reach = _address_targets(hass, email)[0]
            if reach:
                out.append(_as_pair(hass, reach[0], email))
                label = reach[0][1]
                told |= {_typed_address(email), *(_told_by(hass, label, "") if label.startswith("notify.") else ())}
    return _once(out)


def _due(cfg: Any) -> bool:
    """An alert still on Auto-detect that sends something: to be worked out."""
    return isinstance(cfg, dict) and not recipients(cfg) and sends_today(cfg)


def freeze_alert(hass: Any, cfg: dict[str, Any]) -> bool:
    """Save one alert on Auto-detect with whom it went to before the update; whether it was (False: no notify target
    to work it out from). One recipient goes in the fields an older PadSpan reads, so it sends to the same one; with
    two (an address and the old pick) those fields stay as they were, and an older PadSpan's own Auto-detect sends to
    the same two as long as the house's notify targets are as they are now."""
    worked = todays_alert_pick(hass, cfg)
    if worked is None:
        return False
    pairs, address_told = worked
    _ns, email = _old_fields(cfg)
    if not email and cfg.get("on_room_change"):
        cfg["on_room_change"] = False         # a room change with neither was never sent, and still is not
    if email and not address_told:
        cfg["address_not_used"] = email       # typed, never told: no mail service here could send to it
    if len(pairs) == 1:
        with_recipients(cfg, pairs)
    else:
        cfg["recipients"] = [list(p) for p in pairs]
        cfg["recipients_of"] = list(_old_fields(cfg))
    cfg["picked_at_update"] = [list(p) for p in pairs]
    return True


def freeze(hass: Any) -> tuple[bool, bool]:
    """async_freeze's work, on the event loop and with no wait, so nothing is sent between the reading and the
    writing: (the settings changed, the alerts changed). The notices first: they are worked out from the alerts as
    they were."""
    dom = hass.data.get(DOMAIN) or {}
    st, store = dom.get(DATA_SETTINGS), dom.get(DATA_ALERTS)
    data = getattr(st, "data", None)
    configs = getattr(store, "data", None)
    if not isinstance(data, dict) or not isinstance(configs, dict):
        return False, False                   # not loaded yet: asked again when they are
    settings_changed = alerts_changed = False
    if data.get("notice_targets") is None:
        from .alert_store import follow_alert_targets  # noqa: PLC0415
        pick = todays_notice_pick(hass, follow_alert_targets(hass) or [("", "")])
        if pick is not None:
            data["notice_targets"] = data["notice_targets_at_update"] = [list(p) for p in pick]
            settings_changed = True
    for cfg in configs.values():
        if _due(cfg) and freeze_alert(hass, cfg):
            alerts_changed = True
    return settings_changed, alerts_changed


async def async_freeze(hass: Any) -> None:
    """Once Home Assistant has started (notify targets load during the start), and again after a restore: every alert
    and the notices still to be worked out are, and saved. Each is worked out once: a saved one has its recipients and
    is never looked at again, so a restart in the middle neither loses one nor does one twice."""
    from .presence_coordinator import ha_started  # noqa: PLC0415
    if not ha_started(hass):
        return
    try:
        settings_changed, alerts_changed = freeze(hass)
    except Exception:  # noqa: BLE001 — nothing was saved: the next start works it out again
        _quiet_error("alert_recipients:freeze")
        return
    dom = hass.data.get(DOMAIN) or {}
    for changed, key, what in ((settings_changed, DATA_SETTINGS, "the house's notices"), (alerts_changed, DATA_ALERTS, "alerts on Auto-detect")):
        if not changed:
            continue
        try:
            await dom[key].store.async_save(dom[key].data)
            _LOGGER.info("PadSpan: %s are saved to the targets they went to before the update", what)
        except Exception:  # noqa: BLE001 — worked out in memory; a file not written is worked out again at the next start
            _quiet_error("alert_recipients:freeze_save")


def async_setup_alert_recipients(hass: Any) -> None:
    """async_freeze once Home Assistant has started (now, if it has)."""
    from homeassistant.core import callback  # noqa: PLC0415
    from homeassistant.helpers import start as ha_start  # noqa: PLC0415
    ha_start.async_at_started(hass, callback(lambda _hass: hass.async_create_task(
        async_freeze(hass), "padspan_ha alert recipients")))


def notices_before(data: dict[str, Any], loaded: Any) -> None:
    """Settings from before notice_targets (`loaded`, or none that could be read on an install that is not new): not
    worked out yet (None), so async_freeze does it. A new install has nobody chosen ([], the default). Changes
    `data`."""
    if not isinstance(loaded, dict) or "notice_targets" not in loaded:
        data["notice_targets"] = None


# ── The forms ───────────────────────────────────────────────────────────────

def suggestion(hass: Any) -> tuple[str, str] | None:
    """What Auto-detect would have picked, as a pair: offered, never sent to by itself."""
    try:
        from .presence_coordinator import _suggested_targets  # noqa: PLC0415
        picks = _suggested_targets(hass)
        return _as_pair(hass, picks[0], "") if picks else None
    except Exception:  # noqa: BLE001 — nothing is offered
        _quiet_error("alert_recipients:suggestion")
        return None


def can_take_address(hass: Any, target: str, address: str) -> bool:
    """Whether this target mails an address it is told, so it can be one: an SMTP or Google Mail service (handed it,
    as the chosen path does), or a notify entity that is that mailbox (an entity takes none)."""
    from .alert_link import notify_owners  # noqa: PLC0415
    from .presence_coordinator import _mailboxes, _typed_address  # noqa: PLC0415
    try:
        if _chosen_label(hass, target) == target and target.startswith("notify."):
            return _typed_address(address) in _mailboxes(hass, target)
        slug = target.split(".", 1)[1] if target.startswith("notify.") else target
        return slug in notify_owners(hass, "smtp", "google_mail")
    except Exception:  # noqa: BLE001 — not known: not given it
        _quiet_error("alert_recipients:can_take_address")
        return False


OLD_PAGE = "This page is from before PadSpan was updated. Reload the page, then save again. Nothing was saved."


def problem(hass: Any, pairs: list[tuple[str, str]], *, needed: bool = True) -> tuple[str, dict[str, Any]] | None:
    """(code, the refusal in plain words: const.refusal) for a list that can't be saved; None when it can. `needed`:
    somebody must be on it (an alert with something ticked)."""
    from .const import refusal  # noqa: PLC0415
    from .presence_coordinator import _typed_address, follow_target_allowed  # noqa: PLC0415
    if len(pairs) > MAX_RECIPIENTS:
        return "too_many", refusal("An alert can go to {n} places at most.", n=str(MAX_RECIPIENTS))
    if not pairs and needed:
        offered = suggestion(hass)
        if offered:
            return "no_target", refusal("Pick where to send this alert. Nobody gets it until you do. {target} is the one "
                                        "Auto-detect used.", target=offered[0])
        return "no_target", refusal("Pick where to send this alert. Nobody gets it until you do.")
    for target, address in pairs:
        if not target:
            return "no_target", refusal("Pick the mail service that sends to {address}.", address=address)
        if not follow_target_allowed(target):
            return "not_allowed", refusal("{target} is not a notification target: pick where to send from the list.", target=target)
        if address and not _typed_address(address):
            return "invalid_address", refusal("{address} is not one email address.", address=address)
        if address and not can_take_address(hass, target, address):
            return "no_address_here", refusal("{target} can't send to an address. Leave the address empty for it, or pick a "
                                              "mail service for {address}.", target=target, address=address)
    return None
