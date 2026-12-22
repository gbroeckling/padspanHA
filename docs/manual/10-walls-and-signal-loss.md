# 10. Walls and signal loss

[Contents](README.md)

A wall eats some of the Bluetooth signal on its way from a phone or tag to a receiver. Walls you
draw on the map tell PadSpan how much. That is what keeps a phone in the kitchen from being counted
in the room behind the kitchen wall, and the neighbours' phones out of your living room.

You don't need every wall. Draw the ones between rooms that get mixed up, and the outside walls if
neighbours' phones show up inside. Walls need a map with a scale ([chapter 9](09-setup-the-map.md)),
because they are stored in metres.

## Drawing a wall

1. Open **Mapping → Edit** and pick the **Signal walls** tool.
2. Pick the **Material** (below). Name the next wall if you like.
3. Click on the map to start the wall, click at each corner, and finish it. It is saved the moment
   you finish. **Undo point** takes back the last click; **Cancel drawing** drops it.

Every wall you draw gets the material that is picked, until you change it. The list starts on
**Metal**, the strongest, so pick the material first.

**Enclose (3dB walls)** draws thin 3 dB walls round the picked room in one go: good for ordinary
interior walls.

## The materials

Each material is one number, in dB: more dB, more signal lost going through it.

| Material | Loss | What it's for |
|---|---|---|
| **Open (Loft) — no wall** | 0 dB | No wall: an opening to the floor above or below, or a room edge with no wall on it. |
| **Interior stud wall** | 3 dB | Drywall or plaster on wood or metal studs: most walls inside a house. |
| **Clear glass** | 3 dB | An ordinary window or glass wall. The 3D house draws it as a window. |
| **Brick** | 4 dB | A single brick or block wall. |
| **Custom** | 6 dB, or what you set | Anything else. A wall with no material counts as Custom 6 dB. |
| **Outside wall** | 8 dB | An outside wall of ordinary build: siding or veneer, sheathing, insulation, drywall. |
| **Concrete** | 8 dB | Poured concrete, foundation walls. |
| **Metal** | 12 dB | Steel doors, metal studs, a garage door, an appliance wall. |
| **Low-E glass** | 15 dB | Energy-saving coated (metallised) glass. The 3D house draws it as a window. |
| **Outside wall, energy-efficient or stucco on mesh** | 16 dB | An outside wall with foil-backed insulation or metallised glass, or stucco on metal lath. |

Pick **Custom** and a **Loss through it** box appears (0 to 30 dB). Set it before you draw.

These are starting numbers, not measurements of your house. Brick, Concrete, Metal and Custom keep
the numbers they always had, which are PadSpan's own. The others are worked out from published
figures, and none is a measurement of that wall in a house:

- **Interior stud wall**: PadSpan's pick between two figures, NIST's density fit for two sheets of
  drywall (about 1.6 dB, at 1.5 GHz) and a planning vendor's table for a drywall partition (5.4 dB).
- **Outside wall** and **Outside wall, energy-efficient or stucco on mesh**: half of the ITU's median
  building entry loss at 2.4 GHz for ordinary and for energy-efficient buildings (about 15 and 31 dB).
  Those are for the whole building; taking one wall as half of it is PadSpan's own inference.
- **Clear glass**: the middle of a vendor's table (2–4 dB).
- **Low-E glass**: the top of what a European study found for coated glass over whole houses
  (10–15 dB; one pane alone measured 24 dB in a test chamber).

They are on the gentle side on purpose: Bluetooth gets round a lot of walls through doorways, gaps
and ceilings, so the loss PadSpan sees is usually less than the wall alone would cost.

A wall keeps the number it was drawn with: a new material in the list, or a new starting number,
never changes a wall you already drew.

**Learning what your walls cost.** Walls keep the number you pick. With **Learn what each kind of
wall costs** on (**Settings → Tracking → Positioning Choices**, off by default), PadSpan also learns,
from your calibration points and your robovac's readings, how much more or less each kind of wall
costs in your house: inside walls, outside walls, glass, brick and concrete, metal, and walls with
your own number. That is one correction per kind, never one per wall (a house's readings are too few
to tell each wall apart), at most 8 dB either way, never down by more than the lightest wall of
that kind costs, and none at all for a kind too few readings cross. PadSpan tests it on your own spots, each kept out of the learning, and uses it only where
they are placed clearly better with it; **Calibration → Model** says what it found. Your walls and
calibration points are never changed.

**Floors are different.** Each floor between two places starts at 10 dB, and PadSpan learns the
real figure for each pair of floors from your own data once it has enough.

## Is my house anywhere near that?

Figures often quoted for Wi-Fi planning at 2.4 GHz, the band Bluetooth uses, give a feel for it. They
vary a lot with thickness, damp and what's inside the wall.

| Real wall | Roughly |
|---|---|
| Drywall or plasterboard on wood studs | 2–4 dB |
| Wooden door, ordinary window | 2–4 dB |
| Brick, single course | 6–10 dB |
| Concrete block | 6–12 dB |
| Poured concrete, stone | 10–20 dB or more |
| Old plaster on wire (metal) lath | 10–20 dB, sometimes much more |
| Low-E or coated window glass | 10–30 dB |
| Metal: steel doors, foil insulation, a fridge, ductwork | 15–30 dB or more |

