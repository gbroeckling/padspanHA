# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Atlas sidebar panel, RUN as the custom element it is.

docs/PHASE2_STRATEGIC_REVIEW.md gap 4.2 (as corrected): tests/js/render_smoke.mjs
calls every view's render(ctx), but lights_panel.js is not a view — it is a
stateful customElement with a lifecycle (constructor → hass setter → _boot →
connectedCallback → _render → _poll), and nothing ever instantiated it. A
ReferenceError anywhere on that path — an import that lost a name in a
refactor is all it takes — shipped as a blank sidebar panel with a green
suite. tests/js/lights_panel_lifecycle.mjs boots the real module against a
fake hass across tiers and presentation modes, clicks every row and button,
and drives every entity through the panel's own toggle path.

Skipped (not failed) when node is unavailable.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "lights_panel_lifecycle.mjs"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


@pytest.fixture(scope="module")
def result() -> dict:
    # timeout: only a guard against a hang. About 9 s alone on the developer's PC, many times
    # that on a machine busy with the whole suite (-n auto).
    res = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True,
                         encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_the_panel_boots_renders_and_polls_in_every_scenario(result) -> None:
    assert not result["failures"], json.dumps(result["failures"][:6], indent=2)


def test_the_harness_actually_drew_the_house(result) -> None:
    assert len(result["scenarios"]) >= 6, result["scenarios"]
    for s in result["scenarios"]:
        assert s["svg"], f"{s['name']}: no isometric map was drawn"
        assert s["rows"] >= 19, f"{s['name']}: the index lost rows ({s['rows']})"
        assert s["svcCalls"] > 0, f"{s['name']}: no toggle ever reached hass.callService — the harness is not exercising the action path"


def test_the_panel_draws_the_outdoor_weather_only_when_it_should(result) -> None:
    """Atlas outdoor weather through the panel's own settings read and host:
    pouring outside draws the overlay (animated on Pro, still on the free
    map); before the weather settings exist, nothing."""
    got = {s["name"]: s.get("weather") for s in result["scenarios"]}
    assert got["pro, pouring outside"] == "animated", got
    assert got["free tier, snowing outside"] == "still", got
    assert all(v is None for k, v in got.items() if "outside" not in k), got


def test_a_motion_sensor_back_from_a_blip_redraws_quiet(result) -> None:
    """Live 2026-09-27: a sensor back "off" from a 29 s offline blip pulsed,
    then wore the 6-hour ring. The sidebar subscribes to
    padspan_ha/motion_reconnects itself, and the push redraws it quiet."""
    b = result["blip"]
    assert b["subscribed"] == {"type": "padspan_ha/motion_reconnects"}, b
    assert b["pulseBefore"], f"the harness must first show the false pulse: {b}"
    assert not b["pulseAfter"] and not b["ringAfter"], b


def test_the_subscription_survives_an_ha_restart(result) -> None:
    """The wall kiosk: HA restarts, the frontend reconnects on the SAME
    Connection before PadSpan has registered padspan_ha/motion_reconnects, and
    the library's own re-subscribe is refused (unknown_command) and dropped.
    The panel must subscribe again once PadSpan is up, exactly once, and let
    go of it (and its "ready" listener) on disconnect."""
    r = result["restart"]
    assert r["liveBefore"] == 1, r
    assert r["liveWhileLoading"] == 0, f"the harness must refuse while PadSpan loads: {r}"
    assert r["liveAfter"] == 1, f"not subscribed (or subscribed twice) after the restart: {r}"
    assert r["delivered"], f"a push after the restart never reached the panel: {r}"
    assert r["liveAfterDisconnect"] == 0 and r["readyListenersAfterDisconnect"] == 0, r
    # When each temperature sensor last reported (sensor_reports.py) is kept the same way, and lands in the state.
    assert r["reportsLiveBefore"] == 1 and r["reportsLiveAfter"] == 1 and r["reportsDelivered"], r


def test_a_page_holds_one_sensor_reports_subscription_however_many_views_want_it(result) -> None:
    """Review B1: the Overview (the panel with the Atlas embedded) held two, and the server computes per subscriber.
    One between them, both fed, gone once both let go."""
    sh = result["shared"]
    assert sh == {"live": 1, "bothFed": True, "liveOneLeft": 1, "liveNone": 0}, sh


