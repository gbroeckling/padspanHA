# 24. Privacy: what leaves the house

[Contents](README.md)

PadSpan works inside your Home Assistant. Where your phones, tags and people are, your rooms, your
floor plans, your devices' names and their Bluetooth addresses stay there. This chapter lists every
time something leaves, what it carries, and how to stop it. The full field-by-field list is in the
README's [Updates & Privacy](../../README.md#updates--privacy).

## At a glance

| What | Goes to | When | Carries | Off |
|---|---|---|---|---|
| **Update check** | `padspan.traks.ca` | Once a day | Your PadSpan version only | **Settings → Tracking → Privacy, updates and feedback → Update Check → Disabled** |
| **Licence check** | `traks.ca` | Once a day, only with a licence key entered | The key, Home Assistant's instance ID, this home's token, the version, the home's name, whether the usage report is on | Remove the key |
| **Usage report** | `padspan.traks.ca` | At most once a day, only if you opt in | Counts, versions and flags | Off unless you turn it on |
| **Tester sign-up** | `padspan.traks.ca` | Only when you press **Send sign-up** | What you type, and the setup lines you leave ticked | Never sent unless you sign up |
| **An invite you claim** | `traks.ca` | Only when you press **Claim** or **No thanks** | The invite's token, and for Claim the email you type and Home Assistant's instance ID | Do nothing |
| **Shared furniture library** | `padspan.traks.ca` | Only while it is on, when someone uses it | Searches, a piece's ID, a shared piece's recipe | Off by default |
| **AI reads** | The AI behind your own AI Task | Only when someone starts one | One picture and PadSpan's instructions | No AI Task picked (the default) |
| **Alerts** | Your own notify services (phone app, email) | When an alert fires | The alert's words, and the address of the page it opens (for a Follow alert, with the device's PadSpan ID in it, or its Bluetooth address if it has no ID; never a phone's Bluetooth key) | Don't set up alerts |

Like any web request, each server sees your IP address.

## The update check

Once a day PadSpan asks `padspan.traks.ca` whether there is a newer version, and shows a Home
Assistant notification when there is ([chapter 3](03-install-update-uninstall.md)). The request
carries only your installed version number. No identifier is stored on your system, and the check
alone counts requests, not installs. The answer can also switch PadSpan's free-Pro offers (becoming
a tester, invites) off or on, so an offer that ended disappears without an update; it carries only
those two switches and can add nothing to the panel.

## The licence check

Only with a licence key (a trial or a purchase): once a day, whether or not the update check is on,
PadSpan checks the key with `traks.ca`, so a refunded or revoked key stops working. It sends, in the
body of the request, the key, Home Assistant's instance ID (the server keeps only a one-way hash of
it), this home's current token (a random code the server gave it), the PadSpan version, the name you
gave this home (if any), and whether this home's usage report is on. With no key, there is no
licence check. Keys and homes: [chapter 25](25-padspan-pro.md).

## The usage report (opt-in)

**Settings → Tracking → Help improve PadSpan**, off by default. The panel asks once, with the Preview
beside the question; either answer ends the asking. Turning it on or off needs an administrator.

When it is on, PadSpan sends at most once a day a small report (a hard cap of 32 KB) of **counts,
versions and flags**: how many receivers, floors, rooms and placed devices; which feature switches are
on; how many times each screen and tool was used; on the Atlas, how many times its controls were
pressed, named by what the press changes (a floor picked, zoom, a set of layers, a line ticked, a kind of card
opened…) and by which of its three layouts the screen showed, added up on the screen and handed to Home Assistant
about once a minute (and when the screen is put away), never a room, device, person, scene, preset or saved view's
name; how many minutes the busiest single display showed
PadSpan, all day and from 07:00 to 23:00 (never which display: its random ID stays in Home Assistant
and is forgotten after each report); how hard the machine works; the class of machine
(memory band, processor kind, board family); for phones, watches and tablets, how many of each kind
there are (an iPhone, an iPad, an Apple Watch, another Apple device or an Android device, as the
Companion app or the device's name says), how each is followed (its key and where
the key came from, the Companion app's beacon, an address, Find My, another integration, or not over
Bluetooth) and how well that worked (how often it had a fresh reading and a room, and how many times
it went unheard for over 10 minutes, kept apart for the time the phone was home where its own
Companion app says so); errors by PadSpan file name. It carries a random install
ID so installs are counted, not requests.

