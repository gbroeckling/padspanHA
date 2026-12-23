# 25. PadSpan Pro: trial, keys, homes, testers, invites

[Contents](README.md)

PadSpan HA is free, and the presence tracking stays free: rooms, floor plans, calibration, the
history, the Home Assistant sensors and the alerts. So are exact placement of lights and devices on
the Atlas, the plain full-screen wall screen and the 3D house's basics
(Live Aboard). **PadSpan Pro** is an optional key that unlocks the paid parts on the same install,
with nothing to reinstall:

- on the Atlas: shapes, sizes and angles, Fit room, WLED's Advanced controls, Automorph and
  Showcase ([chapter 15](15-the-atlas.md));
- power teams: making and changing them, following the day, Sleep and the wake-up
  ([chapter 15](15-the-atlas.md#power-teams));
- in Live Aboard, the 3D house: Furnish, people figures, the 3D editor, the director and the
  library ([chapter 16](16-live-aboard.md), [chapter 17](17-furnish.md));
- on a wall screen: night dimming, the burn-in shift, floors in turn and Fully Kiosk motion wake
  ([chapter 18](18-wall-screens-and-kiosks.md));
- Whole house presets and Vacation Mode;
- Tell a person ([chapter 13](13-alerts.md#tell-a-person));
- Forensics, Busy Times and Locate ([chapter 12](12-the-screens.md));
- the AI features ([chapter 19](19-ai-features.md));
- the robovac's features
  ([chapter 9](09-setup-the-map.md#room-location-runs-with-the-robovac));
- anything gated later.

A PadSpan Pro key also unlocks PadSpan Bright's tools. Prices and where to buy a key:
[padspan.traks.ca](https://padspan.traks.ca). Without Pro, an add-on unlocks one feature
([Add-ons](#add-ons)).

Everything below is in **Settings → Features → PadSpan licence** unless it says otherwise. Starting
a trial, entering a key and signing up as a tester need a Home Assistant administrator.

## Try it free for 90 days

**Start 90-day free trial** (on the licence card, and on the trial card the Overview shows once
PadSpan is working in your house) gives you all of Pro for 90 days. No card, one trial per home, and
your email is used only to send your key.

The trial needs the **usage report** on (**Settings → Tracking → Help improve PadSpan**: anonymous
counts of what is used and what breaks, [chapter 24](24-privacy.md)). With it off, the trial card
asks you to turn it on in the same step. **The usage report stays on for the whole trial**, and can't
be turned off until the trial ends or you enter a bought key.

When the trial ends, nothing you set up is deleted. It all comes back as you left it when you buy.

In the week before the trial's date, and once more on that date, the Overview shows an administrator
a card: when the trial ends, when Pro really stops, up to four things this house set up or used with
Pro that stop then, and the price. A trial's key gets the same 14 days past its date that any key
does, so Pro keeps working until 14 days after the date the licence card shows. If the week was
missed, the second card comes on the first day you open PadSpan in those 14 days. With an add-on
key kept aside for the trial, the card leaves out what that key brings back, and says the rest stops
by that day at the latest: the add-on key can come back, and Pro stop, as soon as the trial's date has
passed. **No thanks**
keeps the second card from coming; ✕ only hides it for now. It never shows on a wall screen or a
`?kiosk=1` screen.

## Enter a key

Choose **Enter licence key** and paste it (`PSPAN-XXXX-XXXX-XXXX-XXXX`). The card says
**Licence activated**. **Replace licence key** swaps it; **Show licence key** shows it
(administrators only). Once a day PadSpan checks the key, so a refunded or revoked key stops
working; what that check sends is in [chapter 24](24-privacy.md#the-licence-check).

## One key, five homes

One key covers up to five Home Assistants (a cabin, a parent's house, a test install):

- **Homes 1 and 2** always count.
- **With more than two homes**, every home on the key must keep its usage report on, the first two
  included. A third home can join only when every home, the new one too, has the report on.
- If one of them turns the report off, the key drops back to its first two homes after 14 days. The
  first two keep Pro; the others pick up again at their next check once the report is back on. The
  14 days add up: turning the report back on briefly doesn't restart them, and they start again only
  after every home has had the report on for 30 days. The licence card says which home has it off and
  by when, and turning the report off on such a key asks first.
- A home on PadSpan before 0.38.160 can't send the report, so it counts as off until it is updated;
  the licence card names it.
- A home that hasn't checked in for 45 days frees its place, and a new or reinstalled Home Assistant
  can take the place of a home not seen for 14 days.

**Show this key's homes** lists them, lets you name this one and remove one you no longer use. If
PadSpan Pro stops on a home, the licence card says why and what to do.

## Add-ons

Without Pro, one feature at a time: each add-on is one payment that covers 2 years, no subscription,
on up to three homes. **PadSpan Pro includes them all.** Prices, and where to buy one:
[padspan.traks.ca/#addons](https://padspan.traks.ca/#addons).

| Add-on | What it unlocks |
| --- | --- |
| Audio | Volume, mute and off for each room's players, the speaker beside a playing room's name, and Room off: the **⋯** list's Audio line on a wall screen and the new layout, **Settings → Atlas → Audio** on the classic one ([chapter 15](15-the-atlas.md#audio)) |
| Alarm & security | Arm and Disarm in the emergency button, a door's card with its opener and lock for garage doors and gates, **Devices → Door Openers**, openers and locks built from relays, and the emergency lights test |
| Climate & air quality | The ♨ Heatmap on the Atlas, and each room's thermostats in its sheet: the **⋯** list's Thermostats line, **Settings → Atlas → Thermostats** on the classic layout ([chapter 15](15-the-atlas.md#heatmap-and-thermostats-pro-or-the-climate--air-quality-add-on)) |
| Vacation Mode & presets | Vacation Mode and the Whole house presets |
| Advanced smart lighting | Power teams: making, changing and removing them, following the day, Sleep, the bedtime, the night light and the wake-up; on the Atlas, WLED's Advanced controls, Automorph, Fit room, Light spread, Scene, Ripple, Hide untouched, fixture shapes with their size and angle, and the type override (with Showcase in its Classic theme as their stage). Placing a light at its real spot is free |
| Wi-Fi coverage | The Wi-Fi coverage tab |
| Looks pack | The Graphite, Ocean, Dusk and Day themes; on the Atlas, Showcase with its themes, the West Coast Forest and look presets |
| Full house activity (listed as Time travel in PadSpan 0.38.300 and 0.38.301) | The day replayed in Traceback on the Atlas map (Traceback → Playback) |
| Presence insights | Locate, Busy Times and Forensics recording (Forensics was sold on its own before; a key that holds it has all of Presence insights) |
| Advanced map creation | AI plan reading ([chapter 19](19-ai-features.md)), a LiDAR scan's doors, windows, furniture and stairs in the 3D house, and floor plans from a LiDAR scan |
| Robot vacuum | Your robovac's map as a floor plan (**🤖 Import from a robovac**, and Setup's **Use your robovac's map**), the robovac on the Atlas and in 3D with its card and cleaning presets, room location runs, **Find mistakes**, Wi-Fi while it cleans (with Wi-Fi coverage), the Beacon improvement program, **Correct guesses room by room** and **What the robovac found** ([chapter 9](09-setup-the-map.md#room-location-runs-with-the-robovac); a walk-through: [Get the most out of your robovac](https://padspan.traks.ca/guides/robot-vacuum/)). Furniture from the robovac's map is in Furnish, which needs PadSpan Pro |

A floor plan from a LiDAR scan and the robovac's features need PadSpan Pro or their add-on (a Bright
Pro key has the robovac's too). Whoever holds one of the two pays 30% less for
the other: buy it from the licence card, which links to the payment at that price, and pay with the
email the key was sent to. The better of that and any sale applies, never both.

Free on every install, with or without them: an alarm going off (in the emergency button, with
nothing to press, and in the red banner), locking and unlocking on the map and in a room's card,
Shades in a room's card, Alert pulse, Traceback's Insights tab, a device's 📍 Locate flash, and a power team already made, as one
light (on, off, dimming, its power and each bulb).

- Your add-ons share one key: buy another with the same email and it joins that key. Enter it here
  like any key; the licence card lists each add-on with its date. An add-on key is not a Pro key.
- Each add-on gets the same 14 days past its date that a key does.
- The 90-day trial is still yours: it keeps the add-on key aside and puts it back when it ends. So does
  an invite's free year ([Invites](#invites)).
- Where a feature is locked, it says what unlocks it: "PadSpan Pro or the … add-on", with the price.
- A key holding only add-ons newer than your PadSpan still reads as an add-on key, never as Pro: the
  licence card says "This add-on needs a newer PadSpan — update PadSpan." Update, and it works.

## Get Pro free by testing it

**Become a tester** (on the licence card, or under **Settings → Tracking → Help improve PadSpan**)
gives you a year of PadSpan Pro free, for people happy to be contacted about trying new things
before they ship. The usage report stays on for that time: it can't be turned off while the
key runs. You give an email and can say what you'd like to test; you see exactly what goes before
anything is sent, and **Stop being a tester** withdraws your sign-up at any time. What is sent and
kept: [chapter 24](24-privacy.md#becoming-a-tester).

Leaving early is part of the deal, and the card and the sign-up say so before you sign up:

| You stop being a tester | Your tester key ends |
|---|---|
| within 2 weeks of signing up | 2 weeks after you stop |
| from 2 weeks to 2 months after signing up | 90 days after you stop |
| 2 months or more after signing up | when it was always going to |

It never ends later than it would have, and days your key already had before (a trial's) are kept.
**Stop being a tester** shows the new end date before you confirm, and the key's email gets a
one-line note of it. A sign-up made before these terms keeps the terms it was made on.

## Invites

Now and then, an install that sends the usage report is invited to **a free year of PadSpan Pro**. It
shows on the Overview and on the licence card, to administrators only. The report stays on for the
free year.

- **Claim my free year**: type an email and the key arrives there. No card, nothing renews.
- **Later**: asks again in a week.
- **No thanks**: final; it won't come back.

Nothing is sent unless you press one of those.

## At most 2 free offers in a row

The free offers are the 90-day trial, a tester's key, an invite's free year and a free year the
developer gives by hand. An email address can take at most 2 of them in a row, and so can a home
(one Home Assistant). Buying any PadSpan key, Pro or an add-on, with that email or on that home starts
the count again. Past 2, the card you used says so in one line, and nothing is issued; a tester
sign-up past 2 is kept like any other, but its key doesn't go out by itself: the developer decides and
writes to you. What the licence server keeps to count them: [chapter 24](24-privacy.md#free-offers).

## Wall screens

A screen opened with `?kiosk=1` never shows trial or invite offers
([chapter 18](18-wall-screens-and-kiosks.md)).