def test_another_devices_save_reads_the_house_again_on_an_open_atlas(result) -> None:
    """2026-12-28: the iPhone app saved a scan's furniture at 21:41 and the wall kept the old house until it was
    reloaded the next afternoon. The Atlas page holds one padspan_ha/house_rev subscription (house_rev.py), kept across a
    restart: the revision it opened with reads nothing, nor the same one again; a burst of saves reads the model once;
    after a restart the new start's revision reads it again, and the page has what another device saved. Gone with
    the page. Subscribed before the boot's first read, so a save landing between the two is heard."""
    h = result["houseLive"]
    assert h == {"subscribedBeforeReads": True, "live": 1, "readsFirst": 0, "readsSame": 0, "readsBurst": 1, "liveAfterRestart": 1, "readsRestart": 2,
                 "drawnAfterChange": True, "liveAfterDisconnect": 0, "listenersAfterDisconnect": 0}, h


def test_both_panels_subscribe_through_keep_subscribed() -> None:
    """panel.js (Mapping) has the same subscription and is too heavy to boot
    here; it must use the same restart-proof helper the test above runs, never
    a bare subscribeMessage (whose library re-subscribe is lost to an early
    unknown_command)."""
    for name in ("panel.js", "lights_panel.js"):
        src = (_WWW / name).read_text(encoding="utf-8")
        assert "keepSubscribed(hass.connection," in src and "padspan_ha/motion_reconnects" in src, name
        assert 'sharedSubscription(hass.connection, { type: "padspan_ha/sensor_reports" }' in src.replace("type:\"", "type: \""), name
        assert 'sharedSubscription(hass.connection, { type: "padspan_ha/house_rev" }, HOUSE_LIVE.sawPush)' in src.replace("type:\"", "type: \""), name
        assert "subscribeMessage(" not in src, f"{name} subscribes without keepSubscribed"


def test_the_emergency_test_button(result) -> None:
    """2026-09-28: a "Test emergency lighting" button at the map's
    top-right, out of the way — shown only when the backend finds lights,
    placed right before the stage (a zero-height anchor: nothing moves), with
    Force off beside it only while a test runs."""
    e = result["emergency"]
    assert e["hiddenWithout"], e
    assert e["beforeStage"], e      # top-right of the map: the anchor sits right before the stage
    assert e["idleForce"] == 0 and e["activeForce"] == 1 and e["endedForce"] == 0, e
    assert e["activeLabel"] == "Test on — tap to end", e
    assert e["sent"] == ["test:true", "member:light.a:true", "force_off"], e


def test_the_emergency_ring_opens_the_card_of_every_light(result) -> None:
    """2026-09-28: "a breakout button as a ring around the emergency
    button where a card appears of all the emergency lights, and individual
    controls". The ring is its own button; the card lists every member with
    its "was on" tag, switches one through padspan_ha/emergency_member, and
    survives the poll's re-render."""
    e = result["emergency"]
    assert e["cardOpen"] and e["cardNames"] and e["cardTag"] and e["cardStillOpen"], e
    # A light has a "⋯", a switch does not: a blank of the same width keeps
    # the columns straight (design pass 2026-09-28).
    assert e["cardRows"] == 2 and e["cardAligned"], e


def test_a_tap_while_switching_is_answered_and_force_off_queued(result) -> None:
    """Review 2026-09-28: a tap while an action runs was dropped silently
    (Force off included). The button shows it is busy, a tap is told "Still
    switching…", and Force off runs right after — once however often tapped."""
    e = result["emerg2"]
    assert e["busyShown"] and e["stillToast"], e
    assert e["queuedRan"], e


def test_force_off_asks_twice_after_a_real_emergency(result) -> None:
    e = result["emerg2"]
    assert e["armSent"] == 0 and e["armToast"] and e["armedLabel"] == "Tap again", e
    assert e["confirmSent"] == "force_off", e
    assert e["rearmSent"] == 0, f"a tap after the 3 s window must ask again: {e}"


def test_a_stale_status_never_overwrites_an_action(result) -> None:
    assert result["emerg2"]["staleIgnored"], result["emerg2"]


def test_the_card_is_not_rebuilt_under_a_finger_or_for_nothing(result) -> None:
    e = result["emerg2"]
    assert e["cardKept"] and e["cardHeld"] and e["cardRefilled"], e


def test_emergency_polling_slows_without_lights(result) -> None:
    e = result["emerg2"]
    assert e["pollIdle"] == 0 and e["pollIdleLate"] == 1 and e["pollLive"] == 1, e


