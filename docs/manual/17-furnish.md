# 17. Furnish

[Contents](README.md)

Furnish puts furniture, devices and people into Live Aboard, the 3D house
([chapter 16](16-live-aboard.md)). It needs PadSpan Pro and Live Aboard turned on, and it is in
**Mapping → Furnish**: the tab appears next to the Atlas builder once Live Aboard is on, in Advanced
mode. As in Edit, nothing is stored until you press **Save**, and **Undo** steps back through
everything.

## Adding a piece

**Build ▾** adds a piece of furniture or a device: a sofa, a bed, a nightstand, a bench, an
ottoman, a table, a lamp, a TV, stairs and more, or a plain **Box**. Each kind has its own sliders (a
sofa's seats and arms, a bed's size, a table's shape). They are simple shapes in the Sims' spirit,
not scans.

A sofa's **Sectional** makes it straight, an L (its return on the left or the right) or a U, with
**Main part depth** and **Return width**; a sofa can be up to 5 m wide and 3 m deep. Sofas placed
before this stay straight, exactly as they were.

The other ways in:

- **From a photo**: photograph a real piece and PadSpan builds a matching one. It needs Home
  Assistant 2025.8 or newer with an **AI Task** that can read images, picked in **Settings → AI**,
  where **Furniture from a photo** can also be switched off ([chapter 19](19-ai-features.md)). With a
  cloud AI Task, the photo leaves your house to be read; it is never stored. It asks for one real
  measurement unless something of known size (a door, a tape measure) is in the photo. If the answer
  makes no sense, you get a box, never an error.
- **Library**: furniture other PadSpan houses shared. Turn on **Shared library** in the Live Aboard
  settings and accept its terms first. Off, Live Aboard never contacts the library.
- **Import**: doors, windows and furniture from a Sweet Home 3D file (`.sh3d`), or, with RoomPlan
  import on (**Settings → Features**), from a phone's room scan (`.usdz` or `.json`). Each door or
  window goes on the nearest wall; one with no wall near it is left out and counted. You see them
  first and pick what to keep.
- **From the robovac's map**: furniture your robovac drove round ([below](#furniture-from-the-robovacs-map)).
- **People & devices**: below.

## Kitchens and bathrooms

**Build ▾** has a **Kitchen** and a **Bathroom** heading:

- **Kitchen**: base cabinets (doors, drawers, or a drawer over doors), wall cabinets, tall cabinets
  (with an oven, or an oven and a microwave), a sink with one or two bowls, a hob or a cooker, a
  dishwasher and a fridge. Each base unit has its own worktop, so a row of them reads as one.
- **Bathroom**: a toilet, a basin (on a vanity, a pedestal or the wall), a bath and a shower.
- A sink's or basin's **Height** goes up to the top of its tap: a 1.2 m sink has its worktop at
  0.9 m, level with the cabinets beside it, and fits under a sill as high as its worktop.
- To put up a wall cabinet, set its **Height in room** to 1.45 m (the usual height over a 0.9 m
  worktop) and drag it to the wall, or use **Hang on wall**.

A base cabinet can be up to 7 m long and 1.6 m deep, so one piece can be a whole counter run or a
kitchen island.

## Room sets

**Build ▾ → Room sets** furnishes a whole room in one tap: **Kitchen, one wall**,
**Kitchen, L-shaped**, **Bathroom**, **Bedroom**, **Living room**, **Dining room** or **Office**.

- Turn the view so the room is in the middle, then pick a set.
- Pieces go along the walls, backs to them, stepping past doors, windows and anything already there,
  and always inside the room. PadSpan tries each wall and keeps the one that fits the most.
- In a kitchen, the wall cabinets hang over the base units, and the sink goes under a window.
- A piece with no room is left out, and the message says how many.
- It is a first go to adjust. One **Undo** takes the whole set away.

## Furniture from the robovac's map

A robovac drives round your furniture, so its map has the furniture's footprint in it. With a
robovac linked to one of your floors ([chapter 9](09-setup-the-map.md#the-robovacs-map-on-a-floor-with-rooms);
Robovac Import on), Furnish can read it:

- **Robovac map**, beside **Build ▾**, shows the robovac's map faintly under the house, and the shapes it
  drove round as dashed outlines (amber for a plain one): a bed, a sofa, a table and its chairs, a
  counter run, a kitchen island. **Build ▾** has the same under **From the robovac's map**.
- A shape is offered once two or more of the robovac's maps, after different cleans, show it, so a
  chair pulled out for a day or a bag left on the floor is not. If the robovac names furniture on its
  map itself, those come first, by name (**The robovac named it**).
- Tap an outline and its card says what it most likely is (**Likely**, **Maybe** or **Not sure**),
  its room, its size and how many cleans saw it. Under **What is it?**, pick that kind, or another
  under **Something else…**: it is placed at the robovac's size and spot, with the kind's own height,
  to drag and change after. An island is offered as a base cabinet labelled Island.
- **Place all plain ones**, under **Build ▾**, puts the clear-cut beds, sofas, tables and counters
  in at once; one **Undo** takes them all back.
- **Size to the robovac map**, on a piece you already placed over one of the shapes, gives it the
  shape's width and depth; it keeps its own height.
- **Not furniture** forgets a shape (a bag, a box, a pet's bed) on this browser.
- **Rugs.** A robovac whose carpet sensor found rugs (a Dreame or MOVA robovac through its Home
  Assistant integration) offers each as a rug where it lies, named by the robovac, from the first time
  PadSpan reads its map, so the floor shows where it is carpet and where it is hard. A rug can be as
  big as the room; one under 0.3 m² is a speck of the sensor and left out, and so is a carpet deleted
  in the robovac's app. Only a carpet covering nearly all of its room (85 % or more) is that room's
  fitted carpet; anything less is a rug.
- **Doorways and openings**, under **Build ▾**, cuts into the walls each way from one room to the next
  that the robovac's map names: a **doorway** where it is about a door's width, an **opening** (no wall
  over it, floor to ceiling) where it is wider. One where a door, window or doorway is drawn already
  is left out. A Dreame or MOVA robovac's map lists them; for any other robovac, PadSpan finds them on its
  map: along each wall two rooms share, where the robovac reached floor right across the wall line, it
  drove through.
- **Floors from the robovac**, under **Build ▾**, gives each room that has no floor chosen yet the floor
  type the robovac's app keeps for it (tile or wood; a room a carpet of the robovac's nearly covers is
  carpet). A floor you chose yourself is never changed. If the robovac says the same for every room, the
  message says so: that is often only the robovac's default. Where the robovac keeps photos of what it finds
  on the floor (its obstacle pictures, switched on in its app or in Home Assistant), a panel says how
  many and which AI would read them (the one in **Settings → AI**); nothing is sent until you press its
  **Send** button. They can show people or pets, and a cloud AI is paid per photo by your own account.
  The robovac's card has **Floors from the robovac** too, under **In 3D**: it opens Furnish and presses it. Up to eight photos, two a room, are read, five minutes at most, and it
  stops at the AI's first failure and says why.
- A doorway the robovac measured narrower than a door is drawn a door wide. An opening is a doorway with
  no wall over it: tap it in **Edit** and **Over it** switches between **Wall** and **Nothing: an
  opening**.

Nothing is kept until you press **Save**. PadSpan reads the robovac's map after each clean and keeps
only the shapes it found and one coarse copy of the latest map to draw under the house. A house
without Furnish and a linked robovac is not read. [Get the most out of your robovac with
PadSpan](https://padspan.traks.ca/guides/robot-vacuum/) shows this with the rest of the robovac's
features.

## Floors and walls

Tap a room's floor (with no piece picked) and its panel opens (for the kitchen, **Kitchen: floor and walls**). Tap
another room to switch to it; tap outside the house to close it.

- **Floor**: **As drawn** (the room's colour, as before), or a material: **Wood**, **Light wood**,
  **Tile**, **Stone**, **Carpet** or **Concrete**. Each is drawn with its own colour and its planks or
  joints, laid square to the room's longest wall. On **High**, wood, tile, stone and concrete have a
  sheen: the lamps and the sun show in them as soft reflections that move with the view (tile the
  most, carpet none); a room with no material has a little.
- **Its colour**: the floor's own colour, instead of the material's.
- **Read the floor from a photo**: take or pick a photo of the room's floor, and the AI you chose in
  **Settings → AI** says what it is made of and its colour, and sets both. Any AI Task Home Assistant
  has works: a local one (Ollama) or a cloud one (OpenAI, Google, Anthropic). The photo is made small
  first, sent once, and kept nowhere.
- **Walls**: the colour of the room's walls on the inside. The other side of a wall it shares keeps the
  next room's colour.
- **One wall a colour of its own**: lists the room's walls by number and length; pointing at a row
  outlines that wall. Give one an accent colour.
- **Outside walls**: the colour of the outside walls of the whole floor.
- **As drawn** next to any colour takes it back to how it was.

Each change is one **Undo**, and nothing is kept until **Save**. The floors and walls are in Live
Aboard's own file, so a PadSpan backup carries them and a restore brings them back.

They show in Live Aboard's own looks, **Classic** and **Studio** (**Views ▾ → Look**), and in the
Atlas's look with Showcase off (Classic's colours). A Showcase theme keeps its own colours: there the
house looks as it did. Until you pick something, nothing changes anywhere.

## Moving and setting a piece

- **Drag** a piece across the floor. Its back snaps to the walls, and two short lines show how far it
  is from the nearest walls.
- **Arrow keys** nudge it 1 cm (Shift: 10 cm); **[** and **]** turn it 15° (Shift: 1°).
- Its panel has its label, size, its builder's settings, colours, **Turn**, **Floor ▲ / ▼**,
  **Height in room**, exact **X, Y, Height and Angle**, **Duplicate** and **Delete**.
  **Stand on what's under it** puts a lamp on its table; **Hang on wall** at a height you pick.
- Warnings tell you when a piece doesn't fit (through a wall, off the floor).

## Stairs

**Build ▾ → House → Stairs**: which way they turn and the floor they go up to. Their height is the
gap up to that floor, and they open a hole in it.

- **Shape**: Straight, L, U, **2 landings** or **3 landings** (round an open well).
- **Style**: **Closed** (solid steps), **Open** (treads on a board each side), **Treads only** (as if
  fixed into the wall) or **Floating** (treads on one steel spine).
- **Rail**: **None** until you pick **Both**, **Inside** or **Outside**. **Rail style**:
  **Balustrade**, **Topless** or **Single bar**.
- **Stairs in stair rooms** (shown when there are some): a first guess for each room called Stairs,
  Stairwell or Staircase that has none yet and a floor above, sized to the room.
- **Read stairs off the plans (AI)** (with **AI map-building research (experimental)** and
  **Stairs from your floor plans** on in **Settings → AI**, and an AI Task picked): your AI looks for
  stairs on each floor plan and adds what it finds, unsaved. It is a first guess: check every one.
  A plan is sent to your AI only when you press it.
- **From a file**: Import brings a Sweet Home 3D staircase in as stairs, and a RoomPlan scan's stairs
  too.

## A piece that's a real device

**This is a device…** links a piece to a Home Assistant entity, and it behaves like it: a lamp glows
in its light's colour, a TV lights up while playing, a fan's blades turn, a washer shakes while it
runs, a robovac leaves its dock while working, a radiator glows while heating. If the entity is
renamed, the piece follows it; if it is deleted, the piece shows **Unlinked** and stays put.

## People

**People & devices** shows each Home Assistant person in the house:

- **A figure** made with sliders (height, build, hair, colours), or **from a photo**. A figure is
  never a likeness. The photo path asks first that the person agrees, and sends nothing until that
  is ticked. It recommends a local AI Task.
- **Simple or lifelike.** A **Simple** figure is one smooth body and a head. A **Lifelike** one is
  a shaped body with a sculpted head and a painted face (eyes in the colour you pick, brows, a nose,
  a mouth), hair in one of six cuts (none, short, long, a bun, a ponytail, curly), hands and shoes.
  It wears what you pick (a T-shirt, long sleeves, a hoodie or a jacket; trousers, shorts or a
  skirt; its shoes' colour; a beard; glasses; a cap) and walks on its legs when the person moves:
  each foot stays where it is put down while the body passes over it, and the arms swing against
  the legs. A new figure starts lifelike. A figure you made before stays simple until you change
  it. A photo fills in the clothes and colours, never which body, a beard or the eyes' colour.
- **Doors, seats and standing still.** Going into another room, a person walks through the door,
  doorway or opening between the two, not through the wall; with none drawn, they cross square to the
  middle of the wall the rooms share. Someone who stays in one spot by a sofa, a chair or a bench (two
  reads of the live map in a row, a few seconds apart) walks to it and sits, and gets up before going
  anywhere else. On **High**, someone standing shifts their weight or looks round now and then. A
  person standing or seated costs no drawing at all between those moments.
- **Hold a person in Live Aboard** to change their figure where they stand: the card shows the
  figure walking beside its settings, and **Save** keeps it. Someone with no figure yet gets a new
  one there. A tap still shows their small card. The card does not open on a wall screen.
- **Carries**: which phones and tags each person carries, from what PadSpan tracks. Those place the
  person in Live Aboard and on the Atlas.
- People are never shared: figures live only in this house's 3D file. Deleting a person in Home
  Assistant takes their figure with it.

**Show people** and **Show tags & scanners**, in Settings or in Live Aboard's **Views ▾**, show or
hide them.

## Sharing a piece

**Share…** shares a piece you built to the library: only its shape, sizes, colours and the details you
fill in, never a photo or anything about your house. A title with an email, phone number, address
or link is refused. You can withdraw a share later.

## Clearing it out

**Settings → Atlas → Live Aboard** has **Remove all furniture…** (administrators). A backup is taken
first; to bring the furniture back, restore that backup ([chapter 22](22-backup-restore-moving.md)).
