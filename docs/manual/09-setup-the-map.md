# 9. Setup: your house on a map

[Contents](README.md)

**Setup** takes your house from a list of rooms to a map, one step at a time: the floor plan, its
scale, the rooms, the floors' heights, the receivers, your phone, and calibration. This chapter goes
through each step, then the ways to a plan when you have none, and lining up two or more floors.

You don't need a map for rooms: **Who's where now** works without one ([chapter 4](04-first-room.md)).
A map adds the drawing of your house, calibration, and, with three or more receivers placed on it,
positions between receivers.

## Before you start

- **Rooms and floors come from Home Assistant.** Each room is an area, and each floor a floor, in
  **Settings → Areas, labels & zones**. Make them there first: PadSpan can't rename them. A house
  with one floor needs no floors in Home Assistant.
- **You need to be an administrator** to upload a plan or change one. Setup says so when you
  aren't.
- **Work on your own house.** While the sample house is showing, Setup's buttons can't be used:
  choose **Back to my house** first.
- **Basic or Advanced.** Setup is the same in both. In Basic, each step shows only the tool it needs.
  In Advanced, the same steps open with Mapping's other tools beside them.

## Opening Setup

- **Setup** in the menu, just above Mapping, until every step is done or you skip setup.
- **Make it a map** on the Overview's **Who's where now** card.
- **Open Setup** on the Overview's **Getting started** card.
- The **Setup** button at the top of Mapping, or **Start Setup Wizard** in an empty Mapping Library.

## The Setup page

Setup lists the steps in order, with a count ("2 of 6 done") and a bar of dots. Each step is
marked **Done**, **Next**, **To do** or **Skipped**. Done is read from your house itself, so a step
you finished somewhere else counts too.

| Button | What it does |
|---|---|
| **Start →** | Opens the step's tool. |
| **Continue →** | The same, on the step you were last working on. |
| **Open** | Opens a step that isn't next. |
| **Change** | Opens a step that is done (**Add a floor** on the floor plan step). |
| **Skip for now** | Marks the step Skipped and moves on. Open it again any time. |

The floor plan step can't be skipped: every later step uses a plan.

While you work in a step's tool, a bar at the top says which step it is ("Setup · step 3 of 6: Draw
the rooms") with **← Back to Setup**. Setup remembers where you were.

The floor plan steps (upload, scale, rooms, floor heights, receivers) run in Mapping's **Setup
Wizard**, one floor plan at a time. Its chips at the top carry Setup's numbers and names; once the
plan exists, click any chip to jump to it. **Exit setup** leaves it, keeping what you drew. The
wizard ends on **Finish**, which has the one button not to miss: **Put it on the map**.

## Step 1. Upload a floor plan

A picture of one floor, or a PDF of it. It doesn't need to be perfect: a photo of a paper plan or of
your own sketch works.

1. **Floor (from HA)**: the Home Assistant floor this plan belongs to. **Outside (Experimental)** is
   for a garden or yard; a house can have one Outside plan.
2. **Map name**: optional. Left blank, it takes the file's name.
3. **Max size**: the longest side in pixels after conversion, 1600 unless you change it.
4. Choose the picture: PNG, JPG, GIF, BMP, WebP or SVG, or a PDF such as an architect's drawing. A
   PDF with several pages asks which page is the plan; that page is drawn as a picture in your
   browser and goes on like any other. A password-protected PDF can't be read: save it without a
   password, or as a picture, first. Drag on the preview to crop it if you like; **Reset Crop**
   starts again.
5. If the picture is your own drawing, tick **This is my own sketch, not to scale**. PadSpan then
   asks for a length each way.
6. Choose **Upload & Convert**. PadSpan keeps the plan in Home Assistant, where only people signed
   in can see it.

Upload your most exact, to-scale plan first. The others line up with it later.

A floor can have more than one plan, such as a wing drawn on its own. For the next floor, use **+
Set up another floor** at the end of the wizard, or **Add a floor** on Setup's first step.