def test_the_hidden_button_hides_only_while_idle(result) -> None:
    """Review 2026-09-28: Settings' "Show the Test emergency lighting button"
    off hid a RUNNING test too, and stopped asking the backend altogether, so
    a test started from the wall kiosk never showed here. Hidden now means
    idle only: no button and a 5-minute poll (never the 10 s one), the button
    back the moment a test runs, and back when switched on again."""
    e = result["emerg3"]
    assert e["hiddenAnchor"] == 0, e
    assert e["hiddenPollFast"] == 0 and e["hiddenPollSlow"] == 1, f"hidden must poll slowly, not never: {e}"
    assert e["activeWhileHidden"] == 1 and e["activePollFast"] == 1, e
    assert e["backWhenReEnabled"] == 1, e


def test_the_emergency_button_unticked_on_this_screen(result) -> None:
    """The owner, 2026-11-30: "an option in the pulldown to turn off the emergency lights button". The ⋯ list's line is
    offered where the button shows for the house; unticked on this screen, no button while idle, back the moment a test
    runs (so it can be ended) and when ticked again; with the house's switch off there is nothing to hide, so no line."""
    e = result["emerg4"]
    assert e == {"line": True, "hiddenIdle": 0, "shownRunning": 1, "backTicked": 1, "lineWhenHouseOff": False}, e


def test_a_saved_floor_applies_when_the_page_opens(result) -> None:
    """2026-11-02: the first card is drawn before the model is read. With no
    floors to check against, the clamp took the saved floor to All, and it only
    came back on a Refresh."""
    a = result["savedFloor"]
    for name, idx in (("main", 1), ("pair", 2), ("upstairs", 3), ("all", 0)):
        s = a[name]
        assert s["noFloors"] and set(s["noFloors"]) == {idx}, (name, s)
        assert s["floors"] and set(s["floors"]) == {idx}, (name, s)
        assert s["focus"] == idx, (name, s)
    assert a["main"]["on"] == [1] and a["upstairs"]["on"] == [3] and a["all"]["on"] == [0], a
    assert a["pair"]["on"] == [], a   # a pair has no chip of its own (the slider's)


def test_the_saved_floors_one_scroll_is_asked_for_when_the_page_opens_and_never_again(result) -> None:
    """The card scrolls on this request only (tests/js/atlas_keep_card.mjs). A
    failed model read makes no card with floors, so the request goes with it, or
    some later card would move the page; a Refresh reads the view again and asks nothing."""
    for name, s in result["savedFloor"].items():
        assert s["askedAtOpen"] is True and s["askLeft"] is False and s["askedOnRefresh"] is False, name


def test_a_saved_floor_no_longer_there_is_all(result) -> None:
    s = result["savedFloor"]["gone"]
    assert s["focus"] == 0 and set(s["floors"]) == {0}, s
    assert s["on"] == [0], s


def test_a_failed_model_read_keeps_the_saved_floor(result) -> None:
    s = result["savedFloor"]["modelDown"]
    assert s["focus"] == 3 and not s["floors"], s


def test_a_failed_settings_fetch_keeps_the_hidden_button_hidden(result) -> None:
    assert result["emerg3"]["keptOnFailedFetch"] is True, result["emerg3"]


def test_the_emergency_toast_shows_above_the_card() -> None:
    src = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    toast = src.split("_toast(msg, isError=false, durationMs=null){", 1)[1].split("\n  }\n", 1)[0]
    assert "z-index:10001" in toast and "z-index:10000" in src.split("_openEmergencyCard(){", 1)[1]


def test_the_emergency_ring_and_narrow_row_css() -> None:
    css = (_WWW / "styles.css").read_text(encoding="utf-8")
    assert ".lv-emerg-dial{position:relative;width:72px;height:72px" in css
    assert ".lv-emerg-btn{all:unset;box-sizing:border-box;position:absolute;inset:16px" in css
    assert "container-type:inline-size" in css.split(".lv-emerg-anchor{", 1)[1].split("}", 1)[0]
    narrow = css.split("@container (max-width:440px){", 1)[1].split("\n}", 1)[0]
    assert ".lv-emerg-label-tx{display:none}" in narrow
    # Review 2026-09-28: no scale on a phone — it shrank the ring band, the
    # centre and Force off back below the touch sizes set above.
    assert "scale(" not in narrow and "transform" not in narrow, narrow


def test_the_emergency_button_sits_above_the_rail_drawers() -> None:
    """An open rail drawer (z 4) covered the button (z 3). The button is
    above it now, and a drawer keeps its controls out from under the dial."""
    css = (_WWW / "styles.css").read_text(encoding="utf-8")
    emerg = css.split(".lv-emerg{position:absolute;", 1)[1].split("}", 1)[0]
    drawer = css.split(".lv-drawer{position:absolute;", 1)[1].split("}", 1)[0]
    z = lambda block: int(block.split("z-index:", 1)[1].split(";", 1)[0])
    assert z(emerg) > z(drawer), (emerg, drawer)
    assert ".lv-mapcard:has(.lv-emerg) .lv-drawer{padding-right:96px}" in css
    # ...and a running test's label and Force off stack into that strip.
    assert ".lv-mapcard:has(.lv-drawer.open) .lv-emerg{flex-direction:column;align-items:flex-end}" in css


