# Wall Screen Guide

How to put PadSpan on a tablet or a screen on the wall and leave it there.

## Which page to show

PadSpan has two pages in the Home Assistant sidebar:

- **PadSpan HA** (`/padspan-ha`): everything, with its menu.
- **Atlas** (`/padspan-lights`): the device map alone, made for a screen. Turn it on in
  **Settings → Atlas → 💡 Atlas — Mapped Light Control → Show the Atlas in the Home
  Assistant sidebar** (restart Home Assistant once).

For a wall screen the Atlas page is usually the one you want: the map fills the screen and the
controls fold into a slim rail down the left (☰ floors and device types, ★ presets, ⚙ zoom and
view, 🏠 Live Aboard, ‹ hide the rail).

## Kiosk links for the main page

Add these to the PadSpan HA page's address to open it ready for a screen:

| Address | What it does |
|---|---|
| `/padspan-ha?kiosk=1` | Hides PadSpan's own menu and chrome, and never shows trial or invite offers |
| `/padspan-ha?view=follow` | Opens on one view (any view's id: `overview`, `follow`, `traceback`, `maps`, …), whatever the browser last used |
| `/padspan-ha?view=maps&tab=lights&light=light.kitchen` | Opens Mapping → Atlas builder with one light picked |

You can combine them: `/padspan-ha?view=follow&kiosk=1`. To hide Home Assistant's own header and
sidebar as well, use a kiosk add-on for Home Assistant (for example kiosk-mode from HACS) or the
tablet's own kiosk browser.

## After an update

A screen opened with `?kiosk=1` reloads itself once after PadSpan updates, so it never runs old
code. Any other browser shows a bar with a **Reload** button instead.

## Wall mode: `/padspan-lights?kiosk=1`

Open the Atlas page with `?kiosk=1` and it becomes a wall: the whole house fits on the screen
(all its floors, top to bottom), the header goes, and the rail, the legends, the 3D view's bars and
room names, and the rain grow with the screen. On a 1080p screen everything is its usual size; on
a 4K screen it is twice the size, so it reads from across the room. The screen is also kept awake
while the page is open, if Home Assistant is reached over HTTPS (or on the screen's own
`localhost`); otherwise set the screen's own sleep setting. The first-time Live Aboard card isn't
shown on a wall, since nobody is there to tap it. Home Assistant's own sidebar is hidden too, on that
browser only, so the map has the whole screen; **Show HA** on the Atlas page (without `?kiosk=1`)
brings it back.

The plain wall mode is free, with no key.
With PadSpan Pro it needs the Atlas's new layout, the one with the rail (**Settings → Atlas →
Atlas layout → Icon rail**); with the classic layout, `?kiosk=1` only drops the header. Without PadSpan Pro, a
wall always draws the new layout's map.

### Sizing a wall for its room

**Settings → Atlas → Wall screens** sets how big a wall draws things.

- **Size from the screen** (the default): a 4K screen is twice a 1080p one.
- **Size for my room**: give the screen's size and how far away people usually are (or tap a
  preset: desk monitor, kitchen tablet, hallway screen, living-room TV, big TV). PadSpan sizes the
  text by how big it looks from there, the rule control rooms use, so a 55-inch TV across a room
  gets much bigger text than a 27-inch monitor on a desk, even though both are 4K.
