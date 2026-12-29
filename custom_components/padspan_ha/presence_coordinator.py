# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""
PadSpan HA — Presence Coordinator
===================================
A DataUpdateCoordinator that polls the live snapshot and provides
{key: object_dict} data to sensor and device_tracker entities.

SMOOTHING PIPELINE (BLE objects only)
──────────────────────────────────────
Raw BLE RSSI is extremely noisy — a device standing still can swing ±10 dBm
between consecutive advertisements.  Without smoothing, the "current room" flickers
between adjacent rooms every few seconds.

Three-stage pipeline applied each poll cycle:

  Stage 1 — Kalman-filtered RSSI per source
    Replaces the fixed-alpha EMA with an adaptive Kalman filter that adjusts
    its gain based on estimated uncertainty.  This makes the filter more
    responsive to genuine movement while still rejecting momentary RF spikes.

    Kalman update per (device, scanner) pair:
        K = P / (P + R)                  # Kalman gain
        x = x + K * (rssi_raw - x)       # filtered estimate
        P = (1 - K) * P + Q              # error covariance

    Q (process noise) — how much the true RSSI is expected to vary per poll.
      Default 0.125.  Increase for faster response; decrease for more smoothing.
    R (measurement noise) — how noisy the raw measurement is.
      Default 8.0.  Increase for more smoothing; decrease for faster response.

    Sources that stop reporting are decayed toward -100 dBm and pruned when they
    fall below -95 dBm (~4–5 polls after last seen).

  Stage 1.5 — Room candidate
    Path A, spatial: with scanner positions and room geometry in the fabric,
    the device's (x, y) is solved from the on-floor scanners' distances
    (path-loss from ref_power / path_loss_exp) and the room whose polygon
    contains that point is the candidate. Path B, fallback: the room whose
    assigned scanner hears the device strongest (effective RSSI, with any
    learned cross-floor attenuation applied). A Gaussian distance scorer with
    a configurable width was described here for a long time; it was never
    what ran, and the knob has been removed.

    Optional k-NN override: if calibration fingerprint data (≥5 points) exists,
    at least two live scanners are in the query, and the k-NN confidence
    exceeds 0.30, the fingerprint result replaces the candidate.

  Stage 2 — Majority-vote window
    At each poll, the candidate room (from Stage 1.5 or k-NN) is added to a
    rolling window sized from Room Change Delay (room_change_delay_s, default
    40 s) over the poll interval (presence_poll_interval_s, default 5 s): 40 s
    at 5 s is a window of 8, and a room needs a simple majority (5) to win.
    A delay of 0 is a window of 1 — the first poll that agrees switches.
    _VOTE_WINDOW (5) / _VOTE_THRESHOLD (3) are only the fallback if that
    sizing fails. Stricter gates (indoor↔outdoor, distant rooms, a short
    dwell) can still ask for every vote in the window.

    The vote window is cleared when a device re-appears after being away, preventing
    stale votes from the previous location from influencing re-entry assignment.

HOME/AWAY PERSISTENCE
─────────────────────
Devices that disappear from the live snapshot are kept in the result dict for a
fixed grace of _AWAY_GRACE_S (120 s, converted to polls) so a momentary signal
gap does not end their presence; after it they are evicted.  Their age_s goes
on from the age they were last listed with, so one that was already away stays
away, and one evicted while still present is reported as departed.  (The old
signal_loss_linger_s setting that tuned this was retired in 0.20.16 and is not
read.)  Labelled devices also stay in the list through the object history, with
an age_s that keeps growing.  Entities read age_s and return "not_home" when
it exceeds the configured away timeout (Settings → Presence → Away timeout;
default 300 s / 5 min).  Entities never go "unavailable" — "not_home" is a
permanently valid HA state.

When ALL scanners go silent simultaneously (total signal dropout), the Kalman
filter decays toward -95 dBm instead of -100 dBm, preserving state ~3× longer
(~200-250 s vs ~70-80 s).  When some scanners are still active (genuine movement),
losing scanners still decay rapidly at -100 dBm for fast room switching.  The vote
window also skips None candidates during total silence, preserving the last
confirmed room assignment.

CONFIDENCE SCORE
─────────────────
Each poll computes room_confidence ∈ [0, 1] from the vote window (presence_rules.room_confidence):
    confidence = votes_for_the_room_shown / vote_window_size
At 1.0 the device has been in the room shown for every poll in the window.
At 0.33 (with window=3) only one poll agreed. While a move is pending or held
back it is still the room shown's share, so it reads low then.  Surface in automations via the
extra_state_attributes of sensor.{device}_area.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import math
import os
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN, DATA_SETTINGS, DATA_CALIBRATION, DATA_ADAPTIVE, DATA_MODEL,
    DATA_OBJECTS, DATA_CAPTURE, DATA_TRACEBACK, DATA_LOCATION_TRUTH, OUTSIDE_FLOOR_ID,
    DEFAULT_KALMAN_Q, DEFAULT_KALMAN_R,
    DEFAULT_REF_POWER, DEFAULT_PATH_LOSS_EXP,
)
from . import fabric_truth as _fabric_truth, still_watch as _still_watch
from . import house_shape as _house_shape, stairs_gate as _stairs_gate
from .beacon_drift import compute_drift_m, drift_severity
from .entity_identity import device_words
from .merge_guard import kept_keys, looked_after
from .perf_sampler import record_duration
from .settings_store import low_power_refresh_s
from .presence_rules import below_floor as _below_floor
from .ripple import KEPT_OUT as _RIPPLE_KEPT_OUT, kinds as _ripple_kinds
from .telemetry import enabled as _telemetry_on, HELD_READINGS_WORDS
from .presence_rules import (
    indoor_coverage_floor, is_outdoor_floor, modelled_coverage_floor, room_change_delay_s, vote_size, room_confidence,
    learning_vote_share,
    coverage_evidence, coverage_window_polls, loud_indoors, loudest_two, outdoor_attribution,
    outside_by_coverage, away_timeout_s, is_away, outside_area, room_or_outside, PARKED_ROOM,
)
from . import parked_things as _parked_things
from .quiet_errors import COUNTS as _QUIET_COUNTS, note as _quiet_error
from .util import mqtt_loaded

_LOGGER = logging.getLogger(__name__)

_SCAN_INTERVAL = timedelta(seconds=10)
# The per-object loop runs on Home Assistant's event loop in cpu_mode
# "shared". Once one has taken longer than this, it runs on the compute
# worker from then on (#91: a house next to a street took 13 s a cycle, with
# Home Assistant answering nothing meanwhile). A house's own few hundred
# devices take a few milliseconds and never get there.
_LOOP_ON_LOOP_MAX_S = 0.5

# ── Kalman / smoothing constants ─────────────────────────────────────────────
# Defaults — overridable via Settings → Presence → Signal Filter
_KALMAN_Q: float = DEFAULT_KALMAN_Q   # process noise
_KALMAN_R: float = DEFAULT_KALMAN_R   # measurement noise

# Rolling window for majority-vote room confirmation.
# Candidate room must win VOTE_THRESHOLD out of the last VOTE_WINDOW polls.
# At 10s/poll, window=5 means a room switch needs ~30s of consistent dominance.
_VOTE_WINDOW: int = 5
_VOTE_THRESHOLD: int = 3

# Adaptive learning: a room is learned from, and a move into it counts, once the device has been in it this long...
ADAPTIVE_DWELL_S: float = 120.0
# ...and it is a move only from a room left at most this long before (longer: it was away, not on its way).
ADAPTIVE_MOVE_GAP_S: float = 600.0
# A room whose motion sensor says nobody is there just now is asked again this often, for as long as the device stays.
ADAPTIVE_MOVE_ASK_S: float = 30.0


# Where somebody's errand begins: a showing in another room from this long up, and shorter than a stay
# (ADAPTIVE_DWELL_S), counts as neither rooms mixed up nor a move (_adaptive_move). The principle: a flicker and a real
# visit must never be counted as each other, so between "shown too briefly to be a stay" and "a stay" there is a band
# that counts as nothing, and the flicker limit never reaches into it. Half a stay splits the time under a stay evenly
# between that band and flicker; the half is a choice, not measured in any house (no house's data says where an errand
# begins). The cost, at a Room Change Delay from about 55 s up at a 5 s poll: a swing the vote takes its whole window to
# undo shows a minute or more, looks like an errand, and is not counted.
ADAPTIVE_ERRAND_S: float = ADAPTIVE_DWELL_S / 2
# The flicker limit is never under this: what it was, fixed, for every house before it followed the Room Change Delay.
# A shorter delay turns a swing back sooner, but a swing shown 30 s and straight back is still rooms mixed up, not an
# errand, so a house with a short delay keeps every flicker it had counted (the review of the rework, 2026-12-25: at a
# 20 s delay the limit had dropped to 25 s and two flickers in three went uncounted).
ADAPTIVE_FLICKER_MIN_S: float = 45.0


def adaptive_flicker_s(vote_window: int, poll_s: float) -> float:
    """Shown in another room for less than this and straight back: flicker. Longer, and somebody may really have gone
    there. A flicker is a swing the vote turns back itself, so it is shown no longer than the vote takes to do that:
    one window of polls (vote_size: the house's Room Change Delay over the poll), since a move back from a room just
    reached asks every vote in the window (_smooth_room's gate: a dwell under 30 s), and one poll for where in a poll
    the swing began and ended. 45 s at the default 40 s delay and 5 s poll, the fixed number it was before, and never
    under that at a shorter delay (ADAPTIVE_FLICKER_MIN_S); a house that lengthened its delay a little to calm a
    flicker still has its flicker counted. And it is shorter than anybody's
    errand (ADAPTIVE_ERRAND_S): with a long delay the vote's window outlasts a short errand, and a stay shown that long
    is as likely somebody fetching something, so it is not counted as rooms mixed up, at any delay."""
    return min(max((vote_window + 1) * poll_s, ADAPTIVE_FLICKER_MIN_S), ADAPTIVE_ERRAND_S)


# What can hold a device's move back once its vote is won, a word each (_hold_move): the vote's own gate (a move just
# after another, to a far room, outdoors or to another floor needs more votes: _smooth_room's _gate), still things
# stay where they are (positioning_stay_put), the room-connection graph (positioning_room_connections), a shut door
# (closed_doors_are_walls) and the stairs (positioning_stairs). While any of them holds, nothing learns from the room
# shown (_learns_here). Meanwhile the confidence is the room shown's share, whatever holds (room_confidence).
MOVE_HOLDS = ("velocity", "stay_put", "room_link", "door", "stairs")
_VOTE_GATE = "velocity"


# The calibration points' match says something about a floor from here (it may overrule a room from here too).
_KNN_SAYS: float = 0.30
# "Floor unsure" where the signal map never measured (_placed), held (_floor_unsure_hold): shown once the other floor's
# receivers have heard a device as well as its own floor's poll after poll for _ON_S, in one room, and gone at the first
# poll without it _OFF_S or more after the last one with it, at any poll interval (1 to 60 s). Measured on one house's
# week (2026-12-22, 51,082 placed minutes, a reading a minute): shown at once and gone at once, it came or went 478
# times, and 199 of the 251 times it showed it lasted one minute, 0.95 % of placed minutes in all. Held so, 85 or 103
# times, 9 or 22 of them one minute long, 0.55 or 0.46 % of placed minutes, and 16 or 14 of the 16 minutes a phone was
# in the room over the one shown (15 not held): the first where one reading without it is not yet a minute without it,
# the second where it is (a reading a minute cannot tell).
_FLOOR_UNSURE_ON_S: float = 45.0
_FLOOR_UNSURE_OFF_S: float = 60.0

# ── Floor selection ──────────────────────────────────────────────────────────
# A floor decision needs the same temporal discipline the other two stages
# already have: RSSI will not decay before _SILENCE_GRACE consecutive misses,
# and a room will not change before it wins the vote window. Floor selection
# had neither — it was recomputed from scratch every poll and compared on equal
# terms whether fifteen scanners had reported or two.
#
# All three numbers are in the same currency (dB of RSSI) and belong together,
# because a change of one without the others is what makes a floor either
# jittery or stuck.
_FLOOR_STICKY_DB: float = 4.0    # head start the currently-confirmed floor gets
_FLOOR_SWITCH_DB: float = 2.0    # margin a challenger needs BEYOND that head start
# How much of its USUAL evidence a device must hear before a floor CHANGE is
# allowed. Not an absolute count: a first attempt used one, and it was dead
# code — floor selection is only reached when at least three positioned
# scanners reported, so a floor of three could never bind. The quantity that
# actually distinguishes a gap from a move is RELATIVE. A device that normally
# hears twelve scanners and hears four this poll is in a gap; a device that
# only ever hears four is not, and must not be frozen for it.
_FLOOR_EVIDENCE_FRACTION: float = 0.5
# How fast that per-device expectation forgets. It rises to a new high at once
# and decays slowly, so one collapsed poll cannot drag the baseline down and
# re-open the very gap this exists to close, while a scanner genuinely removed
# from the house is adapted to within a minute or two.
_FLOOR_EVIDENCE_DECAY: float = 0.98

# ── Position plausibility ────────────────────────────────────────────────────
# The apparent speed a position step would imply, above which the step is
# treated as a bad measurement rather than as movement. Twice the α-β filter's
# 2.5 m/s walk clamp: the aim is to reject the impossible, not to argue with
# someone moving quickly, and a device in a car is genuinely fast.
_XY_JUMP_SPEED_MS: float = 5.0
# Consecutive rejections before an implausible position is believed anyway.
# A device switched off and carried elsewhere really does teleport, so the
# gate has to be stubborn, not immovable — the same shape as _SILENCE_GRACE.
_XY_JUMP_TOLERATE: int = 3

# RSSI threshold below which a silent source is pruned from the Kalman cache.
# Relaxed from -95 to -98 to preserve Kalman state longer across silent periods,
# giving ~7-8 polls (~70-80s) of memory instead of ~4-5 polls.
_EMA_PRUNE_DBM: float = -98.0

# Phantom RSSI injected each poll for sources that have gone silent (drives decay).
_EMA_SILENCE_DBM: float = -100.0

# A reading more than this many standard deviations (of the estimate plus
# the measurement noise) above a scanner's estimate is taken as movement and
# followed with at least _RISE_GAIN (_smooth_room, Stage 1).
_RISE_SIGMAS: float = 3.0
_RISE_GAIN: float = 0.8
# A drop further than this many standard deviations, with no move behind it,
# counts only as far as this: a multipath fade must not drag the estimate.
_FADE_SIGMAS: float = 2.0

# A source counts as silent after this many times its longest recent gap
# between adverts from the device (at least the 20 s grace, at most
# _SILENCE_CAP_S; _smooth_room). The record of the longest gap fades by
# _SILENCE_GAP_FADE with each new advert, so a scanner retuned to hear more
# is trusted again within a few minutes.
_SILENCE_GAPS: float = 2.5
_SILENCE_CAP_S: float = 120.0
_SILENCE_GAP_FADE: float = 0.9
# positioning_held_readings (_held_longer): the longest any reading stands after its receiver last heard the device,
# a quiet receiver's too: the five minutes after which the silence loop already deletes a silent receiver's reading.
_HELD_MAX_S: float = 300.0
# ...a receiver's usual gap between polls in which it hears anything at all: from the share of polls it did, a mean
# fading over about this long (_rx_note), so one outage of a few minutes in an hour barely moves it.
_RX_HABIT_S: float = 3600.0
# The margin the room vote asks of a move to another room on the same floor (Path B's hysteresis). With
# positioning_held_readings it is also how much louder the device must be heard elsewhere, this poll, than at the
# receiver it was loudest at for that receiver's held reading to stop standing (_held_longer).
_ROOM_HYST_DB: float = 3.0

# Number of consecutive missed polls before a device starts accumulating age_s.
# Away grace is expressed in SECONDS and converted to polls at runtime —
# poll-count constants would silently retune whenever the user changes
# presence_poll_interval_s (e.g. 12 polls = 2 min at 10 s but 12 min at 60 s).
_AWAY_GRACE_S: float = 120.0

# ── Background objects (issue #91) ───────────────────────────────────────────
# Near a busy street the object list holds thousands of devices nobody has
# identified, nearly all of them not heard for minutes or hours (the object
# history replays a day of them). Smoothing one of those works out a room
# nobody looks at, and doing it for all of them every poll was most of
# PadSpan's CPU: ~1,770 smoothing runs a poll for ~210 devices on the air.
# An unidentified BLE or iBeacon object not heard for this long is listed as
# it is, unsmoothed, and its smoothing state is let go. Heard again, it starts
# fresh — exactly what the re-entry reset below does for one back from away.
_BACKGROUND_AGE_S: float = 60.0


def mqtt_ready(hass: Any) -> bool:
    """Whether Home Assistant's MQTT can take a publish now. Its async_publish raises while MQTT is not set
    up or its setup is being retried (a broker it can't reach): every labelled device then failed on every
    update (the opt-in reports, 2026-11-27: up to 116,291 a day on one install). A publish while it is merely
    disconnected is dropped anyway (QoS 0), and the retained state goes out again on the next update. An HA
    without mqtt.is_connected publishes as before. MQTT not loaded is not set up, asked before any import."""
    if not mqtt_loaded(hass):
        return False
    try:
        from homeassistant.components.mqtt import is_connected  # noqa: PLC0415
    except ImportError:
        return True
    try:
        return bool(is_connected(hass))
    except (KeyError, AttributeError):  # hass.data[DATA_MQTT] or its client missing: MQTT not set up
        return False


def mqtt_fail_kind(err: BaseException) -> str:
    """Why one publish failed, as a report word: "ha" (Home Assistant refused it: MQTT not set up, a bad
    option), "value" (a topic or payload the broker library won't take), else "other". By class name, so no
    Home Assistant import is needed here."""
    names = {c.__name__ for c in type(err).__mro__}
    if "HomeAssistantError" in names:
        return "ha"
    return "value" if isinstance(err, (ValueError, TypeError)) else "other"


def mqtt_topic_slug(label: str) -> str:
    """A label as one MQTT topic level: lowercase, spaces as "_" — exactly
    the topic it always had, so nothing subscribed to it moves — with only
    the characters a publish topic cannot carry replaced: "#" and "+" are
    wildcards (the publish raised), "/" split the label into levels, and
    NUL is not allowed."""
    slug = str(label or "").lower().replace(" ", "_")
    for ch in ("#", "+", "/", "\x00"):
        slug = slug.replace(ch, "_")
    return slug


def obj_is_identified(obj: dict) -> bool:
    """Someone's object: labelled, identified, or a phone resolved through an IRK."""
    return bool(
        obj.get("user_label")
        or obj.get("identified")
        or obj.get("kind") == "private_ble"  # phone with IRK
    )


def is_background_object(obj: dict, kept: frozenset[str] | None) -> bool:
    """An object the per-object pipeline skips (see _BACKGROUND_AGE_S): a BLE
    or iBeacon object nobody looks after (merge_guard.looked_after over
    `kept`, merge_guard.kept_keys: pinned, followed, an alert, ...), not heard
    for _BACKGROUND_AGE_S. No age — an entity tracker, a test object — is
    never background; nor anything while `kept` could not be read (None)."""
    if obj.get("kind") not in ("ble", "ibeacon") or kept is None:
        return False
    age = obj.get("age_s")
    if not isinstance(age, (int, float)) or age < _BACKGROUND_AGE_S:
        return False
    return not looked_after(obj, kept)

# ── Velocity gate ────────────────────────────────────────────────────────────
# Prevents "teleportation" — objects jumping to non-adjacent rooms faster than
# physically possible.  After a room change is confirmed, any subsequent change
# within the cooldown window requires UNANIMOUS vote agreement (all votes must
# agree) instead of the normal majority threshold.  This makes it progressively
# harder to hop rooms in rapid succession.
#
# The distance component uses room centroids: distant rooms (centroid distance
# > _VG_ADJACENT_THRESHOLD in normalised [0,1] coords) also require unanimous
# agreement regardless of timing.  This catches slow-drift teleportation where
# a device creeps across the building over 30+ seconds without passing through
# intermediate rooms.
_VG_ADJACENT_THRESHOLD: float = 0.30  # normalised centroid distance — rooms within this are "adjacent"
_VG_ADJACENT_THRESHOLD_M: float = 8.0  # metres — Phase 2 real-world adjacency threshold
_ADJACENCY_SIGMOID_MID_M: float = 8.0  # metres — Phase 2 adjacency prior sigmoid midpoint

# ── Outdoor / isolated scanner penalties ─────────────────────────────────
_OUTDOOR_SCORE_DAMPING: float = 0.30  # multiply outdoor room scores by this when device is indoors
_ISOLATED_SCANNER_DAMPING: float = 0.50  # damping for scanners that are the only one on their floor
_ISOLATED_SCANNER_STRONG_DBM: float = -65.0  # RSSI above this = strong enough to override isolation damping

# ── Per-scanner reliability scoring (Phase 3) ────────────────────────────────
# Each scanner accumulates a rolling "disagreement" count — how often its best
# RSSI implies a different room than the consensus (confirmed room). A scanner
# implies a room for an object only when it is the one that hears that object
# best: it is judged on those objects, and not on the ones it merely overhears
# from another room.
# reliability = 1 / (1 + disagreement_rate)  where rate ∈ [0, 1].
# Shown only (the poll's scanner health, System Critics): it is not applied to
# any reading. It used to weaken a low scanner's readings in room scoring. But
# the figure takes the solve's own answer as the truth, so as a weight it
# weakened scanners that were right when the solve was wrong, and measured, it
# did not put more devices in the right room.
_RELIABILITY_WINDOW: int = 30         # rolling window size (polls)
_RELIABILITY_MIN_POLLS: int = 6       # min observations before the figure differs from 1.0

# ── k-NN live fingerprint gating ─────────────────────────────────────────────
# Minimum calibration points before k-NN is consulted for live room assignment.
_KNN_MIN_POINTS: int = 5
# Minimum LIVE scanners in the query vector before k-NN is consulted at all.
# One reading against several hundred fingerprints has no discriminating
# power: it matches whichever stored point happens to have that one scanner
# at about that level, and on a real house that was routinely an OUTDOOR
# point — so a beacon sitting in the Entry, heard by one scanner at -97 dBm
# for a poll, was assigned floor "__outside__" by k-NN while the room vote
# (correctly) never moved. Seventeen of twenty-two floor flips in a ten-minute
# capture were exactly this. Two is the smallest vector that can prefer one
# location over another; below it, k-NN has nothing to say and must say so.
_KNN_MIN_LIVE_SCANNERS: int = 2
# Minimum k-NN confidence [0, 1] required to override the Gaussian candidate.
# With the normalized confidence formula (mean-sq-error / REF_VARIANCE), a
# per-scanner RMS error of ~8 dBm gives ~28% confidence, ~5 dBm gives ~50%.
_KNN_LIVE_THRESHOLD: float = 0.15
# positioning_unsure: the nearest fingerprint's RSSI-shape confidence below
# which it is a poor match — 1/(1+mean_sq/25) at 8 dB RMS per scanner, the
# per-scanner spread calibration_store flags as high (HIGH_STD_DBM).
_UNSURE_FP_CONF: float = 1.0 / (1.0 + 8.0 ** 2 / 25.0)
# positioning_unsure: polls in a row of thin evidence for the same new room
# after which it counts anyway (a 2-scanner corner must still change rooms).
_UNSURE_HOLD_POLLS: int = 5
# A move whose new room's strongest scanner leads the shown room's by this
# much is a clear move: held for half of Room Change Delay (at least two
# polls) it is shown then, if the room is next door (_smooth_room). Well over
# the 3 dB hysteresis, so a doorway's near-tie is never clear.
_CLEAR_LEAD_DB: float = 8.0
# A move counts as one this house usually makes when at least this share of
# the moves out of the room (adaptive learning's counts) went there.
_USUAL_MOVE_SHARE: float = 0.10
# positioning_sensor_fusion: rooms within this many dB of the candidate's
# strongest scanner are close enough for sensors to break the tie.
_FUSION_MARGIN_DB: float = 3.0


# _room_centroids_from_maps and _room_from_bounds removed.
# Fabric is the sole authority: model.room_centroids_m() and model.beacon_room_from_geometry().


def _segments_intersect(
    ax: float, ay: float, bx: float, by: float,
    cx: float, cy: float, dx: float, dy: float,
) -> bool:
    """Return True if segment AB crosses segment CD.

    Standard orientation-test approach: a point P is "left of" or "right
    of" a directed line through two other points depending on the sign of
    the cross product of (line direction) x (direction to P). AB crosses
    CD exactly when A and B fall on OPPOSITE sides of line CD, AND C and D
    fall on opposite sides of line AB — checking one pair alone would also
    pass for two segments that merely come close without truly crossing
    (e.g. AB's line crosses CD's line, but outside CD's own extent).
    Feeds `_barrier_attenuation` below: an RF barrier (wall/door) attenuates
    a scanner-to-device signal only when the line between them actually
    crosses the barrier's drawn segment, not merely its infinite extension.
    """
    def _cross(o1x: float, o1y: float, o2x: float, o2y: float, o3x: float, o3y: float) -> float:
        return (o2x - o1x) * (o3y - o1y) - (o2y - o1y) * (o3x - o1x)
    d1 = _cross(cx, cy, dx, dy, ax, ay)
    d2 = _cross(cx, cy, dx, dy, bx, by)
    d3 = _cross(ax, ay, bx, by, cx, cy)
    d4 = _cross(ax, ay, bx, by, dx, dy)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and \
       ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return True
    return False


def _barrier_attenuation(
    sx: float, sy: float, s_floor: str,
    rx: float, ry: float, r_floor: str,
    barriers: list[dict],
) -> float:
    """Compute total RF attenuation (dBm) for barriers crossing the line from
    point (sx,sy) to point (rx,ry). Only considers barriers on the same floor."""
    total = 0.0
    for bar in barriers:
        _bar_floor = bar.get("floor_id") or bar.get("map_id", "")
        if _bar_floor != s_floor:
            continue
        pts = bar["points"]
        for i in range(len(pts) - 1):
            if _segments_intersect(sx, sy, rx, ry, pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1]):
                total += bar["attenuation_dbm"]
                break  # one crossing per barrier is enough
    return total


_MIN_RANGE_CAP_M = 50.0

# How far past the fabric's own room extent a solved position may sit before
# it stops being a position and becomes a solver artifact.  Covers wall
# thickness, doorways and approximate geometry — not 6 m into the garden.
_SITE_MARGIN_M = 3.0


def _site_range_cap(positions: dict[str, tuple[float, float, str]]) -> float:
    """Largest distance a single RSSI reading may claim, scaled to the site.

    The cap stops a noise-floor reading handing the solver a distance the
    building could never contain.  It has to follow the site: a house spans
    ~15 m, while one 100,000 m² commercial floor spans ~450 m corner to
    corner, and a fixed ceiling would flatten every genuinely distant scanner
    onto the same weight.

    Twice the scanner bounding-box diagonal, never below the historic 50 m —
    so every domestic install keeps exactly the behaviour it has today.
    """
    if not positions:
        return _MIN_RANGE_CAP_M
    xs = [p[0] for p in positions.values()]
    ys = [p[1] for p in positions.values()]
    diagonal = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    return max(_MIN_RANGE_CAP_M, 2.0 * diagonal)


def _slant_to_horizontal(d_slant: float, dz: float) -> float:
    """Project an RSSI slant range onto the horizontal plane (issue #54).

    d_h = sqrt(d² − dz²).  When the slant reading is shorter than the known
    vertical offset (measurement noise, or the device is directly under a
    ceiling scanner), the horizontal distance is ~0 — return a small floor
    rather than a complex number.  dz=0 is the exact 2D legacy behaviour.

    The projection is only half the story: a small d_h is also a *poorly
    determined* d_h.  See _range_weight, which carries that uncertainty into
    the solve so a near-vertical reading cannot outvote an honest one.
    """
    if not dz:
        return d_slant
    under = d_slant * d_slant - dz * dz
    return math.sqrt(under) if under > 0.09 else 0.3


def _range_weight(d_h: float, d_slant: float) -> float:
    """Least-squares weight (1/σ²) for one horizontal range estimate.

    RSSI ranging error is multiplicative — σ_d ∝ d — which is why near
    receivers are more reliable and the solve has always weighted by 1/d².
    Projecting to the horizontal plane amplifies that error by
    ∂d_h/∂d = d/d_h, so σ_h ∝ d²/d_h and the weight is d_h²/d⁴.

    For a same-floor scanner (d_h == d_slant) this reduces to exactly the
    legacy 1/d², so flat installs keep the behaviour they have today.  For a
    scanner nearly overhead or on another floor, d_h is a small difference of
    two large numbers: weighting by 1/d_h² handed those least-determined
    readings the *most* authority, and one hot cross-floor reading could
    outvote every honest scanner and snap the estimate onto its coordinates —
    routinely outside the building, and only on the polls where noise pushed
    that reading below its own vertical offset.
    """
    _d2 = max(d_slant * d_slant, 1e-6)
    # Written as d²·(d²+0.01) rather than d⁴ so that d_h == d_slant collapses
    # to the legacy 1/(d²+0.01) exactly, epsilon included.
    return (d_h * d_h) / (_d2 * (_d2 + 0.01))


# The largest positional uncertainty that still counts as a POSITION.
#
# Beyond this the solve has not located the device, it has merely failed to
# rule places out, and the honest output is the seed — a convex combination of
# receiver positions, i.e. "somewhere among these radios" — rather than a
# confident-looking point.
_POSITION_MAX_SIGMA_M = 5.0

# How far into the next room a solved position must be before it counts for
# that room rather than the one the device is shown in (_smooth_room, Path A):
# the metre twin of the strongest-scanner path's 3 dB.
_SPATIAL_HYST_M: float = 0.75

# ...or, for a room that reaches only a little way past the one shown, this
# share of that reach. A 2 m bathroom along a bedroom wall cannot be entered
# 0.75 m deep often enough: the solve scatters a metre or two, so a position
# in its far 1.25 m was too rare for a real stay to win the vote. A quarter of
# the way in counts there (0.5 m for 2 m); rooms reaching 3 m or more keep
# 0.75 m. A corridor reaches its whole length past a room beside it, so it
# keeps 0.75 m: in a corridor, a stay and a device just inside the next
# room's doorway look alike to the solve and to the scanners, and only the
# margin tells them apart.
_SPATIAL_HYST_SHARE: float = 0.25


def _spatial_hyst_m(new_geo: dict | None, shown_geo: dict | None) -> float:
    """How far into new_geo a solved position must be to count for it while
    the device is shown in shown_geo (_smooth_room, Path A)."""
    reach = _fabric_truth.room_reach_m(new_geo, shown_geo)
    if reach is None:
        return _SPATIAL_HYST_M
    return min(_SPATIAL_HYST_M, _SPATIAL_HYST_SHARE * reach)

# The standard error of a single range, in metres, below which we do not
# believe our own measurements.
#
# A least-squares fit reports the uncertainty implied by how well the data
# AGREE. With three ranges and two unknowns there is one degree of freedom, so
# ranges that are even roughly consistent produce a residual near zero — and
# since the geometric term is MULTIPLIED by that residual, a degenerate solve
# came out as exactly certain. Three receivers in a line, exact ranges, a point
# 200 m away that is determined only up to reflection across that line: sigma
# 0.0 m, published as fact.
#
# The residual may RAISE the uncertainty above what the radios can deliver. It
# must never lower it below. BLE ranging is a path-loss estimate off an RSSI
# that moves metres when a person turns around; 1.5 m is a conservative floor.
_RANGE_SIGMA_M = 1.5


def _position_sigma_m(x: float, y: float,
                      meas: list[tuple[float, float, float, float]]) -> float:
    """Standard error of a range-based fix, in metres. inf when undetermined.

    A least-squares solve returns a point whether or not the geometry
    determines one, which is the flaw that lets a refinement walk into a field:
    when every receiver lies in roughly the same direction the residual surface
    is FLAT along that direction, so moving the estimate further out costs
    almost nothing and nothing pulls it back.

    That flatness is not a mystery to be fenced off — it is measurable, and it
    is exactly what the covariance of the fit reports. Each range contributes a
    unit vector from the receiver to the estimate; those vectors are the rows of
    the Jacobian. Spread out, JᵀWJ is well conditioned and the fix is tight.
    All pointing one way, it is near-singular and sigma goes to infinity, which
    is the estimator saying "this is not determined" instead of guessing.

    sigma^2 = (weighted residual / dof) * trace((JᵀWJ)^-1), dof = n - 2.
    """
    n = len(meas)
    if n < 3:
        return math.inf
    a00 = a01 = a11 = 0.0
    wsum = 0.0
    for sx, sy, _d, w in meas:
        wsum += w
        dx, dy = x - sx, y - sy
        r = math.hypot(dx, dy)
        if r < 1e-6:
            continue
        jx, jy = dx / r, dy / r
        a00 += w * jx * jx
        a01 += w * jx * jy
        a11 += w * jy * jy
    det = a00 * a11 - a01 * a01
    if not math.isfinite(det) or det <= 1e-12:
        return math.inf                      # geometry does not determine a point
    trace_inv = (a00 + a11) / det            # trace of the 2x2 inverse
    dof = max(1, n - 2)
    resid = sum(w * (math.hypot(x - sx, y - sy) - d) ** 2 for sx, sy, d, w in meas)
    # Variance of unit weight, floored at the ranging noise we know we have.
    # Carrying the same weighting convention as `resid` keeps the two
    # comparable — the floor is what one _RANGE_SIGMA_M-sized error per range
    # would contribute. Without it a perfect fit reports perfect certainty and
    # the geometry term never gets to speak.
    var = max(resid / dof, (_RANGE_SIGMA_M ** 2) * (wsum / n))
    sigma_sq = var * trace_inv
    if not math.isfinite(sigma_sq) or sigma_sq < 0:
        return math.inf
    return math.sqrt(sigma_sq)


def _wls_refine(
    x0: float, y0: float, meas: list[tuple[float, float, float]], iters: int = 3
) -> tuple[float, float]:
    """Refine a position estimate via weighted-least-squares multilateration.

    meas: [(scanner_x, scanner_y, estimated_distance_m, weight)].  Runs
    Gauss-Newton iterations minimizing Σ wᵢ(‖x−pᵢ‖ − dᵢ)², with the weights
    supplied by _range_weight so a poorly-determined horizontal range cannot
    dominate.  Seeded at (x0, y0), typically the IDW centroid — unlike the
    centroid, the solution CAN sit between or outside the receivers.

    Damped (max 5 m movement per iteration) and conservative: on singular
    geometry (collinear receivers), non-finite results, or a refinement that
    fits the ranges WORSE than the seed did, returns the seed.
    """
    def _cost(px: float, py: float) -> float:
        return sum(
            w * (math.hypot(px - sx, py - sy) - d) ** 2 for sx, sy, d, w in meas
        )

    x, y = x0, y0
    for _ in range(iters):
        a11 = a12 = a22 = b1 = b2 = 0.0
        for sx, sy, d, w in meas:
            dx = x - sx
            dy = y - sy
            r = math.hypot(dx, dy)
            if r < 1e-6:
                continue
            ux = dx / r
            uy = dy / r
            resid = r - d
            a11 += w * ux * ux
            a12 += w * ux * uy
            a22 += w * uy * uy
            b1 += w * ux * resid
            b2 += w * uy * resid
        det = a11 * a22 - a12 * a12
        if abs(det) < 1e-9:
            break
        step_x = (a22 * b1 - a12 * b2) / det
        step_y = (a11 * b2 - a12 * b1) / det
        mag = math.hypot(step_x, step_y)
        if mag > 5.0:
            step_x *= 5.0 / mag
            step_y *= 5.0 / mag
        x -= step_x
        y -= step_y
        if mag < 0.05:
            break
    if not (math.isfinite(x) and math.isfinite(y)):
        return x0, y0
    # Gauss-Newton takes the full step regardless of whether it helps.  On
    # mutually inconsistent ranges — the normal state of BLE RSSI — that can
    # walk the estimate away from the seed while fitting the data no better.
    if _cost(x, y) > _cost(x0, y0):
        return x0, y0
    return x, y


def _floor_bounds_from_geometry(
    room_geometry: dict[str, Any],
) -> dict[str, tuple[float, float, float, float]]:
    """Per-floor (min_x, max_x, min_y, max_y) of the fabric's room polygons.

    This is the building's own extent, straight from the metric fabric — the
    only thing that knows how far the structure actually reaches.
    """
    bounds: dict[str, list[float]] = {}
    for geo in (room_geometry or {}).values():
        if not isinstance(geo, dict):
            continue
        fl = str(geo.get("floor_id", "") or "")
        pts: list[tuple[float, float]] = []
        if geo.get("type") == "circle":
            try:
                cx = float(geo.get("cx_m", 0))
                cy = float(geo.get("cy_m", 0))
                r = abs(float(geo.get("r_m", 0)))
            except (TypeError, ValueError):
                continue
            pts = [(cx - r, cy - r), (cx + r, cy + r)]
        else:
            for p in (geo.get("points_m") or []):
                try:
                    pts.append((float(p[0]), float(p[1])))
                except (TypeError, ValueError, IndexError):
                    continue
        if not pts:
            continue
        b = bounds.get(fl)
        for px, py in pts:
            if b is None:
                b = [px, px, py, py]
                bounds[fl] = b
            else:
                if px < b[0]:
                    b[0] = px
                if px > b[1]:
                    b[1] = px
                if py < b[2]:
                    b[2] = py
                if py > b[3]:
                    b[3] = py
    return {f: (b[0], b[1], b[2], b[3]) for f, b in bounds.items()}


def _within_floor_bounds(
    x: float,
    y: float,
    floor_id: str,
    bounds: dict[str, tuple[float, float, float, float]],
    margin: float = _SITE_MARGIN_M,
) -> bool:
    """Is this estimate inside the floor's own extent, plus a margin?

    A floor with no geometry cannot judge, so it accepts — never let a missing
    polygon suppress a position.
    """
    b = bounds.get(str(floor_id or ""))
    if not b:
        return True
    return (b[0] - margin) <= x <= (b[1] + margin) and (b[2] - margin) <= y <= (b[3] + margin)


class FollowNotifyNotSent(Exception):
    """A Follow alert (or Follow's Test) was not sent. `code` is why:
    not_found (the chosen target is not in HA), send_failed (its call
    failed), no_target (none is chosen: nothing is picked for it), not_allowed
    (not a kind of target the picker offers), unavailable (`target`, the one
    it would go to, can't take anything now: _async_notify)."""

    def __init__(self, code: str, message: str, target: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.target = target


def follow_target_allowed(target: str) -> bool:
    """Whether a Follow target is one of the kinds the picker
    (padspan_ha/notify_services_list) offers: a notify service or entity
    ("notify.<name>", or the bare legacy name), or another integration's
    "<domain>.send_message" (telegram_bot). Nothing else is called: a target
    is a free string anyone can save, and a script takes whatever it is sent.
    Empty is none chosen: nothing is sent to it (alert_recipients)."""
    t = (target or "").strip()
    if "." not in t:
        return True
    dom, svc = t.split(".", 1)
    return dom == "notify" or (svc == "send_message" and dom != "script")


class _Send:
    """One alert, or one notice of the house, being sent (one_send): the devices told in it, each with the place that
    told it (`row`: the place being sent now, set by async_send_follow_alert), and the place a skipped call repeated
    (`repeat`). It is that send's alone: open only until the send ends, and only in the task that sends it. A task or a
    timer started inside a send keeps a copy of the context (asyncio copies it), so it would find this record: there it
    is not live, and a send it makes starts its own."""

    def __init__(self) -> None:
        self.open = True
        self.task = asyncio.current_task()
        self.told: dict[str, Any] = {}
        self.row: Any = None
        self.repeat: Any = None

    def live(self) -> bool:
        return self.open and self.task is not None and asyncio.current_task() is self.task


_TOLD_IN_SEND: contextvars.ContextVar[_Send | None] = contextvars.ContextVar("padspan_told_in_send", default=None)


def _live_send() -> _Send | None:
    """The send this call is part of, or None (outside any, or a record copied into a task or timer it started)."""
    send = _TOLD_IN_SEND.get()
    return send if send is not None and send.live() else None


@contextlib.contextmanager
def one_send():
    """One alert, or one notice of the house, being sent: within it each device is told once (_async_notify), whatever
    names its places give it. Opened by the senders of one (async_send_follow_alert, alert_recipients.async_send_alert,
    async_send_follow_notice); inside another in the same task, it is that one. Outside any (a guest's alert, Tell a
    person, Yesterday at home: one target each) every call goes as asked. Yields the send's record (_Send); closed
    when the send ends, whatever ends it."""
    send = _live_send()
    if send is not None:
        yield send
        return
    send = _Send()
    token = _TOLD_IN_SEND.set(send)
    try:
        yield send
    finally:
        send.open = False
        _TOLD_IN_SEND.reset(token)


async def _async_notify(hass: HomeAssistant, svc: str, target: str, payload: dict[str, Any], link: str, **call: Any) -> None:
    """One call to a notify service, with `link` where its target can carry
    one (alert_link.carry). target: the service's name, or the entity's id.
    Every send to a notify target comes here, and here alone it is asked
    whether the target can take it (alert_link.is_up): Home Assistant skips
    an unavailable entity without a word, so a send to one went nowhere and
    was counted as sent. One that can't is not sent to, and raises
    FollowNotifyNotSent("unavailable"): nobody has it.
    Within one alert or notice (one_send), a device already told is not told again (alert_link.device_of: a phone
    named as its notify entity and as its Companion App service is one phone): it has it, so this returns as sent.
    Only a call that went counts: one that raised leaves the device to the next of its names."""
    from .alert_link import device_of, is_up  # noqa: PLC0415
    if not is_up(hass, target):
        raise FollowNotifyNotSent("unavailable", f"{target} is unavailable in Home Assistant", target)
    send = _live_send()
    device = device_of(hass, svc, target, payload) if send is not None else ""
    if device and device in send.told:
        send.repeat = send.told[device]
        return
    await _async_notify_call(hass, svc, target, payload, link, **call)
    if device:
        send.told[device] = send.row


async def _async_notify_call(hass: HomeAssistant, svc: str, target: str, payload: dict[str, Any], link: str, **call: Any) -> None:
    """_async_notify's call, the target up: through its phone's own service when it carries the link that way."""
    from .alert_link import _bump, carry  # noqa: PLC0415
    linked = await carry(hass, svc, target, payload, link)
    if linked and linked[0] != svc:
        # A phone picked as its entity, sent to through its own service. That
        # one is waited for, beside everything else, and the entity used as
        # ever if it fails.
        hass.async_create_task(_async_phone_or_entity(hass, linked, svc, payload, call), "padspan_ha alert to a phone")
        return
    if linked:
        try:
            await hass.services.async_call("notify", *linked, **call)
            _bump(hass, "alert_link_sent")
            return
        except Exception:  # noqa: BLE001
            # Not blocking, so a call raises only before it runs: nothing
            # went out, and it goes now as it did before there were links.
            _quiet_error("presence:alert_link_refused")
            _bump(hass, "alert_link_refused")
    await hass.services.async_call("notify", svc, payload, **call)


async def _async_phone_or_entity(
    hass: HomeAssistant, linked: tuple[str, dict[str, Any]], svc: str, payload: dict[str, Any], call: dict[str, Any],
) -> None:
    from .alert_link import _bump  # noqa: PLC0415
    try:
        await hass.services.async_call("notify", *linked, **{**call, "blocking": True})
        _bump(hass, "alert_link_sent")
        return
    except Exception:  # noqa: BLE001 — the Companion App raises only for a phone it did not send to
        _quiet_error("presence:alert_link_phone")
        _bump(hass, "alert_link_refused")
    try:
        await hass.services.async_call("notify", svc, payload, **call)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Alert not sent via %s: %s", payload.get("entity_id"), err)


def _suggested_targets(hass: HomeAssistant, has: bool = False) -> list[tuple[str, str, dict[str, Any]]]:
    """What Auto-detect picked from, in order, mail/smtp first by the name: (notify service, its name or the entity's
    id, the data that names it). Since 0.38.375 it sends only for an alert or notice not yet saved with its places
    (alert_recipients: v0.38.374's rule until then), it is what they are saved from once (async_freeze), and the
    suggestion a form offers. `has`: what the house HAS, not what answers this second: the entity registry's enabled
    notify entities as well, those without a state yet after the ones with one."""
    from .alert_link import is_mail  # noqa: PLC0415
    services = hass.services.async_services().get("notify", {})
    out: list[tuple[str, str, dict[str, Any]]] = []
    if "send_message" in services:
        ids = [s.entity_id for s in hass.states.async_all("notify")]
        if has:
            ids += [e for e in _registered_notify_entities(hass) if e not in ids]
        out += [("send_message", e, {"entity_id": e}) for e in ids]
    out += [(svc, svc, {}) for svc in services if svc != "send_message"]
    out.sort(key=lambda t: 0 if is_mail(t[1]) else 1)
    return out


# ── An address typed for an alert ───────────────────────────────────────────
# What the code before 0.38.375 did with an address typed beside Auto-detect, kept to work out once whom it told
# (alert_recipients.todays_alert_pick, todays_notice_pick), and to say whether a target can be given an address
# (alert_recipients.can_take_address). It is handed only to SMTP's and Google Mail's own services, which mail the
# recipient they are told (alert_link.notify_owners, never a name with "mail" in it: a group, a script and SendGrid
# take one and mail whom they like). A notify entity can't be told one, so it counts only when it is the mailbox at
# that address.

_ADDRESS_RE = re.compile(r"[^\s@<>()\[\],;:\"]+@[^\s@<>()\[\],;:\"']+")


def _typed_address(email: str) -> str:
    """The one address typed, in lower case; "" when it is none."""
    address = email.strip().lower()
    return address if len(address) <= 254 and _ADDRESS_RE.fullmatch(address) else ""


def _members(hass: HomeAssistant, label: str) -> set[str]:
    """A notify service, and every service in it when it is a group; not a
    member with data of its own, which can be another recipient."""
    from .alert_link import notify_owners  # noqa: PLC0415
    groups, out, todo = notify_owners(hass, "group"), set(), [label]
    while todo:
        svc = todo.pop()
        if svc not in out:
            out.add(svc)
            todo += [str(m.get("action") or m.get("service") or "") for m in getattr(groups.get(svc), "entities", None) or ()
                     if not m.get("data")]
    return out


def _registered_notify_entities(hass: HomeAssistant) -> list[str]:
    """The entity registry's notify entities that are not disabled, whatever their state."""
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        return [e.entity_id for e in er.async_get(hass).entities.values()
                if getattr(e, "domain", None) == "notify" and not getattr(e, "disabled_by", None)]
    except Exception:  # noqa: BLE001 — the states alone
        _quiet_error("presence:registered_notify")
        return []


def _mailboxes(hass: HomeAssistant, label: str, has: bool = False) -> set[str]:
    """The addresses a notify target mails when it is told none, as far as
    Home Assistant says: an SMTP entity's is in its unique id ("<entry>_<address>";
    its name has the sender's), an SMTP service has its list, and a group has its
    services'. Empty: not known. `has`: an entity that is down still has its mailbox."""
    from .alert_link import notify_entry, is_up, notify_owners  # noqa: PLC0415
    if label.startswith("notify."):
        entry = notify_entry(hass, label)
        if getattr(entry, "platform", None) != "smtp" or not (has or is_up(hass, label)):
            return set()
        uid, own = str(entry.unique_id), f"{getattr(entry, 'config_entry_id', None)}_"
        found = {uid[len(own):] if uid.startswith(own) else uid.partition("_")[2]}
    else:
        smtp = notify_owners(hass, "smtp")
        found = {a for svc in _members(hass, label) for a in getattr(smtp.get(svc), "recipients", None) or ()}
    return {str(a).strip().lower() for a in found} - {""}


def address_targets(hass: HomeAssistant, email: str, has: bool = False) -> tuple[list[tuple[str, str, dict[str, Any]]], bool]:
    """(the ones of _suggested_targets that can send to this address, its own
    mailbox first; whether Home Assistant knows the address: one of them is
    set up for it, and up). None when nothing here can send to it. Which of them mails an
    address is the one choice made when it is sent (alert_recipients: an address is
    the recipient, not the service). `has`: from every target the house has (_suggested_targets)."""
    from .alert_link import notify_owners  # noqa: PLC0415
    address = _typed_address(email)
    if not address:
        return [], False
    told, gmail = notify_owners(hass, "smtp", "google_mail"), notify_owners(hass, "google_mail")
    slug = re.sub(r"[^a-z0-9]+", "_", address).strip("_")        # a Gmail service is named after its account
    own, able = [], []
    for svc, label, data in _suggested_targets(hass, has):
        mine = address in _mailboxes(hass, label)
        if not data and label in told:
            mine = mine or (svc == slug and svc in gmail)
            (own if mine else able).append((svc, label, {"target": email.strip()}))
        elif data and mine:
            own.append((svc, label, data))
    return own + able, bool(own)


def _address_targets(hass: HomeAssistant, email: str, has: bool = False) -> tuple[list[tuple[str, str, dict[str, Any]]], bool]:
    """address_targets; nothing when it can't be worked out."""
    try:
        return address_targets(hass, email, has)
    except Exception:  # noqa: BLE001
        _quiet_error("presence:address_targets")
        return [], False


def _told_by(hass: HomeAssistant, label: str, email: str) -> set[str]:
    """Who had a notice for certain once this target had taken it, as the code before 0.38.375 counted it (its
    notices left out the old pick, or the address, when it was told already): the target itself, and the addresses it
    mails. email: the one it was told, if any."""
    from .alert_link import is_up, notify_owners, phone_services  # noqa: PLC0415
    try:
        if not is_up(hass, label):
            return set()
        boxes = _mailboxes(hass, label)
        if email and not label.startswith("notify.") and label not in phone_services(hass):
            # Told an address: that one has it, and the service's own list only when that is all it is.
            mailed = _members(hass, label) & set(notify_owners(hass, "smtp", "google_mail"))
            address = _typed_address(email) if mailed else ""
            return {address, *([label] if label in mailed and boxes == {address} else [])} - {""}
        return {label, *boxes}
    except Exception:  # noqa: BLE001 — nobody is taken as told
        _quiet_error("presence:notice_told")
        return set()


async def async_send_to(
    hass: HomeAssistant, place: tuple[str, str], title: str, message: str, context: Any = None, *, link: str = "",
) -> str:
    """One recipient (alert_recipients): a chosen target, told the address beside it if there is one
    (async_send_follow_notify); or an address on its own, mailed by the first service here that mails who it is told
    and takes it (address_targets: its own mailbox first). Which service mails an address is the one thing chosen at
    the send: the address is the recipient. What it went through; raises FollowNotifyNotSent ("no_carrier": nothing
    here could mail the address)."""
    target, address = place
    if target:
        return await async_send_follow_notify(hass, target, address, title, message, context, link=link)
    for svc, label, data in _address_targets(hass, address)[0]:
        try:
            await _async_notify(hass, svc, label, {"title": title, "message": message, **data}, link, context=context)
            return label
        except Exception:  # noqa: BLE001 — the next one that can mail it
            _quiet_error("presence:address_carrier")
    raise FollowNotifyNotSent("no_carrier", "nothing in Home Assistant could mail the address", address)


async def async_send_follow_alert(
    hass: HomeAssistant, pairs: list[tuple[str, str]], title: str, message: str,
    context: Any = None, *, link: str = "", repeats: dict[int, tuple[str, str]] | None = None,
) -> list[tuple[str, str, str, FollowNotifyNotSent | None]]:
    """A Follow alert's places, and Follow's Test: to each (alert_recipients.async_send_alert), through async_send_to,
    and to nobody else, each device once (one_send). The answer, one for each: (target, address, what it went through
    or "", why not or None). `repeats` (Follow's Test), when given, is filled with {the index of a place that was not
    called: the earlier place that told the same device}, so the Test says so of that row instead of "sent"."""
    out: list[tuple[str, str, str, FollowNotifyNotSent | None]] = []
    with one_send() as send:
        for i, (target, address) in enumerate(pairs):
            send.row, send.repeat = (target, address), None
            try:
                label = await async_send_to(hass, (target, address), title, message, context, link=link)
                out.append((target, address, label, None))
                if repeats is not None and send.repeat is not None:
                    repeats[i] = send.repeat
            except FollowNotifyNotSent as err:
                out.append((target, address, "", err))
            except Exception as err:  # noqa: BLE001 — the call's own: the others still go
                out.append((target, address, "", FollowNotifyNotSent("send_failed", f"{target or 'an address'}: {err}", target)))
    return out


def ha_started(hass: HomeAssistant) -> bool:
    """Home Assistant has finished starting (its started event has fired). Only then can a notice's targets be judged:
    while it starts, notify entities and services are still loading, so one not up yet says nothing about a minute
    later. Asked through async_at_started, as everything else here waits for the start."""
    from homeassistant.core import callback  # noqa: PLC0415
    from homeassistant.helpers import start as ha_start  # noqa: PLC0415
    now: list[bool] = []
    unsub = ha_start.async_at_started(hass, callback(lambda _hass: now.append(True)))
    if not now and unsub:
        unsub()                     # only the answer was wanted, not a call at the start
    return bool(now)


def _notice_counted(hass: HomeAssistant, kind: str, what: str, result: str, again: bool) -> str:
    """The opt-in report's count of a notice about the house (telemetry.HOUSE_NOTICE_EVENTS), once per notice: its
    outcome, and "later" when it waits to be said again by this sender (Home Assistant starting, or the alerts not
    loaded and the notice held), whose second call counts the outcome. `again`: said again by its own sender (an
    alarm's first notice its latch repeats), counted at its first say only. The robovac's notice is told by `what`
    (its caller gives no kind). A counting error never touches the notice. Returns `result`."""
    if not again:
        try:
            from .telemetry import count_house_notice  # noqa: PLC0415
            count_house_notice(hass, "vacation" if kind == "vacation"
                               else "robovac" if what == "Robovac beacon notice" else "alarm", result)
        except Exception:  # noqa: BLE001 — a count, never the notice
            _quiet_error("presence:notice_count")
    return result


async def async_send_follow_notice(
    hass: HomeAssistant, title: str, message: str, what: str, link: str = "", *, notification_id: str,
    kind: str = "alarm", held: bool = True, again: bool = False,
) -> str:
    """A notice that isn't about one device (an alarm, the robovac's beacon,
    Vacation Mode) to where the house's notices go (alert_recipients.async_send_notice: the Follow alerts' places, read
    now, and the ones an administrator added; v0.38.374's own loop until the house is saved; `kind` "vacation" has
    no stand-in when there is none, as ever):
    "sent" if a target took it, "shown" if none did and Home Assistant's own notification shows it, ""
    if not even that. `what`: what it is, for the log.
    Such a notice is about the house and is said once, so it is never lost:
    when every target is away, refused it or is gone, or none is chosen, Home
    Assistant's own notification (`notification_id`, so a later one replaces
    it) shows it. Only the house's own people see that one, so nobody new is
    told, and nothing else stands in. A notice to one chosen target (a Follow
    alert, a guest's, Yesterday at home, Tell a person) reaches that target or
    nobody, and its sender says which.
    Never judged while Home Assistant starts (ha_started): asked then, the
    notice is sent as here once it has started, and the answer is "later".
    Nor while PadSpan's alerts have not loaded (alert_recipients.NOT_KNOWN): nobody is sent it, Home Assistant's
    notification shows it ("shown"), and it is said once to all its places when they have loaded: kept for that
    (`held`, alert_recipients.hold_notice), but for an alarm's first notice, which its latch says again.
    The opt-in report counts each notice once (_notice_counted; `again`: a notice its caller says again)."""
    if not ha_started(hass):
        from homeassistant.core import callback  # noqa: PLC0415
        from homeassistant.helpers import start as ha_start  # noqa: PLC0415
        ha_start.async_at_started(hass, callback(lambda _hass: hass.async_create_task(async_send_follow_notice(
            hass, title, message, what, link, notification_id=notification_id, kind=kind, held=held, again=again))))
        return _notice_counted(hass, kind, what, "later", again)
    from .alert_recipients import NOT_KNOWN, async_send_notice, hold_notice  # noqa: PLC0415
    try:
        with one_send():                        # each device once, whichever of its names its places give
            sent = await async_send_notice(hass, title, message, what, link, kind)
    except Exception:  # noqa: BLE001 — where it goes not known: shown now, said once it is
        _quiet_error("presence:notice_send")
        sent = NOT_KNOWN
    kept = False
    if sent is NOT_KNOWN:
        if held:
            hold_notice(hass, {"title": title, "message": message, "what": what, "link": link,
                               "notification_id": notification_id, "kind": kind, "held": held})
            kept = True             # said again once the alerts have loaded: that call counts what came of it
    elif sent:
        return _notice_counted(hass, kind, what, "sent", again)
    shown = ""
    try:
        from homeassistant.components.persistent_notification import async_create  # noqa: PLC0415
        from .alert_link import in_notification  # noqa: PLC0415
        async_create(hass, in_notification(message, link), title=title, notification_id=notification_id)
        shown = "shown"
    except Exception:  # noqa: BLE001
        _quiet_error("presence:notice_shown")
    _notice_counted(hass, kind, what, "later" if kept else shown, again)
    return shown


async def async_send_follow_notify(
    hass: HomeAssistant, preferred: str, email: str, title: str, message: str,
    context: Any = None, *, blocking: bool = False, link: str = "",
) -> str:
    """Send one alert to one chosen target: the one dispatch Follow's alerts and its Test button
    (both through async_send_follow_alert) share with every other notice, so a
    Test that passes is an alert that arrives. A chosen target is tried as a
    notify entity (send_message), a legacy notify service (told `email`, the address it mails, if there is one),
    then another integration's send service — and only it. None chosen: nobody is sent to ("no_target"); nothing is
    picked for it.
    `context` is the person's who asked (the Test button), so Home Assistant
    checks the call against them; alerts have none, as automations do.
    `blocking`: wait for each call's answer, so one that fails raises here
    and Home Assistant does not write the failed call, message and all, to
    its log (Tell a person, tell.py); alerts are sent as they always were.
    `link`: the page the alert is about, a path in Home Assistant, carried as
    the target can (alert_link.carry). Not with `blocking`: see _async_notify.
    Returns what it was sent through, a target that could take it; raises
    FollowNotifyNotSent, "unavailable" when the one it goes to can't."""
    services = hass.services.async_services().get("notify", {})
    has_send_message = "send_message" in services
    entity_ids = [s.entity_id for s in hass.states.async_all("notify")]
    alert_data: dict[str, Any] = {"title": title, "message": message}
    wait: dict[str, Any] = {"blocking": True} if blocking else {}
    if not preferred:
        raise FollowNotifyNotSent("no_target", "no notification target is chosen")
    if not follow_target_allowed(preferred):
        raise FollowNotifyNotSent("not_allowed", f"{preferred} is not a notification target")
    # The picker saves "notify.<name>" for both kinds of target. Only one
    # that exists as a notify ENTITY goes through send_message: a phone
    # (mobile_app) is a legacy SERVICE, and send_message aimed at an
    # entity that does not exist logs and returns, no error — so an alert
    # to a chosen phone counted as sent and went nowhere. A legacy one is
    # called by its own name, with or without the prefix.
    slug = preferred.split(".", 1)[1] if preferred.startswith("notify.") else preferred
    last_err: Exception | None = None
    if preferred in entity_ids and has_send_message:
        try:
            # Message, title and the entity only: send_message refuses any
            # other key ("extra keys not allowed @ data['target']"), so an
            # email filled in as well failed every alert to the entity.
            await _async_notify(hass, "send_message", preferred, {**alert_data, "entity_id": preferred}, link, context=context, **wait)
            return preferred
        except FollowNotifyNotSent:
            raise                                   # away: nothing stands in, a service of its name neither
        except Exception as err:  # noqa: BLE001 — reported below
            last_err = err
    if slug and slug != "send_message" and slug in services:
        try:
            await _async_notify(hass, slug, slug, {**alert_data, "target": email} if email else alert_data, link,
                                context=context, **wait)
            return slug
        except Exception:  # noqa: BLE001
            _quiet_error("presence:follow_notify_service")
            try:
                await hass.services.async_call("notify", slug, alert_data, context=context, **wait)
                return slug
            except Exception as err:  # noqa: BLE001 — reported below
                last_err = err
    if "." in preferred and not preferred.startswith("notify."):
        # Another integration's send service the picker offers
        # (telegram_bot.send_message): called as itself.
        _dom, _svc = preferred.split(".", 1)
        if hass.services.has_service(_dom, _svc):
            try:
                await hass.services.async_call(_dom, _svc, alert_data, context=context, **wait)
                return preferred
            except Exception as err:  # noqa: BLE001 — reported below
                last_err = err
    # The chosen target is gone (phone renamed or removed) or its call
    # failed: counted as failed, never sent to some other phone or
    # mailbox instead.
    if last_err is not None:
        raise FollowNotifyNotSent("send_failed", f"{preferred}: {last_err}")
    raise FollowNotifyNotSent("not_found", f"{preferred} is not in Home Assistant")


# ── Yesterday at home (approved 2026-11-23, free, off by default) ───────────
# One short morning message about the day before, through Home Assistant
# notify: who came and went and when, guest tags that arrived or left, the
# rooms empty longest, and lights left on in rooms where nobody was. The
# figures are Traceback's for that day (traceback_store.day_summary), and the
# message links to Traceback on that day. Settings → Tracking → Phones and
# guest tags. The poll asks yesterday_due each time; it answers at once while
# off. The day told is saved before the message goes (yesterday_home_sent_day),
# so a restart never sends it twice. In English, as every PadSpan notification is.

YESTERDAY_LINES: tuple[str, ...] = ("comings", "guests", "empty_rooms", "lights", "energy")   # energy: only while Energy is on
LIGHT_LEFT_MIN_S = 1800.0     # on this long with nobody in the room: "left on"
EMPTY_ROOMS_SHOWN = 3
PEOPLE_SHOWN = 8
EVENTS_SHOWN = 6              # per person or guest
LIGHTS_SHOWN = 4


def yesterday_clock(spec: Any) -> int | None:
    """Minutes after midnight for "HH:MM", else None."""
    s = str(spec or "").strip()
    if len(s) != 5 or s[2] != ":" or not (s[:2] + s[3:]).isdigit():
        return None
    h, m = int(s[:2]), int(s[3:])
    return h * 60 + m if h < 24 and m < 60 else None


def _house_tz(hass: Any) -> Any:
    from zoneinfo import ZoneInfo  # noqa: PLC0415
    try:
        return ZoneInfo(getattr(hass.config, "time_zone", None) or "UTC")
    except Exception:  # noqa: BLE001 — an unknown zone name: the house's day as UTC's
        _quiet_error("presence:yesterday_tz")
        return ZoneInfo("UTC")


def yesterday_window(hass: Any, now_ts: float) -> tuple[str, float, float]:
    """("YYYY-MM-DD", start, end) of the day before now, midnight to
    midnight in Home Assistant's time zone (23 or 25 hours across a clock change)."""
    from datetime import datetime, time as dtime  # noqa: PLC0415
    tz = _house_tz(hass)
    today = datetime.fromtimestamp(now_ts, tz).date()
    day = today - timedelta(days=1)
    start = datetime.combine(day, dtime(0), tzinfo=tz).timestamp()
    end = datetime.combine(today, dtime(0), tzinfo=tz).timestamp()
    return day.isoformat(), start, end


def _past_time(hass: Any, data: dict[str, Any], now_ts: float) -> bool:
    from datetime import datetime  # noqa: PLC0415
    at = yesterday_clock(data.get("yesterday_home_time"))
    if at is None:
        at = 8 * 60
    local = datetime.fromtimestamp(now_ts, _house_tz(hass))
    return local.hour * 60 + local.minute >= at


def yesterday_due(hass: Any, data: dict[str, Any], now_ts: float) -> str | None:
    """The day to tell now, or None: on, today's time reached, and that day
    not told yet. A Home Assistant that was off at the time tells it when it
    is back, the same day."""
    if data.get("yesterday_home_enabled") is not True or not _past_time(hass, data, now_ts):
        return None
    day = yesterday_window(hass, now_ts)[0]
    return None if data.get("yesterday_home_sent_day") == day else day


def yesterday_stamp_on(hass: Any, data: dict[str, Any], now_ts: float | None = None) -> str | None:
    """Turned on after today's time: the day to mark as told, so the first
    message comes at the time tomorrow instead of at once."""
    now_ts = time.time() if now_ts is None else now_ts
    return yesterday_window(hass, now_ts)[0] if _past_time(hass, data, now_ts) else None


def yesterday_page(start: float, end: float) -> str:
    """Traceback on that day (panel.js ?view=traceback&from=&to=, epoch seconds)."""
    return f"/padspan-ha?view=traceback&from={int(start)}&to={int(end)}"


def yesterday_link(hass: Any, start: float, end: float) -> str:
    """yesterday_page's full address, for the message's text."""
    path = yesterday_page(start, end)
    try:
        from homeassistant.helpers.network import get_url  # noqa: PLC0415
        return get_url(hass, prefer_external=True).rstrip("/") + path
    except Exception:  # noqa: BLE001 — no URL set up in Home Assistant: the path alone
        _quiet_error("presence:yesterday_link")
        return path


def lights_left_on(history: dict[str, list[tuple[float, str]]], light_rooms: dict[str, tuple[str, str]],
                   empty: dict[str, list[tuple[float, float]]], start: float, end: float) -> list[tuple[str, str, float]]:
    """[(room, light name, seconds)]: how long each light was on in its
    room's empty stretches that day, LIGHT_LEFT_MIN_S or more, longest first.
    history: {entity: [(ts, state)]} from the recorder; light_rooms: {entity:
    (room, name)}; empty: {room: [(from, to)]}."""
    from .traceback_store import _merge  # noqa: PLC0415
    out = []
    for eid, (room, name) in light_rooms.items():
        rows = sorted(history.get(eid) or [])
        on: list[tuple[float, float]] = []
        for i, (ts, state) in enumerate(rows):
            if state == "on":
                nxt = rows[i + 1][0] if i + 1 < len(rows) else end
                s, e = max(ts, start), min(nxt, end)
                if e > s:
                    on.append((s, e))
        total = 0.0
        for s, e in _merge(on):
            for es, ee in empty.get(room) or []:
                total += max(0.0, min(e, ee) - max(s, es))
        if total >= LIGHT_LEFT_MIN_S:
            out.append((room, name, total))
    out.sort(key=lambda r: (-r[2], r[0], r[1]))
    return out


def _span_words(seconds: float) -> str:
    m = int(round(seconds / 60.0))
    h, m = divmod(m, 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def yesterday_message(day_label: str, summary: dict[str, Any], rooms: list[str], lights: list[tuple[str, str, float]],
                      lines: list[str], start: float, end: float, clock: Any, link: str,
                      covered: bool = True, energy: str | None = None) -> tuple[str, str, list[str]]:
    """(title, message, the lines that had something). clock(ts) -> "HH:MM".
    rooms: the rooms PadSpan can see someone in; covered: Traceback was
    recording before the day began, so a room with no one in it was empty
    (without that, the empty rooms and lights lines say nothing). energy:
    the kWh and cost used in empty rooms (energy.yesterday_words), said only
    while Energy is on."""
    from .traceback_store import empty_spans  # noqa: PLC0415
    parts: list[str] = []
    said: list[str] = []

    def _events(evs: list[tuple[str, float]]) -> str:
        shown = ", ".join(f"{kind} {clock(ts)}" for kind, ts in evs[:EVENTS_SHOWN])
        return shown + (f" and {len(evs) - EVENTS_SHOWN} more" if len(evs) > EVENTS_SHOWN else "")

    if "comings" in lines and summary.get("people"):
        ppl = summary["people"]
        txt = "; ".join(f"{p['name']} {_events(p['events'])}" for p in ppl[:PEOPLE_SHOWN])
        if len(ppl) > PEOPLE_SHOWN:
            txt += f"; {len(ppl) - PEOPLE_SHOWN} more"
        parts.append(f"Came and went: {txt}.")
        said.append("comings")
    if "guests" in lines and summary.get("guests"):
        txt = "; ".join((f"{g['name']} ({g['tag']}) " if g.get("tag") else f"{g['name']} ") + _events(g["events"])
                        for g in summary["guests"])
        parts.append(f"Guests: {txt}.")
        said.append("guests")
    if "empty_rooms" in lines and covered and rooms:
        longest = []
        for room in rooms:
            spans = empty_spans((summary.get("occupied") or {}).get(room) or [], start, end)
            if spans:
                s, e = max(spans, key=lambda sp: (sp[1] - sp[0], -sp[0]))
                longest.append((e - s, room, s, e))
        longest.sort(key=lambda r: (-r[0], r[1]))
        if longest:
            def _when(s: float, e: float) -> str:
                if s <= start and e >= end:
                    return "all day"
                at = f"until {clock(e)}" if s <= start else f"from {clock(s)}" if e >= end else f"{clock(s)}-{clock(e)}"
                return f"{at} ({_span_words(e - s)})"
            bits = [f"{room} {_when(s, e)}" for _len, room, s, e in longest[:EMPTY_ROOMS_SHOWN]]
            parts.append("Empty longest: " + "; ".join(bits) + ".")
            said.append("empty_rooms")
    if "lights" in lines and covered and lights:
        bits = [f"{name} ({room}) {_span_words(secs)}" for room, name, secs in lights[:LIGHTS_SHOWN]]
        if len(lights) > LIGHTS_SHOWN:
            bits.append(f"{len(lights) - LIGHTS_SHOWN} more")
        parts.append("Lights on with nobody there: " + "; ".join(bits) + ".")
        said.append("lights")
    if energy and covered:
        parts.append(energy)
        said.append("energy")
    if not parts:
        parts.append("Nothing to report.")
    parts.append(f"Traceback for the day: {link}")
    return f"PadSpan: yesterday at home ({day_label})", "\n".join(parts), said


async def async_send_yesterday_home(hass: HomeAssistant, day: str, rooms: list[str],
                                    now_ts: float | None = None) -> str:
    """Tell `day` (yesterday_due's): "sent", "nothing" (sent, nothing to
    report) or "failed". The day is saved as told first, so a restart, or a
    send that fails, never sends it again."""
    from datetime import datetime  # noqa: PLC0415
    from .presence_rules import place_name  # noqa: PLC0415
    from .telemetry import bump  # noqa: PLC0415
    now_ts = time.time() if now_ts is None else now_ts
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    _day, start, end = yesterday_window(hass, now_ts)
    if st is None or _day != day:
        return "failed"
    await st.async_set(yesterday_home_sent_day=day)
    data = st.data or {}
    lines = [w for w in YESTERDAY_LINES if w in (data.get("yesterday_home_lines") or [])]
    tb = hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
    guests: list[dict[str, Any]] = []
    if "guests" in lines:
        try:
            from .guest_tags import async_get_store, enabled as _guests_on  # noqa: PLC0415
            if _guests_on(hass):
                gs = await async_get_store(hass)
                for s in gs.sessions().values():
                    if (s.get("start") or 0) < end and (s.get("ended") or float("inf")) > start:
                        tag = gs.tags().get(s.get("pid")) or {}
                        guests.append({"pid": s.get("pid"), "keys": tag.get("keys") or [], "label": tag.get("label"),
                                       "name": s.get("name"), "start": s.get("start"), "end": s.get("ended")})
        except Exception:  # noqa: BLE001 — the guests line is left out
            _quiet_error("presence:yesterday_guests")
    summary: dict[str, Any] = {"people": [], "guests": [], "occupied": {}, "frames": 0}
    covered = False
    if tb is not None:
        summary = await tb.async_day_summary(start, end, guests)
        covered = await tb.async_recorded_before(start)
    # The rooms PadSpan can see someone in: each receiver's room, and every
    # room Traceback had someone in that day, one spelling each.
    by_name: dict[str, str] = {}
    for r in [*rooms, *(summary.get("occupied") or {})]:
        if r and place_name(r) not in by_name:
            by_name[place_name(r)] = r
    occ: dict[str, list[tuple[float, float]]] = {}
    for r, spans in (summary.get("occupied") or {}).items():
        occ.setdefault(by_name[place_name(r)], []).extend(spans)
    summary["occupied"] = occ
    room_list = sorted(by_name.values())
    lights: list[tuple[str, str, float]] = []
    if "lights" in lines and covered and room_list:
        try:
            from .traceback_store import empty_spans  # noqa: PLC0415
            from .vacation_mode import _async_fetch_history, _eligible_entity_ids  # noqa: PLC0415
            from .ws_occupancy import _entity_area_name  # noqa: PLC0415
            light_rooms: dict[str, tuple[str, str]] = {}
            for eid in _eligible_entity_ids(hass):
                if not eid.startswith("light."):
                    continue
                room = by_name.get(place_name(_entity_area_name(hass, eid)))
                if room:
                    state = hass.states.get(eid)
                    name = str((getattr(state, "attributes", None) or {}).get("friendly_name") or eid)
                    light_rooms[eid] = (room, name)
            if light_rooms:
                # Two days back from midnight: a 25-hour day is held whole.
                hist = await _async_fetch_history(hass, sorted(light_rooms), 2,
                                                  end=datetime.fromtimestamp(end, _house_tz(hass)))
                empty = {r: empty_spans(occ.get(r) or [], start, end) for r in room_list}
                lights = lights_left_on(hist or {}, light_rooms, empty, start, end)
        except Exception:  # noqa: BLE001 — the lights line is left out
            _quiet_error("presence:yesterday_lights")
    # Energy (the add-on, while it is on): the kWh and cost used in rooms nobody had been in for its empty time.
    energy_line = None
    if "energy" in lines and covered and room_list:
        try:
            from .energy import async_yesterday, yesterday_words  # noqa: PLC0415
            energy_line = yesterday_words(await async_yesterday(hass, start, end, {r: occ.get(r) or [] for r in room_list}))
        except Exception:  # noqa: BLE001 — the energy line is left out
            _quiet_error("presence:yesterday_energy")
    tz = _house_tz(hass)

    def clock(ts: float) -> str:
        return datetime.fromtimestamp(ts, tz).strftime("%H:%M")
    label = datetime.fromtimestamp(start, tz).strftime("%a %d %b")
    target = str(data.get("yesterday_home_target") or "").strip()
    page = yesterday_page(start, end)
    # Home Assistant's own notification is read in Home Assistant, and takes Markdown.
    link = yesterday_link(hass, start, end) if target else f"[Open in PadSpan]({page})"
    title, message, said = yesterday_message(label, summary, room_list, lights, lines, start, end, clock,
                                             link, covered, energy_line)
    try:
        if target:
            await async_send_follow_notify(hass, target, "", title, message, link=page)
        else:
            from homeassistant.components.persistent_notification import async_create  # noqa: PLC0415
            async_create(hass, message, title=title, notification_id="padspan_ha_yesterday_home")
    except Exception as err:  # noqa: BLE001 — FollowNotifyNotSent or the call's own
        _LOGGER.warning("Yesterday at home not sent via %s: %s", target or "a Home Assistant notification", err)
        bump(hass, "yesterday_home:failed")
        return "failed"
    bump(hass, "yesterday_home:sent" if said else "yesterday_home:nothing")
    for w in said:
        bump(hass, f"yesterday_home:line_{w}")
    return "sent" if said else "nothing"


class PresenceCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Central BLE room-presence engine for PadSpan HA.

    Polls the live BLE snapshot every 10 seconds and runs each advertisement
    through a multi-stage pipeline:
        1. Kalman filter (per-scanner RSSI smoothing)
        2. Gaussian room scoring (distance-weighted room assignment)
        3. Majority-vote window (temporal stabilization)

    The result dict maps object keys to enriched dicts containing the
    confirmed room, confidence scores, and optional k-NN sub-room position.
    Sensor and device_tracker entities consume this via HA's coordinator
    pattern (async_config_entry_first_refresh / async_add_listener).
    """

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="PadSpan HA Presence",
            update_interval=_SCAN_INTERVAL,
        )
        # ── CPU mode (settings: cpu_mode = shared|single|dedicated) ─────────
        # single/dedicated run the per-object smoothing loop on this one-thread
        # executor so HA's event loop stays responsive; dedicated additionally
        # pins that thread to one core (Linux sched_setaffinity).
        self._compute_executor: ThreadPoolExecutor | None = None
        self._compute_executor_mode: str | None = None
        # The per-object loop moved off the event loop after a slow one (#91).
        self._loop_off_event_loop = False
        # A cycle is running: one asked for meanwhile is skipped (#91).
        self._cycle_running = False
        # ── home/away persistence ────────────────────────────────────────────
        # {key: monotonic_ts}  — when each object was last in the live snapshot
        self._last_seen: dict[str, float] = {}
        # {key: obj_dict}  — most recent live copy of each object
        self._known_objs: dict[str, dict[str, Any]] = {}
        # {key: int}  — consecutive polls the object has been absent
        self._away_miss: dict[str, int] = {}

        # ── Kalman smoothing state (keyed by addr/key) ───────────────────────
        # {addr: {source: filtered_rssi}}  — Kalman state estimate x
        self._ema_rssi: dict[str, dict[str, float]] = {}
        # {addr: {source: error_covariance}}  — Kalman state P
        self._kalman_p: dict[str, dict[str, float]] = {}
        # {addr: {source: consecutive_miss_count}} — silence grace tracking
        self._silence_miss: dict[str, dict[str, int]] = {}
        # {(addr, source): last_seen} — the advert each reading came from on
        # the last poll, so the next one uses it only once (_async_poll).
        self._adverts_used: dict[tuple[str, str], Any] = {}
        # {addr: {source: polls}} — how many polls apart this scanner's new
        # adverts from the device usually are (its silence grace scales with it)
        self._advert_gap: dict[str, dict[str, float]] = {}
        # Sources masked out of positioning (issue #59), read from settings.
        self._excluded_cache: frozenset[str] = frozenset()
        self._floor_cache: dict[str, float] = {}
        # {key: addr} — object key → Kalman state key (RPA-resolved address
        # for ble/private_ble).  Lets _evict_object clean the address-keyed
        # Kalman dicts above, which are NOT keyed by object key.
        self._kalman_addr_key: dict[str, str] = {}

        # ── Room-vote state (keyed by object key) ────────────────────────────
        # {key: deque of recent candidate rooms}
        self._room_votes: dict[str, deque] = {}
        # {key: confirmed_room | None}  — the current stable room assignment
        self._confirmed_room: dict[str, str | None] = {}
        # {key: float}  — vote-window confidence ∈ [0, 1]
        self._room_confidence: dict[str, float] = {}
        # {key: float}  — RSSI margin confidence ∈ [0, 1] (gap between best and 2nd-best scanner)
        self._rssi_margin_confidence: dict[str, float] = {}
        # {key: dict}  — latest k-NN fingerprint result (x_frac, y_frac, confidence, nearest_room)
        self._knn_position: dict[str, dict] = {}
        # {key: (x, y)}  — EMA-smoothed position for k-NN (stable map display)
        self._smooth_xy: dict[str, tuple[float, float]] = {}
        # Honest accuracy (0.38.165), all off by default. {key: reason} while
        # positioning_unsure holds a device's room on thin evidence.
        self._room_unsure: dict[str, str] = {}
        self._unsure_run: dict[str, tuple[str | None, int]] = {}
        # {key: (room, polls)} — polls in a row a move to `room` has been clear
        # (_CLEAR_LEAD_DB ahead of the shown room); a clear move is shown sooner.
        self._clear_run: dict[str, tuple[str, int]] = {}
        # {room: (monotonic, corroborated)} — motion/occupancy/presence per
        # area for positioning_sensor_fusion, looked up at most every 5 s.
        self._corr_cache: dict[str, tuple[float, bool | None]] = {}
        # Polls this cycle where fusion changed the candidate room (report only).
        self._fusion_nudges = 0
        # Held-out accuracy (heldout.py), recomputed at most hourly and only
        # while something uses it; the method positioning_pick_better prefers.
        self._heldout: dict[str, Any] | None = None
        self._heldout_mono = 0.0
        self._heldout_running = False
        # Re-tests asked for by a calibration change (a saved walk), and the
        # last one a finished run covers: a run reads the points it started
        # with, so one asked for mid-run waits for the next.
        self._heldout_want = 0
        self._heldout_seq = 0
        self._heldout_again = False
        self._preferred_method = "spatial"
        # positioning_signal_map: the house's signal map and its devices' paths (signal_locator.py).
        from .signal_locator import SignalLocator  # noqa: PLC0415
        self.signal = SignalLocator(hass)
        # {scanner: area} from the last poll, for the held-out test.
        self._last_source_to_area: dict[str, str] = {}
        # {addr: {source: metres}} — ESPresense node-calibrated distances from
        # this poll's ads (rebuilt each poll; consumed by the spatial path)
        self._espresense_dist: dict[str, dict[str, float]] = {}
        # {addr: tx_power} and {source: {rssi_1m, n}} — per-poll caches for
        # per-tag / per-receiver path-loss in the spatial distance conversion
        self._addr_tx_power: dict[str, int] = {}
        self._pl_fits: dict[str, dict[str, Any]] = {}
        # {key: dict}  — spatial IDW centroid position (independent of k-NN)
        self._spatial_position: dict[str, dict] = {}
        # {key: (x, y)}  — EMA-smoothed position for spatial (independent of k-NN)
        self._spatial_smooth_xy: dict[str, tuple[float, float]] = {}
        # {key: str}  — spatial debug info (why centroid succeeded/failed)
        self._spatial_debug: dict[str, str] = {}
        # Per device: how many positioned scanners it USUALLY hears. Floor
        # selection compares against this to tell a gap in the data from a
        # genuine move — see _select_floor.
        self._floor_evidence: dict[str, float] = {}
        # Outside by the site's coverage envelope (docs/outside-attribution-plan.md):
        # the coverage floor learned once per poll, and each object's held state.
        self._coverage_floor: float | None = None
        self._coverage_floor_src: str = "inactive"
        self._coverage_stamp: tuple | None = None
        self._coverage_seen: tuple | None = None         # what decides it is worked out again (_refresh_coverage_floor)
        self._outside_by_cov: dict[str, bool] = {}
        # Trailing best-RSSI per object, so the outside rule is not decidable by
        # a single poll in which the strongest scanner happened to be silent.
        self._coverage_hist: dict[str, list[float]] = {}
        # Room geometry per floor — the building footprint itself, not a box.
        self._floor_rooms: dict[str, dict] = {}
        # Objects whose per-object pipeline raised on the last poll. Kept so a
        # persistent failure logs its traceback once rather than every 10s, and
        # so the failure is reportable instead of silent.
        self._object_failures: list[str] = []
        # Objects smoothed / listed as background in the last poll (issue #91).
        self.last_object_counts: dict[str, int] = {}
        # {key: dict}  — last candidate info for diagnostics
        self._last_candidate: dict[str, dict[str, Any]] = {}
        # Throttle: {key: monotonic_ts} — last alert sent time per object
        self._alert_last_sent: dict[str, float] = {}
        _ALERT_COOLDOWN_S = 60  # min seconds between alerts for same device

        # ── Beacon auto-calibration rate-limit ──────────────────────────────────
        # {key: monotonic_ts} — last auto-calibration injection time per beacon
        self._beacon_autocal_last: dict[str, float] = {}
        # Raw per-scanner samples accumulated between injections, per pinned
        # beacon: {key: {source: [rssi, ...]}}. A calibration point is a
        # FINGERPRINT — several scanners, several samples each — and one poll
        # of one Kalman value per scanner is not one.
        self._beacon_autocal_buf: dict[str, dict[str, list[float]]] = {}

        # ── Velocity gate state ────────────────────────────────────────────────
        # {key: monotonic_ts} — when each device last changed rooms
        self._last_room_change_mono: dict[str, float] = {}
        # {key: monotonic_ts} — when each device entered its current confirmed room
        self._room_dwell_start: dict[str, float] = {}
        # {key: monotonic_ts} — when each device arrived on its current floor
        self._floor_dwell_start: dict[str, float] = {}
        # {key: floor_id} — each device's current confirmed floor
        self._device_floor: dict[str, str] = {}
        # Per device, the rule that held its move back at its last vote (a word of MOVE_HOLDS), written only through
        # _hold_move and read by everything that takes the room shown as where the device is (_learns_here).
        self._move_held: dict[str, str] = {}
        # positioning_room_floor (robot_beacon_tighten.room_floor_step): the room's floor decided on its own, per
        # device, and the solve's own last floor (which then holds the solve, not the room's floor).
        self._room_floor_state: dict[str, dict] = {}
        self._solve_floor: dict[str, str] = {}
        # positioning_stay_put, per device: how long its signal has been the same, and what it said in that time
        # (still_watch.py).
        self._still: dict[str, dict] = {}
        # ...and the receivers that heard anything new this poll (None: not known, or the choice is off).
        self._heard_now: set[str] | None = None
        # ...and what it did since the last poll's count, a word each (telemetry.STAY_PUT_WORDS).
        self._stay_did: list[str] = []
        # positioning_held_readings (_rx_note, _held_longer): on this poll; per receiver the polls in a row it heard
        # nothing at all, which of the last polls it was quiet in, its share of polls that heard anything (a fading
        # mean and its weight) and the addresses its last such poll heard; per (address on the air, receiver) the time heard the last poll saw. Per smoothing
        # address the readings that stood after the last poll, with their age in polls, for the signal map's reading
        # (and this poll's, for the next one: a device not smoothed in a poll hands the map nothing after it).
        self._held_on = False
        self._rx_quiet: dict[str, int] = {}
        self._rx_bits: dict[str, int] = {}               # ...a bit a poll, newest lowest: it was quiet then (_rx_note)
        self._rx_rate: dict[str, tuple[float, float]] = {}
        self._rx_last: dict[str, frozenset[str]] = {}
        self._rx_seen: dict[tuple[str, str], Any] = {}
        self._rx_at: float | None = None
        self._held_for_map: dict[str, dict[str, tuple[float, int]]] = {}
        self._held_next: dict[str, dict[str, tuple[float, int]]] = {}
        # positioning_room_connections (room_graph.py): the graph the vote reads, with what it was made of; and per
        # device the room a move to was last held back for (counted once until the device moves).
        self._room_graph: tuple[Any, Any] | None = None
        self._link_held: dict[str, str] = {}
        self._link_did: list[str] = []
        # closed_doors_are_walls (room_graph.closed_doors): the doors read shut this poll, with the graph read for; per
        # device the closing of each door that last held a move of its back; and the report's words.
        self._doors_shut: tuple[Any, dict[str, float]] | None = None
        self._door_turned: dict[str, dict[str, float]] = {}
        self._door_did: list[str] = []
        # ...and what the last _room_link call found a shut door did: (the level without it, the doors, the shut set).
        self._door_why: tuple[str, list[str], dict[str, float]] | None = None
        # positioning_room_connections: the links the vote reads (room_connections.usable), with what they came from.
        self._links_now: tuple[Any, tuple, Any] | None = None
        # positioning_parked_outside: the house's outdoor area ("" when it has none, None while the choice is off) and
        # the things the owner chose as parked things, of this poll's (both read each poll, _parked_outside_inputs);
        # and the devices it put outside on their last poll.
        self._parked_room: str | None = None
        self._parked_things: set[str] = set()
        self._parked_now: set[str] = set()
        # {key: "Outside"}: in a house with no outdoor area, the room a parked thing was moved to, so its next room is
        # told as a move from there (positioning_parked_outside). Not _room_before_gap: that one is shown (held_room).
        self._parked_out: dict[str, str] = {}
        # positioning_floor_choice: what else to weigh a floor by and how (floor_choice.py), where this house's own
        # test says so; and what that was worked out from.
        self._floor_house: tuple[Any, tuple[float, ...]] | None = None
        # {key: dB} — how far the floor picked that way led the next one ("Floor unsure" only where that is close).
        self._floor_lead: dict[str, float] = {}
        # {key: floor} — the floor this poll holds a settled device on (positioning_stay_put, _smooth_room's _kept_floor),
        # only where it held one: its room and its place are both on it (_shown_place).
        self._floor_held: dict[str, str] = {}
        # {key: {floor: dBm}} — this poll's loudest_two per floor of the positioned receivers that hear it, as smoothed
        # (_smooth_room's _src_list, the floor pick's own), for _placed's "Floor unsure" in a room the signal map measured
        # under or over rooms it never did. Only while that can be said (_floor_unsure_on), and none where fewer than
        # three of them hear it.
        self._floor_heard: dict[str, dict[str, float]] = {}
        # {key: {"room", "since", "last", "shown"}} — that "Floor unsure", held (_floor_unsure_hold): the room it is for,
        # since when the other floor has been heard as well without a break, when it last was, and what is shown.
        self._floor_unsure: dict[str, dict[str, Any]] = {}
        # How often that "Floor unsure" came or went for the house's own devices this poll (the opt-in report).
        self._floor_unsure_flips = 0
        self._floor_house_of: tuple | None = None
        # House shape (house_shape.py: positioning_floor_loss, positioning_heights, positioning_stairs), what this
        # house's own test chose of them (house_shape.Live, None: nothing), what that was made from, the receivers'
        # heights with their rooms' raises; per device the stairs gate's state (stairs_gate.py); and what the gate
        # did since the last poll's count.
        self._shape: Any = None
        self._shape_of: tuple | None = None
        self._shape_abs_z: dict[str, float] = {}
        self._stairs_state: dict[str, dict] = {}
        self._shape_did: list[str] = []
        # Per device this poll: the floor its room vote named by the usual threshold ("" none) and whether the stairs
        # gate was in use for it; robot_beacon keeps it beside each Beacon poll for the gate's test (stairs_polls).
        self.vote_floor: dict[str, tuple[str, bool]] = {}
        # Three choices, all off by default, read once a poll on the event loop (_read_room_rules):
        # positioning_innermost_room, where outlines overlap the smallest holding a point is its room;
        # positioning_outdoor_rooms, the house's outdoor rooms (presence_rules.outdoor_rooms, worked out again only
        # when the house changes; empty while off); positioning_wall_materials, each wall class's correction this
        # house's test proved (materials.py; None while off or unproven). And their words for the opt-in report.
        self._innermost = False
        self._outdoor_rooms: frozenset[str] = frozenset()
        self._outdoor_of: tuple[str, frozenset[str]] | None = None
        self._wall_fix: dict[str, float] | None = None
        self._rules_did: set[str] = set()
        # {room_name: (cx, cy, map_id)} — room centroids (rebuilt each poll)
        self._room_centroids: dict[str, tuple[float, float, str]] = {}
        # RF barrier data for Gaussian scoring penalty (rebuilt each poll)
        # {scanner_source: (x, y, map_id)} — scanner positions from map receivers
        self._scanner_positions: dict[str, tuple[float, float, str]] = {}
        # 3D positioning (issue #54): absolute scanner heights + floor stack
        self._scanner_abs_z: dict[str, float] = {}
        self._scanner_heights: dict[str, float | None] = {}     # each receiver's height above its floor as placed, None: not set
        self._floor_bases: dict[str, float] = {}
        self._floor_stack_idx: dict[str, int] = {}
        # Largest distance one RSSI reading may claim; scaled to the site.
        self._max_range_m: float = 50.0
        # {floor_id: (min_x, max_x, min_y, max_y)} — the building's extent
        # from the fabric, used to reject solver artifacts.
        self._floor_bounds: dict[str, tuple[float, float, float, float]] = {}
        # List of barrier dicts: [{points, attenuation_dbm, map_id}, ...]
        self._rf_barriers: list[dict] = []
        # {linked_entity_id: (its reading, unflipped, as last read, consecutive_count, as confirmed)}
        # — 2-poll debounce for door/window barrier attenuation overrides.
        self._door_debounce: dict[str, tuple[bool | None, int, bool | None]] = {}
        # {linked_entity_id: (its confirmed reading this poll, unflipped; when that confirmed reading began, the state's
        # last_changed as a timestamp; its device_class)}: made again each poll by _resolve_door_attenuation, only for
        # the sensors it confirmed this poll; read by closed_doors_are_walls (door_confirmed).
        self._door_read: dict[str, tuple[bool, float, Any]] = {}
        # Phase 2: True when spatial data is in metres (not map fractions)
        self._use_metres: bool = False

        # ── Per-scanner reliability (Phase 3) ─────────────────────────────────
        # {source: deque of bools} — True = scanner agreed with consensus this poll
        self._scanner_agree: dict[str, deque] = {}
        # {source: float} — reliability figure ∈ [0.5, 1.0], shown only
        self._scanner_reliability: dict[str, float] = {}

        # ── Adjacency co-visibility learning (Phase 1) ────────────────────────
        # Accumulates scanner co-visibility counts between rooms.
        # Key: frozenset({roomA, roomB}), value: count of polls where both rooms
        # heard the same device with RSSI > -80.
        self._co_visible: dict[frozenset, int] = {}
        # Poll counter for adjacency learning (compute every 50 polls)
        self._adj_learn_polls: int = 0

        # ── Adaptive learning rate-limit ───────────────────────────────────────
        # {key: monotonic_ts} — last adaptive observation time per device
        self._adaptive_last_obs: dict[str, float] = {}
        # {key: {source: rssi}} — RSSI vector of the last RECORDED observation,
        # for novelty gating (a stationary tag must not collapse the room
        # fingerprint to a single physical spot)
        self._adaptive_last_vec: dict[str, dict[str, float]] = {}
        # {key: (room, monotonic s it was last seen there)} — the last room each device stayed in (_adaptive_move)
        self._adaptive_settled: dict[str, tuple[str, float]] = {}
        # {key: (the other room it is in for now, monotonic s since when), or when (monotonic s) its new room's sensors
        # last said nobody is there}
        self._adaptive_look: dict[str, tuple[str, float] | float] = {}
        # Save counter — only persist to disk every N observations (not every poll)
        self._adaptive_save_counter: int = 0
        # ── Automation tracking ───────────────────────────────────────────────
        # Set of device keys present in the previous poll result (for arrive/depart)
        self._prev_present: set[str] = set()
        # The same, by device: one label on two keys (the phone wizard's
        # iBeacon + IRK) is one device - group -> its present keys, freshest
        # first. Arrive/depart is decided here, not per key.
        self._prev_groups: dict[str, list[str]] = {}
        self._prev_away_s: float | None = None
        # The first poll after a start only records who is present (see the
        # arrive/depart block): without it every device "arrived" at startup.
        self._presence_primed = False
        # A confirmed room cleared by a short gap (quiet 60 s, never away):
        # the "from" room of the next confirmation, or that move was lost.
        self._room_before_gap: dict[str, str] = {}
        # When each of those rooms was cleared (monotonic s). Read only by
        # held_room() for the display-only hold_last_room_s setting.
        self._room_gap_mono: dict[str, float] = {}
        # Follow room alerts held by the 60 s cooldown, and the last room
        # each one reported (sent when the cooldown ends, as tag events are).
        self._room_alert_held: dict[str, str] = {}
        self._room_alert_reported: dict[str, str] = {}
        # Objects that went quiet for a real absence while still in the result
        # (labelled ones, replayed by the object history): heard again, they
        # get the re-entry reset (see _object_loop).
        self._quiet_keys: set[str] = set()
        # {key: room} — this poll's pinned objects whose pin names a real room
        # (rebuilt each poll). Their room is the pin's: the vote does not
        # change it (_smooth_room).
        self._pin_rooms: dict[str, str] = {}

        # Suspend: when set, use only raw radio + spatial centroid (no k-NN, no adaptive)
        self._suspend_until: float = 0.0  # monotonic timestamp when suspend ends
        self._suspend_permanent: bool = False  # persisted via settings store

        # Restore persistent suspend from settings
        try:
            _st_init = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if _st_init and _st_init.data.get("databases_suspended"):
                self._suspend_permanent = True
                _LOGGER.info("Databases suspended (restored from settings)")
        except Exception:
            _quiet_error("presence:init")
            pass

    # ── Suspend / reset smoothing state ─────────────────────────────────────

    @property
    def suspended(self) -> bool:
        """True when databases are suspended — raw radio + spatial only."""
        return self._suspend_permanent or time.monotonic() < self._suspend_until

    def suspend_databases(self, minutes: int = 60) -> None:
        """Suspend all learned/cached databases for N minutes.

        Clears all smoothing state and disables k-NN, adaptive learning,
        and scanner reliability for the duration.  Only raw radio RSSI +
        spatial weighted centroid is used for positioning.

        Also persists the flag so it survives HA restarts.
        """
        self.clear_smoothing_state()
        self._suspend_permanent = True
        self._suspend_until = time.monotonic() + minutes * 60
        # Persist so it survives restarts
        try:
            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if _st:
                _st.data["databases_suspended"] = True
                self.hass.async_create_task(_st.store.async_save(_st.data))
        except Exception:
            _quiet_error("presence:suspend_databases")
            pass
        _LOGGER.info(
            "Databases suspended for %d minutes — raw radio + spatial centroid only",
            minutes,
        )

    def unsuspend_databases(self) -> None:
        """End suspension early — resume normal pipeline."""
        self._suspend_until = 0.0
        self._suspend_permanent = False
        self.clear_smoothing_state()  # start fresh when resuming too
        # Persist
        try:
            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if _st:
                _st.data.pop("databases_suspended", None)
                self.hass.async_create_task(_st.store.async_save(_st.data))
        except Exception:
            _quiet_error("presence:unsuspend_databases")
            pass
        _LOGGER.info("Database suspension ended — full pipeline resumed")

    def clear_smoothing_state(self) -> None:
        """Wipe all accumulated smoothing state — fresh start from raw radio.

        Clears: Kalman RSSI, vote windows, confirmed rooms, k-NN cache,
        smooth XY, scanner reliability, velocity gate, silence tracking.
        Persistent stores (calibration, adaptive learning) are NOT touched.
        """
        self._ema_rssi.clear()
        self._kalman_p.clear()
        self._silence_miss.clear()
        self._advert_gap.clear()
        self._kalman_addr_key.clear()
        self._room_votes.clear()
        self._confirmed_room.clear()
        self._room_confidence.clear()
        self._room_unsure.clear()
        self._unsure_run.clear()
        self._clear_run.clear()
        self._rssi_margin_confidence.clear()
        self._knn_position.clear()
        self._smooth_xy.clear()
        self._spatial_position.clear()
        self._spatial_smooth_xy.clear()
        self._scanner_agree.clear()
        self._scanner_reliability.clear()
        self._last_room_change_mono.clear()
        self._room_dwell_start.clear()
        self._floor_dwell_start.clear()
        self._device_floor.clear()
        self._move_held.clear()
        self._room_floor_state.clear()
        self._solve_floor.clear()
        self._still.clear()
        self._floor_lead.clear()
        self._floor_held.clear()
        self._floor_heard.clear()
        self._floor_unsure.clear()
        self._stairs_state.clear()
        self._co_visible.clear()
        self._adj_learn_polls = 0
        self._adaptive_last_obs.clear()
        self._adaptive_last_vec.clear()
        self._adaptive_settled.clear()
        self._adaptive_look.clear()
        self.signal.fresh()
        _LOGGER.info("Smoothing state cleared — fresh positioning from raw radio")

    # ── main update ──────────────────────────────────────────────────────────

    # ── CPU mode helpers ─────────────────────────────────────────────────────

    @staticmethod
    def cpu_pinning_supported() -> bool:
        """True when per-thread core pinning is available (Linux)."""
        return hasattr(os, "sched_setaffinity")

    def _effective_cpu_mode(self) -> str:
        """Resolve the cpu_mode setting, downgrading dedicated→single off-Linux."""
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        mode = str((st.data if st else {}).get("cpu_mode") or "shared").strip().lower()
        if mode not in ("shared", "single", "dedicated"):
            mode = "shared"
        if mode == "dedicated" and not self.cpu_pinning_supported():
            mode = "single"
        return mode

    @staticmethod
    def _pin_compute_thread() -> None:
        """Executor initializer: pin the calling worker thread to one core.

        sched_setaffinity(0, …) applies to the calling *thread* on Linux, so
        only the compute worker is pinned — HA's loop and other threads keep
        their full mask.  Uses the highest-numbered available core (HA's own
        work skews toward low-numbered cores).
        """
        try:
            cpus = os.sched_getaffinity(0)
            if len(cpus) > 1:
                os.sched_setaffinity(0, {max(cpus)})
        except Exception:  # never let pinning failure kill the worker
            _quiet_error("presence:pin_compute_thread")
            pass

    def _compute_executor_for(self, mode: str) -> ThreadPoolExecutor:
        """Return the single-thread compute executor, rebuilding on mode change."""
        if self._compute_executor is not None and self._compute_executor_mode == mode:
            return self._compute_executor
        if self._compute_executor is not None:
            self._compute_executor.shutdown(wait=False)
        self._compute_executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="padspan_compute",
            initializer=self._pin_compute_thread if mode == "dedicated" else None,
        )
        self._compute_executor_mode = mode
        return self._compute_executor

    def shutdown_compute_executor(self) -> None:
        """Tear down the compute executor (config-entry unload)."""
        self.signal.stop()
        if self._compute_executor is not None:
            self._compute_executor.shutdown(wait=False)
            self._compute_executor = None
            self._compute_executor_mode = None

    def _excluded_sources(self) -> frozenset[str]:
        """Scanner sources the user has masked out of positioning (issue #59).

        Read fresh each poll so toggling exclusion takes effect immediately,
        with the last good value kept if settings are momentarily unavailable.
        """
        try:
            from .presence_rules import excluded_sources  # noqa: PLC0415

            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            self._excluded_cache = excluded_sources((_st.data if _st else {}) or {})
            from .presence_rules import scanner_floors  # noqa: PLC0415
            self._floor_cache = scanner_floors((_st.data if _st else {}) or {})
        except Exception:
            _QUIET_COUNTS["presence:excluded_sources"] += 1
            pass
        return self._excluded_cache

    async def _async_update_data(self) -> dict[str, Any]:
        """One poll, timed for the opt-in report (perf_sampler.py: a no-op
        while the report is off, never raises) — the poll itself unchanged.

        Never two at once (#91): a refresh asked for while one is still
        running (an entity's update, the timer once a slow cycle yields to
        the event loop) is skipped and hands back the last result. The
        smoothing state is one cycle's at a time."""
        if self._cycle_running:
            from .telemetry import bump  # noqa: PLC0415
            bump(self.hass, "poll_skipped_busy")
            return self.data if isinstance(self.data, dict) else {}
        self._cycle_running = True
        _t0 = time.perf_counter()
        try:
            result = await self._async_poll()
            self._note_steadiness(result)
            # How each phone is followed and how well, for the opt-in report (phone_report.py; nothing while it is off).
            from . import phone_report as _phones  # noqa: PLC0415
            _phones.note_poll(self.hass, result, self.is_identified_object)
            self._fusion_nudges = 0
            self._floor_unsure_flips = 0
            self._count_stay_put()
            self._count_room_rules()
            self._count_room_links()
            self._maybe_refresh_heldout()
            # Calibration, a receiver or a wall changed: the radio model made again (fabric_refresh.py).
            from . import fabric_refresh as _fr  # noqa: PLC0415
            _fr.watch(self)
            # The rooms' connections derived again while positioning_room_connections is on (room_connections.py).
            from . import room_connections as _rc  # noqa: PLC0415
            _rc.watch(self)
            # How often PadSpan is right, worked out once a day (location_truth_store.py).
            from . import location_truth_store as _lt  # noqa: PLC0415
            _lt.watch(self)
            return result
        finally:
            self._cycle_running = False
            record_duration(self.hass, "cycle", (time.perf_counter() - _t0) * 1000.0)

    def _note_steadiness(self, result: Any) -> None:
        """How steady the house's own objects sit, for the opt-in report
        (0.38.133; perf_sampler, a no-op while it is off). Per poll: how many
        identified objects, the share with no room, the receivers hearing each
        in the last 30 s; one "pos_chg" per room change (read as changes per
        hour). Identified only, so it is the house and not the street. A
        change is room to another room; losing the room counts as unknown."""
        try:
            if not isinstance(result, dict) or not _telemetry_on(self.hass):
                return
            prev = getattr(self, "_steady_rooms", None)
            if prev is None:
                prev = self._steady_rooms = {}
            n = unknown = heard = 0
            for key, obj in result.items():
                if not isinstance(obj, dict) or not self.is_identified_object(key):
                    continue
                n += 1
                room = str(obj.get("room") or "")
                if not room:
                    unknown += 1
                else:
                    was = prev.get(key)
                    if was and was != room:
                        record_duration(self.hass, "pos_chg", 1.0)
                    prev[key] = room
                heard += sum(1 for x in (obj.get("sources") or ())
                             if isinstance(x, dict) and float(x.get("age_s") or 0) <= 30)
            if n:
                record_duration(self.hass, "pos_n", float(n))
                record_duration(self.hass, "pos_unk", 100.0 * unknown / n)
                record_duration(self.hass, "pos_heard", heard / n)
            # Field signals for the honest-accuracy settings, each only while
            # its setting is on: the share of the house's objects marked
            # unsure, and one "fusion_chg" per poll fusion changed a room.
            _d = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
            if n and _d.get("positioning_unsure") is True:
                unsure = sum(1 for key, obj in result.items()
                             if isinstance(obj, dict) and obj.get("room_unsure")
                             and self.is_identified_object(key))
                record_duration(self.hass, "pos_unsure", 100.0 * unsure / n)
            if _d.get("positioning_sensor_fusion") is True:
                for _ in range(min(self._fusion_nudges, 1000)):
                    record_duration(self.hass, "fusion_chg", 1.0)
            # Floor unsure in a room the signal map measured, under or over rooms it never did (_placed), while that can
            # be said (_floor_unsure_on): the house's own devices with a spot this poll, how many of them so, and how
            # often it came or went for them.
            if self._floor_unsure_on():
                from .telemetry import bump  # noqa: PLC0415
                ours = [obj for key, obj in result.items()
                        if isinstance(obj, dict) and obj.get("x_m") is not None and self.is_identified_object(key)]
                if ours:
                    bump(self.hass, "floor_unsure:placed", len(ours))
                    if blind := sum(1 for obj in ours if obj.get("floor_or")):
                        bump(self.hass, "floor_unsure:unmeasured", blind)
                if self._floor_unsure_flips:
                    bump(self.hass, "floor_unsure:changed", self._floor_unsure_flips)
        except Exception:
            _QUIET_COUNTS["presence:note_steadiness"] += 1
            pass

    def _count_stay_put(self) -> None:
        """positioning_stay_put's, adaptive learning's and positioning_parked_outside's counts handed to the opt-in report,
        from the event loop."""
        shape_did, self._shape_did = self._shape_did, []
        if shape_did:
            _house_shape.count(self.hass, shape_did)
        did, self._stay_did = self._stay_did, []
        if not did:
            return
        from .telemetry import bump  # noqa: PLC0415
        if "held" in did:
            bump(self.hass, "stay_put:held", did.count("held"))
        if "corrected" in did:
            bump(self.hass, "stay_put:corrected", did.count("corrected"))
        if "gap_kept" in did:
            bump(self.hass, "stay_put:gap_kept", did.count("gap_kept"))
        if "moved" in did:
            bump(self.hass, "adaptive:moved", did.count("moved"))
        if "flicker" in did:
            bump(self.hass, "adaptive:flicker", did.count("flicker"))
        if "parked_area" in did:
            bump(self.hass, "parked_outside:area", did.count("parked_area"))
        if "parked_no_room" in did:
            bump(self.hass, "parked_outside:no_room", did.count("parked_no_room"))
        for _w in HELD_READINGS_WORDS:        # positioning_held_readings (_held_after)
            if "held_" + _w in did:
                bump(self.hass, "held_readings:" + _w, did.count("held_" + _w))

    async def _async_poll(self) -> dict[str, Any]:
        """Main poll loop — called every _SCAN_INTERVAL (10s) by HA's coordinator.

        High-level flow:
          1. Fetch the live BLE snapshot (advertisements + radios + objects)
          2. Resolve rotating private addresses (RPA) to canonical IDs
          3. Build per-device, per-scanner RSSI maps and source-to-area lookups
          4. For each BLE/iBeacon object, run the smoothing pipeline (_smooth_room)
          5. Apply pinned-beacon overrides for beacons with known map positions
          6. Carry forward stale objects for home/away persistence
          7. Fire follow-alerts and record movement history for room changes

        Returns {object_key: enriched_obj_dict} consumed by HA entities.
        """
        from .websocket import _live_snapshot  # noqa: PLC0415  (circular-import guard)
        from .private_ble_resolver import get_resolver  # noqa: PLC0415

        try:
            snap = await _live_snapshot(self.hass)
        except Exception as err:
            raise UpdateFailed(f"PadSpan snapshot error: {err}") from err

        now = time.monotonic()

        # ── Dynamic poll interval from settings ──────────────────────────────
        try:
            _st_pi = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _pi = int((_st_pi.data if _st_pi else {}).get("presence_poll_interval_s") or 5)
            # Low-power refresh (#118): never more often than the snapshot is built.
            _pi = max(1, min(60, _pi), low_power_refresh_s(_st_pi.data if _st_pi else None))
            _new_interval = timedelta(seconds=_pi)
            if self.update_interval != _new_interval:
                self.update_interval = _new_interval
        except Exception:
            _QUIET_COUNTS["presence:poll_interval"] += 1
            pass

        # Accumulates (key, old_room, new_room) tuples during this poll cycle;
        # processed at the end for alerts, movement history, and HA tag events.
        self._pending_room_changes: list[tuple[str, str | None, str]] = []
        # Who was present after the last poll, by device, kept aside as that
        # poll left it: an object dropped during this poll (_evict_object) is
        # taken out of self._prev_groups, and one dropped while present was
        # then never reported as departed.
        _prev_groups = {_g: list(_ks) for _g, _ks in self._prev_groups.items()}

        # ── Resolve rotating MACs to canonical IDs ────────────────────────────
        # Build a mapping {raw_addr_upper → canonical_key} so that all rotating
        # MACs from the same phone merge into one Kalman state entry.
        resolver = await get_resolver(self.hass)
        _rpa_map: dict[str, str] = {}  # raw_addr → canonical_key
        if resolver.has_devices():
            for ad in (snap.get("ble") or {}).get("advertisements") or []:
                raw = str(ad.get("address") or "").upper()
                if raw and raw not in _rpa_map:
                    res = resolver.resolve_address(raw)
                    if res:
                        _rpa_map[raw] = str(res["canonical_id"]).upper()

        # ── Build per-device RSSI maps from raw advertisements ────────────
        # addr_src_rssi: {canonical_addr: {scanner_source: best_rssi}}
        # addr_tx_power: {canonical_addr: tx_power_level}
        # For resolved RPAs, the canonical_id is the key so all rotating MACs
        # from the same physical phone share one Kalman filter state.
        addr_src_rssi: dict[str, dict[str, float]] = {}
        addr_tx_power: dict[str, int] = {}
        # Stale-ad gate: only readings younger than ~3 polls may enter the
        # positioning fusion.  Without this, a receiver that last heard the
        # tag minutes ago keeps re-injecting its old RSSI every poll and
        # drags the position toward where the tag USED to be.  (The snapshot
        # keeps its wide age window for the UI object list — this gate only
        # protects the Kalman/spatial inputs.)
        _max_ad_age_s = 3.0 * self.update_interval.total_seconds()
        # Radios the user marked lost/disabled must not vote in positioning
        # (their handlers document this; the UI decoration keeps showing them)
        # One rule, one implementation — this used to know about lost and
        # disabled but not about excluded_scanners, so a receiver the user had
        # masked went on entering the RSSI maps while the smoothed-state purge
        # a few lines below was busy removing it.
        _excluded_srcs: set[str] = set(self._excluded_sources())
        # Per-receiver minimum signal (opt-in; presence_rules.scanner_floors),
        # read with the masks above. Empty: nothing below changes.
        _floors: dict[str, float] = getattr(self, "_floor_cache", None) or {}
        _floor_drops = 0
        # The same readings with nothing floored, for auto-calibration only:
        # a floor is a positioning choice and must never change what is saved
        # as a calibration point. With no floors set it IS addr_src_rssi.
        _cal_rssi: dict[str, dict[str, float]] = {} if _floors else addr_src_rssi
        _cal_ages: dict[tuple[str, str], float] = {}
        _es_map: dict[str, dict[str, float]] = {}
        _ad_ages: dict[tuple[str, str], float] = {}
        _ad_seen: dict[tuple[str, str], Any] = {}
        for ad in (snap.get("ble") or {}).get("advertisements") or []:
            raw_addr = str(ad.get("address") or "").upper()
            addr = _rpa_map.get(raw_addr, raw_addr)  # canonical or raw
            src  = ad.get("source")
            rssi = ad.get("rssi")
            # Capture TX Power Level from the advertisement (BLE AD type 0x0A)
            # — a static device property, safe to take from an old ad.
            tx_pwr = ad.get("tx_power")
            if addr and tx_pwr is not None and addr not in addr_tx_power:
                addr_tx_power[addr] = int(tx_pwr)
            _age = ad.get("age_s")
            if isinstance(_age, (int, float)) and _age > _max_ad_age_s:
                continue
            if src and str(src) in _excluded_srcs:
                continue
            _floored = bool(_floors) and _below_floor(_floors, src, rssi)
            if _floored:
                _floor_drops += 1
            if addr and src and rssi is not None:
                # For merged RPAs, prefer the FRESHEST reading per scanner —
                # keeping the strongest let an old strong ad from a previous
                # rotating-MAC generation permanently outrank the live weaker
                # one.  Near-simultaneous readings (±0.5 s) break strongest.
                _k2 = (addr, str(src))
                _a = float(_age) if isinstance(_age, (int, float)) else 0.0
                if not _floors:
                    _targets = ((addr_src_rssi, _ad_ages),)
                elif _floored:            # calibration still takes it
                    _targets = ((_cal_rssi, _cal_ages),)
                else:
                    _targets = ((addr_src_rssi, _ad_ages), (_cal_rssi, _cal_ages))
                for _map, _ages in _targets:
                    existing = _map.setdefault(addr, {})
                    _prev_a = _ages.get(_k2)
                    if (str(src) not in existing
                            or _a < _prev_a - 0.5
                            or (abs(_a - _prev_a) <= 0.5 and float(rssi) > existing[str(src)])):
                        existing[str(src)] = float(rssi)
                        _ages[_k2] = _a
                        if _ages is _ad_ages:
                            _ad_seen[_k2] = ad.get("last_seen")
            if _floored:
                continue
            # ESPresense nodes publish a node-calibrated, node-filtered
            # distance — collect it so the spatial path can use it directly
            # instead of re-deriving distance via the global path-loss model.
            _es_d = ad.get("espresense_distance")
            if addr and src and _es_d is not None:
                try:
                    _es_map.setdefault(addr, {})[str(src)] = float(_es_d)
                except (TypeError, ValueError):
                    pass
        self._espresense_dist = _es_map
        # ── Each advert once ────────────────────────────────────────────────
        # A reading is kept for positioning while it is under three polls old,
        # so a scanner with nothing new handed the Kalman the same advert two
        # or three polls running, and each time the filter took it as fresh
        # evidence: the old reading pulled harder than one reading should, and
        # the filter grew surer than it was. An advert the last poll already
        # used (the same scanner, the same time heard) is left out now; to the
        # Kalman that scanner simply has nothing new this poll, which its
        # silence grace already handles. Readings with no time are kept.
        _used_prev = self._adverts_used
        self._adverts_used = {k: v for k, v in _ad_seen.items() if v}
        for (_ua, _us), _seen in self._adverts_used.items():
            if _used_prev.get((_ua, _us)) == _seen:
                (addr_src_rssi.get(_ua) or {}).pop(_us, None)
        # positioning_stay_put: a receiver's silence about a device says something only while it hears others.
        self._heard_now = ({_s for _m in addr_src_rssi.values() for _s in _m}
                           if self._choice_on("positioning_stay_put") else None)
        # positioning_held_readings: what each receiver heard this poll, at any strength, and its habit (_rx_note).
        self._rx_note(snap, _rpa_map, _excluded_srcs, _max_ad_age_s, time.monotonic())
        if _floors:
            # Readings the receivers' floors kept out this poll (opt-in report).
            record_duration(self.hass, "floor_drop", float(_floor_drops))
        self._addr_tx_power = addr_tx_power
        # Per-receiver path-loss fits (metres-based) from the calibration
        # store, refreshed once per poll for the spatial distance conversion.
        try:
            _calib_pl = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            if _calib_pl and hasattr(_calib_pl, "path_loss_by_source"):
                # With the house's shape in use (house_shape.py), the radio model made with it.
                _shp = self._shape is not None and (self._shape.slabs is not None or self._shape.heights is not None)
                self._pl_fits = (_calib_pl.path_loss_by_source(True) if _shp else _calib_pl.path_loss_by_source()) or {}
            else:
                self._pl_fits = {}
        except Exception:
            _QUIET_COUNTS["presence:poll_path_loss_fits"] += 1
            self._pl_fits = {}

        # ── Build source-to-area and source-to-floor lookups ──────────────
        # Phase 1: read from the positioning fabric (ModelStore) when available.
        # In auto mode, also write-back any new radios from the snapshot.
        source_to_area: dict[str, str] = {}
        source_to_floor: dict[str, str] = {}
        _model = self.hass.data.get(DOMAIN, {}).get(DATA_MODEL)
        if _model:
            # The building's floors come from the HA floor registry, and the
            # positioning side needs them PERSISTED — floor_stack_index reads
            # the stored list, not the panel's live view of the registry, and
            # an unsynced list makes every storey collapse onto one slab.
            # Idempotent: it only writes when the set actually changed.
            try:
                from homeassistant.helpers import floor_registry as _fr_helper  # noqa: PLC0415
                _fr = _fr_helper.async_get(self.hass)
                await _model.async_sync_floors([
                    {"id": f.floor_id, "name": f.name, "level": getattr(f, "level", None)}
                    for f in _fr.async_list_floors()
                ])
            except Exception as _fl_err:
                _QUIET_COUNTS["presence:poll_floor_registry"] += 1
                _LOGGER.debug("Floor registry sync: %s", _fl_err)

            # In auto mode, sync snapshot radios into the fabric
            _radios = (snap.get("ble") or {}).get("radios") or []
            if _model.sync_mode() == "auto" and _radios:
                try:
                    await _model.async_sync_from_snapshot(_radios)
                    # One-time prune: remove ha_sync entries that aren't actual radios
                    if not getattr(self, "_fabric_pruned", False):
                        _radio_srcs = {str(r.get("source")) for r in _radios if r.get("source")}
                        _pruned = await _model.async_prune_non_radio_scanners(_radio_srcs)
                        self._fabric_pruned = True
                        if _pruned:
                            _LOGGER.info("Fabric: pruned %d non-radio scanner entries", _pruned)
                except Exception as _sync_err:
                    _LOGGER.warning("Fabric sync error: %s", _sync_err)
            # Read scanner mappings from fabric (includes both ha_sync and manual)
            source_to_area, source_to_floor = _model.get_scanner_mappings()

        # Fallback: if fabric has no scanners yet, build from snapshot directly
        # (first poll before fabric is populated)
        if not source_to_area:
            _area_to_floor: dict[str, str] = {}
            try:
                from homeassistant.helpers import area_registry as _ar_reg  # noqa: PLC0415
                for _a in _ar_reg.async_get(self.hass).async_list_areas():
                    _fl = getattr(_a, "floor_id", None)
                    if _a.name and _fl:
                        _area_to_floor[_a.name] = str(_fl)
            except Exception as _area_err:
                _QUIET_COUNTS["presence:poll_area_registry"] += 1
                _LOGGER.debug("Area registry floor lookup: %s", _area_err)
            for r in (snap.get("ble") or {}).get("radios") or []:
                src  = r.get("source")
                area = r.get("area_name") or r.get("area")
                if src and area:
                    source_to_area[str(src)] = str(area)
                    fl = _area_to_floor.get(str(area))
                    if fl:
                        source_to_floor[str(src)] = fl

        # ── Apply per-scanner RSSI calibration offsets ────────────────────
        # Users can set per-scanner dBm offsets in Settings → Presence to
        # compensate for hardware differences between ESPHome boards.
        try:
            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _scanner_offsets: dict[str, float] = ((_st.data if _st else {}).get("scanner_offsets") or {})
            if _scanner_offsets:
                for _am in (list(addr_src_rssi.values())
                            + (list(_cal_rssi.values()) if _cal_rssi is not addr_src_rssi else [])):
                    for _src in _am:
                        _off = _scanner_offsets.get(_src)
                        if _off:
                            _am[_src] = _am[_src] + float(_off)
        except Exception as _off_err:
            _QUIET_COUNTS["presence:poll_scanner_offsets"] += 1
            _LOGGER.debug("Scanner offset application: %s", _off_err)

        # ── Mask excluded scanners (issue #59) ───────────────────────────
        # A scanner that physically moves reports readings that are actively
        # misleading rather than merely absent, so the user can mask it out.
        # This is the single ingestion choke point: every matcher downstream
        # (k-NN, RSSI fallback voting, floor selection, trilateration) reads
        # from addr_src_rssi, so dropping the source here removes its
        # influence everywhere at once.
        #
        # The smoothed state must be purged too, not just the live readings:
        # an entry in _ema_rssi survives a silent source for ~5 minutes,
        # decaying while it still votes — so masking only the live map would
        # leave the excluded scanner influencing rooms long after exclusion.
        # Nothing stored is modified: un-excluding restores the source's
        # influence on the next poll.
        _excluded = self._excluded_sources()
        if _excluded:
            # Also drop it as a room/floor ANCHOR, not just as a reading: left
            # in source_to_area it still defines a known room and counts toward
            # the per-floor scanner census, so a wandering scanner would keep
            # steering floor selection and the k-NN room-override gate even
            # with all its readings gone.
            for _src in _excluded:
                source_to_area.pop(_src, None)
                source_to_floor.pop(_src, None)
            for _am in (list(addr_src_rssi.values())
                        + (list(_cal_rssi.values()) if _cal_rssi is not addr_src_rssi else [])):
                for _src in _excluded:
                    _am.pop(_src, None)
            for _sm in self._ema_rssi.values():
                for _src in _excluded:
                    _sm.pop(_src, None)
            for _kpm in self._kalman_p.values():
                for _src in _excluded:
                    _kpm.pop(_src, None)

        # ── Dynamic vote-window sizing from room_change_delay_s setting ───
        # The user sets a desired delay in seconds; we convert that to a
        # vote window size and simple-majority threshold.  E.g. 20s at 10s
        # poll → window=2, threshold=2 (must win 2 of last 2 polls).
        try:
            _st2 = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _delay_s = room_change_delay_s(_st2.data if _st2 else {})
            _delay_s = max(0.0, min(300.0, _delay_s))
            _dyn_vote_window, _dyn_vote_threshold = vote_size(_delay_s, self.update_interval.total_seconds())
        except Exception:
            _QUIET_COUNTS["presence:poll_vote_settings"] += 1
            _dyn_vote_window = _VOTE_WINDOW
            _dyn_vote_threshold = _VOTE_THRESHOLD

        objects: list[dict[str, Any]] = (snap.get("objects") or {}).get("list") or []
        result: dict[str, Any] = {}

        # ── Load pinned beacons from fabric (floor-based, no maps) ─────────
        _pinned: dict[str, dict[str, Any]] = {}
        try:
            if _model:
                for _bk_key, _bk_pos in _model.beacon_positions_m().items():
                    if not isinstance(_bk_pos, dict):
                        continue
                    _pinned[_bk_key] = {
                        "room": _bk_pos.get("room", ""),
                        "floor_id": _bk_pos.get("floor_id", ""),
                        "x_m": _bk_pos.get("x_m"),
                        "y_m": _bk_pos.get("y_m"),
                    }
        except Exception:
            _QUIET_COUNTS["presence:poll_pinned_beacons"] += 1
            pass

        # Floor-based room set from fabric geometry, and each room's floor —
        # the fabric is the one place that relationship is authoritative.
        _fabric_rooms: set[str] = set()
        _floor_of_room: dict[str, str] = {}
        if _model:
            _geo_all = _model.room_geometry_m()
            _fabric_rooms = set(_geo_all.keys())
            _floor_of_room = {r: str((g or {}).get("floor_id") or "")
                              for r, g in _geo_all.items() if isinstance(g, dict)}
        self._read_room_rules(_model)

        # ── Spatial data from fabric (metre-space, floor-based, no maps) ──
        self._use_metres = False
        try:
            if _model:
                self._room_centroids = _model.room_centroids_m()
                self._scanner_positions = {
                    src: (pos["x_m"], pos["y_m"], pos.get("floor_id", ""))
                    for src, pos in _model.scanner_positions_m().items()
                }
                self._max_range_m = _site_range_cap(self._scanner_positions)
                _geo_all = _model.room_geometry_m()
                self._floor_bounds = _floor_bounds_from_geometry(_geo_all)
                # The building footprint is the UNION OF THE ROOMS. _floor_bounds
                # is a box around them — a superset, useful only to reject early.
                self._floor_rooms = {}
                for _rn, _rg in (_geo_all or {}).items():
                    self._floor_rooms.setdefault(str((_rg or {}).get("floor_id") or "main"), {})[_rn] = _rg
                # 3D: absolute scanner heights + floor stack (issue #54)
                self._scanner_abs_z = _model.scanner_absolute_z_m()
                from .calibration_store import receiver_at  # noqa: PLC0415
                self._scanner_heights = {src: (a[3] if (a := receiver_at(pos)) else None)
                                         for src, pos in _model.scanner_positions_m().items()}
                self._floor_bases = _model.floor_base_elevations_m()
                self._floor_stack_idx = _model.floor_stack_index()
                _mb = _model.rf_barriers_m()
                self._rf_barriers = [
                    {
                        "points": [(float(p[0]), float(p[1])) for p in (b.get("points_m") or [])],
                        "attenuation_dbm": float(b.get("attenuation_dbm", 6)),
                        "material": str(b.get("material", "custom")),
                        "floor_id": str(b.get("floor_id", "")),
                        "linked_entity_id": b.get("linked_entity_id"),
                        # A linked sensor that reads backwards, and what the wall is (a window or a door): read by
                        # _resolve_door_attenuation.
                        "invert_state": b.get("invert_state") is True,
                        "name": str(b.get("name") or ""),
                    }
                    for b in _mb if len(b.get("points_m") or []) >= 2
                ]
                if self._wall_fix:
                    # positioning_wall_materials: each class's proven correction (materials.py), before a linked
                    # door's state, so an open one still takes nothing.
                    from . import materials as _materials  # noqa: PLC0415
                    self._rf_barriers = _materials.corrected(self._rf_barriers, self._wall_fix)
                self._resolve_door_attenuation()
                if self._room_centroids or self._scanner_positions:
                    self._use_metres = True
        except Exception:
            _QUIET_COUNTS["presence:poll_model_geometry"] += 1
            pass

        await self._async_house_shape(_model)
        await self._async_floor_house(_model)
        self.vote_floor = {}

        # ── The site's coverage floor (outside attribution) ─────────────────
        # Measured from indoor calibration points when there are enough;
        # modelled from scanner geometry as the fallback; inactive on a site
        # with no outdoor floor at all. Recomputed only when its inputs move.
        try:
            self._refresh_coverage_floor(_model, source_to_floor, source_to_area)
        except Exception as _cov_err:
            _QUIET_COUNTS["presence:poll_coverage_floor"] += 1
            _LOGGER.debug("Coverage floor: %s", _cov_err)

        # What someone looks after is never background (is_background_object).
        # Read here, on the event loop: the loop below may run on the executor.
        try:
            _kept_bg: frozenset[str] | None = kept_keys(self.hass)
        except Exception:  # noqa: BLE001 — this poll smooths every object, as for someone's
            _QUIET_COUNTS["presence:poll_kept_keys"] += 1
            _kept_bg = None
        _counts = {"smoothed": 0, "background": 0}

        # The poll's scanner -> area map, kept for the held-out test (heldout.py).
        self._last_source_to_area = dict(source_to_area)

        # Pinned objects whose room is the pin's. A pin's room must be a real
        # room. Legacy pins stamped a device LABEL into room when geometry
        # couldn't resolve — confirming those creates phantom "rooms" on the
        # overview.
        self._pin_rooms = {
            _pk: _pp["room"] for _pk, _pp in _pinned.items()
            if _pp["room"] and (_pp["room"] in _fabric_rooms or _pp["room"] in self._room_centroids)
        }

        # positioning_signal_map: each own device's step over the signal map, worked out before the loop reads it.
        # With the databases suspended it is silent like every other method that learned from them.
        if self.suspended:
            self.signal.rest()
        else:
            await self.signal.async_poll(self._signal_devices(objects, addr_src_rssi, _pinned, _rpa_map) if self.signal.on() else {})
        # "Floor unsure" where the map never measured (_placed): each linked robovac's beacon and the floor its link
        # names, read here, on the event loop.
        _linked = self._linked_floors(objects) if self._floor_unsure_on() else {}

        # positioning_parked_outside: the house's Outside area and the things it may move, read here, on the event loop,
        # as they come from Home Assistant's areas and people.
        self._parked_room, self._parked_things = self._parked_outside_inputs(objects, _pinned)

        def _object_loop() -> None:
            """CPU-heavy per-object smoothing pipeline (Kalman + k-NN + votes).

            Runs inline in shared CPU mode, or on the one-thread compute
            executor in single/dedicated modes so HA's event loop stays
            responsive.  Coordinator refreshes are serialized and only this
            worker touches the smoothing state, so no locking is needed.
            """
            _failed: list[str] = []
            _prev_failed = set(self._object_failures)
            for obj in objects:
                key = obj.get("key", "")
                if not key:
                    continue
                try:

                    # ── Background objects: listed as they are (issue #91) ───────────
                    if is_background_object(obj, _kept_bg):
                        if key in self._known_objs:
                            self._evict_object(key)
                        _counts["background"] += 1
                        result[key] = obj
                        continue

                    # ── Re-entry detection: clear stale smoothing state ──────────────
                    # If this device was absent (stale) in the previous poll and is now
                    # back, reset the vote window and Kalman state so old-location votes
                    # don't slow down re-assignment.
                    # A labelled object never leaves the result (the object
                    # history replays it), so the grace loop never marks it
                    # _stale and its old room's votes survived a ten-hour
                    # absence: back through the hall, it was reported in the
                    # bedroom it left from. The grace loop's own rule — a real
                    # absence is over 60 s — applies to it here.
                    _age_q = obj.get("age_s")
                    _quiet_now = isinstance(_age_q, (int, float)) and _age_q >= 60.0
                    _back = key in self._quiet_keys and not _quiet_now
                    if _quiet_now:
                        self._quiet_keys.add(key)
                    elif _back:
                        self._quiet_keys.discard(key)
                    if (self._known_objs.get(key, {}).get("_stale") or _back) and not self._still_there(
                            key, obj, addr_src_rssi, _rpa_map):
                        self._room_votes.pop(key, None)
                        self._room_confidence.pop(key, None)
                        self._room_unsure.pop(key, None)
                        self._unsure_run.pop(key, None)
                        self._clear_run.pop(key, None)
                        # A device that was away and is back must not be judged on
                        # readings from before it left. That applies to every kind
                        # of location evidence, not just the coverage window —
                        # the floor it was last on is a claim about where it was,
                        # and an absence is exactly when that claim expires.
                        self._coverage_hist.pop(key, None)
                        self._outside_by_cov.pop(key, None)
                        self._parked_now.discard(key)
                        self._floor_evidence.pop(key, None)
                        self._device_floor.pop(key, None)
                        self._room_floor_state.pop(key, None)
                        self._solve_floor.pop(key, None)
                        self._still.pop(key, None)
                        self._floor_lead.pop(key, None)
                        self._floor_held.pop(key, None)
                        self._floor_heard.pop(key, None)
                        self._floor_unsure.pop(key, None)
                        self._stairs_state.pop(key, None)
                        self._link_held.pop(key, None)
                        self._move_held.pop(key, None)
                        # A stale room must not anchor first-poll attribution —
                        # clear the confirmed room and the adaptive novelty vector too.
                        # Back from a short gap (quiet, never away): the room
                        # is kept as the next confirmation's "from" room, or
                        # Kitchen -> Garden after 90 s unheard was never reported.
                        # The same for one the snapshot stopped listing for a
                        # minute or two (the _stale mark): it was shown in that
                        # room all the while, and the next room was reported
                        # as a first placement, from nowhere.
                        _was_room = self._confirmed_room.pop(key, None)
                        if _was_room and key in self._prev_present:
                            self._room_before_gap[key] = _was_room
                            self._room_gap_mono[key] = time.monotonic()
                        if key not in self._prev_present:      # away, not a short gap: back from nowhere, as any
                            self._parked_out.pop(key, None)
                        self._adaptive_last_vec.pop(key, None)
                        self._knn_position.pop(key, None)
                        self._smooth_xy.pop(key, None)
                        self._spatial_position.pop(key, None)
                        self._spatial_smooth_xy.pop(key, None)
                        if obj.get("kind") in ("ble", "private_ble"):
                            # For private_ble, use canonical_id as Kalman key.
                            # A Find My tag's address is the one it was named
                            # by; its live one is current_address (findmy.py).
                            _raw_addr = str(obj.get("current_address") or obj.get("address") or "").upper()
                            addr_clear = _rpa_map.get(_raw_addr, _raw_addr)
                            self._ema_rssi.pop(addr_clear, None)
                            self._kalman_p.pop(addr_clear, None)
                            self._silence_miss.pop(addr_clear, None)
                            self._advert_gap.pop(addr_clear, None)
                        elif obj.get("kind") == "ibeacon":
                            self._ema_rssi.pop(key, None)
                            self._kalman_p.pop(key, None)
                            self._silence_miss.pop(key, None)
                            self._advert_gap.pop(key, None)

                    # Cache the live copy for home/away persistence
                    self._last_seen[key] = now
                    self._away_miss[key] = 0  # reset grace counter — device is present

                    self._known_objs[key] = dict(obj)

                    # ── Per-object smoothing pipeline ──────────────────────────────
                    # Only BLE and iBeacon objects go through our Kalman + Gaussian +
                    # vote pipeline.  Entity-based trackers (e.g. Bermuda) arrive
                    # pre-smoothed from their own integration.
                    if obj.get("kind") in ("ble", "private_ble"):
                        obj = dict(obj)  # copy — don't mutate the snapshot list in place
                        # The address being heard now: a Find My tag's object
                        # keeps the address it was named by, and its live one
                        # in current_address — smoothing the named one froze
                        # its room after the first change (round 9).
                        raw_addr = str(obj.get("current_address") or obj.get("address") or "").upper()
                        # For private_ble, use canonical_id as Kalman state key so all
                        # rotating MACs share one continuous smoothing state.
                        smooth_addr = _rpa_map.get(raw_addr, raw_addr)
                        self._rekey_kalman_state(key, smooth_addr)
                        smoothed_room = self._smooth_room(
                            key, smooth_addr, addr_src_rssi, source_to_area,
                            _dyn_vote_window, _dyn_vote_threshold, source_to_floor,
                            _fabric_rooms, now)
                        if smoothed_room:
                            obj["room"] = smoothed_room
                        elif key in self._parked_now:
                            obj["room"] = ""        # parked outside: never the snapshot's nearest receiver's room
                        if key in self._parked_now:
                            obj["parked_outside"] = True    # what its entities and the panel read (room_or_outside)
                        obj["_smoothed"] = True
                        _counts["smoothed"] += 1
                        obj["room_confidence"] = self._room_confidence.get(key, 0.0)
                        obj["rssi_margin_confidence"] = self._rssi_margin_confidence.get(key, 0.0)
                        # Propagate sub-room position (_shown_place).
                        _pos = self._shown_place(key)
                        if key in self._room_unsure:
                            obj["room_unsure"] = self._room_unsure[key]
                        if _pos:
                            obj.update(self._placed(key, _pos, None if key in _pinned else obj.get("room"), now,
                                                    _linked.get(key)))
                            # Metres only: where the thing is, not where it lands
                            # on some photo. Drawing that is the panel's job.
                            obj["knn_confidence"] = _pos.get("confidence")
                            if _pos.get("x_m") is not None:
                                obj["x_m"] = _pos["x_m"]
                                obj["y_m"] = _pos["y_m"]
                                obj["floor_id"] = _pos.get("floor_id", obj.get("floor_id", ""))
                            # k-NN's weighted room vote, normalised to fractions —
                            # the "why this room" breakdown. Only present when
                            # _pos came from k-NN (spatial has no vote to show).
                            if _pos.get("room_scores"):
                                obj["room_scores"] = _pos["room_scores"]
                            # The guess before a robot room correction moved it (robot_tighten.py).
                            if _pos.get("tighten_from"):
                                obj["tighten_from"] = _pos["tighten_from"]
                        # Store Kalman-smoothed per-source RSSI for scanner distance sensors
                        obj["_source_rssi"] = dict(self._ema_rssi.get(smooth_addr, {}))
                        if self._held_on:   # positioning_held_readings: a held reading never looks heard now
                            obj["_source_rssi_age_s"] = self._reading_ages(smooth_addr)
                        # Propagate TX power if seen in advertisements
                        if smooth_addr in addr_tx_power:
                            obj.setdefault("tx_power", addr_tx_power[smooth_addr])
                        elif raw_addr in addr_tx_power:
                            obj.setdefault("tx_power", addr_tx_power[raw_addr])
                        obj["source_distances_m"] = self._source_distances_m(obj["_source_rssi"], obj)
                        self._known_objs[key] = dict(obj)  # refresh with smoothed data
                    elif obj.get("kind") == "ibeacon":
                        obj = dict(obj)
                        # iBeacons may advertise from multiple MAC addresses (rotation).
                        # Merge RSSI across all known addresses, keeping the strongest
                        # per scanner, then feed the merged dict into _smooth_room under
                        # the UUID-based key (not a MAC address).
                        merged_src: dict[str, float] = {}
                        for a in (obj.get("all_addresses") or []):
                            for src, rssi in addr_src_rssi.get(str(a).upper(), {}).items():
                                if src not in merged_src or rssi > merged_src[src]:
                                    merged_src[src] = rssi
                        # Pass merged RSSI under the UUID key as a synthetic single-addr dict
                        synthetic = {key: merged_src} if merged_src else {}
                        smoothed_room = self._smooth_room(
                            key, key, synthetic, source_to_area,
                            _dyn_vote_window, _dyn_vote_threshold, source_to_floor,
                            _fabric_rooms, now)
                        if smoothed_room:
                            obj["room"] = smoothed_room
                        elif key in self._parked_now:
                            obj["room"] = ""        # parked outside: never the snapshot's nearest receiver's room
                        if key in self._parked_now:
                            obj["parked_outside"] = True    # what its entities and the panel read (room_or_outside)
                        obj["_smoothed"] = True
                        _counts["smoothed"] += 1
                        obj["room_confidence"] = self._room_confidence.get(key, 0.0)
                        obj["rssi_margin_confidence"] = self._rssi_margin_confidence.get(key, 0.0)
                        # Propagate sub-room position (_shown_place).
                        _pos_ib = self._shown_place(key)
                        if key in self._room_unsure:
                            obj["room_unsure"] = self._room_unsure[key]
                        if _pos_ib:
                            obj.update(self._placed(key, _pos_ib, None if key in _pinned else obj.get("room"), now,
                                                    _linked.get(key)))
                            obj["knn_confidence"] = _pos_ib.get("confidence")
                            if _pos_ib.get("x_m") is not None:
                                obj["x_m"] = _pos_ib["x_m"]
                                obj["y_m"] = _pos_ib["y_m"]
                                obj["floor_id"] = _pos_ib.get("floor_id", obj.get("floor_id", ""))
                            if _pos_ib.get("room_scores"):
                                obj["room_scores"] = _pos_ib["room_scores"]
                            if _pos_ib.get("tighten_from"):
                                obj["tighten_from"] = _pos_ib["tighten_from"]
                        # Store Kalman-smoothed per-source RSSI for scanner distance sensors
                        obj["_source_rssi"] = dict(self._ema_rssi.get(key, {}))
                        if self._held_on:   # positioning_held_readings: a held reading never looks heard now
                            obj["_source_rssi_age_s"] = self._reading_ages(key)
                        obj["source_distances_m"] = self._source_distances_m(obj["_source_rssi"], obj)
                        self._known_objs[key] = dict(obj)  # refresh with smoothed data

                    # ── Pinned beacon room override ──────────────────────────────────
                    if key in _pinned:
                        _pin = _pinned[key]
                        obj = dict(obj)  # copy — the snapshot is shared via the TTL cache
                        _pin_room = self._pin_rooms.get(key)
                        if _pin_room:
                            obj["room"] = _pin_room
                            # The room it is SHOWN in changed (first shown
                            # here, or just pinned): that is its room change,
                            # reported as any other is. _smooth_room reports
                            # none for it. It did: the pin put the confirmed
                            # room back every poll, so each poll the vote was
                            # met was "pin room -> solved room" again, with an
                            # alert, a history row and a tag event each time,
                            # for a beacon whose shown room never changed.
                            _was_room = self._confirmed_room.get(key)
                            if _was_room != _pin_room:
                                _from_room = _was_room if _was_room is not None else self._room_before_gap.pop(key, None)
                                if _from_room != _pin_room:
                                    self._pending_room_changes.append((key, _from_room, _pin_room))
                                self._last_room_change_mono[key] = now
                                self._room_dwell_start[key] = now
                            self._confirmed_room[key] = _pin_room
                        obj["_pinned"] = True
                        # Drift (gap #6, best-in-class roadmap): this branch
                        # only ever overrides room — x_m/y_m above is still
                        # the solver's own live SOLVED position, computed the
                        # same way as for any other object. The pin's x_m/y_m
                        # is the declared TRUE position. The gap between them
                        # is a continuously-refreshed ground-truth check a
                        # one-off calibration walk point can never give.
                        if _pin.get("x_m") is not None:
                            obj["anchor_true_x_m"] = _pin["x_m"]
                            obj["anchor_true_y_m"] = _pin["y_m"]
                            obj["anchor_true_floor_id"] = _pin.get("floor_id", "")
                            obj["anchor_drift_m"] = compute_drift_m(
                                obj.get("x_m"), obj.get("y_m"), _pin["x_m"], _pin["y_m"],
                            )
                            obj["anchor_drift_severity"] = drift_severity(obj["anchor_drift_m"])

                    # Every object, whichever branch produced it — BLE, iBeacon,
                    # a pinned beacon, an entity tracker that arrived pre-smoothed
                    # from its own integration — is on the floor of its room. One
                    # site, after every way the room can be set, so a pin applied
                    # last or a kind with no branch cannot leave the solver's
                    # floor (or none) beside a room the fabric places elsewhere.
                    _fl = self._object_floor(obj.get("room"), obj.get("floor_id"), _floor_of_room)
                    _outside_now = bool(self._outside_by_cov.get(key))
                    if _fl != (obj.get("floor_id") or "") or _outside_now != bool(obj.get("outside")):
                        obj = dict(obj)  # copy — the snapshot is shared via the TTL cache
                        obj["floor_id"] = _fl
                        # Outside the covered building, by the site's coverage
                        # envelope — stated on the object so nothing has to infer
                        # it from a room name.
                        obj["outside"] = _outside_now

                    result[key] = obj

                except Exception as _obj_err:
                    # One object's failure is ONE OBJECT's failure. Without this
                    # boundary any exception in the per-object pipeline escaped to
                    # _async_update_data, the coordinator never assigned self.data,
                    # and EVERY entity in the install froze at its last value — a
                    # whole-product outage caused by one device's state. A house
                    # full of working sensors must not go dark because one tag is
                    # in a shape the solver did not expect.
                    _failed.append(key)
                    self._spatial_debug[key] = (
                        f"object_failed:{type(_obj_err).__name__}:{_obj_err}"[:200]
                    )
                    if key in _prev_failed:
                        _LOGGER.debug("PadSpan: object %s still failing", key, exc_info=True)
                    else:
                        _LOGGER.exception("PadSpan: object %s failed this poll", key)
                    # Emit it unrefined rather than dropping it. A device we could
                    # not improve is still a device that is here.
                    result.setdefault(key, obj)

            _prev = self._object_failures
            self._object_failures = _failed
            if _failed and set(_failed) != set(_prev):
                _LOGGER.warning(
                    "PadSpan: %d of %d objects failed this poll (%s); the rest updated normally",
                    len(_failed), len(objects), ", ".join(_failed[:5]),
                )
        _cpu_mode = self._effective_cpu_mode()
        if _cpu_mode == "shared" and self._loop_off_event_loop:
            _cpu_mode = "single"     # moved off after a slow loop (#91)
        _t_loop = time.perf_counter()
        if _cpu_mode == "shared":
            _object_loop()
        else:
            await self.hass.loop.run_in_executor(
                self._compute_executor_for(_cpu_mode), _object_loop)
        _loop_s = time.perf_counter() - _t_loop
        # The opt-in report's view of the work: how long the per-object
        # pipeline took, and how many objects it smoothed vs. listed as-is.
        record_duration(self.hass, "loop", _loop_s * 1000.0)
        if _cpu_mode == "shared" and _loop_s > _LOOP_ON_LOOP_MAX_S:
            # Home Assistant answered nothing for that long: the next loops
            # run on the compute worker, as cpu_mode "single" does.
            self._loop_off_event_loop = True
            from .telemetry import bump  # noqa: PLC0415
            bump(self.hass, "poll_loop_moved_off")
        # A big crowd (#91): the strangers the update leaves out are background
        # objects (none is anyone's, all past _BACKGROUND_AGE_S), counted as the
        # whole list counted them.
        _counts["background"] += int((((snap.get("objects") or {}).get("summary") or {}).get("held_shown")) or 0)
        self.last_object_counts = dict(_counts)

        # ── RSSI vector capture (opt-in, session-scoped, off by default) ─────
        # Observer only: it reads this poll's finished state and writes it to a
        # session file.  Nothing here feeds back into positioning, and when no
        # session is running the cost is one dict lookup and one bool read.
        #
        # It sits here rather than inside _object_loop for two reasons: one
        # site covers all three object kinds, and this is the event loop —
        # inside the loop we may be on the compute executor, where awaiting a
        # flush is not legal.
        _cap = self.hass.data.get(DOMAIN, {}).get(DATA_CAPTURE)
        if _cap is not None and _cap.recording:
            try:
                _st_f = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
                _followed_addrs = set((_st_f.data if _st_f else {}).get("followed_addrs") or [])
                _cap.record_frame(
                    result, addr_src_rssi, _rpa_map,
                    source_to_area, source_to_floor,
                    poll_s=self.update_interval.total_seconds(),
                    vote_window=_dyn_vote_window, vote_threshold=_dyn_vote_threshold,
                    pinned=_pinned, followed=_followed_addrs, coord=self)
                await _cap.async_maybe_flush()
            except Exception as err:
                _QUIET_COUNTS["presence:poll_capture_frame"] += 1
                _LOGGER.debug("Capture frame failed: %s", err)

        # ── Auto-calibration from pinned beacons ─────────────────────────────
        if _pinned:
            await self._inject_beacon_calibration(now, _pinned, result, _cal_rssi, _rpa_map)

        # ── Grace period for missing objects ──────────────────────────────────
        # Devices that vanish from BLE get a 120s grace period (12 polls) to
        # cover normal BLE advertisement gaps.  After grace expires, the device
        # is evicted immediately — no lingering stale objects on the map.
        _evict_keys: list[str] = []
        _poll_s = max(1.0, self.update_interval.total_seconds())
        _away_grace_polls = max(2, round(_AWAY_GRACE_S / _poll_s))
        for key, last_obj in list(self._known_objs.items()):
            if key in result:
                continue
            miss = self._away_miss.get(key, 0) + 1
            self._away_miss[key] = miss
            if miss < _away_grace_polls:
                # Grace period — kept in the result as it was last listed,
                # its age going on from there. The age was set to 0 here
                # ("just heard"), so a device that had been silent for hours
                # or days, away all that time, "arrived" at the moment the
                # snapshot stopped listing it: an arrival alert and the
                # arrive rules for a device nobody had heard.
                grace = dict(last_obj)
                _age0 = last_obj.get("age_s")
                if isinstance(_age0, (int, float)) and not isinstance(_age0, bool):
                    grace["age_s"] = float(_age0) + max(0.0, now - self._last_seen.get(key, now))
                else:
                    grace["age_s"] = 0.0
                # After a REAL absence (>60 s, not a routine 1-2 poll ad gap),
                # mark the cached copy stale so re-entry gets a fresh vote /
                # Kalman state instead of resuming old-location votes.  This
                # is what arms the re-entry cleanup branch, which previously
                # never fired because nothing set _stale.
                if miss * _poll_s >= 60.0:
                    grace["_stale"] = True
                    self._known_objs[key]["_stale"] = True
                result[key] = grace
                continue
            # Grace expired — evict
            _evict_keys.append(key)
        for key in _evict_keys:
            self._evict_object(key)

        # ── PadSpan automations: arrive/depart triggers ──────────────────────
        # Present = in the result AND not past the away timeout — the trackers'
        # own rule (presence_rules.is_away). It was every key in the result,
        # and the object history replays a labelled device forever, so a
        # tagged phone never left it: "arrived" fired once, the first time it
        # was seen, and "departed" never — no on_arrive/on_depart alerts, no
        # padspan_device_arrived/departed events, no arrive/depart rules.
        # Departed is "was present, now not": gone quiet, or evicted.
        _away_s = away_timeout_s(self.hass)
        _cur_present = {k for k, o in result.items()
                        if isinstance(o, dict) and not is_away(o, _away_s)}
        # By device: a label on two keys "left" when one key went quiet while
        # the other was still heard (depart alert and rules with the phone home).
        _cur_groups: dict[str, list[str]] = {}
        # Freshest first; two keys of the same age in key order (they came in
        # the order of a set, which is not the same from one start to the next).
        for _k in sorted(_cur_present, key=lambda k: ((result[k].get("age_s")
                         if isinstance(result[k].get("age_s"), (int, float)) else 1e12), k)):
            _lbl = str(result[_k].get("user_label") or "").strip().lower()
            _cur_groups.setdefault(f"label:{_lbl}" if _lbl else _k, []).append(_k)
        # Every key a label is on, present or not: a rule or alert saved under
        # the key that went quiet first still matches the device's departure.
        _label_keys: dict[str, set[str]] = {}
        for _k, _o in result.items():
            _lbl = str((_o or {}).get("user_label") or "").strip().lower() if isinstance(_o, dict) else ""
            if _lbl:
                _label_keys.setdefault(f"label:{_lbl}", set()).add(_k)
        _members: dict[str, set[str]] = {}
        if self._presence_primed and _away_s == self._prev_away_s:
            _arrived, _departed = set(), set()
            # A device whose label changed (named, renamed, the wizard naming
            # its second key) is a new group with a key that was already
            # present: not an arrival, and the old group is not a departure.
            for _g in _cur_groups.keys() - _prev_groups.keys():
                if any(_k in self._prev_present for _k in _cur_groups[_g]):
                    continue
                _arrived.add(_cur_groups[_g][0])
                _members[_cur_groups[_g][0]] = set(_cur_groups[_g]) | _label_keys.get(_g, set())
            for _g in _prev_groups.keys() - _cur_groups.keys():
                if any(_k in _cur_present for _k in _prev_groups[_g]):
                    continue
                _departed.add(_prev_groups[_g][0])
                _members[_prev_groups[_g][0]] = set(_prev_groups[_g]) | _label_keys.get(_g, set())
        else:
            # First poll since start: a baseline, not an arrival of everyone
            # (that sent every on_arrive alert on each Home Assistant restart).
            # The same when the away timeout changed: raised, every device
            # heard within it "arrived"; lowered, they all "departed".
            self._presence_primed = True
            _arrived, _departed = set(), set()
        # A key that went away has no short-gap room to carry (a homecoming
        # starts fresh, BUG_LOG #30).
        for _k in self._prev_present - _cur_present:
            self._room_before_gap.pop(_k, None)
        self._prev_present = _cur_present
        self._prev_groups = _cur_groups
        self._prev_away_s = _away_s

        # ── Traceback: recorded from the poll ────────────────────────────────
        # It was recorded from the panel's live_snapshot request, so playback
        # had nothing for any time no PadSpan panel was open. The poll always
        # runs, and its result holds the smoothed room, metres and confidence
        # the panel's overlay copied in. Away objects keep their last room
        # here (the snapshot clears it), so they are left out by the same rule.
        _tb = self.hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
        if _tb is not None:
            try:
                _st_tb = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
                _tb_followed = {str(f).upper() for f in ((_st_tb.data if _st_tb else {}).get("followed_addrs") or [])}
                _tb.record_frame([o for k, o in result.items() if k in _cur_present], followed_set=_tb_followed)
                await _tb.async_maybe_save()
            except Exception as _tb_err:
                _QUIET_COUNTS["presence:poll_traceback"] += 1
                _LOGGER.debug("Traceback record failed: %s", _tb_err)

        if _arrived or _departed:
            try:
                await self._run_automations(_arrived, _departed, result, now, _members)
            except Exception as _auto_err:
                _LOGGER.warning("Automations error (non-fatal): %s", _auto_err)

        # ── Guest tags (guest_tags.py): returns at once while they are off ──
        try:
            from .guest_tags import async_poll as _guest_poll  # noqa: PLC0415
            await _guest_poll(self.hass, result, _cur_present)
        except Exception as _guest_err:
            _LOGGER.warning("Guest tags (non-fatal): %s", _guest_err)

        # ── Yesterday at home: once a day at the chosen time; nothing while off ──
        self._maybe_yesterday_home()
        # ── Lights follow people (lights_follow.py): returns at once while off ──
        # This poll's room for each key goes too: a room's own motion or
        # occupancy sensor may confirm an entry before Room Change Delay does.
        try:
            from .lights_follow import async_poll as _lights_follow_poll  # noqa: PLC0415
            await _lights_follow_poll(self.hass, result, _cur_present, self._last_candidate)
        except Exception as _lf_err:
            _LOGGER.warning("Lights follow people (non-fatal): %s", _lf_err)
        # ── Tell a person (tell.py): returns at once while it is off ──
        # Only the error's type is logged: nothing here may put a message's words in the log.
        try:
            from .tell import async_poll as _tell_poll  # noqa: PLC0415
            await _tell_poll(self.hass, result, self._last_candidate)
        except Exception as _tell_err:
            _LOGGER.warning("Tell a person (non-fatal): %s", type(_tell_err).__name__)

        # ── Adjacency co-visibility learning (Phase 1) ────────────────────────
        # In auto mode, when no map-derived adjacency exists, learn room
        # adjacency from scanner co-visibility patterns.
        if _model and _model.sync_mode() == "auto" and not self._room_centroids:
            _CO_VIS_RSSI_THRESHOLD = -80.0
            for _addr, _src_rssi in addr_src_rssi.items():
                # Collect rooms that heard this device strongly
                _heard_rooms: set[str] = set()
                for _src, _rssi in _src_rssi.items():
                    if _rssi > _CO_VIS_RSSI_THRESHOLD:
                        _rm = source_to_area.get(_src)
                        if _rm:
                            _heard_rooms.add(_rm)
                # Every pair of rooms that heard the same device = co-visible
                _rl = sorted(_heard_rooms)
                for _i in range(len(_rl)):
                    for _j in range(_i + 1, len(_rl)):
                        _pair = frozenset({_rl[_i], _rl[_j]})
                        self._co_visible[_pair] = self._co_visible.get(_pair, 0) + 1

            self._adj_learn_polls += 1
            if self._adj_learn_polls >= 50:
                self._adj_learn_polls = 0
                # Compute adjacency from co-visibility counts above median
                if self._co_visible:
                    _counts = sorted(self._co_visible.values())
                    _median = _counts[len(_counts) // 2] if _counts else 0
                    _learned_adj: dict[str, list[str]] = {}
                    for _pair, _cnt in self._co_visible.items():
                        if _cnt >= max(_median, 2):  # at least 2 observations
                            _rooms = list(_pair)
                            _learned_adj.setdefault(_rooms[0], []).append(_rooms[1])
                            _learned_adj.setdefault(_rooms[1], []).append(_rooms[0])
                    # Write to ModelStore (only if we learned something)
                    if _learned_adj:
                        for _rm_name, _neighbors in _learned_adj.items():
                            try:
                                await _model.async_set_adjacency(_rm_name, sorted(set(_neighbors)))
                            except Exception:
                                _QUIET_COUNTS["presence:poll_adjacency"] += 1
                                pass
                    self._co_visible.clear()

        # ── Fire follow-alerts for room changes ────────────────────────────────
        if self._pending_room_changes:
            await self._process_room_alerts(now, result)
            await self._record_movement(result)
            # Emit HA tag events for room changes (Feature 1)
            try:
                from .const import DATA_TAG_INTEGRATION
                tag_int = self.hass.data.get(DOMAIN, {}).get(DATA_TAG_INTEGRATION)
                if tag_int:
                    await tag_int.async_emit_room_changes(
                        self._pending_room_changes, result
                    )
            except Exception:
                _QUIET_COUNTS["presence:poll_tag_events"] += 1
                pass
            self._pending_room_changes.clear()
        # Follow room alerts held back by their cooldown.
        if self._room_alert_held:
            try:
                await self._flush_held_room_alerts(now, result)
            except Exception as _held_err:
                _QUIET_COUNTS["presence:poll_held_room_alerts"] += 1
                _LOGGER.debug("Held room alerts: %s", _held_err)
        # Room changes the tag events held back during their cooldown.
        try:
            from .const import DATA_TAG_INTEGRATION
            _ti = self.hass.data.get(DOMAIN, {}).get(DATA_TAG_INTEGRATION)
            if _ti is not None and _ti.has_held():
                await _ti.async_emit_held(result)
        except Exception:
            _QUIET_COUNTS["presence:poll_tag_events_held"] += 1
            pass

        # ── Proactive state cleanup ─────────────────────────────────────────────
        # Every 100 polls (~16 min at 10s interval), sweep all per-object state
        # dicts and evict keys that haven't been seen recently. This prevents
        # unbounded memory growth from transient BLE devices.
        if not hasattr(self, "_cleanup_counter"):
            self._cleanup_counter = 0
        self._cleanup_counter += 1
        if self._cleanup_counter >= 100:
            self._cleanup_counter = 0
            _stale_keys = []
            _cutoff = time.monotonic() - 1800.0  # 30 min
            for _k, _ts in list(self._last_seen.items()):
                if _ts < _cutoff and _k not in result:
                    _stale_keys.append(_k)
            for _k in _stale_keys:
                self._evict_object(_k)
            if _stale_keys:
                _LOGGER.debug("Proactive cleanup: evicted %d stale objects", len(_stale_keys))

        # ── Scanner health summary (Phase 3) ──────────────────────────────────
        # Expose per-scanner reliability figures for the UI to display.
        # Stored under a special key that won't collide with object keys.
        _sh: dict[str, Any] = {}
        for _src, _rel in self._scanner_reliability.items():
            _q = self._scanner_agree.get(_src)
            _polls = len(_q) if _q else 0
            _agree_pct = round(sum(_q) / _polls * 100, 0) if _polls else 100
            _sh[_src] = {
                "reliability": _rel,
                "agree_pct": _agree_pct,
                "polls": _polls,
                "room": source_to_area.get(_src, ""),
            }
        result["__scanner_health__"] = _sh

        # ── Experimental MQTT publishing ─────────────────────────────────────
        await self._async_mqtt_publish(result)

        return result

    # ── MQTT publishing (experimental) ───────────────────────────────────────

    async def _async_mqtt_publish(self, result: dict[str, Any]) -> None:
        """Publish device state to MQTT topics if enabled in settings.

        Publishes to padspan/devices/{slug}/state (JSON), /area, and /distance
        with retain=True so MQTT consumers get the last known state on connect.
        Only devices with a user_label are published (unlabeled devices are
        typically not interesting for external automation).
        Errors are silently logged — MQTT is optional and must never break the
        presence pipeline.
        """
        try:
            st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if not st or not (st.data or {}).get("mqtt_publish_enabled", False):
                return
            # MQTT not set up or not connected: this round is skipped and counted once, not once per device.
            from .telemetry import bump  # noqa: PLC0415
            # Nothing labelled, nothing to publish: no round, so no count either way (the report's skipped share).
            if not any(obj.get("user_label") for obj in result.values()):
                return
            if not mqtt_ready(self.hass):
                self._mqtt_down = True
                bump(self.hass, "mqtt_publish_skipped")
                return
            # Only now: mqtt_ready said MQTT is loaded, so this import is already done and never blocks the loop.
            from homeassistant.components.mqtt import async_publish  # noqa: PLC0415
            import json as _json  # noqa: PLC0415
            from .presence_rules import calc_distance  # noqa: PLC0415
            # The same away rule as the HA Area/Distance sensors: "home" used a
            # fixed 300 s, /area kept the last room while the sensor said
            # not_home, and /distance was never sent (nothing set "distance").
            _away_s = away_timeout_s(self.hass)
            sent = 0
            for key, obj in result.items():
                label = obj.get("user_label")
                if not label:
                    continue
                slug = mqtt_topic_slug(label)
                if not slug:
                    continue
                topic_base = f"padspan/devices/{slug}"
                # State JSON
                _away = is_away(obj, _away_s)
                payload = {
                    "room": room_or_outside(obj) or obj.get("room"),
                    "rssi": obj.get("rssi"),
                    "age_s": obj.get("age_s"),
                    "home": not _away,
                    "room_confidence": obj.get("room_confidence"),
                }
                # One device's failure is that device's: the try once wrapped
                # the whole loop, so one bad publish stopped every device after it.
                try:
                    await async_publish(self.hass, f"{topic_base}/state", _json.dumps(payload), retain=True)
                    await async_publish(self.hass, f"{topic_base}/area",
                                        "not_home" if _away else (room_or_outside(obj) or "unknown"), retain=True)
                    rssi = obj.get("rssi")
                    if not _away and isinstance(rssi, (int, float)):
                        await async_publish(self.hass, f"{topic_base}/distance",
                                            str(calc_distance(float(rssi), obj, self.hass)), retain=True)
                    sent += 1
                except Exception as err:  # noqa: BLE001
                    _QUIET_COUNTS["presence:mqtt_publish_one"] += 1
                    _LOGGER.debug("MQTT publish for %s failed", slug, exc_info=True)
                    bump(self.hass, "mqtt_publish_failed")
                    kind = mqtt_fail_kind(err)          # each name written out: the vocabulary test finds its call
                    if kind == "ha":
                        bump(self.hass, "mqtt_publish_failed_kind:ha")
                    elif kind == "value":
                        bump(self.hass, "mqtt_publish_failed_kind:value")
                    else:
                        bump(self.hass, "mqtt_publish_failed_kind:other")
            # The opt-in report's MQTT pieces: a round that reached the broker, and the first one after MQTT was down.
            if sent:
                bump(self.hass, "mqtt_publish_ok")
                if getattr(self, "_mqtt_down", False):
                    self._mqtt_down = False
                    bump(self.hass, "mqtt_publish_recovered")
        except ImportError:
            _LOGGER.debug("MQTT component not available — skipping MQTT publish")
        except Exception:
            _QUIET_COUNTS["presence:mqtt_publish"] += 1
            _LOGGER.debug("MQTT publish error", exc_info=True)

    # ── smoothing helpers ─────────────────────────────────────────────────────

    def _refresh_coverage_floor(self, model: Any, source_to_floor: dict[str, str],
                                source_to_area: dict[str, str] | None = None) -> None:
        """Learn the coverage floor for this poll, cheaply.

        Inactive when nothing on the site is outdoors (no outdoor scanner and
        no outdoor room): a site with no notion of outside cannot attribute to
        it. Otherwise measured (indoor_coverage_floor) when the calibration has
        enough indoor points, else modelled from scanner geometry. Worked out
        again only when an input moved (_coverage_seen: the store's count of
        its points' changes, the receivers' places, path-loss settings, the
        rooms), so a poll where nothing changed reads no point; _coverage_stamp
        is what it was last worked out from.
        """
        has_outdoors = any(is_outdoor_floor(f) for f in (source_to_floor or {}).values())
        rooms_m = model.room_geometry_m() if model else {}
        if not has_outdoors:
            has_outdoors = any(is_outdoor_floor((g or {}).get("floor_id")) for g in rooms_m.values())
        # positioning_outdoor_rooms: a deck or patio of the house is outdoors too, and the floor is learnt from the
        # rooms indoors only (_indoor_only). It wakes the rule only through a receiver standing in one, which can hear
        # a device out there (outdoor_attribution's own test): a deck no receiver is on says nothing of outside.
        outdoor = self._outdoor_rooms
        if outdoor:
            has_outdoors = has_outdoors or any(a in outdoor for a in (source_to_area or {}).values())
            rooms_m = {r: g for r, g in rooms_m.items() if r not in outdoor}
        if not has_outdoors:
            self._coverage_floor, self._coverage_floor_src, self._coverage_stamp = None, "inactive:no_outdoors", None
            self._coverage_seen = None
            return
        _calib = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        from .calibration_store import distance_points, receiver_at  # noqa: PLC0415
        _ats = {s: a for s, p in ((model.scanner_positions_m() or {}) if model else {}).items() if (a := receiver_at(p)) is not None}
        raw = _calib.data.get("points") if _calib else None           # the stored list itself: its id is the store's
        _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        _d = (_st.data if _st else {}) or {}
        ref = float(_d.get("ref_power", DEFAULT_REF_POWER))
        n_exp = float(_d.get("path_loss_exp", DEFAULT_PATH_LOSS_EXP))
        # The points by the store's own count of their changes (CalibrationStore._rf_changes, as match_points keeps
        # itself), never by reading them: a poll where nothing changed touches no point, however many there are. The
        # receivers by their places: one moved onto or off a point's spot changes what is contact there.
        seen = (getattr(_calib, "_rf_changes", 0), id(raw), len(raw or ()), tuple(sorted(self._scanner_positions.items())),
                tuple(sorted(_ats.items())), ref, n_exp, len(rooms_m), tuple(sorted(outdoor or ())))
        if seen == self._coverage_seen:
            return
        self._coverage_seen = seen
        stamp = (len(raw or ()), tuple(sorted(self._scanner_positions)), ref, n_exp, len(rooms_m))
        self._coverage_stamp = stamp + (tuple(sorted(outdoor)),) if outdoor else stamp
        # Readings taken right at a receiver are contact, not how well the house hears a device (distance_points).
        points = distance_points(list(raw or ()), _ats)
        if outdoor:
            points = self._indoor_only(points, model, outdoor, self._innermost)
        floor = indoor_coverage_floor(points)
        if floor is not None:
            self._coverage_floor, self._coverage_floor_src = floor, f"measured:{len(points)}pts"
            return
        floor = modelled_coverage_floor(rooms_m, self._scanner_positions, ref, n_exp, self._floor_stack_idx)
        self._coverage_floor = floor
        self._coverage_floor_src = "modelled" if floor is not None else "inactive:no_data"

    @staticmethod
    def _indoor_only(points: list[dict], model: Any, outdoor: frozenset[str], innermost: bool = False) -> list[dict]:
        """The calibration points not in one of the house's outdoor rooms (positioning_outdoor_rooms): a point's room
        is its label, else the room drawn where it was taken (innermost: positioning_innermost_room's)."""
        from .model_store import room_from_geometry  # noqa: PLC0415
        geo = model.room_geometry_m() if model else {}
        out = []
        for p in points:
            room = p.get("room") if isinstance(p, dict) else None
            if not room and isinstance(p, dict) and isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float)):
                room = room_from_geometry(geo, float(p["x_m"]), float(p["y_m"]), str(p.get("floor_id") or ""), innermost)
            if room not in outdoor:
                out.append(p)
        return out

    @staticmethod
    def _object_floor(room: str | None, solver_floor: str | None,
                      floor_of_room: dict[str, str]) -> str:
        """The floor an object is on: the floor of the room it is in.

        The room is the vote's answer — the most defended output of this
        pipeline — and the solvers' per-poll floor was a second, undefended
        one: as evidence thinned, spatial (sticky) and k-NN (raw) took turns
        supplying it, and the FLOOR flipped upper↔main every few polls on a
        beacon whose ROOM never left the closet. Measured: 26 floor-change
        events in a 55-frame capture, all but three on objects whose room did
        not change. The solver's floor stands only for an object whose room
        the fabric cannot place.
        """
        return floor_of_room.get(room or "", "") or (solver_floor or "")

    def _select_floor(
        self,
        key: str,
        src_list: list[tuple[str, float, float, float, str]],
        sticky: str,
        scores: dict[str, float] | None = None,
    ) -> str:
        """Which floor is this device on? scores: every floor's, where the house weighs more than the loudest two
        (_judged_floor); the guards are the same.

        Scored from AGGREGATE evidence — the mean of a floor's top-2 RSSI, with
        a lone scanner taking a small handicap. A single-strongest rule let one
        cross-floor bleed (a scanner directly above, loud through the slab) flip
        the whole centroid, after which the slab penalty punished the true
        floor's scanners.

        The part that was missing is a sense of HOW MUCH evidence there was.
        The score was recomputed from scratch every poll and compared on equal
        terms whether fifteen scanners had reported or two, with a flat +4 dB
        nudge for the current floor as the only damping. Measured on a real
        house: in a poll where the scanner count fell from ~15 to 4, three of
        ten tracked objects changed floor at once, and four more changed back
        on the next poll. Every device shares these inputs, so they move as a
        group — which is what "the beacons jump together" looks like from the
        outside, and it is not a per-device problem at all.

        So a floor change now has to clear the same kind of bar the other two
        stages already impose — `_SILENCE_GRACE` before RSSI decays, the vote
        window before a room is confirmed. Two conditions, both about evidence
        rather than about the answer:

          EVIDENCE  a floor change needs this device to have heard a fair share
                    of what it USUALLY hears. Relative, not absolute: an
                    absolute floor cannot work here, because floor selection is
                    only reached once at least three positioned scanners have
                    reported, so any constant at or below three is unreachable.
                    What separates a gap from a move is that the device heard
                    far less than its own norm.
          MARGIN    the challenger must beat the incumbent by `_FLOOR_SWITCH_DB`
                    beyond the stickiness bonus, so a floor changes on a real
                    difference rather than on noise.

        With no sticky floor (a device we have never placed) the best score
        wins outright — there is nothing to hold on to, and refusing to answer
        would be worse than answering.
        """
        # What this device usually hears. Rises to a new high immediately,
        # forgets slowly — see _FLOOR_EVIDENCE_DECAY. Updated every poll,
        # including the thin ones, so a real reduction is eventually adopted.
        heard = len(src_list)
        baseline = max(self._floor_evidence.get(key, 0.0) * _FLOOR_EVIDENCE_DECAY,
                       float(heard))
        self._floor_evidence[key] = baseline

        if scores is None:
            scores = loudest_two((_sf, _rssi) for _src, _sx, _sy, _rssi, _sf in src_list)
        if not scores:
            return sticky

        if sticky not in scores:
            # Nothing to hold: either a first placement, or the sticky floor has
            # gone completely silent and holding it would strand the device.
            return max(scores, key=lambda f: scores[f])

        challenger = max(scores, key=lambda f: scores[f])
        if challenger == sticky:
            return sticky

        # Far less heard than this device normally hears: a gap, not a move.
        if heard < baseline * _FLOOR_EVIDENCE_FRACTION:
            self._spatial_debug[key] = (
                f"floor_held:evidence {heard}<{baseline * _FLOOR_EVIDENCE_FRACTION:.1f}"
                f" (usual {baseline:.1f})")
            return sticky

        if scores[challenger] - scores[sticky] < _FLOOR_STICKY_DB + _FLOOR_SWITCH_DB:
            self._spatial_debug[key] = (
                f"floor_held:margin {scores[challenger] - scores[sticky]:.1f}dB"
                f"<{_FLOOR_STICKY_DB + _FLOOR_SWITCH_DB:.1f}")
            return sticky
        return challenger

    def _smooth_room(
        self,
        key: str,
        addr: str,
        addr_src_rssi: dict[str, dict[str, float]],
        source_to_area: dict[str, str],
        vote_window: int = _VOTE_WINDOW,
        vote_threshold: int = _VOTE_THRESHOLD,
        source_to_floor: dict[str, str] | None = None,
        fabric_rooms: set[str] | None = None,
        now: float | None = None,
    ) -> str | None:
        """Run one poll cycle of the full smoothing pipeline for a single BLE device.

        Pipeline stages executed in order:
          1. Kalman filter — smooth raw RSSI per (device, scanner) pair
          2. Gaussian room scoring — convert smoothed RSSI to distance-weighted
             room scores, with hysteresis to prevent boundary flickering
          3. Floor stickiness — require extra margin for cross-floor transitions
          4. Adaptive blend — mix in learned fingerprint similarity (if enabled)
          5. k-NN override — use calibration fingerprints when confident enough
          6. Majority vote — temporal window for final room confirmation

        Args:
            key: Object key (used for vote state and confidence tracking)
            addr: Kalman state key (canonical address or UUID for iBeacons)
            addr_src_rssi: Full {addr: {source: rssi}} map for this poll cycle
            source_to_area: {scanner_source: HA_area_name}
            vote_window / vote_threshold: Dynamic sizing from room_change_delay_s
            source_to_floor: {scanner_source: floor_id} for cross-floor logic
            fabric_rooms: Room names from fabric geometry (tie-breaking)
            now: the poll's time (monotonic seconds); a replay passes the
                recorded time, so a dwell is measured in the recording's
                seconds, not in how fast the replay runs. Default: now.
            (Map-centric parameters removed — fabric is the sole authority)

        Returns the confirmed (stable) room name, or None if not yet established.
        Side-effects: updates self._room_confidence, _rssi_margin_confidence,
        _knn_position, _confirmed_room, and _room_votes for this key.
        """
        # Normalize optional maps once — spot guards existed at most (not
        # all) access sites; a None source_to_floor crashed the
        # _scanners_per_floor loop below.
        source_to_floor = source_to_floor or {}
        _t_now = time.monotonic() if now is None else float(now)
        self._floor_heard.pop(key, None)        # this poll's only
        # Phase 1/2: resolve ModelStore for fabric adjacency + metre thresholds
        _model = self.hass.data.get(DOMAIN, {}).get(DATA_MODEL)

        # Build room→floor lookup for outdoor/floor logic
        _room_to_floor: dict[str, str] = {}
        if source_to_floor:
            for _src2, _area2 in source_to_area.items():
                _fl2 = source_to_floor.get(_src2)
                if _fl2 and _area2 not in _room_to_floor:
                    _room_to_floor[_area2] = _fl2

        # Count scanners per floor (for isolated scanner detection)
        _scanners_per_floor: dict[str, int] = {}
        for _src2 in source_to_area:
            _fl2 = source_to_floor.get(_src2, "")
            if _fl2:
                _scanners_per_floor[_fl2] = _scanners_per_floor.get(_fl2, 0) + 1

        live_srcs = addr_src_rssi.get(addr, {})

        # ── Stage 1: Kalman-filtered RSSI per source ─────────────────────────
        if addr not in self._ema_rssi:
            self._ema_rssi[addr] = {}
        if addr not in self._kalman_p:
            self._kalman_p[addr] = {}
        ema = self._ema_rssi[addr]
        kp  = self._kalman_p[addr]

        # Read Q/R from settings (allows runtime tuning without restart)
        try:
            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _d = (_st.data if _st else {}) or {}
            _Q = float(_d.get("kalman_q", _KALMAN_Q))
            _R = float(_d.get("kalman_r", _KALMAN_R))
        except Exception:
            _QUIET_COUNTS["presence:smooth_kalman_settings"] += 1
            _Q = _KALMAN_Q
            _R = _KALMAN_R
        # Process noise accumulates per unit TIME — scale Q with the poll
        # interval (tuned at the historical 10 s poll) so filter lag stays
        # constant when the user changes presence_poll_interval_s.
        _poll_s = max(1.0, self.update_interval.total_seconds())
        _Q = _Q * (_poll_s / 10.0)

        # positioning_stay_put: has the signal changed, or is it ordinary noise? None when off.
        # Of the house's own devices only: nobody looks at a passer-by's room.
        _still = (self._still_step(key, live_srcs, _R)
                  if self._choice_on("positioning_stay_put") and self.is_identified_object(key) else None)
        _kept_floor = ""        # the floor a settled device's room is kept on, where this poll judged one

        if addr not in self._silence_miss:
            self._silence_miss[addr] = {}
        _miss = self._silence_miss[addr]

        def _p_now(src: str) -> float:
            # The held value is as old as the polls the scanner had nothing
            # new: its uncertainty grew by Q for each, so the first reading
            # after a quiet spell counts for more.
            return kp.get(src, _R) + _Q * _miss.get(src, 0)

        def _jump(src: str, rssi: float) -> float:
            # How far a reading is from the estimate, in standard deviations
            # of the estimate plus the measurement noise.
            _rs = _R * 0.25 if src.startswith("espresense_") else _R
            return (rssi - ema[src]) / math.sqrt(_p_now(src) + _rs)

        # Far stronger than the noise allows at some scanner: the device came
        # closer to it, so it moved. BLE noise is lopsided — a multipath fade
        # takes 10 dB off a reading, nothing adds 10 dB — so a reading that far
        # ABOVE the estimate is movement and is followed at once, and so is a
        # drop that size elsewhere in the same poll (the scanner it walked away
        # from). A drop alone may be a fade and keeps the ordinary gain.
        _moved = any(src in ema and _jump(src, rssi) > _RISE_SIGMAS for src, rssi in live_srcs.items())
        _was = (dict(ema), dict(_miss)) if self._held_on else None     # positioning_held_readings (_held_longer)
        _first_heard = {src for src in live_srcs if src not in ema}

        # Kalman update for sources that reported this poll.
        # K (Kalman gain) adapts automatically: high P (uncertainty) → K≈1
        # (trust new measurement); low P → K≈0 (trust existing estimate).
        for src, rssi in live_srcs.items():
            # ESPresense readings are already filtered at the node — trust
            # them more (lower measurement noise) instead of double-smoothing
            # with the same R as raw proxy advertisements.
            _r_src = _R * 0.25 if src.startswith("espresense_") else _R
            if src in ema:
                p = _p_now(src)
                K = p / (p + _r_src)                    # Kalman gain
                _nu = rssi - ema[src]
                _z = _jump(src, rssi)
                if _moved and abs(_z) > _RISE_SIGMAS:
                    K = max(K, _RISE_GAIN)
                elif _z < -_FADE_SIGMAS:
                    # A drop with no move behind it: most likely a fade. It
                    # counts, but only as far as a drop the noise allows.
                    _nu = -_FADE_SIGMAS * math.sqrt(p + _r_src)
                ema[src] = ema[src] + K * _nu           # state update
                kp[src] = (1.0 - K) * p + _Q            # covariance update
            else:
                ema[src] = rssi   # first observation — seed directly
                kp[src] = _r_src  # initialize at max uncertainty

        # Decay sources that did NOT report.  BLE advertisements are probabilistic
        # — a scanner can miss 1-2 polls even when the device is stationary nearby.
        # To prevent phantom room switches from normal BLE jitter, we only start
        # decaying after a source has been silent for _SILENCE_GRACE consecutive
        # polls.  This means a single missed advertisement doesn't affect scoring.
        #
        # Total silence (no scanners reporting) uses a gentler -95 dBm target;
        # partial silence (some scanners active = possible movement) uses -100 dBm.
        # ~20 s of silence before decay starts, expressed in polls at the
        # current interval (2 at the historical 10 s poll, 4 at 5 s)
        _SILENCE_GRACE = max(1, round(20.0 / _poll_s))
        # ...or longer for a scanner that goes longer between adverts from
        # this device. A proxy left at ESPHome's default scan window catches
        # about one advert in ten, so 20-60 s without one is normal while the
        # device sits beside it; counting that as silence decayed the room's
        # own scanner and moved a still device next door. Silence is now
        # judged against the longest gaps this scanner has had lately
        # (_SILENCE_GAPS times them, up to _SILENCE_CAP_S). A device that
        # really leaves shows up elsewhere: that ends the grace at once (the
        # move rule below), so a long grace does not hold a departure.
        _gaps = self._advert_gap.setdefault(addr, {})
        _grace_cap = max(_SILENCE_GRACE, round(_SILENCE_CAP_S / _poll_s))

        def _grace0(src: str) -> int:
            _g = _gaps.get(src, 0.0)
            if _g <= 1.0:                      # heard every poll: the plain grace
                return _SILENCE_GRACE
            return max(_SILENCE_GRACE, min(_grace_cap, math.ceil(_SILENCE_GAPS * _g)))

        def _grace(src: str) -> int:           # ...or longer for a receiver gone quiet (_held_longer): one bound
            return min(max(_grace0(src), _held_cap), _grace0(src) + _more[src]) if src in _more else _grace0(src)

        _held_cap = max(1, round(_HELD_MAX_S / _poll_s))
        _more, _ended = self._held_longer(key, addr, ema, live_srcs, _was)
        _all_silent = len(live_srcs) == 0 and len(ema) > 0
        _decay_target = -95.0 if _all_silent else _EMA_SILENCE_DBM

        # Reset miss counter for sources that reported this poll, after
        # noting how many polls this advert came after: a slowly fading
        # record of the longest gap.
        for src in live_srcs:
            _gap = _miss.pop(src, 0) + 1
            if src not in _first_heard:        # a first reading follows no gap
                _gaps[src] = max(float(_gap), _gaps.get(src, 0.0) * _SILENCE_GAP_FADE)

        for src in list(ema):
            if src not in live_srcs:
                _miss[src] = _miss.get(src, 0) + 1
                # The grace holds a scanner's last reading on the assumption
                # that the device is where it was. It has just moved (above):
                # a held reading now says where it WAS, so the grace is over
                # for every scanner with nothing new. (positioning_held_readings:
                # the one it was loudest at, once it is clearly heard elsewhere.)
                if _moved or src in _ended:
                    _miss[src] = max(_miss[src], _grace(src))
                if _miss[src] < _grace(src):
                    continue  # grace period — hold RSSI steady, don't decay
                # Hard cap: the all-silent decay target (-95) sits ABOVE the
                # -98 prune threshold, so entries asymptotically approach -95
                # and were never pruned.  ~5 min of silence is decisive.
                if _miss[src] >= max(6, round(300.0 / _poll_s)):
                    del ema[src]
                    kp.pop(src, None)
                    _miss.pop(src, None)
                    _gaps.pop(src, None)
                    continue
                p = kp.get(src, _R)
                K = p / (p + _R)
                ema[src] = ema[src] + K * (_decay_target - ema[src])
                kp[src] = (1.0 - K) * p + _Q
                if ema[src] < _EMA_PRUNE_DBM:
                    del ema[src]
                    kp.pop(src, None)
                    _miss.pop(src, None)
                    _gaps.pop(src, None)
        if _was is not None:        # positioning_held_readings: its counts, and what the map's next reading may take
            self._held_after(key, addr, _was, ema, _miss, _grace, _grace0, live_srcs, _moved or bool(_ended),
                             source_to_area, source_to_floor)

        # Live subset: only sources that reported THIS poll.  Synthetic
        # hold/decay values stay in `ema` for room-score hysteresis and
        # display, but must not feed fingerprint (k-NN/RF) or adaptive
        # queries as if they were real measurements.
        _live_ema = {s: v for s, v in ema.items() if _miss.get(s, 0) == 0}

        # ── Stage 1.5 prep: read path-loss model parameters ────────────────
        # ref_power: RSSI at 1 meter (typically -59 to -65 dBm)
        # path_loss_exp: environment factor (2.0 = free space, 3-4 = indoors)
        try:
            _st_pl = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _d_pl  = (_st_pl.data if _st_pl else {}) or {}
            _ref   = float(_d_pl.get("ref_power",    DEFAULT_REF_POWER))
            _n_exp = float(_d_pl.get("path_loss_exp", DEFAULT_PATH_LOSS_EXP))
            _floor_on = bool(_d_pl.get("adaptive_floor_detection", False))
            _dev_h = max(0.0, min(3.0, float(_d_pl.get("assumed_device_height_m", 1.0))))
        except Exception:
            _QUIET_COUNTS["presence:smooth_path_loss_settings"] += 1
            _ref   = DEFAULT_REF_POWER
            _n_exp = DEFAULT_PATH_LOSS_EXP
            _floor_on = False
            _dev_h = 1.0

        # ── Room scoring ──────────────────────────────────────────────────
        # Two scoring paths:
        #   A) Spatial: when scanner positions + room geometry are available,
        #      estimate the device's (x, y) via inverse-distance-weighted
        #      centroid of scanner positions, then check which room polygon
        #      contains that point.  This is true indoor positioning — it
        #      works even for rooms without a dedicated scanner.
        #   B) Fallback: strongest effective RSSI per room (original method).
        # Both paths feed into the same hysteresis + vote pipeline below.
        candidate: str | None = None
        rssi_margin_confidence: float = 0.0
        room_scores: dict[str, float] = {}
        _spatial_xy: tuple[float, float, str] | None = None  # (x_m, y_m, floor_id)
        _spatial_candidate: str | None = None  # room from geometry check
        _tight_from: list[float] | None = None  # the guess a robot room correction moved (robot_tighten.py)
        _cur_confirmed = self._confirmed_room.get(key)

        # ── Outside, by the site's coverage envelope ─────────────────────────
        # Strongest FRESH reading against the floor the site learned about
        # itself. Below it, no scanner hears this device well enough for it to
        # be inside the covered building; if an outdoor scanner hears it, that
        # scanner's area is the answer and the indoor solve is not run — an x/y
        # for an outdoor device from indoor scanners is a centroid inside the
        # house, which is exactly how a parked vehicle came to live in a
        # closet. Without outdoor evidence the rule changes nothing.
        _live_fresh = {s_: v_ for s_, v_ in ema.items() if _miss.get(s_, 0) < _grace(s_)}
        _best_live = max(_live_fresh.values()) if _live_fresh else None
        # Decide from the trailing window, not this poll. A scanner dropping out
        # of the silence grace takes the instantaneous max down with it, and the
        # rule cannot tell that from the device leaving — see coverage_evidence.
        # The window is a duration; how many polls that is depends on this
        # install's poll rate, which the user can set.
        _cov_window = coverage_window_polls(self.update_interval.total_seconds() if self.update_interval else None)
        _cov_hist, _best_recent = coverage_evidence(self._coverage_hist.get(key), _best_live, window=_cov_window)
        self._coverage_hist[key] = _cov_hist
        _outside = outside_by_coverage(_best_recent, self._coverage_floor, self._outside_by_cov.get(key, False))
        self._outside_by_cov[key] = _outside
        _outside_area: str | None = None
        if _outside:
            _outside_area = outdoor_attribution(_live_fresh, source_to_area, source_to_floor or {}, self._outdoor_rooms)
            if _outside_area and _outside_area in self._outdoor_rooms:
                self._rules_did.add("outdoor_attributed")
            # The verdict is made from `_best_recent`, so that is what this line
            # reports. `_best_live` is a SEPARATE fact — what was heard THIS
            # poll — and it is None whenever nothing was heard inside the
            # silence grace. Since the rule stopped being decided by one poll,
            # "outside and silent right now" is a normal state, not an
            # impossible one, and the string has to be able to say it.
            _live_txt = "silent" if _best_live is None else f"{_best_live:.0f}"
            self._spatial_debug[key] = (
                f"outside_by_coverage:best={_live_txt},recent={_best_recent:.0f},"
                f"floor={self._coverage_floor:.0f},"
                f"area={_outside_area or 'none'}"
            )
        if ema:
            # RSSI margin confidence (for entity attributes)
            sorted_vals = sorted(ema.values(), reverse=True)
            if len(sorted_vals) >= 2:
                # 15.0 dBm is the best-vs-second-best scanner gap treated as
                # fully (1.0) confident; confidence tapers linearly to 0.0 as
                # the gap closes. No empirical derivation for this figure is
                # recorded in history or elsewhere in this file.
                rssi_margin_confidence = round(
                    min(1.0, max(0.0, (sorted_vals[0] - sorted_vals[1]) / 15.0)), 2
                )
            else:
                rssi_margin_confidence = 1.0

            # ── Path A: spatial positioning via weighted centroid ─────────
            # Requires ≥3 scanners with known positions and live RSSI.
            # Converts RSSI → distance via path-loss model, then computes
            # inverse-distance² weighted centroid of scanner positions.
            if not (self._use_metres and self._scanner_positions and _model) and not _outside:
                self._spatial_debug[key] = f"disabled:metres={self._use_metres},pos={len(self._scanner_positions)},model={bool(_model)}"
            # Below the coverage floor the indoor solve does not run at all:
            # an x/y from readings weaker than any indoor calibration ever
            # produced is a centroid inside the house, whatever the device is
            # doing outside it. Path B (strongest scanner) still names the
            # nearest room, and obj.outside says what that room is worth.
            if self._use_metres and self._scanner_positions and _model and not _outside:
                # Collect scanners with known positions.  A source is excluded
                # once it is DECAYING — not merely because it missed a poll.
                #
                # The principle behind the old rule was right: a decayed value
                # is synthetic and must not steer the estimate.  It was applied
                # one stage too early.  Within the grace window the Kalman
                # stage above holds the last REAL measurement unchanged (see
                # `if _miss[src] < _SILENCE_GRACE: continue` — it holds, it
                # does not fabricate); only past the window does it start
                # pulling the value toward the silence target.  Dropping an
                # anchor on its first missed poll therefore discarded a genuine
                # measurement that the stage before had deliberately preserved,
                # and the two stages contradicted each other inside one
                # function.
                #
                # The cost was not subtle.  BLE advertisements are
                # probabilistic, so scanners miss polls constantly and every
                # device loses the SAME scanner on the SAME poll — the anchor
                # set changes for all of them at once and they move as a group,
                # in whichever part of the house that scanner anchors.
                # Measured with the capture harness: a poll where the heard
                # count fell from ~15 to 4 moved three of ten tracked objects,
                # and four more moved back on the recovery poll.
                _src_list: list[tuple[str, float, float, float, str]] = []
                for _src, _rssi in ema.items():
                    if _miss.get(_src, 0) >= _grace(_src):
                        continue
                    _sp = self._scanner_positions.get(_src)
                    if not _sp:
                        continue
                    _src_list.append((_src, _sp[0], _sp[1], _rssi, _sp[2]))

                if len(_src_list) < 3:
                    self._spatial_debug[key] = f"need_3_pos_scanners:got_{len(_src_list)}_of_{len(ema)}_ema"
                if len(_src_list) >= 3:
                    if self._floor_unsure_on():
                        self._floor_heard[key] = loudest_two((_sf, _rssi) for _src, _sx, _sy, _rssi, _sf in _src_list)
                    _fl_sticky = self._device_floor.get(key) or _room_to_floor.get(_cur_confirmed or "", "")
                    # The room's floor decided on its own (positioning_room_floor, off by default): the solve then
                    # holds its OWN last floor, not the room's, so it picks its receivers as it always did.
                    _rf_on = self._room_floor_setting() and _still is None
                    if _rf_on:
                        _fl_sticky = self._solve_floor.get(key) or _fl_sticky
                    # The house's own weighing is worked out for its own devices only: a street's passers-by cost too much.
                    _weigh = self._floor_house is not None and self.is_identified_object(key)
                    if _still is None and not _weigh:
                        _best_floor = self._select_floor(key, _src_list, _fl_sticky)
                    else:
                        _best_floor = self._judged_floor(key, _src_list, _fl_sticky, _still, _weigh)
                        _kept_floor = _still["floor"] if _still is not None else ""

                    # Cross-floor scanners take a slab penalty per SLAB CROSSED
                    # (issue #54), and — the part that matters for accuracy —
                    # they only join the x/y solve when the chosen floor cannot
                    # solve on its own.
                    #
                    # A scanner one storey away hears the device THROUGH the
                    # slab. Its RSSI says something about which floor the
                    # device is on and almost nothing about where on that floor
                    # it is: the path went mostly vertical, and the slab
                    # penalty is a single average number standing in for
                    # concrete, joists, ducting and whatever furniture is
                    # stacked over the ceiling. Feeding those readings into a
                    # horizontal centroid as if they were on-floor ranges is
                    # what let two garage scanners at -74 drag a device that
                    # its own closet scanner heard at -63 down a storey and
                    # into a point outside every room. Position wandered while
                    # the room vote — which never used them that way — stayed
                    # put. So the on-floor set solves position whenever it can;
                    # cross-floor readings are the fallback for a floor too
                    # thinly covered to solve alone, not a routine input.
                    _SLAB_PENALTY_DB = 10.0  # dBm penalty per slab crossed
                    _dev_floor_idx = self._floor_stack_idx.get(_best_floor)

                    def _slabs_crossed(_sf: str) -> int:
                        if _sf == _best_floor:
                            return 0
                        _si = self._floor_stack_idx.get(_sf)
                        if _si is None or _dev_floor_idx is None:
                            return 1  # unknown stacking — legacy flat penalty
                        return abs(_si - _dev_floor_idx)

                    # Assumed device height: carry height above the estimated
                    # floor's walking surface (pocketed phone ~1.0 m).
                    _dev_abs_z = self._floor_bases.get(_best_floor, 0.0) + _dev_h
                    # House shape (house_shape.py), where this house's test chose it: the floors charged where they
                    # are and the room's raise, at the device's last place on this floor; its own height class.
                    _shape = self._shape
                    _abs_z_of = self._scanner_abs_z
                    _ref_xy: tuple[float, float] | None = None
                    if _shape is not None and (_shape.slabs is not None or _shape.heights is not None):
                        _prev_sp = self._spatial_position.get(key)
                        if _prev_sp and _prev_sp.get("floor_id") == _best_floor and _prev_sp.get("x_m") is not None:
                            _ref_xy = (float(_prev_sp["x_m"]), float(_prev_sp["y_m"]))
                        if _shape.heights is not None:
                            _abs_z_of = self._shape_abs_z
                            _dev_abs_z = _shape.heights.device_z(
                                self._floor_bases.get(_best_floor, 0.0), _best_floor,
                                _ref_xy[0] if _ref_xy else None, _ref_xy[1] if _ref_xy else None, key, None,
                                _house_shape.addresses(self._known_objs.get(key)))
                    # ESPresense nodes publish a node-calibrated distance —
                    # use it directly instead of the global path-loss model.
                    # Slab penalty translates to distance space as a
                    # multiplier (d ∝ 10^(-rssi/(10n))).
                    _es_direct_raw = self._espresense_dist.get(addr) or {}
                    _cf_mult = 10.0 ** (_SLAB_PENALTY_DB / (10.0 * _n_exp))
                    _es_direct: dict[str, float] = {}
                    _all_scanners: list[tuple[str, float, float, float, float]] = []
                    _on_floor: list[tuple[str, float, float, float, float]] = []
                    for _src, _sx, _sy, _rssi, _sf in _src_list:
                        _n_slabs = _slabs_crossed(_sf)
                        if _n_slabs and _shape is not None and _shape.slabs is not None:
                            _loss = _shape.slabs.loss(_sf, (_sx, _sy, _abs_z_of.get(_src)), _best_floor,
                                                      (_ref_xy[0] if _ref_xy else None, _ref_xy[1] if _ref_xy else None, _dev_abs_z))
                            if _src in _es_direct_raw:
                                _es_direct[_src] = _es_direct_raw[_src] * (10.0 ** (_loss / (10.0 * _n_exp)))
                        else:
                            _loss = _SLAB_PENALTY_DB * _n_slabs
                            if _src in _es_direct_raw:
                                _es_direct[_src] = _es_direct_raw[_src] * (_cf_mult ** _n_slabs)
                        _adj_rssi = _rssi - _loss
                        # Vertical offset scanner ↔ device, for slant→horizontal
                        # correction (falls back to the legacy 2.4 m default z).
                        _dz = _abs_z_of.get(_src, 2.4) - _dev_abs_z
                        _entry = (_src, _sx, _sy, _adj_rssi, _dz)
                        _all_scanners.append(_entry)
                        if _n_slabs == 0:
                            _on_floor.append(_entry)

                    # On-floor scanners solve position when there are enough of
                    # them; the cross-floor set is only admitted when there are
                    # not. Three is the solve's own minimum (below it there is
                    # no plane to fit), so the fallback engages exactly when
                    # the on-floor evidence could not have produced a position
                    # by itself.
                    if len(_on_floor) >= 3:
                        _all_scanners = _on_floor

                    if len(_all_scanners) >= 2:
                        # Per-tag reference power: iBeacon measured power is a
                        # genuine RSSI@1m; BLE AD 0x0A radiated power (0..+12
                        # dBm) is NOT — only accept plausible dBm@1m values.
                        _tag_ref = None
                        _tp = self._addr_tx_power.get(addr)
                        if _tp is not None and -90 <= _tp <= -30:
                            _tag_ref = float(_tp)

                        # ── Two-pass IDW centroid with RF barrier correction ──
                        def _scanner_dists(scanners, ref_pt=None):
                            """Per-scanner HORIZONTAL distance estimates (metres).

                            RSSI (and node-calibrated distance) measures the
                            SLANT range; the centroid/WLS solve in the
                            horizontal plane, so the vertical offset is
                            deducted: d_h = sqrt(d² − dz²).  A ceiling scanner
                            directly overhead reads d≈2.4 m but d_h≈0 — the
                            2D code pushed the estimate 2.4 m sideways.
                            """
                            _out: list[tuple[float, float, float]] = []
                            for _s_src, _sx, _sy, _rssi, _dz in scanners:
                                _att = 0.0
                                if ref_pt and self._rf_barriers:
                                    _att = _barrier_attenuation(
                                        _sx, _sy, _best_floor,
                                        ref_pt[0], ref_pt[1], _best_floor,
                                        self._rf_barriers,
                                    )
                                # Reference power / exponent: per-receiver fit
                                # from calibration data when available, else
                                # the tag's own measured power, else global.
                                _fit = self._pl_fits.get(_s_src)
                                if _fit:
                                    _ref_s = float(_fit.get("rssi_1m", _ref))
                                    _n_s = float(_fit.get("n", _n_exp))
                                else:
                                    _ref_s = _tag_ref if _tag_ref is not None else _ref
                                    _n_s = _n_exp
                                _dd = _es_direct.get(_s_src)
                                if _dd is not None:
                                    # Node distance includes wall attenuation →
                                    # overestimated; correct in distance space.
                                    _d = _dd * (10.0 ** (-_att / (10.0 * _n_s)))
                                else:
                                    # A wall makes measured RSSI weaker than free
                                    # space; recover the geometric distance by
                                    # ADDING the attenuation back (the old -=
                                    # doubled the through-wall error instead).
                                    _d = 10.0 ** ((_ref_s - (_rssi + _att)) / (10.0 * _n_s))
                                _d_slant = _d
                                _d = _slant_to_horizontal(_d, _dz)
                                _out.append((
                                    _sx, _sy,
                                    max(0.3, min(_d, self._max_range_m)),
                                    _range_weight(_d, _d_slant),
                                ))
                            return _out

                        def _idw_centroid(scanners, ref_pt=None):
                            _wx = 0.0; _wy = 0.0; _wt = 0.0
                            for _sx, _sy, _d, _w in _scanner_dists(scanners, ref_pt):
                                _wx += _sx * _w
                                _wy += _sy * _w
                                _wt += _w
                            return (_wx / _wt, _wy / _wt) if _wt > 0 else None

                        _p1 = _idw_centroid(_all_scanners)
                        if _p1:
                            _p2 = _idw_centroid(_all_scanners, ref_pt=_p1) if self._rf_barriers else _p1
                            _est_x, _est_y = _p2 or _p1
                            # ── WLS multilateration refinement ────────────
                            # The IDW centroid cannot leave the receivers'
                            # convex hull and snaps toward the strongest one.
                            # Gauss-Newton over the same distances, seeded by
                            # the centroid, can place the tag between or
                            # outside receivers (3+ ranges constrain a point).
                            if len(_all_scanners) >= 3:
                                _meas = _scanner_dists(
                                    _all_scanners,
                                    ref_pt=(_est_x, _est_y) if self._rf_barriers else None,
                                )
                                _rx, _ry = _wls_refine(_est_x, _est_y, _meas)
                                # A least-squares solve returns a point whether
                                # or not the geometry determines one. That is
                                # the flaw, and it is in the ESTIMATOR, not in
                                # where the point landed: when every receiver
                                # lies in roughly one direction the residual is
                                # flat along it, the minimiser slides out, and
                                # there is no evidence out there to pull it
                                # back. A beacon cannot be triangulated into a
                                # region no receiver can see past.
                                #
                                # It was "fixed" with a bounding box, which is
                                # neither the building nor the evidence. The
                                # estimator now reports its own uncertainty —
                                # the covariance of the fit — and an estimate
                                # that is not determined is not a position.
                                # The seed, a convex combination of receiver
                                # positions, is what the evidence supports.
                                _sigma = _position_sigma_m(_rx, _ry, _meas)
                                _sigma_note = ""
                                if _sigma <= _POSITION_MAX_SIGMA_M:
                                    _est_x, _est_y = _rx, _ry
                                else:
                                    # The ranges do not determine a point
                                    # there. The seed is "somewhere among
                                    # these radios", which is all the
                                    # evidence actually says.
                                    # Recorded on the line the poll actually
                                    # publishes. Written here on its own it was
                                    # overwritten by the "computed:" assignment
                                    # a few statements below, so the gate could
                                    # fire on every poll and never be seen.
                                    _sigma_note = (
                                        f"|wls_undetermined:sigma={_sigma:.1f}m"
                                        f"@({_rx:.1f},{_ry:.1f})"
                                    )
                            # Smooth BEFORE the room decision — the raw
                            # per-poll estimate jitters across polygon
                            # boundaries; the room lookup must see the same
                            # stabilized position the user sees on the map.
                            # With the room's floor on its own the published floor can differ from the
                            # solve's: the filter starts afresh when the SOLVE's floor changes.
                            if _rf_on:
                                _prev_sp_fl = self._solve_floor.get(key)
                                self._solve_floor[key] = _best_floor
                            else:
                                _prev_sp_fl = (self._spatial_position.get(key) or {}).get("floor_id")
                            if _prev_sp_fl and _prev_sp_fl != _best_floor:
                                self._spatial_smooth_xy.pop(key, None)  # floor change → fresh state
                            # Keep the filter state so a rejected solve can be
                            # rolled back out of it — see below.
                            _smooth_before = self._spatial_smooth_xy.get(key)
                            _est_x, _est_y = self._ab_smooth_xy(
                                self._spatial_smooth_xy, key, _est_x, _est_y
                            )
                            self._spatial_debug[key] = (
                                f"computed:({_est_x:.1f},{_est_y:.1f})@{_best_floor}"
                                + (_sigma_note if len(_all_scanners) >= 3 else "")
                            )

                            # The floor the room is named on (and so the floor shown): the solve's, unless the
                            # room's floor is decided on its own. Then the robot's room corrections, when on
                            # (robot_tighten.py): a shift of the smoothed guess only, the filter untouched.
                            _room_fl = _best_floor
                            if _rf_on:
                                _room_fl = self._room_floor_pick(key, _src_list, _best_floor)
                                if _room_fl != _best_floor:
                                    self._spatial_debug[key] += f"|room_floor={_room_fl}"
                            _moved = self._tighten_xy(_model, _room_fl, _est_x, _est_y)
                            if _moved is not None:
                                _tight_from = [round(_est_x, 3), round(_est_y, 3)]
                                _est_x, _est_y = _moved
                                self._spatial_debug[key] += "|tightened"

                            _geo_room = self._room_at(_model, _est_x, _est_y, _room_fl)
                            _in_building = _fabric_truth.inside_building_footprint(
                                _est_x, _est_y, self._floor_rooms.get(str(_room_fl or "main"))
                            )
                            # Hysteresis, as the strongest-scanner path has in
                            # dB: a position only just over the line into the
                            # next room is still the room it is in. A still
                            # device's solved position wanders a metre or two
                            # with the noise, and with no margin every wander
                            # across a wall was a vote for next door.
                            # (positioning_stay_put: a settled device's votes are
                            # judged together, which is margin enough. With both,
                            # one shown in the wrong room by a wall stayed there.)
                            if (_geo_room and _cur_confirmed and _geo_room != _cur_confirmed
                                    and not (_still is not None and _still_watch.settled(_still))):
                                _fl_rooms = self._floor_rooms.get(str(_room_fl or "main")) or {}
                                _d_cur = _fabric_truth.room_distance_m(
                                    _fl_rooms.get(_cur_confirmed), _est_x, _est_y)
                                if _d_cur is not None and _d_cur < _spatial_hyst_m(
                                        _fl_rooms.get(_geo_room), _fl_rooms.get(_cur_confirmed)):
                                    self._spatial_debug[key] += f">{_geo_room}(held:{_d_cur:.1f}m)"
                                    _geo_room = _cur_confirmed
                            if _geo_room:
                                # Inside a drawn room: position AND room.
                                _spatial_xy = (_est_x, _est_y, _room_fl)
                                _spatial_candidate = _geo_room
                                self._spatial_debug[key] += f">{_geo_room}"
                            elif _in_building:
                                # Inside the footprint but in no drawn room —
                                # a hallway, a landing, a stairwell. That is a
                                # real place in the house, so the POSITION
                                # stands; only the room name is left to RSSI
                                # scoring, which uses every scanner rather than
                                # just the positioned ones.
                                _spatial_xy = (_est_x, _est_y, _room_fl)
                                self._spatial_debug[key] += ">between_rooms"
                            else:
                                # The solve landed OUTSIDE THE BUILDING — not
                                # merely between rooms, but beyond the union of
                                # them plus a tolerance. That is a FAILED SOLVE,
                                # not a position.
                                #
                                # This used to reject the point as evidence for
                                # the ROOM — correctly, RSSI scoring decides
                                # instead — and then publish its coordinates
                                # anyway. The same computation was distrusted
                                # for the room and trusted for the x/y in the
                                # same breath, so a device got a sensible room
                                # and was DRAWN in a field: "computed:(3.8,
                                # -13.2)@main>NO_GEOMETRY_HIT" on a car that
                                # had not moved.
                                #
                                # Leaving _spatial_xy unset routes this into
                                # the hold branch below, which already handles
                                # "no solve this poll" properly: keep the last
                                # good position for the grace window, then drop
                                # it honestly. A gap in the evidence is not
                                # evidence of movement.
                                #
                                # The filter state is rolled back too — a point
                                # we refuse to publish must not drag the next
                                # good solve toward itself.
                                if _smooth_before is None:
                                    self._spatial_smooth_xy.pop(key, None)
                                else:
                                    self._spatial_smooth_xy[key] = _smooth_before
                                self._spatial_debug[key] += ">OUTSIDE_FOOTPRINT>held"
                        else:
                            self._spatial_debug[key] = "idw_returned_none"

            # ── Path B: RSSI-based room scoring (always computed) ────────
            # This provides the fallback and also feeds the debug log.
            # Scanners silent past the hold grace carry DECAYED synthetic
            # values — those must not vote against live signals (the spatial
            # path already excludes non-reporting scanners; this is the same
            # discipline, softened to tolerate normal BLE advertisement loss:
            # a held-fresh value inside the grace still votes). One window,
            # the same one the RSSI stage holds through.
            for _src, _rssi in ema.items():
                if _miss.get(_src, 0) > _grace(_src):
                    continue
                _room = source_to_area.get(_src)
                if not _room:
                    continue
                _eff_rssi = _rssi
                # Cross-floor attenuation
                if _floor_on and source_to_floor:
                    _src_fl = source_to_floor.get(_src, "")
                    _room_fl = _room_to_floor.get(_room, "")
                    if _src_fl and _room_fl and _src_fl != _room_fl:
                        _applied_floor_atten = False
                        try:
                            _ad_s = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
                            if _ad_s:
                                _learned_delta = _ad_s.learned_floor_attenuation(_room_fl, _src_fl)
                                if _learned_delta is not None and self._learned_ok(_room):
                                    _eff_rssi += _learned_delta
                                    _applied_floor_atten = True
                        except Exception as _fl_err:
                            _QUIET_COUNTS["presence:smooth_floor_attenuation"] += 1
                            _LOGGER.debug("Floor attenuation error: %s", _fl_err)
                        if not _applied_floor_atten:
                            _eff_rssi -= 10.0  # default cross-floor penalty
                # A scanner's reliability figure is not applied here. A
                # scanner under 0.8 had up to 5 dB taken off its reading; see
                # _RELIABILITY_WINDOW for why that stopped.
                # Outdoor penalty: -15 dBm for indoor→outdoor transitions only.
                # Skip when device has no confirmed room yet (first placement)
                # so outdoor devices aren't forced indoors on initial detection.
                _cur_confirmed = self._confirmed_room.get(key)
                _cur_floor_id = _room_to_floor.get(_cur_confirmed, "") if _cur_confirmed else ""
                if _cur_confirmed and not self._is_outdoor_room(_cur_confirmed, _cur_floor_id) \
                        and self._is_outdoor_room(_room, _room_to_floor.get(_room)):
                    _eff_rssi -= 15.0
                # Keep best per room
                if _room not in room_scores or _eff_rssi > room_scores[_room]:
                    room_scores[_room] = _eff_rssi

            # ── Merge spatial + RSSI scoring ─────────────────────────────
            # Spatial positioning (Path A) is preferred when available —
            # it uses actual geometry instead of just nearest-scanner.
            # Fall back to RSSI scoring (Path B) when spatial can't resolve.
            _cur_confirmed = self._confirmed_room.get(key)
            if _spatial_candidate:
                # Spatial centroid resolved a position inside a room polygon.
                # This is the primary positioning path — geometry-based.
                # Goes through the vote window like everything else.
                candidate = _spatial_candidate
            elif room_scores:
                # RSSI-only fallback: strongest signal per room with hysteresis
                _best_room = max(room_scores, key=lambda r: room_scores[r])
                if _cur_confirmed and _cur_confirmed in room_scores and _best_room != _cur_confirmed:
                    _hyst = _ROOM_HYST_DB  # base dBm hysteresis
                    _best_fl = _room_to_floor.get(_best_room, "")
                    _cur_fl = _room_to_floor.get(_cur_confirmed, "")
                    if self._outdoor_rooms and _best_fl and _cur_fl and (
                            self._is_outdoor_room(_best_room, _best_fl) != self._is_outdoor_room(_cur_confirmed, _cur_fl)):
                        _hyst = 8.0  # indoor↔outdoor, a deck or patio of the house too (positioning_outdoor_rooms)
                    elif _best_fl and _cur_fl and _best_fl != _cur_fl:
                        if is_outdoor_floor(_best_fl) or is_outdoor_floor(_cur_fl):
                            _hyst = 8.0  # indoor↔outdoor
                        else:
                            _hyst = 5.0  # cross-floor
                    else:
                        # Same floor — increase hysteresis for distant rooms
                        _c_cur = self._room_centroids.get(_cur_confirmed)
                        _c_best = self._room_centroids.get(_best_room)
                        if _c_cur and _c_best and _c_cur[2] == _c_best[2]:
                            _dx = _c_cur[0] - _c_best[0]
                            _dy = _c_cur[1] - _c_best[1]
                            _d = math.sqrt(_dx * _dx + _dy * _dy)
                            if not self._use_metres:
                                _d *= 20.0
                            if _d > 6.0:
                                _hyst = 5.0
                    _best_rssi = room_scores.get(_best_room)
                    _cur_rssi = room_scores.get(_cur_confirmed)
                    if _best_rssi is not None and _cur_rssi is not None:
                        if _best_rssi - _cur_rssi < _hyst:
                            candidate = _cur_confirmed
                        else:
                            candidate = _best_room
                    else:
                        candidate = _cur_confirmed if _cur_confirmed else _best_room
                else:
                    candidate = _best_room
        if _outside_area:
            candidate = _outside_area

        # ── Comprehensive diagnostic for labelled devices ─────────────────────
        _obj_label = (self._known_objs.get(key) or {}).get("user_label")
        if _obj_label:
            # Scanner data: which scanners see this device, their RSSI, position, floor, room
            _scanner_detail = []
            for _src, _rssi in sorted(ema.items(), key=lambda x: -x[1]) if ema else []:
                _sp = self._scanner_positions.get(_src)
                _rm = source_to_area.get(_src, "?")
                _fl = source_to_floor.get(_src, "?") if source_to_floor else "?"
                _pos_str = f"({_sp[0]:.1f},{_sp[1]:.1f})" if _sp else "NO_POS"
                _scanner_detail.append(f"{_src[:18]}={_rssi:.0f}dBm pos={_pos_str} fl={_fl} rm={_rm}")

            # Spatial centroid details
            _spatial_detail = "NONE"
            if _spatial_xy:
                _spatial_detail = f"({_spatial_xy[0]:.1f},{_spatial_xy[1]:.1f}) floor={_spatial_xy[2]} room={_spatial_candidate or 'OUTSIDE_ALL_ROOMS'}"

            # Room geometry check
            _geo_rooms = []
            if _model and _spatial_xy:
                for _rn, _geo in _model.room_geometry_m().items():
                    if isinstance(_geo, dict) and _geo.get("floor_id") == _spatial_xy[2]:
                        _geo_rooms.append(_rn)

            _LOGGER.debug(
                "DIAG [%s] label=%s | scanners(%d): %s",
                key[:30], _obj_label, len(_scanner_detail),
                " | ".join(_scanner_detail[:8]),
            )
            _LOGGER.debug(
                "DIAG [%s] spatial=%s | rooms_on_floor=%s | barriers=%d | "
                "use_metres=%s | scanner_positions=%d | candidate=%s | confirmed=%s",
                key[:30], _spatial_detail,
                ",".join(_geo_rooms) if _geo_rooms else "NONE",
                len(self._rf_barriers),
                self._use_metres, len(self._scanner_positions),
                candidate, _cur_confirmed,
            )
            if room_scores:
                _top5 = sorted(room_scores.items(), key=lambda x: -x[1])[:5]
                _LOGGER.debug(
                    "DIAG [%s] rssi_scores: %s",
                    key[:30],
                    ", ".join(f"{r}={s:.0f}dBm" for r, s in _top5),
                )

        # ── Adaptive tie-break ────────────────────────────────────────────────
        # Adaptive learning is consulted ONLY as a tie-breaker when the
        # Gaussian scorer can't decide (candidate == current because margin
        # wasn't met).  This prevents the learned model from overriding
        # physics — it can only help when physics is ambiguous.
        try:
            _st_ad = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _d_ad = (_st_ad.data if _st_ad else {}) or {}
            _adaptive_on = bool(_d_ad.get("adaptive_learning_enabled", False))
        except Exception:
            _QUIET_COUNTS["presence:smooth_adaptive_setting"] += 1
            _adaptive_on = False
        if self.suspended:
            _adaptive_on = False

        if _adaptive_on and _live_ema and room_scores and candidate == _cur_confirmed:
            try:
                _ad_store = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
                if _ad_store and _ad_store.maturity() > 0.20:
                    _ad_scores = _ad_store.score_rooms(dict(_live_ema), source_to_area)
                    if _ad_scores:
                        _ad_best = max(_ad_scores, key=lambda r: _ad_scores[r])
                        # Only override if adaptive strongly favors a different room
                        # AND the Gaussian scorer had that room as a close second.
                        # room_scores are dBm; the deficit the adaptive store may
                        # override scales with its maturity — a barely-trained
                        # store only breaks near-exact ties (1 dBm), a fully
                        # mature one may override up to 3 dBm.
                        _ad_rssi_gap = room_scores.get(_ad_best, -999) - room_scores.get(candidate, -999)
                        _ad_max_gap = -(1.0 + 2.0 * _ad_store.maturity())
                        if (_ad_best != candidate
                                and _ad_best in room_scores
                                and _ad_scores.get(_ad_best, 0) > 0.7
                                and _ad_rssi_gap > _ad_max_gap
                                and self._learned_ok(_ad_best)
                                # positioning_stay_put: a near tie between rooms says nothing about the floor.
                                and (_still is None or not _spatial_candidate or self._room_floor_of(_ad_best)
                                     in ("", self._room_floor_of(_spatial_candidate)))):
                            candidate = _ad_best
            except Exception as _ad_err:
                _LOGGER.warning("Adaptive tie-break error for %s: %s", key[:30], _ad_err, exc_info=True)

        # ── Honest accuracy (0.38.165): three settings, all off by default ──
        # Off, none of the lines they guard runs and the room, the position
        # and every vote are what they were (tests/test_honest_accuracy.py).
        try:
            _st_ha = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            _d_ha = (_st_ha.data if _st_ha else {}) or {}
            _pick_on = _d_ha.get("positioning_pick_better") is True
            _unsure_on = _d_ha.get("positioning_unsure") is True
            _fusion_on = _d_ha.get("positioning_sensor_fusion") is True
        except Exception:
            _QUIET_COUNTS["presence:smooth_fusion_settings"] += 1
            _pick_on = _unsure_on = _fusion_on = False
        # The held-out test found fingerprints better in this house: k-NN's
        # room may override a spatial one (heldout.next_preferred, hysteresis).
        _prefer_knn = _pick_on and self._preferred_method == "knn"
        _unsure_knn: dict[str, Any] | None = None

        # ── Fingerprint positioning (k-NN or Random Forest) ─────────────────
        # When the user has collected calibration data (>= _KNN_MIN_POINTS),
        # the system can use fingerprint matching instead of (or on top of)
        # the Gaussian model.  k-NN compares the current RSSI vector against
        # calibration points and returns the nearest match with a confidence
        # score.  If confidence >= _KNN_LIVE_THRESHOLD (15%), the fingerprint
        # result overrides the Gaussian candidate.
        #
        # This also provides sub-room positioning (x_frac, y_frac) for the
        # map dot display.  The position is EMA-smoothed to prevent jumping.
        #
        # Room boundary check: the k-NN (x, y) is tested against the correct
        # map's room_bounds (not necessarily the master) since coordinates are
        # in the calibration map's coordinate space.
        try:
            _calib = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            if (_calib and not self.suspended
                    and len(_calib.data.get("points", [])) >= _KNN_MIN_POINTS
                    and len(_live_ema) >= _KNN_MIN_LIVE_SCANNERS):
                # Choose algorithm based on setting
                _st2 = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
                _algo = ((_st2.data if _st2 else {}).get("positioning_algorithm") or "knn")
                if _algo == "rf" and _calib.rf_trained:
                    _knn = _calib.rf_locate(dict(_live_ema))
                else:
                    _knn = _calib.knn_locate(dict(_live_ema))
                # Periodic debug log (first object each cycle)
                if not hasattr(self, "_knn_log_count"):
                    self._knn_log_count = 0
                self._knn_log_count += 1
                if self._knn_log_count <= 10 or self._knn_log_count % 50 == 0:
                    _cal_srcs = set()
                    for _cp in _calib.data.get("points", []):
                        for _cr in (_cp.get("scanner_readings") or []):
                            if _cr.get("source"):
                                _cal_srcs.add(_cr["source"])
                    _overlap = set(ema.keys()) & _cal_srcs
                    _LOGGER.debug(
                        "k-NN [%s] addr=%s: ema=%d, cal_src=%d, overlap=%d, "
                        "result=%s, conf=%s, room=%s, positions_stored=%d",
                        key[:30], addr[:20], len(ema), len(_cal_srcs),
                        len(_overlap),
                        "yes" if _knn else "None",
                        _knn.get("confidence") if _knn else "N/A",
                        _knn.get("nearest_room", "") if _knn else "N/A",
                        len(self._knn_position),
                    )
                _knn_conf = _knn.get("confidence", 0.0) if _knn else 0.0
                if _unsure_on and not (_algo == "rf" and _calib.rf_trained):
                    _unsure_knn = _knn
                if _knn and _knn_conf >= _KNN_LIVE_THRESHOLD:
                    _knn_room = _knn.get("nearest_room") or ""
                    # Room boundary check using fabric geometry (metres)
                    if _knn.get("x_m") is not None and _model:
                        _knn_fl = _knn.get("floor_id", "")
                        _geo_room = self._room_at(_model, float(_knn["x_m"]), float(_knn["y_m"]), _knn_fl)
                        if _geo_room:
                            _knn_room = _geo_room
                    # EMA smooth in metre space (floor-based)
                    # Metres only. Smoothing a position in a photo's fraction
                    # space meant the filter's idea of "half a metre" changed
                    # with the picture; and a result with no metres has no
                    # position worth smoothing.
                    if _knn.get("x_m") is None:
                        self._knn_position.pop(key, None)
                        _knn = None
                    if _knn is not None:
                        _raw_x = float(_knn["x_m"])
                        _raw_y = float(_knn["y_m"])
                        _prev_fl = (self._knn_position.get(key) or {}).get("floor_id", "")
                        _new_fl = _knn.get("floor_id", "")
                        if _prev_fl and _prev_fl != _new_fl:
                            self._smooth_xy.pop(key, None)  # new floor → fresh state
                        # α-β filtered (replaces the velocity-aware EMA whose
                        # 0.03 near-stationary alpha froze sub-metre movement)
                        _sx, _sy = self._ab_smooth_xy(self._smooth_xy, key, _raw_x, _raw_y)
                        _knn_smoothed = dict(_knn)
                        _knn_smoothed["x_m"] = round(_sx, 3)
                        _knn_smoothed["y_m"] = round(_sy, 3)
                        self._knn_position[key] = _knn_smoothed
                    # k-NN room override: only when spatial didn't resolve.
                    # Spatial (IDW centroid + room geometry) is the primary
                    # positioning method.  k-NN uses historical calibration
                    # data which may be stale — it should not fight spatial.
                    # k-NN still provides sub-room (x,y) position above.
                    # Guard: the nearest sample's room label must be a REAL
                    # room — device-anchored auto-calibration samples carry
                    # the anchor device's LABEL as their room, and confirming
                    # one teleports the beacon into a phantom room.
                    if _knn_room and _knn_conf >= _KNN_SAYS and (not _spatial_candidate or _prefer_knn):
                        _known_rooms = set(self._room_centroids) | set(source_to_area.values())
                        if _knn_room in _known_rooms:
                            candidate = _knn_room
                else:
                    self._knn_position.pop(key, None)
                    self._smooth_xy.pop(key, None)
            else:
                self._knn_position.pop(key, None)
                self._smooth_xy.pop(key, None)
        except Exception as _knn_err:
            _LOGGER.warning("k-NN error for %s: %s", key[:30], _knn_err, exc_info=True)
            self._knn_position.pop(key, None)
            self._smooth_xy.pop(key, None)

        # ── The signal map knows this place (positioning_signal_map) ─────
        # Its room is the candidate; the votes, the hold and everything after them stay as they are. Outside, or in a room
        # that is none here any more, its answer does not stand, and its place is not shown either.
        _by_map = self._map_says(key)
        if _by_map:
            if not _outside and _by_map["nearest_room"] in set(self._room_centroids) | set(source_to_area.values()):
                candidate = _by_map["nearest_room"]
            else:
                self.signal.now.pop(key, None)

        # ── Parked things outside (positioning_parked_outside, off by default) ──
        # A thing the owner chose as a parked thing (parked_things.py), outside by the coverage envelope, with no
        # outdoor receiver to name an area: a parked car's tag, heard faintly through the walls, whose nearest room
        # inside is the one place it is not. Two facts make a faint device a parked thing and not a tag shielded
        # inside (in a pocket, a bag, a metal cabinet): it is left where it is parked, and nobody carries it. Its
        # readings cannot tell them, the owner can, so the owner's choice is the only one asked; the readings are asked
        # only what the coverage rule asks of every device, whether it is outside now. So nothing about how it went
        # unheard counts: a receiver that restarts, or a car that drove past the garage's receiver on its way in,
        # changes the verdict only as the coverage window (coverage_evidence) lets any reading change it. Unsure is as
        # before: with the choice off, nothing chosen, the areas not read, or not outside, it is where the usual rules
        # put it. A parked thing is in the house's outdoor area, through the vote as any room; in a house with none, in
        # no room ("Outside" on its entities), at once (the outside verdict took its window already), and that is a
        # room change like any. It is not drawn inside, and nothing is learned of it.
        _parked = _outside and not _outside_area and self._parked_room is not None and key in self._parked_things
        if _parked:
            _outside_area = self._parked_room
            candidate = _outside_area or None
            _adaptive_on = False
            for _place in (self._knn_position, self._smooth_xy, self._spatial_position, self._spatial_smooth_xy):
                _place.pop(key, None)
            if not _outside_area:
                _left = self._confirmed_room.pop(key, None)
                self._room_votes.pop(key, None)
                if key not in self._parked_out:
                    self._parked_out[key] = PARKED_ROOM
                    if _left and _left != PARKED_ROOM:
                        self._pending_room_changes.append((key, _left, PARKED_ROOM))
                        self._last_room_change_mono[key] = self._room_dwell_start[key] = _t_now
                        self._stayed(key, "parked_no_room")
            self._parked_now.add(key)
            self._spatial_debug[key] = f"{self._spatial_debug.get(key, '')},parked={_outside_area or 'no_room'}"
        else:
            self._parked_now.discard(key)

        # ── Motion sensors + usual moves (positioning_sensor_fusion) ─────
        # A tie-breaker among rooms the radios already put within a few dB of
        # the candidate; never a room no scanner hears.
        if _fusion_on and candidate and room_scores and not _outside_area and not self.suspended:
            _nudged = self._fusion_nudge(candidate, _cur_confirmed, room_scores)
            if _nudged != candidate:
                candidate = _nudged
                if self.is_identified_object(key):
                    self._fusion_nudges += 1

        # ── A settled device's room is on its floor (positioning_stay_put) ──
        # However the room was found: the strongest receiver, a fingerprint, the signal map, or adaptive learning's
        # tie-break, which learned a wrong floor from PadSpan's own wrong answers and went on voting for it.
        # With nothing on that floor to name a room by, there is no vote: the room shown does not vote for itself.
        # Its place is on that floor too (_floor_held, read by _shown_place): the floor is decided here, once a poll.
        if _kept_floor and not _outside_area:
            self._floor_held[key] = _kept_floor
        else:
            self._floor_held.pop(key, None)
        _said = candidate
        if _kept_floor and candidate and not _outside_area and self._room_floor_of(candidate) not in ("", _kept_floor):
            candidate = next((r for r in (_spatial_candidate, *sorted(room_scores, key=lambda r: -room_scores[r]))
                              if r and self._room_floor_of(r) == _kept_floor), None)
        if _still is not None and not _kept_floor:
            _still["floor"] = ""            # too few placed receivers to judge one: none is held

        # ── Unsure (positioning_unsure) ─────────────────────────────────
        # Fewer than three scanners heard it, or its nearest fingerprint is a
        # poor match: the room it had is kept, and flagged, rather than moved
        # on that evidence.
        _unsure: str | None = None
        if _unsure_on and not _outside_area and not _parked:
            if len(_live_fresh) < 3:
                _unsure = "few_scanners"
            elif _unsure_knn and _unsure_knn.get("confidence") is not None:
                _cov = min(max(int(_unsure_knn.get("shared_scanners") or 1), 1), 4) / 4.0
                if float(_unsure_knn["confidence"]) / _cov < _UNSURE_FP_CONF:
                    _unsure = "far_fingerprint"
        if _unsure:
            self._room_unsure[key] = _unsure
        else:
            self._room_unsure.pop(key, None)

        # ── Spatial position: independent from k-NN ─────────────────────
        # Spatial uses real-time RSSI + known scanner geometry.  It writes
        # to its own dict so k-NN failure/success never destroys spatial
        # state and vice versa.  The propagation code prefers spatial over
        # k-NN for dot rendering (spatial is real-time, k-NN can be stale).
        if _spatial_xy:
            _sx_est, _sy_est, _sf_est = _spatial_xy
            # Already α-β smoothed before the room decision — no second pass
            _sp_entry: dict[str, Any] = {
                "x_m": round(_sx_est, 3),
                "y_m": round(_sy_est, 3),
                "floor_id": _sf_est,
                # A fresh solve; any hold from a thin poll ends here.
                "_held_polls": 0,
                "confidence": rssi_margin_confidence,
                "room": _spatial_candidate or "",
                "source": "spatial",
            }
            if _tight_from is not None:
                _sp_entry["tighten_from"] = _tight_from
            # Convert metres to map fracs for rendering
            if _model:
                for _mid, _t in (_model.data.get("map_transforms") or {}).items():
                    if _t.get("floor_id") == _sf_est:
                        _fracs = _model.metres_to_map_frac(_sx_est, _sy_est, _mid)
                        if _fracs and 0.0 <= _fracs[0] <= 1.0 and 0.0 <= _fracs[1] <= 1.0:
                            _sp_entry["x_frac"] = round(_fracs[0], 4)
                            _sp_entry["y_frac"] = round(_fracs[1], 4)
                            _sp_entry["map_id"] = _mid
                            break
            self._spatial_position[key] = _sp_entry
        else:
            # No spatial solve this poll — HOLD the last position, do not
            # discard it.
            #
            # A poll with fewer than three positioned scanners is a gap in the
            # evidence, not evidence of movement — the same distinction the
            # RSSI stage draws when it holds a value through the silence grace
            # instead of decaying it. Popping the position here handed the
            # object straight to whatever k-NN said from one faint reading,
            # which on a real house was routinely an outdoor fingerprint: the
            # room vote stayed put while the floor flipped to "__outside__"
            # and back. Seventeen of twenty-two floor flips in a ten-minute
            # capture were this, on beacons that had not moved an inch.
            #
            # The hold expires: past the same window the RSSI stage uses to
            # give up on a silent source, a stale position is genuinely stale
            # and dropping it is the honest answer.
            _sp_prev = self._spatial_position.get(key)
            if _sp_prev is not None:
                _held = int(_sp_prev.get("_held_polls", 0)) + 1
                if _held <= _SILENCE_GRACE:
                    _sp_prev["_held_polls"] = _held
                else:
                    self._spatial_position.pop(key, None)
                    self._spatial_smooth_xy.pop(key, None)

        # ── Store candidate info for diagnostics ─────────────────────────────
        _cand_source = "none"
        if _parked:
            _cand_source = "parked_outside"
        elif candidate == _spatial_candidate and _spatial_candidate:
            _cand_source = "spatial"
        elif candidate and self._knn_position.get(key) and candidate == (self._knn_position[key].get("room") or self._knn_position[key].get("nearest_room")):
            _cand_source = "knn"
        elif candidate:
            _cand_source = "rssi"
        _rssi_best = max(room_scores, key=lambda r: room_scores[r]) if room_scores else None
        self._last_candidate[key] = {
            "candidate": candidate,
            "source": _cand_source,
            "spatial_room": _spatial_candidate,
            "spatial_xy": _spatial_xy,
            "rssi_best": _rssi_best,
            "rssi_top3": sorted(room_scores.items(), key=lambda x: -x[1])[:3] if room_scores else [],
        }

        # ── Stage 2: majority-vote room confirmation ──────────────────────────
        # ALL candidates (spatial, k-NN, or RSSI-based) go through the vote
        # window.  This provides temporal stabilization — a room must win a
        # majority of recent polls before it becomes the confirmed room.
        existing = self._room_votes.get(key)
        if existing is None or existing.maxlen != vote_window:
            prev = list(existing) if existing else []
            self._room_votes[key] = deque(prev[-vote_window:], maxlen=vote_window)
        votes = self._room_votes[key]

        # Skip None candidates (total signal dropout) — preserves the last
        # known room instead of diluting the window with empty votes. An
        # unsure poll is skipped the same way once there is a room to keep,
        # for its first _UNSURE_HOLD_POLLS polls: the same room that many
        # times in a row is consistent evidence, thin or not, and is voted.
        #
        # No fresh reading is skipped the same way. Fresh: some scanner had a
        # new advert from it in this poll or one of the few before it, up to
        # one poll short of the silence grace (_SILENCE_GRACE, about 20 s:
        # two polls back at the default 5 s poll, so an advert at most 15 s
        # old). The grace is how long a missing advert is taken as ordinary
        # loss and a reading is held as it was; on its last poll every
        # scanner that missed the device's last advert has already begun to
        # decay, so the vote stops one poll sooner. Longer than that with
        # nothing new from any scanner and there is no news of where it is:
        # the scanners that hear it every poll let go of their readings, and
        # what is left is an old reading or two held by scanners that seldom
        # hear it (their grace is longer, _grace above). Those alone were
        # voted, and moved a device that had left the house to the room of
        # whichever scanner had heard it least often, another floor
        # included. It keeps its room until it is heard again.
        _unheard = min((_miss.get(_src, 0) for _src in ema), default=0)
        _hold = False
        if _unheard >= max(1, _SILENCE_GRACE - 1):
            _hold = True
        elif _unsure and self._confirmed_room.get(key):
            _prev_run = self._unsure_run.get(key)
            _run = _prev_run[1] + 1 if _prev_run and _prev_run[0] == candidate else 1
            self._unsure_run[key] = (candidate, _run)
            _hold = _run < _UNSURE_HOLD_POLLS
        elif self._unsure_run:
            self._unsure_run.pop(key, None)
        if candidate is not None and not _hold:
            votes.append(candidate)
            if _still is not None:
                _still_watch.vote(_still, candidate)

        # ── A clear move ─────────────────────────────────────────────────────
        # This poll's room is a clear move when its strongest scanner leads the
        # shown room's by _CLEAR_LEAD_DB (and the solved position, if there is
        # one, is in it too). Held for half of Room Change Delay (at least two
        # polls), a clear move to a next-door room is shown then, rather than
        # after the full vote; a close call, a far room, another floor or
        # outdoors still waits for all of it. A doorway reads about the same
        # from both sides, so it is never clear, which is what Room Change
        # Delay is there for.
        _shown = self._confirmed_room.get(key)
        _clear_n = 0
        if (_shown and candidate and candidate != _shown and not _hold
                and room_scores.get(candidate) is not None
                and (not _spatial_candidate or _spatial_candidate == candidate)
                and room_scores[candidate] - room_scores.get(_shown, _EMA_SILENCE_DBM) >= _CLEAR_LEAD_DB):
            _prev_clear = self._clear_run.get(key)
            _clear_n = _prev_clear[1] + 1 if _prev_clear and _prev_clear[0] == candidate else 1
            self._clear_run[key] = (candidate, _clear_n)
        else:
            self._clear_run.pop(key, None)
        # Half of Room Change Delay, in polls (four at the default 40 s).
        _fast_n = min(vote_threshold, max(2, round(vote_window / 2)))

        # Count votes per room and check if any room meets the threshold
        counts: dict[str, int] = {}
        for v in votes:
            if v:
                counts[v] = counts.get(v, 0) + 1

        confirmed = self._confirmed_room.get(key)
        confidence = 0.0
        self._move_held.pop(key, None)      # each hold below says so again, through _hold_move
        _floor_moved: tuple[str, str, float] | None = None     # a floor change the vote let through, to learn
        # The stairs as the way between floors (positioning_stairs, where this house's test chose it), for now only
        # for a device kept on the floor (a robovac's tag): the class the test, the robovac's cleans, measures.
        _sg_on = (self._shape is not None and self._shape.stairs is not None
                  and self._shape.class_of(key, _house_shape.addresses(self._known_objs.get(key))) == "floor")
        self.vote_floor[key] = ("", _sg_on)
        if counts:
            # Tie-break: prefer the currently confirmed room over dict order
            top_room = max(counts, key=lambda r: (counts[r], r == confirmed))
            top_count = counts[top_room]
            # The top room's share of the FULL window (0.0–1.0), for the log
            # of a move below; the confidence kept is the room shown's, worked
            # out once the move is decided.  Divide by window size, not current
            # fill — a single poll after a state reset must not report 1.0.
            confidence = room_confidence(counts, vote_window)
            # A clear move is judged on its own room, even while the shown
            # room still holds as many votes.
            _clear_move = _clear_n >= _fast_n
            if _clear_move:
                top_room, top_count = candidate, counts.get(candidate, 0)
            # The floor the vote names by the usual threshold ("": none, a split vote), kept for the Beacon program,
            # and the stairs (stairs_gate.heard): where this poll placed it, and that floor, as the house's own test
            # replays a poll.
            _vote_fl = (_room_to_floor.get(top_room) or "") if top_count >= vote_threshold or _clear_move else ""
            self.vote_floor[key] = (_vote_fl, _sg_on)
            if _sg_on:
                _stairs_gate.heard(self._stairs_state.setdefault(key, {}), _t_now,
                                   _room_to_floor.get(confirmed or "", ""), _vote_fl or None,
                                   _spatial_xy, self._shape.stairs)
            # A pinned object's room is its pin's (_async_poll puts it there
            # and reports that change): what the vote says is never a change.
            if (top_count >= vote_threshold or _clear_move) and key not in self._pin_rooms:
                if top_room != confirmed and confirmed and _still is not None \
                        and (confirmed in self._room_centroids or confirmed in source_to_area.values()) \
                        and not _still_watch.allows(_still, confirmed, top_room):
                    self._hold_move(key, "stay_put")
                    if _still["held"] != top_room:      # its signal has not changed: one swing is not a move
                        _still["held"] = top_room
                        self._stayed(key, "held")
                elif top_room != confirmed:
                    # ── Velocity gate ────────────────────────────────────
                    # Three checks prevent teleportation:
                    #  1. Rapid-fire: if device changed rooms very recently,
                    #     require UNANIMOUS vote (all votes agree).
                    #  2. Distance: if rooms are far apart (non-adjacent),
                    #     also require unanimous vote.
                    #  3. Indoor↔outdoor: crossing the outdoor boundary
                    #     always requires unanimous vote.
                    # All checks are soft: they raise the bar for evidence,
                    # not block transitions entirely.
                    _vg_block = False
                    if confirmed is not None:
                        _now_mono = _t_now
                        # Check 1: dwell-proportional transition gate
                        # Short dwell (<30s): require unanimous (just arrived, likely noise)
                        # Medium dwell (30-120s): require supermajority
                        # Long dwell (>120s): normal threshold (device is settled)
                        _last_change = self._last_room_change_mono.get(key, 0.0)
                        _elapsed = _now_mono - _last_change if _last_change else 999.0
                        _dwell = _now_mono - self._room_dwell_start.get(key, 0.0) if self._room_dwell_start.get(key) else 999.0
                        _is_rapid = _dwell < 30.0  # short dwell = high bar
                        # Check 2: room distance (non-adjacent)
                        _is_distant = False
                        _c1 = self._room_centroids.get(confirmed)
                        _c2 = self._room_centroids.get(top_room)
                        if _c1 and _c2:
                            # Centroid-based distance check
                            if _c1[2] == _c2[2]:
                                _dx = _c1[0] - _c2[0]
                                _dy = _c1[1] - _c2[1]
                                _cdist = math.sqrt(_dx * _dx + _dy * _dy)
                                _vg_thresh = _VG_ADJACENT_THRESHOLD_M if self._use_metres else _VG_ADJACENT_THRESHOLD
                                _is_distant = _cdist > _vg_thresh
                            else:
                                _is_distant = True  # different maps → always "distant"
                        elif _model:
                            # Fallback: fabric adjacency list (no map needed)
                            _vg_adj = _model.adjacency()
                            if _vg_adj and confirmed in _vg_adj:
                                _is_distant = top_room not in _vg_adj[confirmed]
                            # else: no adjacency data → _is_distant stays False (no gate)
                        # Check 3: indoor↔outdoor transition
                        _is_outdoor_cross = False
                        _conf_fl = _room_to_floor.get(confirmed, "")
                        _top_fl = _room_to_floor.get(top_room, "")
                        if _conf_fl and _top_fl:
                            _conf_outside = self._is_outdoor_room(confirmed, _conf_fl)
                            _top_outside = self._is_outdoor_room(top_room, _top_fl)
                            if _conf_outside != _top_outside:
                                _is_outdoor_cross = True

                        # Cross-floor transitions: require higher evidence when dwell is short
                        _is_cross_floor = False
                        if _conf_fl and _top_fl and _conf_fl != _top_fl:
                            _is_cross_floor = True
                        # positioning_room_connections: the house's room-connection graph says what the move is
                        # instead, where it knows both rooms (room_graph.Graph.level); None: the rule above stands.
                        # To another floor only a loft's "see" counts, which asks more, never less: whatever else
                        # the graph says there (stairs, a link's old floor) never makes a floor change easier.
                        _link = self._room_link(confirmed, top_room, _dwell)
                        if _is_cross_floor and _link != "see":
                            _link = None
                        _distant_before = _is_distant
                        if _link is not None:
                            _is_distant = _link in ("far", "see")
                        # Determine required vote count based on dwell + context.
                        # When spatial centroid agrees with the new room, relax
                        # requirements — geometry-confirmed transitions shouldn't
                        # need unanimous votes to escape the current room.
                        _spatial_confirms_new = (_spatial_candidate == top_room) if _spatial_candidate else False

                        def _gate(distant: bool, link: str | None) -> tuple[bool, int]:
                            """(held back, votes needed) for a move this far, read with this graph level."""
                            if _is_outdoor_cross:
                                need = len(votes) if not _spatial_confirms_new else vote_threshold
                            elif _is_cross_floor and _dwell < 60.0:
                                # Never more votes than the window holds: with a short Room Change
                                # Delay (one vote) a confirmed move would wait out the minute.
                                need = len(votes) if not _spatial_confirms_new else min(len(votes), vote_threshold + 1)
                            elif _is_rapid or distant:
                                need = len(votes) if not _spatial_confirms_new else vote_threshold
                            elif _is_cross_floor and _dwell < 120.0:
                                need = min(len(votes), vote_threshold + 1)
                            else:
                                need = vote_threshold  # normal
                            # The clear move (above) needs no more, unless it
                            # is to a far room, another floor or outdoors. A
                            # move this house usually makes counts as near; across
                            # an open-plan divider it waits for the vote.
                            fast_ok = (_clear_move and not _is_outdoor_cross and not _is_cross_floor
                                       and (not distant or self._usual_move(confirmed, top_room))
                                       and link != "divider")
                            return not fast_ok and (top_count < need or top_count < vote_threshold), need

                        _vg_block, _required = _gate(_is_distant, _link)
                        _door = self._door_why if _link is not None else None
                        if _vg_block:
                            # Counted for the report only where the graph held it back: the rule without it
                            # would have let the move through. A shut door's hold is its own (closed_doors_are_walls):
                            # through it the move would have gone. Otherwise the vote's own rule held it.
                            _by = "velocity"
                            if _door is not None:
                                if not _gate(False, _door[0])[0]:
                                    _by = "door"
                                    self._door_hold(key, _door[1], _door[2])
                            elif _link is not None and not _gate(_distant_before, None)[0]:
                                _by = "room_link"
                                self._link_hold(key, top_room, _link)
                            self._hold_move(key, _by)
                            _LOGGER.debug(
                                "Velocity gate blocked %s: %s → %s (dwell=%.0fs, rapid=%s, distant=%s, cross_floor=%s, votes=%d/%d need %d)",
                                key[:30], confirmed, top_room, _dwell,
                                _is_rapid, _is_distant, _is_cross_floor, top_count, len(votes), _required,
                            )
                        # The stairs as the way between floors, for a device kept on the floor (_sg_on): the vote
                        # must have named the new floor for a while (stairs_gate.allows).
                        if not _vg_block and _is_cross_floor and _sg_on:
                            _sg_st = self._stairs_state.setdefault(key, {})
                            _sg_ok, _sg_why = _stairs_gate.allows(
                                _sg_st, _now_mono, _conf_fl, _top_fl, self._shape.stairs, "floor", self._shape.window_s)
                            if not _sg_ok:
                                _vg_block = True
                                self._hold_move(key, "stairs")
                                if _sg_st.get("held_to") != _top_fl:
                                    _sg_st["held_to"] = _top_fl
                                    if self.is_identified_object(key):
                                        self._shape_did.append("held")
                            else:
                                _stairs_gate.moved(_sg_st)
                                if _sg_why in ("stairs", "lasting") and self.is_identified_object(key):
                                    self._shape_did.append(_sg_why)
                    if not _vg_block:
                        _LOGGER.debug(
                            "Room confirmed for %s: %s → %s (votes %s, confidence %.0f%%)",
                            key, confirmed, top_room, dict(counts), confidence * 100,
                        )
                        if self._link_held:
                            self._link_held.pop(key, None)      # held back no more: a next hold is counted anew
                        # Track room change for alert processing
                        _from_room = confirmed if confirmed is not None else self._room_before_gap.pop(key, None)
                        # positioning_parked_outside's no-room "Outside" is a room it left too.
                        _out_room = self._parked_out.pop(key, None) if confirmed is None else None
                        _from_room = _from_room if _from_room is not None else _out_room
                        if _from_room != top_room:
                            self._pending_room_changes.append((key, _from_room, top_room))
                            if _parked and _from_room and top_room == _outside_area:
                                self._stayed(key, "parked_area")    # once a move to the outdoor area, as it is shown
                        _change_mono = _t_now
                        self._last_room_change_mono[key] = _change_mono
                        self._room_dwell_start[key] = _change_mono
                        # Floor transition learning
                        _old_fl = _room_to_floor.get(confirmed, "")
                        _new_fl = _room_to_floor.get(top_room, "")
                        if _old_fl and _new_fl and _old_fl != _new_fl:
                            _fl_dwell = _change_mono - self._floor_dwell_start.get(key, _change_mono)
                            self._floor_dwell_start[key] = _change_mono
                            self._device_floor[key] = _new_fl
                            # Recorded to the adaptive store below, once this poll's hold is known (_adaptive_on).
                            _floor_moved = (_old_fl, _new_fl, _fl_dwell)
                        elif _new_fl:
                            self._device_floor[key] = _new_fl
                        confirmed = top_room

        # closed_doors_are_walls: a shut door holds a move back for as long as what is heard says the room beyond it,
        # also on the polls the vote does not reach the gate.
        if self._move_held.get(key) != "door" and _said and confirmed and _said != confirmed \
                and self._door_holds(confirmed, _said):
            self._hold_move(key, "door")
        # The confidence, one rule for every path (presence_rules.room_confidence): the room shown's share of the
        # window, also while the votes say another room. The learning gates below read their own number, as it was
        # (presence_rules.learning_vote_share)...
        _learn_share = 0.0
        if counts:
            confidence = room_confidence(counts, vote_window, confirmed)
            _learn_share = learning_vote_share(counts, vote_window, confirmed, top_room, still_on=_still is not None)
        # ...and nothing is learned of a room while what is heard says another: whatever held the move (_learns_here).
        if (_still is not None and _said and _said != confirmed) or not self._learns_here(key):
            _adaptive_on = False
        # The floor change the vote let through is learned only now: a shut door may still hold this poll (above). It
        # obeys what all adaptive learning here obeys (_adaptive_on): the switch off, databases suspended, a parked
        # thing, a room heard elsewhere or any held move (_learns_here, folded in above) records nothing.
        if _floor_moved is not None and _adaptive_on:
            try:
                _ad = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
                if _ad:
                    _ad.record_floor_transition(*_floor_moved)
            except Exception:
                _QUIET_COUNTS["presence:smooth_floor_transition"] += 1
        self._confirmed_room[key] = confirmed
        self._room_confidence[key] = confidence
        self._rssi_margin_confidence[key] = rssi_margin_confidence

        # ── Phase 3: per-scanner reliability update ──────────────────────────
        # Only learn reliability when we're VERY confident the confirmed room
        # is correct: a decisive vote (learning_vote_share) AND spatial centroid agrees.
        # This prevents the negative feedback loop where a wrong room assignment
        # poisons scanner reliability scores, making it impossible to recover.
        # Skip when suspended — don't pollute reliability with potentially wrong data.
        # Nor while a move is held back: the votes are then for another room than the one shown (_learns_here).
        _spatial_agrees = (_spatial_candidate == confirmed) if _spatial_candidate else False
        if confirmed and _learn_share >= 0.9 and _spatial_agrees and ema and not self.suspended and self._learns_here(key):
            # Only the scanner that hears the object best is judged: it is the
            # one whose reading says "in my room". Every scanner that heard
            # the object at all used to be marked, and marked wrong unless the
            # object was in its own room: with objects in several rooms each
            # scanner was "wrong" about all the ones next door, so every
            # scanner in a house sank to about 0.5 and was reported as
            # disagreeing. A reading past its
            # silence grace is left out, as room scoring leaves it out (Path B
            # above): a decayed value says nothing. With positioning_held_readings only a reading heard this poll: a
            # held one is no measurement (_live_ema).
            _claim: str | None = None
            for _src, _rssi in (_live_ema if self._held_on else ema).items():
                if _miss.get(_src, 0) > _grace(_src) or not source_to_area.get(_src):
                    continue
                if _claim is None or _rssi > ema[_claim]:
                    _claim = _src
            if _claim is not None:
                _agreed = (source_to_area[_claim] == confirmed)
                _q = self._scanner_agree.get(_claim)
                if _q is None:
                    _q = deque(maxlen=_RELIABILITY_WINDOW)
                    self._scanner_agree[_claim] = _q
                _q.append(_agreed)
                if len(_q) >= _RELIABILITY_MIN_POLLS:
                    _agree_rate = sum(_q) / len(_q)
                    _disagree = 1.0 - _agree_rate
                    _w = 1.0 / (1.0 + _disagree)
                    # 1 / (1 + disagreement) lies in [0.5, 1]: a scanner is never zeroed out.
                    self._scanner_reliability[_claim] = round(_w, 3)
                else:
                    self._scanner_reliability[_claim] = 1.0

        # ── Adaptive learning: record observation ────────────────────────────
        # Feed confirmed room assignments back into the adaptive store so it
        # can improve over time.  Only record from identified devices (phones
        # with IRK, labelled objects) — random BLE devices at random positions
        # inflate variance and make the fingerprint useless.
        # Also require the vote's share at 0.7 or more (learning_vote_share) and rate-limit to 1 per
        # device per 5 min to keep data compact.  Beyond that, three quality
        # gates (dwell stability, novelty, ground-truth corroboration) keep
        # self-reinforcing or redundant observations out of the fingerprints
        # — see _adaptive_obs_quality_ok.  And nothing is learned of a room the
        # daily location checks find PadSpan often wrong about (_learned_ok).
        _is_identified_device = self.is_identified_object(key)
        if _adaptive_on and confirmed and _learn_share >= 0.7 and _live_ema and _is_identified_device:
            self._adaptive_move(key, confirmed, _t_now,
                                adaptive_flicker_s(vote_window, self.update_interval.total_seconds()))
        if (_adaptive_on and confirmed and _learn_share >= 0.7 and _live_ema and _is_identified_device
                and self._learned_ok(confirmed)):
            try:
                _now_mono = _t_now
                _last = self._adaptive_last_obs.get(key, 0.0)
                if (_now_mono - _last >= 300.0
                        and self._adaptive_obs_quality_ok(key, confirmed, dict(_live_ema), _now_mono)):
                    self._adaptive_last_obs[key] = _now_mono
                    self._adaptive_last_vec[key] = dict(_live_ema)
                    _ad = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
                    if _ad:
                        # Derive floor of confirmed room
                        _conf_floor = None
                        if source_to_floor:
                            for _src, _area in source_to_area.items():
                                if _area == confirmed and _src in (source_to_floor or {}):
                                    _conf_floor = source_to_floor[_src]
                                    break
                        _ad.observe(confirmed, _conf_floor, dict(_live_ema), source_to_area, source_to_floor or {})
                        self._adaptive_saved(_ad)
            except Exception as _obs_err:
                _LOGGER.warning("Adaptive observe error for %s: %s", key[:30], _obs_err, exc_info=True)

        return confirmed

    # ── Position smoothing (α-β constant-velocity filter) ────────────────

    def _ab_smooth_xy(
        self, store: dict[str, tuple], key: str, x: float, y: float
    ) -> tuple[float, float]:
        """Smooth an x/y estimate with a 2D α-β (constant-velocity) filter.

        Replaces the fixed/velocity-gated EMAs: an EMA either lags a walking
        target (~60 s convergence at alpha 0.15 / 0.1 Hz) or freezes
        sub-metre movement entirely (alpha 0.03).  The α-β filter carries a
        velocity state so it follows walking motion yet still damps
        stationary jitter.  Velocity is clamped to a fast walk (2.5 m/s);
        state lives in `store` as (x, y, vx, vy) per object key.
        """
        _dt = max(1.0, self.update_interval.total_seconds())
        st = store.get(key)
        if not st or len(st) < 4:
            store[key] = (x, y, 0.0, 0.0, 0)
            return x, y
        px, py, vx, vy = st[0], st[1], st[2], st[3]
        rejected = st[4] if len(st) > 4 else 0
        pred_x = px + vx * _dt
        pred_y = py + vy * _dt
        rx = x - pred_x
        ry = y - pred_y

        # ── Plausibility gate ────────────────────────────────────────────────
        # This was the one stage of the pipeline with no outlier rejection.
        # RSSI has a Kalman covariance and a silence grace; rooms have to win a
        # vote window. Position accepted HALF of any residual unconditionally
        # (_A below), so a spurious 8 m jump moved the dot 4 m on the spot —
        # and because the same residual drives the velocity term, one bad
        # measurement also handed the dot momentum in the wrong direction and
        # it carried on travelling on the next poll. The 2.5 m/s clamp bounds
        # the velocity STATE; it never bounded the step.
        #
        # A residual implies an apparent speed. Above what the thing being
        # tracked can physically do, that is not evidence of movement — it is
        # evidence the measurement is bad, and the honest response is to coast
        # on the prediction and wait, exactly as the RSSI stage holds a value
        # through a missed poll instead of believing the silence.
        #
        # Bounded stubbornness: a device switched off and carried elsewhere
        # really does teleport, so after _XY_JUMP_TOLERATE consecutive
        # rejections the measurement is accepted and the filter re-seeds there.
        apparent_speed = math.hypot(rx, ry) / _dt
        if apparent_speed > _XY_JUMP_SPEED_MS and rejected < _XY_JUMP_TOLERATE:
            store[key] = (pred_x, pred_y, vx, vy, rejected + 1)
            return pred_x, pred_y
        if apparent_speed > _XY_JUMP_SPEED_MS:
            # Believed at last: re-seed rather than easing toward it, because
            # the velocity state describes a journey that never happened.
            store[key] = (x, y, 0.0, 0.0, 0)
            return x, y

        _A = 0.5   # position gain
        _B = 0.15  # velocity gain
        nx = pred_x + _A * rx
        ny = pred_y + _A * ry
        nvx = vx + (_B / _dt) * rx
        nvy = vy + (_B / _dt) * ry
        _spd = math.hypot(nvx, nvy)
        if _spd > 2.5:
            nvx *= 2.5 / _spd
            nvy *= 2.5 / _spd
        store[key] = (nx, ny, nvx, nvy, 0)
        return nx, ny

    # ── Adaptive observation quality gates ───────────────────────────────

    def _adaptive_saved(self, ad: Any) -> None:
        """One thing more learned: written to disk every 20, not every poll. call_soon_threadsafe because _smooth_room
        runs on the compute-executor thread in single/dedicated CPU mode: async_create_task straight from a thread is
        not allowed."""
        self._adaptive_save_counter += 1
        if self._adaptive_save_counter >= 20:
            self._adaptive_save_counter = 0
            self.hass.loop.call_soon_threadsafe(self.hass.async_create_task, ad.async_save_periodic())

    def _adaptive_move(self, key: str, room: str, now_mono: float, flicker_s: float) -> None:
        """A move between rooms, learned once it has held: the device has been in `room` as long as an observation
        wants (ADAPTIVE_DWELL_S), and came from the last room it stayed in that long, with no more than
        ADAPTIVE_MOVE_GAP_S between leaving one and reaching the other (longer: it was away, not on its way).

        Until 2026-12-14 a move was added beside an observation, at the poll the room changed: the one poll where the
        two minutes an observation wants are never up, so none was added from the day those two minutes came in. A
        device flickering between two rooms never settles, so it never makes the flicker a usual move
        (transition_prior lets one through the velocity gate more easily): shown in another room for less than
        flicker_s (adaptive_flicker_s: from the house's own Room Change Delay) and straight back is counted as that, a
        bounce, which System Critics reads as two rooms mixed up (ws_diagnostics); a minute or two there is somebody's
        errand, and counts as neither. Only polls that heard the device (the caller's _live_ema): one that is away
        stays listed in its last room, and its coming back elsewhere is no move. Nor a poll while a move is held back
        (the caller's _learns_here). Rooms PadSpan is often wrong about count none (_learned_ok); one whose own sensors
        say nobody is there is asked again while the device stays (_room_corroborated: a motion sensor clears once
        somebody sits down)."""
        ad = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
        start = self._room_dwell_start.get(key)
        was = self._adaptive_settled.get(key)
        if was and was[0] == room:
            self._adaptive_settled[key] = (room, now_mono)
            seen = self._adaptive_look.pop(key, None)
            if ad and isinstance(seen, tuple) and now_mono - seen[1] < flicker_s:
                ad.record_bounce(room, seen[0])
                self._stay_did.append("flicker")
                self._adaptive_saved(ad)
            return
        if start and now_mono - start < ADAPTIVE_DWELL_S:
            seen = self._adaptive_look.get(key)
            if was and not (isinstance(seen, tuple) and seen[0] == room):
                self._adaptive_look[key] = (room, now_mono)
            return
        move = was is not None and bool(start) and start - was[1] <= ADAPTIVE_MOVE_GAP_S and bool(ad) \
            and self._learned_ok(was[0]) and self._learned_ok(room)
        if move:
            asked = self._adaptive_look.get(key)
            if isinstance(asked, float) and now_mono - asked < ADAPTIVE_MOVE_ASK_S:
                return
            if self._room_corroborated(room) is False:
                self._adaptive_look[key] = now_mono
                return
            ad.record_transition(was[0], room)
            self._stay_did.append("moved")
            self._adaptive_saved(ad)
        self._adaptive_look.pop(key, None)
        self._adaptive_settled[key] = (room, now_mono)

    def _adaptive_obs_quality_ok(
        self, key: str, room: str, ema: dict[str, float], now_mono: float
    ) -> bool:
        """Quality gates for adaptive-learning observations.

        The adaptive store learns from the system's own confirmed rooms, so
        a wrong-but-confident assignment reinforces itself.  These gates keep
        low-quality observations out of the fingerprints:

        1. Dwell stability — the device must have been in its confirmed room
           for >= 2 min; mid-transition polls pollute fingerprints.  A device
           with no recorded room change (stationary since startup) passes.
        2. Novelty — skip if the RSSI vector is nearly identical to the last
           RECORDED observation; a tag parked on a charger must not collapse
           the room fingerprint to that one spot (the fingerprint EMA window
           is only ~20 samples).
        3. Ground truth — if the room's HA area has motion/occupancy/presence
           sensors, one must corroborate.  Rooms without such sensors record
           as before (no evidence either way is not counted against).
        """
        _dwell_start = self._room_dwell_start.get(key)
        if _dwell_start and now_mono - _dwell_start < ADAPTIVE_DWELL_S:
            return False

        _prev = self._adaptive_last_vec.get(key)
        if _prev and set(_prev) == set(ema) and all(
            abs(ema[s] - _prev[s]) < 2.0 for s in ema
        ):
            return False

        return self._room_corroborated(room) is not False

    def _room_corroborated(self, room: str) -> bool | None:
        """Check for independent HA evidence that a person is in `room`.

        Returns True if a motion/occupancy/presence binary_sensor in the
        room's area is 'on' (or switched off within the last 30 s), False if
        such sensors exist but none corroborate, None if the area has no such
        sensors.  Fails open (None) on registry errors — never block learning
        on lookup problems.  A Ripple switch's or line's motion (ripple.py)
        is not the area's: it may be someone in another room.
        """
        try:
            _area = next(
                (a for a in ar.async_get(self.hass).async_list_areas()
                 if (a.name or "").strip().lower() == room.strip().lower()),
                None,
            )
            if _area is None:
                return None
            _ent_reg = er.async_get(self.hass)
            # Entities assigned to the area directly, plus entities that
            # inherit the area from their device.
            _entity_ids = {
                e.entity_id for e in er.async_entries_for_area(_ent_reg, _area.id)
            }
            for _dev in dr.async_entries_for_area(dr.async_get(self.hass), _area.id):
                for e in er.async_entries_for_device(_ent_reg, _dev.id):
                    if e.area_id is None:
                        _entity_ids.add(e.entity_id)
            _ripple = _ripple_kinds(self.hass)
            _entity_ids = {e for e in _entity_ids if _ripple.get(e) not in _RIPPLE_KEPT_OUT}

            _found_sensor = False
            for _eid in _entity_ids:
                if not _eid.startswith("binary_sensor."):
                    continue
                _state = self.hass.states.get(_eid)
                if _state is None:
                    continue
                if _state.attributes.get("device_class") not in (
                    "motion", "occupancy", "presence",
                ):
                    continue
                _found_sensor = True
                if _state.state == "on":
                    return True
                # Recently cleared counts too — motion sensors switch off
                # while the person is still in the room.
                if _state.state == "off":
                    _age = time.time() - _state.last_changed.timestamp()
                    if _age <= 30.0:
                        return True
            return False if _found_sensor else None
        except Exception as _corr_err:
            _QUIET_COUNTS["presence:room_corroborated"] += 1
            _LOGGER.debug("Corroboration check for %s failed: %s", room, _corr_err)
            return None

    def _learned_ok(self, room: str) -> bool:
        """Whether what adaptive learning made of this room may count, and more be learned of it: not where the daily
        location checks find PadSpan often wrong about the room (location_truth.wrong_rooms), because what was learned
        there was learned from those wrong answers. A room with no checks, or too few, is as it always was."""
        st = self.hass.data.get(DOMAIN, {}).get(DATA_LOCATION_TRUTH)
        return st is None or room not in st.wrong

    def _usual_move(self, from_room: str, to_room: str) -> bool:
        """A move this house makes often (adaptive learning's transition
        counts, kept only while Adaptive learning is on)."""
        if not (self._learned_ok(from_room) and self._learned_ok(to_room)):
            return False
        try:
            _ad = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
            if _ad is None or not hasattr(_ad, "transition_prior"):
                return False
            return float((_ad.transition_prior(from_room, [to_room]) or {}).get(to_room, 0.0)) >= _USUAL_MOVE_SHARE
        except Exception:
            _QUIET_COUNTS["presence:usual_move"] += 1
            return False

    # ── Still things stay (positioning_stay_put), the floor by the house's test (positioning_floor_choice) ──

    def _choice_on(self, setting: str) -> bool:
        try:
            _d = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
            return _d.get(setting) is True
        except Exception:
            _QUIET_COUNTS["presence:choice_setting"] += 1
            return False

    def _room_link(self, a: str | None, b: str | None, seconds: float | None) -> str | None:
        """positioning_room_connections: what a move from a to b is on the house's room-connection graph
        (room_graph.Graph.level: near, divider, far, see), or None: the setting is off, the house's own test has not
        found the graph better (fabric_refresh.py), the links changed since, or the graph knows neither room there.
        The graph is made again when what it is made of changes, by content: the links, which spots judged them (and so
        which of them it reads), the radio model run that judged them (made with the rooms as drawn then), or the rooms'
        centres (a room redrawn, or moved to another floor). With closed_doors_are_walls on too, the doors read shut
        now are walls (_shut_doors), and where one turned the move from near to far, _door_why says so."""
        self._door_why = None
        try:
            from . import room_connections as _rc  # noqa: PLC0415
            # The links the vote reads, cleaned and hashed once a poll, and again only if what they come from changes.
            raw, mk = _rc.usable_key(self.hass)
            memo = self._links_now
            if memo is None or memo[0] is not raw or memo[1] != mk:
                memo = self._links_now = (raw, mk, _rc.usable(self.hass))
            got_links = memo[2]
            if got_links is None:
                return None
            links, sig = got_links
            from . import room_graph as _rg  # noqa: PLC0415
            from .fabric_refresh import radio as _radio  # noqa: PLC0415
            radio = _radio(self.hass)
            key = (sig, (radio.get("connections") or {}).get("by"), radio.get("made"), sorted(self._room_centroids.items()),
                   self._use_metres)
            got = self._room_graph
            if got is None or got[0] != key:
                mdl = self.hass.data.get(DOMAIN, {}).get(DATA_MODEL)
                geometry = dict(mdl.room_geometry_m() or {}) if hasattr(mdl, "room_geometry_m") else None
                g = _rg.Graph(links, {r: (c[0], c[1]) for r, c in self._room_centroids.items()} if self._use_metres else None,
                              geometry)
                got = self._room_graph = (key, g)
            g = got[1]
            shut = self._shut_doors(g, links)
            lvl = g.level(a, b, seconds=seconds, shut=shut)
            if shut and lvl in ("far", "see") and a and b:
                ids = g.shut_between(a, b, shut)
                was = g.level(a, b, seconds=seconds) if ids else None
                if was in ("near", "divider"):
                    self._door_why = (was, ids, shut)
            return lvl
        except Exception:
            _QUIET_COUNTS["presence:room_link"] += 1
            return None

    def door_confirmed(self, eid: str) -> tuple[bool, float, Any] | None:
        """A linked sensor's reading as the walls take it this poll (unflipped, through the 2-poll debounce of
        _resolve_door_attenuation), since when, and its device_class; None: not on a map wall, unreadable this poll, or
        not confirmed."""
        return self._door_read.get(eid)

    def _shut_doors(self, graph: Any, links: list[dict]) -> dict[str, float]:
        """closed_doors_are_walls: the door links read shut now (room_graph.closed_doors), read once a poll for the
        graph in use; {} while it is off."""
        from . import room_connections as _rc  # noqa: PLC0415
        if not _rc.closed_on(self.hass):
            return {}
        got = self._doors_shut
        if got is None or got[0] is not graph:
            sensors = _rc.door_sensors(self.hass, links)
            shut = _rc.closed_doors(self.hass, sensors, self.door_confirmed)
            got = self._doors_shut = (graph, shut)
            # Only the closings still going are remembered: a door opened and shut again is a new closing.
            self._door_turned = {k: kept for k, v in self._door_turned.items()
                                 if (kept := {i: t for i, t in v.items() if shut.get(i) == t})}
            if graph.shared_doors(sensors):
                self._door_did.append("not_alone")
        return got[1]

    def _door_holds(self, a: str, b: str) -> bool:
        """closed_doors_are_walls: whether a shut door is all that makes a move from a to b far (False while it is off)."""
        from . import room_connections as _rc  # noqa: PLC0415
        if not _rc.closed_on(self.hass):
            return False
        self._room_link(a, b, None)
        return self._door_why is not None

    def _door_hold(self, key: str, ids: list[str], shut: dict[str, float]) -> None:
        """A move a shut door held back, once per device, door and closing (for the opt-in report)."""
        if not self.is_identified_object(key):
            return
        mine = self._door_turned.setdefault(key, {})
        for i in ids:
            if mine.get(i) != shut[i]:
                mine[i] = shut[i]
                self._door_did.append("held")

    def _link_hold(self, key: str, room: str, level: str) -> None:
        """A move held back by the graph, once per device and room it was held back from (for the opt-in report)."""
        if level not in ("far", "see") or not self.is_identified_object(key):
            return
        if self._link_held.get(key) != room:
            self._link_did.append(level)
        self._link_held[key] = room

    def _hold_move(self, key: str, by: str) -> None:
        """A rule held this device's move back at this vote (by: a word of MOVE_HOLDS). Every hold says so here, and
        only here, so that whatever learns from the room shown asks one place (_learns_here), and a hold added later
        gets that rule by being a hold. A choice's hold names the hold over the vote's own gate; else the first."""
        if self._move_held.get(key) in (None, _VOTE_GATE):
            self._move_held[key] = by

    def _learns_here(self, key: str) -> bool:
        """Whether this device's room shown may be taken as where it is, to learn from: not while a move of its is held
        back, since then what is heard says another room (adaptive learning's fingerprints, its moves and the count of
        rooms mixed up, the receivers' reliability)."""
        return key not in self._move_held

    def _count_room_links(self) -> None:
        """positioning_room_connections' held-back moves handed to the opt-in report, from the event loop."""
        did, self._link_did = self._link_did, []
        if did:
            from .telemetry import bump  # noqa: PLC0415
            for level in ("far", "see"):
                if level in did:
                    bump(self.hass, f"room_connections:held_{level}", did.count(level))
        # closed_doors_are_walls: the doors are read again next poll; a move a shut door held back, and a day a door
        # tied to a sensor had another way beside it (so shutting it alone never turns a move far).
        self._doors_shut = None
        self._links_now = None      # read again next poll (a room deleted or renamed changes the links in place)
        did, self._door_did = self._door_did, []
        if "held" in did:
            from .telemetry import bump  # noqa: PLC0415
            bump(self.hass, "closed_doors:held", did.count("held"))
        if "not_alone" in did:
            from . import vacuum_import as _vi  # noqa: PLC0415
            _vi.count_event_daily(self.hass, "closed_doors:not_alone")

    def _stayed(self, key: str, what: str) -> None:
        """One more for the report, of the house's own devices only."""
        if self.is_identified_object(key):
            self._stay_did.append(what)

    def _parked_outside_inputs(self, objects: list[dict[str, Any]], pinned: dict[str, Any]) -> tuple[str | None, set[str]]:
        """positioning_parked_outside, for this poll: the house's outdoor area ("" when it has none; None while the
        choice is off, or the areas cannot be read: then nothing is parked) and the keys of this poll's objects the
        owner chose as parked things (Settings parked_things, parked_things.chosen), never a pinned one: a pin is the
        owner's word on where it is."""
        if not self._choice_on("positioning_parked_outside"):
            return None, set()
        try:
            room = outside_area(ar.async_get(self.hass).async_list_areas())
        except Exception:
            _QUIET_COUNTS["presence:parked_outside_areas"] += 1
            return None, set()
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        picks = _parked_things.clean(((st.data if st else None) or {}).get("parked_things"))
        return room, {k for k in _parked_things.chosen(objects, picks) if k not in pinned}

    def _rx_note(self, snap: dict, rpa_map: dict[str, str], excluded: set[str], max_age_s: float, now: float) -> None:
        """positioning_held_readings, once a poll before the devices' smoothing: what each receiver heard this poll, and
        its habit. Heard: a new advert (its time heard is not the one the last poll saw) from any address, at any
        strength, before scanner_min_rssi and every other filter by strength: a receiver that hears only faint devices
        is not taken for quiet. Per receiver: the polls in a row it heard nothing at all (_rx_quiet), the addresses
        heard in its last poll that heard any (_rx_last), the share of polls it heard anything, a mean fading over
        about _RX_HABIT_S with its weight (_rx_rate), so its usual gap is its own over about the last hour (one outage
        of a few minutes in that hour barely moves it, and one long past is forgotten), and which of the polls within
        _HELD_MAX_S it was quiet in (_rx_bits): silent at that poll for longer than its usual gap. Switched off, all
        of it is let go and nothing is read."""
        self._held_on = self._choice_on("positioning_held_readings")
        self._held_for_map, self._held_next = (self._held_next, {}) if self._held_on else ({}, {})
        if not self._held_on:
            self._rx_quiet, self._rx_bits, self._rx_rate, self._rx_last, self._rx_seen, self._rx_at = {}, {}, {}, {}, {}, None
            return
        seen: dict[tuple[str, str], Any] = {}
        heard: dict[str, set[str]] = {}
        for ad in (snap.get("ble") or {}).get("advertisements") or []:
            raw, src, age = str(ad.get("address") or "").upper(), str(ad.get("source") or ""), ad.get("age_s")
            if not raw or not src or src in excluded or (isinstance(age, (int, float)) and age > max_age_s):
                continue
            seen[(raw, src)] = at = ad.get("last_seen")
            if at is None or self._rx_seen.get((raw, src)) != at:
                heard.setdefault(src, set()).add(rpa_map.get(raw, raw))
        self._rx_seen = seen
        step = (now - self._rx_at) if self._rx_at is not None else self.update_interval.total_seconds()
        self._rx_at = now
        a = 1.0 - math.exp(-max(0.0, step) / _RX_HABIT_S)
        mask = (1 << (max(1, round(_HELD_MAX_S / max(1.0, self.update_interval.total_seconds()))) + 1)) - 1
        for s in set(self._rx_rate) | set(heard):
            r, w = self._rx_rate.get(s, (0.0, 0.0))
            self._rx_rate[s] = r, w = (r + a * ((s in heard) - r), w + a * (1.0 - w))
            if s in heard:
                self._rx_quiet[s], self._rx_last[s] = 0, frozenset(heard[s])
            else:
                self._rx_quiet[s] = self._rx_quiet.get(s, 0) + 1
            quiet = s not in heard and self._rx_quiet[s] > 1.0 / max(1e-3, r / w)     # past its usual gap
            self._rx_bits[s] = ((self._rx_bits.get(s, 0) << 1) | quiet) & mask

    def _held_longer(self, key: str, addr: str, ema: dict[str, float], live: dict[str, float],
                     was: tuple[dict[str, float], dict[str, int]] | None) -> tuple[dict[str, int], frozenset[str]]:
        """positioning_held_readings, for one device in _smooth_room once its readings heard this poll are in: (per
        receiver gone quiet, how many polls longer its reading stands; the held reading that stops standing because
        the device is clearly heard elsewhere). ({}, frozenset()) with the switch off: everything as before.

        Gone quiet: the receiver has heard nothing at all, from any device, for longer than its usual gap (_rx_note),
        and in the last poll it heard anything it heard another device too. Its silence is then its own and says
        nothing of this device: no such poll since the receiver last heard the device ages the reading (its polls
        within its usual gap do, as before). A receiver that heard only this device (one with an include list, a house
        with one device on the air) is never quiet for it: its silence is the device's. The bound is _grace's: no
        reading stands past _HELD_MAX_S after its receiver last heard it.
        Clearly heard elsewhere: the receiver the device was loudest at before this poll did not hear it, and one that
        did heard it louder than that held reading by _ROOM_HYST_DB, the room vote's own margin: that one reading, the
        one that placed the device, stops standing (the others say where the device may be going, and stay).

        Measured on one house's recorded night (2026-12-25, 4.2 hours at a 10 s poll, the review's replay): a phone
        lying beside a receiver that reports in bursts was shown on its floor at 52 % of polls with 13.7 floor changes
        an hour; 87 % and 6.1 with the switch; 80 % and 7.6 with the map's part alone, 56 % and 13.7 with the quiet
        receiver's part alone. An earlier form, a quiet receiver's silence frozen, with no habit and no one bound
        (about seven minutes in all), reached 89 % and 5.2, and learned its held readings as heard ones. Every poll a
        quiet receiver heard nothing counted as its own (no habit) gave 87 % and 4.3 against 86 % and 5.2 with it (both
        with the map handed the readings just heard too), at the cost of a receiver that hears a few slow devices,
        whose chance silences would then hold a departure."""
        if was is None:
            return {}, frozenset()
        own = {addr} | {str(a).upper() for a in (self._known_objs.get(key) or {}).get("all_addresses") or () if a}
        more: dict[str, int] = {}
        for s in ema:
            bits = self._rx_bits.get(s, 0) & ((1 << (was[1].get(s, 0) + 1)) - 1)    # since it last heard the device
            if s not in live and bits and self._rx_last.get(s, frozenset()) - own:
                more[s] = bits.bit_count()
        top = max(was[0], key=was[0].__getitem__, default=None)
        ended = (top is not None and top not in live and top in ema
                 and any(v >= ema[top] + _ROOM_HYST_DB for v in live.values()))
        return more, frozenset({top}) if ended else frozenset()

    def _held_after(self, key: str, addr: str, was: tuple[dict[str, float], dict[str, int]], ema: dict[str, float],
                    miss: dict[str, int], grace: Any, grace0: Any, live: dict[str, float], ended: bool,
                    source_to_area: dict[str, str], source_to_floor: dict[str, str]) -> None:
        """positioning_held_readings, for one device after _smooth_room's silence loop. The held readings that stand
        (their receiver did not hear the device this poll), each with its age in polls, for the signal map's next
        reading (_signal_devices): the map takes the same held readings the rest of positioning takes, for as long as
        it takes them. One heard this poll it has from its own packets, as before: handing the map the smoothed value
        of those too cost moves out of a bursting receiver's room (on one house's recorded receivers nine in ten were
        shown within 73 s instead of 65, the slowest after 314 s instead of 197) for no gain on the still phone. Then,
        of the house's own
        devices, the counts (telemetry.HELD_READINGS_WORDS). A hold of the receiver the device was loudest at ends one
        of three ways: heard there again (back), the device moved or was clearly heard elsewhere (elsewhere: a move
        seen), or its time ran out (bound: a move maybe shown late). A held reading decided the floor, or the room:
        this poll's answer would have been another without it: the map's (signal_locator held_decided) where it spoke,
        else the receivers' (_held_changed), without the readings that stand only by a quiet receiver's longer hold."""
        stand = {s: v for s, v in ema.items() if miss.get(s, 0) < grace(s)}
        self._held_next[addr] = {s: (v, miss[s]) for s, v in stand.items() if miss.get(s, 0)}
        if not self.is_identified_object(key):
            return
        before, miss0 = was
        top = max(before, key=before.__getitem__, default=None)
        if top is not None and miss0.get(top, 0) < grace(top):
            if top in live:
                if miss0.get(top, 0):
                    self._stay_did.append("held_back")
            elif ended:
                self._stay_did.append("held_elsewhere")
            elif top not in stand:
                self._stay_did.append("held_bound")
        if self._map_says(key) is not None:
            floor, room = (getattr(self.signal, "held_decided", None) or {}).get(key, (False, False))
        else:
            floor, room = self._held_changed(stand, {s: v for s, v in stand.items() if miss.get(s, 0) < grace0(s)},
                                             source_to_area, source_to_floor)
        if floor or room:
            self._stay_did.append("held_floor" if floor else "held_room")

    def _reading_ages(self, addr: str) -> dict[str, float]:
        """positioning_held_readings: how old each of a device's readings is, in seconds since its receiver last heard
        it (0: this poll), the one count every reader asks (_smooth_room's _miss): a held reading is no measurement."""
        ps = self.update_interval.total_seconds()
        miss = self._silence_miss.get(addr) or {}
        return {s: miss.get(s, 0) * ps for s in self._ema_rssi.get(addr) or {}}

    @staticmethod
    def _held_changed(stand: dict[str, float], bare: dict[str, float], source_to_area: dict[str, str],
                      source_to_floor: dict[str, str]) -> tuple[bool, bool]:
        """Whether the readings that stand and the same without the held ones (bare) say another floor (the loudest two
        a floor, as _select_floor scores them) or another room (the loudest reading's)."""
        def floor(rs: dict[str, float]) -> str | None:
            sc = loudest_two((source_to_floor.get(s, ""), v) for s, v in rs.items())
            return max(sc, key=sc.__getitem__) if sc else None

        def room(rs: dict[str, float]) -> str | None:
            rs = {s: v for s, v in rs.items() if source_to_area.get(s)}
            return source_to_area[max(rs, key=rs.__getitem__)] if rs else None
        if stand == bare:
            return False, False
        return floor(stand) != floor(bare), room(stand) != room(bare)

    def _still_step(self, key: str, readings: dict[str, float], noise: float) -> dict[str, Any]:
        """This device's state (still_watch.py) with this poll's new adverts in it."""
        st = self._still.get(key)
        window = _still_watch.window_polls(self.update_interval.total_seconds())
        if st is None or st["window"] != window:
            st = self._still[key] = _still_watch.fresh(window)
        _still_watch.step(st, readings, noise, self._heard_now)
        return st

    def _still_there(self, key: str, obj: dict, addr_src_rssi: dict[str, dict[str, float]], rpa_map: dict[str, str]) -> bool:
        """Heard again after a gap too short to have been away, and as before it: the gap is no reason to place the
        device afresh. A tag outside that is heard once a minute was placed again each time, from whichever one or two
        receivers heard it first, and changed room with them."""
        if not self._choice_on("positioning_stay_put") or not self._confirmed_room.get(key) or key not in self._prev_present:
            return False
        if obj.get("kind") == "ibeacon":
            addrs = [str(a).upper() for a in obj.get("all_addresses") or []]
        else:
            raw = str(obj.get("current_address") or obj.get("address") or "").upper()
            addrs = [rpa_map.get(raw, raw)]
        now: dict[str, float] = {}
        for a in addrs:
            for src, rssi in (addr_src_rssi.get(a) or {}).items():
                now[src] = max(rssi, now.get(src, rssi))
        same = _still_watch.same_as_before(self._still.get(key), now, _KALMAN_R)
        if same:
            self._stayed(key, "gap_kept")
        return same

    def _room_floor_of(self, room: str | None) -> str:
        """The floor a room is drawn on; "" when it isn't drawn."""
        return next((fl for fl, rooms in self._floor_rooms.items() if room in rooms), "")

    def _judged_floor(self, key: str, src_list: list[tuple[str, float, float, float, str]], sticky: str,
                      still: dict[str, Any] | None, weigh: bool = False) -> str:
        """_select_floor, by what this house's test says to weigh (weigh: _floor_house), and for a device whose signal
        has not changed (still) the floor everything since says together.

        For that one the floor held is the shown room's own. _device_floor follows only rooms with a receiver in them,
        so a device shown in a room without one went on being judged from the floor it was on before.
        """
        if still is not None:
            sticky = self._room_floor_of(self._confirmed_room.get(key)) or sticky
        loud = loudest_two((_sf, _rssi) for _src, _sx, _sy, _rssi, _sf in src_list)
        if is_outdoor_floor(sticky) or is_outdoor_floor(max(loud, key=lambda f: loud[f], default="")):
            if still is not None:
                still["floor"] = ""         # outdoors stays the loudest two's, and its rooms are not kept out
            return self._select_floor(key, src_list, sticky, loud)
        scores = loud_indoors(loud, {*loud, *self._floor_rooms})
        if weigh and self._floor_house is not None:
            house, weights = self._floor_house
            loud = scores = house.scores(scores, {s: r for s, _x, _y, r, _f in src_list}, weights)
        best = self._select_floor(key, src_list, sticky, loud)
        # A gap in the data says nothing about a floor (_select_floor held it).
        if still is not None and len(src_list) >= self._floor_evidence.get(key, 0.0) * _FLOOR_EVIDENCE_FRACTION:
            before = still["floor"] or sticky
            kept = _still_watch.floor(still, scores, sticky, _FLOOR_STICKY_DB + _FLOOR_SWITCH_DB)
            if kept:
                best, scores = kept, _still_watch.means(still)
                if kept != before:
                    self._stayed(key, "corrected")
        if weigh and best in scores:
            self._floor_lead[key] = scores[best] - max((v for f, v in scores.items() if f != best), default=-math.inf)
        return best

    async def _async_house_shape(self, model: Any) -> None:
        """What positions use of the drawn house's shape (house_shape.py), made again when the house's test answered
        anew or what it reads changed. None with every choice off, or none chosen by the test."""
        st = getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
        if model is None or not _house_shape.wanted(st):
            self._shape = self._shape_of = None
            self._shape_abs_z = {}
            return
        cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        radio = (getattr(cal, "data", None) or {}).get("radio") or {}
        # The rooms, their raises, the floors and the stairs are in radio["shape"] (house_shape.Inputs.sig): nothing of
        # them is worked out again here each poll. The receivers' places and heights are compared as they are.
        of = (radio.get("made"), radio.get("shape"), _house_shape.wanted(st), repr(st.get("device_heights")),
              st.get("assumed_device_height_m"), st.get("room_change_delay_s"), self._scanner_positions,
              self._scanner_abs_z)
        if of == self._shape_of:
            return
        self._shape_of = of
        try:
            self._shape = _house_shape.live_of(await _house_shape.async_inputs(self.hass, model), radio)
            self._shape_abs_z = (self._shape.heights.receivers_z(self._scanner_abs_z, self._scanner_positions)
                                 if self._shape is not None and self._shape.heights is not None else {})
        except Exception as err:  # noqa: BLE001 - positions go on as before
            self._shape = None
            self._shape_abs_z = {}
            _quiet_error("presence:house_shape")
            _LOGGER.debug("House shape: %s", err)

    async def _async_floor_house(self, model: Any) -> None:
        """What this house's own test says to weigh a floor by besides its loudest receivers (floor_choice.py), made
        ready in the executor when that test was last made again (fabric_refresh.py). None: the loudest two alone."""
        cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        radio = (getattr(cal, "data", None) or {}).get("radio") or {}
        # Judged with the site positions solve with: with the house's shape while that is used ("shaped").
        floors = _house_shape.floors_answer(radio, _house_shape.in_site(self._shape))
        if model is None or floors.get("use") is not True or not self._choice_on("positioning_floor_choice"):
            self._floor_house = self._floor_house_of = None
            return
        # The wall correction too (positioning_wall_materials, _wall_fix): spatial_site builds the house with it.
        of = (radio.get("made"), hash(repr((model.room_geometry_m(), self._scanner_positions, model.rf_barriers_m(),
                                            self._wall_fix))), self._shape_of)
        if of == self._floor_house_of:
            return
        self._floor_house_of = of
        try:
            from .floor_choice import House  # noqa: PLC0415
            site = self.spatial_site(list(self._scanner_positions), walls=model.rf_barriers_m() or [], shaped=True)
            house = await self.hass.async_add_executor_job(
                House, site, dict(model.room_geometry_m() or {}), list(cal.match_points()), cal.excluded_sources(),
                {s: (f["rssi_1m"], f["n"]) for s, f in self._pl_fits.items()})
            self._floor_house = (house, tuple(floors["weights"])) if house.usable else None
        except Exception as err:  # noqa: BLE001 - the loudest two go on deciding
            self._floor_house = None
            _quiet_error("presence:floor_house")
            _LOGGER.debug("Floor choice: %s", err)

    def _room_floor_setting(self) -> bool:
        """positioning_room_floor: the room's floor decided on its own (robot_beacon_tighten.room_floor_step)."""
        try:
            _d = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
            return _d.get("positioning_room_floor") is True
        except Exception:
            _QUIET_COUNTS["presence:room_floor_setting"] += 1
            return False

    # ── Innermost rooms, outdoor rooms, wall materials (each off by default) ──

    def _read_room_rules(self, model: Any) -> None:
        """This poll's positioning_innermost_room, positioning_outdoor_rooms and positioning_wall_materials, read here
        on the event loop (the object loop may run on the executor). The outdoor rooms are worked out again only when
        the rooms, their meta or the floors change."""
        self._innermost = self._choice_on("positioning_innermost_room")
        rooms: frozenset[str] = frozenset()
        if model is not None and self._choice_on("positioning_outdoor_rooms"):
            try:
                of = repr((model.room_geometry_m(), model.room_meta(), model.floors(), model.floor_base_elevations_m()))
                if self._outdoor_of is None or self._outdoor_of[0] != of:
                    self._outdoor_of = (of, frozenset(model.outdoor_rooms()))
                rooms = self._outdoor_of[1]
            except Exception:
                _quiet_error("presence:outdoor_rooms")
        self._outdoor_rooms = rooms
        if rooms:
            self._rules_did.add("outdoor_on")
        if self._innermost:
            self._rules_did.add("innermost_on")
        try:
            from . import fabric_refresh as _fr, materials as _materials  # noqa: PLC0415
            self._wall_fix = _materials.in_use(self._choice_on("positioning_wall_materials"), _fr.radio(self.hass))
        except Exception:
            _quiet_error("presence:wall_materials")
            self._wall_fix = None
        if self._wall_fix:
            self._rules_did.add("walls_used")

    def _room_at(self, model: Any, x: float, y: float, floor_id: str) -> str:
        """The drawn room a solved place is in: model.beacon_room_from_geometry, the smallest outline holding it where
        outlines overlap while positioning_innermost_room is on (noted when that differs from the first stored)."""
        if not self._innermost:
            return model.beacon_room_from_geometry(x, y, floor_id)
        from .model_store import room_choice  # noqa: PLC0415
        first, inner = room_choice(model.room_geometry_m(), x, y, floor_id)
        if inner != first:
            self._rules_did.add("innermost_decided")
        return inner

    def _is_outdoor_room(self, room: str | None, floor_id: str | None) -> bool:
        """Outdoors for the radio: a room on an Outside floor, or, with positioning_outdoor_rooms on, one of the
        house's outdoor rooms (a deck, a patio)."""
        return is_outdoor_floor(floor_id) or (room in self._outdoor_rooms if room else False)

    def _count_room_rules(self) -> None:
        """The three choices' words (telemetry.ROOM_RULES_EVENTS) and the linked doors' (LINKED_DOOR_EVENTS) for the
        opt-in report, at most once a day each, from the event loop."""
        did, self._rules_did = self._rules_did, set()
        if not did:
            return
        from . import vacuum_import as _vi  # noqa: PLC0415
        if "innermost_on" in did:
            _vi.count_event_daily(self.hass, "room_rules:innermost_on")
        if "innermost_decided" in did:
            _vi.count_event_daily(self.hass, "room_rules:innermost_decided")
        if "outdoor_on" in did:
            _vi.count_event_daily(self.hass, "room_rules:outdoor_on")
        if "outdoor_attributed" in did:
            _vi.count_event_daily(self.hass, "room_rules:outdoor_attributed")
        if "walls_used" in did:
            _vi.count_event_daily(self.hass, "room_rules:walls_used")
        if "door_open_nonmetal" in did:
            _vi.count_event_daily(self.hass, "linked_doors:door_open_nonmetal")
        if "window_open_nonmetal" in did:
            _vi.count_event_daily(self.hass, "linked_doors:window_open_nonmetal")
        if "door_inverted" in did:
            _vi.count_event_daily(self.hass, "linked_doors:door_inverted")
        if "window_inverted" in did:
            _vi.count_event_daily(self.hass, "linked_doors:window_inverted")
        if "door_cover_open" in did:
            _vi.count_event_daily(self.hass, "linked_doors:door_cover_open")
        if "window_cover_open" in did:
            _vi.count_event_daily(self.hass, "linked_doors:window_cover_open")

    def _room_floor_pick(self, key: str, src_list: list[tuple[str, float, float, float, str]], base: str) -> str:
        """The floor a device's room is named on, decided apart from the solve's floor (the deep dig's fix 1).

        Next to an open stairwell the floor above hears the room below louder than that room's own floor does:
        on the owner's house the two loudest receivers in the Entry were both upstairs, on the stairwell's edge,
        so the solve's floor (and with it the room) went upstairs 81-87 % of the time while the x/y was often
        within a metre. Moving the solve to the right floor is no fix: it would then solve on that floor's
        receivers only, and those were 5-8 m away. So the solve keeps its floor and its receivers, and the room
        is looked up on a second floor choice: each floor's single loudest receiver, with a floor taken from
        another only on a clear lead held for two polls, and given back once the lead shrinks.
        """
        from . import robot_beacon_tighten as _rbt  # noqa: PLC0415 — off by default; loaded once it is used
        from . import robot_tighten as _rt  # noqa: PLC0415
        top1: dict[str, float] = {}
        for _src, _sx, _sy, _rssi, _sf in src_list:
            if _sf and (_sf not in top1 or _rssi > top1[_sf]):
                top1[_sf] = _rssi
        prev = self._room_floor_state.get(key)
        fl, st = _rbt.room_floor_step(prev, base, top1, is_outdoor_floor)
        fl = fl or base
        st["apart"] = fl != base
        self._room_floor_state[key] = st
        try:
            _rt.note_room_floor(self.hass, bool(prev and prev.get("floor") and prev.get("floor") != fl),
                                st["apart"] and not (prev or {}).get("apart"))
        except Exception:
            _QUIET_COUNTS["presence:room_floor_count"] += 1
        return fl

    def _tighten_xy(self, model: Any, floor_id: str, x: float, y: float) -> tuple[float, float] | None:
        """A guess moved by the robot's room corrections (robot_tighten.py: on only with its switch, the add-on
        and a batch with an applied room), or None. Never while the databases are suspended."""
        try:
            from . import robot_beacon_tighten as _rbt  # noqa: PLC0415 — off by default; loaded once it is used
            from . import robot_tighten as _rt  # noqa: PLC0415
            a = _rt.active(self.hass)
            if not a or self.suspended:
                return None
            moved = _rbt.shifted(a["shifts"], lambda x_, y_, f_: self._room_at(model, x_, y_, f_),
                                 self._floor_rooms.get(str(floor_id or "main")), str(floor_id or ""),
                                 float(x), float(y))
            if moved is not None:
                _rt.note_applied(self.hass)
            return moved
        except Exception:
            _QUIET_COUNTS["presence:smooth_tighten"] += 1
            return None

    def _placed(self, key: str, pos: dict[str, Any], room: str | None = None, now: float | None = None,
                linked: str | None = None) -> dict[str, Any]:
        """What placed a device, for the words the panel shows (views/placed.js): {"placed_by": "map" (the signal
        map's own answer, signal_locator) | "points" (its calibration points' match) | "receivers" (the solve from
        their places), "floor_split": True where its floor is unsure}. knn_confidence is whichever one's own, so it is
        only a match where "points". "points_split": True where the points and the solve disagree (the first below),
        whatever else is unsure: what the opt-in report counts (telemetry._positioning_now). No entity or screen reads it.

        Unsure where the points and the solve put it on different floors, where the map did not place it. The points
        say another floor only with a match worth something (_KNN_SAYS) and points on the solve's floor too: on a floor
        nobody has calibrated, every match is on another one. Where this house's own test lets the points have their
        say in the floor (_floor_house), they have had it: only a close call is still in doubt.

        Unsure too, with "floor_or": [{"floor_id", "room"}], where `room`, the room it is shown in, is one the signal map
        measured and most of it lies under or over rooms of the next floor that it never did (signal_locator.unmeasured;
        the owner's pick, 2026-12-22): the map can only name a place it measured, so a device in one of those is named
        this room. Each such room only where its floor's receivers hear the device as well as the room's own floor's
        or better, by the loudest two of each (_floor_heard: loudest_two, the score the receivers' floor pick goes by),
        and only where both floors hear it. From its own floor a device is heard best: the other floor's receivers have
        a floor between them and it (signal_map.LAW: 9 dB where nothing else is known). Where they hear it as well, its
        readings no longer say which of the two it is on. How much fainter a floor makes it is what nobody knows of a
        floor the map never measured, so no margin short of the tie is allowed. Measured on one house's week
        (2026-12-22, 51,082 placed minutes, reading by reading): at the tie, 15 of the 16 minutes of a phone in the room
        over the one shown, and 1.6 % of phones' minutes in rooms with nothing above them; the other floor allowed 3 or
        6 dB fainter found no wrong floor more and marked 5 and 18 % of a robovac's minutes. Held (_floor_unsure_hold,
        now: this poll's time), and never while it cannot be said (_floor_unsure_on).
        Never for a robovac's beacon shown on the floor its link names (`linked`, _linked_floors): the link says which
        floor the robovac cleans.

        The room and its floor stay as they are; this says what else they may be. room None: a pinned beacon's, which
        is where the owner put it."""
        if pos is self._map_says(key):
            out: dict[str, Any] = {"placed_by": "map"}
        else:
            knn, spatial = self._knn_position.get(key), self._spatial_position.get(key)
            out = {"placed_by": "points" if pos is knn else "receivers"}
            a, b = (knn or {}).get("floor_id"), (spatial or {}).get("floor_id")
            if a and b and a != b and float((knn or {}).get("confidence") or 0.0) >= _KNN_SAYS:
                cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
                sure = self._floor_house is not None and self._floor_lead.get(key, 0.0) >= _FLOOR_STICKY_DB + _FLOOR_SWITCH_DB
                if cal is not None and b in cal.point_floors() and not sure:
                    out["floor_split"] = out["points_split"] = True
        if not self._floor_unsure_on():
            self._floor_unsure.pop(key, None)
            return out
        alts, own = self.signal.unmeasured(room), self._room_floor_of(room)
        heard = self._floor_heard.get(key) or {}
        tie = [a for a in alts if heard.get(a["floor_id"], -math.inf) >= heard[own]] \
            if own in heard and own != linked else []
        if shown := self._floor_unsure_hold(key, room, tie, time.monotonic() if now is None else now):
            out["floor_split"], out["floor_or"] = True, [dict(a) for a in shown]
        return out

    def _floor_unsure_on(self) -> bool:
        """Whether "Floor unsure" where the map never measured can be said (_placed): the signal map has a map, and the
        databases are not suspended (its own answer is silent then: signal_locator.rest)."""
        return getattr(getattr(self, "signal", None), "map", None) is not None and not self.suspended

    def _floor_unsure_hold(self, key: str, room: str | None, tie: list[dict[str, str]],
                           now: float) -> list[dict[str, str]]:
        """What "Floor unsure" shows for a device after this poll (_placed): on once the other floor's receivers have
        heard it as well as its own floor's (tie: the rooms they have, this poll) poll after poll for
        _FLOOR_UNSURE_ON_S, in one room; gone at the first poll without it _FLOOR_UNSURE_OFF_S or more after the last
        one with it. A poll with it ends it only where that poll never came (nothing placed the device then): one poll
        later still, it starts over. So it holds at every poll interval: polled once a minute, it shows at the second
        poll; polled 30 to 59 s apart, one poll without it does not end it. Shown in another room, it starts over.
        Each time it comes or goes for one of the house's own devices is counted (_floor_unsure_flips, the opt-in
        report)."""
        st = self._floor_unsure.get(key)
        was = bool(st and st["shown"])
        gone = _FLOOR_UNSURE_OFF_S + (self.update_interval.total_seconds() if tie else 0.0)
        if st is not None and (st["room"] != room or now - st["last"] >= gone):
            st = None                                   # another room, or so long without it: from the start
        if tie:
            since = now if st is None or st["since"] is None else st["since"]
            shown = tie if (st is not None and st["shown"]) or now - since >= _FLOOR_UNSURE_ON_S else None
            st = self._floor_unsure[key] = {"room": room, "since": since, "last": now, "shown": shown}
        elif st is not None:
            st["since"] = None                          # broken: what is shown stays until _OFF_S after the last
        else:
            self._floor_unsure.pop(key, None)
        if was != bool(st and st["shown"]) and self.is_identified_object(key):
            self._floor_unsure_flips += 1
        return (st["shown"] or []) if st is not None else []

    def _linked_floors(self, objects: list[dict[str, Any]]) -> dict[str, str]:
        """{key: floor_id} — each linked robovac's beacon among this poll's objects and the floor its link names
        (robot_fleet.beacon_floors), its object found as positions find a robovac's tag (device_heights.find)."""
        try:
            from .robot_fleet import beacon_floors  # noqa: PLC0415
            tags = beacon_floors(self.hass)
            if not tags:
                return {}
            from .device_heights import find  # noqa: PLC0415
            objs = {str(o["key"]): o for o in objects if isinstance(o, dict) and o.get("key")}
            return {got[0]: floor for tag, floor in tags.items() if (got := find(objs, tag)) is not None}
        except Exception:
            _QUIET_COUNTS["presence:linked_floors"] += 1
            return {}

    def _shown_place(self, key: str) -> dict[str, Any] | None:
        """The place a device is shown at this poll: the signal map's where it speaks, else the receivers' solve
        (real-time geometry) before k-NN's (calibration that may be stale), or k-NN's first where Pick the better method
        found it better in this house. Of those, only one on the floor this poll held a settled device on
        (positioning_stay_put: _floor_held), the floor its room was kept on: the floor is decided once, and the room and
        the place both follow it, so a map or a fingerprint sure of another floor never puts its spot under a room it
        is not on. With nothing held (stay put off, or the device not settled), as it always was."""
        held = self._floor_held.get(key)
        knn, spatial = self._knn_position.get(key), self._spatial_position.get(key)
        order = (self._map_says(key), *((knn, spatial) if self._prefer_knn_now() else (spatial, knn)))
        return next((p for p in order if p and (not held or p.get("floor_id") == held)), None)

    def _map_says(self, key: str) -> dict[str, Any] | None:
        """This poll's answer of the signal map for a device, where it has one that stands (signal_locator.speaks)."""
        signal = getattr(self, "signal", None)
        return signal.now.get(key) if signal is not None else None

    def _signal_devices(self, objects: list[dict], addr_src_rssi: dict[str, dict[str, float]], pinned: dict,
                        rpa_map: dict[str, str]) -> dict[str, tuple[set[str], dict[str, float]]]:
        """The house's own devices heard in this poll, for the signal map: {key: (its addresses, this poll's reading)}.
        The addresses as they are on the air, to listen to; the reading is filed under a resolved phone's own name
        (rpa_map). Without the receivers' adjustments (scanner_offsets): the map and every packet are as heard."""
        adjust = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}).get("scanner_offsets") or {}
        out: dict[str, tuple[set[str], dict[str, float]]] = {}
        for obj in objects:
            key = str(obj.get("key") or "")
            if not key or key in pinned or obj.get("kind") not in ("ble", "private_ble", "ibeacon") \
                    or not obj_is_identified(self._known_objs.get(key) or obj):
                continue
            adrs = {str(a).upper() for a in (obj.get("all_addresses") or ()) if a} if obj.get("kind") == "ibeacon" \
                else {str(obj.get("current_address") or obj.get("address") or "").upper()} - {""}
            one: dict[str, float] = {}
            for a in adrs:
                for src, rssi in (addr_src_rssi.get(rpa_map.get(a, a)) or {}).items():
                    one[src] = max(rssi - float(adjust.get(src) or 0.0), one.get(src, -200.0))
            if adrs and (one or key in self.signal.now):
                out[key] = (adrs, one)
                if self._held_on:       # positioning_held_readings: and what stood after the last poll (_held_after)
                    _sa = key if obj.get("kind") == "ibeacon" else rpa_map.get(next(iter(adrs)), next(iter(adrs)))
                    _held = self._held_for_map.get(_sa, {})
                    _ps = self.update_interval.total_seconds()
                    out[key] = (adrs, one, {s: (v - float(adjust.get(s) or 0.0), (n + 1) * _ps)
                                            for s, (v, n) in _held.items()})
        return out

    def _prefer_knn_now(self) -> bool:
        """positioning_pick_better is on and the held-out test chose k-NN."""
        if self._preferred_method != "knn":
            return False
        try:
            _d = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
            return _d.get("positioning_pick_better") is True
        except Exception:
            _QUIET_COUNTS["presence:prefer_knn_now"] += 1
            return False

    def _corroborated_cached(self, room: str) -> bool | None:
        """_room_corroborated, looked up at most every 5 s per room — fusion
        asks for several rooms per device per poll."""
        now = time.monotonic()
        hit = self._corr_cache.get(room)
        if hit is not None and now - hit[0] < 5.0:
            return hit[1]
        val = self._room_corroborated(room)
        self._corr_cache[room] = (now, val)
        return val

    def _fusion_nudge(self, candidate: str, confirmed: str | None,
                      room_scores: dict[str, float]) -> str:
        """positioning_sensor_fusion: break a near-tie between rooms the radios
        already hear, HMM-style — a motion/occupancy/presence sensor on in a
        room counts for it, sensors there that all say empty count against,
        and a move this device has never made from its room (the learned
        transition prior, adaptive_store.transition_prior) counts against.

        Only rooms whose strongest scanner is within _FUSION_MARGIN_DB of the
        candidate's can win, and only by a strictly better score, so a room
        with no BLE evidence is never chosen and an even score keeps the
        candidate."""
        ref = room_scores.get(candidate)
        if ref is None:
            ref = max(room_scores.values())
        close = [r for r, v in room_scores.items() if v >= ref - _FUSION_MARGIN_DB]
        if candidate not in close:
            close.append(candidate)
        if len(close) < 2:
            return candidate
        prior: dict[str, float] = {}
        if confirmed and all(map(self._learned_ok, (confirmed, *close))):   # the prior weighs the rooms against each other
            try:
                _ad = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)
                if _ad is not None and hasattr(_ad, "transition_prior"):
                    prior = _ad.transition_prior(confirmed, close) or {}
            except Exception:
                _QUIET_COUNTS["presence:fusion_nudge"] += 1
                prior = {}

        def _score(r: str) -> float:
            sc = 0.0
            corr = self._corroborated_cached(r)
            if corr is True:
                sc += 1.0
            elif corr is False:
                sc -= 1.0
            if prior and r != confirmed:
                p = float(prior.get(r, 0.0))
                sc += 0.5 * p if p > 0 else -0.5
            return sc

        scores = {r: _score(r) for r in close}
        best = max(close, key=lambda r: (scores[r], r == candidate))
        return best if scores[best] > scores[candidate] else candidate

    # ── Held-out accuracy (heldout.py) ───────────────────────────────────

    def heldout_compute(self) -> dict[str, Any] | None:
        """Score k-NN and the spatial solve on calibration spots they have
        not seen. Read-only on calibration data."""
        job = self._heldout_job()
        return job() if job else None

    def _heldout_job(self):
        """Everything the held-out run reads, copied here on the event loop;
        the returned call only touches those copies, so it is safe on an
        executor thread. None when there is nothing to score."""
        from functools import partial  # noqa: PLC0415
        from . import heldout as _ho  # noqa: PLC0415
        dom = self.hass.data.get(DOMAIN, {})
        cal = dom.get(DATA_CALIBRATION)
        if cal is None:
            return None
        pts = list((getattr(cal, "data", None) or {}).get("points") or [])
        if not pts:
            return None
        model = dom.get(DATA_MODEL)
        # The rooms copied here, on the event loop: the run reads only the copy,
        # never the live fabric from the executor thread.
        room_at = None
        if model is not None and hasattr(model, "room_geometry_m"):
            try:
                import copy as _copy  # noqa: PLC0415
                from .model_store import room_from_geometry  # noqa: PLC0415
                room_at = partial(room_from_geometry, _copy.deepcopy(model.room_geometry_m()))
                if self._innermost:      # positioning_innermost_room: as the live guess names rooms
                    room_at = partial(room_at, innermost=True)
            except Exception:
                _quiet_error("presence:heldout_job_rooms")
                room_at = None
        site = self.spatial_site(set(self._pl_fits), shaped=True) if self._scanner_positions else None
        try:
            excluded = cal.excluded_sources()
        except Exception:
            _quiet_error("presence:heldout_job_excluded")
            excluded = frozenset()
        return partial(_ho.evaluate, pts, excluded=excluded, room_at=room_at, site=site,
                       source_area=dict(self._last_source_to_area))

    def spatial_site(self, fit_sources, walls: list[dict] | None = None, shaped: bool = False, learned: bool = True):
        """The solver's own inputs as heldout.SpatialSite, copied here on the event loop. walls: the fabric's as drawn
        (no door's state on them, for a model made from readings of any day); else the walls as they stand now. Either
        way with each class's proven correction while positioning_wall_materials is on (materials.py), as live
        positions use them; learned=False: walls given are left exactly as drawn (fabric_refresh learns from those).
        shaped: with what positions use of the house's shape (house_shape.py: the floors' holes, the heights), as
        live positions are solved; without it, as the house's own test starts from."""
        from . import heldout as _ho  # noqa: PLC0415
        try:
            _d = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
            ref = float(_d.get("ref_power", DEFAULT_REF_POWER))
            n_exp = float(_d.get("path_loss_exp", DEFAULT_PATH_LOSS_EXP))
            dev_h = max(0.0, min(3.0, float(_d.get("assumed_device_height_m", 1.0))))
        except Exception:
            _quiet_error("presence:heldout_job_settings")
            ref, n_exp, dev_h = DEFAULT_REF_POWER, DEFAULT_PATH_LOSS_EXP, 1.0
        barriers = list(self._rf_barriers) if walls is None else [
            {"points": [(float(p[0]), float(p[1])) for p in b.get("points_m") or ()],
             "attenuation_dbm": float(b.get("attenuation_dbm", 6)), "floor_id": str(b.get("floor_id", "")),
             "material": str(b.get("material", "custom"))}
            for b in walls if len(b.get("points_m") or ()) >= 2]
        if walls is not None and learned and self._wall_fix:
            from . import materials as _materials  # noqa: PLC0415
            barriers = _materials.corrected(barriers, self._wall_fix)
        site = _ho.SpatialSite(
            positions=dict(self._scanner_positions), fit_sources=set(fit_sources),
            ref=ref, n_exp=n_exp, stack_idx=dict(self._floor_stack_idx),
            abs_z=dict(self._scanner_abs_z), floor_bases=dict(self._floor_bases), heights=dict(self._scanner_heights),
            dev_h=dev_h, barriers=barriers, max_range_m=self._max_range_m,
            kind=_ho.model_kind(self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)),
        )
        return _house_shape.shaped(site, self._shape) if shaped else site

    async def async_heldout(self, max_age_s: float = 600.0) -> dict[str, Any] | None:
        """The held-out result, recomputed in the executor when older than
        max_age_s. One run at a time; a caller during a run gets the last.
        A run that fails or finds nothing waits out max_age_s too, so it is
        not retried every poll."""
        if (self._heldout_mono and time.monotonic() - self._heldout_mono < max_age_s) \
                or self._heldout_running:
            return self._heldout
        self._heldout_running = True
        seq = self._heldout_want
        try:
            cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            walk = self._walk_awaiting_after(cal)
            job = self._heldout_job()
            res = await self.hass.async_add_executor_job(job) if job else None
            from . import heldout as _ho  # noqa: PLC0415
            self._heldout = res
            self._heldout_seq = seq
            self._preferred_method = _ho.next_preferred(self._preferred_method, res)
            # The first score with the last walk in, kept beside the one from
            # before it, so the report's up/same/down is the walk's own.
            if walk is not None and res and cal.data.get("room_walk") is walk:
                walk["after"] = {"knn": {"rooms_right_pc": (res.get("knn") or {}).get("rooms_right_pc")}}
                await cal.store.async_save(cal.data)
        except Exception as _ho_err:
            _quiet_error("presence:heldout")
            _LOGGER.debug("Held-out accuracy failed: %s", _ho_err)
        finally:
            self._heldout_mono = time.monotonic()
            self._heldout_running = False
            if self._heldout_again:
                self._heldout_again = False
                self.hass.async_create_task(self.async_heldout(0.0))
        return self._heldout

    @staticmethod
    def _walk_awaiting_after(cal) -> dict[str, Any] | None:
        """The last saved walk's record (ws_calibration room_walk_save) while
        it has no "after" yet and its points are in, so a run reading them
        scores it; None otherwise."""
        data = getattr(cal, "data", None) or {}
        rw = data.get("room_walk")
        if not isinstance(rw, dict) or "after" in rw or not rw.get("walk_id"):
            return None
        wid = rw["walk_id"]
        return rw if any(p.get("walk_id") == wid for p in data.get("points") or []) else None

    def heldout_rerun(self) -> int:
        """A re-test for a calibration change: now, or straight after the
        run in progress (which read the points from before). Returns the
        stamp ("seq") the result covering the change will carry."""
        self._heldout_want += 1
        if self._heldout_running:
            self._heldout_again = True
        else:
            self.hass.async_create_task(self.async_heldout(0.0))
        return self._heldout_want

    def heldout_cached(self, max_age_s: float = 600.0) -> dict[str, Any] | None:
        """The last held-out result straight away, with its age in seconds.
        Older than max_age_s (or none yet) starts a recompute in the
        background for the next ask; the caller never waits for one."""
        now = time.monotonic()
        if not self._heldout_running and (
                not self._heldout_mono or now - self._heldout_mono >= max_age_s):
            self.hass.async_create_task(self.async_heldout(max_age_s))
        if self._heldout is None:
            return None
        out = {**self._heldout, "age_s": int(now - self._heldout_mono)}
        if self._heldout_want:      # only once a re-test was asked for
            out["seq"] = self._heldout_seq
        return out

    def _maybe_refresh_heldout(self) -> None:
        """Hourly, and only while something uses the result: Pick the better
        method (positioning_pick_better) or the opt-in report. Neither on,
        nothing runs."""
        try:
            _d = (getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
            if not (_d.get("positioning_pick_better") is True or _d.get("telemetry_enabled") is True):
                return
            if self._heldout_running or (self._heldout_mono
                                         and time.monotonic() - self._heldout_mono < 3600.0):
                return
            self.hass.async_create_task(self.async_heldout(3600.0))
        except Exception:
            _QUIET_COUNTS["presence:maybe_refresh_heldout"] += 1
            pass

    # ── Door/window barrier attenuation (IDEA_DOOR_WINDOW_BARRIERS.md step 4) ──

    def _resolve_door_attenuation(self) -> None:
        """Override a linked door/window barrier's live attenuation, whatever
        it is made of (a low-E glass slider costs more than a steel door).

        Closed leaves the barrier's authored (material) attenuation_dbm
        alone; open drops it to ~0. Resolved here, once, server-side, so the
        solver and the client-side what-if preview — which only ever reads
        attenuation_dbm — stay correct automatically. An unlinked barrier is
        untouched, unconditionally.

        Debounced across 2 consecutive polls: each linked sensor is read once
        a poll, and a change must be read twice in a row before it's applied,
        so a flapping sensor can't jitter the solver right at a transition.
        The debounce is the sensor's own reading; every wall linked to it then
        takes the confirmed reading its own way (materials.as_read), so walls
        sharing a sensor change together, a flipped one and a plain one alike.

        Open is materials.opening_open, the panel's own meaning: a sensor
        marked as reading backwards (the barrier's invert_state) is read the
        right way round, and a cover (a garage door opener) is open while any
        part of it is or it moves. Before 2026-12-21 the server read only
        "on"/"off" and never flipped: a door so marked counted open while
        shut and shut while open, and one linked to a cover never opened; and
        the debounce was stepped once per wall, so a second wall on a sensor
        changed a poll early and a flipped wall and a plain one on one sensor
        never changed at all. Each day a reading made a difference is noted
        for the opt-in report (LINKED_DOOR_WORDS).
        """
        from . import materials as _materials  # noqa: PLC0415
        confirmed: dict[str, bool | None] = {}
        changed: dict[str, Any] = {}
        for _bar in self._rf_barriers:
            _eid = _bar.get("linked_entity_id")
            if not isinstance(_eid, str) or not _eid or _eid in confirmed:
                continue
            confirmed[_eid] = None
            try:
                _state = self.hass.states.get(_eid)
                if _state is None:
                    continue
                _pos = (_state.attributes or {}).get("current_position") if str(_eid).startswith("cover.") else None
                _reading = _materials.opening_open(_eid, _state.state, _pos)
                if _reading is None:
                    continue
                _prev, _count, _confirmed = self._door_debounce.get(
                    _eid, (None, 0, None)
                )
                _count = _count + 1 if _reading == _prev else 1
                if _count >= 2:
                    _confirmed = _reading
                self._door_debounce[_eid] = (_reading, _count, _confirmed)
                confirmed[_eid] = _confirmed
                changed[_eid] = (getattr(_state, "last_changed", None), (_state.attributes or {}).get("device_class"),
                                 _reading)
            except Exception as _door_err:
                _QUIET_COUNTS["presence:resolve_door_attenuation"] += 1
                _LOGGER.debug("Door attenuation resolve for %s failed: %s", _eid, _door_err)
        # The confirmed readings for closed_doors_are_walls, each with when it began: the state's last_changed when the
        # reading now confirmed came in, moved on to the state's newest last_changed whenever this poll's own reading is
        # the confirmed one (a quick pass through a door, opened and shut between two polls and so never confirmed
        # open, is a new closing), and kept only while another reading waits to be confirmed.
        _read: dict[str, tuple[bool, float, Any]] = {}
        for _eid, _confirmed in confirmed.items():
            if _confirmed is None:
                continue
            _lc, _dc, _raw = changed.get(_eid) or (None, None, None)
            _lc_ts = _lc.timestamp() if isinstance(_lc, datetime) else None
            _was = self._door_read.get(_eid)
            if _was is not None and _was[0] == _confirmed:
                _since = max(_was[1], _lc_ts) if _raw == _confirmed and _lc_ts is not None else _was[1]
            else:
                _since = _lc_ts if _lc_ts is not None else time.time()
            _read[_eid] = (_confirmed, _since, _dc if isinstance(_dc, str) else None)
        self._door_read = _read
        self._doors_shut = None             # the doors are read again from these...
        self._links_now = None              # ...with the links read again too
        for _bar in self._rf_barriers:
            _eid = _bar.get("linked_entity_id")
            _confirmed = confirmed.get(_eid) if isinstance(_eid, str) else None
            if _confirmed is None:
                continue
            _cover = str(_eid).startswith("cover.")
            _inv = _bar.get("invert_state") is True
            _kind = "window" if _materials.barrier_kind(_bar) == "window" else "door"
            if _inv and not _cover:
                self._rules_did.add(f"{_kind}_inverted")
            if _materials.as_read(_eid, _confirmed, _inv):
                # attenuation_dbm is a float here: the walls were built with float() above.
                if _bar["attenuation_dbm"] > 0.0 and _materials.wall_class(_bar.get("material")) != "metal":
                    self._rules_did.add(f"{_kind}_open_nonmetal")
                _bar["attenuation_dbm"] = 0.0
                if _cover:
                    self._rules_did.add(f"{_kind}_cover_open")

    # ── Object state cleanup ─────────────────────────────────────────────

    def _evict_object(self, key: str) -> None:
        """Remove all cached state for a single object key.

        Called when an object has been stale longer than _STALE_EVICT_S, or
        explicitly via clear_object_state().  Cleans up Kalman, vote, k-NN,
        confidence, and alert state to prevent unbounded memory growth.
        """
        self._known_objs.pop(key, None)
        self._quiet_keys.discard(key)
        self._room_before_gap.pop(key, None)
        self._room_gap_mono.pop(key, None)
        self._room_alert_held.pop(key, None)
        self._room_alert_reported.pop(key, None)
        self._pin_rooms.pop(key, None)      # rebuilt every poll from the pins
        # Out of its device group (rebuilt every poll, but not before the
        # next one, and an unlabelled key is its own group).
        self._prev_groups.pop(key, None)
        for _g, _ks in list(self._prev_groups.items()):
            if key in _ks:
                _ks.remove(key)
                if not _ks:
                    del self._prev_groups[_g]
        self._last_seen.pop(key, None)
        self._away_miss.pop(key, None)
        self._room_votes.pop(key, None)
        self._confirmed_room.pop(key, None)
        self._room_confidence.pop(key, None)
        self._rssi_margin_confidence.pop(key, None)
        self._room_unsure.pop(key, None)
        self._unsure_run.pop(key, None)
        self._clear_run.pop(key, None)
        self._link_held.pop(key, None)
        self._door_turned.pop(key, None)
        self._knn_position.pop(key, None)
        self._smooth_xy.pop(key, None)
        self._spatial_position.pop(key, None)
        self._spatial_smooth_xy.pop(key, None)
        self._beacon_autocal_last.pop(key, None)
        self._beacon_autocal_buf.pop(key, None)
        self._adaptive_last_obs.pop(key, None)
        self._adaptive_last_vec.pop(key, None)
        self._adaptive_settled.pop(key, None)
        self._adaptive_look.pop(key, None)
        self._last_room_change_mono.pop(key, None)
        self._room_dwell_start.pop(key, None)
        self._floor_dwell_start.pop(key, None)
        self._device_floor.pop(key, None)
        self._room_floor_state.pop(key, None)
        self._solve_floor.pop(key, None)
        self._still.pop(key, None)
        self._floor_lead.pop(key, None)
        self._floor_held.pop(key, None)
        self._floor_heard.pop(key, None)
        self._floor_unsure.pop(key, None)
        self._stairs_state.pop(key, None)
        self._move_held.pop(key, None)
        # Cooldowns are kept per alert type ("<key>:room/arrive/depart").
        self._alert_last_sent.pop(key, None)
        for _sfx in ("room", "arrive", "depart"):
            self._alert_last_sent.pop(f"{key}:{_sfx}", None)
        self._last_candidate.pop(key, None)
        self._spatial_debug.pop(key, None)
        self._floor_evidence.pop(key, None)
        self._outside_by_cov.pop(key, None)
        self._coverage_hist.pop(key, None)
        self._parked_now.discard(key)
        self._parked_out.pop(key, None)
        # Per-object state is not always a dict. This one is a list, and a
        # removed object left in it is reported as failing forever.
        if key in self._object_failures:
            self._object_failures = [k for k in self._object_failures if k != key]
        self._ema_rssi.pop(key, None)
        self._kalman_p.pop(key, None)
        self._silence_miss.pop(key, None)
        self._advert_gap.pop(key, None)
        self._held_for_map.pop(key, None)       # positioning_held_readings: what the map was handed
        self._held_next.pop(key, None)
        # Kalman state for ble/private_ble is keyed by (RPA-resolved) address,
        # not the object key — pop that too or a returning device resurrects
        # its pre-departure RSSI and transient devices leak state forever.
        _addr = self._kalman_addr_key.pop(key, None)
        if _addr and _addr != key:
            self._ema_rssi.pop(_addr, None)
            self._kalman_p.pop(_addr, None)
            self._silence_miss.pop(_addr, None)
            self._advert_gap.pop(_addr, None)
            self._held_for_map.pop(_addr, None)
            self._held_next.pop(_addr, None)

    def _rekey_kalman_state(self, key: str, smooth_addr: str) -> None:
        """Point an object's Kalman state at ``smooth_addr``, dropping any orphan.

        The RSSI smoothing dicts are keyed by (RPA-resolved) address, not object
        key, so ``_kalman_addr_key`` records the current mapping.  When the
        mapping changes — the RPA resolver flaps, or a rotation is seen before
        the resolver has it and falls back to the raw MAC — the superseded
        address's entries are unreachable: `_evict_object` only ever pops the
        *current* mapping, so they would leak for the process lifetime, one per
        change.  Drop them here; the state re-seeds on the next poll.
        """
        prev_addr = self._kalman_addr_key.get(key)
        if prev_addr and prev_addr not in (smooth_addr, key):
            self._ema_rssi.pop(prev_addr, None)
            self._kalman_p.pop(prev_addr, None)
            self._silence_miss.pop(prev_addr, None)
            self._advert_gap.pop(prev_addr, None)
        self._kalman_addr_key[key] = smooth_addr

    def _source_distances_m(self, source_rssi: dict[str, float], obj: dict) -> dict[str, float]:
        """Per-scanner distance estimate (metres) from Kalman-smoothed RSSI.

        Display-only — the spatial solver's own multilateration in
        _update_positions is the position of record. This mirrors that
        solver's per-scanner fit selection (self._pl_fits, else the tag's
        own measured power, else the global setting) so a ring drawn for
        a scanner here uses the same number the solve itself would have,
        without touching the solver's WLS/IDW loop to get it.
        """
        if not source_rssi:
            return {}
        _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        _sd = (_st.data if _st else {}) or {}
        _ref = float(_sd.get("ref_power", DEFAULT_REF_POWER))
        _n_exp = float(_sd.get("path_loss_exp", DEFAULT_PATH_LOSS_EXP))
        _tag_ref = None
        _tp = obj.get("tx_power")
        if _tp is not None:
            try:
                _tpf = float(_tp)
            except (TypeError, ValueError):
                _tpf = None
            if _tpf is not None and -90.0 <= _tpf <= -30.0:
                _tag_ref = _tpf
        out: dict[str, float] = {}
        for src, rssi in source_rssi.items():
            fit = self._pl_fits.get(src)
            if fit:
                ref_s = float(fit.get("rssi_1m", _ref))
                n_s = float(fit.get("n", _n_exp))
            else:
                ref_s = _tag_ref if _tag_ref is not None else _ref
                n_s = _n_exp
            out[src] = round(max(0.0, 10 ** ((ref_s - rssi) / (10.0 * n_s))), 1)
        return out

    def held_room(self, key: str, hold_s: float) -> str:
        """The room a device had before a short signal gap cleared it, while
        that gap is under hold_s seconds old; "" otherwise.

        Display only (hold_last_room_s): it reads the state the re-entry
        reset already keeps and changes none of it.
        """
        if not hold_s or hold_s <= 0:
            return ""
        room = self._confirmed_room.get(key) or self._room_before_gap.get(key)
        since = self._room_gap_mono.get(key)
        if not room or since is None or key not in self._room_before_gap:
            return ""
        return room if time.monotonic() - since < hold_s else ""

    def room_reason(self, key: str) -> dict[str, Any]:
        """Why a device is in its room, from what the last poll already
        recorded (the room_reason_attribute setting). Reads, never writes."""
        reason: dict[str, Any] = {}
        confirmed = self._confirmed_room.get(key)
        votes = self._room_votes.get(key)
        if votes is not None:
            window = votes.maxlen or len(votes) or 1
            needed = window // 2 + 1
            counts: dict[str, int] = {}
            for v in votes:
                if v:
                    counts[v] = counts.get(v, 0) + 1
            reason["votes_won"] = counts.get(confirmed, 0) if confirmed else 0
            reason["votes_needed"] = needed
            reason["vote_window"] = window
            # A room with enough votes that is still not the confirmed one:
            # the anti-teleport gate wants more evidence first.
            top = max(counts, key=lambda r: counts[r]) if counts else None
            reason["gate_active"] = bool(confirmed and top and top != confirmed
                                         and counts[top] >= needed)
        cand = self._last_candidate.get(key) or {}
        # The RSSI path kept the current room although another room read
        # stronger: the current-room bias held it.
        reason["current_room_bias"] = bool(
            cand.get("source") == "rssi" and confirmed
            and cand.get("candidate") == confirmed
            and cand.get("rssi_best") and cand.get("rssi_best") != confirmed)
        if cand.get("source"):
            reason["source"] = cand["source"]
        dbg = self._spatial_debug.get(key)
        if dbg:
            reason["positioning"] = dbg
        return reason

    def is_identified_object(self, key: str) -> bool:
        """Whether the engine treats this object as someone's — a labelled
        object, an identified one, or a phone resolved through an IRK.

        The one test for it. Adaptive learning gates on it so strangers'
        phones at random positions never reach the fingerprints, and the
        usage report gates its positioning counters on it for the same
        reason: an ungated "objects positioned" is a count of the
        neighbourhood, not of the house.
        """
        return obj_is_identified(self._known_objs.get(key) or {})

    def clear_object_state(self, key: str) -> None:
        """Public API: clear all coordinator state for an object.

        Called when a beacon is removed from beacon tune or an object
        is unfollowed — ensures the object won't linger as stale.
        """
        self._evict_object(key)
        # Also try uppercase variant (keys may differ in case)
        ku = key.upper()
        if ku != key:
            self._evict_object(ku)
        _LOGGER.debug("Cleared coordinator state for %s", key)

    # ── PadSpan automations ─────────────────────────────────────────────────

    async def _run_automations(
        self, arrived: set[str], departed: set[str], result: dict[str, Any], now: float,
        members: dict[str, set[str]] | None = None,
    ) -> None:
        """Fire HA events and execute PadSpan automation rules for arrive/depart.

        arrived/departed hold one key per device; members maps it to all of
        that device's keys (a label on two keys), so an alert saved under
        either key and a rule naming either key still match."""
        members = members or {}
        # Build key→label lookup
        _obj_store = self.hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
        _key_labels: dict[str, str] = {}
        for k, obj in result.items():
            lbl = obj.get("user_label") or ""
            if lbl:
                _key_labels[k] = lbl
        if _obj_store:
            for k, entry in _obj_store.all().items():
                if isinstance(entry, dict) and entry.get("label"):
                    _key_labels[str(k)] = entry["label"]

        # ── Fire HA events for labelled arrive/depart ────────────────────
        # Counted for the opt-in report too (how often tagged devices come and
        # go — a flapping one shows as a count far above its owner's day).
        from .telemetry import bump as _bump  # noqa: PLC0415
        # These events can be used as triggers in HA automations.  Only
        # labelled (user-tagged) devices fire: every rotating-MAC rotation in
        # a busy BLE environment registers as a "new" unlabelled arrival, and
        # firing those flooded the event bus until subscribers hit HA's
        # 4096-pending-message limit and were disconnected.  PadSpan's own
        # automation rules below match on the raw arrived/departed sets, so
        # rules keyed to an unlabelled device still run.
        for key in arrived:
            label = _key_labels.get(key, "")
            if not label:
                continue
            label = device_words(self.hass, key, label)     # a name on the bus: never a phone's key
            room = (result.get(key) or {}).get("room", "")
            self.hass.bus.async_fire("padspan_device_arrived", {
                "device_key": key, "label": label, "room": room,
            })
            _bump(self.hass, "tagged_arrived")
            _LOGGER.info("Device arrived: %s (%s) in %s", label, key[:30], room)
        for key in departed:
            label = _key_labels.get(key, "")
            if not label:
                continue
            label = device_words(self.hass, key, label)     # a name on the bus: never a phone's key
            self.hass.bus.async_fire("padspan_device_departed", {
                "device_key": key, "label": label,
            })
            _bump(self.hass, "tagged_departed")
            _LOGGER.info("Device departed: %s (%s)", label, key[:30])

        # ── Fire follow-alerts for arrive/depart ─────────────────────────
        # The _arrived/_departed sets were already computed for the HA bus
        # events above; this reuses the SAME sets and the SAME labelled-only
        # filter (an unlabelled rotating-MAC "arrival" is noise, not
        # something worth an email) rather than a second pass. Direct
        # extension of the existing on_room_change alert pipeline
        # (alert_store.py's config, _send_follow_notify's dispatch) — same
        # email/notify_service config, just two more trigger conditions
        # next to on_room_change.
        from .const import DATA_ALERTS
        alert_store = self.hass.data.get(DOMAIN, {}).get(DATA_ALERTS)
        if alert_store:
            for key, event, suffix in (
                *((k, "arrive", "arrive") for k in arrived),
                *((k, "depart", "depart") for k in departed),
            ):
                label = _key_labels.get(key, "")
                if not label:
                    continue
                try:
                    cfg = None
                    for _mk in [key, *sorted(members.get(key, set()) - {key})]:
                        cfg = self._alert_config(alert_store, _mk, result)
                        if cfg:
                            break
                    if not cfg or not cfg.get(f"on_{event}"):
                        continue
                    if (now - self._alert_last_sent.get(f"{key}:{suffix}", 0.0)) < 60:
                        continue
                    label = device_words(self.hass, key, label)     # the alert's words: never a phone's key
                    word = "arrived" if event == "arrive" else "left"
                    if event == "arrive":
                        room = (result.get(key) or {}).get("room", "")
                        message = f"{label} {word}" + (f" ({room})" if room else "")
                    else:
                        message = f"{label} {word}"
                    sent = await self._send_follow_notify(
                        key, cfg, f"PadSpan: {label} {word}", message, now, suffix,
                    )
                    if sent:
                        _LOGGER.info("Follow %s alert sent for %s", event, label)
                except Exception as err:
                    _LOGGER.warning("Follow %s alert failed for %s: %s", event, key, err)

        # ── Execute PadSpan automation rules ─────────────────────────────
        try:
            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            rules = (_st.data if _st else {}).get("padspan_automations") or []
        except Exception:
            _QUIET_COUNTS["presence:run_automations"] += 1
            return
        if not rules:
            return

        for rule in rules:
            if not isinstance(rule, dict) or not rule.get("enabled", True):
                continue
            trigger = rule.get("trigger")  # "arrive" or "depart"
            device_key = rule.get("device_key", "")
            device_label = rule.get("device_label", "")
            action = rule.get("action", "")  # "turn_on" or "turn_off"
            entity_id = rule.get("entity_id", "")
            if not trigger or not entity_id or not action:
                continue

            # Match by key or label
            _matched_keys: set[str] = set()
            if device_key:
                _matched_keys.add(device_key)
            if device_label:
                for k, lbl in _key_labels.items():
                    if lbl.upper() == device_label.upper():
                        _matched_keys.add(k)

            # Check trigger (against every key of each device that came or went)
            _arrived_all = set().union(*(members.get(k, {k}) for k in arrived)) if arrived else set()
            _departed_all = set().union(*(members.get(k, {k}) for k in departed)) if departed else set()
            _fire = False
            if trigger == "arrive" and _matched_keys & _arrived_all:
                _fire = True
            elif trigger == "depart" and _matched_keys & _departed_all:
                _fire = True

            if _fire:
                parts = entity_id.split(".", 1)
                # Defense in depth: ws_settings.py already rejects any rule
                # outside turn_on/turn_off on light/switch/scene/script at
                # save time (Phase 2i security audit, 2026-09-19 — this call
                # previously had NO allowlist of its own, so a rule stored
                # before that fix, or one that somehow bypassed it, could
                # call any domain/service pair unattended — lock.unlock,
                # alarm_control_panel.alarm_disarm — with no human
                # confirmation). Checked again here, at the one place that
                # actually fires the service, rather than trusted from
                # storage.
                if (
                    len(parts) == 2
                    and action in ("turn_on", "turn_off")
                    and parts[0] in ("light", "switch", "scene", "script")
                ):
                    try:
                        # A power team's wall dimmer or bulb is switched as its team, a WLED
                        # light PadSpan runs with its remembered look (power_team.async_switch).
                        from .power_team import async_switch  # noqa: PLC0415
                        entity_id = await async_switch(self.hass, entity_id, action == "turn_on", source="presence")
                        svc_domain = entity_id.split(".", 1)[0]
                        _LOGGER.info(
                            "PadSpan automation: %s %s → %s.%s(%s)",
                            trigger, device_label or device_key,
                            svc_domain, action, entity_id,
                        )
                    except Exception as _svc_err:
                        _LOGGER.warning(
                            "PadSpan automation failed: %s → %s",
                            rule, _svc_err,
                        )

    # ── Beacon auto-calibration ────────────────────────────────────────────

    def _auto_points_on(self) -> bool:
        """Whether PadSpan takes calibration points by itself from pinned beacons here: Beacon Tune's Auto-Cal and
        nothing else, for both paths below. Off is off: Adaptive Learning, on, used to take them all the same. A
        setting that can't be read takes none. The points already there are never this switch's to touch.
        And none while the house's choice is not made yet (beacon_auto_by "": settings from before 0.38.353 whose
        points have not been looked at, settings_store.auto_points_stamp): the switch then still stands as the old
        version had it, and one point taken meanwhile would make the house's choice "kept" for good. Whatever order a
        start's loads come in, or if calibration could not be read, no point is taken that the house had not chosen.
        The rule is settings_store.auto_points_state, which Beacon Tune's switch shows, so it never reads ON while
        nothing is taken."""
        from .settings_store import auto_points_state  # noqa: PLC0415
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        return auto_points_state(getattr(st, "data", None)) == "on"

    def _autocal_room(self, pin: dict, live_obj: dict | None) -> str:
        """A pin's room for an auto point: kept only when the live pass applied it.

        The live pass applies a pin's room only when it is a real room (legacy
        pins hold a device label there); anything else would put a phantom
        room into k-NN's room vote. Both auto-calibration paths use this.
        """
        if pin.get("room") == (live_obj or {}).get("room"):
            return pin.get("room", "")
        if pin.get("room"):
            # The opt-in report (#149): a pin's room kept off an auto point.
            from .telemetry import bump  # noqa: PLC0415
            bump(self.hass, "autocal_pin_room_dropped")
        return ""

    async def _inject_beacon_calibration(
        self, now: float, pinned: dict[str, dict], result: dict[str, Any],
        addr_src_rssi: dict[str, dict[str, float]] | None = None,
        rpa_map: dict[str, str] | None = None,
    ) -> None:
        """Auto-inject calibration points from pinned beacons — as fingerprints.

        A pinned beacon is a continuous calibration source: its position is
        known, so what the scanners hear from it is a fingerprint of that
        spot. It used to inject one Kalman value per scanner every ten
        minutes — including scanners that were only DECAYING toward silence —
        so every auto point arrived with one sample per source, failed the
        store's sample gate, and was kept as a single strongest reading
        flagged undersampled. Four hundred such points on the reference
        house, fifty of them "-95 dBm from one scanner = Bedroom Closet":
        one-scanner fingerprints that k-NN matched on any faint reading, and
        the attractor that dragged a parked vehicle into that closet.

        Now: raw samples accumulate per scanner between injections, from the
        advertisements actually heard this poll; a point is written when at
        least two scanners each have MIN_SCANNER_SAMPLES fresh samples — the
        smallest vector that can prefer one place over another, the same
        rule the live k-NN query applies to itself.
        """
        if not self._auto_points_on():
            self._beacon_autocal_buf.clear()       # nothing gathered before the press is used after it
            return

        cal_store = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if not cal_store:
            return

        from .calibration_store import MIN_SCANNER_SAMPLES  # noqa: PLC0415
        _AUTOCAL_INTERVAL = 600.0  # 10 minutes between injections per beacon
        _MIN_SOURCES = _KNN_MIN_LIVE_SCANNERS
        _BUF_CAP = 60              # samples kept per scanner between injections

        addr_src_rssi = addr_src_rssi or {}
        rpa_map = rpa_map or {}
        for key, pin in pinned.items():
            obj = result.get(key)
            if not obj or obj.get("_stale"):
                continue
            # Accumulate this poll's RAW readings for the beacon's addresses.
            buf = self._beacon_autocal_buf.setdefault(key, {})
            addrs = [str(a).upper() for a in (obj.get("all_addresses") or [])] or [str(obj.get("address") or "").upper()]
            for a in addrs:
                a = rpa_map.get(a, a)
                for src, rssi in (addr_src_rssi.get(a) or {}).items():
                    if isinstance(rssi, (int, float)):
                        lst = buf.setdefault(src, [])
                        lst.append(float(rssi))
                        if len(lst) > _BUF_CAP:
                            del lst[: len(lst) - _BUF_CAP]
            # Rate limit: at most 1 injection per beacon per 10 minutes
            last_ts = self._beacon_autocal_last.get(key, 0.0)
            if now - last_ts < _AUTOCAL_INTERVAL:
                continue
            ready = {src: lst for src, lst in buf.items() if len(lst) >= MIN_SCANNER_SAMPLES}
            if len(ready) < _MIN_SOURCES:
                continue    # not a fingerprint yet; keep accumulating
            self._beacon_autocal_last[key] = now
            self._beacon_autocal_buf[key] = {}
            try:
                await cal_store.async_add_point({
                    "map_id": "",
                    "x_frac": 0.5,
                    "y_frac": 0.5,
                    "x_m": pin.get("x_m"),
                    "y_m": pin.get("y_m"),
                    "floor_id": pin.get("floor_id", ""),
                    "room": self._autocal_room(pin, obj),
                    "label": f"[auto] {obj.get('user_label') or key}",
                    "device_id": key,
                    "duration_s": 10,
                    "scanner_readings": [
                        {"source": src, "rssi_samples": list(samples)}
                        for src, samples in ready.items()
                    ],
                }, auto_cap=50)      # the beacon's oldest [auto] points over 50 go in the same save
            except Exception:
                _QUIET_COUNTS["presence:beacon_cal_add_point"] += 1
                _LOGGER.debug("Beacon auto-cal injection failed for %s", key)

    async def inject_immediate_calibration(
        self, beacons: list[dict], map_id: str, floor_id: str, room_bounds: dict
    ) -> int:
        """Inject calibration points for beacons with live RSSI.

        Uses fabric beacon positions (metres) when available.
        Falls back to map fracs from beacon dict.

        Only a real fingerprint goes in: the raw samples the auto-calibration
        has buffered, with the same per-scanner and scanner-count minimums.
        One smoothed reading per scanner was saved as one scanner's single
        reading — the auto point AUTOCAL_HYGIENE deletes — on every map save
        that carried beacons (Restore from backup, migration Revert).
        """
        if not self._auto_points_on():
            return 0
        cal_store = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if not cal_store:
            return 0
        _model = self.hass.data.get(DOMAIN, {}).get(DATA_MODEL)
        from .calibration_store import MIN_SCANNER_SAMPLES  # noqa: PLC0415

        injected = 0
        now = time.monotonic()
        for bk in beacons:
            key = bk.get("key", "")
            if not key:
                continue
            ready = {src: list(lst) for src, lst in (self._beacon_autocal_buf.get(key) or {}).items()
                     if len(lst) >= MIN_SCANNER_SAMPLES}
            if len(ready) < _KNN_MIN_LIVE_SCANNERS:
                continue
            _pt: dict[str, Any] = {
                "floor_id": floor_id,
                "label": f"[auto] {(self._known_objs.get(key) or {}).get('user_label') or key}",
                "device_id": key,
                "duration_s": 10,
                "scanner_readings": [
                    {"source": src, "rssi_samples": samples}
                    for src, samples in ready.items()
                ],
            }
            # Fabric beacon position (metres, primary)
            _fb = (_model.beacon_positions_m().get(key) or {}) if _model else {}
            # The pin's room, checked against the last poll's live object as
            # the periodic pass checks it (legacy pins hold a device label).
            _room = self._autocal_room(_fb, (self.data or {}).get(key))
            if _fb and _fb.get("x_m") is not None:
                _pt["x_m"] = _fb["x_m"]
                _pt["y_m"] = _fb["y_m"]
                _pt["room"] = _room
                _pt["x_frac"] = 0.5
                _pt["y_frac"] = 0.5
                _pt["map_id"] = ""
            elif bk.get("x") is not None:
                _pt["map_id"] = map_id
                _pt["x_frac"] = float(bk.get("x", 0))
                _pt["y_frac"] = float(bk.get("y", 0))
                _pt["room"] = _room
            else:
                continue
            self._beacon_autocal_last[key] = now
            self._beacon_autocal_buf[key] = {}
            try:
                await cal_store.async_add_point(_pt, auto_cap=50)   # trimmed in the same save
                injected += 1
            except Exception:
                _quiet_error("presence:immediate_cal_add_point")
                _LOGGER.debug("Immediate beacon cal injection failed for %s", key)
        return injected

    # ── Follow-alert processing ────────────────────────────────────────────

    async def _process_room_alerts(
        self, now: float, result: dict[str, Any],
        changes: list[tuple[str, str | None, str]] | None = None,
    ) -> None:
        """Send notifications for room changes based on Follow tab alert configs.

        Supports both legacy HA notify services (notify.{name}) and the newer
        entity-based notify (notify.send_message with entity_id), to the
        alert's chosen recipients only (alert_recipients.recipients).
        Rate-limited to one alert per device per 60 seconds.
        """
        from .const import DOMAIN, DATA_ALERTS

        alert_store = self.hass.data.get(DOMAIN, {}).get(DATA_ALERTS)
        if not alert_store:
            return

        for key, old_room, new_room in (changes if changes is not None else self._pending_room_changes):
            # A first confirmation (no room before it — after every restart,
            # or after the re-entry reset) is not a move: it sent "moved from
            # unknown to Kitchen" for every followed device on each restart.
            if not old_room:
                continue
            try:
                cfg = self._alert_config(alert_store, key, result)
                if not cfg:
                    continue
                # A room change with neither an address nor a target was never
                # sent, and still is not (its fields stay as saved: alert_recipients);
                # a phone picked as the notify target needs no email.
                if not (cfg.get("email") or "").strip() and not cfg.get("notify_service"):
                    continue
                if not cfg.get("on_room_change"):
                    continue

                # Check watch_rooms filter (empty list = alert on all rooms), read through its type
                from .alert_recipients import watch_rooms as _watch_rooms  # noqa: PLC0415
                watch = _watch_rooms(cfg)
                if watch and new_room not in watch:
                    continue

                # A change is still held from the cooldown (Hall -> Kitchen,
                # never sent): this one is told from the room last reported,
                # as the held one would have been. Back in that room, there
                # is nothing to tell. It was sent with the poll's own "from",
                # so Kitchen -> Hall, back inside the cooldown, and Kitchen ->
                # Hall again read "moved from Kitchen to Hall" twice running.
                if key in self._room_alert_held:
                    _reported = self._room_alert_reported.get(key)
                    if _reported:
                        if new_room == _reported:
                            self._room_alert_held.pop(key, None)
                            continue
                        old_room = _reported

                # Rate limit: 60s cooldown per device. Read under the key
                # _send_follow_notify writes ("<key>:room"); this read the bare
                # key, which nothing writes, so room changes were never throttled.
                last = self._alert_last_sent.get(f"{key}:room", 0.0)
                if now - last < 60:
                    # Held, not dropped: sent when the cooldown ends if the
                    # device is still away from the room last reported.
                    _LOGGER.debug("Alert throttled for %s (%.0fs since last)", key, now - last)
                    self._room_alert_held[key] = new_room
                    continue

                # Get display label
                obj = result.get(key) or self._known_objs.get(key) or {}
                # Words that go to the alert's places: never a phone's key (entity_identity.device_words).
                label = device_words(self.hass, key, obj.get("user_label") or obj.get("name") or key)

                message = f"{label} moved from {old_room or 'unknown'} to {new_room}"
                sent = await self._send_follow_notify(
                    key, cfg, f"PadSpan: {label} moved", message, now, "room",
                )
                if sent:
                    self._room_alert_reported[key] = new_room
                    self._room_alert_held.pop(key, None)
                    _LOGGER.info("Follow alert sent for %s: %s → %s", label, old_room, new_room)
                else:
                    _LOGGER.warning("Follow alert: all send attempts failed for %s", label)
            except Exception as err:
                _LOGGER.warning("Follow alert failed for %s: %s", key, err)

    async def _flush_held_room_alerts(self, now: float, result: dict[str, Any]) -> None:
        """Room alerts the 60 s cooldown held: once it has passed, sent from
        the room last reported to where the device is then (Kitchen -> Hall
        -> Bedroom 20 s apart reported Hall and never Bedroom)."""
        changes = []
        for key, held in list(self._room_alert_held.items()):
            if now - self._alert_last_sent.get(f"{key}:room", 0.0) < 60:
                continue
            self._room_alert_held.pop(key, None)
            cur = (result.get(key) or {}).get("room") or held
            reported = self._room_alert_reported.get(key)
            if cur and reported and cur != reported:
                changes.append((key, reported, cur))
        if changes:
            await self._process_room_alerts(now, result, changes)

    def _alert_config(self, alert_store: Any, key: str, result: dict[str, Any]) -> dict[str, Any] | None:
        """The Follow alert config for this object. Follow saves it under the
        object's address as the panel showed it; the object key is prefixed
        ("ble:AA:..", "irk:.."), and an IRK phone's address rotates — so its
        alerts stopped at the first rotation (~15 min). Tried: the key, the
        current address, every address the object has used (all_addresses,
        which keeps the one it was saved under), then a config whose stored
        padspan_id or key matches the object's identity."""
        cfg = alert_store.get_config(key)
        if cfg:
            return cfg
        obj = result.get(key) or self._known_objs.get(key) or {}
        for a in [obj.get("address"), *(obj.get("all_addresses") or [])]:
            if a:
                cfg = alert_store.get_config(str(a)) or alert_store.get_config(str(a).upper())
                if cfg:
                    return cfg
        pid, cid = obj.get("padspan_id"), obj.get("canonical_id")
        for k, c in (getattr(alert_store, "data", None) or {}).items():
            if isinstance(c, dict) and ((pid and c.get("padspan_id") == pid) or (cid and k == cid)):
                return c
        return None

    def _maybe_yesterday_home(self) -> None:
        """Start the morning message when it is due (yesterday_due), in its
        own task so the poll never waits on Traceback's files."""
        try:
            st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            data = (st.data if st else None) or {}
            if data.get("yesterday_home_enabled") is not True:
                return
            task = getattr(self, "_yesterday_task", None)
            if task is not None and not task.done():
                return
            day = yesterday_due(self.hass, data, time.time())
            if day:
                rooms = sorted({str(r) for r in self._last_source_to_area.values() if r})
                self._yesterday_task = self.hass.async_create_task(
                    async_send_yesterday_home(self.hass, day, rooms))
        except Exception:  # noqa: BLE001 — never stops the poll
            _quiet_error("presence:yesterday_home")

    async def _send_follow_notify(
        self, key: str, cfg: dict[str, Any], title: str, message: str,
        now: float, cooldown_suffix: str,
    ) -> bool:
        """Send one Follow-alert notification — the shared dispatch logic
        _process_room_alerts (on_room_change) and _run_automations
        (on_arrive/on_depart) both call, so the three alert types can never
        disagree about how a notification actually gets sent, or drift
        apart as one is fixed and the other forgotten. It sends through
        async_send_follow_alert, as Follow's Test button does, to the alert's
        places (alert_recipients.async_send_alert) and to nobody else.
        Returns whether one took it. cooldown_suffix keys the 60s per-device throttle
        by ALERT TYPE, not just device — a room-change alert and an arrival
        alert commonly fire in the same poll for a newly-arrived device,
        and sharing one cooldown key would let the first silently eat the
        second.
        """
        # A tag lent to a guest: its stay sends its own notices (guest_tags.py).
        try:
            from .guest_tags import key_in_active_session  # noqa: PLC0415
            if key_in_active_session(self.hass, key):
                return False
        except Exception:  # noqa: BLE001
            _quiet_error("presence:follow_notify_guest")
            pass
        from .alert_link import follow_page  # noqa: PLC0415
        from .alert_recipients import async_send_alert, send_way  # noqa: PLC0415
        # Read before the send (async_send_alert decides by it), counted after it: counting never touches a send.
        try:
            way = send_way(self.hass, cfg)
        except Exception:  # noqa: BLE001 — not counted, still sent
            _quiet_error("presence:alert_send_way")
            way = None
        sent = False
        for target, address, label, err in await async_send_alert(
                self.hass, cfg, title, message, link=follow_page(self.hass, key)):
            if err is not None:
                _LOGGER.warning("Follow alert not sent via %s: %s", target or "an address", err)
            sent = sent or bool(label)
        if sent:
            self._alert_last_sent[f"{key}:{cooldown_suffix}"] = now
        # The opt-in report's view of Follow alerts (0.38.108-110 fixed where
        # they go and when they fire): one count per alert, sent or not; and
        # which way it went (ALERT_SENT_EVENTS), real alerts only, never a Test.
        try:
            from .telemetry import bump  # noqa: PLC0415
            if sent:
                bump(self.hass, "follow_alert_sent")
            else:
                bump(self.hass, "follow_alert_failed")
            if way:
                bump(self.hass, f"alert_sent:{way}")
        except Exception:  # noqa: BLE001 — counts, after the send
            _quiet_error("presence:alert_sent_count")
        return sent

    def clear_scanner(self, source: str) -> int:
        """Remove a scanner from all devices' Kalman filter state.

        Called when a scanner is removed or reset.  Without this, stale RSSI
        entries for the removed scanner would decay slowly via the silence
        mechanism, potentially biasing room scores during that window.
        Returns the number of device entries that were cleaned.
        """
        cleared = 0
        # Copy-on-write, never indexing after a check: in cpu_mode single or
        # dedicated the object loop works on these dicts on the compute
        # executor while Radio Reset runs this on the event loop, and a
        # popped address raised KeyError (or a deleted source broke the
        # loop's iteration of that device).
        for addr in list(self._ema_rssi):
            ema = self._ema_rssi.get(addr)
            if not ema or source not in ema:
                continue
            cleared += 1
            rest = {k: v for k, v in ema.items() if k != source}
            if rest:
                self._ema_rssi[addr] = rest
                kp = self._kalman_p.get(addr)
                if kp and source in kp:
                    self._kalman_p[addr] = {k: v for k, v in kp.items() if k != source}
            else:
                self._ema_rssi.pop(addr, None)
                self._kalman_p.pop(addr, None)
        for addr in list(self._silence_miss):
            sm = self._silence_miss.get(addr)
            if not sm or source not in sm:
                continue
            rest = {k: v for k, v in sm.items() if k != source}
            if rest:
                self._silence_miss[addr] = rest
            else:
                self._silence_miss.pop(addr, None)
        for addr in list(self._advert_gap):
            gp = self._advert_gap.get(addr)
            if not gp or source not in gp:
                continue
            rest = {k: v for k, v in gp.items() if k != source}
            if rest:
                self._advert_gap[addr] = rest
            else:
                self._advert_gap.pop(addr, None)
        return cleared

    async def _record_movement(self, result: dict[str, Any]) -> None:
        """Persist room transitions to the movement history store.

        Movement history powers the Follow tab's movement log and the
        Manage → History view.  Each transition is recorded with a timestamp,
        the object's display label, and the old/new room names.
        """
        from .const import DOMAIN, DATA_MOVEMENT, DATA_OBJECTS, DATA_DEVICE_REGISTRY
        try:
            mv_store = self.hass.data.get(DOMAIN, {}).get(DATA_MOVEMENT)
            if not mv_store:
                return
            obj_store = self.hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
            dev_reg = self.hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
            for key, old_room, new_room in self._pending_room_changes:
                label = None
                pid = None
                if dev_reg:
                    pid = dev_reg.resolve(key)
                    if pid:
                        label = dev_reg.get_label(pid)
                if not label and obj_store:
                    label = obj_store.get_label(key)
                await mv_store.record(key, old_room, new_room, label=label, padspan_id=pid)
        except Exception as err:
            _QUIET_COUNTS["presence:record_movement"] += 1
            _LOGGER.debug("Movement recording failed: %s", err)