def test_emergency_toasts_stay_long_enough_to_read() -> None:
    """The "a real emergency ran during the test" message is four lines; it
    was on screen 3.5 s like a one-word toast, and a second toast landed on
    top of the first."""
    src = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    toast = src.split("_toast(msg, isError=false, durationMs=null){", 1)[1].split("\n  }\n", 1)[0]
    assert "String(msg).length * 60" in toast and "Math.min(10000" in toast
    # Re-review: the armed Force-off message is tied to its 3 s window, so it
    # passes that as its own duration instead of outlasting the window.
    assert "durationMs ||" in toast
    assert 'Tap again to turn off every emergency light", { names: ran.join(", ") }), true, 3000);' in src


def test_a_new_toast_replaces_the_last(result) -> None:
    assert result["emerg3"]["toastsOnScreen"] == 1, result["emerg3"]


def test_the_alarm_inside_the_emergency_button(result) -> None:
    """The house's alarm (views/alarm_panel.js) inside the Atlas's emergency
    button, the owner's 2026-11-23 and 2026-11-24 ("put it in the emergency
    button on the top right of the screen inside the button there"): no alarm
    panel, the button is the DOM it was (a free house's with a quiet alarm
    too); Bright and Pro: the centre is the alarm's shield, nothing beside the
    dial, and a press opens the button's card, the alarm on top and the
    emergency lights below, arming only after the question and never starting
    the lighting test; free shows only an alarm going off, with nothing to
    press; no emergency lights, the button for the alarm alone; a wall screen
    and a non-admin arm as they unlock a door; counted once, never a name or a
    code."""
    a = result["alarm"]
    assert a["noPanelSame"] and a["noPanelAlarm"] == 0 and a["noPanelSent"] == [], a
    # Alarm & security (the owner, 2026-11-25): without it no arming and no lights test, so a quiet alarm shows no button.
    assert a["freeQuietNone"] and a["freeCard"] is False and a["otherAddonNone"], a
    assert a["addonLook"], a
    assert a["addonArm"] == {"asked": True, "card": True, "alarmFirst": True, "lights": True, "noTest": True, "links": 0,
                             "svc": ["alarm_control_panel.alarm_arm_away:alarm_control_panel.house"]}, a
    assert a["noLightsNoPanel"], a
    assert a["brightCentre"] == ["button", "lv-emerg-btn lv-emerg-alarm lv-emerg-alarm-disarmed", "Alarm: Disarmed"], a
    assert a["brightInside"] and a["brightBeforeStage"], a
    arm = ["alarm_control_panel.alarm_arm_away:alarm_control_panel.house"]
    for k in ("brightArm", "wallArm", "nonAdminArm"):
        assert a[k] == {"asked": True, "card": True, "alarmFirst": True, "lights": True, "noTest": True, "links": 0, "svc": arm}, (k, a[k])
    assert a["brightSent"] == ["alarm_button:shown", "alarm_button:arm"], a
    assert a["proCentre"] == ["button"], a
    assert a["freeTriggered"] == [True, "Alarm: Triggered · front door contact", True, 0], a
    assert a["freeTriggeredAlone"], a
    # A test still running without the add-on (the review, 2026-11-25): shown, ended from its centre, Force off in its
    # card, and no light's own switch there.
    assert a["runningShown"] and a["runningCard"], a
    assert a["runningEnded"] == ["padspan_ha/emergency_test:false"], a
    assert a["aloneButton"] and a["hiddenTestButton"], a
    # The button changes with what the house has (the owner, 2026-11-24): an alarm alone, its own plain ring, no
    # list notch; both, the emergency ring with its notch.
    assert a["aloneLook"] == ["lv-emerg-ring lv-emerg-ring-alarm lv-emerg-ring-alarm-disarmed", "Alarm: Disarmed", 0], a
    assert a["bothLook"] == ["lv-emerg-ring", "Alarm and emergency lights", 1], a