Old houses catch people out twice:

- **Plaster on lath.** Wooden lath does little. Expanded metal lath (common from the 1920s on, and
  in repairs) acts like a screen. If a wall like that sits between two rooms that keep swapping
  devices, draw it as **Metal**, or **Custom** at 12 to 20 dB.
- **Thick masonry.** A solid stone or double-brick wall is nearer **Concrete** or Custom 10 to 15 than
  Brick.

## Open edges: rooms with no wall between them

A loft, or a kitchen and living room that are one open space: signal already passes where no wall
is drawn, but marking the edge open records it on the map, and the 3D house leaves the wall out
there.

- **Open edge: tap a room edge**: tap a room's edge on the map. Only the stretch it shares with the
  room next door opens; an edge with no neighbour opens whole.
- **Open all edges** gives every edge of the picked room an Open (0 dB) wall. It asks first.
- **Remove open edges** takes back the open edges this tool marked along the room.

A room's edges can be marked once its outline is saved. In Live Aboard, an open edge can have a
glass railing or none: the **Railing** button on its row ([chapter 16](16-live-aboard.md)).

## Doors and windows that open

A steel door blocks signal when it is shut and none when it is open. PadSpan can follow that with
the door's own sensor.

1. On a wall's row, choose **Door** (**Mark a door/window on this wall**).
2. Click the two ends of the door on the wall. **Pick again** starts over.
3. Choose its **Linked sensor**, a Home Assistant door or window sensor, and its
   **Door/window material** (it starts as the wall's own).
4. Choose **Create door/window**.

A door or window loses its loss while its sensor says open, whatever it is made of (a **Metal** one
its 12 dB, a **Low-E glass** slider its 15 dB), and gets it back when shut. PadSpan reads the sensor
at each update and waits for two readings in a row before it changes, so a flickering sensor can't make
rooms jump. Walls linked to one sensor change together.

- **A sensor that reads backwards** (it says open while the door is shut): press **Invert** on the
  door's row. It then reads **Inverted**, and both the map and positioning take the sensor the right
  way round.
- **An opener:** the linked sensor can be a Home Assistant cover, such as a garage door opener. The
  door is open while any part of it is open or while it is moving. An opener reports its own
  position, so **Invert** never flips it.

## Which rooms connect

Which rooms you can walk between is not the same as which rooms hear the same receivers: a loft and
the room under it hear the same receivers, but nobody walks between them. PadSpan works the ways
through out of what you have drawn and recorded, and shows them in **Mapping → Layout → Room
connections**:

- a door or a doorway drawn on a wall, in Live Aboard or on the map (a wall named a door, or with a
  door sensor);
- an open edge between two rooms (a doorway), or over a room below (a loft edge: seen into, never
  walked);
- stairs: the room at their foot and the room at their top;
- a door with no room behind it: a way outdoors;
- the ways your robovac drove from room to room: on its map, and, while **Use the rooms'
  connections** is on, on its tracks (one place it went through in two cleans or more);
- a room beside a double-height room on the floor below: a loft edge, by the same rule the 3D house
  draws its railing.

Each row says what joins two rooms and where it came from. Turn one off where there is no way
through, change a doorway into an **open-plan divider** where two rooms are one open space, or add
one that is missing. A change you make is kept as you made it: PadSpan never works it out again over
your change (**Back to worked out** hands it back). A room with no connection on its floor is listed
too: for that room nothing changes.

**Use the rooms' connections** (Settings → Tracking → Positioning Choices, off by default) lets the
room vote read them: a move between two rooms on one floor with no way between them needs every
vote in the window instead of most of them (two rooms drawn wall to wall keep the usual rule: they
may be open to each other), so does a move between a loft and the room it looks into, and a change
across an open-plan divider waits for the vote instead of following one strong reading. Moves to
another floor are left to the floor's own rules. It is used only where PadSpan's own test, on your
calibration spots and the robovac's (the robovac's alone where it has no others), finds it clearly
better than the usual rule (rooms 8 m apart); where only the robovac's spots test it, the ways worked
out from the robovac's own driving are left out, as its spots cannot test them. The row in Room
connections says what the test found.

## A receiver that hears the neighbours

Walls help only when they are between the phone and the receiver. A receiver on an outside wall, or
on a floor above a shop or a flat, also hears the street and the people downstairs. For that one
receiver, **Bluetooth → Scanners → Min signal** (**Min signal: off** unless you set it) ignores
anything it hears weaker than the level you pick, say **Ignore < -90** on an outside wall or
**Ignore < -80** by a front door.

- Positioning and Occupancy's phone count stop using those faint readings from that receiver.
- Everything else still sees them: the receiver and advert lists, Forensics, Traceback and
  calibration.
- A phone in the room reads far stronger than that at its nearest receiver, so it isn't lost.

## How to tell a wall is wrong

- **A phone or tag sticks to the room on the other side of a wall**: the wall is weaker on the map
  than in real life. Go one step up (Brick, then Concrete, then Metal), or Custom with a bigger
  number.
- **A device in a room can't seem to hear the receiver right beside it**: there may be a wall drawn
  between them that shouldn't be there, or one much too strong.
- **Calibration helps either way.** It fits how fast signal fades in your house, which soaks up a lot
  of what the walls don't get right: [chapter 11](11-calibration.md).