It also carries: which channel your copy of PadSpan is (stable or beta); for each screen PadSpan is
open on, the browser's engine and its graphics chip's maker (never a model or a name), and how
smoothly each page draws and how long the first screen and the 3D house take, in bands; what
PadSpan's positioning did, as counts (held readings, Floor unsure, moves held back by the rooms'
connections, closed doors or the stairs, parked things moved, a radar placing someone); a few
measurements of your plans and walls as bands, never a size or a place (how far off a plan was, how
well a room scan matched, a wall kind's or a floor's loss in dB, rooms right before and after the
house's own test; how many room scans, the scanning sessions they come from, the places they make, the
scans that won't line up with their place and the places of one scan that don't lie on the plan, as
bands); for room scans of one place, how many details two scans saw and how many one scan was unsure
of, and a place placed again over the rooms it covers or laid on the scan you lined up by hand (by itself
after an update, at an upload or pressed), its suggestion shown and its Undo, as counts; how the Enhanced security question was answered; and, for the newer features,
which of their buttons were used and how each ended (worked, refused or fell back): the Atlas's own
controls by layout, the key reader, the iPhone app's walks, the alerts (how many the house has and
how they are addressed, and how many were sent, as numbers, never who or where; and whether a notice
reached anyone), how many old phone tags were replaced at the update and how many automations or
scripts still name an old one, and the "how long a reading stays shown" setting when changed.
Every field is listed in the README.

**Never**: Bluetooth addresses, phone keys or licence keys, any device, room, floor or entity name or
ID, IP addresses, coordinates, or times finer than the day. PadSpan keeps one list of every field the
report may carry and what each may hold: a count, a yes or no, or a word from a fixed list. Before
every send, and in the preview, it leaves out anything in the report that is not on that list, so
no name or other text can go. It also leaves out any value that looks like an address, a key, an
email or an entity ID, and any text over 64 characters. The rest of the report is sent. The preview
says how many parts were left out, and **Diagnostics** shows an administrator which ones (never
what they held).

- **Preview what would be sent** shows the report exactly as it stands, before or after opting in.
- **New anonymous ID** replaces the install ID at any time.
- **If you delete PadSpan** while the report is on, it sends one last report saying so (the ID, the
  day, the version), with nothing about the house.
- One optional question, where you heard about PadSpan, is asked once, with **Skip**.

The free trial needs the report on until the trial ends, and a licence used on more than two homes
needs it on in each of them ([chapter 25](25-padspan-pro.md)).

## Becoming a tester

While the report is on, its card offers **Become a tester**: PadSpan Pro free for a year, for
people happy to be contacted about trying new things. It is the one place PadSpan asks for contact
details, so it is kept apart from the anonymous report in every way: its own consent box, its own
**Send sign-up** button, its own address and its own random ID. What goes is what you type (an email
address, and optionally a GitHub username, a name, notes, a time zone) plus the
**About your setup** lines you leave ticked. **Preview what will be sent** shows it first. Your
anonymous reports are tied to it only if you tick **Link my anonymous usage reports**.
**Stop being a tester** deletes your sign-up from the server. Signing up needs an administrator.