def test_room_controls_through_the_panel(result) -> None:
    """Room controls (views/room_controls.js), the owner, 2026-11-25 ("in the pulldown in atlas, add a volume for room
    option"): with the ⋯ line not ticked, the map's drawing and a room's sheet are the same DOM as the panel without the
    module, and nothing is counted; ticked on this screen, the speaker beside the room whose player is on, its sheet's
    Audio, a press one service call (a household member's too, who cannot match rooms), counted on and up."""
    r = result["roomCtl"]
    assert r["offSvgSame"] and r["offSheetSame"] and r["offSent"] == [], r
    assert r["onIcon"] and r["onAudio"], r
    assert r["onSvc"] == ["media_player.volume_up:media_player.c4_kitchen"], r
    assert r["onSent"] == ["room_controls:on", "room_controls:up"], r
    assert r["speakersMark"] == [False, True], r
    assert r["nonAdmin"] == {"svc": ["media_player.volume_up:media_player.c4_kitchen"], "matchShown": False}, r
    # Audio is allowed in one place (lights_panel.js _audioAllowed: PadSpan Pro or the Audio add-on); without it
    # nothing of it shows.
    assert r["pro"] == {"allowed": True} and r["belowPro"] == {"allowed": False, "icon": False, "audio": False}, r
    # The add-on alone, on the classic layout (no ⋯ list): Settings → Atlas → Audio turns it on for the house.
    assert r["addonOff"] == {"allowed": True, "icon": False, "audio": False}, r
    assert r["addonOn"] == {"allowed": True, "icon": True, "audio": True}, r
    assert r["otherAddon"] == {"allowed": False, "icon": False, "audio": False}, r
    # Pro: the switch on the classic layout, the ⋯ line (unticked here) on the display layout.
    assert r["proClassic"] == {"allowed": True, "icon": True, "audio": True}, r
    assert r["proV2Unticked"] == {"allowed": True, "icon": False, "audio": False}, r
    panel = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert '_audioAllowed(){ return this._addon("audio"); }' in panel
    assert "roomControls: this._audioAllowed() ? this._roomCtl() : null," in panel
    # Shades and Thermostats out of Audio (2026-11-26): carried once onto a screen whose card had them, never again.
    c = r["carry"]
    assert c["proTicked"]["show"] == {"room_controls": True, "room_shades": True, "room_climate": True}, c
    assert c["proTicked"]["parts"] == {"audio": True, "shades": True, "climate": True}, c
    assert c["proUnticked"] == {"room_controls": True, "room_climate": True}, c
    assert c["proUntickedThenAudio"] == {"room_controls": True}, c
    assert c["wall"]["isWall"] is True and c["wall"]["show"] == {"room_controls": True, "room_shades": True}, c
    assert c["wall"]["parts"] == {"audio": True, "shades": True, "climate": False}, c
    # Openers are never shades; a window's shutter and a blind on a door (its class says so) stay shades.
    assert r["openers"] == ["cover.garage_main", "cover.marked", "switch.gate_relay"], r["openers"]
    # The ⋯ line where the screen has the list (Pro's display layout, or a wall: _screenLines), else the switch.
    assert 'return this._screenLines() ? screenShowLine("atlas","room_controls")===true : this.state._audioOn === true;' in panel
    assert '_screenLines(){ return (String(this.state._tier||"").toLowerCase()==="pro" && !!this.state._atlasLayoutV2) || this.hasAttribute("data-wall"); }' in panel


def test_robot_card_through_the_panel(result) -> None:
    """The robot vacuum's card (views/robovac_atlas.js, the Robot vacuum add-on; the owner, 2026-11-27): OFF BY DEFAULT
    means nothing at all, robot_vacuum_atlas never asked, ticked or not; with Robot Vacuum Import on, the round button alone
    at the map's lower right, the robot not read, until "Robot vacuum" is ticked on this screen (the owner, 2026-11-30:
    "Too cluttery to have that full card showing all the time"); ticked, the card above it with Full house first; the
    add-on on sale and not bought, or the classic layout, nothing; and once the page is gone the card reads nothing more."""
    r = result["robot"]
    nothing = {"card": False, "asked": False, "words": [], "corner": None}
    assert r["off"] == {"house": False, **nothing}, r["off"]
    assert r["offTicked"] == {"house": False, **nothing}, r["offTicked"]
    # An administrator's screen: Settings and results opens the robot's own card (2026-11-29).
    # Its last button is the round one to the robot's own card (2026-11-30): an icon, no words.
    # Its rooms between Full house and the group (2026-12-03: "Card lists every room itself").
    shown = {"house": True, "card": True, "asked": True,
             "words": ["Full house", "Closet", "Hall", "Kitchen", "Pantry", "Kitchen + hall", ""],
             "corner": ["12px", "4"]}
    assert r["ticked"] == shown, r["ticked"]
    # Never ticked, or unticked, on this screen: the round button alone, in the same corner, and the robot not read.
    alone = {"house": True, "card": True, "asked": False, "words": [""], "corner": ["12px", "4"]}
    assert r["houseOnly"] == alone, r["houseOnly"]
    assert r["unticked"] == alone, r["unticked"]
    assert r["stopped"] == {"reads": 0}, r["stopped"]
    assert r["onSaleUnlicensed"] == {"house": False, **nothing}, r["onSaleUnlicensed"]
    assert r["classic"] == {"house": True, **nothing}, r["classic"]


