# 13. Alerts and notifications

[Contents](README.md)

Everything PadSpan tells you about, in one place: what it watches, where the message goes, and how
to turn it on or off.

| What | Where it shows | Turn it on |
|---|---|---|
| A device changes room, arrives home or leaves | Your phone or email | Follow → **Movement Alerts** |
| A leak, smoke, gas or carbon monoxide alarm | A red banner on every PadSpan screen; the room rings red on the Atlas | Always on |
| Your house alarm going off (Home Assistant's alarm panel) | The same red banner on every PadSpan screen, and on the Atlas's emergency button | Always on, in every edition |
| The same alarm, and when it clears | Where your Follow alerts go, and the places added under **Where alarms go** | On by default: **Settings → Atlas → Atlas — Mapped Light Control → Notify when a leak, smoke, gas or CO alarm goes off** |
| A door left open, or a window open in the rain | The room rings amber on the Atlas; a banner on a wall screen | **Settings → Atlas → Atlas — Mapped Light Control → Alert pulse** |
| Vacation Mode ends or is turned off | A Home Assistant notification, where your Follow alerts go, and the places added under **Where alarms go** | Always, while Vacation Mode is used |
| A guest arrives, leaves, or goes into a room they shouldn't | Your phone, or a Home Assistant notification | When you lend a guest tag |
| Yesterday at home: who came and went, guests, the rooms empty longest, lights left on | Your phone, or a Home Assistant notification, each morning | **Settings → Tracking → Phones and guest tags → Yesterday at home** (off unless you turn it on) |
| A message for one person, typed on the map (Tell a person) | A speaker in the room they are in, or else their phone | **Settings → Tracking → Phones and guest tags → Tell a person** (off unless you turn it on; PadSpan Pro) |
| PadSpan couldn't confirm a save | Home Assistant's **Settings → Repairs** | Always on |
| An automation or script still waits for a phone's old tag id | Home Assistant's **Settings → Repairs** | Always on |
| A new stable version | A Home Assistant notification | On by default; see [chapter 3](03-install-update-uninstall.md) |
| Claude's reads pass your monthly limit | A Home Assistant notification | **Settings → AI** (off unless you set it) |

PadSpan sends to your phone or email through Home Assistant's own **notify** services. For a
phone, that is the Home Assistant Companion app. For email, a mail integration such as SMTP. Set
them up in Home Assistant first, under **Settings → Devices & services**.

## What a tap opens

Tap a PadSpan notification on your phone and the Home Assistant app opens the page it is about:

| The notification | Opens |
|---|---|
| A device moved, arrived or left | **Follow** on that device |
| A leak, smoke, gas or CO alarm, and when it clears | The **Atlas**, where the alarm and its **Reset** are |
| The robovac's beacon fell off | That robovac's card on the Atlas, where **It's back on** is |
| Vacation Mode ended or was turned off | The **Atlas** |
| A guest notice | **Guests** |
| Yesterday at home | **Traceback** on that day |

It works while PadSpan is already open, too. **Send Test** in Follow carries the same link, so you can
try the tap. With the Atlas's own page switched off, the Atlas ones open the **Overview** instead, and
no robovac card opens there (unless your Overview is the Atlas: **Show the Atlas as Overview**).

- **Email** (Home Assistant's SMTP or Gmail): the address is on the last line of the message, if Home
  Assistant has an address that works from outside your home (**Settings → System → Network**, or Home
  Assistant Cloud). Without one the message has no link.
- **A Home Assistant notification**: a link at the end of its text, **Open in PadSpan**.
- **Anything else** (Telegram, a notify group and so on) gets the message as before, with no link,
  whatever it is called.
- With **Who sees PadSpan** set to administrators only ([chapter 21](21-users-and-security.md)), a phone
  signed in as someone who isn't an administrator gets the message without the link, because the page
  wouldn't open for them. An email still carries the address, because PadSpan can't tell who reads it;
  the page opens only for an administrator.
- **A phone picked as a notify entity** gets the link through the Companion app's own notify service for
  that phone. If there is none for it (two phones with the same name in the app share one, and only one
  of them has it), or that service fails, the message goes to the phone you picked without the link.
- A message sent with **Tell a person** has no link.

If Home Assistant refuses a message with its link, PadSpan sends it again at once without the link. It
can't see what happens after Home Assistant has taken the message, on the way to the phone.

## Movement alerts (Follow)

Tell you when a device moves from room to room, arrives home, or leaves.

1. Open **Follow** and pick the device under **Choose a tag to follow**.
2. Under the device's card, find **Movement Alerts**.
3. Choose where alerts go, under **Send to**. Each row is one place:
   - **Your phone** (or any other notify target): pick it in the list. No address is needed.
   - **An email address**: leave the list on **Pick where to send** and type the address in **or an
     email address**. Your mail service sends it: when the alert goes, PadSpan uses the first of Home
     Assistant's SMTP or Gmail services (or the SMTP entity that is that mailbox) that takes it. The
     address is the one told, not the service, so it is still mailed when one mail service is down
     and another is up. With no mail service at all, saving says so.
   - **A target with an address beside it** tells that target the address, as alerts saved before did.
     For a new row this needs a mail service, or a group with one in it; for a phone, saving says to put
     the address on a row of its own. A row saved before the update is kept as it is, whatever it is.
   - **Add another place** sends to more than one. An address is one more place, told as well as the
     others, never instead of them.

   Under the rows, **Goes to:** names every place. Nothing is ever picked for you: an alert with no
   place chosen is not sent, and **Save** says so. Its words suggest the target Auto-detect used to
   pick, with **Use** to take it.
4. Tick what you want to hear about. In Basic: **Alert me when … moves**, **… arrives home**,
   **… leaves**. In Advanced: **Alert on every room change for "…"**, **Alert when "…" arrives
   home**, **Alert when "…" leaves**, and **Only alert for these rooms (unchecked = all):** to watch
   only some rooms (an alert then comes when the device goes into one of them).
5. Choose **Save**. Nothing is active until you save it; the card then shows **Active**.
6. **Send Test** sends one now, to exactly the places shown, and says for each one that didn't get it
   why (unavailable, not found in Home Assistant).

What the messages say:

- **PadSpan: Alex's phone moved**: "Alex's phone moved from Kitchen to Hall".
- **PadSpan: Alex's phone arrived**: "Alex's phone arrived (Kitchen)".
- When it leaves: "Alex's phone left".

**Alerts set to Auto-detect before 0.38.375.** Auto-detect worked out whom to tell each time an
alert was sent: the first notify target with "mail" or "smtp" in its name, else the first there was,
and an address typed beside it by its own rules. So who was told could change when a notify target
was added, renamed or removed. After the update PadSpan saves each such alert with the places it
was going to, once:

- **Not at once.** It waits until Home Assistant has finished starting, PadSpan's files are loaded,
  every integration that may give a notify target is loaded (one still setting up, retrying or failed,
  such as a mail account whose login expired, keeps it waiting: once fixed, 0.38.374 would send to it
  again), and no SMTP notify entity is unavailable; then it reads the house twice a minute apart and
  saves only when both readings agree. It counts every notify target the house has, also one whose
  integration has not given it a state yet. Until it has saved them, every alert and notice goes where
  0.38.374 sent it, by 0.38.374's own code (a target that refuses passes to the next, as it did).
- **It always says why it waits.** Settings (**Where alarms go**) and the Follow form name what it waits
  for: an integration, an SMTP entity, or the targets that came and went between two readings. The wait
  ends when that integration is fixed, or disabled if you don't use it. An entry left by an integration
  that is no longer installed, or one you disabled or ignored, never makes it wait. If something stays
  broken for good, an administrator can press **Save now** under **Where alarms go**. It is there once
  Home Assistant has finished starting, not in its first minutes, when every integration is still
  loading. It first shows, by name, what PadSpan would save at that moment and keep: where alarms would
  go, the places of each alert still waiting (and which would get no place), each address typed with an
  alert that nothing can mail now (saved now, it gets neither that alert nor the alarms), and what is not
  loaded and so left out, named as Home Assistant names it. Waiting until that loads may give other
  places. **Save these places** then saves exactly that, the same way as when the house settles. If what
  it would save changed in between, it saves nothing and shows the new list. Afterwards each alert's form
  says an administrator pressed Save now and its places are what PadSpan could pick at that moment,
  and an address left out says it is not among that alert's places and to add it on a row of its own and
  save; while nothing in Home Assistant can mail it, the form says that save is refused until something can. Someone who may not change alerts (a member while
  Enhanced security is on) reads each alert's events and rooms and how many places it goes to, with "An
  administrator sets where it goes" (or that none is picked yet): never an address or a notification target, and
  no Save, no Delete, no Send Test and nothing to edit. For an alert, picking
  its places ends the wait for it at once: the automatic pick no longer gets it. For alarms, places you
  add under **Where alarms go** are told as well as the automatic pick, not instead of it, until the
  house is saved; giving your Follow alerts their places changes where alarms go at once. **Send Test**
  on an alert still waiting goes where the alert goes, and says so. While an alert waits, its form shows
  the automatic pick that PadSpan will save as its places, and the places alarms go to through it.
  Saving that form without picking a place keeps its places as they are, also if PadSpan saved them
  while the form was open, and changes only what else you changed; after a save the form shows what was
  saved. In the seconds before PadSpan's
  alerts have loaded at a start (in any house, saved or not), where a notice goes cannot be known: an
  alarm, the robovac's beacon notice or Vacation Mode's goes to nobody and only shows in Home Assistant's
  own notifications, and is sent once to all its places as soon as they have loaded. If they fail to load
  (the file can't be read at all, a disk fault for example), that wait would never end: until Home Assistant is restarted, such a notice goes
  at once to the places saved in Settings (**Where alarms go**: the ones you added, and the one PadSpan
  kept at the update, but never Vacation Mode's notice to that one), once, and Settings says so. With no
  place there it shows only in Home Assistant's own notifications and on the red banner. Two things it cannot see: a mail platform set up in YAML that
  failed once at the start and never retries, and a custom integration that registers its notify
  services long after the start.
- **Then for good.** After the save the old pick sends only for an alert from before the update that
  comes back later (see below), until that one is saved too. An alert that has no place later (one
  changed back to Auto-detect in 0.38.360, say) tells nobody, and the form says so; a new alert always
  needs a place. The form shows the places with **PadSpan picked this when it was updated: it is
  where these went until then. You can change it.** Nobody new is told and nobody stops being told. An
  alert saved with no place of its own whose address still gets your alarms says so: **Alarms go to …
  through this alert.** **Remove** beside that line takes those places off the house's alarms. It first
  says who stops being told through this alert, who is then no longer told of alarms at all, who is still
  told another way, and who is newly told: alarms read the places of the first five alerts whose places
  differ, so with more than five the next alert's place joins them, and with no Follow place left the
  place PadSpan kept at the update stands in. Then it says where alarms go afterwards (your other Follow alerts'
  places, the places in Settings, or in red: nobody, so they show only in Home Assistant's own
  notifications), and asks once more. Nothing else about the alert changes. While an alert still waits,
  its line describes the automatic pick and has no Remove: picking its places ends that. An address typed with it that nothing in the house could mail at the update was never told, and the form says
  so until you put it on a row. A house with no notify target
  at all is saved to nobody: alerts send nothing, as before, and a target added later is never picked
  for them. You pick.
- **Room changes never sent stay unsent.** An alert with no address and no target never sent its room
  changes. It keeps **Alert on every room change** ticked, the form says its room changes go to
  nobody, and saving it sends them to its places.
- **Once saved, if the first place fails, nothing stands in.** Before, the next target, then the old pick,
  were tried.
- **Going back to 0.38.360 or 0.38.374.** An older PadSpan reads only two fields of each alert, one
  target and one address, and sends both alerts and alarms by them. The update never writes those
  fields, and saving an alert with its places as they were keeps them. When you change an alert's
  places, they get one of them that the older version sends to without picking anyone: the first with a
  target, or an address with the mail service that mails it now (an address alone would read there as
  Auto-detect, which may tell the old pick). What it does with the choices it does not know:
  - an alert with several places sends only to that one;
  - it knows nothing of **Where alarms go**: places you added there get no alarms, and the place PadSpan
    kept for a house whose Follow alerts give none is picked again there, also if you removed it;
  - for alarms it reads one target and one address from each of the first five alerts that differ in
    them; this version reads all the places of the first five alerts whose places differ;
  - an alert PadSpan saved with the automatic pick is on Auto-detect there again, so it is picked anew at
    each send, as before the update;
  - an alert still waiting for the update's save goes there as it went before the update;
  - **Remove** beside **Alarms go to … through this alert** is not known there: the places it took off
    the alarms get them again.
- **An alert from before the update that comes back later** (a backup of your alerts restored, one made
  in an older PadSpan after going back to it) is saved with its old pick in the same way, and goes where
  0.38.374 sent it until then. One that was saved and then set to Auto-detect in an older PadSpan tells
  nobody back here until you pick its places, and the form says so.

A page still open from before the update is asked to reload when it saves. **Send Test** checks a row as
**Save** does, so a row saved before the update tests as it is kept. The usage report, if you turned it on, says
whether the house is still waiting, and why, in one word; and as numbers, how many alerts the update
saved with a place or with none, how many have places you picked or none, how many still wait, how
many have only a target chosen outside this version's form (before the update, or later in an older
PadSpan), and how many an older PadSpan set back to
Auto-detect (these add up to all your alerts); and how many alerts, not counting tests, went by the old
rule, to their places or to nobody; how many alarms went to the places saved in Settings because the
alerts failed to load; whether the house was saved with **Save now**; and how many alerts' shares of the alarms were removed. Never a name, a target or an address. Someone who is not an administrator sees in **Where
alarms go** only that an administrator chooses where alarms go, and what PadSpan waits for without names.

Some rules:

- **At most one room-change alert a minute for each device.** A move inside that minute isn't lost:
  when the minute is up, one alert says where it went, from the room last reported.
- **Arrive and leave** use the same away timeout as the Away badge, 5 minutes unless you change it
  in **Settings → Tracking → Rooms and timing → Home/Away Timeout**.
- **No alert after a restart.** A device's first room after Home Assistant starts isn't a move.
- **A guest tag that is lent** sends its stay's notices instead (below), not these.

**Manage → Events** has the same alerts for every device in one place: **Saved Alerts** lists each
one, where it goes, with a delete button, and **Configure Alerts** sets up room-change alerts for any
tracked device with the same rows, with **Test Notification**.

Arrive, leave and room changes also fire Home Assistant events (`padspan_device_arrived`,
`padspan_device_departed`, `padspan_room_change`), for your own automations: see
[chapter 14](14-home-assistant-reference.md).

**No alert arrives?** Use **Send Test** first: it says, for each place, what went wrong. If no notify
service is listed at all, add the Companion app (for a phone) or a mail integration in Home Assistant. More in
[chapter 26](26-troubleshooting.md).

## Leak, smoke, gas and CO alarms: the emergency latch

PadSpan watches every Home Assistant binary sensor of the kinds **moisture** (a water leak),
**smoke**, **gas** and **carbon monoxide**, placed on the Atlas or not.

The moment one reports an alarm:

- **The alarm latches.** It stays alarming in PadSpan for **2 days, or until someone resets it**,
  even if the sensor itself goes quiet again. A short burst of wet is still a real leak. If the
  sensor is **still wet** when the 2 days are up (or gives no reading: unavailable or unknown is not
  dry), the alarm stays until the sensor reads dry, or until someone resets it. The same goes for
  a smoke, gas or CO alarm that is still going off.
- **A red banner** (🚨 and how many are active) shows on every PadSpan screen, not just the Atlas,
  with each alarm's name and a **Reset** button. On a phone it is a small 🚨 pill in the top bar.
- **On the Atlas**, the sensor's room rings red. The sensor says what it found (**WET**, **SMOKE**,
  **GAS**, **CO**), and **ALARM** while latched.

**Reset** asks once more (**Yes** / **No**), so a stray tap can't dismiss a real alarm. Resetting
only clears PadSpan's memory of the alarm; it never touches the sensor's real state. A sensor that
is still alarming stays red on the Atlas, and the banner comes back the next time it goes into
alarm.

While the sample house is showing, the banner still shows your own house's alarms, with **Back to my
house** in place of Reset.

### Rain sensors are not leaks

Some weather stations and rain sensors report rain as a **moisture** sensor, the same kind a leak
sensor is. PadSpan never makes a leak alarm of these:

- **The Atlas's rain sensor**: the one chosen in the Atlas's outdoor weather settings.
- **A rain sensor of an integration that reports rain this way**: WeatherFlow Forecast's "Is
  Raining" (HACS), a Velux window's rain sensor, Ecowitt's piezo rain state, Homematic IP's rain
  sensor, and the rain sensors of Rachio and Hydrawise. Ecowitt's and Homematic IP's own leak
  sensors are still leak sensors.

Nothing else is left out by itself: where a sensor is does not matter, so a leak sensor in a shed
or a pool house counts like any other. Smoke, gas and CO alarms are never left out this way. An alarm that was already on when a sensor
was left out stays until it ends or someone resets it; only its next time going wet makes no alarm.

**See and change what is left out.** **Settings → Atlas → Atlas — Mapped Light Control → Not counted
as leak sensors** lists every moisture sensor PadSpan leaves out, each with its reason: **The
Atlas's rain sensor**, **A weather integration's rain sensor** or **Marked: not a leak sensor**. An
administrator can press **Count it as a leak sensor** on one left out by itself (a weather station's
sensor that really is a leak sensor, say): it is then counted whatever these rules say, and it is
listed under **Counted as leak sensors by choice** with **Back to automatic**. If it reads wet at
that moment, its alarm comes at once.

**Not a leak sensor.** Any other moisture sensor that is not a leak sensor (a plant's soil sensor,
say) can be left out by hand: on its leak alarm, an administrator presses **Not a leak sensor**,
then **Yes, not a leak sensor**. The button is in the red banner beside Reset, and on the sensor's
row in the Atlas's room card and device list. Its alarm goes at once, with no "cleared"
notification, and it never makes a leak alarm again. It still reads **WET** or **DRY** on the Atlas.
To undo it: **Count it again** in the same Settings list (if it reads wet then, its alarm comes at
once).

### The notification

PadSpan sends a notification when an alarm latches. It is on by default; turn it off or on in
**Settings → Atlas → Atlas — Mapped Light Control → Notify when a leak, smoke, gas or CO alarm goes
off**. It saves as soon as you tick or untick it.

- **One when the alarm goes off**: **PadSpan: Leak alarm**, "Leak alarm: Sink sensor in the
  Kitchen, at 14:05. …". Nothing more while it stays latched, however often the sensor goes off and
  on again.
- **One when it clears**: **PadSpan: Leak alarm cleared** when someone presses Reset, or **PadSpan:
  Leak alarm ended** when the 2 days are over without a reset. If Home Assistant was off at that
  moment, it comes when Home Assistant starts again. Deleting the sensor sends nothing.
- **One if it is still on after 2 days**: **PadSpan: Leak alarm still on**, when the sensor still
  reads wet (or gives no reading) at the end of the 2 days. Then **PadSpan: Leak alarm ended** once
  it reads dry, or **cleared** when someone resets it. Never twice, even across restarts.
- **Where it goes**: where your Follow alerts are set to send (up to five of them), read when the
  alarm goes off, so a phone changed in Follow gets the next one. **Settings → Atlas → Atlas — Mapped
  Light Control → Where alarms go**, below the switch, shows those places, and **Also send them to**
  adds places of your own (an administrator's, with **Save**). The robovac's beacon notice goes the same
  way, and so does Vacation Mode's notice.
- **When your Follow alerts give no place**: before 0.38.375 alarms went to the target Auto-detect picked
  then. Every house from before saves that target once, as above, and Settings shows it with **PadSpan
  picked this when it was updated** and **Remove**. It is used whenever no Follow alert gives a place,
  never for Vacation Mode (which had none). A new install has nobody there. Each person gets a notice
  once, however many places reach them.
- **While the house waits to be saved**, alarms go where 0.38.374 sent them, and to the places added
  under **Where alarms go**, at once.
- With nobody to send to, or when none of them can take it (unavailable, refused, gone), it shows in
  Home Assistant's own notifications, which only your household sees, and Settings asks you to pick.
  An alarm shown that way while PadSpan's files were still loading is sent to its places once they
  are saved. Nothing else ever stands in.
- **If PadSpan's alerts fail to load** at a start (the file can't be read at all, a disk fault for
  example; not just the first seconds), the Follow alerts' places can't be read. Until Home Assistant is restarted, alarms go to the places saved
  in **Where alarms go**: the ones you added, and the one PadSpan kept at the update (Vacation Mode's
  notice only to the ones you added). Each is sent once. **Where alarms go** says so and names them,
  and you can add a place there. With none, alarms show only in Home Assistant's own notifications and
  on the red banner. A damaged file is not this: PadSpan sets it aside and starts with no alerts, so
  alarms go by the usual rule, to the place PadSpan kept at the update and the places you added.
- An alarm that latched before this notification existed, or while it was off, sends nothing when
  it clears.

The notification goes through PadSpan. For an alarm that must reach you even when PadSpan is not
running, also use a Home Assistant automation on the sensor itself.

## Your house alarm on the emergency button

If Home Assistant has an alarm panel (an `alarm_control_panel` entity: Alarmo, or your alarm
system's own integration), PadSpan puts it inside the Atlas's round emergency button, at the top
right of the map. The button changes with what your house has:

- **Emergency lights, no alarm**: the red **Test emergency lighting** button, as before.
- **An alarm, no emergency lights**: the alarm's own button, a plain ring around its shield.
- **Both**: the red emergency ring with the alarm's shield as its centre. Pressing the centre or the
  ring opens the button's card, the alarm on top and the emergency lights below. The lighting test
  then starts from **Start test** in the card, so a hand going for the alarm never starts it.
- **Neither**: no button.

The emergency lights test, and arming and disarming, need PadSpan Pro or the Alarm & security add-on
(a Bright Pro key keeps them). Without either, the button is there only while the alarm goes off.

**When it goes off**, in every edition, free too:

- A row in the red banner on every PadSpan screen: "Alarm going off: House · Back door". On a phone,
  the 🚨 pill in the top bar counts it.
- The shield in the emergency button turns red and pulses; its card says the same.
- The sensor that set it off is named when the alarm says which one (Alarmo does). Otherwise only
  the alarm is named.

**Its state, arming and disarming** (PadSpan Pro, the Alarm & security add-on or PadSpan Bright Pro):

- The shield in the button shows the alarm's state by its colour: grey disarmed, blue armed, amber
  pending, red going off. Hold the pointer on it for the state in words: **Disarmed**, **Armed
  home**, **Armed away**, **Armed night**, **Armed vacation**, **Armed custom bypass**, **Arming**,
  **Pending**, **Disarming** or **Triggered**. With several alarms it shows the most pressing state,
  and the pointer shows each one.
- Press the button for its card, the alarm on top. While an alarm is disarmed: **Arm home**, **Arm
  away**, **Arm night**, **Arm vacation** and **Arm custom bypass**, only the ones that alarm
  supports. While it is armed, arming, pending or going off: **Disarm**.
- **Every arm and disarm asks first** ("Arm away: House?", "Disarm House?"), so one stray press does
  nothing. When the alarm wants a code, the question has a field for it (numbers only when the code
  is a number). The button does nothing until a code is typed. PadSpan never keeps the code.
- **A wrong code**: Home Assistant refuses it, and PadSpan says what Home Assistant said ("House
  refused: Invalid alarm code provided"). The alarm stays as it was.
- **Who can**: anyone whose Home Assistant login can use the alarm, as with unlocking a door from the
  Atlas, on wall screens too. Nothing on the card leads off the page.
- Hiding the Test emergency lighting button (Settings → Atlas → Atlas — Mapped Light Control →
  **Show the Test emergency lighting button on the Atlas**) hides the test only; the alarm's button
  stays.

## Alert pulse (Atlas)

Off until you turn it on: **Settings → Atlas → Atlas — Mapped Light Control → Alert pulse**. It saves
as soon as you tick it.

With it on, the Atlas rings a room in amber when:

- a window or cover (a blind, shade, shutter, awning) is **open while it rains or snows** (from the
  Atlas's own weather; see the [Atlas guide](../ATLAS_GUIDE.md#outdoor-weather));
- a door, window, garage door, gate or cover the Atlas shows has been **left open** for more than 6
  hours.

On a wall screen (`?kiosk=1`), a banner across the top names the worst alert and where it is
("Leak · Laundry", "Window open in the rain · Bedroom"), with how many more, until it clears. The
order, worst first: smoke, gas, CO, a leak, an opening in the rain, a door left open.

## Vacation Mode notices

Vacation Mode (PadSpan Pro or the Vacation Mode & presets add-on) runs your lights while you're away ([Atlas guide](../ATLAS_GUIDE.md)).
It tells you when it stops:

- **PadSpan: Vacation Mode ended**: it reached the end date set for it.
- **PadSpan: Vacation Mode turned off**: someone turned it off. The message says when, who, and from
  which app or browser: "Vacation Mode was turned off Nov 21, 18:40 by Alex from the iPhone app. If
  nobody meant to, turn it back on in Whole House Presets: within 3 weeks it carries on with the
  routine it was using." A Factory Reset says so too.

The notice is a Home Assistant notification, and goes as well where your Follow alerts go and to the
places added under **Settings → Atlas → Atlas — Mapped Light Control → Where alarms go**.

`binary_sensor.padspan_vacation_mode` and the `padspan_ha_vacation_mode` event are there for your
own automations.

## Guest notices

When you lend a guest tag (**Guests → Lend to a guest**; guest tags are on in
**Settings → Tracking → Phones and guest tags**), the stay has its own notices:

| Notice | When |
|---|---|
| **PadSpan: Sam arrived** | The tag is heard in the house, if **Tell me when they arrive** is ticked. |
| **PadSpan: Sam left** | The tag is no longer heard, if **Tell me when they leave** is ticked. A low battery can look the same as leaving. |
| **PadSpan: Sam in the Office** | The guest is in a room you set as off-limits (**Rooms they shouldn't go into**) for half a minute. |
| **PadSpan: Sam's stay ended** | At the stay's planned end, or after a week without the tag being heard. |

- **Tell me when they arrive** and **Tell me when they leave** start ticked.
- **Send notices to**: a phone or other notify target, or **A Home Assistant notification**. A new
  stay starts with the one the last stay used, as long as it is still in the list. With no stay before
  it, or finished stays not kept at all, it starts with **A Home Assistant notification**.
- **Quiet hours**: no arrive or leave notices then. Off-limits notices still come.

Every one of these also fires the `padspan_ha_guest` event. The [Guest tags guide](../GUEST_TAGS_GUIDE.md)
has the rest.

## Yesterday at home

One short message each morning about the day before. Off until you turn it on in
**Settings → Tracking → Phones and guest tags → Yesterday at home** (an administrator only).

- **Send it at**: the time, in Home Assistant's time zone (08:00 to start with). If Home Assistant
  is off then, the message goes when it is back, the same day. Turned on after today's time, the
  first message comes tomorrow.
- **Send it to**: a phone or other notify target (the list Follow alerts use), or
  **A Home Assistant notification** (the default).
- **What it tells**: tick the lines you want.

| Line | What it says |
|---|---|
| **Who came and went, and when** | Each named device that left or came back: "Alex's phone left 08:09, back 17:40". Missing from Traceback for more than 15 minutes counts as leaving; a shorter gap doesn't. |
| **Guest tags that arrived or left** | A tag lent to a guest, during the stay: "Jordan (Guest tag 1) left 09:59, arrived 14:00". Needs guest tags on. A guest tag is never in the line above. |
| **The rooms empty longest** | The three rooms with the longest stretch with nobody in them: "Garage all day; Living room until 17:40 (17 h 40 min); Kitchen from 08:09 (15 h 51 min)". |
| **Lights left on in rooms where nobody was** | A light that was on for half an hour or more, in all, while its room was empty: "Ceiling light (Kitchen) 1 h 51 min". |

The figures are Traceback's for that day, midnight to midnight. The message ends with a link that
opens Traceback on that day, every device, so you can play it back:
"Traceback for the day: https://…/padspan-ha?view=traceback&from=…&to=…" (in a Home Assistant
notification, **Open in PadSpan**).

A day with nothing for the lines you ticked gets **Nothing to report.** and the link, never an
empty message. One message a day: the day is marked as told before the message goes, so a restart
never sends it twice, and one that failed (a phone renamed, say) isn't sent again either. The log
says why.

Worth knowing:

- The rooms are the rooms with a receiver, and any room Traceback had someone in that day.
- Anything Traceback follows counts as someone in a room, as it does in **Traceback → Insights**:
  keys left on a hook keep the Hall from being empty.
- Lights come from Home Assistant's history, matched to a room by their Home Assistant area.
- The empty rooms and lights lines need Traceback to have been recording before the day began, so
  a new install leaves them out on its first day.
- The message is in English, as all of PadSpan's notifications are.

## Tell a person

A message for one person, said where they are. It is not an announcement to the whole house. Off
until you turn it on in **Settings → Tracking → Phones and guest tags → Tell a person** (an
administrator only; PadSpan Pro). People must be on the map: **Show people**
([chapter 16](16-live-aboard.md#turning-it-on)). It needs Home Assistant 2024.10 or later: on an
older one the switch can't be turned on, and its card says so.

1. On the Atlas, on the flat map or in Live Aboard, tap a person and press **Tell…** on their card.
2. **To** lists every person in Home Assistant, each with where a message would go now. Pick one,
   type the message (300 characters at most) and press **Send**.

| Where they are | What happens to the message |
|---|---|
| Home, in a room with a speaker that can speak | It is said on that speaker, with the sender's Home Assistant name first: "Sam: dinner is ready". |
| Home, with no such speaker near | It goes to their phone, as a notification from the sender. |
| Out | It waits until they are home, 12 hours at most, and is then said or sent as above. |
| Home, with neither such a speaker nor a phone | It isn't sent, and PadSpan says so at once. |

- **A speaker that can speak** is a Sonos, Music Assistant or Squeezebox player matched to the room
  in Audio ([chapter 15](15-the-atlas.md#audio)) that Home Assistant says can play an announcement,
  or an Assist satellite in the room's Home Assistant area. These give the music back after the
  message. A player that can't play an announcement (a Squeezebox player on some Home Assistant
  versions, 2025.1 among them) and any other kind of player (Google Cast, HEOS, a TV) would stop
  the music, so a player that gives it back speaks first. They speak only while they are off or
  idle, with no music to stop; while one plays or is paused, the message goes to the phone.
- **Their room** is the room of their phone, watch or tag as PadSpan hears it. A room last heard
  over a minute ago, or one only a Home Assistant tracker gives, isn't used: the phone instead.
  While someone walks from room to room PadSpan waits for their room to settle, 45 seconds at most,
  then uses the phone. Someone who comes home gets a minute and a half to reach a room with a
  speaker.
- **Their phone** is a phone with the Home Assistant app that is one of the person's device trackers
  in Home Assistant (**Settings → People**).
- **Speak with**: the text-to-speech entity that says the message. Left alone, it is the first one
  Home Assistant has. With none, every message goes to the phone.
- **Quiet hours (the phone instead)**: between the two times nothing is said aloud.
- A message that waits shows on that person's card, with **Cancel**, to the user who sent it. An
  administrator can cancel anyone's. One that is being said or sent at that moment can no longer be
  cancelled. At most 5 messages wait for one person, and 20 in all; several for one person are
  said one after the other, the oldest first.
- Anyone signed in to Home Assistant can send, a wall screen's user too: one message every 5
  seconds each, and at most 6 messages to one person in a minute from everyone together.

What PadSpan keeps: a message's words only until it is delivered. One said or sent at once is
never written to disk by PadSpan. One that waits is kept in Home Assistant's `.storage` folder
(`padspan_ha.tell`) until it is delivered or cancelled, or 12 hours have passed; then its text is
deleted. Until then it is inside Home Assistant's own full backups, and never in a PadSpan backup.
Turning Tell a person off, or a factory reset, deletes what waits. PadSpan writes no message to
the log, and the usage report only counts them.

What Home Assistant keeps: its own record, which PadSpan can't prevent or delete. The call that
says or sends a message is stored by Home Assistant's recorder with the message's words, as it is
for any automation that speaks or notifies, for as long as the recorder keeps events (10 days
unless you changed it). That record is in Home Assistant's database, and so in its backups. The
words themselves are handed to Home Assistant's text-to-speech and notification services: a cloud
voice, and any notification to a phone, take them out of the house as those services do
([chapter 24](24-privacy.md)).

### Announce in a room

With Tell a person on, a room's sheet has **Announce…**: tap the room on the Atlas, on the flat map or
in Live Aboard, press **Announce…**, type the message and press **Send**. It is said in that room,
whoever is there, with your Home Assistant name first, on the same speakers as a message for a
person: the room's Assist satellite, else a matched speaker that gives the music back, else one that
is off or idle. A room with nothing that can speak says so at once: nothing goes to a phone and
nothing waits. Quiet hours, the switch and the limits are Tell a person's.

The Atlas's rail has **📢** too while Tell a person is on. It opens Announce with the rooms that can
speak now as buttons, so no room has to be found on the map. A screen picks the room it announced
in last again.

**Speak instead of typing.** Where the screen's browser may use a microphone, Announce has
**🎤 Speak**: say the message, and Home Assistant's own speech-to-text (the one of its preferred Assist
pipeline, in Home Assistant's voice assistants) writes it into the box. Read it,
then press **Send**: nothing is sent by speaking. A browser allows a microphone only over https. A
wall screen that opens Home Assistant over http needs Chrome started with
`--unsafely-treat-insecure-origin-as-secure=http://<your Home Assistant address>:8123`, and
**Allow** pressed once when it asks for the microphone.

## Repairs

PadSpan raises two kinds of Home Assistant repair, under **Settings → Repairs**:

> **PadSpan could not confirm a save (…)**: PadSpan saved its data, but the file on disk does not
> hold what was saved, or could not be read back.

The latest changes may then be only in memory, and lost at the next restart. Check that the disk
Home Assistant runs on isn't full or read-only, and look for the error in Home Assistant's log. The
notice goes away by itself the next time a save is confirmed. It is kept over a restart.

> **Automations wait for old PadSpan tag ids**: an automation or script still waits for the tag id an
> earlier version sent a phone's room changes under (`padspan_irk_` and the phone's key).

A phone's room changes now go under its PadSpan ID ([chapter 14](14-home-assistant-reference.md)), and
PadSpan removed the old tags, which showed the key to everyone signed in. The notice names each
automation and script and the new tag id to put in it. It is worked out again at every start and
whenever automations are reloaded, and goes away once none waits for an old id. A script you change is
checked at the next start or automation reload: Home Assistant says nothing when scripts reload.

## Other Home Assistant notifications

- **PadSpan HA update available**, once for each new stable version. To turn it off:
  **Settings → Tracking → Privacy, updates and feedback → Update Check**. See
  [chapter 3](03-install-update-uninstall.md).
- **PadSpan: AI credit**, once a month, when Claude's reads by PadSpan pass the share you chose of
  the monthly credit you typed in **Settings → AI** (**Your AI: Warn me**). Off unless you set both.
- **padspan_ha.dump_devices**: the list of named devices, when you call that service yourself.

## Inside the panel only

These show in PadSpan and send nothing:

- **The status dot** in the top bar, amber or red when something needs a look. See
  [chapter 12](12-the-screens.md#health).
- **Health → Problems found**: the checks of your whole setup.
- **Calibration Accuracy Reminders** (**Settings → Tracking → Positioning and calibration**, off by
  default): a reminder in the panel when calibration has gaps or is getting old.