padspan.traks.ca passes your email and a random reference for your sign-up to the licence server at
traks.ca, which issues your tester key, and keeps that reference and the licence server's number for
your key with your sign-up, until you stop being a tester. **Stop being a tester** passes the
reference, the key's number, your sign-up time and when you left, so that only the key your sign-up
got is shortened when you leave early ([chapter 25](25-padspan-pro.md)). Before it asks you to
confirm, it asks padspan.traks.ca what leaving would do; to keep those questions few, the server
counts them for each sign-up and UTC day, under a one-way code made with a new random key for that
day, and its nightly check deletes the counts and the key once the day is over (a question on a
later day replaces them sooner).

## Invites

Now and then the developer invites some installs that send the report to try something, such as a
free year of Pro. The invite arrives in the reply to that install's report and shows as a card.
Nothing is sent unless you press a button: **Claim** sends the token and the email you type, so the
key can be emailed to you, and Home Assistant's instance ID (the one the licence check sends), so the
licence server can count the free offers each home takes; **No thanks** sends the token alone.

## Free offers

An email or a home can take at most 2 free offers in a row (the trial, a tester key, an invite's free
year, a free year given by hand; [chapter 25](25-padspan-pro.md)). To count them, the licence server
keeps a record of each free offer and each paid key: the email, the licence ID, the home (a one-way
hash of Home Assistant's instance ID) and the dates, for as long as it keeps the licence records.

## The shared furniture library

With Pro, Live Aboard swaps furniture with other PadSpan homes. It is off by default and only an
administrator can turn it on (**Settings → Atlas → Live Aboard → Shared library**). While it is on,
Home Assistant sends a request only when someone uses it: a search (the words and filters), a look at
one piece (its library ID), a report (the piece and a reason), a share (the piece's shape, sizes,
colours and details sheet), or withdrawing a share. Never a photo, a floor plan, where a piece
stands, its name in your house or the usage report's ID. Text that looks like an email, an address,
a phone number or a key is refused before anything is sent.

## AI reads

PadSpan has no AI of its own. A few Pro features can ask the AI Task you picked in **Settings → AI**
to read one picture: a photo of a piece of furniture, or a floor plan. None is picked by default. A
local AI keeps the picture in your home; a cloud AI sends it to that company. PadSpan adds no names,
addresses or positions, but a plan goes as it is, with whatever is printed on it. Everything about
it: [chapter 19](19-ai-features.md).

## What never leaves

- **Phone keys (IRKs)**: in your Home Assistant only.
- **Positions, rooms, history, floor plans**: in your Home Assistant only.
- **Device makers**: PadSpan names a device's maker from what the device broadcasts and from lists
  built into PadSpan. Nothing is sent anywhere for it.
- **Guests' names**: not in the usage report or in a PadSpan backup.
- **A message for someone** (Tell a person, [chapter 13](13-alerts.md#tell-a-person)): PadSpan keeps
  its words only while it waits to be delivered, 12 hours at most, and never in the usage report,
  the log or a PadSpan backup. Home Assistant itself records the call that says or sends it, words
  included, as it does for any automation that speaks or notifies, for as long as its recorder
  keeps events (10 days unless you changed it); that record is in Home Assistant's backups. The
  words go to Home Assistant's text-to-speech and notification services to be said or sent: with a
  cloud voice, or a notification to a phone, they leave the house through those.
- **People's figures** in Live Aboard: only in this house's 3D file, never shared.
- **Diagnostics and Export for support**: made on your machine, and go only where you send them
  ([chapter 27](27-getting-help.md)).
- **A shared replay** (Traceback → **Share a replay**): made in your browser and saved to your
  computer, with names hidden; PadSpan uploads nothing. Where you post it is up to you.

## Where PadSpan keeps your data

In your Home Assistant's `.storage` folder (`padspan_ha.*` files) and in `<config>/padspan_ha/` (the
floor plan pictures, kept out of the folder Home Assistant serves without a login). Moving it and
removing it: [chapter 22](22-backup-restore-moving.md) and
[chapter 3](03-install-update-uninstall.md).