def test_energy_through_the_panel(result) -> None:
    """Energy (views/energy_map.js, the Energy add-on; the owner, 2026-11-26): OFF BY DEFAULT means nothing at all, the
    drawing and a room's sheet the panel's without the module and energy_get never asked, ticked or not; the house's
    switch alone offers the ⋯ line and draws nothing; ticked on this screen, the room's chip and its sheet's Energy,
    counted energy:on and :sheet; only where the add-on is allowed; on the classic layout Settings → Atlas → Energy."""
    e = result["energy"]
    nothing = {"on": False, "chip": False, "chipWords": False, "part": False, "asked": 0, "sent": []}
    for case in ("off", "offTicked"):
        assert e[case] == {"svgSame": True, "sheetSame": True, "house": False, **nothing}, (case, e[case])
    assert e["houseOnly"] == {"svgSame": True, "sheetSame": True, "house": True, **nothing}, e["houseOnly"]
    lit = {"house": True, "on": True, "chip": True, "chipWords": True, "part": True}
    for case in ("ticked", "classicOn"):
        got = e[case]
        # Asked through the host (again only after REFRESH_MS, which a slow machine may reach); each word once.
        assert {k: got[k] for k in lit} == lit and got["asked"] >= 1, (case, got)
        assert sorted(got["sent"]) == ["energy:on", "energy:sheet"], (case, got)
    assert e["notAllowed"] == {"house": False, **nothing}, e["notAllowed"]
    assert e["trial"] == {"house": False, **nothing}, e["trial"]              # held back from trials, as the backend
    assert e["classicOff"] == {"house": True, **nothing}, e["classicOff"]
    panel = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert '_energyHouse(){ return !!ENERGY && this._addon("energy") && this.state._energyHouse === true; }' in panel
    assert "energy: this._energyOn() ? this._energy() : null," in panel


def test_tell_a_person_through_the_panel_off_is_what_it_was(result) -> None:
    """Tell a person (views/tell.js): from a backend before it, with the switch off, or on where the backend says the
    licence does not have it, the maps are handed no host (no button on a person's card), no tell command is asked, and
    the map and a room's sheet are exactly what they were. On, the host is there, and nothing is asked until a card or
    the sheet opens; the drawing is still the same (the button is on a card, never on the map), and a room's sheet
    gains "Announce…"."""
    t = result["tell"]
    assert t["before"] == {"host": None, "asked": []}, t
    assert t["off"] == {"host": None, "asked": [], "same": True}, t
    assert t["unlicensed"] == {"host": None, "asked": [], "same": True}, t
    # On: the same drawing, and the room's sheet gains "Announce…" (announce in that room, the owner 2026-12-06).
    assert t["on"] == {"host": ["card", "open", "room"], "asked": [], "svg": True, "announce": 1, "announceBefore": 0,
                       "announceOff": 0}, t


def test_the_trial_card_under_the_free_map_is_offered_once_per_home(result) -> None:
    """The 90-day trial's card on the Atlas (lights_panel.js _trialCard): no key, or only an add-on key, is offered the
    trial; a home that had its trial (the backend's trial_had) is not, an add-on key's home after its trial too (review of
    the licence fixes, 2026-12-05: the panel left trial_had out of the settings it hands the card)."""
    assert result["trial"] == {"none": True, "noneHad": False, "addon": True, "addonHad": False}, result["trial"]


def test_the_beacon_alarms_link_opens_that_robovacs_card(result) -> None:
    """?card=robovac&robot=<id>: at a page load and while the Atlas is open, once per link. A route change that is no
    link, or a link to PadSpan's other page, opens nothing."""
    c = result["cardLink"]
    page = "http://ha.local/padspan-lights"
    assert c["load"] == {"cards": 1, "robot": "2", "address": page} and c["plain"] == 0
    assert c["open"] == {"cards": 1, "robot": "3", "address": page}
    assert c["unrelated"] == 0, "a route change that follows no link"
    assert c["again"] == {"cards": 1, "robot": "3"}, "the same link tapped again"
    assert c["otherPage"] == {"cards": 0, "address": "http://ha.local/padspan-ha?view=overview&card=robovac&robot=3"}
    assert c["away"] == 0 and c["back"] == {"cards": 1, "robot": "4"}, "followed while the page was off the screen"
    assert c["noRobot"] == {"cards": 0, "address": page}
    assert c["listenersLeft"] == 0