- **Text size** (Small, Comfortable, Large) moves either one up or down.
- **Dim at night** darkens the wall between sunset and sunrise (it needs Home Assistant's Sun).
- **Protect against burn-in** moves the picture a couple of pixels every few minutes (OLED screens).

The card's preview shows a 4K screen to scale, and the text's height in centimetres. Walls pick up
a change within half a minute.

Each screen can also have its own size. The card builds the link, for example
`/padspan-lights?kiosk=1&wall_in=55&wall_m=2.5` (55 inches, people 2.5 m away); add `&wall_text=24`
for larger text. A screen opened with its own link ignores the house setting.

On a wall, the controls over the map fade out 30 seconds after the last touch, mouse move or key,
and come back with the next one.

Three more options in **Settings → Atlas → 📺 Wall screens**, all off until you set them:

- **Calmer 3D at night**: while the wall is dimmed, rain, fans and other moving things in the 3D
  house move about 10 times a second instead of up to 60, which is less work for the graphics card.
  By day nothing changes.

- **Show each floor**: every 15 s to 5 min the wall shows the next floor (All, then each floor on
  its own), flat map and Live Aboard alike. It waits while someone is using the wall.
- **On Fully Kiosk tablets**: inside [Fully Kiosk Browser](https://www.fully-kiosk.com/), night
  dimming turns the screen's own brightness down instead of laying a dark film over the picture,
  and its brightness comes back at sunrise. With Fully's **Motion Detection** on, someone walking
  up turns a sleeping screen back on. Needs **Enable JavaScript Interface** in Fully's Advanced
  Web Settings.

**Dim at night**, **Calmer 3D at night**, **Protect against burn-in**, **Show each floor** and **On Fully
Kiosk tablets** need PadSpan Pro.

## Making the map fill the screen

- **⛶** (bottom right of the map) makes it full screen.
- Zoom in past the whole house and the bars step aside so you see only the map. **☰** or
  **Escape** brings them back.
- Double-tap a room to zoom to it.

## Live Aboard on a wall

With [Live Aboard](LIVE_ABOARD_GUIDE.md) on:

- Get the view you want and pick **Views ▾ → Set as home**.
- In **Settings → Atlas → 🏠 Live Aboard**, set **Back to home view** (30 s, 1 min, 5 min, or off).
  The screen flies back home after that long untouched, which also undoes any zooming. It waits
  while someone is editing, has a card open, or made it full screen by hand. Turn it off if the
  screen should stay where you left it.
- When nothing is moving, Live Aboard draws nothing, so an idle screen costs almost nothing.
- On **Auto** or **High** quality, a wall draws High at every pixel the screen has. If its graphics
  chip can't turn the house smoothly at that size, the picture is softer only while the camera
  moves, and sharp again as soon as it stops. A chip too slow for that (a 4K screen on a small PC)
  draws about 1440p's worth instead. If that is still too slow, Auto goes to Low and High goes to the
  flat Atlas. **Low** chosen in Settings stays Low on every screen.
- The whole house is framed to fill the screen, leaving room only for the chips along the top. The
  bars fade when nobody is there, so they can sit over its edge while you use them. Framed that
  closely, turning or tilting the house by hand can run part of it past the edge; **Fit** or going
  home brings it back.

## Portrait walls

A screen hung tall works as well as a wide one, and the text and controls are sized the same either way up. A 4K screen is 2× a 1080p one in portrait as in landscape.

- If the TV or stick shows portrait by itself (the picture turns when the screen does), nothing needs setting.
- Most TVs and streaming sticks can't turn their picture. For one of those, hang it on its side and give its link a turn: **Settings → Atlas → Wall screens → Screen orientation → Portrait: turn the picture clockwise** (or anticlockwise). This adds `&wall_rotate=90` (or `270`) to that screen's link, and PadSpan lays itself out tall and turns onto the screen. If the map comes out upside down, use the other one.
- The turn belongs to that one screen's link, so the house's other walls are unchanged.

## Several screens at once: Optimize for scale

Every screen showing the Overview, or the Atlas's 3D view with people, asks Home Assistant for the whole live picture every 5 seconds. In a busy house that is every passing Bluetooth device: about 2 MB a screen, so four screens move about 14 Mbit/s between Home Assistant and the screens, all day. The flat Atlas wall (`?kiosk=1`) doesn't ask for it at all.

**Settings → Tracking → Performance → Optimize for scale** (off by default) cuts that down:

- **A slim update:** the Overview and the 3D people ask only for what they draw (people, tags, labelled and followed devices, anything placed in a room) plus the counts. In a real house that was about 50 KB instead of 2.2 MB.
- **One build for every screen:** screens polling within 4.5 seconds of each other share one build, so Home Assistant does about the same work for four screens as for one.
- **Nothing while a screen is off:** a page that is hidden (display off, tab in the background) asks for nothing until it is shown again.

Every other view (Monitor, Devices, Bluetooth and the rest) still gets everything. With it on, the list behind the Overview's objects count shows only what the slim update carries.

## Tips

- On an old or slow tablet, turn **Low-memory mode** on in Settings → Tracking → Performance if Home Assistant
  itself runs on a small machine, and leave Live Aboard on **Low** quality if the screen struggles.
  See [Minimum Requirements](MINIMUM_REQUIREMENTS.md).
- The **Test emergency lighting** button sits top right on the Atlas. If the screen is somewhere
  anyone can tap it, hide it in Settings (see the [Atlas Guide](ATLAS_GUIDE.md#emergency-lighting-test)).
