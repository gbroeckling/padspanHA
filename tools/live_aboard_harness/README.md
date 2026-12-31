# Live Aboard / Atlas test harness

A local page that renders the real Atlas card and Live Aboard (the 3D house) from a fixture house,
with no Home Assistant needed, plus Playwright scripts that drive it in a real-time browser. Used to
check visual and interactive changes before a release. Not part of the integration (nothing here is
in the release zip).

## Run all the checks

```
python tools/live_aboard_harness/run_all.py
```

It serves the repo on 127.0.0.1:8765, runs every `pw_*.py` in a fresh headless browser and judges
each log (`check_log.py`: the scripts print their state rather than assert). A check whose 3D view
never started gets up to 3 tries. `tools/test_all.py` runs this with the test suite and the live check.

`browser.py` picks the browser: Edge with SwiftShader on Windows, Chrome on the machine's GPU on
macOS and Linux (SwiftShader breaks the editor there, and headless frame pacing needs the steady-frame
flags). `PADSPAN_HARNESS_BROWSER` overrides it; `PADSPAN_HARNESS_CDP=http://127.0.0.1:<port>` drives a
browser already running on another machine (a wall screen's own GPU) through an SSH tunnel, with the
harness forwarded back to it (`ssh -L <port>:127.0.0.1:9333 -R 8765:127.0.0.1:8765 <host>`).

## Serve it

From the repo root:

```
python tools/live_aboard_harness/serve.py
```

(`python -m http.server 8765 --bind 127.0.0.1` works too; serve.py answers /favicon.ico with 204 so
the only 404s in a check's console are real.) Then open `http://127.0.0.1:8765/tools/live_aboard_harness/index.html`.

## Page options (query string)

| Param | Effect |
|---|---|
| `one=1` | One floor (else Basement, Main, Upper) |
| `la=0` | The flat Atlas instead of Live Aboard |
| `display=0` | The Mapping layout instead of the sidebar's display mode |
| `edit=1` | Hand Live Aboard an `edit` (Edit and its tools show) |
| `plans=1` | With `edit=1`: the Plans tool on, over a fake server and a fictional session (`plans_fixture.js`; pictures drawn on a canvas, never a real plan) |
| `tool=heights\|door\|window\|doorway\|strip`, `teid=` | With `edit=1`: open Edit at that tool (and pick that light in Strip), as the setup wizard does |
| `sky=rainy` / `sunny` | The weather entity's condition (rain alert, rain) |
| `night=1` | `sun.sun` below the horizon |
| `sunel=N` | `sun.sun` at N degrees (golden hour about 4, dusk about -3) |
| `look=studio\|own\|atlas` | Live Aboard's look (`atlas_3d_look`) |
| `theme=<key>` | Showcase on with that theme (`theme=west_coast_forest`: the forest) |
| `dump=<dir>` | A real house's `model_get.json` and `states.json` from that URL path, instead of the fixture, and its `house3d_get.json` (the 3D file) where the dump has one (dumps stay out of the repo: `out/` is ignored) |
| `people=1`, `walkers=1` | Show people on, and four fictional people with figures who walk from spot to spot, a step every read (three lifelike, each dressed differently, one simple). A hold on one opens their figure's card; its Save is recorded in `window.__saved`. With `dump=`, they walk between the rooms of that house's floor with the most rooms (`wfloor=<floor id>` picks another) |
| `day=1` | With `people=1`: Count different people over the day on, and the live snapshot carries the building's count and the sample house's day (`sample_house.js` `sampleDayOf`): the people chip reads "N in building", and its count opens the card of people in building over the last 24 hours |
| `cls=temp` | Pick a device-type chip (heat map with `temp`) |
| `smoke=0`, `wopen=0` | The smoke alarm quiet; the living-room window shut |
| `fans=0` | Every fan off from the start (its blades stand where they were drawn) |
| `gym=1` | A hall 7.5 m to the roof with a mezzanine at 3.2 m (gallery, walkway, toilets); its open edges over the hall get railings |
| `rails=glass\|none` | With `gym=1`: the two edges over the hall with that railing chosen on the barrier (`rail`); without it, railed by the rule as an edge from before |
| `stairs=<rail>:<style>[:<shape>:<stair style>]` | A staircase in the Living Room with that rail (`auto\|none\|both\|inner\|outer`; `balustrade\|topless\|single_bar`), e.g. `stairs=both:topless:l:open` |
| `finish=1` | Floors and walls chosen in Furnish: the Kitchen tiled with green walls, the Living Room wood with blue walls and one red wall, the Hall light wood, the main floor's outside walls beige (shown with `look=own` or `studio`) |
| `loft=1` | Open (Loft) edges that stay gaps: upstairs over the Laundry (an ordinary storey below, so no railing), between two upstairs rooms and on the main floor's street side |
| `w=380` | Card width in px (a phone; desktop browsers won't go narrower than ~500 px) |
| `click=A,B` | Press buttons by their text after load |
| `wheel=N&wx=&wy=` | Zoom N wheel steps at a point (0..1 of the canvas) |
| `tapeid=`, `hovereid=` | Tap or hover a device by entity id |
| `draw=fid,x0,y0,x1,y1` | Drag a line along a wall (plan metres) after picking a tool |
| `probe=<js>` / `pd=ms` | Run `js` (gets `slot`) and print its JSON into `<pre id="out">` |

For scripts, the page also has `window.__poll(changes)` (the sidebar's 5 s poll: states changed, lights gathered
again, a fresh card), `window.__states` and `window.__model` (the fixture as it is now; add to the map, then
poll) and `window.__people` (the live snapshot's tracked things while `people=1`).

The house's fixture (rooms, lights, sensors, states) is `tools/demo/fixture.js`, shared with the public demo
(`tools/demo/`), so both show the same fictional house.

`wizard.html?step=<id>` shows the Live Aboard setup wizard (views/aboard_wizard.js) on its own, with
a small fixture house, opened on that step (on, floors, rooms, devices, heights, openings, strips,
furniture, extras, screen).

## Screenshots

Static views (no interaction after load) work with headless Edge's own screenshot:

```
msedge --headless=new --use-angle=swiftshader --enable-unsafe-swiftshader --hide-scrollbars \
  --window-size=1300,950 --virtual-time-budget=12000 --screenshot=out.png "<url>"
```

**Anything interactive needs real time.** With `--virtual-time-budget`, `requestAnimationFrame`
stops after a few frames, so the 3D view never redraws after a change (it can even go black). Use
the Playwright scripts for those (`pip install playwright`; they use the installed Edge):

| Script | What it checks |
|---|---|
| `pw_flow.py <draw\|corner\|taps\|resize\|undo\|keys\|strip> <outprefix>` | Edit's line tools, snapping, undo/redo/discard, keyboard, Strip's Round this room |
| `pw_door.py <Door\|Window\|Doorway> <fid,x0,y0,x1,y1> <out.png>` | Draw one opening, then Iso |
| `pw_sheet.py <out.png>` | A door's sheet: hinge, swing, shown, type (sliding), arcs, Save |
| `pw_help.py` | Views ▾ → How it works and its guide link |
| `pw_load.py` | Load the page, list visible buttons and any errors |
| `pw_plans.py <out_dir> [desktop\|phone]` | The Plans tool's vetting map by real clicks: pins, verdicts, keys, undo, floors, recap, the plan; screenshots in `out_dir` |
| `pw_raised.py [outprefix]` | What stands on a line against the words: overlaps before and after at several orbits, rest afterwards |
| `pw_dimmed.py` | With a device-type chip picked (`cls=motion`), a tap on a dimmed light says why nothing happened and "Show all" asks the host for every class; with every class, no note |
| `pw_buttons.py` | The ⋯ list's "Lights as buttons": no button until it is ticked, then one on every light of the floors showing (an optional path saves the picture) |
| `pw_finish.py [outprefix]` | Floors and walls (`finish=1`) in Classic and Studio, on High and Low: drawn, two-coloured walls, no shader error; a Showcase theme draws none |
| `pw_tool.py [light]` | The setup wizard's way in (`?edit=1&tool=<t>&teid=<light>`): Edit opens at Heights, Door, Window, Strip (with the light picked) |
| `pw_walk.py [outprefix]` | Walk (`stairs=` in the Living Room): real keys walk, no frame standing still, up the stairs to the Bedroom, a drag looks, a touch shows the stick and it walks, Stop walking puts the orbit view back |

Run them with `python -X utf8 <script> ...` (the page uses characters a Windows console can't
print otherwise).

## Graphics checks (graphics review, stage 0)

`tests/test_gfx_*.py` drive the page (and the public demo, `tools/demo`) in a real browser through
`gfx_harness.py`: Chrome on the machine's own GPU, since the shadows and the reference pictures need High,
which SwiftShader can't draw. They skip where Playwright, a browser or such a GPU is missing (the suite's CI).

| File | What it holds |
|---|---|
| `gfx_harness.py` | The browser, the pages, the view's renderer and scene, frame grabs, shadow pairs, the speed measures |
| `gfx_shots.py [view ...]` | Makes this machine's reference pictures (`tests/golden/gfx/<renderer>/`), from the commit before a graphics change |

The reference pictures' folder is named by the WebGL renderer alone; `meta.json` there keeps the browser's and the
GPU driver's versions. A Chrome or driver update that moves pixels makes `test_gfx_reference_shots.py` fail (it
names what changed): make the pictures again with `gfx_shots.py` from a commit before any graphics change.