def test_the_robovacs_card_never_stays_over_the_next_page(result) -> None:
    """It lies over the page (document.body). A notice tapped while it is open left it over Guests, or over the very Atlas
    a leak alarm had just opened."""
    over = result["cardLink"]["over"]
    assert {k: v for k, v in over.items() if v == 1} == {"same": 1, "reopened": 1, "redrawn": 1}, over
    assert {k for k, v in over.items() if v == 0} == {"leakAlarm", "guests", "back", "backToOlder", "disconnected", "goneFirst", "overviewToGuests"}


def test_the_link_opens_the_card_on_the_overviews_atlas_too(result) -> None:
    c = result["cardLink"]
    assert c["overview"] == {"cards": 1, "address": "http://ha.local/padspan-ha?view=overview"}
    assert c["overviewOther"] == {"cards": 0, "address": "http://ha.local/padspan-lights?card=robovac&robot=1"}


def test_the_emergency_buttons_link_opens_once_and_while_the_page_is_open(result) -> None:
    c = result["cardLink"]
    page = "http://ha.local/padspan-lights"
    assert c["emergency"] == {"first": 1, "after": 1, "address": page, "robovac": 0}
    assert c["emergencyNoButton"] == {"first": 0, "after": 0, "address": page, "robovac": 0}


# ── The Atlas's preset bars (review 2026-12-24, A1, B3, B8; the review of the fix: A1, B1, B2) ─────────────
# Run through this panel's own host and a fake server (lights_panel_lifecycle.mjs presetBars).


def test_whole_house_set_on_the_atlas_keeps_the_lights_the_map_drew(result) -> None:
    """A1: Set read a field the Atlas never filled, so it sent a preset with no devices, which the server drops (and with
    the name of a saved preset, that preset went with it). Both pages now capture the lights they drew, in one place, and
    send that one preset (preset_save), never the screen's copy of the whole list."""
    b = result["presetBars"]
    s = b["set"]
    assert s["pressed"] and len(s["sent"]) == 1, s
    assert s["sent"][0] == {"type": "padspan_ha/preset_save", "kind": "whole_house", "name": "Movie", "replace": False,
                            "devices": len(s["devices"]), "whole": False}, s
    assert {"light.kitchen_pots", "light.kitchen_valance", "fan.great_room"} <= set(s["devices"]), s
    assert s["stored"] == ["Evening", "Movie"], s
    assert s["status"].startswith("Set ✓"), s
    # A name already saved asks before it is replaced, and says the light it can't read now would be left out.
    assert b["replaceAsk"] == {"sent": 1, "asks": True, "words": True}, b["replaceAsk"]
    r = b["replace"]
    assert r["sent"] == 2 and r["msg"]["replace"] is True and r["msg"]["devices"] >= 3 and r["status"].startswith("Set ✓"), r


def test_another_screens_preset_is_kept_and_its_name_asks_before_it_is_replaced(result) -> None:
    """The review's A1: a screen with an old copy of the list deleted what another screen had saved, and said Set ✓."""
    t = result["presetBars"]["twoScreens"]
    assert t["kept"] == ["Evening", "Theirs", "Night"], t
    f = t["first"]
    assert f["msg"]["name"] == "Fresh" and f["msg"]["replace"] is False, f
    assert f["asks"] and f["status"] == "A preset with this name is saved already", f
    assert f["freshDevices"] == ["light.x"], "the first tap replaced another screen's preset"
    assert t["second"]["replace"] is True and t["freshDevices"] >= 3 and t["status"].startswith("Set ✓"), t


def test_a_full_list_says_so_and_drops_nothing(result) -> None:
    """The review's B1: the 21st Set dropped the oldest preset and said Set ✓."""
    f = result["presetBars"]["full"]
    assert f["status"] == "Not saved: 20 presets are saved; delete one first" and f["stored"] == 20, f
    assert f["events"] == ["preset_bar:refused:set"], f


def test_set_and_delete_wait_for_the_bars_own_save(result) -> None:
    w = result["presetBars"]["slow"]
    assert w["waiting"] == {"status": "Saving…", "set": True, "del": True, "sentWhileWaiting": 1, "asked": False}, w
    assert w["status"].startswith("Set ✓") and w["set"] is False and w["del"] is False, w
    assert w["afterPick"] == "", "another preset picked: the last press's line goes"


