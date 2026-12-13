# Floors, doors and people at rest

### New
- **Read a floor from a photo.** Tap a room's floor in Furnish and use **Read the floor from a photo**: the AI you chose in **Settings → AI** says what the floor is made of and its colour, and sets both. It works with whatever AI Task your Home Assistant has, local (Ollama) or cloud (OpenAI, Google, Anthropic). The photo is made small, sent once, and kept nowhere. A room's floor can also have **Its colour** now, instead of the material's.
- **Floors from the robot vacuum.** Under **Build ▾ → From the robot's map**, **Floors from the robot** gives each room the floor type the robot's app keeps for it (tile or wood). Where the robot keeps photos of what it finds on the floor (its obstacle pictures), up to eight of them are read by your AI for each room's material and colour.
- **Rugs from the robot vacuum.** A robot whose carpet sensor found rugs offers each one in Furnish as a rug where it lies, so the 3D floor shows carpet and hard floor. A carpet deleted in the robot's app is left out.
- **Doorways and openings from the robot vacuum.** **Doorways and openings** cuts into the walls each passage the robot's map names between two rooms: a doorway where it is about a door's width, an opening with no wall over it where it is wider. Anything already drawn there is left alone. The robot items need a Dreame or MOVA robot through its Home Assistant integration; carpets and floor types need no AI.
- **People use the doors.** Going into another room, a person walks through the door, doorway or opening between the two instead of through the wall. With none drawn, they cross at the middle of the wall the two rooms share.
- **People sit down.** Someone who stays put by a sofa, a chair or a bench walks over and sits, and gets up before they walk anywhere else. On **High**, someone standing shifts their weight or looks round now and then. A person standing or seated still costs no drawing between those moments.

### Changed
- **Softer highlights in Classic.** In Classic's colours (Classic, and the Atlas's look with Showcase off), a brightly lit surface eases toward white instead of turning flat white, and the darks are a little deeper, so the house has more contrast. Names, chips and glows keep their exact colours.
- **Shiny floors on High.** Wood, tile, stone and concrete floors show the lamps and the sun as soft reflections that move with the view. Tile shines most, carpet not at all, and a room with no floor material a little.
- **Floors and walls in the Atlas's look.** Floor materials and wall colours from Furnish now also show in the Atlas's look with Showcase off, which uses Classic's colours.
