# Atlas Guide

The Atlas is the map you run the house from: your floors and rooms drawn as an isometric plan, with the lights, fans, locks, sensors, doors and windows on it. A tap switches a light or a fan, a lock opens its card, and a room's name opens everything in that room. With a key, each device sits where it really is. It used to be called "Lights"; it was renamed once it grew past lighting (see [What's in a name](#whats-in-a-name) below). This guide covers placing and controlling devices on the Atlas. For uploading floor plans and drawing room boundaries in the first place, see [Floor Plan Setup](FLOOR_PLAN_SETUP.md).

## Who this is for

Atlas works two ways depending on which PadSpan you installed:

- **[PadSpan HA](https://github.com/gbroeckling/padspanHA)** — Atlas sits alongside BLE presence tracking. Free with no key; a **PadSpan Pro** key adds placement (free from December 1, 2026) and the rest of this guide.
- **[PadSpan Bright](https://github.com/gbroeckling/padspanBright)** — the same Atlas map on its own, no BLE tracking. Free with no key; a PadSpan Pro key adds placement there too (free from December 1, 2026), and so does a **PadSpan Bright Pro** key (sold until December 15, 2026).

Either free version gets floors, rooms and one marker per light — tap the marker (or its sidebar row) to toggle it — plus locks, the leak, smoke, gas and CO alarms and the emergency banner. From December 1, 2026, it also places every light and device where it really is, drawn as a plain marker; until then placing lights and sensors where they are needs a PadSpan Pro or a Bright Pro key. Shapes and sizes, Automorph, Showcase, WLED's Advanced controls and moving weather need a PadSpan Pro or a Bright Pro key. Other parts need PadSpan Pro or one add-on:

- **Shapes with their sizes and angles, the type override, WLED's Advanced controls, Automorph, Fit room, Light spread, Scene, Ripple, Hide untouched, and power teams that follow the day, sleep and wake you** also come with the Advanced smart lighting add-on. A Bright Pro key keeps them.
- **Whole house presets and Vacation Mode**: Pro or the Vacation Mode & presets add-on. A Bright Pro key doesn't include them.
- **Showcase, its themes and look presets** also come with the Looks pack add-on, on the free map.
- **Arming the house alarm, a door's card with its opener and lock (garage doors and gates), and the emergency lighting test**: Pro or the Alarm & security add-on. A Bright Pro key keeps them.
- **A room sheet's music and Room off**: Pro or the Audio add-on. **Its thermostats, and the Heatmap**: Pro or the Climate & air quality add-on. **Its shades** are free.
- **The robot vacuum on the map, with its card**: free until December 1, 2026; from then Pro, the Robot vacuum add-on or a Bright Pro key.
- **Heights and What is this?**: PadSpan Pro only.

[PadSpan Pro](PADSPAN_PRO.md) lists what each key and add-on covers. **Settings → Features → PadSpan licence** has a one-time 90-day free trial of all of Pro if you don't have a key yet.

## Getting there

Open **Mapping → Atlas builder**, or the standalone **Atlas** sidebar panel (on by default; Settings turns it off) for a lighter view without the rest of Mapping.

## Placing fixtures

Placing is free from December 1, 2026; step 3's shapes, sizes and angles need a Pro/Bright Pro key:

1. Go to **Mapping → Atlas builder** and find the device in the row list (or the "Queue all unplaced" control if you're placing several at once).
2. Either drag the pulsing pin straight onto the floor plate, or tap **+ Place** to queue it and then tap the map where it belongs.
3. Set shape, size and rotation from the inspector — a light might be a pendant, sconce, strip or chandelier; sizes and angles are in real units (centimetres), not a generic dot.

This works for lights, fans, locks, and motion, temperature, humidity, air-quality and flood sensors — every class placed and moved the same way. A **live temperature reading** tints its marker and digits (blue under 20°, red at 20° and up, bright orange over 34°); a live **humidity** reading shows as a percentage. Motion normalizes across hardware too — a PIR that self-clears in 5 seconds and a radar sensor that holds "on" for 20 minutes both draw the same way: a short flash, then a graduated fade the longer it's been quiet. (Motion also stays quiet for a few minutes right after an HA restart, since a just-restored sensor's last change is the boot moment, not a real trigger.)

**Emergency alarms latch.** The Emergency class is water-leak sensors and, since 0.38.131, smoke, gas and carbon monoxide alarms (Home Assistant's `moisture`, `smoke`, `gas` and `carbon_monoxide` binary sensors). A leak sensor is drawn as a puddle and an alarm as a round detector; each says what it found (**WET**, **SMOKE**, **GAS**, **CO**), **ALARM** while latched, and **DRY** or **CLEAR** when quiet. A smoke alarm's default height (for Live Aboard) is the ceiling, a gas or CO alarm's the wall. Everything below applies to all of them. A flood sensor draws nothing while dry; the moment it reports wet, a bright red ring radiates out from its position and sweeps through the room. That alarm then *stays alarming for 2 days, or until someone resets it* — even if the sensor itself goes quiet again in the meantime, since a short burst of wet is still a real leak, not a false alarm to auto-clear — and past the 2 days while the sensor still reads wet (or gives no reading), until it reads dry. A rain sensor (the Atlas's own, a weather station's, or any moisture sensor outdoors) is never a leak alarm, and an administrator can mark any other moisture sensor **Not a leak sensor** on its alarm (Settings → Atlas lists them, with **Count it again**). An always-visible **emergency banner** (its own two-click-confirm **Reset** button) shows a latched alarm on every tab, not just Atlas — a leak nobody notices for hours is the actual risk this exists to cover. Resetting only dismisses PadSpan's memory of the trip; it never touches the underlying sensor's real, current state.

**Outdoor gear** — anything whose HA area is on an Outside floor (a shed, the garden, the driveway) doesn't have a floor of its own to draw on. Drop its pin, or queue it and tap the map, on any real floor plate right where it sits *outside* the room it lives beside — that's where it belongs on Atlas, and nothing already saved moves if you're revisiting this after placing it before this existed.

## Doors, windows and locks

Mark a door or window on a wall from the Layout tab's wall list (or, with a Pro or Bright Pro key, the Atlas map's own door/window tool) and it becomes a real signal wall, not just a picture:

- **Material** sets attenuation — a steel door blocks a BLE signal harder than a hollow-core one.
- **Live open/closed state** draws on the map from the linked binary sensor.
- **Invert** — next to Delete in the wall list — flips the on/off reading for a sensor that reports backwards (some vibration-based door sensors report `state=="on"` as *closed*, not open). If a door on the map seems to show the wrong state, this is the first thing to check.
- Locks placed on the map show their live state. A lock is never turned by a tap on the map: a tap or a hold opens its card, which has **Lock** or **Unlock**, and **Unlock** asks "Unlock {name}?" before anything is sent.
- **A door's card with its opener and lock** (PadSpan Pro or the Alarm & security add-on; a Bright Pro key too): tick a cover (a garage door, a gate, a blind), switch, button or script on **Devices → Door Openers**, then link it to the door in **Mapping → Atlas builder**, beside its sensor and its lock. A tap on the door then opens one card with its state, **Open** or **Close** for a cover (**Trigger** for a switch, button or script), and the lock. More in the [manual's Atlas chapter](manual/15-the-atlas.md#doors-windows-and-locks).

## Finding a device buried under another

Fixtures placed close together (a light stacked over a fan, say) can be hard to tap individually:

- Hover the cursor (or hold a touch) over a spot and the **hover HUD**, pinned at the top-left of the map, names everything stacked there as clickable rows.
- **Alt+click** cycles through the stack at that point without needing the HUD's picker.
- A press-and-hold shows a gold ring filling in as you hold, on both room names and device markers — the same visual cue everywhere in Atlas that something is about to select rather than switch.
- A plain tap **switches** a light or a fan (toggles it). A sensor has nothing to switch, so a tap says what it reads, and a tap on a lock opens its card. A genuine hold, or Shift/Alt, **selects** a device for editing. Dragging moves it.

## Automorph

With PadSpan Pro, a Bright Pro key or the Advanced smart lighting add-on, Automorph grows a soft aura from a fixture out into its room — a decorative render mode, on top of whatever the fixture's real position and shape already are. The set of styles is still growing and gets pruned when two styles turn out to look the same at real marker size (ten near-duplicates were retired for six genuinely distinct new ones as of v0.38.47) — open the Automorph picker in-app (toolbar → Automorph) for the current list rather than relying on a name here going stale. A few of the longer-lived styles: **Glow**, **Blueprint**, **Nebula**, **Halo**, **Bloom**.

## Showcase

Showcase is a set of 20 curated visual themes for the whole map — colour, room edges, glow and light-pool style change together, each theme with its own distinct hook (a mandala-poled neon HUD look, a plain white-marble-and-brass "real estate" look, a bioluminescent deep-sea look with no room edges at all, and so on). Pick one from the Atlas toolbar under **Presentation**.

**Look presets** save a whole look — Showcase theme, Automorph style, and optionally floor/spacing/layout — under a name you choose, and loads it back later with **Apply**. Older presets saved before layout was included never move your camera when applied.

Showcase, its themes, the West Coast Forest and look presets come with PadSpan Pro, a Bright Pro key, or the Looks pack add-on. With the Looks pack alone the lights aren't placed, so Showcase draws them in the middle of their rooms.

## Whole house presets and Vacation Mode

Both need PadSpan Pro or the Vacation Mode & presets add-on. A Bright Pro key doesn't include them.

**Whole house presets** is a different kind of preset from look presets, right beside them: instead of the map's *look*, **Set** remembers every light and fan's real state — on/off, brightness, colour, effect, fan speed — and **Apply** puts the whole house back exactly that way, including turning off anything that was off when it was saved. It asks you to confirm before applying, since it changes every light and fan at once. Locks are never included.

**🌴 Vacation Mode** is the one permanent entry at the top of that same list. It isn't a saved snapshot: it learns your house's own day-to-day routine from Home Assistant's history (per light, per day of the week) and keeps switching lights to match it, with some randomness so it doesn't look like a timer, until you turn it off. While it's on, a banner sits in the middle of both Atlas screens with an **Energy saving** slider (100% follows the full routine; lower settings light less at once). Turning it on or off needs an administrator account.

- **Turning it off asks first.** Disable asks "Turn off Vacation Mode?", with **Turn off** at the far left and **Keep it on** where Disable was, so a stray second tap keeps it on. When it does go off, Home Assistant shows a notification saying when, who, and from which app or browser, and the same message goes to the phones or email your Follow alerts use.
- **Turned back on within 3 weeks of a trip**, it carries on with that trip's routine rather than learning from the days the house sat empty. The banner says "same routine as the last trip".
- **Options** (on the banner, or beside Apply while Vacation Mode is picked), each off until you set it:
  - **Only after dark**: lights go on only after sunset (or a set time after it) and before sunrise.
  - **Ends**: a date and time; it turns itself off then, and tells you.
  - **Pause while someone is home**: anyone in Home Assistant's People at home, and nothing is switched until they leave. Nothing is forced off.
  - **Bedtime**: every light it runs goes off from about then until 5 am; the time moves up to 20 minutes either way each night.
  - **Longest on**: a light it turned on goes off after this long, and stays off as long.
  - **Most lights on at once**: lights it already has on keep their place; the rest wait.
  - **Evening lights**: up to 10 lights (a porch or hall light) on when they were on in the evening last week, and off at bedtime.
  - **Routine from**: **Last week** (each day plays like the same day last week; the default) or **Monthly average**. A change applies the next time Vacation Mode is turned on.
  - **Preview**: what it would switch over the next 24 hours with these options. Nothing is switched.
- **For your own automations:** `binary_sensor.padspan_vacation_mode` is on while it runs (its attributes give the start, the end, which routine, the options, whether it's paused, and who last turned it off), and the `padspan_ha_vacation_mode` event fires on every change with `on` and `how`.
- Restoring a PadSpan backup leaves Vacation Mode as it is.

## Outdoor weather

When it's raining or snowing, Atlas shows it: faint rain or snow falls everywhere around the house, never over a room or a floor, and never in the space between two stacked floors (that's inside the house). It's off while it's dry, so most of the time you won't see it. It's in both the Atlas sidebar and Mapping → Atlas builder. PadSpan Pro and Bright Pro animate it; the free map shows the same weather as a still texture. With the phone or tablet set to reduce motion, it's still there too.

What it shows:

- **Light rain** whenever it's wet. With a rain sensor chosen, that sensor decides. Without one, the weather entity decides (rainy, pouring, snowy, snowy-rainy, hail or lightning-rainy count as wet).
- **Nothing** when an on/off rain sensor reads wet but the weather entity says *sunny*, *clear-night* or *partlycloudy*: dew and frost wet a rain sensor on clear mornings. A rain-rate sensor, a rain gauge, or an on/off sensor a helper makes from one (a template, a threshold or a Bayesian sensor) isn't overruled; what it caught really fell. A shower your weather entity's forecast missed shows no rain.
- **The weather entity's answer** when your rain sensor has stopped reporting: its device's *Last seen* is more than 3 hours old. A sensor that goes silent while wet stays on, so it would otherwise rain for days. Settings says so under the rain sensor. A sensor with no *Last seen* can't be checked and is read as usual.
- **Nothing** when an on/off rain sensor has said wet for more than 3 hours while the weather entity says it isn't raining or snowing (cloudy, fog, windy and so on): the sensor is stuck, not rain, and may need cleaning. Settings says so under the rain sensor. A shower your forecast missed still shows for its first 3 hours, and once the weather entity says it's wet the sensor is believed again. PadSpan counts the hours itself, across Home Assistant restarts. A rain-rate sensor, a rain gauge, or an on/off sensor a helper makes from one isn't affected.
- **Heavy rain** only when something outside confirms it: a rainfall warning, or the weather entity saying *pouring*. A rain sensor alone only ever shows light rain, and a rain-rate sensor never makes it heavier.
- **Snow** when the weather entity says *snowy* or *snowy-rainy*, or it's 1 °C (34 °F) or colder.
- **Heavy snow** only on a snowfall warning, with a pale rim that builds up around the floors.

Weather warnings are found by themselves from Environment Canada, MeteoAlarm (most of Europe), DWD and NINA (Germany) and Météo-France. In the USA, Home Assistant's own weather service has no warnings; the **weatheralerts** or **nws_alerts** custom integrations add them. The UK and Australia have nothing standard, so there, *pouring* is the only heavy-rain signal. If a sensor stops reporting for a moment (Home Assistant restarting, say), the weather on the map stays as it was for up to 2 minutes instead of blinking off.

Set it up in **Settings → Atlas** (Advanced mode) **→ Atlas — Mapped Light Control → Outdoor weather**: the on/off switch (on by default), the rain sensor (optional; the list shows only actual rain sensors: an on/off rain sensor, a rain rate, or a rain gauge's latest reading), the weather entity (automatic picks your first one), the warnings sensor (automatic finds them) and **Strength** (0.5× to 1.5×). Each saves as soon as you change it, and Atlas picks it up at its next refresh. A water-leak detector saved as the warnings sensor before PadSpan left them out of that list is ignored (Atlas finds warnings itself), and Settings says so under the list.

## Heights

Every placed device has a height above its floor, used by [Live Aboard](LIVE_ABOARD_GUIDE.md) (the
3D house) to put it where it really is. Heights need PadSpan Pro, with Live Aboard on. In **Mapping → Atlas builder**, pick a device and use its **Height**
row: tap one of the spots offered for its kind (a motion sensor: Corner, Ceiling, High on the
wall…; a leak sensor: Floor), type centimetres, or **Default**. The **Heights** list shows every
placed device with its height (or "default"); tick several and set them all at once. Hovering a
device shows its height ("2.40 m up"). Live Aboard's Edit → Heights sets the same heights.

## Room sheets and scenes

Tap a room's name on the map for its sheet: every device in the room, **All lights on / off**,
fans on / off, and a **▶ button for each of the room's scenes and scripts** in Home Assistant (the
ones in that room's area, up to six). Tap a floor's badge for the floor's sheet. Ticked in **⋯**
(or, on the classic layout, in **Settings → Atlas**), the sheet also has the room's **Shades**
(free), each player's volume and **Room off** (Audio: PadSpan Pro or the Audio add-on), and its
thermostats (PadSpan Pro or the Climate & air quality add-on); see
[manual chapter 15, Audio](manual/15-the-atlas.md#audio).

**◎ Find active** (in the floor and device-type bar) scrolls the map to the first device that's
doing something right now, a light on or motion, and points it out.

## Emergency lighting test

A round red button at the top right of the map, **Test emergency lighting**. It only appears when
PadSpan finds emergency lights: any Home Assistant group with "emergency" in its name (nested groups
included), or else WLED lights named "emergency". The test needs PadSpan Pro or the Alarm & security
add-on (a Bright Pro key keeps it); it was free until PadSpan 0.38.300. Without either, there is no
test, and the button shows only an alarm going off. A test already running can always be ended.

- **Tap the red centre** to start the test: every emergency light comes on. The dial pulses and says
  **Test on — tap to end**; tap again to end it. Lights that were already on before the test stay on.
- **Tap the ring** round it for the list of emergency lights and their controls.
- **Force off** turns off every emergency light, including ones that were on before. It asks for a
  second tap (**Tap again**).
- If a Home Assistant automation with "emergency" in its name is running (a real emergency), the
  test won't switch those lights off under it.
- To hide the button (a screen anyone can tap): **Settings → Atlas → Atlas — Mapped Light
  Control → Show the Test emergency lighting button on the Atlas**. It saves straight away, no restart.
- **Your house alarm** (a Home Assistant alarm panel, such as Alarmo) is inside the button: the
  centre becomes the alarm's shield in its colour, and the button opens one card with the alarm on top
  (with PadSpan Pro, the Alarm & security add-on or a Bright Pro key, Arm and Disarm, every time after
  a question and with the code when the alarm wants one) and the emergency lights below; the test then starts from **Start test** in that
  card. A house with an alarm and no emergency lights gets the alarm's own button, a plain ring. An
  alarm going off shows on the button and in the red banner on every edition. More in the
  [manual's alerts chapter](manual/13-alerts.md#your-house-alarm-on-the-emergency-button).

## WLED: Advanced and Exact look

With PadSpan Pro, Bright Pro or the Advanced smart lighting add-on, a WLED light's card has **Controls | Advanced**. Advanced is a full
WLED workbench in tabs: **Layout** (segments), **Effect**, **Presets & playlists**, **LEDs**,
**Sync & team**, **Exact look**, **Settings**, **Backup** and **Info**.

**Exact look** makes a WLED light come on looking exactly the same every time:

1. Set the light the way you like it, then on **Exact look** press **Remember this look** (or
   **Remember team look** for every light in its WLED sync team at once).
2. On **Sync & team**, under **Who gives this light its instructions**, pick **PadSpan (exact
   look)** instead of **WLED sync**. PadSpan then sends every setting each time the light turns on.
   WLED's own sync is switched off on that device, and put back if you switch back.

Only an administrator can change who runs a light.

## Openers, locks and lights from relays

Got a garage door, window opener, door strike or light wired to plain relays (a ProDino channel, a
PoE port, any switch or light entity)? **Build an Opener, Lock, or Light from Relays** turns them
into a proper Home Assistant cover, lock or light. Find it in **Mapping → Atlas builder** (**+ Build an
opener, lock, or light from relays** in the device list) or on the **Devices** page. An opener or a
lock needs PadSpan Pro or the Alarm & security add-on; a light needs PadSpan Pro. A Bright Pro key
covers all three.

- **Opener:** pick the open and close relays (they must be different), the **travel time** for a
  full open or close, and a position sensor if you have one (**Invert** if it reads backwards).
  Without a sensor, the position is remembered from the open and close commands.
- **Lock:** the relay, the **unlock pulse** in seconds, and **auto re-lock after** in seconds.
- **Light:** the relay and its **pulse** in seconds.

**Build** creates the script, automation and entity for you; **Remove** takes them away again.

## On a touchscreen or phone

Atlas is tuned for touch, not just a mouse: pinch-zoom is the map's own gesture (it no longer fights the browser's page-zoom for the same pinch), panning survives the map's periodic background refresh instead of resetting to the top-left, and tap targets line up with what's actually drawn on screen — including Automorph's aura, so the tappable area matches the visible glow rather than a small fixed circle at the fixture's anchor.

## What's in a name

Atlas used to be called "Lights" — both the Mapping tab and the standalone sidebar panel. It outgrew that name once motion, temperature, humidity, air-quality, flood, locks and doors joined lighting on the same map, and "Bright" was already taken (that's the name of the licence tier that gates part of this map, and of the separately-distributed PadSpan Bright edition). The device-class filter chip that isolates light fixtures from everything else on the map is still called "Lights" — that's a different, narrower thing keeping its own name.

## Where to go next

- [Live Aboard Guide](LIVE_ABOARD_GUIDE.md) — the Atlas in 3D (free from December 1, 2026): getting around, motion, the heat map, room scenes, and building doors, windows, heights and strips
- [Getting Started](GETTING_STARTED.md) — if you haven't done the BLE presence onboarding yet
- [Floor Plan Setup](FLOOR_PLAN_SETUP.md) — uploading maps and drawing rooms, before there's anything to place fixtures onto
- [Wall Screen Guide](WALL_SCREEN_GUIDE.md) — the Atlas on a tablet or a screen on the wall
- The in-app **Training Hub** has animated walkthroughs alongside this guide
- [PadSpan Pro](PADSPAN_PRO.md) — what's free, what Pro adds, and each add-on