def test_set_reads_the_states_at_the_press(result) -> None:
    """The review's B2: Set saved the states of the last drawing."""
    assert result["presetBars"]["live"]["kitchen"] == {"state": "off"}, result["presetBars"]["live"]


def test_a_set_that_captures_nothing_says_so_and_saves_nothing(result) -> None:
    e = result["presetBars"]["empty"]
    assert e["sent"] == 0, e
    assert e["status"].startswith("Nothing saved"), e
    assert e["events"] == ["preset_bar:set_empty"], e


def test_delete_asks_first_and_takes_out_that_name_only(result) -> None:
    b = result["presetBars"]
    assert b["deleteAsk"] == {"sent": 0, "asks": True}, "one tap deleted a preset for good"
    d = b["delete"]
    assert d["sent"] == 1 and d["msg"]["type"] == "padspan_ha/preset_delete" and d["msg"]["name"] == "Movie", d
    assert d["stored"] == ["Evening"] and d["status"] == "Deleted", d
    assert b["keptEvents"] == [], b["keptEvents"]


def test_every_refused_press_says_so_and_never_shows_a_tick(result) -> None:
    b = result["presetBars"]
    assert b["setRefused"]["sent"] == 1 and b["setRefused"]["status"].startswith("Not saved:"), b["setRefused"]
    assert b["deleteRefused"]["status"].startswith("Not deleted:"), b["deleteRefused"]
    assert b["applyRefused"]["status"].startswith("Not applied:"), b["applyRefused"]
    # The look's Apply is one tap (a quick button; another look undoes it), and still says a refusal.
    assert b["lookRefused"]["sent"] == 1 and b["lookRefused"]["status"].startswith("Not applied:"), b["lookRefused"]
    for k in ("setRefused", "deleteRefused", "applyRefused", "lookRefused"):
        assert "✓" not in b[k]["status"], (k, b[k])
    assert sorted(b["refusedEvents"]) == sorted(["preset_bar:refused:set", "preset_bar:refused:delete",
                                                 "preset_bar:refused:apply", "preset_bar:refused:look_apply"]), b["refusedEvents"]


def test_reset_view_asks_before_it_saves_every_screens_view(result) -> None:
    """B8: the classic layout's Reset view saved the defaults for every screen at one tap."""
    b = result["presetBars"]
    assert b["resetAsk"] == {"there": True, "sent": 0, "asks": True}, b["resetAsk"]
    assert b["reset"]["sent"] == 1 and "overview_iso_floor_gap" in b["reset"]["keys"], b["reset"]


def test_no_bar_sends_a_whole_preset_list_any_more() -> None:
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    bars = lm[lm.index("const presetBars = [];"):lm.index("// Classic: each bar is its own full-width row.")]
    assert "whole_house_presets:" not in bars and "lights_showcase_presets:" not in bars
    assert bars.count('type: "padspan_ha/preset_save"') == 2 and bars.count('type: "padspan_ha/preset_delete"') == 2


def test_the_iphone_apps_page_is_the_atlas_alone_full_screen_on_every_tier(result) -> None:
    """/padspan-app (its panel config says app): the wall's fitted map on a free classic page and on Pro's layout alike,
    the controls never faded, no Wake Lock asked, nothing leading off the page, and marked as the app's (data-app, and
    app on what the map's cards act through), so what a wall does for being one is not done there (review 2026-12-23:
    Live Aboard and the room sheet read data-wall and kiosk as an unattended wall); without app in its config, as
    before."""
    app = result["app"]
    for name in ("free", "pro"):
        assert app[name]["wall"] and app[name]["active"] and app[name]["kiosk"] and app[name]["fitted"], (name, app[name])
        assert app[name]["mark"] is True and app[name]["apiApp"] is True, (name, app[name])
        assert app[name]["house3dApp"] is True, ("the 3D house's host carries the mark to Live Aboard", name, app[name])
        assert app[name]["ui"] is None, "no wall scale: views/wall_mode.js never turned on"
    assert app["pro"]["awake"] == 0, "no Wake Lock: a phone sleeps as it always does"
    assert app["notApp"] == {"wall": False, "active": False, "kiosk": False, "fitted": False, "awake": 0, "ui": None,
                             "mark": False, "apiApp": False, "house3dApp": False}, app["notApp"]
    # A wall (?kiosk=1) is kiosk, never the app: its 3D house's host says so (review 2026-12-23: nothing pinned it).
    wall = app["wallKiosk"]
    assert wall["kiosk"] is True and wall["mark"] is False and wall["apiApp"] is False and wall["house3dApp"] is False, wall