No picture of the floor at all? See [No floor plan?](#no-floor-plan) below.

## Step 2. Set the scale

PadSpan needs the plan's real size before rooms, receivers or anything in metres can go on it.
Without a scale nothing can be put on the map, and calibration can't start.

Right after the upload, **Set this plan's scale now** opens:

1. Click (or tap) both ends of something you know the length of. The longer, the better: the longest
   wall you can, or the whole house. A doorway works, but a small slip on a short length puts the
   whole plan out more.
2. Type its length under **Its length:**. Lengths are in metres. With
   **Settings → Appearance → Units: Show lengths in feet and inches** on, they show in feet and
   inches, and you can type them that way.
3. Optional: **Add a length the other way**. A second length, running across the first, checks that
   the picture isn't stretched. If the two don't agree, the screen says so. Check both ends first;
   if the picture really is stretched (your own sketch, or a squashed scan), choose **This picture
   isn't to scale** and each direction gets its own scale.
4. Choose **Save the scale**. The wizard goes on to the rooms.

A plan you skipped shows **No scale yet** with a **Measure** button, in Setup and in Mapping's
Library. To measure a plan again later, use **Mapping → Edit → 📏 Measure** in Advanced, or Setup's
Set the scale step in Basic.

## Step 3. Draw the rooms

Trace each Home Assistant room on its floor plan.

1. Above the plan, a box counts the rooms drawn ("2 of 7 rooms drawn") and lists the ones still to
   draw. Press a room's name.
2. Click each corner of the room on the plan.
3. Double-click the last corner, or choose **Finish outline** (three corners or more).

In the Setup Wizard each room is saved as you finish it. A corner near another room's corner or edge
snaps to it; hold Alt to put it exactly where you want.

- **A room is missing from the list?** Check in **Settings → Areas, labels & zones** that its area
  is on this floor.
- **Draw every room your receivers cover.** Once rooms are on the map, a device in a room you haven't
  drawn may not show.
- **A room already drawn on another plan** is marked ⚠ with that plan's name: drawing it again makes
  a second copy.

**Let Claude draw your rooms (experimental).** Where a plan has no rooms yet, Setup and the wizard
offer **Or let Claude draw the rooms from your plan (experimental) →**. Claude reads the plan twice,
finds its rooms and their names, and draws them for you to check. Nothing is saved until you choose
**Save**, and it can be undone. It needs Home Assistant's Anthropic integration with an AI Task
running Claude, and Anthropic charges your account for each read; its first screen says what is sent
and how many reads it takes. [Connect Claude for PadSpan's room helper](https://padspan.traks.ca/guides/claude-ai-task/)
has the setup.

## Step 4. Floors and their heights

Only in a house with two indoor floors or more (Outside doesn't count). It tells PadSpan how tall
each floor is, so it can tell the floors apart. Until you set them, it uses an ordinary storey
height, 2.8 m.

The step opens the **Floor Heights** card (in Advanced, on **Mapping → Line up floors**):

- **Floor↕ (m)**: from one finished floor to the next, ceiling and slab together. Blank means
  2.8 m.
- **Base elevation (m)**: how high the floor starts. Leave it blank unless the stacking is wrong, as
  for a split level or a mezzanine.

Choose **Save Floor Heights**. A single tall room, such as a double-height living room, keeps the
floor's normal height here: give that room its own height on the **Rooms** page (**Ceiling height**).

## Step 5. Place receivers and set their heights

Put each Bluetooth receiver where it is really mounted.

**By hand.** Beside the plan, **Live BLE Receivers** lists the receivers Home Assistant hears:

1. Choose **Add** beside a receiver. It lands in the middle of the plan, already in its Home
   Assistant room.
2. Drag it to where it is mounted.
3. Do the same for every receiver on this floor. A placed one shows **✓ placed**, with **Edit**.

Use **Add** in this list. The step's own text says you can double-click the map, and **Add Receiver**
does the same, but those make a blank "Receiver N" tied to no real receiver, and **Put it on the
map** leaves it out.

**Or let PadSpan do it.** **Put my receivers in their rooms** puts each receiver whose room has an
outline in the middle of that room, on the map of your house. It says what it placed, what it
couldn't, and why. **Undo the … placed last** takes them back. Drag each one to where it is mounted
later, in Calibration's first step, **Check receiver positions**.

**A receiver with no room.** Where a receiver has no Home Assistant area, this step lists it with a
room list and **Set room**, the room its name points to already chosen. That gives the receiver's
device the area in Home Assistant, as the Overview's **View radios list → Assign** does.

**A receiver in the wrong room.** Once you have calibration points, this step can say **Signals say
Kitchen Proxy is in Dining Room, not Kitchen: 4 of the 5 calibration points it hears best are
there.** Choose **Use Dining Room** to change its area, or **Keep Kitchen** to leave it. See
[chapter 11](11-calibration.md#signals-say-this-receiver-is-in-another-room).

**Heights.** A receiver's height counts once it is on the map of your house (after **Put it on the
map**, or **Put my receivers in their rooms**). Set it in Calibration's **Check receiver positions**
(click the marker, **Height above floor (m)**, **Save height**), on the **Receivers** page, or in
**Mapping → Edit** in Advanced. It is the same value in each place. It starts at 2.4 m. In a house
of two floors or more, the step isn't done while every receiver is at the same height: say how high
each one really is.

## Finish: Put it on the map

The wizard's last screen sums up the plan ("4 rooms drawn, 3 receivers placed") and says what comes
next.

**Until you choose Put it on the map, your rooms and receivers are only on the picture.** The
Overview, the Atlas and positioning all work from the map of your house, not from the picture.
Choose **Put it on the map**: it adds the rooms and receivers that the map doesn't have yet. Nothing
already on it changes. **Done** alone doesn't do this.

Once the first room is on the map, your house takes the place of **Who's where now** on the
Overview.

Then:

- the next-step button (**Track your phone or watch →**, **Go to Calibration →** and so on) goes
  on;
- **+ Set up another floor** starts the wizard again for the next plan;
- **Done** goes back to Mapping's Library.

**Already finished, and the Overview says "Room and receiver layout not built yet"?** You don't have
to start again. Open the Setup Wizard on that plan, go to Finish and choose **Put it on the map**.
On the **Rooms** page, a room drawn on a plan but not on the map has its own **Put it on the map**.
In Advanced, **Mapping → Layout**, with **Layout** switched to **Map placements**, has **Commit this
layout**.

## Step 6. Track your phone or watch

PadSpan learns the phone or watch you carry, so it can follow you and calibrate with it. The step is
done once PadSpan follows one phone or watch as someone's: one with its key (IRK) registered, or a
Companion-app phone you pressed Track for.

The step opens the phone wizard, **Track your phone** (in Advanced, on
**Bluetooth → IRK Manager**), with three ways in:

- **I have an Android phone**: in the Companion app, open
  **Settings → Companion app → Manage sensors → BLE Transmitter**, switch it on, set **Transmit power** to **High** and **Advertise mode** to
  **Low latency**. Then **Track it on the Overview →** opens the **Track Your Phone** card: choose
  **Track this phone** (in Basic, **Track**).
- **I have an iPhone**: the steps to get its IRK, add it to Home Assistant's Private BLE Device, and
  check it: paste it and choose **Check**, and PadSpan says how many of the rotating addresses it
  hears now are this iPhone.
- **I have an IRK Capture ESP32**: type the device's name and whose it is, pair the iPhone or Apple
  Watch with the ESP32, and save the key PadSpan finds. Then remove the pairing before the next
  device. Set the ESP32's **BLE Profile** to **Heart Sensor** in Home Assistant first. The same steps
  open, whatever the switches say, from **Setup** on the iPhone's row on the Overview's
  **Track Your Phone** card.

On an older install with both phone switches off (**Phone Setup Wizard** and **iPhone Setup Path**,
in **Settings → Features**), the step opens the Overview's **Track Your Phone** card instead.
[Which room is my phone in?](https://padspan.traks.ca/guides/phone-room-presence/) has every step,
with pictures.

## Step 7. Calibrate

Walk the house with your phone so PadSpan learns what each spot sounds like. The step is done at
five calibration points or a computed model.

- Where **Walk a room** is on (the default), **Start →** walks each room for 90 seconds, and
  **Point by point** beside it opens Guided calibration.
- Where someone turned it off, **Start →** opens Guided calibration, and a line says how to turn
  Walk a room on, with **Open that setting**.

[Chapter 11](11-calibration.md) explains both.

When every step is done, Setup says **Your house is set up.** and leaves the menu. It is still
there from Mapping's Setup button and the Overview, if you want to change a step.

## Start with a rough house

No plan and no drawing? Setup, and Mapping while it has no floor plans, offer **Start with a rough
house from your Home Assistant rooms** for as long as no room is drawn. It only runs when you press
it.

1. Choose **Show what it will make**. It lists each floor with its rooms, and anything it leaves
   out, with why: a room already drawn, a floor that already has a plan or rooms, an area outdoors.
2. An area that has no floor in Home Assistant goes on the floor you pick there (the first floor, if
   you don't).
3. Choose **Make the rough house**.

For each floor with no plan yet, PadSpan makes a blank floor marked "rough start", with one square
box for each Home Assistant area on it, named as the area. A box is 3.5 m across, a little bigger
where the area has more than four devices, at most 6 m. Your devices show in their rooms at once, as
they do for any room. Nothing else changes: no calibration point, receiver or wall is touched, and a
second press makes nothing.

The boxes are placeholders for drawing the rooms: until you reshape or replace them, Setup's **Draw the
rooms** step stays to do, a real plan of that floor opens on its Rooms tool, and **Let Claude draw your
rooms** is still offered for it. For everything else (where people and devices are) they are rooms.

The boxes are a starting point. The rough plan's note says how many are still boxes, with two ways
on:

- **Reshape the rooms.** In Advanced, this opens **Mapping → Layout** on that floor: drag and resize
  each box, then **Save corrections**. In Basic it opens the Setup Wizard's rooms step on the rough
  plan, where the boxes are drawn dashed: draw the room over its box.
- **Upload a plan of this floor.** Upload, scale and trace the rooms as in steps 1 to 3. The rough
  plan never gets in the way.

Either way, **Put it on the map** (the wizard's Finish, or the room's own button on the **Rooms**
page) puts each room you traced in place of its box. The room keeps its name, so it stays linked to
its Home Assistant area. A box you have reshaped in Layout is yours: nothing replaces it. Once a
floor has its real plan, you can delete the rough plan in the Library. Its rooms stay on the map, and so
do the calibration points taken on it.

## No floor plan?

On the upload step, **No floor plan? Ways to get one** lists six ways, best first. The further down
the list, the rougher the plan.

1. **Look for a drawing you already have.** The builder's or architect's drawings, the listing, the
   council file, an insurance report, the fire-escape plan on a wall. A PDF goes up as it is; for
   paper, a photo held straight over the page is enough.
2. **Import a plan from another app.** A house already drawn elsewhere comes in drawn to scale:
   - **Easy Floorplan** (the Home Assistant card): edit the card, open its code editor, copy all of it
     into a text file ending in `.yaml`. Its walls, doors, windows and rooms come in; a room linked to a
     Home Assistant area is named after it. The card has no unit, so type the drawing's width (outside
     wall to outside wall) in the field above the file; left empty, the scale is taken from its doors
     (each taken as 85 cm), and you measure one length to make it exact.
   - **DXF** from a CAD program, saved as text (not binary, not DWG). Each closed polyline becomes a
     room, named by the text inside it; lines and open polylines are walls. The unit comes from the
     drawing's own setting (`$INSUNITS`); a drawing without one needs its width typed. A drawing whose
     walls are on a layer named for them (`WALLS`, `Poly-Walls`, `A-WALL` in a CAD standard's names),
     where that layer holds most of its lines, as a room-scanning app's DXF does, is read by its
     layers: only the walls layer draws walls (its centre lines where it has them), the doors and
     windows on their layers become openings in those walls, furniture is drawn faintly, and
     dimensions are left out. A closed polyline on the walls layer the size of a room is still a room.
     With no room drawn in it, the room its wall centre lines run round is taken. A drawing where the
     walls layer is a small part of it (an architect's sheet with a wall layer among many) reads as
     any other.
   - **Floorplanner**: export the project (Quick Export, where your project offers it) and pick the
     `.fml` file from the zip, or the zip itself. Its walls, doors, windows and rooms come in.
   - **Spatial Context** (the Home Assistant integration you trace floor plans in): where Home
     Assistant has it, choose the floor and press **Read it from Spatial Context** instead of picking
     a file. The floor as you traced it there comes in: its rooms (a room linked to a Home Assistant
     area is named after it), walls, doors and windows, at the scale you set there with **Set scale**
     (without one, the width you type, else its doors). Spatial Context itself isn't changed, and the
     devices you placed in it are left out. A floor you haven't traced there asks which of its floors
     this is.

   Choose the floor and pick the file (2.8 MB at most). A file with several floors asks which one this
   is; an Easy Floorplan floor linked to the Home Assistant floor you chose is picked by itself. What
   PadSpan doesn't use (devices and their entities, furniture, texts, curves drawn straight) is listed,
   in the message and beside the rooms on the plan. The file's rooms are outlines, not new rooms: choose
   each Home Assistant room in the list and press **Use the outline the file gives** it (or **Use a
   scanned outline instead** and click inside one), so your rooms stay your Home Assistant areas.
3. **Scan the floor with an iPhone or iPad.** It needs a Pro model with LiDAR (iPhone 12 Pro or a
   newer Pro, iPad Pro 2020 or newer). Install OpenPlan3D, a free room-scanning app (**OpenPlan3D on
   the App Store** links it). In it, press **Start Scanning** and walk slowly round the room, pointing
   the phone at every wall, doors open and lights on. You scan one room at a time; if the app lets you
   walk on into the next room, carry on. On the finished scan, press the ↑ button (bottom right), then
   **Export CAD Drawing (DXF)**, then **Save to Files**. Choose its floor, pick the file, and PadSpan
   draws the plan to scale, with nothing to measure: the walls, the doors and windows as openings, the
   furniture faintly. You still say where each room is. Another RoomPlan app works too if it exports
   USDZ or RoomPlan JSON; a DXF works when its layers name the walls, as OpenPlan3D's and Polycam's
   do. A DXF with no unit can't be read here (there is no width to type): export it again with a unit,
   or give it under **Import a plan from another app**, where you can type its width.
   **Which room is it?** is optional. Pick the drawn room the scan is of and it goes into that room,
   turned to its walls and centred, even when the plan's scale is off; leave **Let PadSpan work it
   out** and it is placed as before. Only a scan of one room goes into one room picked. For a scan
   round several rooms side by side (an open-plan kitchen and living room), pick one and tick the
   others under **It also covers:**: it goes over them together, and checking the plan's size fits it
   to them together. Where the scan's walls leave an open passage between two rooms, with no wall or
   door, up to 1.5 m wide, PadSpan closes its outline across it and keeps the gap as an opening; the
   message after the scan asks you to check it is a passage and not glass. A pocket behind a gap that
   only walls the scan missed close (an alcove, a bay, or a hall seen through a doorway: a scan can't
   tell them apart) is kept in the room, and the message after the scan asks you to check it is part
   of the room; a chimney breast whose sides
   were missed is gone round. A scan of
   a whole floor whose rooms are traced on several plans corrects each plan by its own rooms, in one go
   with one Undo; where the scan has one outline round them all, the plans are corrected together, as
   one floor, and the check says so. Untick a plan there to leave it as it is. When the scan
   names its own kind of room (a USDZ or RoomPlan JSON from iOS 17 on), or two rooms fit about as well,
   PadSpan asks which room it is before drawing, the matching rooms first. A DXF that looks drawn in
   feet or inches while its header says metres (or the other way round) is said so before anything is
   drawn: **Read it in feet** (or the unit it names) reads it so, **Keep it as it is** draws it as it
   is. With **Furniture from scans** on (the 3D view's ⋯ list), a DXF scan's furniture shows as plain
   boxes, each piece's kind and height guessed from its footprint.
   **Guide me step by step** shows the same steps one screen at a time, made for the phone, and gives
   you an address to send to whoever does the scan.

   On an iPhone or iPad, when you have one with LiDAR, scanning comes first: **Scan this room with
   your iPhone** (it names your device) heads the ways to a plan, and **Mapping → Upload** offers it
   for a floor with no plan yet. When the device with LiDAR is someone else's, **Someone else doing
   the scan? Send them the guide** under the scan's steps gives the guide's address. While you are away in the App Store
   or the scanning app, the phone remembers the step you were on: open PadSpan again within two hours
   of leaving it and the guide picks up after the app's screen, or at the file once you have scanned.
   A plan from a scan needs PadSpan Pro or the Advanced map creation add-on.
4. **Use your robovac's map.** A Valetudo, Dreame or Xiaomi robovac that Home Assistant can see.
   Turn on **Settings → Features → Experimental Features → Robovac Import**, then use
   **Mapping → Layout → 🤖 Import from a robovac**, and **Add as a new map**. It becomes a floor plan with
   its rooms; rooms you already have are kept. On a floor that already has a plan and rooms, it is
   lined up with them instead ([below](#the-robovacs-map-on-a-floor-with-rooms)). It needs PadSpan Pro
   or the Robot vacuum add-on.
5. **Draw it yourself and photograph it.** On plain paper, the outside walls first, then the walls
   between rooms, with a gap for each door. Write the length of one long wall across and one down.
   Photograph it from straight above. **I have my sketch: upload it** ticks "my own sketch" on the
   form for you, and the scale step takes a length each way.
6. **Start from a blank floor.** Type the floor's width and depth (rough is fine), choose its floor
   and **Make the blank floor**. PadSpan makes an empty floor of that size with a line every metre;
   draw each room on it by its corners, counting the lines.

Two more ways, in Advanced, on **Mapping → Layout**:

- **Rooms in metres, with no picture.** Type the area's exact name in **New room name**, choose **+
  Add room**, drag it to shape, and **Save corrections**. Calibration still needs a plan with a
  scale.
- **Sweet Home 3D.** **📐 Import floorplan (.sh3d)** reads the rooms from a Sweet Home 3D file, as a
  candidate for this floor to check and edit before you commit it. With **RoomPlan Import** on in
  Settings → Features, the same button reads a room scan (with PadSpan Pro or the Advanced map
  creation add-on).

[Which floor plan for Home Assistant?](https://padspan.traks.ca/guides/floor-plans/) and
[Your robovac's map as your floor plan](https://padspan.traks.ca/guides/robot-vacuum-floor-plan/)
go further. [Get the most out of your robovac with PadSpan](https://padspan.traks.ca/guides/robot-vacuum/)
goes through everything below about the robovac in the order you meet it.

### Lofts in a room scan

A loft or a gallery over an open room shows in a scan that keeps its heights. In OpenPlan3D, export
the scan as its **Full Dataset ZIP** and give PadSpan that ZIP: it reads the scan inside it
(`room.json`), heights and all. However large the ZIP is with its photos, only the scan in it is sent. (A
USDZ, a RoomPlan JSON or a DXF is read as before.) Scan the room
from its floor, slowly, pointing the phone up at the loft's railing and edge too; walking up onto the
loft and scanning its floor makes PadSpan surer.

Where the heights show a loft (a railing up high, walls standing on it, its own floor, walls lower
under it than beside it), the scan's row in **Mapping → Library** says **This scan shows 2 lofts**.
**Review the lofts** draws each one over the scan, its open edges solid where a railing was seen and
dashed where none was, and says how high its floor is above the floor below. Check that with a tape:
it is the scan's measure.

- **Keep** puts the loft in the house, after a backup. It goes on the floor of the house at its
  height (a floor whose base is within 0.35 m of it, as **Floor Heights** has it) as a room you name,
  lying where the scan lies. A room already drawn there is taken as the loft. Its open edges become
  **Open (Loft)** signal walls, with a railing where the scan saw one, and the room below gets its
  full height (**Ceiling height**, **Rises to**), so the 3D house draws the open part tall.
- **Not a loft** sets it aside; nothing in the house changes.
- **Undo** takes back what Keep wrote, each thing only while it is as Keep left it (a room you have
  since put a receiver in, or reshaped, stays). The backup is in **Manage → Data → Backup & Restore**.

Keep waits until the scan is lined up with its plan (placed on its room when it was added with no doubt
about which way round, or lined up by hand with **Check the plan's size**), so the loft lands where it
really is. It also needs a
floor at the loft's height: PadSpan never adds a floor. For a loft that is a level of its own, add
it as a floor in Home Assistant (Settings → Areas, labels & zones), give it its height as **Base
elevation** in **Floor Heights**, and Keep puts the loft there.

### A scan of several storeys, curved walls and room labels

A RoomPlan scan taken up a flight of stairs holds more than one storey. Each storey is now a floor of
its own: when you add such a scan, the scan step asks **This scan has several storeys. Which one is
the floor chosen above?**, naming each by the scanning app's own name where the file has one (else
**Storey 1**, **Storey 2**, with its height above the lowest), and draws that storey alone. The
message after it says which floor each other storey goes on, by your floors' order (the storey above
goes on the floor above); choose that floor and pick the same file again, and its storey is drawn
without asking. Where the file's storey heights and your **Floor Heights** disagree by more than
0.6 m, it says so. A scan of one storey reads as it always did.

A wall the scan saw as curved is drawn as short straight pieces along its curve where both its ends
meet the walls beside it; otherwise it stays a straight line between its ends, as before. Walls are
never squared: an angled wall keeps its angle.

A wall whose top slopes or steps along it (a ceiling stepping up over the open part of a room) is
kept with the scan, top and all. The 3D house holds one height a room, so it isn't drawn there yet.

RoomPlan labels the rooms it recognises (kitchen, bedroom, living room, dining room, bathroom). When
you draw a room on a scanned plan, a scanned outline whose label names that room is offered for it:
**Use the outline the scan calls Kitchen for …**. Nothing is renamed.

### Stairs in a room scan

Where a RoomPlan scan names a staircase, its row in **Mapping → Library** says **This scan shows
stairs**. **Review the stairs** draws each flight over the scan, its rise (check it with a tape), and
where it goes: stairs belong to the floor they leave going up, so a flight standing on the scan's
floor goes there, leading up to the floor above, and one whose top is at the scan's floor goes on the
floor below.

- **Keep** puts the flight in Live Aboard as a straight stairs piece, after a backup, where the scan
  lies. A scan can't tell which end is the bottom: check it in Live Aboard's **Furnish** and turn it
  if not. A flight already standing there is not added twice.
- **Not stairs** sets it aside; nothing changes.
- **Undo** takes the piece away again while it is as Keep left it.

Keep waits until the scan is lined up with its plan, Live Aboard is on (**Settings → Features**), and
you have PadSpan Pro or the Advanced map creation add-on, and says which.

### Scan history: every scan of a place builds on the ones before

Each scan you add keeps a record: when, the kind of file, what made it where the file says, the
floor and rooms it covers, where it was placed, everything it saw (walls with their heights and tops,
doors, windows and openings with their heights, stairs, furniture, floor surfaces, room labels) and
the plans corrected from it (**Check the plan's size**). The scan's row shows when and from what in
one line. The record stays when the scan's plan is deleted. Scans added before this version are read
from their plans as they are.

A room, an open area or a floor scanned more than once is one place (the same rooms, or outlines that
mostly cover each other), and its scans build on one another, oldest first:

- Each scan is lined up on the walls already known and their doors, in the house's own frame; the
  first lies where it was placed, and the house never moves. The first is the scan you placed yourself
  last, while it stands there (lined up on Mapping's Align editor or the iPhone app's line-up page,
  which PadSpan notes on the scan where it moved and forgets when an Undo puts it back; or the scan a
  room scan's correction was made from); else one placed by hand some other way (a line-up from before
  this version, a Take), the newest; else the oldest no correction only moved. A scan a correction only
  moved, laying another scan's rooms on theirs, is yours to move but never the first (where a correction
  moved every scan of a place, its oldest is, and nothing is laid on it but on your press); it is looked
  for further and, where it lines up on the place, its card offers to lay it back there. Two scans are laid on
  each other only where neither's walls cut the floor the other saw open: more than a metre of wall, all
  told, running across that floor from one side to another (through a doorway, a gap of up to 0.9 m
  between two walls along one line, a T-junction or a corner where walls cross), or round about a
  square metre of it (inside its outline, over 0.6 m from its walls and its outline's edges), refuses the
  line-up, however near the rest of their walls lie. A wall that only reaches into that floor from one
  side or stands free in it, with its own returns, corners or T-junctions (glass, a half wall or a
  railing ending more than 0.6 m short of the other walls), a wall 0.5 m or more
  above the floor (a loft's railing) and a line an older scan's outline was only closed along, across
  an opening, are no evidence; and a scan you placed yourself is taken where you put it (refined a
  little), never refused by this. A scan placed by its upload that doesn't line up near where it stands
  is looked for further (turned too), and so is an older one placed by hand.
- Each detail is matched by where it is (never by the scanning app's own ids, which change between
  scans): a wall within a scan's own error (5 cm) of a known wall, a door or window within 0.5 m, a
  piece of furniture or a stair of the same kind within 0.6 m (the nearest first, each piece once), a
  floor surface at the same height, a room label within 1.5 m.
- What a later scan adds is kept, and nothing an earlier scan saw is lost because a later one missed
  it. What two scans or more saw is made one, better than either: where they agree within 10 cm (about
  twice a phone scan's own error; 15 cm for a piece of furniture, whose box a scan fits less closely) a
  wall, a door or window and a piece of furniture are placed where they agree, each scan weighed by how sure it said it was (RoomPlan says high, medium or low for each
  wall, door, window and piece). A wall keeps the most any scan saw of it, its longest stretch; a
  measured height always beats one a DXF only guessed.
- Two files exported from one capture (a DXF and the RoomPlan JSON of the same scan) are one scan:
  two kinds of file (or the same file twice) added within half an hour of each other, whose walls line
  up to the centimetre nearly everywhere, which two separate scans never do. A scan added later, or a
  second file of the same kind, is a new scanning session, however alike its walls. Each detail takes what the file measured (RoomPlan's sizes, heights and kinds before
  a DXF's guesses).
- Furniture follows the newest scan (by when it was made: the day its file says, else when it was
  added) that saw a room whole (its walls and its floor) and has furniture there: a piece it saw
  stands, and a piece only older scans had in that room is gone (whole: its walls along the walls a
  scan measured there, and its floor). A piece two scans saw further apart than 15 cm, up to 0.6 m
  (moved, or one scan's box a little off), is drawn once, never twice and never halfway: where the
  newest of them that saw its room whole saw it, else where it was seen before. Two seen further apart
  are two pieces, unless the newer scan saw that room whole: then only its piece stands. A newer scan
  that saw only part of a room adds its pieces and removes or moves nothing, and so does a scan with no
  furniture there (a DXF exported without its pieces). Furniture is never asked about.
- A detail only one scan saw, and that scan was unsure of, is drawn lighter, never left out. So is a
  part of a scan that stands outside every room drawn on the plan (a room not drawn yet), and the card
  says where. So is a piece a scan saw through an opening, beyond the room it measured (most of it
  outside that scan's floor): the card says so, and it never decides a room's furniture.

Everything that reads scans reads the place as one: Live Aboard's and the Atlas's **Furniture from
scans**, Furnish's **Place the scan's guess** and **Size to the scan**, the rooms' connections, the
stairs and lofts a scan offers (each once a place, on one scan's row; the other says which), a plan's
size check (another file of the same scan is no second opinion), the floors' stacking check and the
usage report. A scan that won't line up with the rest of its place (most of its walls there lie on
nothing the others saw, or stand where they saw open floor) takes no part in it until you line it up:
it is shown where it stands, on its own, drawn lighter, with no room connection from it, and none of
its pieces standing on the place is drawn (never a second set over the place's own). A place of one
scan whose walls don't lie on the plan's rooms where it stands is drawn lighter too, with no room
connection from it, its card says to line it up, and it is never re-placed by itself. A plan traced on
the outer walls' outer lines is read as such: a room's scan placed right lies on it (its walls up to
0.5 m inside the plan's outside edge). A scan whose plan you moved to another floor is shown on that floor, on its
own (it is never laid on this floor's rooms). A scan whose picture you cut, turn or extend after adding it is left out of its place: what it saw
would land in the wrong spot, so it isn't used (its furniture guide goes too, as before).

**The place stands over every room it covers.** The rooms a place covers are worked out from where it
stands now, on the floor its scans were added to (while a plan of it is still there): a drawn room 60 %
inside it. A scan placed by an older
version on fewer rooms than it covers, or poking out of the rooms it is placed on (an open living room
and kitchen placed on the living room alone pokes into its neighbours), is placed again, once, by
itself, after the update, where both hold: every scan of the place still stands where its upload put
it, for certain, lines up with the place and turns 4° at most there, and its fit over every room it
covers covers them clearly better than where it stands
(never a place of one scan whose walls don't lie on the plan's rooms). Then, after a PadSpan backup, it
is placed over every room it covers, every file and scan of the place together; otherwise it is drawn
where it stands, its parts outside the drawn rooms lighter, and its card offers **Place it**.
It is settled where it stands, never carried to another room and never turned more than 15°. Its row
says **Re-placed over …**, and its card has **Undo** (while nothing moved it since). A new scan that
makes its place cover more rooms re-places it the same way, even one re-placed before (unless you
undid a re-place of it); the earlier Undo stays. A new scan that adds no room moves nothing by itself
(the card still offers it). A scan you lined up by hand or moved to another floor, or one whose upload
PadSpan can't tell (added before scans had records, with no note of where its upload put it), is never
placed over the rooms by itself: its card asks **This scan covers … Place it over both?**, and **Place it** does the
same, with a backup and Undo, every scan of the place that lines up together (one that won't stays
where it is until you line it up; a scan you lined up by hand stays yours afterwards: a later scan never
re-places it by itself). A PadSpan
backup restored never re-places anything by itself, whenever it was made. Calibration points, receivers and room outlines never move with a scan (on a scan's plan
placed again they are drawn again where they are); a room's outline changes only when you press **Take
the new outline**.

**A place stands where you placed it.** A place standing on a scan placed by hand is never fitted to
the drawn rooms by itself: its other scans that line up on that one, away from it, are laid on it. Once
after the update (and when a new scan makes the place cover more rooms), they are laid on a scan you
placed yourself by themselves, after a PadSpan backup, all of them together or none: only where every
one of them was placed by its upload for certain (never one added before scans had records whose
upload's placement nobody kept, nor one a correction was made from), turns 4° at most and keeps half
its floor where it stood. They follow your line-up even where it is off the drawn room. The card then
says **Lined up on the scan you placed by hand.** and has **Undo**. Otherwise, and on a scan placed by
hand some other way, the card asks instead of offering the rooms: **This place stands on the scan you
lined up by hand. Lay its other scans on it?** (else **Lay this place's other scans on the scan it
stands on?**), and **Place it** does it. The scan it stands on never moves by itself.

The scan's row says **A new scan of …**, and **See the place** draws what the scans know together
over this scan, says how many scan files and captures (scanning sessions) it has, how many details two
scans or more saw and how many one scan was unsure of, lists each scan with what it added (one
exported twice counted once), and says the lofts the scans show together: the loft finder
reads them all at once, so a loft each saw only part of is found, and offered on the latest scan's row
under **Review the lofts**.

- A wall further than 10 cm (and within 0.6 m) from where earlier scans had it, or stairs found
  elsewhere, is a change: **Take the later scan's** or **Keep what it had**. A wall is never averaged
  with one that far off.
- **Leave it out** takes one scan out of the place (**Put it back** returns it).
- **Take the new outline** gives a room the new scan's outline, laid on the place, after a backup, on
  its plan too; **Keep as drawn** leaves it; **Undo** puts it back. Receivers, calibration points,
  signal walls and furniture stay where they are.

A backup comes before every answer. A place that covers several rooms (an open plan) offers each room
its own part of the scans' outline, with its own **Take the new outline** and **Undo**: what lies in
that room, and up to 0.6 m beyond its drawn walls where the scans saw further (further on is a room
not drawn yet, nobody's), never another drawn room's ground; the line between two rooms it covers stays
where they are drawn to meet. A room the scans saw less than 60 % of is not offered (its outline would
shrink it). Take changes that room alone.

### The robovac's map on a floor with rooms

When the floor already has a plan and rooms, the import lines the robovac's map up with them and
keeps your rooms as they are (a map read from the robovac's address or its map camera; a map file
can't link the robovac). Under the preview, **Line it up with this floor's rooms** draws the robovac's
map over the floor's rooms where it fits best, with your room names, its score, and the room each
of the robovac's own rooms lands in. A robovac whose map has no rooms of its own yet is lined up by
the floor it covers. If it isn't quite right, drag the robovac's map, or nudge it and turn it a
quarter with the buttons beside it; with no fit to suggest, **Place it by hand** starts it in the
middle of the floor. **Link the robovac to this floor (keeps your rooms)** then links it, so it can
show live on that floor and run in your rooms. Nothing is saved until you press it. Where the
robovac's integration serves its map data, the preview draws the robovac's floor and walls under your
rooms, as its card does (below).

A robovac can lose its map and make a new one. Its card then says its map has changed, with **Re-fit
its map to its floor**: on Mapping → Layout that reads the robovac's map again (**Re-fit the robovac's
map**, under its link), says whether it has moved since it was linked, and **Link it again (keeps
your rooms)** links it again. The robovac's earlier map stays on the floor's plans until you remove
it. A Dreame-family robovac set up from its card offers to restore its saved map from its copy first
(step 1 of [Setting it up without its maker's app](#a-robovac-through-home-assistant)).

### Room location runs with the robovac

A robovac that runs Valetudo, with its map imported that way, can also help PadSpan learn your rooms.
It is optional, and nothing happens until you start a run. Stick a fixed-address Bluetooth beacon
(iBeacon or Eddystone) on top of the robovac, away from its laser turret. Not an AirTag or a Tile:
their addresses keep changing. PadSpan never hears the robovac itself, only the beacon on it.

The robovac's features (its map as a floor plan, the robovac on the Atlas and in
the 3D house with its card, room location runs, **Find mistakes**, and Wi-Fi while it cleans) need
PadSpan Pro or the Robot vacuum add-on ([chapter 25](25-padspan-pro.md#add-ons)); a Bright Pro key has
them too. Without one, the robovac is not drawn, and the import and **Start a run** say what they
need. Nothing stored is deleted: the link, the map and earlier runs stay, **Stop** and **Undo this
run** always work, and it all comes back with a key. The same add-on covers a robovac through Home
Assistant ([below](#a-robovac-through-home-assistant)).

The robovac shows on the Atlas and in the 3D house while its live position is on and Robovac
Import is turned on, whether people and tags are shown there or not. Press and hold it, or press the
round robovac button in the Atlas's corner ([below](#the-robovac-on-the-atlas-and-its-cleaning-presets)),
to open its card. For a robovac running Valetudo, the card talks to the robovac's own Valetudo,
so Home Assistant's vacuum entity and MQTT are not needed (any other robovac goes [through Home
Assistant](#a-robovac-through-home-assistant)). It shows what the robovac is doing and its
battery, with **Start**, **Pause** and **Dock**. Only an administrator can use it.

Under **Room location** the card lists what a run needs: the robovac's address (and its Valetudo user
and password, if its login is on), its map from Valetudo, and the beacon on the robovac, with whether
PadSpan hears it now. **Start a run** sends the robovac to spots about 1.5 m apart in every room, or
in the one you pick, each at least 40 cm from the walls, and never in a no-go area or by a virtual
wall or an obstacle on the robovac's map. At each spot it stands still for about 20 seconds while
PadSpan listens to the beacon, every packet each receiver hears (a little longer if too few
receivers heard it, and the spot is skipped if still too few did). If the robovac moved during the
stop, the spot is dropped; one it cannot reach is skipped. Calibration is backed up before every
run, and a run does not start if the robovac's map has changed since it was imported (its dock
moved; a robovac can lose its map and make a new one). The card says so beside its map when it opens,
with **Re-fit its map to its floor**, which lines its new map up with your rooms again (above). If a
Valetudo timer is due to start the robovac within two hours, the card says so.

PadSpan counts the beacon as on the robovac, as it does in a clean, and never asks you whether it is.
If the beacon comes off the robovac (a rug or a table can knock it off), it is still heard where it
lies, and its readings stop changing while the robovac moves on. Every reading wobbles, and how much
depends on the house, so each receiver's readings at a spot count with their own spread: a receiver
heard fewer than 8 times there sits that spot out, and every margin below grows with how much the
two spots' readings wobble. A spot goes into calibration once the beacon's readings at two later
spots have clearly moved from its own (at least two of the receivers that heard the beacon at both,
at least three of them, more than 2 dB and more than three times the wobble) and those two spots'
readings are clearly apart from each other too (two receivers 4 dB and four times the wobble or
more), since after a fall every reading is the beacon lying still. The spots still waiting when the
run ends, however it ends, go in then. Only proof that the beacon came off leaves spots out: spots
2 m or more apart (further when the readings wobble a lot) whose readings stayed put (every receiver
within 2 dB, or twice the wobble, on at least three receivers), none of them moved from another. The
run ends there, the card says so, and the spots read after the last one known to be taken with the
beacon on are left out: they reach neither calibration nor **Find mistakes**. The ones before stay,
with the run's **Undo**. With only two receivers hearing the beacon, PadSpan can't show a fall, and
the spots count. A comparison that can't tell either way (too few receivers heard both spots often
enough, or only one moved) counts for nothing. When the run has been to every spot, the robovac goes
back to up to two spots it already stood on, at least 2 m from the last spots, and stands there again
to look for a beacon lost before them; those readings are only compared, never added; after **Stop**
or when someone takes the robovac over it doesn't go back first.

Runs made by earlier versions may still have spots held for the old question **Is the tag still on
the robovac?**. The card lists them with **Add them**, which backs calibration up and adds them as that
run's points (Undo takes them out with the rest); left alone, they are left out 7 days after the run and
never added. Only an administrator can add them.

A spot another run stood on (within 0.5 m, in the same room on the same imported map) still goes in
as this run's own point, and the visits there share the weight, so the spot as a whole counts as
much as one point did instead of two that disagree, however many runs stood there. Every point
belongs to exactly one run, named in its label: Undo takes out exactly that run's points, and the
other runs' visits there count fully again. That holds after you restore any backup too: a run
whose points a restore brought back, even one you had undone, is listed again with its Undo.
Applying a choice to earlier runs never brings back a point you deleted by hand, and never adds the
spots of a run recorded by an earlier version, before they were checked for a fallen beacon: its
points stay as they are, and its Undo still works. The card says how many of a run's spots another
run's visit shares. Each spot also keeps the way the robovac was facing, so its effect can be checked
later; nothing uses it yet.

Before the first run you set **Calibration from the robovac** on the robovac's card, a slider; nothing is
picked for you, and you can change it any time:

- **Off**: nothing goes into calibration.
- **Light**: a new point at a quarter of your points' weight, only where no point lies within 1 m and
  the room has fewer than 3 points, or where PadSpan placed the robovac more than 1 m off.
- **Medium**: a new point at half weight wherever no point lies within 1 m, or beside the old ones
  where PadSpan placed the robovac more than 1 m off.
- **Heavy**: a new point at full weight wherever the robovac has none within 0.5 m, and Medium's spots.

On Medium and Heavy a spot the robovac visits again shares its weight between the visits; on Light and
Off it adds nothing. A new point never changes one already there. The same slider decides what the
Beacon improvement program's readings add (below).

Every spot's readings are kept with its run either way. When you move the slider, the card says what
it would change for earlier runs and lets you apply it (**Apply to earlier runs**: in one step, after
a backup, and undoable) or leave them as they are. After each run the card shows how your own test
spots scored before and after it. **Stop** ends the run and sends the robovac back to its dock; so does the
end of the run, a problem, or two hours. If the robovac heads back to its dock on its own, someone
or a Valetudo timer takes it over (cleaning, driving it, pausing it), or its battery drops below
20 %, the run ends there and PadSpan sends it nothing more; below 20 % a run does not start. **Undo this run** takes out exactly the points that run added, and none of your
own; every earlier run whose points are still there is listed on the card with its own **Undo**. A
run that was going when Home Assistant restarted, or when PadSpan was reloaded or a backup restored,
is over (the robovac is sent home); its points stay, and can still be undone.

The robovac's points count as PadSpan's own, like a pinned beacon's automatic points, not as yours.
Only a run's Undo removes them: the beacons' own clean-ups never touch them.

**Find mistakes** on the card opens a card of its own. From what is already stored (no extra driving),
it lists the receivers whose place on the map is worth a look, with a link to each one's placement.
A receiver needs to be heard at six spots or more, spread over 3 m and lying round it, so a run of
one room says nothing about a receiver in the next; the others are listed as not enough readings.
It never moves anything. It names the same receivers as the **Cleanup** card (below): one check, every
card.

### Cleanup: suspected bad points and receivers

The **Cleanup** card is on the robovac's card and in Calibration, for an administrator. Press **Review
suspected bad points**: PadSpan compares your older calibration with what the robovac heard at the exact
spots it stood on, and lists

- **Receivers** worth a look. PadSpan has three checks, each with readings of its own: where the
  receiver's signal fits over the points you collected and the robovac's location runs; the same over the
  robovac's pauses alone; and whether its readings changed at a date since you calibrated (it was moved,
  swapped or re-powered). **A receiver is listed only when two of the three agree, or when one alone is
  very strong**, and only where live positions would get no worse. It is a question, not a fact: signals
  can be wrong, through a wall that isn't on the map for one, and you know where it hangs. Receivers come
  first, because one that moved makes good points near it look wrong.
- **Suspected bad points**: points the robovac's readings contradicted at 4 different spots or more. The
  points a beacon left at one spot are one row and one change. The points PadSpan took by itself from a
  pinned beacon are not listed: they go with its pin.

Nothing changes unless you press it, one at a time:

- for a point, **Keep it**, **Count it less** (half its weight), **Move it** (to where the robovac's
  readings say it belongs) or **Delete it**;
- for a receiver, **It's placed right** (it is not listed for that again), **Show me**, **Ignore its
  readings from before** the day it changed (kept, not deleted), or **It really is there: move it**, only
  when you know it hangs there.

Before a change the card says what it does: how many test spots over the whole house PadSpan puts in
the right room now and with the change, and how many of the robovac's readings nearby are matched. If it
makes things worse it says so. A point you placed by hand is asked about twice. Calibration or the map
is backed up first (no backup, no change), and **Undo** under **Your changes** puts it back exactly as
it was.

On a wall screen the card shows the robovac's controls, its cleaning presets, its map and its own settings, larger;
nothing of its setup or its results.

At each spot the robovac also reports its own Wi-Fi signal. PadSpan keeps the last 2,000 of these for
the Wi-Fi coverage map, and other integrations can read them.

The robovac can also report its Wi-Fi while it cleans on its own. Turn on **Collect Wi-Fi while it
cleans** on its card (it is off until you do). While the robovac is cleaning or driving, and its live
position is on, PadSpan reads its Wi-Fi and where it is about every 5 seconds, and nothing while it
is docked or during a run. These readings are taken on the move, so each counts a tenth of a
standing-still one; PadSpan keeps the last 5,000, apart from the run spots. On the Wi-Fi coverage
screen they are faint squares under the diamonds, with **While it cleaned** to hide them.

### A robovac through Home Assistant

A robovac that doesn't run Valetudo still gets its card, through Home Assistant's own vacuum entity.
Pick it once: on **Mapping → Layout → 🤖 Import from a robovac**, under **Your robovac**,
press **Pick it from Home Assistant**, choose the robovac and press **Use this one**. Its card offers
the same choice under **How PadSpan reaches the robovac** while neither a robovac nor an address is set,
and **Change** on the card picks another. A robovac with an address always goes by its address, so a
robovac running Valetudo keeps everything above. Nothing is read from a robovac until you pick it, and
**Open its card** there opens the card even when the robovac isn't drawn on the Atlas.

The list says how far PadSpan goes with each robovac, best first:

- **room location runs**: the Dreame family (Dreame, MOVA, Mijia and Trouver, through the Dreame
  integration from HACS).
- **map and live place**: a robovac running Valetudo that Home Assistant knows over MQTT. Its card
  offers its own address in one tap (**Use** and the address), and from then on it is a robovac
  running Valetudo as above, with runs and Wi-Fi.
- **card only**: every other vacuum in Home Assistant.

The card shows what the robovac is doing and its battery, with **Start**, **Pause** and **Dock**
where its integration has them, and **Open in Home Assistant**. **What works with this robovac** goes
through each feature (Start, Pause and Dock; its map as a floor plan; the robovac on the maps; room
location runs; **Find mistakes**; Wi-Fi at each stop and while it cleans): a ✓, a → with the one
thing to do, linked to the page where you do it, or a ✗ and why. A robovac whose map and place come
through its maker's cloud says so, and about how often they arrive; PadSpan reads them from Home
Assistant and sends nothing to any cloud itself. The two Wi-Fi lines are a ✗ when its integration
doesn't report the robovac's Wi-Fi signal; for a robovac running Valetudo over MQTT they are a → to its
own address, as above.

Its map comes in from its map camera, with the same import. For a Dreame-family robovac that is its
live map camera, and a run then plans its spots on PadSpan's own rooms; turn on its **Map data**
camera in Home Assistant and import from that one for runs on the robovac's real walls (PadSpan never
turns an entity on itself). A robovac with no map yet (a new one, or one whose mapping run was cut
short) says so: let it finish a mapping run first.

A Xiaomi robovac through the Xiaomi Miio integration, and a Roborock (not a Q7 or Q10), do room
location runs too, and so **Find mistakes**, once their map is imported from the Xiaomi Cloud Map
Extractor camera (from HACS) and lined up with your floor. PadSpan sends the robovac to each spot
through Home Assistant and reads where it stands from that camera, which reads the robovac's map
from Xiaomi's cloud about every 5 seconds; a run plans its spots on PadSpan's own rooms. Until then
**What works with this robovac** links the extractor. These haven't been tried on a real robovac yet.

Room location runs with these robovacs are experimental. The first run of a kind PadSpan hasn't
driven itself asks you once before it starts. Some Dreame-family robovacs reach a spot by cleaning a
10 cm square there at the quietest suction, or by mopping it at low water on a robovac without a
self-washing dock; Home Assistant's Dreame integration puts the settings back afterwards. The others
reach each spot in their camera patrol, and that patrol speaks its own message out loud even with the
robovac's volume at 0: the card says so before a run, and while the robovac's **Streaming voice
prompt** setting is on it offers **Turn it off** (PadSpan never changes it unless you press). A run
starts only while the robovac is charging on its dock with at least 40 % battery, never while it
cleans: a dock without power, or a robovac not seated on it, is said plainly before anything is sent.
A robovac that has sent nothing new for a few minutes while Home Assistant says it is moving is shown
as not answering (it may be off, stuck or out of battery), and a run going then ends. A schedule in
the maker's app can still start the robovac during a run, which then ends. Everything else about a
run (the beacon, the backup, **Undo this run**, **Find mistakes**) is as above. On a wall screen the
card shows the robovac's controls, presets, map and settings, never its setup or results.

**Setting it up without its maker's app.** A Dreame-family robovac needs its maker's app once, to sign
in and join your Wi-Fi. The rest is done under **Set up** on its card, by an administrator, in this
order. Each step shows ✓ once it is done and → when it is the next one, and the card names the next
step at the top, so you always know what to do next:

1. **Map this floor** sends the robovac to map the floor it sits on. It goes only while it charges on
   its dock with at least 40 % battery; when it can't, the card says why before you press anything
   (a dock without power, a robovac not seated on it, a battery too low). While it maps, the card shows
   how much floor it has covered, its battery and how long it has been at it. The robovac saves its map
   when it gets back to its dock by itself, and the card then says whether it did. If it stopped away
   from its dock (its battery may have run out), no map was saved: put it back on its dock, let it
   charge, and press **Map again**. Once a map is saved, **Map again** asks first: the new map can
   take the place of the saved one, with its rooms' names and anything set on it in the maker's app
   (such as no-go zones), and the new map has to be lined up with your floor again. With the Beacon
   improvement program on, the robovac can also stop for 90 s at a spot or two while it maps, for its
   beacon readings (at most 30 % added to the run).

   **Mapping again over a map that is lined up.** Once the robovac's saved map is lined up with this
   floor, **Map again** also says whether that map is backed up on the robovac. While the robovac maps,
   PadSpan lines the new map up from its dock: where the dock is now and which way it faces, against
   where the link had it. So the robovac stays in the right place on your maps while it maps, and your
   rooms stay as they are. The card then says PadSpan lined the new map up from its dock (and how
   far it turned it); **Re-fit the robovac's map** on Mapping → Layout gives a closer fit. Once the new map is saved, step 2
   checks it again.

   **When the robovac shows another map.** If the robovac shows a different saved map from the one lined
   up with this floor, or its map has moved, step 1 says so and offers to restore first: **Restore …
   from its copy of …**, naming the map and the copy's date, puts the copy backed up on the robovac
   back (asked first; leave the robovac on its dock while it does). Lining the new map up again, in step 2 or by hand in
   Mapping, is the second choice, for when the robovac holds no copy.
2. **Line it up with your floor.** PadSpan lines the robovac's saved map up with your rooms right on
   the card. This step waits until the robovac has saved a map: a map it hasn't saved is made again on
   every run, often turned or moved, so PadSpan never lines one up. Once the map is saved, press
   **Line it up with your floor**. PadSpan tries every floor that has rooms. When it is sure (a good
   fit, nearly all of the robovac's floor inside your rooms, and no other floor fitting nearly as well),
   it links the robovac at once, says so, and offers **Undo**. When it isn't sure, it draws the robovac's
   map over your rooms, lists where each of the robovac's rooms lands, and waits for you to press
   **Link it**; to place it by hand, use **Mapping → Layout → 🤖 Import from a robovac** as
   before. If your house has no rooms drawn yet, **Make this floor from the robovac's map** makes the
   floor from the saved map, with its rooms. After **Map this floor**, PadSpan does this step by
   itself once the robovac is back on its dock with its map saved: if its dock didn't move, the link
   simply takes the new saved map; otherwise the new line-up is checked against the one made from the
   dock while it mapped, and linked by itself only where the two agree, else shown for you to check.
   Your rooms are never changed, and nothing goes into calibration.
3. **Name the rooms from your floor plan.** Its map has to be lined up with your floor first
   (step 2). Each of the robovac's own rooms is then matched to your rooms by the floor they share:
   - one that lies in one of your rooms gets that room's name;
   - one that covers two of your rooms (a kitchen and a pantry) can be split along your wall between
     them, then each part is named; with no wall between them in your plan, it gets the larger
     one's name; one that barely gets into the pantry may just be named Kitchen;
   - two or more that lie in one of your rooms are named "Kitchen", "Kitchen 2", largest first, so
     they stay separate rooms; you can choose to merge them into one instead (if they touch);
   - one in none of your rooms keeps its own name, unless you pick one.

   Check the list, change any that are wrong, and press **Name them on the robovac**. One question
   says everything that will happen (each split and merge, and how many rooms get named) before
   anything is sent. Each split and merge is read back on the robovac's map before its rooms are
   named; presets made of the robovac's rooms may need setting up again after one. With the robovac's
   "Map data" camera turned on in Home Assistant, the match uses the robovac's own room outlines;
   without it, the rooms' boxes on its live map, and the card says so. The list waits until PadSpan
   has checked that the robovac's map still sits where it was lined up; if it has moved (the robovac
   made a new map), the card asks you to line it up again first, so no room gets the wrong name.
   Naming needs the robovac's own rooms, and it gets them when it saves its map: a robovac whose map is
   not saved says so, and meanwhile its rooms come from your floor plan, and presets clean each of
   them as a zone.
4. **Back up its map.** Once its rooms are named, PadSpan backs the saved map up on the robovac, so it
   can be restored from the card if the robovac ever shows another map (step 1). **Back up now** does
   it any time, and the card shows the date of the copy the robovac made.
5. **Beacon readings**, where the robovac can take them: the Beacon improvement program's On/Off. On
   each clean PadSpan starts, the robovac can stop for 90 s at a new spot so PadSpan can check where it
   places the beacon riding on it, adding at most 30 % to a clean. Because PadSpan learns the floor
   the robovac reaches from its saved map when it is lined up, the first clean already takes several
   readings.
6. **Cleaning presets**, further down the card, made of those rooms.

### The robovac on the Atlas, and its cleaning presets

Once a house has Robovac Import on (with the Robot vacuum add-on), every
screen has a round robovac button in the map's lower right corner, made like the emergency button at
the top right, on the flat map and in 3D, wall screens included (**Robovac: controls, map and
settings**). It opens the robovac's full card, as a press and hold on the robovac does: what it is
doing, **Start**, **Pause** and **Dock**, its cleaning presets under **Clean**, its map and all its
own settings, then **Setup and results**. The button is an administrator's, and it is there also
while the robovac does not answer, since its card is where that is fixed. Untick **Robovac
button** in a screen's **⋯** list (**Show on this screen**) to hide it on that screen.

A smaller card can sit above the button, off unless a screen ticks **Robovac** in its **⋯**
list: what the robovac is doing and its battery, and its presets, shown only while PadSpan can read
the robovac.

Both cards start with the robovac's **Cleaning mode** where its integration has one (Home Assistant's
Dreame integration, Ecovacs, Valetudo over MQTT): **Vacuum**, **Mop** or **Vacuum + mop**, the one
the robovac is set to filled with a ✓. A robovac that can vacuum first and mop after has **Vacuum, then
mop** too, and **Both at once** for the single pass that does the two together. Some robovacs offer
**Vacuum, then mop** only while they are not cleaning. A tap sets the robovac's own setting, which every clean goes by,
whoever starts it. Settings such as **Mop extend** don't make the robovac mop; they only change how it
mops. The same setting leads the **Mopping** group of the robovac's own settings.

Under **Clean** on the robovac's full card, **New cleans start as** is the standing choice for every
clean PadSpan starts, from either card: **Vacuum**, **Mop** or **Vacuum + mop** (those the robovac
has), or **Last used**, the default. With one of the first three, PadSpan sets the robovac to that
mode just before each new clean, and the robovac stays in it afterwards. A chip pressed at the top
just before a start wins for that one clean; the card says so. If the mode can't be set, the clean
is not started and the card says why. **Last used** leaves the robovac's mode as it is. PadSpan
doesn't change cleans started in the robovac's own app. Each robovac has its own choice, an
administrator's to change, shown where Home Assistant can set its vacuum-or-mop mode (as with the
Dreame and Ecovacs integrations, or Valetudo over MQTT).

**If it stops with an error:** when the robovac stops with an error in a clean PadSpan started and the
error lasts half a minute, PadSpan sends it home with its own go-home command. If it then only stands
paused, PadSpan sends it once more, never a third time. Its card and the small card on the Atlas say
where and when it stopped and what came of it: that it is on its way, that it is back on its dock, or
that it isn't moving and needs a hand where it stands. That goes once the robovac is on its dock or cleans
again; that PadSpan sent it home stays until the next clean, since this one wasn't finished. A robovac someone
has just paused, or has just told to do something else, is left to them, and after a restart of Home
Assistant PadSpan only says that it stands. Cleans started in the robovac's own app or
by its schedules are left alone, unless an administrator turns on **Also for cleans started outside
PadSpan** on its card, under **Setup and results**. The message names a room once the robovac's map is linked.

While the robovac cleans, or holds a clean paused, the card's status line says how far the clean has
got ("Cleaning Kitchen · 42 %"), a small badge beside the robovac's icon on the flat map says the
same, its name in 3D reads "Robovac · 42 %", and a tap on the icon says "42 % of this clean
done". The number is the robovac's own where its integration reports one (Home Assistant's Dreame
integration does, for Dreame, MOVA, Mijia and Trouver robovacs). Otherwise, for a clean started from
the Atlas, PadSpan estimates it from the area cleaned so far and the rooms the clean covers (for
**Full house**, the floor the robovac has reached). With neither, no number is shown. It never shows
100 % before the clean ends,
and it goes once the robovac docks, goes idle or heads home.

While the robovac can start, the small card lists what it can clean: **Full house** first, then every
room the robovac can clean from PadSpan, a button each, side by side and sorted by name, then each
preset set up for it. They are the same rooms the robovac's card offers
for a preset (see below), by the same names; with many rooms, their buttons scroll within the card. A preset of just one room, named as
that room's button is, is not listed a second time; it stays on the robovac's card. A one-room preset
with a name of its own (such as "Kids room" for the Bedroom) is still listed.

A tap on a room picks it: it fills in green with a ✓, and a second tap lets it go. Once a room is
picked, **Go · 1 room** (or **Go · 3 rooms**) appears right after the rooms, never scrolled away
with them; it starts one clean of the picked rooms. PadSpan sends them in the order you picked
them: a robovac running Valetudo at its own address follows it for its own rooms (a Viomi, a Midea or
a Roborock M1S doesn't), other robovacs may choose their own order, especially when
they clean zones or Home Assistant's areas. The picked rooms are kept only on that screen: they
clear when the clean starts, when the card closes or another robovac's tab is picked, after 5 minutes
without a tap on the rooms, and when the robovac is seen cleaning, whoever started it; a picked room
the robovac no longer offers drops out. Only picked rooms are filled: **Full house** has a green
outline. Anyone at the screen
can start a clean. **Full house** asks first ("Start cleaning the whole house?"), so a stray tap on
a wall never sends the robovac round the whole house; **Go** and a preset start on the tap. Rooms
cleaned as zones go at most four at a time (five on a Roborock); more are refused with a word to pick fewer. One of the
robovac's own rooms that it no longer has by that number and name is refused, never cleaned as
another room: if one of
the picked rooms is gone, nothing is cleaned, and the card then shows the rooms as they are now.
While several rooms are cleaned, the status line names two ("Cleaning Kitchen, Laundry · 42 %") or
counts more ("Cleaning 3 rooms · 42 %"). The robovac's full card lists the same under **Clean**,
with the same picking and **Go**. While it cleans,
the card offers **Pause** and **Dock**, which ask nothing. During a room location run it offers only
**Dock (ends the run)**: the run ends, the robovac goes back to its dock, and the points made so far
stay.

An administrator sets presets up for groups of rooms on the robovac's own card, under **Cleaning
presets**: a name
(such as "Kitchen + dining") and its rooms, then **Save presets**; **Delete** takes one away. For a
robovac running Valetudo at its own address, or one through the Dreame integration, the rooms are the
robovac's own rooms from its map, named after your rooms where its map is lined up with your floor,
and one whose map has no rooms of its own (a map it has not saved) is cleaned room by room all the
same: its presets are made from your rooms on the floor its map is linked to, and are cleaned as
zones drawn from those rooms. Another robovac cleans single rooms only through Home Assistant's own
room cleaning, where its integration has it: its presets are made of your rooms that are also areas
in Home Assistant, and in Home Assistant its rooms must be tied to those areas first (open the robovac
there, then its settings). PadSpan asks once before the first clean that way. **What works with
this robovac** says how many of its rooms are tied and names those that aren't. As you press a preset
or a room, PadSpan asks Home Assistant for the robovac's rooms: if a room tied to it is no longer on
the robovac's map (a map made again), the clean is refused with nothing sent, since Home Assistant
would leave that room out without a word. If the robovac still isn't cleaning a minute after the
rooms were sent, its card on the Atlas says so. Some integrations clean rooms their own way where
Home Assistant has no room cleaning for them. A Xiaomi robovac through the Xiaomi Miio integration,
and a Roborock whose Home Assistant can't clean its rooms (not a Q7 or Q10), clean your rooms as
zones once their map is imported from the Xiaomi Cloud Map Extractor camera and lined up with your
floor; before each clean PadSpan checks that the dock is still where it was. A Shark robovac cleans
its own rooms from the Shark app, by name; only names in title case ("Living Room") are offered,
since Home Assistant's Shark integration accepts no others. These three haven't been tried on a
real robovac yet. Without any of these, the robovac cleans **Full house** only, and its card says so
under **Cleaning presets**. One of the robovac's own rooms that its map no longer has by that number is
struck through
until the preset is set up again.

### The robovac's map and its own settings, on its card

The robovac's full card (the round button on the Atlas, or a press and hold on the robovac) shows
these right under its controls and presets, for an administrator, wall screens included:

- **The robovac's map**: the map it made, read again every 10 seconds while the card is open. Where
  its Home Assistant integration serves the map's data (Home Assistant's Dreame integration does),
  PadSpan draws the map itself: the robovac's floor and walls, without the room bubbles, icons,
  numbers and furniture of the integration's map picture. **Robovac** shows its rooms in soft colours
  with their names small, its dock and where it is now. Once its map is linked onto one of your
  floors, **House** shows your floor plan's rooms with where the robovac is now, and **Both** shows the
  robovac's floor and walls under your rooms, lined up the way the link fits them, with your room
  names only. A robovac whose integration serves no map data shows its map camera's picture instead.
  Each browser remembers the last choice. A robovac running Valetudo at its own address is drawn from
  the map PadSpan reads from it, as one through the Dreame integration is.
- **The robovac's own settings**, open (its heading folds them away): every setting its Home Assistant
  integration has for the robovac (cleaning mode, suction, mopping, volume, voice, do not disturb,
  maintenance resets and the rest), grouped under **Cleaning settings**, **Sound**, **Do not
  disturb**, **Maintenance** and **Other**. Each has a control that works (a list, an **On**/**Off**
  switch, a number with **Set**, a time, or **Press** for a button) and shows its state in Home
  Assistant now. Nothing changes until you use a control, and a change goes straight to the robovac. A
  button that resets or deletes something asks first, and so does choosing another of the robovac's
  maps: that breaks PadSpan's link to the floor and its presets until it is linked again.

Under **Setup and results**, **In 3D** says where the robovac's map goes in the 3D house (**Mapping →
Furnish → Build ▾ → From the robovac's map**: its furniture, rugs, doorways and openings, and each room's
floor, [chapter 17](17-furnish.md#furniture-from-the-robovacs-map)). **Build furniture from its map**
(with PadSpan Pro and Live Aboard on) opens Mapping → Furnish with the robovac's map under the house and places
the beds, sofas, tables, counters and rugs it found, as one step: drag and change them, one **Undo** takes them
back, and nothing is kept until **Save**. Its number is how many it would place. For a robovac that keeps photos
of what it finds on the floor (the Dreame integration's **AI obstacle picture**), **Photos of what it
finds, for each floor's colour** switches them on or off on the robovac itself. They go through the
robovac maker's cloud and can show people or pets; PadSpan sends them to your AI only when you ask, in
Furnish.

### The Beacon improvement program

The Beacon improvement program lets a robovac check, during its ordinary cleans, where PadSpan
places the tag riding on it. It is in the Robot vacuum add-on and off on every house until an
administrator turns it on, on the robovac's card (**Beacon improvement program**, On). It needs the
robovac's live position (turned on when the robovac's map is lined up on its card, or with **Mapping →
Layout → 🤖 Import from a robovac**), the tag on the robovac named on the card, and the robovac's
dock on its map; the card says which one is missing.

On a clean PadSpan starts, the robovac stops for 90 seconds at a spot it has already cleaned, away
from its dock, the stairs and the walls, with the robovac's own Pause, and PadSpan listens to the tag
on it. Then the same clean carries on: PadSpan never sends the robovac anywhere. Each clean stops at a
new spot. The stops add at most 30 % to a clean, counted from the time it has spent cleaning so
far, and a clean too short for that makes none.

- **Which cleans:** only cleans PadSpan starts, which are **Full house** and the presets on an Atlas
  screen, and **Start** on the robovac's card; and PadSpan's own mapping run (**Map this floor**),
  which can stop at a spot or two. A clean started in the robovac's own app, or by its
  schedules, runs as it is, unless **Also pause cleans started outside PadSpan** is on (it is off
  until you turn it on). Never during a room location run.
- **Sweeping only:** a clean that mops, or sweeps and mops, makes no stops, and neither does a clean
  with the mop fitted on a robovac that mops whenever it has one.
- **Small rooms:** with **Also read small rooms as it cleans (no stop)** on (it is off until you turn it
  on), a room of 6 m² or less on PadSpan's plan, such as a pantry, gets one reading from the robovac's
  whole time inside it, with no stop: also in a clean that mops or one started outside PadSpan. One
  room gets one such reading a clean, and none where that clean already stopped or stood still in it.
  It goes into calibration as the moments the robovac stood still on its own do: on Heavy only, at
  half the weight. While it is on, such rooms have no survey spots: theirs are set aside, so readings
  there can become points, and **The robovac's tag at rest** scores only the rooms over 6 m². A small
  room's reading is never held back for a survey spot in the room next to it either, so such a spot can
  end up with a point less than 1 m away, and its score is then less independent. Turn it off and they
  are back as they were.
- **Bypass beacon improvement program,** on the robovac's card and on the Atlas's robovac card, for
  anyone at the screen: the next clean (or the one going) makes no stops, and after it the program
  carries on by itself. **Turn back on** undoes it before then.
- **Skip,** also for anyone at the screen, ends a stop going at once, and the robovac carries on
  cleaning.

While a stop is going, the robovac's status says **Pausing for a beacon reading (2 of 3)** instead of
Paused, with the seconds left and the room, and **Skip this reading**. On a wall screen the card
shows the line without the button.

The robovac is never left paused:

- it is resumed at once on Skip, Bypass, a low battery, the program, the add-on or Robovac
  Import turned off, an unload of PadSpan or a restart of Home Assistant (before Home Assistant
  stops);
- a command from anyone else (the card, the Atlas, Home Assistant, or the robovac doing something it
  was not asked to) lets the program go, and that clean makes no more stops;
- if the robovac does not carry on after a stop, the card and the Atlas say so, with **Resume**, and
  so they do when PadSpan can't tell whether it paused (it can't be read). A robovac whose reported
  position moves while it stands in PadSpan's pause (its own map wobbles) is resumed, and that
  reading is left out. A stop found more than 3 minutes late after a restart, or whose robovac can't be read
  for 10 minutes after it, is asked about the same way ("Paused for a beacon reading before Home
  Assistant restarted: resume it?") rather than resumed by itself. Anyone at the screen can press
  **Resume**, also once the program has turned itself off. It sends the robovac's Start only while the
  robovac is still paused: once it has docked, gone idle or carried on, the line goes by itself;
- after its first stop, PadSpan checks that the robovac carried on with the same clean, not a new
  one. If not, it turns the program off on that house and says why on the card; it does the same
  after two stops in a row the robovac did not carry on from. Turning it on again tries once more. If the robovac
  started a new clean instead, it is left cleaning.
- A problem the robovac reports pauses that clean's stops; once the robovac cleans again, they go on.

The card shows, under **Beacon improvement program**:

- **This clean so far** (or **Last clean**): how many readings, the time they added and its share of
  the clean, and why a clean made none, when it made none;
- **The robovac's tag at rest:** how many of the survey spots were visited, then the right floor and
  the right room, each as so many of so many spots with the range the true share most likely lies
  in, the typical error and the distance 3 in 4 lie within, one line per room (with its range), and
  the rooms with too few spots yet. Survey spots are a fixed set, about one per 5 m² of each room,
  that nothing is ever tuned on, so the score stays honest. Where the card also scores the right
  room while the robovac cleans, that score is shown beside it;
- **Show the results map:** the survey spots on the floor, green for the right room, amber for the
  wrong room on the right floor, red for the wrong floor and grey for not visited yet; the bigger
  the dot, the bigger the error.

These scores are for the tag riding on the robovac, about 10 cm off the floor and standing still, not
for a phone someone carries.

**If the tag falls off:** when the tag's readings stay put for about two minutes while the robovac
cleans well away from that spot, measured on receivers close enough to have shown a change, or read
at the dock far below the dock's own nightly reading, the robovac's card shows **Beacon fell off on last
run**, the robovac button on the Atlas flashes, and the phones your alerts go to are told once. That
clean's readings from after the last one known to be good are left out, and no more stops are made until the tag is back: press **It's back
on**, or PadSpan sees for itself on the next clean that it is riding again. A tag never climbs back on
by itself: when the same clean's readings clearly follow the robovac again and nobody pressed **It's
back on**, the alarm was wrong, it clears, and the clean's readings count and its stops go on.

Unless it finds that, PadSpan takes it that the tag is on the robovac: every reading of the clean counts, and
you are asked nothing. If you find that the tag had come off after all, press **Undo** on that clean.

**Look for points in earlier cleans** shows on the card while earlier cleans may still have points to give.
Older versions left out readings they were not sure of, and sometimes a whole clean. PadSpan goes through those
cleans again and lists each with how many calibration points it has to give. Nothing is added until you press
**Add its points** on a clean. Calibration is backed up first, your own points don't change, and each clean gets
its own **Undo**. A clean whose row on the card says readings were held back by an earlier version has **Add
them** on that row: one press does the same for that clean. A clean you told an earlier version had lost its tag
keeps your answer: its row says so and offers nothing to add. Readings of a receiver you set aside on the Cleanup card or cleared with Radio Reset stay
out.

**What it adds to calibration:** with **Calibration from the robovac** set to Light, Medium or Heavy on
the slider, the robovac's readings add points by the slider's rules, after a backup, never at a
survey spot. On Heavy, the moments the robovac stood still on its own during a clean add points too.
On all three, a clean has as many stops as its 30 % allows, and one stop in four goes to a
survey spot. A spot where it stood on
an earlier clean takes three visits at most. How still the robovac must stand
while it is read follows its own measured wobble. The card lists each clean's readings, how many
became points and why the others did not, with **Undo**.
The points go in as the robovac cleans, after each stop and every few minutes, so a clean cut short by an
error, a restart or a dock it never reached keeps them; **Undo** works during the clean too.

What it records, and where: the readings at each stop; a 2-minute reading at the dock at 03:00 each
night, only after the robovac has charged there for 30 minutes, without moving it; a minute at the
dock after a clean; the robovac's track and the moments it stood still on its own during a clean. Beside
those, for the last 40 cleans, how strongly each receiver heard the tag all through the clean, every two
seconds: small files of their own (about 150 kB each), not part of the limit or the download below.
Everything is kept only on this Home Assistant (up to 50 MB; the oldest months go first, after 24
months at most), and **Download the readings** saves it as one file. Nothing is sent anywhere, and
nothing goes into calibration unless the slider says so. With the opt-in usage report on, it counts readings made, resumed,
skipped and bypassed, why a clean made none, and each clean's added time in ranges: counts only.

#### Tighten PadSpan's guesses

Under the program's block, **Tighten PadSpan's guesses** uses these readings to correct where PadSpan
places things. Both of its switches are off until you turn them on, and neither ever adds to,
changes or deletes a calibration point.

- **Decide the room's floor on its own.** Next to an open stairwell, receivers on the floor above
  can hear a room below louder than that room's own floor does, and a device standing downstairs is
  shown upstairs. With this on, PadSpan works out the position as before, but names the room, and so
  the floor shown, by each floor's loudest receiver, and moves it to another floor only when that
  floor leads by 8 dB for two readings in a row; it goes back once the lead falls under 4 dB. The
  same switch is in **Settings → Tracking → Positioning Choices**. It changes how every device is placed.
- **Correct guesses room by room.** In a room where the robovac's readings agree that PadSpan's
  guesses sit off to one side, later guesses there are moved back by that much: at most 2.5 m, and
  less near the room's walls, so a guess never jumps at a line. A room is corrected only from 4
  readings at 3 different spots over 2 cleans or more; a room whose readings disagree, or whose
  guesses are already within half a metre, is left alone. Only readings on the right floor count.
  It moves every device PadSpan places in that room, not only the robovac's tag.

One line per room says how many readings, spots and cleans it has, and whether its guesses are
corrected, waiting (and for what) or left alone. The corrections are worked out again after each
clean, and each new set is judged on the readings that came after it: the card says how much closer
PadSpan's guesses got on readings the corrections had never seen, or that there are too few yet. A
room whose new readings got worse is held back by itself until they recover. When a receiver is moved,
a wall is drawn or the radio model changes ([chapter 11](11-calibration.md)), PadSpan's guesses change,
so the old corrections stop at once and new ones are learnt from the readings after it.

**Go back to the previous corrections** returns to the set before the newest one. **Undo** turns
both switches off and puts every correction away (kept on this Home Assistant, not deleted); new
ones are worked out from the next cleans and used only once you turn them on again. With the
opt-in usage report on, it counts the days each was on, the sets made, undone and gone back from,
the effect in four ranges, and how often the room's floor changed: counts only.

#### What the robovac found

While the Beacon improvement program is on, **What the robovac found** on the robovac's card compares
where the robovac really was while it cleaned with what each receiver heard there and with your map,
and lists what looks wrong in plain words, each with how sure it is (**How sure: high**, medium or
low). A finding needs enough readings before it is shown; until then the card says the robovac needs
a few cleans with the program on. Nothing changes unless you choose it.

- **Receivers**: one whose place on the map is worth a look, or that changed since calibration (**Open
  Cleanup**: it is the Cleanup card's own list, answered there); one far weaker than its distance allows, everywhere or on one side
  (a wall, an appliance or the way its antenna faces); one that never hears the robovac's tag near
  where it is drawn, or catches few of its packets.
- **Floor with no room**: floor the robovac drives that no room covers (draw a room, or extend one
  over it), or floor just past a room's edge (its wall is probably drawn too far in).
- **Calibration points**: points named for another room than the one they lie in, listed to check in
  Calibration; and the points the Cleanup card suspects (**Open Cleanup**).
- **Doors and openings**: where the robovac crosses between two rooms, the card asks what is there:
  **Door, usually open**, **Door, usually closed**, **Open space**, **A wall, leave it** or **Not
  sure, ask later**. It also asks where the robovac goes through a wall PadSpan has, and where it never
  uses a door PadSpan has between two rooms it cleans (**Usually closed**, **Open**). Where it
  crosses freely along a wide line, it asks whether it is one open space (**One open space, keep
  both rooms**, which is usually best, or **Merge the two rooms**). An answer changes only the walls
  PadSpan uses for positioning, after a backup: "Door, usually open" cuts the opening out of the
  wall, "Door, usually closed" adds a door, and "Open space" keeps both rooms but stops treating the
  line between them as a wall. Rooms are never merged by themselves: Merge is noted, and you merge
  them in Mapping.

Each finding has **Show me** (to the place to fix it) and **Ignore**; ignoring a receiver or a suspected
point takes it off the Cleanup card too. What you applied or answered is
listed under **Changed from here**, each with **Undo**; two answers that changed the same wall are
undone newest first.

### More than one robovac

PadSpan takes up to five robovacs in one house, for example a Dreame through Home Assistant and a
Roborock through Home Assistant's own Roborock integration. One Robot vacuum add-on (or PadSpan Pro)
covers all of them.

- **Add one**: open the robovac's card, go to **Setup and results**, and press **Add another robovac**.
  Pick one of Home Assistant's vacuums, or give the address of a robovac running Valetudo (its login,
  if it has one, goes on its own card afterwards).
- **Each robovac is its own**: its card, its link and map, its cleaning presets, its settings, its tag,
  its room location runs and its Beacon improvement program switch. Each robovac needs its own tag.
  The readings the program keeps and the corrections made from them are the house's, from every
  robovac.
- **Tabs**: with two robovacs or more, the robovac's card shows a row of their names at the top; everything
  below belongs to the robovac picked. The Atlas's robovac card has the same row.
- **On the Atlas**: each robovac is drawn under its own name. A tap shows its small card, a press and
  hold opens its full card. The round robovac button opens the robovac that is cleaning, or the one you
  used last on that screen.
- **Remove one**: on that robovac's card, **Setup and results**, **Remove this robovac**. PadSpan asks
  first. Its link, presets, runs and settings in PadSpan are deleted; points it added to calibration
  stay; the robovac itself is not changed. The first robovac is never removed this way: unlink it on its
  card instead.
- **Mapping → Layout → 🤖 Import from a robovac** imports for the robovac whose card you opened
  last, and shows the same tabs.

With one robovac nothing changes: no tabs, and it is still called "Robovac".

## More than one floor: lining them up

Each plan keeps its own place in metres. With two floors or more, line them up so a stairwell on
one sits over the stairwell on the other. This is on **Mapping → Line up floors** (Advanced):

1. **Floor Heights**: as in step 4.
2. **Floor Assignment & Ceiling Heights**: one row per plan, with its **HA Floor** and **Floor
   level**. **Save** on a row keeps it. Untick **Show** to hide a plan.
3. **Alignment Overlay**: choose a **Reference** (fixed, and measured) and a **Target** (the plan
   you move). Drag the Target until the stairwells and outside walls line up. **Scale +** and
   **Scale −** resize it, **−15°**, **﹢15°** and **0°** turn it, and **Opacity** helps you see both.
   Nothing is kept until you choose **Save Alignment**.
4. For a closer fit, **Point Align**: click the same real point on both plans (a stairwell corner),
   three pairs or more, then **Compute**. It rates the fit Excellent, Fair or Poor, in metres.
   **Apply** moves the Target on screen; then **Save Alignment**.

PadSpan refuses an alignment that would put more than half of a plan's calibration points off the
map. **Compare Maps**, in the Library, rates how well your floors line up once you're done.

### Floors stacked: the check

With two indoor floors or more, **Mapping → Library** starts with one line, **Floors stacked**, that
checks each floor against the one below it by what the house already holds, strongest first:

1. **A scan of both storeys**: one capture measures both floors in one frame, so where its other
   storey's walls land says where that floor really is.
2. **The stairwell drawn on both floors**: a room named for stairs (Stairs, Stairwell, Treppe,
   Escalier, Trap) on both floors is the same hole in both slabs.
3. **The outside walls**: an upper floor stands on the walls below wherever it doesn't overhang or
   step back.

Each is asked the same thing: where do the upper floor's lines lie best on the lower floor's, by a
small turn and shift? It speaks only when at least half of them lie on the lower floor's once lined
up, and calls the floor off only where the move shifts some of its lines by a wall's thickness
(15 cm) or more and lays on at least half of what lay off. The line says, for each pair, that the
floor lines up, that it sits off (by how much, and which way on the plans: left, right, up, down),
or that there isn't enough to tell, with what would tell it.

Where a floor sits off, **Review** lists what would move and **Move** moves the floor as a whole,
after a backup: its plans (so each picture moves with it) and everything stored on that floor, rooms,
receivers, lights and sensors, beacons, signal walls, sub-zones, calibration points and Live Aboard's
furniture, stairs and doors. The floor below never moves. The robovac's map and the points it
recorded stay where they are: line the robovac up again afterwards. **Undo the last move** puts
everything back, until a plan of that floor is moved again. Where the evidence disagrees, or only a
few outside walls line up, the card says so and **Move it anyway** asks for a second press.

Basic mode has no Line up floors tab: switch the mode button to Advanced to line floors up.

## Changing it later

- **A room's outline**: the **Rooms** page, **Edit outline**; in Advanced, **Mapping → Edit**, the
  Rooms tool, or **Mapping → Layout** for the rooms in metres.
- **What stands in a room you reshape or move**: when you save a changed room in **Mapping → Layout**
  (**Save corrections**), what stands in it moves with it: receivers, lights and sensors, fixed
  beacons, signal walls, sub-zones, Live Aboard's furniture and calibration points. Across and up and
  down, each keeps its distance to the wall nearest it, so a lamp by the left wall stays by the left
  wall and nothing ends up outside the room. If the room gets too small for that, each keeps its share
  of the way across instead. Before saving, PadSpan says how many things move and how many of them
  are calibration points. Calibration points move only after a backup of calibration, and a button
  under **Save corrections** puts them back. Points from the robovac's own map stay where it put them. What you dragged yourself
  in the same edit stays where you put it, and nothing in another room or on another floor moves.
- **What was on a plan whose place you corrected**: its row in **Mapping → Library** says so, and
  **Review** lists what could move, nothing ticked. The picture is right and its place was wrong, so a
  room traced on the plan and everything placed on it go to the same spot on the picture: what stands
  in such a room stays in it. What stands in no room goes too, if that plan is the only one of the
  floor there. A room scan's outline is a change of a room's walls, as in Layout: what stands in the
  room keeps its distance to the nearest walls of the new outline.
- **A receiver's place or height**: Calibration → **Tune**, or the **Receivers** page (**Place** or
  **Move**).
- **The scale**: Mapping → Edit → 📏 Measure (Advanced), or Setup's Set the scale step.
- **A plan you no longer want**: Mapping → Library, **Delete**. Its picture and what was drawn on
  it go; the rooms in metres and calibration points with a position in metres stay.
