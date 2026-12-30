# 6. Phones and watches

[Contents](README.md)

Your receivers hear your phone straight away. What they can't tell on their own is whose phone it
is. One step per phone fixes that, and then PadSpan puts it in a room by name.

| | What it needs | Then in PadSpan |
|---|---|---|
| Android phone | The Companion app's **BLE Transmitter**, switched on | **Track Your Phone → Track this phone** |
| iPhone | Its key (the IRK), read once with a key reader (an irk-capture ESP32) or from your Mac | **Setup** on its row in **Track Your Phone** |
| Apple Watch | Its own key, the same way as an iPhone | The same |

## Why a phone needs a step

A beacon or a simple key tag keeps one Bluetooth address, so a receiver knows it every time. Phones
don't. They send from a random address and change it every few minutes, so nobody can follow them
around a shop. To Home Assistant, your phone looks like a string of new devices. There are two ways
round it:

- **The phone says who it is.** The Android Companion app can send a beacon with an ID that never
  changes.
- **You hold its key.** Every iPhone and Apple Watch has an Identity Resolving Key (IRK) that turns
  its changing addresses back into one device.

## Android

1. Install the Home Assistant Companion app and sign in.
2. In the app, open **Settings → Companion app → Manage sensors → BLE Transmitter** and switch it on.
   Most of the app's sensors start off.
3. In the same place, set **Transmit power** to **High** and **Advertise mode** to **Low latency**.
   The app starts on its weakest settings, and receivers barely hear it. High costs some battery;
   the app can also send only on your home Wi-Fi.
4. If the phone drops off after a while, take the Companion app out of Android's battery
   optimisation, or Android stops it.
5. In PadSpan's Overview, open **Track Your Phone**. Your Companion-app phones are listed. Choose
   **Track this phone** (in Basic mode, **Track**).

PadSpan takes the name of the phone's Home Assistant device, follows it, and asks the app to start
sending. What the button says:

- **Setup**: the transmitter isn't on in the app yet.
- **Enable & Track**: the sensor is switched off in Home Assistant. The button switches it on there;
  then restart Home Assistant and turn the transmitter on in the app.

While the phone's transmitter is still on a weak setting, its row says so: "Sends too weakly for
receivers to hear it well", with what to change. The phone shows in its room within seconds of a
receiver hearing it.

## iPhone

The iPhone app has no BLE Transmitter, so an iPhone is recognised by its key. PadSpan reads the key
once. In PadSpan, open the **Overview**, **Track Your Phone**, and press **Setup** on the iPhone's row.
It asks **How do you want to add this phone?** and lists the ways that work for your house, with the
one it recommends marked:

- **Your key reader**, shown by the name the phone will see (for example "IRK HR 7F3A"): an ESP32
  running irk-capture, for any iPhone or Apple Watch, yours or a visitor's. When it's offline it says
  since when: plug it in where it has Wi-Fi.
- **Your Mac**: for your own iPhone, iPad or Apple Watch, only devices on the same Apple Account as
  the Mac (or paired with it). Someone else's phone needs the key reader.
- **Make a key reader**: a small, inexpensive ESP32 board, installed from your computer's browser in
  a few minutes on [the key reader page](https://padspan.traks.ca/guides/iphone-key-reader/). It needs
  a computer once: an iPhone can't install it. Recommended when PadSpan finds no key reader.

### With the key reader

1. Type the phone's name and whose it is. From a phone's row they're filled in already.
2. Pick **iPhone** or **Apple Watch**.
3. Press **Start**. PadSpan gets the key reader ready (**Getting the key reader ready…**): it sets its
   BLE Profile to Heart Sensor, turns its advertising on and gives it a new Bluetooth identity, and
   puts back what it changed when you're done. Then on the iPhone open **Settings → Bluetooth**, tap
   the key reader's name and **Pair**. An Apple Watch lists it under **Health Devices**.
4. A live line says what the key reader is doing: waiting for a phone, pairing, **Key received ✓**, or
   what went wrong, and keeps saying how the last phone went until the next one pairs. If the phone
   paired but didn't share its key, forget the name it paired with on the phone (**Settings →
   Bluetooth**), then tap the key reader's new name: the line names both. The key reader takes a new
   name after each phone, so a phone that paired before can't get in the way.
5. The key shows up with **Save**. It is saved under the name, given to the person, and the phone is
   followed.
6. **Add another phone** keeps the key reader waiting for the next one: several phones in one sitting.

PadSpan waits up to 10 minutes. Leaving the screen stops it and drops any key you didn't save. You can
remove the pairing on the phone afterwards; PadSpan doesn't need it. That ESP32 can't be a receiver at
the same time.

### With your Mac

1. Type the name and whose it is.
2. On the Mac, open Keychain Access: press ⌘ Space and type Keychain Access. If the Passwords app is
   offered instead, click **Open Keychain Access**. If it asks for your Mac password, type it.
3. Type `bluetooth` in the search box at the top right. It searches every keychain, so there's no
   need to pick one in the sidebar. Nothing listed? Click **iCloud** (or **Local Items**) in the
   sidebar and search again.
