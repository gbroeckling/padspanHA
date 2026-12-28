# 21. Users and Enhanced security

[Contents](README.md)

PadSpan uses Home Assistant's own users. There are no PadSpan accounts or passwords: what someone
may do in PadSpan follows from whether their Home Assistant user is an **administrator**.

## Who can open PadSpan

Every Home Assistant user can open PadSpan and the sidebar Atlas, and see everything on them, unless an
administrator keeps both for administrators ([below](#padspan-for-administrators-only)).
Household members can always use the lights, the emergency lighting test, the house alarm on the
emergency button (as far as their Home Assistant login can use the alarm) and Follow's test
notification, change the theme, and change the choices kept in their own browser (Map or 3D, what the
Atlas shows, Basic or Advanced).

## What always needs an administrator

Whatever the settings, only an administrator can:

- list, make, restore and delete backups, and factory reset;
- add, remove, test or look for IRKs (phone keys);
- add, replace, measure or delete floor plans (an uploaded picture, a blank plan or a scan), and
  import a Sweet Home 3D or RoomPlan file, a robovac's map or a PadSpan Bright house;
- the house layout's bigger steps: locking or unlocking a floor, re-anchoring or moving a plan,
  moving what was placed on a plan along with it, resetting the receiver and beacon positions, filing
  receivers into rooms, adding or deleting a Home Assistant area, and deleting an entity;
- clear all calibration (or one plan's), make PadSpan work out a moved device's position afresh, and
  reset a receiver;
- add, change or remove sub-zones, and clear Live Aboard's furniture or withdraw it from the
  shared library;
- the AI features: every AI map-building and plan-reading step, its usage figures, and the Live
  Aboard switches that let data leave the house (the shared furniture library), the AI Task and the
  AI spending limits;
- make, list, replay and delete recordings, and use Forensics (look at, clear);
- the PadSpan Pro licence: enter or show the key, start the trial, the homes on the key, and answer
  a free-Pro invite;
- turn the usage report on or off, send it now or reset its id, and sign up as a tester;
- turn guest tags on, lend a tag and end a stay;
- turn Tell a person on or off and change its settings, and cancel someone else's waiting message
  (anyone signed in can send one, and cancel their own);
- make and change power teams;
- turn Vacation Mode on or off, and change its options;
- WLED: change a light's own settings, its matrix, who runs it, teams, and remembered looks;
- set the ESPresense Companion address and import from it;
- reload PadSpan, and read its quiet-error counts;
- turn Enhanced security on or off, and choose who sees PadSpan.

Someone who isn't an administrator is told so when they try.

## PadSpan for administrators only

**Settings → Tracking → Privacy, updates and feedback → Who sees PadSpan → Administrators only.** Off in
every home until an administrator turns it on. While it is on, PadSpan HA and the Atlas are in the sidebar
for administrators only: nobody else finds them there, and their addresses don't open for anyone else. It
takes effect at once, in both directions, without a restart.

- A wall screen or tablet signed in as someone who isn't an administrator loses the Atlas too. Leave this
  off in a house with one.
- It covers PadSpan's own two pages. The room sensors, trackers and lights PadSpan makes are ordinary Home
  Assistant entities, so everyone signed in can still see those on dashboards and in Home Assistant itself.

## Enhanced security

For homes where other people have Home Assistant accounts.
**Settings → Tracking → Privacy, updates and feedback → Enhanced security.** It is off until an
administrator turns it on, a new install too; a home that already has it on keeps it on.

PadSpan 0.38.270 to 0.38.367 turned it on by itself at a new install's first run, and before that it
did less (it left the entities alone). Since then PadSpan notes each change of the switch: when, on or
off, and how (the Settings card, the question below, a restored backup or a factory reset). A home
that has it on with no change noted has made no choice PadSpan knows of, whenever it was set up. Its
administrator sees one card on the Overview, **Enhanced security is on: keep it?**, with **Keep it
on** and **Turn it off**, and until it is answered nothing is hidden in PadSpan's entities: they are
as with the switch off. **Keep it on** hides their radio data at once, as below; **Turn it off** turns
it off. Either answer is kept and the card does not come back; changing the switch in Settings
answers it too, and turning it on there is a choice of its own, so the entities follow at once. With
the usage report on, the report says only how the question was answered (`kept`, `off`, or not yet).

While it is on, only an administrator can change how PadSpan is set up for the home:

- devices: merging, deleting, renaming and labelling them;
- calibration points and the calibration model;
- the house layout: rooms, receivers, lights, beacons, walls, floor heights and map details;
- receiver signal adjustments, and turning receivers off or marking them lost;
- Follow alerts, phones added for tracking, and Find My links;
- clearing history, forgetting lost items and suspending learning;
- Live Aboard edits, sharing to its library and its photo reader;
- PadSpan's log;
- settings that apply to the whole home (the update check, positioning and the rest), and display
  settings that change every screen (quiet mode, the Atlas as Overview, the Atlas layout and its
  Showcase theme).

Someone who isn't an administrator also gets, from each of PadSpan's screens, only what that screen is
allowed to show them: where people and things are (the room, the floor, the spot on the map), names,
states and counts. PadSpan keeps one list for each screen of what it may send them, and leaves out
everything else, so something added to PadSpan later stays hidden from them until it is put on a list.
That leaves out signal strengths, receiver-by-receiver readings and distances (whatever they are
called), raw broadcasts, iBeacon UUIDs, phone keys, each receiver's own signal adjustment, and where
alarms go. Their Follow alerts are read only: they see each alert's events and rooms and how many places
it goes to, with "An administrator sets where it goes", but never an email address, a phone or another
notification target, and they can't send a test. A device goes by a code instead of its address: `HIDDEN-` (`hidden-` for a phone key or an
iBeacon UUID) and a code, the same code everywhere and after a restart, which their screen sends back
when they follow or pick that device. The screens that list raw signals say they are for an
administrator.

The entities PadSpan makes in Home Assistant follow the switch too, once the home's choice is noted
(above). Home Assistant shows an entity's attributes to everyone signed in, and to every automation and
dashboard, so while it is on they are left out for everyone, an administrator too: the signal strength (`rssi`), the transmit power, the
receivers that hear a device and each one's reading, its Bluetooth addresses, its PadSpan ID, an
iBeacon's UUID, major and minor, and in **Why This Room** the readings behind the step that chose the
room. An administrator still sees all of it in PadSpan. Each entity keeps its state (the room, or the
distance to the receiver that hears it best) and its other attributes; [chapter 14](14-home-assistant-reference.md#entities) says which, attribute by
attribute. A distance sensor for one receiver shows `unavailable`: its state is that one receiver's
reading turned into metres, so the signal could be worked back out of it. It takes effect at once,
with no restart. An automation that reads one of the attributes left out, or a distance sensor for
one receiver, gets nothing for it while the switch is on.

Some things stay as they are in Home Assistant itself, and everyone signed in still sees them:

- The entities' unique IDs and the devices' identifiers, whether the switch is on or off. A phone
  added by its private key (its IRK) is in them by its PadSpan ID, never by the key; older versions
  used the key, and the first start after the update renames those ([chapter 3](03-install-update-uninstall.md#going-back-to-an-older-version)
  says what going back to an older version does). An iBeacon's UUID and a Bluetooth address stay in
  them as they were: the device broadcasts them openly.
- The device list keeps a PadSpan device's Bluetooth address and PadSpan ID (as its serial number).
- A distance sensor for one receiver is named after that receiver, often by its address
  (`sensor.keys_distance_c4_7c_8d_6a_12_34`).
- A device you follow that has no name of its own is labelled with its address, so its entities are
  named after it.
- What Home Assistant's history already recorded stays there until it is purged (10 days unless set
  otherwise).

Two choices that are off by default are outside the switch too: turned on, **MQTT Publishing** still
sends each device's signal strength and distance, and **Room-change tag events** make each tag's ID
from the device's key, so Home Assistant's Tags list shows that key to everyone signed in, a phone's
private key (IRK) too.

Household members can still view and use everything else, and give a receiver its room
(**Set room** on the Overview's **Who's where now**, or **Assign** under **Bluetooth radios**), which
stays open to everyone on purpose. When they try anything on the list, PadSpan says
**"Only an admin can change this while Enhanced security is on"**. With it on, only an administrator
sees **Track** beside a phone in **Who's where now**.

More protections may be added to the same switch later; the card on the Settings tab always lists
what it covers today.

## A wall screen or a shared tablet

A screen in a hall or kitchen is logged in to Home Assistant as somebody. Give it its own Home
Assistant user that is **not** an administrator, and turn Enhanced security on. Then anyone passing
can use the lights and look at the map, but can't change the setup, make a backup or reset PadSpan.
Hide the emergency lighting test button too, if it shouldn't be pressed by just anyone
([chapter 15](15-the-atlas.md#emergency-lighting-test)). Setting up the screen:
[chapter 18](18-wall-screens-and-kiosks.md).

## What else PadSpan does to stay safe

- Names from devices, receivers, rooms and users are always shown as plain text in the panel, so a
  device named like a piece of code can't run in it.
- Map uploads and imports are size-limited, and the floor-plan importer refuses unsafe files.
- Follow alerts and the Test button send only to notification targets, and the Test sends as the
  person who pressed it.
- Phone keys (IRKs) stay in your Home Assistant and never leave it. The licence key never goes to the
  browser with the settings.
- A phone key is shown to administrators only, whether Enhanced security is on or off. Someone who isn't an
  administrator sees `irk:hidden-` and 12 characters in its place, the same each time, and PadSpan turns it
  back into the key when their screen sends it back where a device is named (Follow, a saved list), so nothing
  they save loses one. In a name, a label or a message it stays as it is, and a phone key typed there by someone
  who isn't an administrator is refused. No PadSpan entity's attributes, and no tag id PadSpan sends, hold a
  phone key.

**Found a security problem?** Don't open a public issue: report it privately as
[SECURITY.md](../../SECURITY.md) says, through GitHub's Security Advisories or by email.