4. Open the entries named with a long code (8-4-4-4-12 letters and digits), one at a time. The right
   ones show **Account** starting with "Public" and **Where** "BluetoothLE". There may be several:
   iPhone, iPad, Apple Watch and other things paired with this Mac.
5. Tick **Show password**, type your Mac password, then select all the text in the password box (⌘ A)
   and copy it (⌘ C).
6. Paste it in PadSpan's box and press **Read the key**. PadSpan finds the key in it and says whether
   it hears that phone right now; if not, you can still save it. "That entry has no phone key" means:
   try the next entry. Opened from a phone's row, tick **This key belongs to …** when the key is that phone's (an
   entry may be your iPad or Apple Watch instead). Then **Save**.

### A key you already have

A key can also be added by hand, in either place:

- **In Home Assistant**: **Settings → Devices & services → Add integration → Private BLE Device**,
  and paste it.
- **In PadSpan**: **Settings → Tracking → Phones and guest tags → Phone Tracking (Private BLE)**.
  Type a name, paste the key and choose **Add IRK**. PadSpan listens for up to 30 seconds
  (**Scanning for device...**) to check the key matches a phone your receivers hear, then adds the
  Private BLE Device entry to Home Assistant for you. **Detailed Setup Guide** has the steps for each
  kind of device. **Auto-Detect IRKs** finds keys of devices paired with the Home Assistant machine's
  own Bluetooth.

The key can be 32 hex characters, base64 (it ends in "="), colon-separated, or start with `irk:`.
Either way, keep the iPhone awake, with Bluetooth on, near a receiver: Home Assistant accepts a key
only once it hears the phone it belongs to. Adding a key needs a Home Assistant administrator.
PadSpan reloads its list of keys every five minutes, so a key added in Home Assistant reaches it
within about five minutes.

Then name the iPhone in PadSpan: **Who's where now** shows it with a **Track** button beside its
name. Or, on the Overview's **Objects** card (Advanced mode), open **All objects**, choose **Tag** on
its row, type a name and choose **Save label**. **Test only** in **Bluetooth → IRK Manager** checks a
key without saving it.

## Apple Watch

An Apple Watch has its own key, separate from its iPhone's. Add it the same way, as a device of its
own: pair the watch with the key reader from the watch's own Bluetooth settings (**Health Devices**),
or read its entry from your Mac's Keychain Access.

A watch that keeps one fixed Bluetooth address (some Garmins do) has no key and needs none: name it
like a tag ([chapter 7](07-tags-and-beacons.md)).

## The phone wizard

Setup's phone step, and **Bluetooth → IRK Manager** in Advanced mode, open **Track your phone**,
with two ways in: **I have an iPhone or Apple Watch** (the choices above) and
**I have an Android phone**. Each has the steps above, in the panel.

On an install from before 0.38.165, the Overview's **Track Your Phone** card shows iPhones the
Android steps unless **Settings → Features → iPhone Setup Path** is on. Newer installs start with it
on. **Phone Setup Wizard** on the same tab turns the wizard itself on or off.

## What you get

- **On the screens**: each named phone in its room, and the Overview's **People in building** card
  listing who's home and the room each person is in.
- **In Home Assistant**: a device tracker whose state is the room (or `not_home` once it hasn't been
  heard for five minutes, the default **Away timeout**), an area sensor and distance sensors. Every
  entity is in [chapter 14](14-home-assistant-reference.md).
- **A person's room**: link the tracker to the person under **Settings → People**. If that person
  also has another tracker, such as the Companion app's GPS or a router's, Home Assistant goes by
  that one and shows them as home, not in a room.
- **Alerts** when a phone changes room, arrives or leaves: [chapter 13](13-alerts.md).

Private BLE Device on its own gives home or away and a distance to the nearest receiver, not a room.
PadSpan adds the room.

## Phones you haven't set up

A phone with no key and no beacon is nameless, not invisible. **People in building** counts it as an
**Unknown phone** in its room when two or more receivers hear it, fairly strongly, and what it sends
looks like a phone or a watch. It gets no entities and no name.

- **Yours, or someone's who lives with you**: give it its step above. Then it counts as that person.
- **A visitor's**: nothing to do. It goes when they do.
- **A neighbour's, through the wall**: move the receiver on that wall away from it, or draw that
  wall as a stronger material ([chapter 10](10-walls-and-signal-loss.md)).

## When a phone won't show up

- **"The provided IRK does not match any BLE devices that Home Assistant can see."** (Home
  Assistant's message.) Wake the phone, bring it near a receiver and try again.
- **Invalid IRK format**: copy the whole key.
- **An Android phone is heard only right next to a receiver**: its transmitter is on its weakest
  settings (Android step 3).
- **An Android phone disappears after a while**: battery optimisation stopped the Companion app
  (Android step 4).
- **irk-capture gets no key from a watch**: some watches need a kind of pairing it can't do, and
  some keep a fixed address and have no key (track those like a tag).
- **A phone shows as many devices**, or keeps jumping rooms:
  [chapter 26](26-troubleshooting.md#a-phone-isnt-recognised-or-shows-as-many-devices).
