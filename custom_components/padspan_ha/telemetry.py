# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Opt-in usage statistics — "help the developer improve PadSpan".

OFF by default. Nothing here runs until a person turns it on in Settings →
Presence → Help improve PadSpan, where a Preview button shows the exact JSON
that will go. What goes out is COUNTS and VERSIONS, never things:

    which version, which edition and tier, which Home Assistant
    the country and language set in Home Assistant (Settings → System →
        General): a two-letter code and a language tag such as "en-GB",
        left out when blank — never looked up from the address
    where the person heard about PadSpan, only if they chose to say: one
        word from HEARD_WORDS, their own answer to an optional question
        asked once after the opt-in (env.heard_from)
    what the person wants PadSpan for, only if they answered: the keys
        of onboarding.PURPOSE_KEYS they ticked (env.purpose); and, only from
        an install that was asked, how the question went: due, done or
        skipped (env.purpose_ask)
    only from a home asked the one question about Enhanced security (on
        with no choice of it on record), how its administrator answered
        it: due, kept or off (env.security_ask)
    how many leak, smoke, gas and CO alarms are placed on the map, only
        from a house with one (env.emergency_count)
    which store keeps this copy up to date (the Marketplace, HACS, or
        neither: env.store), and how many automations and scripts use a
        PadSpan entity or device (env.used_in: two counts, never which)
    when PadSpan is deleted with the report on, one last report saying so
        (async_send_removed: the id, the day, the version and that flag)
    with a licence key on more than two homes, the licence's group code:
        16 hex characters made from the key (never the key), the same in
        every home of that licence, so its homes are seen together
        (licence_homes.py: a key on more than two homes needs every home's
        report on)
    how many scanners / floors / rooms / placed lights / walls / maps / IRKs
    which feature switches are on, and which theme the panel wears
        (Day, Light, or a named palette; Night is the absence of all three),
        and how the Overview is set up (its kind, layout and display
        switches, as words); with quiet mode on, the share it hides, bucketed
    how many times each tab was opened and each feature used since the
        last report (an allow-listed vocabulary — see EVENTS)
    a few health flags: crypto present, BLE callback alive, coverage floor
        active, how many rotating addresses actually resolved
    whether the building is described at all: floors carrying a real
        storey height, scanners carrying a mounting height, calibration
        points that never got a floor, whether any map is measured
    uncaught panel errors by the PadSpan module that threw, and the tab
        that was open — the half of PadSpan the Python log cannot see
        (see UI_ERRORS)
    Apple Find My: how many Find My addresses are on the air now by type
        (and how many of those are away from their owner), how many tags
        PadSpan follows, and how its hand-overs went — followed, missed by
        reason, wrong links undone by themselves or by a person, tags back
        on their day key (env.findmy, and the findmy_* EVENTS)
    phones, watches and tablets (health.phones, phone_report.py): how many
        of each kind (an iPhone, an iPad, an Apple Watch, another Apple
        device or Android: by the Companion app's model, else what the
        device's broadcast says outright, else its name; Apple's broadcasts
        say only "an Apple device") the Companion app knows and PadSpan
        hears; Apple devices on the air now and how many are the house's
        own; how each one is followed (its key and where the key came from,
        the Companion app's beacon, an address, Find My, another
        integration, or not over Bluetooth at all); and for each way, how
        often it had a fresh reading and a room, and how many times it went
        unheard for over 10 minutes, apart for the time the phone was home
        (by its own Companion app's location tracker, never a Bluetooth
        one) and all day for everything else; how many were set up and
        never heard, and how many went silent for good;
        for a phone followed by a rotating address, how long an address
        lasted and how many changes were carried or lost. Kinds, ways,
        shares and counts; never a name, an address or a key
    up to 10 saved Showcase presets' VALUES (theme, Automorph settings, a
        few display toggles) — never the preset's own name — so popular
        combinations across installs can surface in every install's own
        "Popular presets" pulldown (see popular_presets.py)
    how hard the machine works and what class of machine it is: load per
        CPU, Home Assistant's own CPU and memory, memory available, swap,
        event-loop lag, how long PadSpan's own snapshot builds and polls
        take, and how often any of them hit a limit (health.perf); CPU
        count, RAM size, architecture, installation type and board family
        from fixed lists (env.hw) — see perf_sampler.py and PERF_METRICS
    what PadSpan itself holds and costs: objects, object history and the
        Bluetooth cache (counts, estimated MB), new addresses per hour, the
        live snapshot's size, Home Assistant's load while the Atlas or the 3D
        house is on a screen (health.perf); Home Assistant starts, unclean
        ends and the worst minutes since the last report, kept on disk so a
        run that ran out of memory still reports (health.runs); and the
        panels' frame rate and heap by view, and their device class, in
        buckets; the frame rate and the main thread's busy share by the
        page on screen, the browser's engine and the graphics chip's maker
        family (CLIENT_EVENTS); whether the live maps followed the poll, and
        the Atlas's and the 3D house's own timings and recoveries
        (GFX_FIX_EVENTS)
    wall screens: whether a screen is opened with ?kiosk=1, fills the
        screen untouched or in use, or is an ordinary window; whether a
        wall screen's reload after an update landed on the new build; and
        whether a ?view= link stayed on its view (SCREEN_EVENTS)
    how much of the day the house's busiest single screen showed PadSpan:
        its minutes, all hours and 07:00-23:00 in Home Assistant's time
        zone, beside the window's length in minutes for both (env.top_screen).
        Each screen's minutes are added up by the browser's random screen
        id, which stays in Home Assistant and is forgotten with the window
    power teams (smart bulbs fed by a wall dimmer or switch, run as one
        light): how many, whether they have a wall control and of which
        kind and integration, how they turn off, whether they follow the day
        or wake someone, their bulbs by brand and integration; and, team or
        not, how many colour bulbs of each brand and integration the house
        has — words from fixed lists, never a name or an entity id
        (env.power_teams); and the team card's buttons used (TEAM_CARD_EVENTS);
        and how often a team let someone else's off stand that it would
        once have undone (TEAM_SWITCH_EVENTS)
    robot vacuum room location runs: started, how each ended (the tag
        come off the robot among them), undone, the points a run added in
        buckets, stops at a spot another run's visit shares, stops that
        carried the robot's heading, stops left out because the tag may not
        have ridden the robot there (and of those, the ones too few receivers
        heard to check), drives back to confirm the last stops, and
        receivers that sat out a stop for too few samples, and the owner's
        Yes, No or no answer for stops held for it (ROBOT_RUN_EVENTS); never
        the robot's
        address, a room, a name, a place or a heading
    the robot calibration slider: each time its level is set, off, light,
        medium or heavy (ROBOT_LEVEL_EVENTS); never a room, a point or a weight
    the robot card's New cleans start as: each time it is set, vacuum, mop,
        both or last (ROBOT_START_MODE_EVENTS); never a room or a name
    the robot sent home on an error in a clean: an error seen, the command
        sent once or twice, whether it got home, stopped again or never moved,
        and the switch for cleans started outside PadSpan (ROBOT_HOME_EVENTS);
        never the error's words, a room or a name
    the Cleanup card: each change the owner made, a point kept, counted
        less, moved or deleted, a receiver placed right, moved or its older
        readings set aside, and each Undo (ROBOT_CLEANUP_EVENTS); never a
        point, a place, a receiver or a weight
    the radio model: which kind the house's own test chose when calibration
        or a receiver changed, once a day each (RADIO_MODEL_EVENTS); never a
        score, a place or a receiver
    the floor by more than the loudest receivers, only while it is on: what
        the house's own test said of it, once a day each
        (FLOOR_CHOICE_EVENTS); never a score or a floor
    the drawn house's shape in positioning (floors charged only where they
        are, rooms' raises and devices' heights, the stairs as the way
        between floors), each only while it is on: what the house's own test
        said of it, whether its rooms right went down, stayed or went up,
        the floor value it learnt in bands, once a day each; and the stairs
        gate's floor changes held, let through at the stairs or after
        holding (HOUSE_SHAPE_EVENTS); never a score, a floor, a room or a
        device
    rooms and walls for the radio: a day the innermost room or the outdoor
        rooms were on, one the innermost room named a room the first drawn
        would not have, an outdoor room's receiver named the area outside, the
        walls' learnt correction was used (ROOM_RULES_EVENTS); what the
        house's own test said of that correction and each class's in bands
        (WALL_FIX_EVENTS); the walls by class, the rooms drawn inside another
        and the rooms outdoors by kind (env.wall_classes, env.nested_rooms,
        env.outdoor_rooms); never a room, a wall, a place or a number of dB
    doors and windows linked to a sensor: a day one not of metal opened, one
        whose sensor reads backwards was read the right way round, one linked
        to a cover opened, windows apart from doors (LINKED_DOOR_EVENTS); the
        linked walls by class and how many are marked as reading backwards
        (env.linked_walls, env.inverted_walls); never a door, a sensor or a room
    still things stay where they are, only while it is on: how often a move
        was held because the signal had not changed, a device at rest was put
        on another floor, and one was kept where it was after a short gap
        (STAY_PUT_EVENTS); never a device, a room or a floor
    a radar's distance, only with a radar linked: how many are linked
        (env.radars_linked); while a screen is open, a radar that started
        placing the one person in its room, and one passed over for two or
        more people in its room (RADAR_DISTANCE_EVENTS); never a radar, a
        room, a distance or a person
    alerts on Auto-detect not saved with their places yet, only while so:
        why, one word of alert_recipients.WAIT_WORDS (env.alerts_waiting);
        never an integration, an entity or an address
    how the update saved the alerts on Auto-detect, from a house with a
        Follow alert or not saved yet: how many alerts, saved by the update
        with a place or with none (and of them, with an address nothing could
        mail), given places by the owner or none, still waiting, from before
        the update not saved yet, and whether the house is saved
        (env.alert_counts); which way each alert was sent: by the old rule,
        to its places, or to nobody (ALERT_SENT_EVENTS); how many of the
        house's notices went to the places saved in Settings because the
        alerts failed to load, and whether the update's save of the alerts
        was run by an administrator's Save now, and how many alerts' shares
        of the alarms were removed (ALERT_PLACES_EVENTS); never an alert, a
        target or an address
    old phone tags: how many PadSpan's update took out of Home Assistant's
        tag list, at the start that did it (PHONE_TAGS_EVENTS), and, only
        while some do, how many automations and scripts name an old tag id
        now (env.phone_tag_waiting, in bands: PHONE_TAG_BANDS); never a tag,
        an id, a key or an automation
    parked things outside, only while it is on: how many things the owner
        chose as parked things (env.parked_things), and how often one was
        moved to the house's Outside area, or to no room in a house with none
        (PARKED_OUTSIDE_EVENTS); never a device, a name or a room
    held readings count in all of positioning, only while it is on: how
        often a held reading decided a device's floor or room, and how the
        hold of the receiver it was loudest at ended: heard there again, the
        device heard elsewhere, or its time ran out (HELD_READINGS_EVENTS);
        never a device, a receiver or a room
    the week's location changes: moves learned, flickers and days learning
        was held back; receivers the check named by two tests or one strong
        one, and those only one test doubted; the location line, the
        switched-off reminder and the automatic points' card shown and their
        buttons pressed; how much of the calibration was taken with other
        receivers; a move a shut door turned far, and a day a door with a
        sensor had another way beside it; with the signal map, the house's own devices
        placed and those of them shown "Floor unsure" because the rooms right above or below
        theirs were never measured and that floor's receivers hear them as well, a poll each,
        and how often that came or went (LOCATION_EVENTS); how many of the house's own devices its
        points placed, its receivers placed, its signal map placed, and whose
        floor the first two disagree on (health.placed_by); never a room, a receiver, a point or a device
    robots read through Home Assistant: that a robot's map camera held its
        robot, dock, rooms or calibration as its integration's own objects,
        and that a map camera gave the robot's spot, once a day each
        (ROBOT_DRIVER_EVENTS); counts only, never an entity, a name, a room,
        a position, a heading or an address
    room location runs with a robot through Home Assistant: the owner's one
        OK for a kind PadSpan had not driven, starts refused (the robot busy,
        not charging on its dock, under 40 %), each go-to's answer, the status
        at each spot, how many new position samples a go-to saw, stops kept
        on the sample they arrived on or not kept, and, once a day, a robot
        that stopped answering while it should be moving
        (ROBOT_DRIVER_EVENTS); counts only, never an entity, a name, a room,
        a position, a heading or an address
    the robot's card for a robot through Home Assistant: once a day the kind
        read (any vacuum, or one running Valetudo over MQTT), a robot picked,
        such a Valetudo robot given its own address, Start, Pause and Dock
        sent and those Home Assistant refused, once a day a robot Home
        Assistant says is unavailable, and what a run planned on and how its
        map was checked (ROBOT_DRIVER_EVENTS); counts only, never an entity,
        a name, a room, a position, a heading or an address
    a robot of the Dreame family through Home Assistant: once a day that
        the card reads one, one not located yet, one on another saved map
        than the one imported, a status word PadSpan does not know (never
        the word), and a map saved or not saved; each go-to Home Assistant
        refused or did not answer in time; how a start or a clean checked
        the robot's map frame (its rooms, the floor it reached: the same, or
        moved, or taken as the link's); a held job stopped before a new
        one; a zone clean or a rooms clean sent; a mapping run started from
        PadSpan; a room named from PadSpan's rooms (ROBOT_DRIVER_EVENTS);
        counts only, never an entity, a name, a room, a zone, a position, a
        heading or an address
    a robot's map lined up with a floor that already has rooms: a fit
        shown, none found, or one found on another floor instead; the robot
        linked onto such a floor or linked again, placed by hand or moved
        from the fit shown, and a run refused because
        the robot's map was no longer where its link put it; the robot
        card's line-up linking it with no press, showing a fit for a press,
        that fit linked, a floor made from the robot's map, and an automatic
        line-up undone
        (ROBOT_LINK_EVENTS); counts only, never a floor, a room, a name, a
        place or a network name or address
    the robot vacuum's Beacon improvement program (off by default): once a
        day while on; each clean by who started it; readings made, carried on
        from, cut short by a person, skipped or bypassed; a pause or resume
        that did not take, a robot resumed or asked about after a restart; the
        first-run check and the program turning itself off; why a clean made
        no pause; a clean stopped by an error that had points; the tag come off; dock
        readings and natural stills; the floor reached seeded from the
        robot's saved map; each clean's added time in buckets
        (ROBOT_DWELL_EVENTS); counts only, never a room, a place, a heading,
        an entity, a network name or address
    its tightening (off by default): a day the robot's room corrections were
        live, and a day one moved a guess; a batch of corrections made, rolled
        back or undone; the corrections' effect on readings they never saw, in
        four buckets; the room's floor decided on its own: a day it was on, a
        change of the room's floor, and the room's floor and the solve's floor
        coming apart (ROBOT_TIGHTEN_EVENTS); counts only, never a room, a
        floor, a place, a distance, an entity or an address
    what the robot found, on the robot vacuum's card (while its Beacon
        improvement program is on): each group of findings shown
        (once a day), Ignored, a receiver's place applied or undone, a door
        question answered and how, its wall change applied or undone
        (ROBOT_FOUND_EVENTS); counts only, never a room, a place, a receiver,
        a calibration point or an address
    the alarm on the Atlas's emergency button: its controls shown, an arm,
        a disarm, one Home Assistant refused (ALARM_BUTTON_EVENTS); never a
        code, a mode or which alarm
    the preset bars on the Atlas and in Mapping: a Whole house Set that
        found no light or fan to remember, and a press the server or Home
        Assistant refused, by which button (PRESET_BAR_EVENTS); never a
        preset's name or a device
    the Overview's faults fixed (2026-12-24): the phone's alarm pill opened,
        the Flat map zoomed by wheel, pinch, keys or a button, a Flat-map
        device placed by its real position or by its room
        (OVERVIEW_UI_EVENTS); counts only, never a device, a room or a place
    the Atlas's own controls (2026-12-25): each press by what it changes
        (a floor, Flat or 3D, zoom, a Layers set, one kind, a line, a
        scene, Announce, Go to, Walls, the camera, a card by its kind, a
        drawer or menu, Back to house defaults), the same word in every
        layout, with the layout the page drew (ATLAS_CTL_EVENTS); words
        from fixed lists only, never a room, a device, a person, a scene's
        or a preset's name
    leak alarms (issue #112): a moisture sensor going on that was not taken
        for a leak, by why (rain sensor, rain by its integration),
        "Not a leak sensor" and "Count it as a leak sensor" chosen and
        undone, an alarm kept past its 2 days while still wet
        (leak_skipped_*, leak_not_sensor_*, leak_count_anyway_*,
        alarm_still_wet_kept); never a sensor or a room
    the robot's card on the Atlas: Full house or a group of rooms started
        (and of those, the groups sent as zones), a group refused because
        the robot's map had moved, a room location run ended with Dock, a
        press refused, and a start's confirm answered Cancel
        (ROBOT_ATLAS_EVENTS); counts only, never a preset, a room, an
        entity or an address
    Yesterday at home's morning message: sent, sent with nothing to
        report, or failed, and which of its lines had something
        (YESTERDAY_HOME_EVENTS); never a name, a room or a time
    Lights follow people (off by default): a day it ran, a room's lights
        turned on as someone came in (and how often a motion sensor let it
        happen at once), turned off once the room was empty, a light turned
        off by hand and so left off, an entry that left the lights alone
        (held, quiet hours, daylight), a switch that failed
        (LIGHTS_FOLLOW_EVENTS); never a room, a name or a light
    Tell a person (off by default): a message asked for, said on a
        speaker, sent to a phone, held for someone out, expired,
        cancelled or refused, a call that failed, and one that went to
        the phone because the room's player would stop the music or it
        was quiet hours (TELL_EVENTS); never a name, a room or a word of
        a message
    room controls on the Atlas: on, the matching card opened and saved, a
        volume up or down, mute, off, a setpoint, the shades, a Room off
        (ROOM_CONTROLS_EVENTS); never a room, a player or a level
    Energy (the add-on, only while it is on): that it is on, how many rooms
        and devices are metered, how many health issues it finds, whether
        there is a whole-house figure and whether the spike timeline is on
        (env.energy); the Energy view, a room card's Energy part, the
        always-on list saved and the spikes opened (ENERGY_EVENTS); never
        watts, kWh or money, which tell a household's routines
    Ripple (the ripple_presence integration's Zigbee motion, ripple.py):
        how many of its rooms, devices and lines Home Assistant has, and
        how many rooms are in an area (used as motion) or in none
        (env.ripple), only from a house with Ripple, read or not; while
        PadSpan reads it, how many pairs of switches its links make and how
        many of them the Atlas can draw, only near (a switch not placed),
        not at all (a switch on no map), not on one floor or not apart
        (links_*); never a room, a name or a Zigbee address
    Share a replay: its dialog opened, a clip saved by format and shape,
        the names and room choices and the mark switched off, a clip that
        failed (SHARE_REPLAY_EVENTS); never a name, a room or the clip
    add-ons (top-level `addons`, addon_report.py): the licence as one word,
        an add-on key's add-ons with their time left in bands, whether a
        trial runs over one, the last report's licence word when it changed,
        the features that moved from free into an add-on which the house had
        in use, which add-ons' features were used, and what the house has
        that an add-on is for (counts and words: alarm panels, openers,
        emergency lights, audio players and speakers by system, Control4's OS
        and state,
        UniFi, sensors, history days, WLED, power teams, vacuums, plan
        sources); and the funnel in `usage` (ADDON_EVENTS): offers seen by
        place, the site opened, keys entered and how they went, add-ons
        gained and when against the sale, the sale card
    feature tips (views/tips.js): each tip shown, its Show me, Not now
        and dismiss, "No more tips", and its feature used within 7 days
        of it showing (FEATURE_TIP_EVENTS); tip ids only, never a room
    a room scan correcting its plan: the check shown, its questions and
        refusals by code, the line-up by hand, each correction by how it
        was made, how far off the plan was, the scan's match and the tie
        points' worst miss in bands, and each Undo (SCAN_CORRECT_EVENTS);
        a scan's furniture guessed as boxes, by kind, and each box placed
        in the 3D house, later changed or removed (SCAN_GUESS_EVENTS);
        a scan's room read from its walls closed across open passages
        (and how many), or left open and why, and scans said or found to
        cover several rooms (SCAN_OUTLINE_EVENTS);
        lofts a scan shows: a Full Dataset ZIP read, lofts found in bands,
        Keep and Not a loft by how sure, refusals by code, Undo
        (SCAN_LOFTS_EVENTS); a scan's storeys asked, drawn and matched, its
        curved walls and room labels (SCAN_STOREY_EVENTS); stairs a scan
        shows kept or not (SCAN_STAIRS_EVENTS); a scan's record and a new
        scan's comparison, rooms taken or kept (SCAN_HISTORY_EVENTS); the
        floor-stacking check's say and a floor moved or undone, in bands
        (FLOOR_STACK_EVENTS); never a room, a plan, a size or an id
    the rooms you can walk between (room_graph.py), only from a house with
        some: how many links of each kind, derived and the owner's, edited
        and turned off, in bands, and, only while it is on, the house's own
        test of it with the rooms right before and after in bands
        (env.room_connections); the test's answer once a day each, moves it
        held back, and the owner's changes (ROOM_CONNECTIONS_EVENTS); never
        a room, a place, a link or a device

    And, made complete for the stable after 0.38.360 (2026-12-25), every
    other closed list the report counts from, each named here:
    which channel the build is, stable or beta (env.channel, CHANNEL_WORDS:
        build_info.CHANNEL, stamped by the release)
    the held-out test of the house's own spots (env.heldout): each method's
        rooms right and median error in bands, how many spots it could not
        place, rooms it could not test and spots against their drawing (count
        bands), which method did better; never a spot, a room or a distance
    the tabs and sub-tabs opened (TAB_EVENTS) and what the Overview drew
        (OVERVIEW_EVENTS); once, how long a new install took to its first
        device in a room and its first calibration point, in bands
        (ONBOARDING_EVENTS); a Bluetooth proxy hearing far fewer adverts than
        usual, in bands (PROXY_DROP_EVENTS)
    the free-Pro cards, the invites and the tester card (PRO_OFFER_EVENTS,
        OFFER_EVENTS); the trial's end card (TRIAL_END_CARD_EVENTS); the
        licence's own field signals: a refusal by the server's status word,
        the report's hold let go (LICENCE_EVENTS)
    the Atlas's outdoor weather: what it showed, what decided it, what it
        set aside, its failures by kind (WEATHER_EVENTS)
    Live Aboard, the 3D house: opened or not and why, its graphics, its ⋯
        list's lines ticked and unticked, its looks, rooms, walk-through,
        floors and walls chosen in Furnish, the robovac's furniture
        (HOUSE3D_EVENTS, HOUSE3D_SHOW_EVENTS, HOUSE3D_FINISH_EVENTS,
        HOUSE3D_ROBOT_EVENTS); "Where your house is" (HOUSE3D_COMPASS_EVENTS);
        each bottom-bar button and "How it works" (HOUSE3D_BAR_EVENTS); the
        names of what is tracked laid out or crowded (HOUSE3D_NAME_EVENTS);
        a wall back at rest with its bars (house3d_rest, in HOUSE3D_EVENTS);
        stairs drawn, where their flights land, their shapes and styles
        (STAIR_USE_EVENTS)
    a steady temperature shown because its sensor still reports
        (READING_EVENTS)
    AI reads: a furniture photo's step and kind, stairs read off a plan, Add
        data via plans, Build from plans, Let Claude draw your rooms and its
        scale steps, the AI credit tracker, each by how it ended and in time
        bands (PHOTO_EVENTS, STAIR_EVENTS, PLAN_AI_EVENTS, PLAN_BUILD_EVENTS,
        AI_WIZARD_EVENTS, AI_USAGE_EVENTS, WIZARD_DRAW_EVENTS); never a
        picture, a word read or an answer
    Mapping's steps: a plan uploaded and how, its scale set right after,
        ways to get a plan, a rough house from Home Assistant's rooms, a
        moved plan's carry-along (and receivers held back), Suggest a fit,
        the Plans tool's walls, the Open edges tool (PLAN_UPLOAD_EVENTS,
        SCALE_NUDGE_EVENTS, ROUGH_PLAN_EVENTS, STARTER_HOUSE_EVENTS,
        PLAN_CARRY_EVENTS, FIT_SUGGEST_EVENTS, PLANS_TOOL_EVENTS,
        OPEN_EDGE_EVENTS); the guided Setup's steps (SETUP_EVENTS)
    Calibration's Results opened and which next step was pressed
        (CAL_RESULTS_EVENTS); its Radio verifier's verdicts and what was done
        there (RADIO_VERIFY_EVENTS)
    how long a reading stays shown, only when changed from its 1 hour:
        reading_2h, reading_4h or reading_6h in features.ov_atlas
    the Atlas page's rail drawers, type filter and wheel zoom
        (ATLAS_RAIL_EVENTS); the layout a page drew, the regrouped Atlas's
        homes opened and Layers sets picked (ATLAS_HOMES_EVENTS), and where a
        page's layout came from, the house's setting or the screen's own link
        (ATLAS_LAYOUT_SRC_EVENTS); the house's regrouped setting is "homes"
        in features.ov_atlas
    the robovac's Wi-Fi survey (ROBOT_WIFI_EVENTS)
    a non-administrator answered without signal readings or addresses under
        Enhanced security (nonadmin_trimmed, in EVENTS); what PadSpan holds
        and how long its update loop takes (health.perf objects_held_n,
        snap_loop_ms)
    the Overview's ⟳ 90°: pressed, opened turned, Live Tracker drawn turned
        (OVERVIEW_TURN_EVENTS)
    the key reader (a spare iPhone that reads a visitor's phone key): armed,
        keys offered and refused by why, saved or saved again, a person made,
        the tracker given now, later or not (KEY_READER_EVENTS); its keys
        apart in health.irks_by_source
    the PadSpan iPhone app's side: its page opened, Walk for true positions
        started, refused, saved in point bands, ended unsaved and why, a walk
        removed on the Cleanup card (IPHONE_APP_EVENTS)
    a press refused because calibration's backup could not be made, a map's
        delete refused while calibration loads (CAL_BACKUP_EVENTS)
    what the one rule makes of a robovac clean: the signal map cut where the
        tag came off, dock readings left out, a clean begun under the standing
        alarm (ROBOT_RULE_EVENTS, in ROBOT_DWELL_EVENTS)
    a room scan's Move, Undo or Take refused because the card changed or the
        page is old (SCAN_SHOWN_EVENTS, in SCAN_HISTORY_EVENTS and
        FLOOR_STACK_EVENTS)
    the one-time move of phones' entities off ids made from their keys:
        how many renamed, set aside, devices changed (ID_RENAME_EVENTS)
    a notice about the house (an alarm, the robovac's beacon, Vacation
        Mode): sent, only shown in Home Assistant, shown nowhere, or after the
        start (HOUSE_NOTICE_EVENTS)

The reason, in one sentence: the developer has one house to test on, and
this is how features that only exist elsewhere (an iPhone with an IRK, a
Bermuda install, twelve floors, a lighting-only house) get seen at all.

Never: MAC addresses, IRKs or licence keys, device or room or floor NAMES,
coordinates, entity ids, email addresses, timestamps finer than the day.
`assert_shareable` walks every value before a send and refuses the whole
report if anything identifier-shaped is in it — belt on top of the design's
braces — and tests/test_telemetry.py builds a payload from a house full of
names and MACs and proves none of them are in it.

"Become a tester" (tester.py) is a separate channel — its own consent,
button, address, id and storage — and never part of this report.

The install id is a random UUID minted the first time the switch goes on. It
exists so installs can be counted rather than pings; "New anonymous ID" in
the same card replaces it. It is the only thing that persists across
reports, and it means nothing outside this file.

Endpoint: TELEMETRY_URL. At most one POST per UTC day (the last sent day is
persisted, so restarts do not repeat it), usually about 7 KB, hard cap 32 KB.
Failure is silent and non-fatal; nothing is retried, nothing is queued; the
counters survive a failed send and go with the next one.
"""

from __future__ import annotations

import threading
import json
import logging
import math
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .build_info import BUILD_VERSION
from .const import (
    DATA_CALIBRATION,
    DATA_FABRIC,
    DATA_LOCATION_TRUTH,
    DATA_MAPS,
    DATA_MODEL,
    DATA_SETTINGS,
    DOMAIN,
)
from .onboarding import BUCKET_WORDS as _ONB_BUCKETS, STEPS as _ONB_STEPS
from . import addon_report as _addon_report
from . import tips as _tips
from .licence import ADDONS as _ADDONS, NOT_A_REFUSAL as _NOT_A_REFUSAL, REFUSALS as _REFUSALS
from . import quiet_errors as _quiet_errors
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

TELEMETRY_URL = "https://padspan.traks.ca/api/telemetry.php"
# The developer's view of what the reports add up to (server/stats.php).
# Read-only, other people's installs in aggregate; the server admits only a
# key on its developer list, so the Pro + Dev-mode gate in the panel is a
# courtesy and the server is the lock.
STATS_URL = "https://padspan.traks.ca/api/stats.php"
SCHEMA = 1
_INTERVAL = timedelta(hours=24)
_FIRST_DELAY_S = 600           # after the update check, never during startup
# The first minutes after a start describe the start, not the day. Sent at
# _FIRST_DELAY_S, half of all reports were a few minutes of Home Assistant
# starting, and since an update is a restart, every first report on a new
# version was one. After a start the report waits for _STEADY_S of samples,
# unless the install has gone _STALE_DAYS without one: one that restarts
# more often than that still reports, with the short window its uptime
# bucket ("<1h") marks.
_STEADY_S = 6 * 3600
_STALE_DAYS = 2
_DATA_UNSUBS = "_telemetry_unsubs"
_DATA_COUNTERS = "telemetry_counters"
_DATA_STARTED = "_telemetry_started_mono"
# The same cap as server/telemetry.php's $MAX (a test holds them equal). It was
# 8 KB until Nov 2026, when a house using much of PadSpan outgrew it even with
# every usage counter dropped: first the counters went to make it fit, then
# the whole report was refused, every day.
_MAX_BYTES = 32768

# The vocabulary. An event that is not here is dropped, so the frontend and
# every backend call site can only ever count what this file allows — a
# closed list, because the report's KEYS are also data that leaves the box,
# and an open pattern would let any authenticated user put a word into it.
EVENTS: frozenset[str] = frozenset({
    # Mapping → 3D Stack's stale-receiver list opened (0.38.170 made it read-only
    # and honest): whether anyone looks, once per opening.
    "stale_receivers_listed",
    # Open screens (screens.py, off by default): a reload or an announcement
    # that reached at least one screen, once per call. Never the message.
    "screens_reload_sent", "screens_announce_sent", "screens_announce_test_sent",
    # A sub-zone's presence sensor (subzones.py) put a tag in it that its
    # position alone had not: whether "the sensor says when" ever helps.
    "subzone_sensor_assist",
    # The top bar's status dot (views/status_dot.js) clicked through to
    # Health: whether a dot that says something is wrong gets looked at.
    "status_dot_open",
    # The Receivers page (views/receivers.js): a height or signal adjustment
    # saved from its table, once per save. Never which receiver or the value.
    "receivers_page_edit",
    # "Preview a finished house" (Sample mode, panel.js _setDataMode): opened
    # from Live, and back to Live from it. Sample mode itself counts nothing.
    "preview_open", "preview_back",
    # The backup AI Task (Settings → AI, ws_house3d_photo.ask_ai): a photo or
    # plan read by the backup because the main one was away, and one the
    # backup then failed too. Never which AI Task.
    "ai_backup_used", "ai_backup_failed",
    # 0.38.160: a device's room held through a short gap (once per hold, so
    # whether the setting ever does anything in a real house), and a robot
    # vacuum's map imported / a walker point accepted into calibration.
    "room_hold_used", "vacuum_imported", "vacuum_point_accepted",
    "light_placed", "light_removed", "wall_placed", "wall_removed",
    "room_committed", "room_merged", "irk_added", "irk_add_refused", "irk_validate",
    "calibration_point_added", "capture_started", "forensics_query",
    "showcase_on", "showcase_forest_default", "backup_created", "backup_restored", "factory_reset",
    "bright_import",
    # A floor-plan image asked for with a link that no longer works (expired,
    # or signed before a restart): the panel renews its links every 10
    # minutes and on reconnect, so this should stay near zero (map_image_view.py).
    "map_image_stale",
    # A map's placement committed from the align editor, and one the writer
    # refused because it would have stranded the calibration pins. Both halves
    # matter: a refusal nobody ever hits is a guard nobody needs, and a
    # refusal everybody hits is a guard in the wrong place.
    "map_placement_committed", "map_placement_refused", "point_align_applied",
    # IRK resolution, cumulative over the window: a NEW address resolved to a
    # registered key; a NEW rotating address that matched no key.
    "irk_resolved", "irk_unresolved_rpa",
    # A radio's live scan mode CHANGED. Counted separately by what that radio
    # was asked to do, because the two carry opposite meanings and together
    # they say whether the reported mode means the same thing on every install.
    #
    #   ..._auto    expected and frequent. An AUTO scanner is promoted to
    #               active in short windows, so flips prove the field is
    #               tracking the radio rather than echoing a stored setting.
    #   ..._pinned  expected to be ~0. HA leaves an explicitly ACTIVE or
    #               PASSIVE scanner alone, so a pinned radio that keeps
    #               changing means the mode is NOT under the user's control
    #               there — the one result that would make the map indicator
    #               dishonest, and it cannot be seen from a single install.
    "scan_mode_flip_auto", "scan_mode_flip_pinned",
    # Issues #89/#91 (0.38.106-107), so the betas can be judged from the
    # field: Beacon Tune's save — a beacon that reached the fabric, a map
    # refused because it is not placed in metres, a write that failed; the
    # Lost & Found records the one-time stranger cleanup removed (by record);
    # and a Diag Export built on request.
    "beacon_tune_saved", "beacon_tune_save_refused", "beacon_tune_save_failed",
    "lost_and_found_pruned", "diag_export_built",
    # 0.38.108-110 fixed where Follow alerts go and when arrive/depart fire,
    # the phone wizard's BLE Transmitter command, and MQTT publishing; these
    # say whether that holds in houses the tests cannot see. Per event, counts
    # only: a tagged device's arrive/depart, a Follow alert sent or not, the
    # wizard's command sent / no phone service found / failed, a failed MQTT
    # publish.
    "tagged_arrived", "tagged_departed", "follow_alert_sent", "follow_alert_failed",
    "companion_tx_sent", "companion_tx_no_service", "companion_tx_failed",
    "mqtt_publish_failed",
    # A round of MQTT publishes skipped because Home Assistant's MQTT was not connected (presence_coordinator
    # mqtt_ready): once a round, where every labelled device used to count as a failure.
    "mqtt_publish_skipped",
    # The owner, 2026-11-27: "Add any more opt in pieces for mqtt testing". A round that reached the broker (the
    # denominator for failed and skipped), the first round after MQTT was down, and why one publish failed
    # (presence_coordinator mqtt_fail_kind).
    "mqtt_publish_ok", "mqtt_publish_recovered",
    "mqtt_publish_failed_kind:ha", "mqtt_publish_failed_kind:value", "mqtt_publish_failed_kind:other",
    # 0.38.122's fixes, from the field: the IRK cache cleared because the keys
    # changed (#148: about 0 a day, it was every 5-minute reload); an auto
    # calibration point that dropped its pin's room (#149); a restore that
    # merged Lost & Found, and the records it kept because the one here was
    # newer (#150); Follow's Test sent or failed (#151); old Bermuda objects
    # removed from the object history (#152: once after an upgrade from
    # 0.38.105, then none).
    "irk_cache_cleared", "autocal_pin_room_dropped",
    # Automatic points that went with their pin (2026-12-12): a beacon unpinned and its own points removed with it
    # (ws_fabric_beacon_remove), and the leftovers of beacons unpinned before, removed by the owner's press on
    # Calibration's Model tab (ws_calibration_unpinned_auto_remove). The press only, never a beacon or a number.
    "unpin_auto_removed", "unpinned_auto_removed",
    "lost_and_found_restore_merged", "lost_and_found_restore_kept_current",
    "follow_test_sent", "follow_test_failed", "bermuda_history_purged",
    # A guessing merge (same name, same maker data) that gathered more
    # addresses than one device keeps, the freshest kept (#91: one ESPresense
    # name on thousands of passers-by's private addresses). One per build
    # while such a group is on the air; none in a house without one.
    "merge_addresses_capped",
    # A build that kept non-resolvable private addresses out of the guessing
    # merges (#91): one per build while any is on the air.
    "merge_nrpa_kept_apart",
    # Throwaway addresses in the object history (#91; since 0.38.307 the half
    # ESPresense heard with the 0x02 bit clear were kept): the rows an earlier
    # version saved, purged once a run (by row; none once purged), and the
    # rows evicted per build (by row; near none: only ones saved while the
    # stores loaded); and the addresses PadSpan let go of from ESPresense's
    # cache after 15 minutes, by address (it kept them 4 hours, each made an
    # object every build).
    "nrpa_history_purged", "nrpa_history_dropped", "nrpa_espresense_pruned",
    # A slow cycle (#91): a refresh skipped because the last was still
    # running, and once a run the per-object loop moved off the event loop
    # after taking over half a second on it.
    "poll_skipped_busy", "poll_loop_moved_off",
    # Beacons that send one iBeacon id (shared_beacons.py): an id found to be
    # shared, once for each, and its beacons told apart for good; and a build
    # in which a device's old and new address were both in the last minute's
    # adverts and it stayed one object (it was split at every change before).
    # One per build: about twelve for each change of a phone's address.
    "shared_beacon_told_apart", "beacon_address_change_kept_one",
    # The three guided wizards (v0.38.21): which step was REACHED, once per
    # distinct visit to that step (the wizard dedupes against its own last-
    # counted step, the same way a tab-open event never double-counts a
    # re-render). This is a funnel: comparing step counts against each other
    # shows where people stop advancing, on a feature that only exists in
    # the browser and that the developer's one house cannot exercise every
    # path of. "..._exited_early" is the explicit "Exit setup"/"Exit guide"
    # click before the Finish step — the funnel alone cannot tell a
    # deliberate exit from someone who just has not come back yet.
    "wizard_maps_step_upload", "wizard_maps_step_scale", "wizard_maps_step_rooms",
    "wizard_maps_step_scanners", "wizard_maps_step_finish", "wizard_maps_exited_early", "wizard_maps_step_floors",
    "wizard_calib_step_tune", "wizard_calib_step_setup", "wizard_calib_step_roam",
    "wizard_calib_step_model", "wizard_calib_step_finish", "wizard_calib_exited_early",
    # The Lights builder's guided tour: opened (button or auto-open on first
    # visit), reached its last card and closed via Done, or closed via the
    # ✕ before that. A tour with a high opened-to-dismissed ratio and a low
    # completed count is a tour worth shortening, not a tour working as meant.
    "lights_tour_opened", "lights_tour_completed", "lights_tour_dismissed_early",
    # The Free/Bright/Bright Pro/Pro onboarding wizard (Settings -> Features
    # -> PadSpan licence -> "What does each tier unlock?"): which step was
    # reached, once per distinct visit, and whether it was finished via Done
    # or abandoned before the last step — same funnel shape as the other
    # guided wizards above.
    "wizard_tiers_step_free", "wizard_tiers_step_ladder", "wizard_tiers_step_upgrade",
    "wizard_tiers_completed", "wizard_tiers_exited_early",
    # Apple Find My tags (AirTags and "works with Find My" tags) followed
    # across their address changes (findmy.py; runs with mac_rotation_bridging
    # on). 2026-09-27: "make sure the opt-in records how well tools for
    # this feature actually work" — the switch alone says it is on, not that
    # it follows anything, and one house cannot show how it fares in others.
    #
    #   findmy_linked         a hand-over followed: a tag carried onto its
    #                         next address. `_slow`: of those, the ones that
    #                         landed over 2 minutes after the old address's
    #                         last report (by design, about one minute).
    #   findmy_missed_...     a tag's hand-over window (HANDOVER_WINDOW_S)
    #                         closed with no link — once per tag per window,
    #                         by the strongest reason it came to
    #                         (findmy.MISS_REASONS):
    #     _ambiguous          a candidate fitted, but another pairing was too
    #                         close to call (MARGIN_DB): refused, not guessed;
    #     _late               a new address where the tag was, after the timing
    #                         rule allows (APPEAR_AFTER_S) but no later than a
    #                         real hand-over can be first heard on that
    #                         install (its reseed + poll gap) — a real one the
    #                         timing rule turned down. None at the defaults;
    #     _elsewhere          a new address at the hand-over moment, but not
    #                         where the tag was: another device's own change,
    #                         or the tag carried off as it changed;
    #     _no_candidate       neither: the tag most likely LEFT RANGE.
    #                         The last two are not matcher failures, and never
    #                         to be read as ones — the follow rate is (linked
    #                         − undone) / (linked − undone + ambiguous +
    #                         late), they beside it: a wrong link undone was
    #                         no hand-over due, and undone / linked is its own
    #                         number. A window the bridge did not watch whole
    #                         (a restart, bridging off) is never counted.
    #   findmy_moved_back     a wrong link undone by itself (the tag heard on
    #                         an earlier address again); `_addrs`: how many
    #                         links those undid.
    #   findmy_back_on_day_key  a separated tag back on its day key after
    #                         time near its owner: the Find My schedule, its
    #                         links right — kept apart from the above.
    #   findmy_not_this_tag   a wrong link undone by a person (the Bluetooth
    #                         tab's "Not <name>? Unlink").
    "findmy_linked", "findmy_linked_slow",
    "findmy_missed_ambiguous", "findmy_missed_late", "findmy_missed_elsewhere", "findmy_missed_no_candidate",
    "findmy_moved_back", "findmy_moved_back_addrs", "findmy_back_on_day_key", "findmy_not_this_tag",
    # A name following a rotating address, on screen only (label_follow.py).
    # 2026-11-02: the merge guard keeps a name on the first address, and
    # a guess can mix signal into calibration, so "find a better way". These say
    # whether the better way is right in homes other than his.
    #   label_link_linked     a name moved to a new address on evidence.
    #   label_link_asked      "This looks like <label>: same device?" put up.
    #   label_link_held       a question held back: one a day for each device,
    #                         none for a week after a No. Each address once.
    #   label_link_yes, _no   how that was answered.
    #   label_link_undone     a person's Undo.
    #   label_link_wrong_after_undo  an undone link the radio then proved wrong:
    #                         both addresses on the air at once.
    #   label_link_old_back   a link dropped by itself: an address it had left
    #                         came back, so that was no hand-over.
    #   label_link_capped     a poll reached the cap on walking the address list
    #                         (label_follow.SCAN_BUDGET), so some devices waited.
    "label_link_linked", "label_link_asked", "label_link_yes", "label_link_no", "label_link_undone",
    "label_link_wrong_after_undo", "label_link_old_back", "label_link_capped", "label_link_held",
    # The Atlas emergency lighting test (emergency_test.py): a test started,
    # ended (the lights already on left on), or ended with Force off.
    "emergency_test_on", "emergency_test_off", "emergency_force_off",
    # Bluetooth → Scanners → Find the one in your hand (0.38.132): started,
    # something got louder, and Tag was pressed on one of those.
    "hold_near_started", "hold_near_found", "hold_near_tagged",
    # A phone's key (2026-12-13): an iPhone row's Setup on the Overview opened the key reader's steps, an iPhone row
    # shown as tracked by its key (once a page), a key saved where (the key reader's steps, the IRK Manager's Add,
    # the Overview's row, Settings' Add, Settings' Auto-detect, Bluetooth's Private BLE card), and whether it was given to
    # a person. Never a key or a name.
    "phone_key_row_setup", "phone_key_row_done",
    "phone_key_saved_capture", "phone_key_saved_manager", "phone_key_saved_overview", "phone_key_saved_settings",
    "phone_key_saved_settings_found", "phone_key_saved_card", "phone_key_person", "phone_key_nobody",
    # ...and a phone's key followed on the map when it was saved (ws_irk._follow_key), as an Android phone's beacon is.
    "phone_key_followed",
    # Walk-to-Identify (objects.js): "Who's here?" pressed, and Tag pressed on
    # one of its candidates — the switch is on at a third of installs.
    "wti_who", "wti_tag",
    # Pure Live's switch while the Atlas is Overview (0.38.137): which side people pick.
    "live_switch_classic", "live_switch_purelive",
    # The Live Aboard setup wizard (views/aboard_wizard.js): opened, and
    # finished (its last step's "open Live Aboard").
    "wizard_la_opened", "wizard_la_finished",
    # The menu's More tools group opened (2026-10-30: modes stopped hiding
    # screens; the ones only Development listed sit there, closed by default).
    # Counted on opening only: whether anyone finds it.
    "menu_more_tools_open",
    # The Rooms page (views/rooms.js, 2026-10-30): a colour, ceiling height or
    # split level saved there (its opens are tab:rooms).
    "rooms_page_edit",
    # Settings → Suggest an idea: which way people take (0.38.140).
    "suggest_idea_posted", "suggest_idea_browsed", "suggest_idea_mail",
    # A Bluetooth proxy that suddenly hears far fewer advertisements than it
    # usually does while the others are normal (proxy_health.py; the 2026.7
    # ESPHome coexistence bug left proxies hearing ~9%). Counted per drop and
    # reported only as a bucket (PROXY_DROP_EVENTS), never the number.
    "proxy_rate_drop",
    # Issue #112 (flood_latch.py): a moisture sensor going on that PadSpan did
    # not take for a leak, by why (the Atlas's rain sensor, a rain sensor by
    # its integration); "Not a leak sensor"
    # chosen and undone in Settings; "Count it as a leak sensor" chosen and
    # undone; and an alarm kept past its 2 days
    # because its sensor still read wet. Counts only, never a sensor or a room.
    "leak_skipped_rain_entity", "leak_skipped_weather_platform",
    "leak_not_sensor_set", "leak_not_sensor_undo", "leak_count_anyway_set", "leak_count_anyway_undo",
    "alarm_still_wet_kept",
    # An alert that went with the page it is about (a phone's tap, a mail's last
    # line; alert_link.py), and one whose link was refused, sent again without
    # it. Never which alert, page or target.
    "alert_link_sent", "alert_link_refused",
    # 0.38.171: Vacation Mode switched on (a new trip, or one resumed within
    # 3 weeks on the trip's own routine), and off from the panel or by a
    # factory reset; whether the turned-off notice reached an alert target
    # (vacation_mode.async_notify_turned_off). An accidental Disable mid-trip
    # left a house dark for 11 days with nobody told.
    "vacation_on", "vacation_resumed", "vacation_off_panel", "vacation_off_reset",
    "vacation_off_notified", "vacation_off_not_pushed",
    # 0.38.172, the trip options: ended on its end date, paused because
    # someone came home, and (once a day each) the after-dark, bedtime and
    # max on-time rules holding a light off the pattern asked for.
    "vacation_off_end_date", "vacation_paused_home",
    "vacation_rule_dark", "vacation_rule_bedtime", "vacation_rule_max_on",
    # The most-at-once cap holding a light off and an anchor light held on
    # (once a day each), and the preview opened — empty when it had nothing
    # to show (vacation_mode.async_preview).
    "vacation_rule_max_lights", "vacation_anchor_on", "vacation_preview", "vacation_preview_empty",
    # 0.38.177: why a calibration save failed (the floor has no metre scale,
    # or anything else). And the Calibration tab showing that a floor can take
    # no point: no room on the map of the house, none traced on a plan with a
    # scale, no plan with a scale (calib_floor_no_rooms, 2026-12-22; until then
    # calib_floor_unmeasured, a plan with no scale, which reports from older
    # versions still carry: server/telemetry_summary.py says which is which).
    "calibration_save_refused_no_scale", "calibration_save_failed_other", "calib_floor_no_rooms",
    # 0.38.177: calibration points cleared on purpose (Clear all, one map's
    # Clear) — so a house whose points went to zero can be told apart from one
    # that lost them (health.calibration_points_vanished).
    "calibration_cleared_all", "calibration_cleared_map",
    # and a floor plan deleted on purpose (plain, or after moving its work to
    # another map) — beside health.maps_vanished.
    "map_deleted", "map_deleted_migrated",
    # 0.38.178: a slim snapshot sent (Optimize for scale) — how many walls use it.
    "snapshot_slim_sent",
    # Enhanced security on: an answer sent to someone who is not an administrator
    # without signal readings or device addresses (ws_common.trim_if_enhanced_security),
    # once per answer: whether the trim ever runs in a real house. Never who or what.
    "nonadmin_trimmed",
    # 0.38.178, guest tags (guest_tags.py): a tag made a guest tag, a stay
    # started and ended, notices sent / failed / held for quiet hours, an
    # off-limits room entered, a stay ended because its tag went unheard a
    # week (a high count says leaving is not being caught).
    "guest_tag_marked", "guest_session_started", "guest_session_ended",
    "guest_notice_sent", "guest_notice_failed", "guest_quiet_held",
    "guest_offlimits_sent", "guest_stale_ended",
    # Field warnings: a phone's BLE Transmitter Major/Minor that is not a
    # number (it used to fail the phone search), and an identity a device
    # could not take because another device already has it (was a warning).
    "companion_ids_unreadable", "device_identity_refused",
})
# A new install's first steps (onboarding.py): how long from setup to the
# first room and to the first calibration point, as buckets, once per
# install. Never bumped: build_payload adds them (count 1) until a report
# carrying them is accepted.
ONBOARDING_EVENTS: frozenset[str] = frozenset(f"{s}:{b}" for s in _ONB_STEPS for b in _ONB_BUCKETS)
# How long ago this install was first seen (settings first_seen_ts), as a
# word: whether a newly reporting install is new or an old one that just
# turned the report on. first_seen_ts exists from 0.38.87 (2026-09-28): an
# install older than that reads as first seen the day it updated past it.
INSTALL_AGE_WORDS: tuple[str, ...] = ("lt1d", "1_7d", "8_30d", "31_90d", "gt90d")


def install_age_word(first_seen_ts: Any, now_ts: float) -> str | None:
    if isinstance(first_seen_ts, bool) or not isinstance(first_seen_ts, (int, float)) or first_seen_ts <= 0:
        return None
    d = (now_ts - first_seen_ts) / 86400
    if d < 0:
        return None
    for edge, word in ((1, "lt1d"), (7, "1_7d"), (30, "8_30d"), (90, "31_90d")):
        if d < edge:
            return word
    return "gt90d"


# Where the person heard about PadSpan (settings telemetry_heard): their own
# one-tap answer to an optional question, asked once after they opt in and
# kept in Settings beside the switch. A word from this list, or not sent.
HEARD_WORDS: tuple[str, ...] = ("reddit", "youtube", "ha_forum", "forum", "marketplace",
                                "github", "discord", "search", "friend", "other")


def heard_word(v: Any) -> str | None:
    return v if isinstance(v, str) and v in HEARD_WORDS else None


# The question is asked once per install (settings telemetry_heard_ask): ""
# never due, "due" from the moment the report is turned on or a free licence
# starts (trial, tester, free year), "done" after an answer or Skip. A house
# whose report was already on when the question arrived is never due by
# itself: nothing pops up there, the choice is in Settings.
def heard_ask_due(data: Any) -> dict[str, str]:
    """What to save to make the question due: for a house never asked that
    has not said, else nothing."""
    d = data if isinstance(data, dict) else {}
    if str(d.get("telemetry_heard_ask") or "") == "" and not heard_word(d.get("telemetry_heard")):
        return {"telemetry_heard_ask": "due"}
    return {}


# Room timing that is not the default, and a Home Assistant floor the outdoor
# rules now count as outside (0.38.182: a delay of 0 means 0, the outdoor rules
# read is_outdoor_floor). Sent only where one of them applies.
PRESENCE_CFG_WORDS: dict[str, tuple[str, ...]] = {
    "poll": ("1_4", "6_9", "10", "11_60"),
    # "20": the default until November 2026, kept by a person who saved it.
    "delay": ("0", "1_19", "20", "21_60", "gt60"),
    "outdoor": ("ha",),
}


def presence_cfg_words(settings: dict, ha_floor_ids: Any = ()) -> dict[str, str]:
    from .presence_rules import ROOM_CHANGE_DELAY_DEFAULT_S, is_outdoor_floor, room_change_delay_s  # noqa: PLC0415
    from .const import OUTSIDE_FLOOR_ID  # noqa: PLC0415
    out: dict[str, str] = {}
    try:
        poll = int(settings.get("presence_poll_interval_s") or 5)
    except (TypeError, ValueError):
        poll = 5
    if poll != 5:
        out["poll"] = "1_4" if poll < 5 else "6_9" if poll < 10 else "10" if poll == 10 else "11_60"
    d = room_change_delay_s(settings)
    if d != ROOM_CHANGE_DELAY_DEFAULT_S:
        out["delay"] = ("0" if d == 0 else "1_19" if d < 20 else "20" if d == 20
                        else "21_60" if d <= 60 else "gt60")
    if any(f != OUTSIDE_FLOOR_ID and is_outdoor_floor(f) for f in (ha_floor_ids or ())):
        out["outdoor"] = "ha"
    return out


# The day's proxy_rate_drop count, as one of these instead of the number.
PROXY_DROP_BUCKETS: tuple[str, ...] = ("1", "2_5", "gt5")
PROXY_DROP_EVENTS: frozenset[str] = frozenset(f"proxy_rate_drops:{b}" for b in PROXY_DROP_BUCKETS)


def _proxy_drop_bucket(n: int) -> str:
    return "1" if n <= 1 else "2_5" if n <= 5 else "gt5"
# The panel's views (panel.js _VIEW_PATHS — tests/test_telemetry.py asserts
# equality) and the sub-tabs of the two views that have them.
VIEWS: frozenset[str] = frozenset({
    "follow", "overview", "purelive", "objects", "devices", "bluetooth", "presence",
    "history", "monitor", "maps", "events", "health", "settings", "manage", "debug",
    "diagnostics", "qa", "training", "calibration", "traceback", "forensics",
    "sandbox", "occupancy", "installbase", "guests", "rooms", "receivers", "setup", "ai_wizard",
    "wifi",     # Wi-Fi coverage (test, 2026-11-22): only while UniFi Utopia's survey answers
    "energy",   # Energy, the add-on (energy.py): only while it is on and allowed
})
SUBTABS: dict[str, frozenset[str]] = {
    "bluetooth": frozenset({"visualization", "monitor", "scanners", "irk_panel", "esphome_configs"}),
    "maps": frozenset({"library", "upload", "edit", "stack", "rooms", "lights", "export", "help"}),
}
TAB_EVENTS: frozenset[str] = frozenset(
    {f"tab:{v}" for v in VIEWS} | {f"tab:{v}/{s}" for v, subs in SUBTABS.items() for s in subs}
)
# Uncaught panel errors, counted by the PadSpan MODULE that threw
# (www/padspan-ha/views/ui_error.js). The panel is the half of PadSpan the
# Python log cannot see: v0.35.0 shipped a Mapping tab that threw before it
# re-rendered, so the previous tab stayed on screen and it read as a hang.
# A COUNT per module — never the message, never a stack, never anything the
# page happened to be holding.
#
# Before this, the name was the view that was OPEN, and every error on the
# page counted — Home Assistant's own, other cards', browser extensions' — so
# ui_error:overview meant "something threw while Overview was showing". Now
# only a throw with PadSpan code on its stack counts, as
#   ui_error:<view id>        a view module (views/<id>.js, id in VIEWS)
#   ui_error:<helper>         a shared helper in views/ (UI_ERROR_HELPERS)
#   ui_error:panel            panel.js, the shell around the views
#   ui_error:atlas_panel      lights_panel.js, the Atlas sidebar panel
#   ui_error:lib              the vendored Preact/htm, nothing of ours below it
#   ui_error:other            any other PadSpan file (help_content, sample_data)
# and, counted beside it, the tab that was on screen:
#   ui_error_while:<view id> | ui_error_while:atlas
# A report carrying ui_error:* WITHOUT any ui_error_while:* is from a build
# before the change (server/telemetry_summary.py splits them on that).
# tests/test_telemetry.py holds UI_ERROR_HELPERS to the files in views/.
UI_ERROR_HELPERS: frozenset[str] = frozenset({
    "device_name",
    "atlas_homes",                                  # the Atlas regrouped: its rail, panels and map edge (2026-12-25)
    "placed",                                       # how a spot was found, in words (the maps and lists, 2026-12-14)
    "house_shape",                                  # the drawn house's shape in positioning: choices, Height (2026-12-21)
    "parked_things",                                # the things chosen as parked things, under Parked things outside (2026-12-22)
    "alert_recipients",                             # who an alert tells: Follow, Manage and Settings' alarms (2026-12-25)
    "held_objects",                                 # a big crowd's older strangers, asked for by Objects and Overview (#91)
    "aged_points",                                  # calibration points taken with other receivers (2026-12-14)
    "switched_off",                                 # the reminder that a receiver switched off in PadSpan still works
    "marker_groups",                                # the maps' markers, grouped only where dots overlap (2026-12-22)
    "cleanup_card",                                 # the Cleanup card, on the robot's card and in Calibration (2026-12-11)
    "screens_card", "screens_client",               # Open screens (screens.py): Settings' card, and the page as a screen
    "pdf_plan",                                     # a PDF floor plan drawn as a picture for Mapping → Upload (vendor/pdfjs)
    "ai_wizard_offer", "plan_room_shapes",          # Let Claude draw your rooms (experimental; the view itself is in VIEWS)
    "c4local",                                      # OS 2 Local for Control4: Settings' card and the Overview's (c4local_install.py)
    "rough_plan",                                   # "No floor plan? Ways to get one" and the phone's walk-through of a room scan
    "first_question",                               # the first-run question on Getting started, and its Settings card
    "plan_carry",                                   # a moved plan's line in the Library, and what could move with it
    "scan_correct",                                 # a room scan corrects its floor's plan, and "This plan's size looks wrong"
    "scan_lineup",                                  # a room scan lined up with its plan by hand: laid over it, or tie points
    "scan_words",                                   # what the plan correction from a room scan says, in the page's language
    "scan_lofts",                                   # the lofts a room scan shows: Keep, Not a loft, Undo
    "scan_stairs",                                  # the stairs a room scan shows: Keep, Not stairs, Undo
    "scan_history",                                 # a scan's history and the place's scans built on one another
    "floor_stack",                                  # whether each floor sits over the one below: Move, Undo
    "scan_zip",                                     # a Full Dataset ZIP read in the browser: only its scan sent
    "scan_rooms",                                   # the scanned rooms a plan's correction learns from, their ticks and disagreement
    "room_snap",                                    # drawing rooms in Edit and Layout: corners that land, Straighten edges
    "room_connections",                             # the Room connections card on Mapping → Layout (room_graph.py, 2026-12-21)
    "person_home", "room_spot",                     # one rule for "is this person home"; where a room-only device stands
    "plan_measure", "scale_nudge",                  # the hand measurement (the helper's and the upload's "Set this plan's scale now")
    "atlas_weather", "fabric_compass", "live_aboard", "live_aboard_draft", "live_aboard_edit", "live_aboard_furniture",
    "live_aboard_house", "live_aboard_library", "live_aboard_use",
    "live_aboard_weather", "live_aboard_showcase", "live_aboard_fps",
    "live_aboard_studio",                           # Live Aboard's Studio look (atlas_3d_look "studio")
    "atlas_forest",                                 # the trees behind the flat map (Showcase theme "West Coast Forest")
    "zigbee_twins",                                 # the same Zigbee device in ZHA and Zigbee2MQTT: left out of lists, said where used
    "atlas_fit",                                    # how big the house is drawn on a wall: the arrangement and the check
    "live_aboard_forest",                           # the same theme's trees in Live Aboard
    "calibration_walk",                             # Calibration's Walk a room tab (calibration_room_walk)
    "radio_verifier",                               # Calibration's Radio verifier tab
    "power_teams",                                  # Settings → Atlas → Power teams (power_team.py)
    "lights_follow",                                # Settings → Tracking → Lights follow people (lights_follow.py)
    "power_team_card",                              # a power team on the map: its card (the dimmer and its bulbs as one)
    "calibration_results",                          # Calibration's Results tab (the one it opens on)
    "live_aboard_pieces", "live_aboard_furnish",   # Live Aboard P2 Furnish
    "live_aboard_import",
    "live_aboard_devices",                          # Live Aboard P5: furniture that is a device
    "live_aboard_tracked",                          # Live Aboard P6: beacons, scanners and people, live
    "people_trails",                                # Trails: where each person and tag went in the last half hour
    "iphone_irk",                                   # the iPhone setup path: IRK steps instead of BLE Transmitter
    "live_aboard_people", "live_aboard_photo",
    "live_aboard_runs", "live_aboard_strip",        # Live Aboard's Strip tool: strips and string lights
    "live_aboard_plans",                            # Add data via plans (experimental): the Plans tool's list
    "atlas_screen", "atlas_aboard",                 # the flat Atlas: the map alone, full screen; Live Aboard's on the map
    "map_text",                                     # the map as text for screen readers (Overview, the flat Atlas)
    "whos_where",                                   # Who's where now, before any room is drawn (Overview)
    "receiver_room",                                # a receiver's room, picked where Who's where or Setup says it has none
    "wizard_build",                                 # the Setup Wizard's "Put it on the map" (Mapping)
    "focus",                                        # Basic's focused views: a link opens just its part
    "atlas_heatmap",                                # the flat Atlas: temperature / humidity / CO2 heatmap
    "live_aboard_marks",                            # Live Aboard: the Atlas's leak sensors, locks, codes and class chips
    "live_aboard_motion",                           # Live Aboard: motion (the ring, the room's glow, markers, coverage, the chip)
    "live_aboard_raised",                           # Live Aboard: what stands on a line, clear of the words
    "live_aboard_show",                             # Live Aboard's ⋯ list: what this screen shows
    "live_aboard_where",                            # Live Aboard's "Where your house is": a hold on the compass
    "live_aboard_edgecut",                          # Live Aboard's Edgecut: the rooms fill the screen, every button on it
    "live_aboard_walk",                             # Live Aboard's walk-through: eye height, the keys, the stick, stairs
    "live_aboard_looks",                            # Live Aboard's Views ▾ → Look: this screen's look, and one after sunset
    "live_aboard_rooms",                            # Live Aboard's room chips and a room's panel beside the house
    "scene_row",                                    # the scene row under the Atlas and in Live Aboard
    "live_aboard_panel",                            # Live Aboard on the wall panel: its home view, Follow, the People chip
    "live_aboard_director",                         # Live Aboard on the wall panel: flies to a doorbell, door or alarm that went off
    "live_aboard_storey",                           # Live Aboard: the house itself (each storey's floor, the roof, stair openings)
    "live_aboard_finish",                           # Live Aboard: Furnish's floors and walls (a room's floor material, wall colours)
    "vacuum_import",                                # the Mapping tab's "Import from a robot vacuum"
    "robovac_setup",                                # its Set up step: map the floor, name its rooms, then presets
    "robovac_card",                                 # the robot vacuum's card: a hold on it, on the Atlas or in 3D
    "figure_card",                                  # a person's figure card: a hold on them in 3D
    "unsaved_work",                                 # a card holding unsaved work asks first (the figure card, Edit's draft)
    "figure_body",                                  # the lifelike figure's shapes and walk (the builders use them)
    "view_tone",                                    # the 3D house's tone mapping: Studio's, and Classic's roll-off
    "robovac_findings",                             # its Find mistakes card: receivers the runs say are misplaced
    "robovac_found",                                # What the robot found: the card's section of findings and questions
    "robovac_works",                                # its parts for a robot through Home Assistant, and the Mapping block's picker
    "robovac_fleet",                                # several robots in one house: their tabs, adding and removing one
    "robovac_atlas",                                # its card on the Atlas: status, battery and cleaning presets
    "atlas_visitors",                               # the visitors in the house now, at the Atlas's lower left (Guests)
    "robovac_link",                                 # the Mapping block's link onto a floor with rooms, and the re-fit
    "robovac_beacon", "robovac_beacon_line",        # the Beacon improvement program: its block on the card, and its reading's line
    "robovac_tighten",                              # its tightening: the robot's readings correcting PadSpan's guesses
    "robovac_own",                                  # its map (camera, house or both) and its own settings on the card
    "robovac_mode",                                 # the vacuum-or-mop chips at the top of both robot cards
    "alarm_panel",                                  # the house's alarm on the Atlas's emergency button, and in the banner
    "room_controls",                                # room controls: a room's players, shades and thermostats in its sheet, the matching card
    "tell",                                         # Tell a person: its sheet, opened from a person's card on the map
    "energy_map",                                   # Energy on the Atlas: a room's watts by its name, a device's, a room card's Energy
    "ripple_links",                                 # Ripple's radio links on the Atlas (#108, the link overlay)
    "share_replay", "gif_encoder", "mp4_remux",     # Traceback's Share a replay: the dialog and clip, its GIF, its plain MP4
    "door_types",                                   # doors: which way one swings, its type, its panels (the flat Atlas and Live Aboard)
    "outdoor_space",                                # outdoor rooms by name, and an outdoor room's surface (every look)
    "wall_materials",                               # what a signal wall is made of: its dB, its class, glass (Mapping, Live Aboard)
    "atlas_heights",                                # Mapping's Height row and Heights list (Live Aboard's heights)
    "wall_scale", "wall_card",                      # wall screens: the scale, and Settings' Wall screens card
    "wall_mode",                                    # wall screens: what counts as one, the build check, wall mode itself
    "busy_times", "calibration_matrix", "editions", "evidence_diagram", "house_activity",
    "insights", "iso_lights", "iso_motion", "light_codes", "lights_map", "locate", "location_health",
    "pan_zoom", "path_loss", "plan_viewer", "push_subscription", "radio_map",
    "room_color", "setup_status", "stack_transform", "tune_save_plan", "ui_error",
    "wall_geom", "whatif_placement", "wled_advanced", "wled_model", "wled_tab_backup",
    "wled_tab_leds", "wled_tab_look", "wled_tab_presets", "wled_tab_settings",
    "wled_tab_sync", "wled_ui", "trial_offer", "release_notes", "pro_invite",
    "aboard_wizard",                                # the Live Aboard setup wizard (Settings, Mapping → Atlas builder)
    "i18n",                                         # the panel's translations helper (t / tn)
    "status_dot",                                   # the top bar's status dot (what is wrong, from the live poll)
    "dialog_keys",                                  # Escape, Tab and the focus for the panel's cards, sheets and dialogs
    "tips",                                         # feature tips: the Overview's card, the Atlas's line, Settings' Tips
    "trial_end",                                    # the trial's end card on the Overview (trial_end.py)
})
UI_ERROR_SHELLS: frozenset[str] = frozenset({"panel", "atlas_panel", "lib", "other"})
# 0.38.177: beside each, the kind of error (views/ui_error.js UI_ERROR_KINDS)
# and the line it came from, ui_error_at:<module>:<line> — a line in
# PadSpan's own file, checked by ui_error_at_allowed.
# "patch" (2026-12-22, the graphics review's G1): a live map's poll update that
# threw and was caught so the page went on (views/ui_error.js reportPatchError:
# panel.js _overviewPolled, Pure Live's map), counted with its module and line.
UI_ERROR_KINDS: tuple[str, ...] = ("type", "reference", "range", "syntax", "rejection", "other", "patch")
UI_ERRORS: frozenset[str] = frozenset(
    {f"ui_error:{m}" for m in VIEWS | UI_ERROR_HELPERS | UI_ERROR_SHELLS}
    | {f"ui_error_while:{v}" for v in VIEWS | {"atlas"}}
    | {f"ui_error_kind:{k}" for k in UI_ERROR_KINDS}
)
_UI_ERROR_AT = re.compile(r"ui_error_at:([a-z0-9_]{1,40}):([1-9][0-9]{0,4})")


def ui_error_at_allowed(name: str) -> bool:
    """ui_error_at:<module>:<line> with a module from the closed list and a
    line number; nothing else of the error."""
    m = _UI_ERROR_AT.fullmatch(name)
    return bool(m) and m.group(1) in (VIEWS | UI_ERROR_HELPERS | UI_ERROR_SHELLS)
# The 90-day trial offer (views/trial_offer.js) and the Overview's Getting
# started card — a funnel, like the wizards above: where the offer was SEEN
# (once per surface per page), where it was STARTED, and where the licence
# server said no. The email never comes near this: an event is a surface's
# name, from this closed list, and nothing else. TRIAL_SURFACES is
# trial_offer.js's own list; GETTING_STARTED_STEPS is the card's step ids
# (panel.js), plus "trial" for its last line (tests/test_conversion.py
# holds both to the frontend's).
# update_banner / milestone / sidebar: the "updated to vX" banner's trial
# line, the one-time milestone card on Overview (trial_nudge_dismissed is its
# "No thanks" / ✕), and the quiet entry under the PadSpan sidebar menu.
TRIAL_SURFACES: tuple[str, ...] = ("overview", "atlas", "placement", "maps", "locate", "busy_times", "settings",
                                   "update_banner", "milestone", "sidebar", "ai_wizard")
GETTING_STARTED_STEPS: tuple[str, ...] = ("upload", "scale", "rooms", "floors", "scanners", "phone", "calibrate", "positioned", "trial")
# The free-Pro cards (views/pro_invite.js): an invite shown (once per page, on
# Overview or in Settings → PadSpan licence), put off, claimed, refused by the
# server, or declined; the one-time "test it, get Pro free" card shown, and
# its "No thanks" / ✕ (free_pro_card_*: no word of testing or signing up
# may enter the report, tests/test_tester.py). Whether anyone sees them, and
# what they do. Never who.
PRO_OFFER_EVENTS: frozenset[str] = frozenset(
    {"pro_invite_shown:overview", "pro_invite_shown:settings", "pro_invite_later", "pro_invite_claimed",
     "pro_invite_claim_failed", "pro_invite_declined", "free_pro_card_shown", "free_pro_card_no"}
)
OFFER_EVENTS: frozenset[str] = frozenset(
    {f"{what}:{s}" for what in ("trial_offer_shown", "trial_started", "trial_failed", "trial_optin") for s in TRIAL_SURFACES}
    | {f"getting_started_step:{s}" for s in GETTING_STARTED_STEPS}
    | {"getting_started_shown", "getting_started_dismissed", "trial_nudge_dismissed"}
    | PRO_OFFER_EVENTS
)
# Add-ons (the owner's, 2026-11-25; licence.ADDONS, views/editions.js ADDONS): the funnel, beside the report's
# own `addons` section (addon_report.py). Words from these lists only, never a key:
#   addon_offer:<place>:<add-on>  offered to an install without it: in the licence card's list, or where a feature
#                                 refuses it (ADDON_OFFER_PLACES); once per page load per place (editions.js
#                                 addonOfferSeen), and each time the backend refuses the emergency lights test
#   addon_buy:<place>:<add-on>    its link to the site opened, each time (where a place links: ADDON_BUY_PLACES)
#   addon_key:<word>              a key entered in the licence card (entered) and how it went: an add-on key (addon), a
#                                 Pro key (pro; pro_from_addon where an add-on key was), this PadSpan too old for it
#                                 (needs_update), not valid (invalid), refused for another reason (refused)
#   addon_gained:<add-on>         a key carries an add-on it did not (entered, or added to it by the daily check) ...
#   addon_gained_in:<when>        ... and when, against the Black Friday sale (addon_report.SALE_WHEN)
#   addon_sale_card:<word>        the Overview's sale card (panel.js _addonSaleCard): shown, its link opened, No thanks
#   addon_used:<feature>          an add-on's feature used where nothing else counts it (Busy Times, Locate, the day
#                                 replayed on the Atlas), once per page load; addons.used reads these
ADDON_OFFER_PLACES: dict[str, tuple[str, ...]] = {
    "licence_card": _ADDONS,
    "busy_times": ("insights",), "locate": ("insights",),
    "door_openers": ("alarm",), "emergency_test": ("alarm",),
    "themes": ("looks",), "showcase": ("looks",),
    "forensics": ("insights",),        # Forensics is part of Presence insights (2026-11-26)
    # Advanced smart lighting: Settings' power teams box, a team's card on the Atlas, and the Atlas builder's card
    # where the light design tools are refused (WLED strips, fixture shapes, Automorph, Fit room …).
    "power_teams": ("lighting",), "team_card": ("lighting",), "light_design": ("lighting",),
    # Robot vacuum: importing the robot's map (Mapping → Layout, and the robot's way to a plan), and its Settings →
    # Features row.
    "vacuum_import": ("vacuum",), "features": ("vacuum",),
    # OS 2 Local for Control4, the specialty: its own card (Settings, and the Overview's when Control4 fails or runs
    # OS 2) offers it where it can't be installed, only while it is on sale; its link goes to the site.
    "c4local_card": ("c4local",),
}
ADDON_BUY_PLACES: tuple[str, ...] = ("licence_card", "power_teams", "team_card", "c4local_card")
ADDON_KEY_WORDS: tuple[str, ...] = ("entered", "addon", "pro", "pro_from_addon", "needs_update", "invalid", "refused")
ADDON_SALE_CARD_WORDS: tuple[str, ...] = ("shown", "clicked", "dismissed")
ADDON_EVENTS: frozenset[str] = frozenset(
    {f"addon_offer:{p}:{a}" for p, names in ADDON_OFFER_PLACES.items() for a in names}
    | {f"addon_buy:{p}:{a}" for p in ADDON_BUY_PLACES for a in ADDON_OFFER_PLACES[p]}
    | {f"addon_key:{w}" for w in ADDON_KEY_WORDS}
    | {f"addon_gained:{a}" for a in _ADDONS}
    | {f"addon_gained_in:{w}" for w in _addon_report.SALE_WHEN}
    | {f"addon_sale_card:{w}" for w in ADDON_SALE_CARD_WORDS}
    | {f"addon_used:{w}" for w in _addon_report.USED_WORDS}
)
# The licence's field signals (the buy-path plan's app step, 2026-12-05): counts only, words from these lists.
#   licence:report_lock_freed     the usage report held on by a free licence let go, because the licence server said
#                                 the key's term is paid for (validate's report_free: a trial or free year bought in place)
#   licence:refusal:<status>      the daily check's refusal of this home or key, by the server's status (licence.REFUSALS
#                                 and needs_update); other: a status this PadSpan doesn't know, which changed nothing
#   licence:bare_answer_kept      a valid answer without the key's plan and date (the backup server's) changed nothing,
#                                 at the daily check or a key entered (which then says the busy line)
#   addons:buy_ref_opens          a buy link carrying this key's reference opened (views/editions.js buyLink, buyUrl)
LICENCE_EVENTS: frozenset[str] = frozenset(
    {"licence:report_lock_freed", "licence:bare_answer_kept", "licence:refusal:other", "addons:buy_ref_opens"}
    | {f"licence:refusal:{s}" for s in _REFUSALS + _NOT_A_REFUSAL}
)
# The trial's end card (views/trial_end.js; the owner's plan, 2026-11-24): shown in the trial's last week, shown on its
# last day, its buy link opened (each time), No thanks. Counts only, like the sale card's; views/trial_end.js
# TRIAL_END_EVENTS is the same list (tests/test_trial_end.py).
TRIAL_END_CARD_WORDS: tuple[str, ...] = ("shown_week", "shown_day", "buy", "no_thanks")
TRIAL_END_CARD_EVENTS: frozenset[str] = frozenset(f"trial_end_card:{w}" for w in TRIAL_END_CARD_WORDS)
# Atlas outdoor weather (views/atlas_weather.js — the same four lists there,
# held equal by tests/test_atlas_weather.py). Each counted once per page load
# per name, so a count is "pages that saw it", not "renders":
#   weather_error:<kind>     the overlay caught its own failure and drew no
#                            weather (the map itself is never affected)
#                            — except `source`: a chosen entity that no
#                            longer exists (deleted or renamed); a fallback,
#                            where there is one, still draws
#   weather_shown:<state>    what was drawn; `still` = drawn without motion
#                            (the free map, or reduced motion)
#   weather_source:<source>  what made it wet (rain_sensor | condition), none
#                            (no sensor and no weather entity), and which
#                            warning integration made it heavy — whether the
#                            fallbacks work outside Canada.
#   weather_note:<kind>      what the decision set aside on purpose (0.38.142):
#                            sensor_overruled — a wet rain sensor under a
#                            clear sky (dew or frost, not rain); warning_ignored
#                            — the chosen warning entity is a leak detector;
#                            sensor_stale — a rain sensor whose device has
#                            stopped reporting; sensor_stuck — an on/off rain
#                            sensor wet for over 3 hours while the weather
#                            entity says it is not wet.
# Words only: never an entity id, never alert text.
WEATHER_WARNING_PLATFORMS: tuple[str, ...] = ("env_canada", "meteoalarm", "dwd_weather_warnings", "nina",
                                              "meteo_france", "weatheralerts", "nws_alerts")
WEATHER_ERROR_KINDS: tuple[str, ...] = ("mask_build", "mask_unsupported", "tiles", "decision", "mount", "source")
WEATHER_SHOWN_STATES: tuple[str, ...] = ("light_rain", "heavy_rain", "light_snow", "heavy_snow", "still")
WEATHER_SOURCES: tuple[str, ...] = ("rain_sensor", "condition", "none",
                                    *(f"warning:{p}" for p in WEATHER_WARNING_PLATFORMS), "warning:other")
WEATHER_NOTE_KINDS: tuple[str, ...] = ("sensor_overruled", "warning_ignored", "sensor_stale", "sensor_stuck")
WEATHER_EVENTS: frozenset[str] = frozenset(
    {f"weather_error:{k}" for k in WEATHER_ERROR_KINDS}
    | {f"weather_shown:{k}" for k in WEATHER_SHOWN_STATES}
    | {f"weather_source:{k}" for k in WEATHER_SOURCES}
    | {f"weather_note:{k}" for k in WEATHER_NOTE_KINDS}
)
# Live Aboard, the 3D house (views/live_aboard_house.js — the same lists
# there, held equal by tests/test_live_aboard_house.py). Each counted once per
# page load per name:
#   house3d_opened            the 3D view showed on a screen
#   house3d_fallback:<kind>   it could not, and the flat Atlas showed instead:
#                             no_webgl, slow_gpu (the frame-time check),
#                             context_lost, error
# Nothing is sent while the feature is off (settings.atlas_3d_enabled) or the
# tier is below Pro: the shared card draws no 3D at all then.
# load (2026-12-22, the graphics review's G4): the 3D house's own files never
# arrived (views/lights_map.js _laLoad). From that build on, error means the
# view's guard alone (a throw while the house was built, attached or drawn:
# live_aboard.js failOn); before it, error counted both.
HOUSE3D_FALLBACK_KINDS: tuple[str, ...] = ("no_webgl", "slow_gpu", "context_lost", "error", "load")
# house3d_gfx_off:<word> (2026-12-20, views/lights_map.js): the "graphics switched off" line, a no_webgl on a browser
# that has drawn Live Aboard before, shown; and the graphics back, found by the re-check on a page load (back_auto)
# or after a tap on it (back_tap). Each once per page load, as house3d_fallback is.
HOUSE3D_GFX_OFF: tuple[str, ...] = ("shown", "back_auto", "back_tap")
# house3d_wet_window: a window showed open while it rains or snows (Live
# Aboard's alert, 0.38.127), once per page load.
# house3d_loft_rail: an open (Loft) edge over a drop was drawn as a railing;
# house3d_mezzanine: a floor sits inside a taller one (a mezzanine in a hall,
# roofed by the hall). Both once per page load (0.38.147).
# house3d_wall_capped: a wall was stopped under a floor above it, or a
# needle-thin stretch of a tall room kept to its floor's height, once per
# page load (0.38.164).
# house3d_fallback_size:<band> (0.38.193), sent with each fallback: how many
# rooms the house has, so a slow screen can be told from a very big house.
HOUSE_SIZE_BANDS: tuple[str, ...] = ("lt20", "20_60", "60_150", "gt150")
# Stairs, once per page load where Live Aboard draws some (0.38.194,
# live_aboard.js countStairs): drawn; whether every flight lands in a room on
# the level it reaches, or some land in none, or some have nothing to reach;
# one reaching a split level or a few steps within a floor; each shape and
# style in use. Never where, how many or which.
STAIR_SHAPES: tuple[str, ...] = ("straight", "l", "u", "l2", "l3")
STAIR_STYLES: tuple[str, ...] = ("closed", "open", "treads", "floating")
STAIR_USE_EVENTS: frozenset[str] = frozenset(
    {"stairs_drawn", "stairs_reach:split_level", "stairs_reach:within"}
    | {f"stairs_outcome:{k}" for k in ("all_ok", "some_landing", "some_nofloor")}
    | {f"stairs_shape:{k}" for k in STAIR_SHAPES} | {f"stairs_style:{k}" for k in STAIR_STYLES}
)
# Live Aboard's ⋯ list, "Show on this screen" (2026-11-07, views/live_aboard_show.js
# SHOW_EVENTS, held equal by tests/test_live_aboard_show.py), counted each time:
# the list opened; each line hidden or shown again (by its key); Back to house
# defaults; a "not set up" line seen (once per page load) and followed; someone
# sent to where people or tags are switched on for the house. Counts only.
# And the scene row's (2026-11-07, views/scene_row.js SCENE_EVENTS): the row
# shown on the flat Atlas or in Live Aboard (once per page load), a scene run
# or turned off (a Home Assistant scene or a Whole house preset), a new scene
# opened in Home Assistant (from the row, the ⋯ list or Settings) and an edit
# opened (a scene, one not made in the editor, a preset). Never a name.
# And "Tap a light to switch it" (light_taps, on unless a screen unticks it: hide:light_taps): a light switched by a tap
# in Live Aboard (light_tap:ok), or one Home Assistant refused (light_tap:failed).
# And "Lights as buttons" (light_buttons, off unless a screen ticks it: show:light_buttons): a tap on one light's button
# (button_tap:light), on a button standing for several (:several), on a room's floor (:room).
# The list opened from the flat Map's own ⋯ (opened:flat), apart from the 3D look's (opened).
HOUSE3D_SHOW_ITEMS: tuple[str, ...] = (
    "lights", "glow", "strips", "fans", "scenes", "light_taps", "light_buttons", "emergency_button", "room_switch", "motion_sensors", "motion_rooms", "motion_reach", "ripple_links", "readouts",
    "room_climate", "doors", "windows", "covers", "locks", "room_shades", "railings", "radios", "tags", "people", "trails", "codes",
    "furniture", "devices", "scan_furniture", "stairs", "room_names", "room_outlines", "room_row", "floor_outlines", "other_floors", "edgecut", "puzzle", "energy", "room_controls", "robot_vacuum", "robot_button", "glass_walls", "roof",
    "rain", "theme", "forest", "visitors",
)
HOUSE3D_SHOW_EVENTS: frozenset[str] = frozenset(
    {"house3d_show:opened", "house3d_show:opened:flat", "house3d_show:reset", "house3d_show:permission:people", "house3d_show:permission:tags"}
    | {f"house3d_show:{a}:{k}" for a in ("hide", "show", "setup_seen", "setup_go") for k in HOUSE3D_SHOW_ITEMS}
    | {f"house3d_show:scene_{w}" for w in ("row:atlas", "row:aboard", "run:scene", "run:preset", "off:scene", "off:preset",
                                           "new:row", "new:show", "new:settings", "edit:scene", "edit:yaml", "edit:preset")}
    | {"house3d_show:light_tap:ok", "house3d_show:light_tap:failed"}
    | {f"house3d_show:button_tap:{w}" for w in ("light", "several", "room")}
    # "Rooms as light switches" (room_switch, off unless a screen ticks it): a room switched on, off or dimmed from its floor.
    | {f"house3d_show:room_tap:{w}" for w in ("on", "off", "dim")}
    # A hold on a person in the 3D house (2026-12-12, views/figure_card.js): their figure's card opened, and a figure
    # saved or removed from it. Never who, never what the figure looks like.
    | {"house3d_show:figure_card:open", "house3d_show:figure_card:saved"}
)
# The Look and the rooms (2026-11-19, views/live_aboard_house.js LOOK_KINDS and ROOM_WAYS, the same words), counted
# each time: a Look picked in Live Aboard's Views ▾, by its kind only (house3d_look:classic, :studio, :theme for any
# Showcase theme, :sun for By the sun turned on); a room gone to from Rooms ▾ (house3d_rooms:list) or a room chip
# (:chip); a room set placed in Furnish (house3d_room_set). Never which theme, room or set.
HOUSE3D_LOOK_KINDS: tuple[str, ...] = ("classic", "studio", "theme", "sun")
HOUSE3D_ROOM_WAYS: tuple[str, ...] = ("list", "chip")
# Floors and walls (Furnish, 2026-11-24; views/live_aboard_finish.js FINISH_EVENTS, the same words), counted each
# time one is chosen: a room's floor by its material (house3d_finish:floor:wood ...), a room's wall colour
# (:wall), one wall's own colour (:one_wall), a floor's outside walls (:outside); and once per page load, a house
# drawn with any of them showing (:drawn). Never which room, floor or colour.
HOUSE3D_FLOOR_MATERIALS: tuple[str, ...] = ("wood", "light_wood", "tile", "stone", "carpet", "concrete")
HOUSE3D_FINISH_EVENTS: frozenset[str] = frozenset(
    {f"house3d_finish:{w}" for w in ("drawn", "wall", "one_wall", "outside", "photo", "robot")}
    | {f"house3d_finish:floor:{m}" for m in HOUSE3D_FLOOR_MATERIALS}
)
# Walk-through (2026-11-24, views/live_aboard_house.js WALK_WAYS, the same words): a walk at eye height started
# (house3d_walk:start, each time), and once per page load each way of moving in one: the keys, the on-screen stick,
# a drag to look, and stairs taken to another floor. Never where, which room or how far.
HOUSE3D_WALK_WAYS: tuple[str, ...] = ("start", "keys", "stick", "drag", "stairs")
# Furniture from the robot vacuum's map (2026-11-30, robot_furnish.py; views/live_aboard_house.js ROBOT_KINDS and
# ROBOT_EVENTS, the same words), each time: Furnish's Robot map shown (house3d_robot:shown), a shape placed as a kind
# (:picked:<kind>, an island its own word, any kind not listed "other"), the plain ones placed in one step (:plain), a
# shape forgotten (:dismissed), a piece sized to one (:sized), a Save that kept a piece from it (:saved), and the
# doorways and openings its map names put in in one step (:openings, 2026-12-13), and its plain pieces placed from the
# robot's card's Build furniture from its map (:built, 2026-12-13). Never where, which room or what size.
HOUSE3D_ROBOT_KINDS: tuple[str, ...] = ("bed", "sofa", "table", "chair", "desk", "dresser", "nightstand", "wardrobe", "shelf",
                                        "base_cabinet", "bath", "wc", "fridge", "washer", "tv", "plant", "bench", "ottoman",
                                        "island", "rug", "other")
HOUSE3D_ROBOT_EVENTS: frozenset[str] = frozenset(
    {f"house3d_robot:{w}" for w in ("shown", "plain", "dismissed", "sized", "saved", "openings", "built")}
    | {f"house3d_robot:picked:{k}" for k in HOUSE3D_ROBOT_KINDS}
)
# "Where your house is" (2026-12-22, views/live_aboard_where.js; views/live_aboard_house.js COMPASS_WORDS, the same words),
# each time: the card a hold on Live Aboard's compass opens, opened; north saved from it; Home Assistant's latitude and
# longitude copied; its link to Home Assistant's General settings and to Settings' GPS Bridge followed. Whether people
# find the card and set north there. Never a bearing, a place or a time.
HOUSE3D_COMPASS_WORDS: tuple[str, ...] = ("opened", "north_saved", "copied", "go_ha", "go_bridge")
HOUSE3D_COMPASS_EVENTS: frozenset[str] = frozenset(f"house3d_compass:{w}" for w in HOUSE3D_COMPASS_WORDS)
# Live Aboard's bottom bar (2026-12-24, views/live_aboard.js; views/live_aboard_house.js BAR_WORDS, the same words), each
# time: each button pressed, one word per button (Walls' Cut, Up, Down, Glass and the roof; the floor stepper's ▲, the
# floor's name, ▼, All and Explode; Walk; Iso, Top, ⟳ 90° and Fit; Views ▾; the narrow bar's Walls ▾ and View ▾; full
# screen; Furnish's 3D and Plan). And its "How it works" card opened (HELP_FROM, HELP_SCREENS): from Views ▾ (or View ▾)
# or the ⋯ list's foot, on a wall, a touch screen or with a mouse. Which controls are used, before the bar is rearranged.
# Never a room, a floor's name or a time.
HOUSE3D_BAR_WORDS: tuple[str, ...] = ("cut", "up", "down", "glass", "roof", "floor_up", "floor", "floor_down", "all", "explode",
                                      "walk", "iso", "top", "turn", "fit", "views", "walls_menu", "view_menu", "full", "plan_3d", "plan")
HOUSE3D_HELP_FROM: tuple[str, ...] = ("views", "show", "homes")
HOUSE3D_HELP_SCREENS: tuple[str, ...] = ("wall", "touch", "mouse")
HOUSE3D_BAR_EVENTS: frozenset[str] = frozenset(
    {f"house3d_bar:{w}" for w in HOUSE3D_BAR_WORDS}
    | {f"house3d_help:{f}:{k}" for f in HOUSE3D_HELP_FROM for k in HOUSE3D_HELP_SCREENS}
)
# The names of what is tracked in the 3D house (2026-12-24, views/live_aboard_raised.js layoutNames; views/
# live_aboard_house.js NAME_WORDS, the same words), once per page load each: names laid out (two or more), a chip shown
# for dots on each other, a chip opened by a tap, and a layout that could not keep every name apart (on another, on a
# word or a control, or cut off). How often real houses get names they cannot read; never a name, a room or how many.
HOUSE3D_NAME_WORDS: tuple[str, ...] = ("laid", "grouped", "opened", "crowded")
HOUSE3D_NAME_EVENTS: frozenset[str] = frozenset(f"house3d_names:{w}" for w in HOUSE3D_NAME_WORDS)
# Going home by itself (2026-12-24, views/live_aboard_house.js REST_WORDS, the same words), once per page load: a wall's
# bars, hidden by a pinch, shown again as the view flew back to its home view (bars_back). Never where.
HOUSE3D_REST_WORDS: tuple[str, ...] = ("bars_back",)
HOUSE3D_EVENTS: frozenset[str] = frozenset(
    {"house3d_opened", "house3d_wet_window", "house3d_loft_rail", "house3d_mezzanine", "house3d_wall_capped",
     # Furnish, from a phone's room scan (2026-11-16): a piece sized to the scan's, and a room filled with the scan's guess.
     "house3d_scan_size", "house3d_scan_fill"}
    | {f"house3d_fallback:{k}" for k in HOUSE3D_FALLBACK_KINDS}
    | {f"house3d_gfx_off:{w}" for w in HOUSE3D_GFX_OFF}
    | {f"house3d_wall_draw:{k}" for k in ("high", "high_still", "high_capped", "low")}
    | {f"house3d_fallback_size:{b}" for b in HOUSE_SIZE_BANDS}
    | STAIR_USE_EVENTS
    | HOUSE3D_SHOW_EVENTS
    | {f"house3d_look:{k}" for k in HOUSE3D_LOOK_KINDS}
    | {f"house3d_rooms:{w}" for w in HOUSE3D_ROOM_WAYS}
    | {"house3d_room_set"}
    | HOUSE3D_FINISH_EVENTS
    | {f"house3d_walk:{w}" for w in HOUSE3D_WALK_WAYS}
    | HOUSE3D_ROBOT_EVENTS
    | HOUSE3D_COMPASS_EVENTS
    | HOUSE3D_BAR_EVENTS
    | HOUSE3D_NAME_EVENTS
    | {f"house3d_rest:{w}" for w in HOUSE3D_REST_WORDS}
)
# A placed temperature or humidity reading shown only because its sensor reported though its number held
# (2026-12-24, lights_panel.js; sensor_reports.py), once per page load: whether real houses' steady rooms keep their
# number. Never which sensor, room or reading.
READING_EVENTS: frozenset[str] = frozenset({"reading_reported:shown"})
# Its photo step (ws_house3d_photo.py), counted by the server once per photo
# sent: photo_read:ok, :no_ai_task (none chosen, gone, can't read pictures, or
# Home Assistant older than 2025.8), :bad_answer (nothing usable in the
# answer) or :error (the AI Task failed). Never the photo, the AI Task or the
# answer; and nothing while the 3D house is off (the command refuses first).
PHOTO_READ_OUTCOMES: tuple[str, ...] = ("ok", "no_ai_task", "bad_answer", "error")
# And (0.38.187) what each photo sent to the AI Task was of (photo_subject:
# furniture, tag, scanner or person) and how long the AI took to answer
# (photo_secs:<band>, answered or failed). Never the photo or the answer.
PHOTO_SUBJECTS: tuple[str, ...] = ("furniture", "tag", "scanner", "person", "floor")
PHOTO_SECS: tuple[str, ...] = ("lt5", "5_15", "15_45", "gt45")
# And (2026-10-31) how a furniture photo with no kind picked was read: the
# quick look named its kind and that kind's own read answered (photo_quick:ok),
# or the full first read had to run after all (photo_quick:fallback). Once per
# such photo; neither when a read failed outright (photo_read:error says so).
PHOTO_QUICK_OUTCOMES: tuple[str, ...] = ("ok", "fallback")
# Stairs read off a floor plan (ws_house3d_stairs.py, 0.38.188), once per plan
# sent: stair_read:found (one or more), :none, :bad_answer, :error or
# :no_ai_task. Never the plan, the answer or where the stairs are.
STAIR_READ_OUTCOMES: tuple[str, ...] = ("found", "none", "bad_answer", "error", "no_ai_task")
# And (2026-11-02, the plan sent at the model's own frame) how each box in an
# answer fared: stair_box:kept (became a stair), :dropped (not a staircase's
# size or shape) or :past_edge (out past the picture: the AI answered in
# another frame than the one sent, as Ollama's Qwen did before the fix).
STAIR_BOX_OUTCOMES: tuple[str, ...] = ("kept", "dropped", "past_edge")
PHOTO_EVENTS: frozenset[str] = frozenset(
    {f"photo_read:{k}" for k in PHOTO_READ_OUTCOMES} | {f"photo_subject:{k}" for k in PHOTO_SUBJECTS}
    | {f"photo_secs:{k}" for k in PHOTO_SECS} | {f"photo_quick:{k}" for k in PHOTO_QUICK_OUTCOMES})
# And (0.38.193) how long the AI took over each plan, in the photo bands.
STAIR_EVENTS: frozenset[str] = frozenset(
    {f"stair_read:{k}" for k in STAIR_READ_OUTCOMES} | {f"stair_secs:{k}" for k in PHOTO_SECS}
    | {f"stair_box:{k}" for k in STAIR_BOX_OUTCOMES})
# The Open edges tool (2026-11-02, Mapping → Edit → Signal walls, ws_fabric.py
# ws_fabric_open_edges_apply), once per use: open_edge:tap (a stretch tapped
# open), :all (Open all edges on a room), :replaced (a signal wall gave way to
# an open edge, the one use that changes positioning) or :removed (Remove open
# edges). And how many Open edges from before had the railing they showed
# made their own word, after a Save: rail_stamped:glass or :none (ws_fabric.py
# ws_fabric_rf_barrier_rails_stamp). Never which room, wall or where.
OPEN_EDGE_ACTIONS: tuple[str, ...] = ("tap", "all", "replaced", "removed")
OPEN_EDGE_EVENTS: frozenset[str] = frozenset(
    {f"open_edge:{k}" for k in OPEN_EDGE_ACTIONS} | {"rail_stamped:glass", "rail_stamped:none"})
# Add data via plans (plan_ai.py, experimental, 2026-11), counts only: how a
# session ended and why one was cut short; whether the AI was local and in
# which frame it answers; how many plans and reads, and how long each read
# took (the photo bands); each AI failure by reason; a session in which no
# plan's whole read answered, apart from one that found nothing, and why; a
# time budget that ran out inside the reads, and in which; what the second look
# did to a find (kept it, placed it, dropped it); what was suggested and what was
# already in the house, per kind; a find with no floor to climb from; each
# verdict given (it looks right, wrong, later; a railing hint that went with its
# stair), each one taken back, and why an item was marked wrong, per kind;
# positions held as coarse; corrections aimed at a hand-placed or an AI-placed
# stair; a stacked stairwell offered and taken; an item whose target changed
# since; each item kept as new or as a correction, and whether a correction was
# taken on a hand-placed or an AI-placed stair; a stair moved after it was
# accepted; whose side a railing kept has; how each commit ended; each undo, by
# kind, and what it left; for lights, each plan's answer to whether it draws
# fixtures, how many tiles a session read, a slow AI's tiles skipped, and a
# symbol with no placed light (outside the AI's failures). Never a plan, an
# answer, a name or a position.
PLAN_AI_SESSION: tuple[str, ...] = ("started", "done", "no_read", "cancelled", "failed", "out_of_time")
PLAN_AI_NO_READ: tuple[str, ...] = ("no_media", "no_picture", "unreachable", "timeout", "bad_answer")
PLAN_AI_BUDGET_CUT: tuple[str, ...] = ("whole", "crop", "railing", "tiles", "light_crop")
PLAN_AI_CANCEL_WHY: tuple[str, ...] = ("user", "switch_off", "house3d_off", "licence", "plan_gone", "plan_changed", "restart")
PLAN_AI_MODEL: tuple[str, ...] = ("local", "cloud", "unknown")
PLAN_AI_FRAME: tuple[str, ...] = ("probed", "named")
PLAN_AI_PLAN_BANDS: tuple[str, ...] = ("1", "2_3", "4_6", "gt6")
PLAN_AI_READ_BANDS: tuple[str, ...] = ("1_5", "6_15", "16_40", "gt40")
PLAN_AI_ERRORS: tuple[str, ...] = ("no_ai_task", "bad_answer", "timeout", "unreachable", "no_media", "no_picture", "budget", "suspect_frame")
PLAN_AI_KINDS: tuple[str, ...] = ("stairs", "railing", "light")
PLAN_AI_FIXTURES: tuple[str, ...] = ("yes", "no", "unsure")
PLAN_AI_TILE_BANDS: tuple[str, ...] = ("none", "1_9", "10_27", "gt27")
PLAN_AI_VERDICTS: tuple[str, ...] = ("failure", "later", "right")
PLAN_AI_FAILURE_WHY: tuple[str, ...] = ("wrong_place", "nothing_there", "already_here", "wrong_kind", "cant_tell")
PLAN_AI_HELD: tuple[str, ...] = ("frame", "eye")
PLAN_AI_CROP: tuple[str, ...] = ("kept", "placed", "dropped", "light_kept", "light_placed", "light_dropped")
PLAN_AI_KEPT: tuple[str, ...] = ("new", "correction")
PLAN_AI_COMMIT: tuple[str, ...] = ("done", "rev_mismatch", "already_committed", "changed_since", "not_open", "stair_first", "invalid",
                                   "backup_failed", "save_failed")
PLAN_AI_UNDO: tuple[str, ...] = ("batch", "put_back", "item_skipped", "stairs", "railing", "light", "already_undone", "save_failed")
PLAN_AI_EVENTS: frozenset[str] = frozenset(
    {f"plan_ai_session:{k}" for k in PLAN_AI_SESSION} | {f"plan_ai_cancel_why:{k}" for k in PLAN_AI_CANCEL_WHY}
    | {f"plan_ai_model:{k}" for k in PLAN_AI_MODEL} | {f"plan_ai_frame:{k}" for k in PLAN_AI_FRAME}
    | {f"plan_ai_plans:{k}" for k in PLAN_AI_PLAN_BANDS} | {f"plan_ai_reads:{k}" for k in PLAN_AI_READ_BANDS}
    | {f"plan_ai_read_secs:{k}" for k in PHOTO_SECS} | {f"plan_ai_error:{k}" for k in PLAN_AI_ERRORS}
    | {f"plan_ai_suggested:{k}" for k in PLAN_AI_KINDS} | {f"plan_ai_duplicate:{k}" for k in PLAN_AI_KINDS}
    | {f"plan_ai_verdict:{k}_{v}" for k in PLAN_AI_KINDS for v in PLAN_AI_VERDICTS}
    | {f"plan_ai_taken_back:{k}_{v}" for k in PLAN_AI_KINDS for v in PLAN_AI_VERDICTS}
    | {f"plan_ai_failure_why:{k}_{w}" for k in PLAN_AI_KINDS for w in PLAN_AI_FAILURE_WHY} | {f"plan_ai_held:{k}" for k in PLAN_AI_HELD}
    | {f"plan_ai_crop:{k}" for k in PLAN_AI_CROP} | {f"plan_ai_no_read:{k}" for k in PLAN_AI_NO_READ}
    | {f"plan_ai_budget_cut:{k}" for k in PLAN_AI_BUDGET_CUT}
    | {f"plan_ai_verdict:{k}_{v}" for k in PLAN_AI_KINDS for v in PLAN_AI_KEPT}
    | {f"plan_ai_commit:{k}" for k in PLAN_AI_COMMIT} | {f"plan_ai_undo:{k}" for k in PLAN_AI_UNDO}
    | {"plan_ai_verdict:railing_settled", "plan_ai_taken_back:railing_settled", "plan_ai_no_floor",
       "plan_ai_correction_target:hand", "plan_ai_correction_target:ai", "plan_ai_correction_taken:hand", "plan_ai_correction_taken:ai",
       "plan_ai_stacked:offered", "plan_ai_stacked:taken", "plan_ai_stale", "plan_ai_moved_after_accept:stairs",
       "plan_ai_rail_side:ai", "plan_ai_rail_side:own", "plan_ai_light_unmatched", "plan_ai_tiles_slow"}
    | {f"plan_ai_fixtures:{k}" for k in PLAN_AI_FIXTURES} | {f"plan_ai_tiles:{k}" for k in PLAN_AI_TILE_BANDS}
    | {f"plan_ai_missing_added:{k}" for k in PLAN_AI_KINDS})
# The AI credit tracker (ai_usage.py, experimental, 2026-11; every feature's
# AI reads): each read by what it was for and who makes the AI; each read that
# failed or was refused, by its one reason (ai_usage.STOP_REASONS, the stall
# watch); once, when a month has ended, its reads and its estimated Claude
# dollars in coarse bands (none: no priced model read); the warning's share
# chosen (or off) and each notice it gave. Never an AI Task, a model, an
# amount typed in, a price or an exact figure.
from .ai_usage import (CREDIT_MONTH_BANDS as _AI_CREDIT_BANDS, KINDS as _AI_KINDS,  # noqa: E402
                       MAKERS as _AI_MAKERS, READS_MONTH_BANDS as _AI_READS_BANDS,
                       STOP_REASONS as _AI_STOPS, WARN_EVENTS as _AI_WARN)
AI_USAGE_EVENTS: frozenset[str] = frozenset(
    {f"ai_reads_kind:{k}" for k in _AI_KINDS} | {f"ai_reads_maker:{k}" for k in _AI_MAKERS}
    | {f"ai_reads_fail:{k}" for k in _AI_STOPS} | {f"ai_reads_month:{k}" for k in _AI_READS_BANDS}
    | {f"ai_credit_month:{k}" for k in _AI_CREDIT_BANDS} | {f"ai_credit_warn:{k}" for k in _AI_WARN})
# Build from plans: advanced plan alignment (plan_ai.py's line-up; Claude,
# experimental, 2026-11; design PadspanResearch plan-build-design-2026-11.md
# section 10, Stage 1 here). Counts and closed words only: never a plan, a
# title, a room, a floor, an AI Task, a map id, a coordinate, a size, a credit
# amount or a price. The stall watch (section 14): every stop by its one named
# reason (plan_ai.STOPS), the stress signals and how long a person waited.
PLAN_BUILD_STAGE: tuple[str, ...] = ("s0", "s1", "s2")      # s0: the rooms helper's scale read (design ai-wizard J.4)
PLAN_BUILD_SETTING: tuple[str, ...] = ("shown", "on", "off")
PLAN_BUILD_UNLOCK: tuple[str, ...] = ("opus", "fable", "other", "not_anthropic", "below_opus_5_5", "unknown_model", "sources_disagree", "no_ai_task")
PLAN_BUILD_RUN: tuple[str, ...] = ("started", "finished", "needs_help", "resumed", "cancelled", "failed", "out_of_time", "no_credit", "abandoned",
                                   "read_again")
PLAN_BUILD_RUN_SECS: tuple[str, ...] = ("lt1m", "1_3m", "3_10m", "gt10m")
PLAN_BUILD_PLAN_BANDS: tuple[str, ...] = ("1", "2_3", "4_6", "gt6")
PLAN_BUILD_CREDIT: tuple[str, ...] = ("lt0_10", "0_10_0_50", "0_50_2", "gt2")
PLAN_BUILD_READ: tuple[str, ...] = ("plan", "dimension", "retry", "reused")
PLAN_BUILD_READ_S2: tuple[str, ...] = ("plan", "retry")          # Stage 2 reads each plan whole, twice: no dimension crops, nothing reused
PLAN_BUILD_READ_FAIL: tuple[str, ...] = ("timeout", "refusal", "bad_answer", "unreachable", "no_credit", "no_media", "suspect_frame", "backup_used")
PLAN_BUILD_ANCHOR: tuple[str, ...] = ("gauge", "evidence", "none")
PLAN_BUILD_DIMS: tuple[str, ...] = ("agree", "disagree", "single", "none", "parse_mismatch")
PLAN_BUILD_FIT: tuple[str, ...] = ("lt70", "70_85", "85_95", "ge95", "ratio_disagree")
PLAN_BUILD_SEED: tuple[str, ...] = ("stairs", "search", "taps")
PLAN_BUILD_FIT_SECS: tuple[str, ...] = ("lt5", "5_20", "20_60", "capped")
PLAN_BUILD_PCT: tuple[str, ...] = ("lt1", "1_3", "3_10", "gt10")
# Stage 1a counts what it shows and the verdicts it takes; Stage 1b what is
# accepted (one by one or as a group), refiled by hand, undone, and how a save
# went (its checks, the calibration preflight, a save healed after a restart).
PLAN_BUILD_REFILE: tuple[str, ...] = ("suggested", "by_hand", "refused_drawn", "accepted", "wrong", "undone")
PLAN_BUILD_HELP: tuple[str, ...] = ("dimension_shown", "dimension_yes", "dimension_typed", "dimension_skipped", "taps_shown", "taps_done",
                                    "taps_skipped", "gave_up")
PLAN_BUILD_ITEM_KINDS: tuple[str, ...] = ("place", "refile", "anchor_scale", "room", "space", "door", "window", "stairs")
PLAN_BUILD_ITEM: tuple[str, ...] = ("shown", "accepted", "accepted_group", "not_now", "wrong", "undone", "stale", "maybe")
PLAN_BUILD_WRONG: tuple[str, ...] = ("wrong_match", "wrong_scale", "wrong_floor", "cant_tell")
PLAN_BUILD_M: tuple[str, ...] = ("lt0_3", "0_3_1", "1_3", "gt3")
PLAN_BUILD_FLAGS: tuple[str, ...] = ("calibration", "device", "room_trace")
PLAN_BUILD_STOPS: tuple[str, ...] = ("locked", "unreachable", "no_credit", "out_of_time", "no_media", "help_unanswered", "help_limit",
                                     "refile_refused", "measured_plan_protected", "anchor_error", "no_anchor", "no_metre_scale", "not_placed",
                                     "fit_rejected", "cancelled", "abandoned", "group_refused", "preflight_blocked", "backup_failed", "undo_failed",
                                     "changed_while_saving", "floor_gone", "plan_changed", "ai_changed", "restart", "bad_answer", "refusal", "error", "anchor_after_fit", "save_stands", "undo_stands", "room_gate",
                                     "rooms_changed", "name_taken")
PLAN_BUILD_SHOWN_ACCEPTED: tuple[str, ...] = ("shown", "accepted")
PLAN_BUILD_COMMIT: tuple[str, ...] = ("done", "changed_since", "points_out_of_range", "measured_plan_protected", "refile_refused", "group_refused",
                                      "backup_failed", "save_failed", "rolled_back", "anchor_after_fit")
PLAN_BUILD_PREFLIGHT: tuple[str, ...] = ("checked", "blocked")
PLAN_BUILD_UNDO: tuple[str, ...] = ("session", "item_skipped", "failed")
PLAN_BUILD_SETTLED: tuple[str, ...] = ("finished", "put_back", "stood")
PLAN_BUILD_STRESS: tuple[str, ...] = ("repeat", "help_over", "resumes", "quick_abandon")
PLAN_BUILD_WAIT: tuple[str, ...] = ("lt1m", "1_10m", "10_60m", "gt1h")
# Stage 2 (rooms, doors, windows and stairs read together; design section 5):
# the rooms gate on the calibration spots, whether a room's two reads agreed
# (or its parts didn't join), and
# what the person merged. Its items use plan_build_item's kinds above.
PLAN_BUILD_HELDOUT: tuple[str, ...] = ("up", "same", "down", "unscored")
PLAN_BUILD_AGREE: tuple[str, ...] = ("ready", "differ", "apart", "spots_out", "two_of_three", "three_differ")
PLAN_BUILD_MERGE: tuple[str, ...] = ("into_room", "together", "new_room", "separated")
PLAN_BUILD_EVENTS: frozenset[str] = frozenset(
    {f"plan_build_setting:{k}" for k in PLAN_BUILD_SETTING} | {f"plan_build_unlock:{k}" for k in PLAN_BUILD_UNLOCK}
    | {f"plan_build_run:{s}_{k}" for s in PLAN_BUILD_STAGE for k in PLAN_BUILD_RUN}
    | {f"plan_build_run_secs:{s}_{k}" for s in PLAN_BUILD_STAGE for k in PLAN_BUILD_RUN_SECS}
    | {f"plan_build_plans:{k}" for k in PLAN_BUILD_PLAN_BANDS}
    | {f"plan_build_credit_run:{s}_{k}" for s in PLAN_BUILD_STAGE for k in PLAN_BUILD_CREDIT}
    | {f"plan_build_read:{s}_{k}" for s in ("s0", "s1") for k in PLAN_BUILD_READ} | {f"plan_build_read:s2_{k}" for k in PLAN_BUILD_READ_S2}
    | {f"plan_build_read_fail:{s}_{k}" for s in PLAN_BUILD_STAGE for k in PLAN_BUILD_READ_FAIL}
    | {f"plan_build_read_secs:{k}" for k in PHOTO_SECS}
    | {f"plan_build_anchor:{k}" for k in PLAN_BUILD_ANCHOR} | {f"plan_build_dims:{k}" for k in PLAN_BUILD_DIMS}
    | {f"plan_build_fit:{k}" for k in PLAN_BUILD_FIT} | {f"plan_build_seed:{k}" for k in PLAN_BUILD_SEED}
    | {f"plan_build_fit_secs:{k}" for k in PLAN_BUILD_FIT_SECS} | {f"plan_build_shape_err:{k}" for k in PLAN_BUILD_PCT}
    | {f"plan_build_refile:{k}" for k in PLAN_BUILD_REFILE} | {f"plan_build_help:{k}" for k in PLAN_BUILD_HELP}
    | {f"plan_build_item:{i}_{k}" for i in PLAN_BUILD_ITEM_KINDS for k in PLAN_BUILD_ITEM}
    | {f"plan_build_wrong_why:{k}" for k in PLAN_BUILD_WRONG}
    | {f"plan_build_move:{s}_{k}" for s in PLAN_BUILD_SHOWN_ACCEPTED for k in PLAN_BUILD_M}
    | {f"plan_build_scale_change:{s}_{k}" for s in PLAN_BUILD_SHOWN_ACCEPTED for k in PLAN_BUILD_PCT}
    | {f"plan_build_commit:{k}" for k in PLAN_BUILD_COMMIT} | {f"plan_build_preflight:{k}" for k in PLAN_BUILD_PREFLIGHT}
    | {f"plan_build_undo:{k}" for k in PLAN_BUILD_UNDO} | {f"plan_build_settled:{k}" for k in PLAN_BUILD_SETTLED}
    | {f"plan_build_flags:{k}" for k in PLAN_BUILD_FLAGS} | {f"plan_build_flag_move:{k}" for k in PLAN_BUILD_M}
    | {f"plan_build_stop:{k}" for k in PLAN_BUILD_STOPS} | {f"plan_build_stress:{k}" for k in PLAN_BUILD_STRESS}
    | {f"plan_build_wait:{k}" for k in PLAN_BUILD_WAIT}
    | {f"plan_build_heldout:{k}" for k in PLAN_BUILD_HELDOUT} | {f"plan_build_agree:{k}" for k in PLAN_BUILD_AGREE}
    | {f"plan_build_merge:{k}" for k in PLAN_BUILD_MERGE})
# The Plans tool's walls the server never saw (views/live_aboard_plans.js,
# design ai-wizard J.6): the tool opened, each tab chosen, a floor picked in
# Line up (s1) or Rooms from plans (s2), and the stops the panel shows by
# itself: Rooms from plans on a floor with no plan placed, Line up with no
# floor that has a plan, and no tabs because Claude isn't unlocked or the
# Build from plans switch is off. And the next actions those walls offer,
# tapped: Measure a plan in Mapping, the rooms helper, Settings → AI. Counts
# only, never a floor or a plan.
PLANS_TOOL_TABS: tuple[str, ...] = ("add", "lineup", "rooms")
PLANS_TOOL_STOPS_UI: tuple[str, ...] = ("s2_not_placed", "s1_no_plans", "no_tabs_locked", "no_tabs_off")
PLANS_TOOL_GO: tuple[str, ...] = ("measure", "helper", "settings")
PLANS_TOOL_EVENTS: frozenset[str] = frozenset(
    {"plans_tool:opened"} | {f"plans_tab:{k}" for k in PLANS_TOOL_TABS} | {f"plans_floor:{s}" for s in ("s1", "s2")}
    | {f"plan_build_stop_ui:{k}" for k in PLANS_TOOL_STOPS_UI} | {f"plans_tool_go:{k}" for k in PLANS_TOOL_GO})
# Let Claude draw your rooms (ai_wizard.py, views/ai_wizard.js; design
# ai-wizard J.2, J.3, J.5): where it was offered and opened, each step
# reached and the step it was left at, how it ended, why a read or a save
# stopped, whether Claude was ready (and what the person did about it), the
# links tapped, the switches turned on, and per save how many rooms were
# offered and saved, where each saved room's name came from and how many of
# the floor's Home Assistant areas no room took. Counts only: never a name,
# a plan, a room, a floor or an amount.
AI_WIZARD_SURFACES: tuple[str, ...] = ("overview", "getting_started", "setup", "maps_wizard", "plans_tool")
AI_WIZARD_STEPS: tuple[str, ...] = ("intro", "trial", "connect", "consent", "scale_read", "scale_check", "scale_guided",
                                    "floor_pick", "rooms_read", "rooms_check", "saved", "next_floor", "handoff")
AI_WIZARD_OUTCOMES: tuple[str, ...] = ("finished", "dismissed", "snoozed", "came_back", "undone", "area_created", "area_failed",
                                       "with_rooms", "after_undo", "edits_back", "zoomed",
                                       "struggled_later", "struggled_left",   # the pull surfaces' trigger first met (2026-11-12)
                                       "undo_from_setup", "undo_from_settings", "undo_next_again", "undo_next_by_hand")   # the later undo, what next
AI_WIZARD_FAILS: tuple[str, ...] = ("no_credit", "unreachable", "out_of_time", "bad_answer", "refusal", "no_media", "daily_cap",
                                    "backup_failed", "changed_since")
AI_WIZARD_AI: tuple[str, ...] = ("no_ai_task", "not_anthropic", "below_opus_5_5", "unknown_model", "sources_disagree",
                                 "available_unchosen", "ok", "chosen", "check_again", "became_ok")
AI_WIZARD_LINKS: tuple[str, ...] = ("guide", "console", "ha_add", "ha_anthropic", "ha_areas")
# The one tiny read before anything is measured (ai_wizard.ws_ai_wizard_check_claude, 2026-11-12): how it ended.
AI_WIZARD_CHECK: tuple[str, ...] = ("ok", "no_credit", "unreachable", "no_media", "error", "not_ready")
# "The scale looks wrong" on the check list (ai_wizard.scale_signs, 2026-11-12): shown (and which signs), what the person
# did (checked it, said it is right, sent to Mapping's Measure because things in metres sit on it), the rooms redrawn.
AI_WIZARD_SCALE_NOTICE: tuple[str, ...] = ("shown", "checked", "dismissed", "elsewhere", "reprojected")
AI_WIZARD_SCALE_SIGNS: tuple[str, ...] = ("rooms", "printed")
ROOMS_BANDS: tuple[str, ...] = ("0", "1", "2_3", "4_6", "7_12", "gt12")
NAME_SOURCES: tuple[str, ...] = ("area_exact", "area_abbrev", "printed", "typed", "picked_area")
# The plan's scale (pieces 3 and 4, design J.4): the path its scale took (a
# printed dimension Claude read, double-checked across and down or not, none
# found, one guided measurement, or set already), how each save ended (the data-safety
# stops are plan_ai_write.SCALE_STOPS), how its undo ended, and a later hand
# Measure of a plan the helper scaled, by how far it moved the scale. Of
# Claude's reading: what the person did (yes, a number corrected, measured
# themselves instead, looked at a reading not double-checked), how far a corrected number was from Claude's, how many
# directions were read and how far across and down disagreed (PLAN_BUILD_PCT).
SCALE_PATHS: tuple[str, ...] = ("printed_checked", "printed_unchecked", "none_found", "guided", "already_set", "reused")
SCALE_CHECK: tuple[str, ...] = ("yes", "corrected", "guided_instead", "looked")
SCALE_AXES: tuple[str, ...] = ("two", "one", "none")
SCALE_SAVE: tuple[str, ...] = ("done", "already_placed", "points_on_plan", "plan_changed", "no_picture_size", "backup_failed", "floor_unknown")
SCALE_UNDO: tuple[str, ...] = ("done", "changed_since", "failed")
# The scale step, measure first (owner, 2026-11-12): the way the saved scale was made (the person's own line, or
# Claude's double-checked reading put down by Use it), and each time the person asked Claude to look (a paid read).
SCALE_TAKEN: tuple[str, ...] = ("measured", "used_reading", "asked_claude")
AI_WIZARD_EVENTS: frozenset[str] = frozenset(
    {f"ai_wizard_{w}:{s}" for w in ("offered", "opened") for s in AI_WIZARD_SURFACES}
    | {f"ai_wizard_{w}:{s}" for w in ("step", "left") for s in AI_WIZARD_STEPS}
    | {f"ai_wizard:{k}" for k in AI_WIZARD_OUTCOMES} | {f"ai_wizard_fail:{k}" for k in AI_WIZARD_FAILS}
    | {f"ai_wizard_ai:{k}" for k in AI_WIZARD_AI} | {f"ai_wizard_link:{k}" for k in AI_WIZARD_LINKS} | {"ai_wizard_switch:on"}
    | {f"ai_wizard_check:{k}" for k in AI_WIZARD_CHECK}
    | {f"ai_wizard_scale_notice:{k}" for k in AI_WIZARD_SCALE_NOTICE} | {f"ai_wizard_scale_sign:{k}" for k in AI_WIZARD_SCALE_SIGNS}
    | {f"plan_build_rooms_{w}:{b}" for w in ("offered", "saved") for b in ROOMS_BANDS}
    | {f"plan_build_name:{k}" for k in NAME_SOURCES} | {f"plan_build_unmatched_areas:{b}" for b in ROOMS_BANDS}
    | {f"plan_build_scale:{k}" for k in SCALE_PATHS} | {f"plan_build_scale_save:{k}" for k in SCALE_SAVE}
    | {f"plan_build_scale_undo:{k}" for k in SCALE_UNDO} | {f"plan_build_scale_remeasured:{k}" for k in PLAN_BUILD_PCT}
    | {f"plan_build_scale_check:{k}" for k in SCALE_CHECK} | {f"plan_build_scale_axes:{k}" for k in SCALE_AXES}
    | {f"plan_build_scale_taken:{k}" for k in SCALE_TAKEN}
    | {f"plan_build_scale_{w}:{k}" for w in ("fix", "stretch") for k in PLAN_BUILD_PCT})


def rooms_band(n: int) -> str:
    """ROOMS_BANDS for a count of rooms."""
    return "0" if n <= 0 else "1" if n == 1 else "2_3" if n <= 3 else "4_6" if n <= 6 else "7_12" if n <= 12 else "gt12"


# The Overview's accuracy tips (setup_checks.py, 0.38.193): each one shown,
# opened (gone to its fix) or hidden, and the whole card hidden. Whether the
# nudges move the three setup steps most homes skip.
TIP_IDS: tuple[str, ...] = ("floor_heights", "receiver_heights", "scale", "plan_shape")
TIP_EVENTS: frozenset[str] = frozenset(
    {f"tip_{a}:{t}" for a in ("shown", "opened", "hidden") for t in TIP_IDS} | {"tip_hidden:all"})
# Feature tips (views/tips.js, 2026-11-26; their ids are tips.IDS, none of them an accuracy tip's): a tip shown (once,
# ever), its Show me, its Not now, its ✕ (dismissed), "No more tips" (tips_off), and its feature used within 7 days of
# it being shown (tip_used_after). Whether tips lead anyone to a feature they had and didn't use. Counts only.
FEATURE_TIP_WORDS: tuple[str, ...] = ("shown", "go", "not_now", "dismiss", "used_after")
FEATURE_TIP_EVENTS: frozenset[str] = frozenset(
    {f"tip_{w}:{t}" for w in FEATURE_TIP_WORDS for t in _tips.IDS} | {"tips_off"})
# Calibration → Results (views/calibration_results.js, 2026-10-30): each
# opening of the tab, and which button was used: the next best thing to do
# (by its kind) or Guided calibration. Whether opening on results gets
# people to the step that helps. Kinds only, never a room.
CAL_RESULTS_ACTIONS: tuple[str, ...] = (
    "scale", "start", "receiver_heights", "floor_heights", "compute",
    "room_empty", "room_weak", "stale", "matrix", "guided")
CAL_RESULTS_EVENTS: frozenset[str] = frozenset(
    {f"cal_results_action:{k}" for k in CAL_RESULTS_ACTIONS} | {"cal_results_opened"})
# Calibration → Radio verifier (views/radio_verifier.js, 2026-12-21): each check's verdict (verified, double verified,
# another receiver louder, too few readings, deaf, the phone heard by no receiver, too close to call, and a wrong radio
# at the dot by its case: two receivers' dots swapped, the other's dot elsewhere, the other not on this floor's plan),
# a receiver disabled or re-enabled there, a nudge saved, a bigger move made through receiver placement, a check
# removed, two dots swapped, a dot moved or a receiver placed where the phone found it, a receiver taken off the plan
# where another's dot was moved onto its own, and an Undo of any of them. Whether checking receivers one by one finds
# misplaced, swapped and deaf ones. Counts only, never a receiver.
RADIO_VERIFY_ACTIONS: tuple[str, ...] = (
    "verified", "double", "louder", "few", "deaf", "unheard", "too_close", "wrong_radio_swapped", "wrong_radio_misplaced",
    "wrong_radio_unplaced", "disabled", "reenabled", "nudged", "moved", "check_removed", "swapped", "moved_here",
    "placed_here", "taken_off", "undone")
RADIO_VERIFY_EVENTS: frozenset[str] = frozenset(f"radio_verify:{k}" for k in RADIO_VERIFY_ACTIONS)
# The guided Setup (views/setup.js): each step reached (once per page), each
# step skipped, and the whole sequence finished (once per install, only by a
# house that used it). Where people stop, beside the two wizards' own funnels.
from .setup_checks import SETUP_STEPS  # noqa: E402
SETUP_NEXT: tuple[str, ...] = ("rooms", "floors", "receivers", "phone", "calibration")
SETUP_EVENTS: frozenset[str] = frozenset(
    {f"setup_{a}:{s}" for a in ("step", "skip") for s in SETUP_STEPS} | {"setup_done"}
    # "Put my receivers in their rooms" (ws_fabric.ws_receivers_to_rooms, 2026-11-12): pressed, how many it placed, undone.
    | {f"setup_receivers_rooms:{k}" for k in ("pressed", "undone")} | {f"setup_receivers_placed:{b}" for b in ROOMS_BANDS}
    # The "Next: …" buttons that lead a step on to the next in the product's order (2026-11-13): which was pressed.
    | {f"setup_next:{s}" for s in SETUP_NEXT})
# "Set this plan's scale now" right after Mapping → Upload (views/scale_nudge.js): shown, saved with one length or
# two, put off with Later, and the quiet "No scale yet" line's Measure (Mapping → Library, Setup) pressed. Since
# 2026-11-13 the same screen is every plan's first scale: at Save, which door it came through (via_<door>,
# scale_nudge.DOORS: after an upload, Setup, Getting started, the Setup Wizard, a "No scale yet" line, the Plans tool,
# 3D Stack).
SCALE_NUDGE_DOORS: tuple[str, ...] = ("upload", "setup", "getting_started", "wizard", "reminder", "plans", "stack")
# 2026-11-15: how far a person got on the screen, each once a page per plan: the first end tapped, both ends down, a
# length typed, a Save refused.
SCALE_NUDGE_STEPS: tuple[str, ...] = ("first_end", "both_ends", "typed", "refused")
# 2026-11-16: "This picture isn't to scale" pressed, and a scale saved with each direction its own (a sketch).
SCALE_NUDGE_SKETCH: tuple[str, ...] = ("not_to_scale", "per_axis")
SCALE_NUDGE_WORDS: tuple[str, ...] = (("shown", "measured_one", "measured_two", "later", "reminder_measure") + SCALE_NUDGE_STEPS + SCALE_NUDGE_SKETCH
                                      + tuple(f"via_{d}" for d in SCALE_NUDGE_DOORS))
SCALE_NUDGE_EVENTS: frozenset[str] = frozenset(f"scale_nudge:{k}" for k in SCALE_NUDGE_WORDS)
# Mapping → Upload (views/maps.js _upload, 2026-11-15): a picture picked, Upload pressed with none, and what came of
# an upload. Never the picture, its name or its size.
# 2026-11-16: "sketch": a picture uploaded with "my own sketch, not to scale" ticked.
PLAN_UPLOAD_WORDS: tuple[str, ...] = ("picked", "no_file", "ok", "bad_picture", "too_large", "failed", "sketch", "pdf", "bad_pdf")
PLAN_UPLOAD_EVENTS: frozenset[str] = frozenset(f"plan_upload:{k}" for k in PLAN_UPLOAD_WORDS)
# "No floor plan? Ways to get one" (views/rough_plan.js, 2026-11-16): the list opened, each way opened (a drawing they
# have, a LiDAR room scan, the robot's map, their own sketch, a blank floor), the phone's walk-through started, and
# what came of a scan or a blank floor. Words only: never the file, a size or a name.
ROUGH_PLAN_WORDS: tuple[str, ...] = ("opened", "have", "scan", "vacuum", "sketch", "blank", "walk", "sketch_upload",
                                     "scan_made", "scan_refused", "blank_made", "blank_refused")
# Owner, 2026-11-16: "no maps means not purchasing", so how each way to a plan goes is told in full. The button shown
# on an upload screen (the base every count above is a share of); the walk-through opened from its address, each of
# its screens reached, closed before the end, finished, and gone round again for another floor; why a scan was refused
# (too large, not openable, opened but no room scan in it, nothing to draw); and of a scan that was read: the file's
# kind, how many walls it had as a band, whether the phone named its rooms, and whether it was given from a phone.
# 2026-12-13: its first screen named the signed-in person's own iPhone or iPad (ws_my_apple_devices): one with LiDAR, one
# known to have none, one PadSpan can't tell; and "Other ways to get a plan" pressed from it.
# 2026-12-18: on an iPhone or iPad whose person has one with LiDAR, "Scan this room with your iPhone" shown first (once a
# page) and pressed; and the walk-through picked up on its file screen when PadSpan was opened again after the scan.
# 2026-12-20: a scan refused for a plan file with no unit (a DXF, or an Easy Floorplan card with no doors: its step has
# no width to type), apart from one that won't open; "Which room is it?" answered, and a room refused (not drawn on
# that floor any more). "Which room is this?" asked after the file was picked (the scan's label pointed to the
# floor's rooms, or two rooms fit about as well: scan_room_tie). A room picked for a scan of several rooms refused
# (scan_refused_rooms); a scan put into the room picked for it (scan_placed_picked, apart from autoplace's own). The
# room picked and a unit read on a press are counted once a scan, when it is made.
ROUGH_PLAN_WALK: tuple[str, ...] = ("seen", "walk_link", "walk_2", "walk_3", "walk_4", "walk_5", "walk_6", "walk_closed", "walk_done", "walk_again",
                                    "walk_lidar_yes", "walk_lidar_no", "walk_lidar_unknown", "walk_other_ways",
                                    "phone_first", "phone_first_go", "walk_resumed")
# 2026-12-21: rooms picked for one scan that don't touch, refused (scan_refused_apart).
ROUGH_PLAN_SCAN: tuple[str, ...] = ("scan_refused_size", "scan_refused_unreadable", "scan_refused_not_scan", "scan_refused_empty", "scan_refused_no_unit", "scan_refused_room", "scan_refused_rooms",
                                    "scan_refused_apart",
                                    "scan_usdz", "scan_json", "scan_dxf", "scan_room_picked", "scan_room_asked", "scan_room_tie", "scan_unit_slip", "scan_unit_fixed", "scan_walls_1_4", "scan_walls_5_12", "scan_walls_13_30", "scan_walls_gt30",
                                    "scan_named", "scan_phone", "scan_snap", "scan_room_used",
                                    # Autoplace: put on the room it fits (its outline fitting both ways round or one), or
                                    # not placed; and a drawn room over a tenth off the scan's measured size.
                                    "scan_placed", "scan_placed_both", "scan_placed_picked", "scan_unplaced", "scan_size_differs")
# "Import a plan from another app" (views/rough_plan.js, plan_file_import.py; owner, 2026-11-23): the way opened, a
# plan drawn from a file and which kind (Easy Floorplan, DXF, Floorplanner), its scale taken from its doors, something
# left out of it, a file with several floors asked about, one refused and why (too large, no unit and no width typed,
# not a plan file it knows, nothing to draw), and a room given the outline the file names after it. Words only: never
# the file, its name, its rooms or a size. And Spatial Context's layout read from Home Assistant (2026-12-22).
ROUGH_PLAN_FILE: tuple[str, ...] = ("file", "file_made", "file_easy_floorplan", "file_dxf", "file_floorplanner", "file_doors_scale",
                                    "file_skipped", "file_levels", "file_refused", "file_refused_size", "file_refused_need_size",
                                    "file_refused_unreadable", "file_refused_empty", "file_room_named",
                                    # 2026-12-20: a DXF that looked drawn in feet or inches (plan_file_import.unit_slip), and
                                    # read so on the person's press (the scan step's scan_unit_slip and scan_unit_fixed too).
                                    "file_unit_slip", "file_unit_fixed",
                                    # 2026-12-22 (#108): Read it from Spatial Context pressed, Spatial Context that couldn't be
                                    # read or had no floor traced, and a plan drawn from its layout.
                                    "file_sc", "file_sc_failed", "file_spatial_context")
# Carry-along (views/plan_carry.js, plan_carry.py; 2026-11-16): a moved plan's line shown, its list opened, what was
# ticked moved (and which kinds), left where it was, or a move refused (no backup). Words only.
# 2026-12-20, the server's (plan_carry.carry_apply): a move made while a receiver pinned on the plan was held back, standing
# in no room traced on it where another plan of the floor reaches it (held_back_receivers), once a move.
PLAN_CARRY_WORDS: tuple[str, ...] = ("offered", "opened", "moved", "dismissed", "refused", "moved_rooms", "moved_receivers", "moved_points", "moved_devices", "moved_walls", "moved_beacons", "moved_zones",
                                     "held_back_receivers")
PLAN_CARRY_EVENTS: frozenset[str] = frozenset(f"plan_carry:{k}" for k in PLAN_CARRY_WORDS)
# A room scan corrects its floor's plan (scan_correct.py; views/scan_correct.js, scan_lineup.js, scan_rooms.js; owner,
# 2026-12-20: "Make sure opt in has info on these new features to track there use and success"). Words and bands only:
# never a room, a plan, a size in metres or an id.
# The panel's (SCAN_CORRECT_JS, views/scan_correct.js TELL, the same words), each once per check opened: the check shown
# (previewed); "which way round" asked, and picked as laid or turned; a warning shown and a refusal said, each by its code;
# a later scan's check of a correction, agreeing or not; the line-up by hand opened, by its way (overlay, tie points) and
# the map it is lined up with (plan, robovac, scan); a check-only tie point; the robovac's map mirrored; a room unticked
# where several say the plan's size. And the "size looks wrong" note shown (once a plan a page) and Hide pressed.
# 2026-12-21: refused for a scan with no room outline (no_outline: lined up by hand instead); a plan unticked in a whole
# floor's correction (plan_unticked).
SCAN_CORRECT_WARNINGS: tuple[str, ...] = ("poor_match", "stretch", "not_this_room")
SCAN_CORRECT_REFUSALS: tuple[str, ...] = ("not_loaded", "not_ready", "not_scan", "not_the_room", "no_room", "no_plan", "no_scale", "measured", "no_fit", "size",
                                          "hand", "hand_size", "hand_empty", "no_map", "close", "no_rooms_used", "which_way", "already",
                                          "pick_outline", "backup_failed", "failed", "no_outline")
SCAN_CORRECT_JS: tuple[str, ...] = ("previewed", "way_asked", "way_as_is", "way_turned", *(f"warning_{c}" for c in SCAN_CORRECT_WARNINGS),
                                    *(f"refused_{c}" for c in SCAN_CORRECT_REFUSALS), "check_agrees", "check_differs", "note_shown", "note_hidden",
                                    "hand_opened", "hand_overlay", "hand_points", "hand_with_plan", "hand_with_robovac", "hand_with_scan",
                                    "check_point", "mirror", "room_unticked", "plan_unticked")
# The server's (scan_correct.report_words), on each correction made: how (the automatic fit, tie points, an overlay, or
# the scan alone placed on a measured map), a warning accepted ("Correct it anyway", by its code), the room picked at
# upload used (pick_several: rooms picked together, 2026-12-21; plans_each / plans_together: a whole floor's correction,
# its plans each by its own rooms or together), several rooms together, and in bands: the rooms the fit learnt from, how far off the plan was (its overall
# size and its stretch), how much of the traced room the scan matched, and the worst tie point's miss. On each Undo: done,
# done within a day of its correction (a failure signal), or refused because the plan was moved or measured since.
SCAN_CORRECT_BANDS: dict[str, tuple[str, ...]] = {
    "rooms": ("1", "2", "3up"),                       # rooms the automatic fit learnt from
    "size": ("lt5", "5_15", "15_30", "gt30"),         # how far off the plan's overall size was, %
    "stretch": ("lt3", "3_10", "gt10"),               # how far off its proportions were, %
    "match": ("lt85", "85_95", "gt95"),               # how much of the traced room the scan shared, %
    "miss": ("lt10", "10_30", "gt30"),                # the worst tie point's miss, cm
}
SCAN_CORRECT_SERVER: tuple[str, ...] = ("applied_fit", "applied_points", "applied_overlay", "placed", *(f"anyway_{c}" for c in SCAN_CORRECT_WARNINGS),
                                        "pick_used", "pick_several", "plans_each", "plans_together", "rooms_joint", *(f"{k}_{b}" for k, bands in SCAN_CORRECT_BANDS.items() for b in bands),
                                        "undone", "undone_within_day", "undo_refused")
SCAN_CORRECT_WORDS: tuple[str, ...] = SCAN_CORRECT_JS + SCAN_CORRECT_SERVER
SCAN_CORRECT_EVENTS: frozenset[str] = frozenset(f"scan_correct:{w}" for w in SCAN_CORRECT_WORDS)
# The 3D furniture a scan brought as guessed boxes (a DXF's pieces, their kind and height guessed from the footprint:
# ws_house3d_import.guess_scan_furniture; counted by ws_maps.ws_maps_scan_create when the scan is saved): a scan that
# brought some (scan_guess:scan), and each box by the kind guessed (any piece of a bed's or a sofa's size that shows
# neither, "other"). And whether the guesses held (2026-12-22; ws_house3d.ws_house3d_edit, by
# ws_house3d_import.scan_guess_saved): each box Furnish's "Place the scan's guess" put in the 3D house, at the Save
# that kept it (placed), and later, while still as guessed, changed in kind or size (changed) or removed (removed):
# placed once a box, and changed or removed at most once a box, never both (a box counted changed is marked so in the
# file). Counts only, never where or what size.
SCAN_GUESS_KINDS: tuple[str, ...] = ("bed", "table", "chair", "storage", "sofa", "other")
SCAN_GUESS_LATER: tuple[str, ...] = ("placed", "changed", "removed")
SCAN_GUESS_EVENTS: frozenset[str] = frozenset({"scan_guess:scan"} | {f"scan_guess:{k}" for k in SCAN_GUESS_KINDS + SCAN_GUESS_LATER})
# A scan's room read from its walls (plan_file_import._outline; 2026-12-21, an open-plan living room and kitchen in one
# scan; counted by ws_maps.ws_maps_scan_create when the scan is saved): closed across open passages (once a scan, and
# each passage: gaps), or left open and why (a gap wider than a doorway, more walls outside it than a room's, no ring at
# all);
# several rooms picked for one scan ("This scan covers: ..."), or found together by autoplace. Counts only.
# A whole floor's scan (its rooms traced on several plans of the floor, picked or found): whole_floor.
SCAN_OUTLINE_WORDS: tuple[str, ...] = ("closed_across", "gaps", "open_gap", "open_stray", "open_walls", "picked_several",
                                       "placed_several", "whole_floor")
SCAN_OUTLINE_EVENTS: frozenset[str] = frozenset(f"scan_outline:{w}" for w in SCAN_OUTLINE_WORDS)
# Lofts a room scan shows (scan_lofts.py, 2026-12-21): at the upload, a scanning app's Full Dataset ZIP read (its
# room.json), the lofts found in bands, a hint with none, or heights read showing neither (nothing_found); on the card,
# each Keep and Not a loft with how sure the finder was, a Keep refused by its code, and each Undo of a Keep. Counts
# only, never a height, a room or a size.
SCAN_LOFTS_WORDS: tuple[str, ...] = ("dataset", "found_1", "found_2", "found_3up", "hint", "nothing_found", "kept", "kept_high", "kept_medium",
                                     "not_a_loft", "not_a_loft_high", "not_a_loft_medium", "undone", "refused_not_lined_up",
                                     "refused_no_floor", "refused_name", "refused_backup_failed", "refused_failed")
SCAN_LOFTS_EVENTS: frozenset[str] = frozenset(f"scan_lofts:{w}" for w in SCAN_LOFTS_WORDS)
# More of each RoomPlan file read (the RoomPlan reader's _storeys and _curve_arcs, 2026-12-21; counted by ws_maps.ws_maps_scan_create):
# a scan of several storeys asked which storey the floor is, a storey drawn (picked by the person, or linked by the same
# file drawn on another floor before), its other storeys matched to floors of the house; each curved wall drawn as its
# arc, or left its chord; a scanned room whose label names rooms of the floor, and its outline taken by that label
# (views/rough_plan.js). Counts only, never a storey's name, a height or a room.
SCAN_STOREY_WORDS: tuple[str, ...] = ("asked", "drawn", "picked", "linked", "others_matched", "curve_arc", "curve_chord", "labels_named",
                                      "label_used")
SCAN_STOREY_EVENTS: frozenset[str] = frozenset(f"scan_storey:{w}" for w in SCAN_STOREY_WORDS)
# Stairs a room scan shows (scan_stairs.py, 2026-12-21): a scan with stairs; each Keep (a stairs piece in the 3D house),
# Not stairs and Undo; a Keep refused by its code. Counts only.
SCAN_STAIRS_WORDS: tuple[str, ...] = ("found", "kept", "not_stairs", "undone", "refused_not_lined_up", "refused_no_floor", "refused_off",
                                      "refused_not_allowed", "refused_already", "refused_backup_failed", "refused_failed")
SCAN_STAIRS_EVENTS: frozenset[str] = frozenset(f"scan_stairs:{w}" for w in SCAN_STAIRS_WORDS)
# Scan history (scan_history.py, 2026-12-21, decision D): a scan's record kept; a later scan of a place (a room, an
# area, a floor), how many scans the place then has (bands), one capture exported twice, what kinds of detail it added
# (walls, wall tops, openings, stairs, furniture, floor surfaces, lofts the scans show together); the place's card
# opened, the scan lined up on the known walls or not, changes shown, each answered (accepted, kept, asked again); a scan
# left out or put back; a later scan left out of its place because it wouldn't line up (or met nothing known); a room's
# outline taken or kept as drawn, a take asked first for its turn and taken turned, each Undo, a take refused by its
# code. Counts only. 2026-12-27 (scans of one place fused): a later scan's place's details seen by two captures or more
# and unsure ones (counts, by how many); a place placed over every room it covers, by itself after the update, at an
# upload, or pressed from its card's suggestion; the suggestion shown; an Undo of it, an Undo refused (moved since);
# a re-place that waits for its backup (tried again at the next start); a press with nothing to re-place.
SCAN_HISTORY_WORDS: tuple[str, ...] = ("record", "rescan", "place_2", "place_3_5", "place_6up", "same_capture", "added_walls", "added_tops",
                                       "added_openings", "added_stairs", "added_furniture", "added_floors", "added_lofts", "compared",
                                       "lined_up", "not_lined_up", "changes_shown", "change_accepted", "change_kept", "change_asked",
                                       "dropped", "restored", "taken", "kept_drawn", "undone", "refused_no_outline", "refused_backup_failed",
                                       "refused_failed", "left_out_not_lined_up", "left_out_apart", "turn_asked", "taken_turned",
                                       "refused_not_lined_up",
                                       "refused_changed", "refused_old_page",      # 2026-12-25: SCAN_SHOWN_WORDS
                                       "seen_by_2", "unsure", "replaced_auto", "replaced_upload", "replaced_pressed", "replace_suggested",
                                       "replace_undone", "replace_undo_refused", "replace_waits", "refused_nothing")
SCAN_HISTORY_EVENTS: frozenset[str] = frozenset(f"scan_history:{w}" for w in SCAN_HISTORY_WORDS)
# The floor-stacking check (floor_stack.py, 2026-12-21): what the Library's line said, once a page (views/floor_stack.js:
# a floor off, all lined up, unsure, nothing to go on); a floor moved, by the source that said so, by how far in bands,
# turned, after a warning; Undo, an Undo refused (moved again since), a move refused by its code. Counts only.
FLOOR_STACK_WORDS: tuple[str, ...] = ("seen_offset", "seen_lined_up", "seen_unsure", "seen_none", "moved", "moved_by_scan", "moved_by_stairs",
                                      "moved_by_outline", "shift_lt20", "shift_20_50", "shift_gt50", "turned", "moved_warned", "undone",
                                      "undo_refused", "refused_nothing", "refused_backup_failed", "refused_failed",
                                      "refused_changed", "refused_old_page")       # 2026-12-25: SCAN_SHOWN_WORDS
FLOOR_STACK_EVENTS: frozenset[str] = frozenset(f"floor_stack:{w}" for w in FLOOR_STACK_WORDS)
# Align's "Suggest a fit" (views/maps.js; the server's fit_to_floor): a fit shown, or none to suggest.
FIT_SUGGEST_EVENTS: frozenset[str] = frozenset({"fit_suggest:shown", "fit_suggest:none"})
ROUGH_PLAN_EVENTS: frozenset[str] = frozenset(f"rough_plan:{k}" for k in ROUGH_PLAN_WORDS + ROUGH_PLAN_WALK + ROUGH_PLAN_SCAN + ROUGH_PLAN_FILE)
# "Start with a rough house from your Home Assistant rooms" (starter_house.py, views/rough_plan.js; 2026-11-24): the
# offer shown (once a page), its preview asked for, nothing to make, the house made (the server's count, with how many
# rooms as a band, and whether areas with no floor went on one), and afterwards which way on was taken from the
# rough-start note (reshape here, upload a plan) and a box replaced by a traced room put on the map. Words only.
STARTER_HOUSE_WORDS: tuple[str, ...] = ("offered", "previewed", "nothing", "made", "no_floor", "reshape", "upload", "replaced",
                                        *(f"rooms_{b}" for b in ROOMS_BANDS if b != "0"))
STARTER_HOUSE_EVENTS: frozenset[str] = frozenset(f"starter_house:{k}" for k in STARTER_HOUSE_WORDS)
# Yesterday at home (presence_coordinator.async_send_yesterday_home, 2026-11-25, off by default): the morning message
# sent with something in it, sent saying there was nothing to report, or not sent (its target failed); and, once per
# message, each line that had something (presence_coordinator.YESTERDAY_LINES). Counts only, never a name or a time.
YESTERDAY_HOME_WORDS: tuple[str, ...] = ("sent", "nothing", "failed",
                                         "line_comings", "line_guests", "line_empty_rooms", "line_lights",
                                         "line_energy")      # the kWh used in empty rooms (Energy, while it is on)
YESTERDAY_HOME_EVENTS: frozenset[str] = frozenset(f"yesterday_home:{k}" for k in YESTERDAY_HOME_WORDS)


# env.plans (2026-11-16): the house's plans by where they came from, and how far the furthest of each kind has got.
# A plan is a "picture" unless the person said otherwise (maps_store.PLAN_KINDS). Words only, a count as a band.
# 2026-12-27 (scans of one place fused): the room scans counted apart, each as a band: the scan files (scan_n, a plan
# each), the scanning sessions they come from (scan_captures_n: two files of one capture are one) and the places they
# make (scan_places_n: two captures of one room are one place); 2026-12-28, how many groups of scans won't line up with
# the rest of their place (scan_not_lined_up_n) and how many places of one capture don't lie on the plan where they
# stand (scan_off_plan_n), each where there is one.
PLAN_SOURCES: tuple[str, ...] = ("picture", "sketch", "blank", "scan")
PLAN_STAGES: tuple[str, ...] = ("unscaled", "scaled", "receivers", "rooms", "full")       # in order: the furthest wins
PLAN_COUNT_WORDS: tuple[str, ...] = ("1", "2_3", "4_plus")
PLAN_SCAN_COUNTS: tuple[str, ...] = ("scan_places_n", "scan_captures_n", "scan_not_lined_up_n", "scan_off_plan_n")


def _band(n: int) -> str:
    return "1" if n == 1 else "2_3" if n <= 3 else "4_plus"


def plan_sources(maps: Any, transforms: Any, scans: Any = None) -> dict[str, str]:
    """{source: its furthest stage, source_n: how many, as a band} for the plans of the house, Outside's left out.
    unscaled: no scale; scaled: a scale and nothing on it; receivers / rooms: one of them placed or drawn on it; full:
    both. Empty with no plan. `scans`: the room scans counted apart (scan_history.counts_of, the last whole-house
    places_now's): their places and captures as bands beside scan_n, and their scans that won't line up and places off
    the plan (PLAN_SCAN_COUNTS), where there is a scan, each where there is one."""
    from .presence_rules import is_outdoor_floor  # noqa: PLC0415
    got: dict[str, list[int]] = {}
    for m in maps or []:
        if not isinstance(m, dict) or is_outdoor_floor(m.get("floor_id")):
            continue
        t = (transforms or {}).get(m.get("id")) if isinstance(transforms, dict) else None
        scaled = isinstance(t, dict) and bool(t.get("scale_x_m")) and bool(t.get("scale_y_m"))
        rooms, rx = bool(m.get("room_bounds")), bool(m.get("receivers"))
        stage = "unscaled" if not scaled else "full" if rooms and rx else "rooms" if rooms else "receivers" if rx else "scaled"
        src = m.get("kind") if m.get("kind") in PLAN_SOURCES else "picture"
        got.setdefault(src, []).append(PLAN_STAGES.index(stage))
    out: dict[str, str] = {}
    for src, stages in got.items():
        out[src] = PLAN_STAGES[max(stages)]
        out[src + "_n"] = _band(len(stages))
    if "scan" in out and isinstance(scans, dict):
        for key, k in zip(PLAN_SCAN_COUNTS, ("places", "captures", "not_lined_up", "off_plan")):
            if isinstance(scans.get(k), int) and scans[k] > 0:
                out[key] = _band(scans[k])
    return out


# env.emergency_count (2026-11-26): how many of the Atlas's Emergency devices are placed on the map: a binary sensor
# whose device class is one of these (views/light_codes.js EMERGENCY_CLASSES: a leak, smoke, gas or carbon monoxide
# alarm). A count only, sent only when there is one.
EMERGENCY_DEVICE_CLASSES: frozenset[str] = frozenset({"moisture", "smoke", "gas", "carbon_monoxide"})


# env.power_teams (2026-11-21, owner: "Add any opt in fields to watch use of the teaming, and hue adoption — or other
# brands that work like this"). A power team (power_team.py) is smart colour bulbs fed by a wall dimmer or switch, run
# as one light. What goes: how the house's teams are set up, and, team or not, how many colour bulbs of each brand the
# house has, so the houses that could use a team can be counted as well as the ones that do. Counts and words from
# the lists below only. Never a team's name, an entity id, a time of day, or a maker's own words: a maker becomes one
# of BULB_BRANDS here, an integration one of TEAM_PLATFORMS, and anything not on those lists is "other".
#
# A brand, and the pieces of a device's maker (Home Assistant's device registry, in lower case) that mean it. The
# first that matches wins: WiZ goes before Hue because Signify (Philips) makes both, so a maker that names both, such
# as "Philips WiZ", is a WiZ bulb, not a Hue one.
BULB_BRAND_MAKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("wiz", ("wiz",)),
    ("hue", ("philips", "signify")),
    ("ikea", ("ikea",)),
    ("innr", ("innr",)),
    ("lidl", ("lidl", "livarno")),
    ("ledvance", ("ledvance", "osram", "sylvania")),
    ("sengled", ("sengled",)),
    ("gledopto", ("gledopto",)),
    ("tuya", ("tuya", "_tz", "_ty")),             # Tuya's Zigbee bulbs often name their maker by a code: _TZ3000_…, _TYZB01_…
    ("lifx", ("lifx",)),
    ("nanoleaf", ("nanoleaf",)),
    ("govee", ("govee",)),
    ("yeelight", ("yeelight",)),
    ("aqara", ("aqara", "lumi")),
    ("wled", ("wled",)),
    ("tplink", ("tp-link", "tplink", "kasa", "tapo")),
    ("shelly", ("shelly", "allterco")),
    ("cync", ("cync", "c by ge")),
    ("feit", ("feit",)),
    ("sonoff", ("sonoff", "itead")),
)
# "unknown": a light with no device, or a device that gives no maker.
BULB_BRANDS: tuple[str, ...] = tuple(w for w, _ in BULB_BRAND_MAKERS) + ("other", "unknown")
# The integrations that run a team's power or its bulbs, as Home Assistant names them (mqtt is mostly Zigbee2MQTT,
# hue a Hue Bridge). Any other is "other", and so is a light or switch with no entry in the entity registry.
TEAM_PLATFORMS: tuple[str, ...] = (
    "control4", "lutron_caseta", "lutron", "zwave_js", "zha", "mqtt", "deconz", "hue", "matter", "homekit_controller",
    "esphome", "shelly", "tplink", "insteon", "tuya", "wled", "wiz", "lifx", "yeelight", "nanoleaf", "govee_light_local",
    "template", "group", "switch_as_x", "other")
TEAM_SIZE_BANDS: tuple[str, ...] = ("1", "2_3", "4_6", "7_16")       # bulbs in one team (power_team.MAX_BULBS is 16)
WAKE_FADE_BANDS: tuple[str, ...] = ("lt10", "10_20", "21_40", "gt40")    # a wake-up's fade, in minutes
# env.power_teams' keys: these are counts ...
POWER_TEAM_COUNTS: tuple[str, ...] = ("n", "with_power", "adaptive", "curve_changed", "sun_shifted", "wake_on", "bulbs",
                                       # 2026-11-22: the day's cycle (power_team.py): a bedtime on, a night light on, a
                                       # change by hand handed back after a time, a wake-up with a weekend time of its own
                                       "bedtime_on", "night_on", "resume_set", "wake_weekend",
                                       # 2026-12-11: lights that share a team's colour and keep their own on and off (and
                                       # those on a plug of their own), teams whose such lights dim with the day, and
                                       # teams that keep a colour set by hand for the day
                                       "colour_only", "colour_only_power", "colour_brightness", "keep_colour",
                                       # 2026-12-20: a wake-up with a weekday (Monday to Friday) at a time of its own
                                       "wake_day_times")
# ... and these are {word: count}, each word from its list.
POWER_TEAM_WORDS: dict[str, tuple[str, ...]] = {
    "power_domain": ("light", "switch"),
    "power_platform": TEAM_PLATFORMS,
    "off": ("power", "bulbs"),
    "wake_fade": WAKE_FADE_BANDS,
    "team_size": TEAM_SIZE_BANDS,
    "bulb_brand": BULB_BRANDS,
    "bulb_platform": TEAM_PLATFORMS,
    "colour_bulbs_by_brand": BULB_BRANDS,
    "colour_bulbs_by_platform": TEAM_PLATFORMS,
}
# The curve's own numbers (adaptive_curve.DEFAULTS): one changed from its default is a curve someone set.
_CURVE_NUMBERS: tuple[str, ...] = ("min_brightness", "max_brightness", "min_kelvin", "max_kelvin",
                                   "sleep_brightness", "sleep_kelvin")
# A light that can show a colour or a colour temperature (Home Assistant's colour modes).
_COLOUR_MODES = frozenset({"hs", "xy", "rgb", "rgbw", "rgbww", "color_temp"})


def bulb_brand(maker: Any) -> str:
    """One of BULB_BRANDS for a device's maker, as Home Assistant's device registry gives it."""
    m = maker.strip().lower() if isinstance(maker, str) else ""
    if not m:
        return "unknown"
    return next((word for word, pieces in BULB_BRAND_MAKERS if any(p in m for p in pieces)), "other")


def team_platform(platform: Any) -> str:
    """One of TEAM_PLATFORMS for an entity's integration."""
    return platform if isinstance(platform, str) and platform in TEAM_PLATFORMS else "other"


def power_teams_report(hass: HomeAssistant, teams: Any) -> dict[str, Any]:
    """env.power_teams: the stored teams (settings power_teams) and the house's colour bulbs, as counts and words.
    Zeros are left out, and with neither a team nor a colour bulb it is empty. Older stored teams lack `off`,
    `wake` and the curve's sun settings: each reads as not set."""
    from homeassistant.helpers import device_registry as _dr, entity_registry as _er  # noqa: PLC0415
    from . import adaptive_curve as _curve  # noqa: PLC0415
    from .util import ha_devices  # noqa: PLC0415
    ents = _er.async_get(hass)
    makers = {d.id: d.manufacturer for d in ha_devices(_dr.async_get(hass))}

    def look(eid: str) -> tuple[str, str]:
        """(its integration, its brand), as words."""
        e = ents.async_get(eid)
        return team_platform(getattr(e, "platform", None)), bulb_brand(makers.get(getattr(e, "device_id", None)))

    out: dict[str, Any] = {}

    def count(key: str, n: int = 1) -> None:
        out[key] = out.get(key, 0) + n

    def add(key: str, word: str) -> None:
        out.setdefault(key, {})[word] = out.get(key, {}).get(word, 0) + 1

    for t in teams if isinstance(teams, list) else []:
        if not isinstance(t, dict):
            continue
        count("n")
        power = t.get("power") if isinstance(t.get("power"), str) else ""
        if power:
            count("with_power")
            add("power_domain", "switch" if power.startswith("switch.") else "light")
            add("power_platform", look(power)[0])
            # Only a team with a power source has a choice of how it turns off (one without is always its bulbs).
            add("off", "bulbs" if t.get("off") == "bulbs" else "power")
        # The curve matters only while the team follows the day.
        if t.get("adaptive") is True:
            count("adaptive")
            curve = t.get("curve") if isinstance(t.get("curve"), dict) else {}
            c = _curve.clean(curve)
            if any(c[k] != _curve.DEFAULTS[k] for k in _CURVE_NUMBERS):
                count("curve_changed")
            if any(curve.get(k) not in (None, 0, "") for k in ("sunrise_offset", "sunset_offset", "sunrise_time", "sunset_time",
                                                                 "min_sunrise_time", "max_sunrise_time", "min_sunset_time", "max_sunset_time")):
                count("sun_shifted")
            if isinstance(t.get("bedtime"), dict) and t["bedtime"].get("on") is True:
                count("bedtime_on")
            if isinstance(t.get("night"), dict) and t["night"].get("on") is True:
                count("night_on")
            if _num_or(t.get("resume"), 0) > 0:
                count("resume_set")
        wake = t.get("wake")
        if isinstance(wake, dict) and wake.get("on") is True:
            count("wake_on")
            from .power_team import clean_wake  # noqa: PLC0415
            w = clean_wake(wake)
            own = {d for d in w["days"] if w["day_times"][d]}      # its days with a time of their own
            if own & {5, 6}:
                count("wake_weekend")
            if own - {5, 6}:
                count("wake_day_times")
            m = _num_or(wake.get("minutes"), 0)
            add("wake_fade", "lt10" if m < 10 else "10_20" if m <= 20 else "21_40" if m <= 40 else "gt40")
        only = [c for c in t["colour_only"] if isinstance(c, dict) and c.get("light")] if isinstance(t.get("colour_only"), list) else []
        if only:
            count("colour_only", len(only))
            if fed := sum(1 for c in only if c.get("power")):
                count("colour_only_power", fed)
            if t.get("colour_brightness") is True:
                count("colour_brightness")
        if t.get("adaptive") is True and t.get("keep_colour") is True:
            count("keep_colour")
        bulbs = [b for b in (t.get("bulbs") or []) if isinstance(b, str)] if isinstance(t.get("bulbs"), list) else []
        if bulbs:
            count("bulbs", len(bulbs))
            add("team_size", "1" if len(bulbs) == 1 else "2_3" if len(bulbs) <= 3 else "4_6" if len(bulbs) <= 6 else "7_16")
        for b in bulbs:
            platform, brand = look(b)
            add("bulb_platform", platform)
            add("bulb_brand", brand)
    # Every colour bulb in the house, team or not. Not PadSpan's own team lights, and not a group of lights (Home
    # Assistant's, a Hue Bridge's or deCONZ's), whose bulbs are counted themselves.
    for st in hass.states.async_all("light"):
        a = getattr(st, "attributes", None) or {}
        if a.get("padspan_power_team") or a.get("entity_id") or a.get("is_hue_group") or a.get("is_deconz_group"):
            continue
        if not any(str(mode) in _COLOUR_MODES for mode in (a.get("supported_color_modes") or ())):
            continue
        platform, brand = look(st.entity_id)
        if platform == "group":
            continue
        add("colour_bulbs_by_platform", platform)
        add("colour_bulbs_by_brand", brand)
    return out


# A power team's card on the map (2026-11-21), counted each time from the panel through padspan_ha/telemetry_event:
# the card opened; its power row cutting the power or putting it back; Day or Sleep chosen; Try again pressed after
# bulbs did not answer; a wake-up, the day's curve or the way the team turns off saved. And team_tap: a tap on the map
# that switched a team. Counts only, never which team.
TEAM_CARD_WORDS: tuple[str, ...] = ("opened", "power_cut", "power_on", "day", "sleep", "retry",
                                    "wake_saved", "curve_saved", "off_mode_saved",
                                    # 2026-11-22: Sleep in 30 min, a morning skipped, a bedtime or a night light saved
                                    "sleep_now", "wake_skip", "bedtime_saved", "night_saved")
TEAM_CARD_EVENTS: frozenset[str] = frozenset({f"team_card:{w}" for w in TEAM_CARD_WORDS} | {"team_tap"})
# A power team letting someone else's off stand (power_team.py Team.heard, 2026-12-21, the owner: a team should "always
# let someone else's off stand"), counted where the team would once have undone it: off_kept, their off turned a team
# whose off is its bulbs' off while it was starting or in the moments after its own send (taken for its echo before);
# bulb_left_off, a team that cuts its power held a light they turned off while it was on or starting (its next send
# lit it before). Counts only, never which team or light.
TEAM_SWITCH_WORDS: tuple[str, ...] = ("off_kept", "bulb_left_off")
TEAM_SWITCH_EVENTS: frozenset[str] = frozenset(f"team_switch:{w}" for w in TEAM_SWITCH_WORDS)
# Room location runs with the robot vacuum (vacuum_run.py, 2026-11-24): a run started; how it ended (finished, stopped
# by the owner, failed: the robot refused or went quiet, time_limit: two hours); a run undone; and the points one run
# added, in buckets. Counts only, never the robot's address, a room or a name.
ROBOT_RUN_WORDS: tuple[str, ...] = ("started", "finished", "stopped", "failed", "time_limit", "undone",
                                    "points_0", "points_1_5", "points_6_20", "points_21_plus",
                                    # a run that read the robot's Wi-Fi at its spots (never an SSID or BSSID)
                                    "wifi_read",
                                    # how else a run ends: the robot went home on its own, its battery ran low,
                                    # PadSpan itself was unloaded or restored under it
                                    "robot_home", "low_battery", "interrupted",
                                    # someone or a Valetudo timer took the robot over (cleaning, by hand, paused)
                                    "taken_over",
                                    # each receiver's samples of the tag at one stop, and how they were heard
                                    # (every packet, or polling the scanners: vacuum_sampler.py)
                                    "rx_samples_0_2", "rx_samples_3_9", "rx_samples_10_29", "rx_samples_30_plus",
                                    "sampled_every", "sampled_poll",
                                    # the robot calibration slider's level the run went by (vacuum_use.py), once
                                    # per run (2026-12-11; "use_full", "use_fill", "use_none" before it)
                                    "level_off", "level_light", "level_medium", "level_heavy",
                                    # 2026-11-27: a run ended because the tag came off the robot (its readings
                                    # stayed put while it moved, vacuum_use.TagWatch); a stop at a spot another
                                    # run's visit shares (its weight split between them); a stop that carried the
                                    # robot's heading; a stop left out (in a chain of unchanged readings, or never
                                    # confirmed), and of those the ones too few receivers heard to check; a drive
                                    # back to a spot to confirm the last stops at a run's end; a receiver that sat
                                    # out a stop's comparisons for too few samples (vacuum_use.N_MIN); a held stop
                                    # the owner said Yes or No for ("Is the tag still on the robot?"), or left
                                    # unanswered for a week
                                    "beacon_off", "repeat_averaged", "heading_kept", "left_out", "unchecked",
                                    "confirm_drive", "few_samples", "tag_confirmed_yes", "tag_confirmed_no",
                                    "tag_unanswered",
                                    # 2026-12-16: the tag counts as on (left_out: only stops after a fall since; no
                                    # stop is "unchecked" or held any more, and tag_confirmed_yes counts the stops an
                                    # earlier version held that the owner added). A run of a robot that goes to each
                                    # spot in its camera patrol, and of those, the ones started with its spoken
                                    # message still on (robot_dreame.DreameDriver.patrols, patrol_voice)
                                    "patrol", "patrol_voice_on")
ROBOT_RUN_EVENTS: frozenset[str] = frozenset(f"robot_run:{w}" for w in ROBOT_RUN_WORDS)
# The robot calibration slider (vacuum_use.py, 2026-12-11): the level the owner set on the robot's card, one count each
# time it is set (ws_vacuum.ws_vacuum_robot_level_set). Counts only, never a room, a point or a weight.
ROBOT_LEVEL_WORDS: tuple[str, ...] = ("off", "light", "medium", "heavy")
ROBOT_LEVEL_EVENTS: frozenset[str] = frozenset(f"robot_level:{w}" for w in ROBOT_LEVEL_WORDS)
# The robot card's "New cleans start as" (robot_ha.START_MODES, 2026-12-14): the mode the owner picked, one count each
# time it is set (ws_vacuum.ws_vacuum_robot_start_mode_set). Counts only, never a room or a robot's name.
ROBOT_START_MODE_WORDS: tuple[str, ...] = ("vacuum", "mop", "both", "last")
ROBOT_START_MODE_EVENTS: frozenset[str] = frozenset(f"robot_start_mode:{w}" for w in ROBOT_START_MODE_WORDS)
# Home on an error (robot_home.py, 2026-12-15): error_seen an error in a clean that lasted; sent the go-home command
# after it, sent_again the second one; got_home it docked after it, stopped_again it stopped once more on the way,
# no_move it never moved; cannot a robot PadSpan can't send home, failed a command refused; all_on / all_off the switch
# for cleans started outside PadSpan. Counts only, never the error's words, a room or a robot's name.
ROBOT_HOME_WORDS: tuple[str, ...] = ("error_seen", "sent", "sent_again", "got_home", "stopped_again", "no_move",
                                     "cannot", "failed", "all_on", "all_off")
ROBOT_HOME_EVENTS: frozenset[str] = frozenset(f"robot_home:{w}" for w in ROBOT_HOME_WORDS)
# The Cleanup card (cleanup.py, 2026-12-11): each of the owner's changes, one literal each: a suspected bad point kept,
# counted less, moved or deleted; a receiver said to be placed right, moved where it fits, or its older readings set
# aside; a change undone. Counts only, never a point, a place, a receiver, a room or a weight.
ROBOT_CLEANUP_WORDS: tuple[str, ...] = ("point_kept", "point_less", "point_moved", "point_deleted", "radio_right",
                                        "radio_moved", "radio_aside", "undone")
ROBOT_CLEANUP_EVENTS: frozenset[str] = frozenset(f"robot_cleanup:{w}" for w in ROBOT_CLEANUP_WORDS)
# The radio model (fabric_refresh.py, 2026-12-11): which kind the house's own test chose when it was made again, at most
# once a day each: none (the settings' numbers), a line per receiver as before, the visits' (radio_model.py) without or
# with the robot's, or too few spots to test. Never a score, a place, a receiver or a beacon.
RADIO_MODEL_WORDS: tuple[str, ...] = ("default", "lines", "visits", "visits_robot", "too_few")
RADIO_MODEL_EVENTS: frozenset[str] = frozenset(f"radio_model:{w}" for w in RADIO_MODEL_WORDS)
# The floor by more than the loudest receivers (floor_choice.py, 2026-12-14), only while it is on: what the house's own
# test said of it, at most once a day each: clearly better, not, or too few spots to test. Never a score or a floor.
FLOOR_CHOICE_WORDS: tuple[str, ...] = ("better", "kept", "too_few")
FLOOR_CHOICE_EVENTS: frozenset[str] = frozenset(f"floor_choice:{w}" for w in FLOOR_CHOICE_WORDS)
# Still things stay where they are (still_watch.py, 2026-12-14), only while it is on: a move held back because the
# signal had not changed, a device at rest put on another floor by all it had sent, and one kept where it was after a
# short gap. Counts only, never a device, a room or a floor.
STAY_PUT_WORDS: tuple[str, ...] = ("held", "corrected", "gap_kept")
STAY_PUT_EVENTS: frozenset[str] = frozenset(f"stay_put:{w}" for w in STAY_PUT_WORDS)
# The drawn house's shape in positioning (house_shape.py, 2026-12-21), each only while its choice is on. Once a day each
# (fabric_refresh's run): what the house's own test said (better, kept, too_few), the deciding set's rooms right moved
# down, the same (within 2 points) or up, and for the floor loss the value used in bands (dB); for the stairs, the
# robovac's cleans on their true floor down, the same or up with the gate. Per decision (the poll's count): a floor
# change the stairs gate held back, one let through at the stairs, one let through once the evidence had held. Counts
# and bands only, never a score, a floor, a room or a device.
HOUSE_SHAPE_JUDGED: tuple[str, ...] = ("better", "kept", "too_few", "rooms_down", "rooms_same", "rooms_up")
HOUSE_SHAPE_WORDS: tuple[str, ...] = (
    *(f"floor_loss:{w}" for w in HOUSE_SHAPE_JUDGED), *(f"floor_loss:db_{b}" for b in ("lt4", "4_7", "7_10", "ge10")),
    *(f"heights:{w}" for w in HOUSE_SHAPE_JUDGED),
    *(f"stairs:{w}" for w in ("better", "kept", "too_few", "robovac_down", "robovac_same", "robovac_up",
                             "held", "at_stairs", "lasting")))
HOUSE_SHAPE_EVENTS: frozenset[str] = frozenset(HOUSE_SHAPE_WORDS)
# The rooms you can walk between (room_graph.py, 2026-12-21). Only while positioning_room_connections is on: what the
# house's own test said of it, at most once a day each (fabric_refresh._count): clearly better, not, or too few spots to
# test; and a move it held back, once per device and room (presence_coordinator._count_room_links): between rooms not next
# to each other, another room between or no way known (held_far), or only seen into, a loft, or too far apart to walk in
# the time (held_see). On or off, each of the owner's changes
# (room_connections.ws_room_connections_set): a link added, an open-plan divider added, one turned on or off or given
# another kind, one removed, and one put back to what was worked out. Counts only, never a room, a place, a link or a device.
ROOM_CONNECTIONS_WORDS: tuple[str, ...] = ("better", "kept", "too_few", "held_far", "held_see",
                                           "add", "add_divider", "set", "remove", "reset")
ROOM_CONNECTIONS_EVENTS: frozenset[str] = frozenset(f"room_connections:{w}" for w in ROOM_CONNECTIONS_WORDS)
# A radar's distance places the one person in its room (subzones.radar_overlay, 2026-12-21; nothing unless the owner
# links a radar in Mapping's Sub-zones tool): a radar that started placing someone; one passed over because two or more
# people were in its room. Seen only while a screen asks for positions (the overlay is the screen's). How many radars
# are linked is env.radars_linked, read from the store when the report is built. Counts only, never a radar, a room, a
# distance or a person.
RADAR_DISTANCE_EVENTS: frozenset[str] = frozenset({"radar_distance:placed", "radar_distance:crowd"})
# Parked things outside show as Outside (presence_coordinator, positioning_parked_outside, 2026-12-21), only while it
# is on: a thing of the house's own the owner chose as a parked thing (parked_things.py), outside by the coverage rule
# with no outdoor receiver to name an area, moved to the house's outdoor area, or to no room in a house with none. Once
# each time the room shown becomes it (a first placement there is no move). How many things are chosen is
# env.parked_things, read from the settings when the report is built. Counts only, never a device, a name or a room.
PARKED_OUTSIDE_WORDS: tuple[str, ...] = ("area", "no_room")
PARKED_OUTSIDE_EVENTS: frozenset[str] = frozenset(f"parked_outside:{w}" for w in PARKED_OUTSIDE_WORDS)
# A Follow alert sent (presence_coordinator._send_follow_notify, after the send, 0.38.375), which way
# (alert_recipients.send_way): by v0.38.374's own rule while it waits for the update's save (old_rule), to its saved
# places (places), or to nobody, having no place (nobody). Real alerts only: a Send Test is never counted here. How the update's save went is env.alert_counts, read from
# the alerts when the report is built. Counts only, never an alert, a target or an address.
ALERT_SENT_WORDS: tuple[str, ...] = ("old_rule", "places", "nobody")
ALERT_SENT_EVENTS: frozenset[str] = frozenset(f"alert_sent:{w}" for w in ALERT_SENT_WORDS)
# The owner's choices about where alarms go (alert_recipients, 2026-12-27), each counted where it happens: a notice of
# the house sent to the Settings places because PadSpan's alerts failed to load at this start (backup_sent, one per
# notice a place took); the update's save of where alerts go run by an administrator's Save now while the house waited
# (saved_now); an alert's share of the alarms taken off by its Remove (share_removed). Counts only, never a notice, a
# target or an address.
ALERT_PLACES_WORDS: tuple[str, ...] = ("backup_sent", "saved_now", "share_removed")
ALERT_PLACES_EVENTS: frozenset[str] = frozenset(f"alert_places:{w}" for w in ALERT_PLACES_WORDS)
# Held readings count in all of positioning (presence_coordinator._held_after, positioning_held_readings, 2026-12-25),
# only while it is on, of the house's own devices, a poll each: a held reading decided the floor (floor) or, on the same
# floor, the room (room): without it this poll's answer would have been another; and how the hold of the receiver a
# device was loudest at ended: heard there again (back), the device moved or was clearly heard elsewhere (elsewhere: a
# move seen), or its time ran out (bound: a move maybe shown late). Counts only, never a device, a receiver or a room.
HELD_READINGS_WORDS: tuple[str, ...] = ("floor", "room", "back", "elsewhere", "bound")
HELD_READINGS_EVENTS: frozenset[str] = frozenset(f"held_readings:{w}" for w in HELD_READINGS_WORDS)
# What the week's changes to location do in real houses (2026-12-15, the owner: "think about what needs to be added to
# review all these changes in opt in"). Beside health's pos_room_changes and env.location_truth, which say whether it got
# better. adaptive: a move between rooms learned, a flicker told from one, a day on which learning was held back in a room
# the daily checks often find wrong. radio_check, once a day each: receivers named because two tests agreed, because one
# was very strong, and the ones only one test doubted, which are no longer named. location_line, switched_off and
# auto_points_card: each card shown (once a page load) and which button was pressed. aged_points: how much of the owner's
# calibration was taken with other receivers, once a page load. closed_doors (closed_doors_are_walls, only while it and
# positioning_room_connections are on): a move a door read shut turned from near to far, once per device, door and
# closing (presence_coordinator._door_hold), and a day a door tied to a sensor had another way beside it, so shutting it
# alone never turns a move far. floor_unsure (2026-12-22, the owner's pick), each poll while the signal map has a map
# and the databases are not suspended: the house's own devices with a spot, those of them shown "Floor unsure" because
# most of their room lies under or over rooms of the next floor that the map never measured, and that floor's receivers
# hear them as well as their own floor's (presence_coordinator._placed): how often, of placed polls; and each time that
# came or went for one of them (changed, presence_coordinator._floor_unsure_hold): how steady it is.
# Counts and fixed words only, never a room, a receiver, a point, a door or a device.
LOCATION_EVENTS: frozenset[str] = frozenset({
    "adaptive:moved", "adaptive:flicker", "adaptive:held_back",
    "radio_check:named_two", "radio_check:named_strong", "radio_check:one_test",
    "location_line:shown", "location_line:go", "location_line:hidden",
    "switched_off:shown", "switched_off:back_on", "switched_off:keep_off",
    "auto_points_card:shown", "auto_points_card:stop", "auto_points_card:keep",
    "aged_points:none", "aged_points:some", "aged_points:half_up",
    "closed_doors:held", "closed_doors:not_alone",
    "floor_unsure:placed", "floor_unsure:unmeasured", "floor_unsure:changed",
})
# The house's alarm on the Atlas's emergency button (views/alarm_panel.js, 2026-11-24): its controls shown (once per
# page load, Bright or Pro, a house with an alarm_control_panel), an arm or a disarm Home Assistant took, and one it
# refused (a wrong code, most often). Counts only, never a code, a mode or which alarm.
ALARM_BUTTON_WORDS: tuple[str, ...] = ("shown", "arm", "disarm", "refused")
ALARM_BUTTON_EVENTS: frozenset[str] = frozenset(f"alarm_button:{w}" for w in ALARM_BUTTON_WORDS)
# The preset bars (views/lights_map.js barRefused, 2026-12-24), on the Atlas and in Mapping: a Whole house Set that found
# no light or fan to remember (set_empty), and a press the server or Home Assistant refused or did not keep, by its
# button: Whole house Set, Delete, Apply and Vacation Mode, the look's Apply, Save current and Delete. Whether the fix
# of the empty Set holds on real houses. Counts only, never a preset's name or a device.
PRESET_BAR_REFUSED: tuple[str, ...] = ("set", "delete", "apply", "vacation", "look_apply", "look_save", "look_delete")
PRESET_BAR_EVENTS: frozenset[str] = frozenset({"preset_bar:set_empty"} | {f"preset_bar:refused:{w}" for w in PRESET_BAR_REFUSED})
# The Overview's faults fixed (2026-12-24, the interface review): the phone's 🚨 pill opened (each tap, panel.js
# _openAlarmList), and once per page load each the Flat map zoomed by the wheel, a pinch, keys or a button (− + Reset
# zoom), and a Flat-map device placed by its real position or by its room (views/plan_viewer.js). Counts only, never a
# device, a room or a place.
OVERVIEW_UI_WORDS: tuple[str, ...] = ("alarm_pill", "flat_zoom_wheel", "flat_zoom_pinch", "flat_zoom_keys",
                                      "flat_zoom_button", "flat_place_position", "flat_place_room")
OVERVIEW_UI_EVENTS: frozenset[str] = frozenset(f"overview_ui:{w}" for w in OVERVIEW_UI_WORDS)
# Room controls on the flat Atlas (views/room_controls.js, 2026-11-25, off unless a screen ticks it): on once per page
# load while a screen has them on; the matching card opened and saved; a player's volume up or down, mute and off; a
# thermostat's setpoint; the shades; a room's Room off. The full card (2026-11-26): a source or a sound mode picked,
# play, pause (or stop), next, previous, a Control4 room's scan, a slider let go of, a Sound control, a room shared
# or unshared, Any audio in house off, and the owner's sources and limit saved (once per card). Play on a Music
# Assistant player (2026-12-06): its card opened, an item started, the music of another room brought here. Counts only,
# never a room, a player, a system, a source or a level, nor what was searched for or played.
ROOM_CONTROLS_WORDS: tuple[str, ...] = ("on", "match_open", "match_saved", "up", "down", "mute", "off", "climate", "cover",
                                        "room_off", "source", "sound_mode", "play", "pause", "next", "previous", "scan",
                                        "slider", "sound", "share", "unshare", "all_off", "sources_saved", "limit_saved",
                                        "play_open", "play_item", "move")
ROOM_CONTROLS_EVENTS: frozenset[str] = frozenset(f"room_controls:{w}" for w in ROOM_CONTROLS_WORDS)
# Energy, the add-on (energy.py, views/energy.js and energy_map.js; 2026-11-26, off by default): on once per page load
# while an Atlas screen shows it; the Energy view opened and a room's card with its Energy part, once per page load
# each; the always-on list saved; the spike timeline opened. Counts only, never a room, a device, watts, kWh or money.
ENERGY_WORDS: tuple[str, ...] = ("on", "view", "sheet", "always_on", "spikes")
ENERGY_EVENTS: frozenset[str] = frozenset(f"energy:{w}" for w in ENERGY_WORDS)
# Lights follow people (lights_follow.py, 2026-11-24, off by default): on_today once a day while it is on with a
# room set; lit a room's lights turned on as someone came in, sensor_entry when a room's own motion or occupancy
# sensor let that happen before Room Change Delay; off_empty turned off once the room was empty for its delay;
# manual_hold a light turned off by hand with someone in the room (then left off), held an entry that left it off
# for that reason; skip_quiet / skip_daylight an entry in quiet hours or while it was light; failed a light that did
# not take the call. Counts only, never a room, a name or a light.
LIGHTS_FOLLOW_WORDS: tuple[str, ...] = ("on_today", "lit", "sensor_entry", "off_empty", "manual_hold", "held",
                                        "skip_quiet", "skip_daylight", "failed")
LIGHTS_FOLLOW_EVENTS: frozenset[str] = frozenset(f"lights_follow:{w}" for w in LIGHTS_FOLLOW_WORDS)
# Tell a person (tell.py, 2026-12-06, off by default): sent a message asked for; spoken said on a speaker in the
# person's room, phone sent to their phone, held kept because they were out, expired a held one that reached its 12
# hours, cancelled one taken back, no_route refused (home, no speaker that can speak and no phone); failed a speech
# or a phone message Home Assistant did not take; skip_no_announce a room whose matched players would stop the music
# (the phone instead), skip_quiet one sent in quiet hours (the phone instead); room_sent an announcement asked for in
# a room (ws_tell_room), room_spoken one said there. Counts only, never a name, a room or a word of a message.
TELL_WORDS: tuple[str, ...] = ("sent", "spoken", "phone", "held", "expired", "cancelled", "no_route", "failed",
                               "skip_no_announce", "skip_quiet", "room_sent", "room_spoken")
TELL_EVENTS: frozenset[str] = frozenset(f"tell:{w}" for w in TELL_WORDS)
# Share a replay (views/share_replay.js, 2026-11-25): its dialog opened from Traceback, a clip saved as MP4, WebM or
# GIF, and with it its shape (wide, vertical), how names were shown (person, initials), room names kept and the
# "made with PadSpan" mark switched off; a clip the browser could not make. Counts only: the clip itself is made and
# saved in the browser, never sent, and no name or room is counted.
SHARE_REPLAY_WORDS: tuple[str, ...] = ("opened", "saved_mp4", "saved_webm", "saved_gif", "wide", "vertical", "person",
                                       "initials", "rooms_kept", "mark_off", "failed")
SHARE_REPLAY_EVENTS: frozenset[str] = frozenset(f"share_replay:{w}" for w in SHARE_REPLAY_WORDS)
# The robot's Wi-Fi while it cleans (vacuum_moving.py, 2026-11-25, off by default): moving_on once a day while the
# owner's switch is on and the robot linked; moving_read_1/_100/_1000 once a day as the day's kept readings reach
# each; moving_skipped a reading not kept (its position too old, or no position or signal); moving_failed a read
# the robot did not answer. Counts only, never an SSID or BSSID, nor an address.
ROBOT_WIFI_WORDS: tuple[str, ...] = ("moving_on", "moving_read_1", "moving_read_100", "moving_read_1000",
                                     "moving_skipped", "moving_failed")
ROBOT_WIFI_EVENTS: frozenset[str] = frozenset(f"robot_wifi:{w}" for w in ROBOT_WIFI_WORDS)
# The robot's card on the Atlas (ws_robot_atlas.py, WP11; vacuum_import.count_event, each word a literal at its site):
# started_full Full house started; started_group a group of rooms started, started_room one of the card's room
# buttons started (2026-12-03; since 2026-12-04 one room picked, then Go), started_rooms several rooms picked on the
# card started together with Go (2026-12-04), started_zones either sent as zones (its rooms not the robot's own);
# frame_moved a group refused, the robot's map no longer in the link's frame; run_stopped a room location run ended
# with Dock; refused a press refused, by PadSpan or the robot; cancelled a start's question answered No (Full house's
# only, since 2026-12-04; sent by views/robovac_atlas.js through padspan_ha/telemetry_event). Counts only, never a
# preset, a room, an entity or an address.
ROBOT_ATLAS_WORDS: tuple[str, ...] = ("started_full", "started_group", "started_room", "started_rooms", "started_zones",
                                      "frame_moved", "run_stopped", "refused", "cancelled")
ROBOT_ATLAS_JS_WORDS: tuple[str, ...] = ("cancelled",)
ROBOT_ATLAS_EVENTS: frozenset[str] = frozenset(f"robot_atlas:{w}" for w in ROBOT_ATLAS_WORDS)
# Robots read through Home Assistant (vacuum_import.robot_count, 2026-11-27): attrs_objects once a day when what
# PadSpan reads from a linked map camera (vacuum_import.CAMERA_READ_KEYS) held its integration's own objects (Dreame's
# or XCME's Point, XCME's Room), which PadSpan used to lose; Home Assistant's own camera attributes never count.
# attrs_pose_ok once a day when any camera_attrs link gave the robot's spot: with attrs_objects, a repaired robot;
# alone, a camera that always gave plain values.
# Room location runs through a driver (vacuum_run.RobotDriver, WP3; a robot running Valetudo at its address counts
# none of these, its driver's count does nothing): untested_ok the owner's one OK for a kind PadSpan had not driven;
# start_busy a start refused with the robot busy; goto_sent / goto_there / goto_unreachable each go-to's answer (on
# its way, at the spot already, cannot get there); arrived_idle / arrived_moving / arrived_other the status it stood
# in on getting to a spot; fresh_1_2 / fresh_3_9 / fresh_10_plus the new position samples one go-to saw (how often
# its place really arrives); stop_same_frame a stop kept on the sample it arrived on, stop_moved a stop not kept.
# The field rule (plan §13): start_not_charging / start_battery_low a robot kept on its dock, not charging there or
# under 40 %; robot_silent once a day, one that should be on the move and sent no new map frame for 3 minutes.
# A robot through Home Assistant (robot_ha.py, WP4): kind_ha_vacuum / kind_valetudo_mqtt once a day while its card reads
# one (any vacuum; one running Valetudo over MQTT); picked a robot picked; mqtt_address_used such a Valetudo robot
# given its own address; control_start / control_pause / control_home its buttons sent through Home Assistant,
# control_failed one Home Assistant refused or did not answer; state_unavailable once a day, Home Assistant says the
# robot is unavailable; plan_robot_map / plan_padspan_rooms what a run planned on (its own map, PadSpan's rooms);
# map_dock / map_unknown / map_changed how a start checked that its map is the one imported, and that it was not.
# The Dreame family (robot_dreame.py, WP5): kind_dreame once a day while its card reads one; goto_refused a go-to Home
# Assistant refused for no reason PadSpan knows, goto_slow one it did not answer in time (taken as sent);
# dreame_not_located once a day, its camera with no place for it; dreame_map_other once a day, on another saved map
# than the one imported; status_unknown once a day, a status word PadSpan has no meaning for (never the word);
# map_rooms a map checked by its saved rooms; frame_ok / frame_moved a start or a zone clean that checked the floor
# the robot reached against the link's (the same frame, or turned or moved), frame_baseline that floor taken as the
# link's; held_job_stopped a held (paused) job stopped before a new one was sent; clean_zone_sent / clean_segment_sent
# a zone clean or a clean of its own rooms sent; mapping_started a mapping run started from PadSpan's setup;
# map_saved / map_unsaved once a day, its map saved or only in its memory (map_working of those unsaved, its map
# camera showing a working map); segment_renamed one of its rooms named from PadSpan's; segment_split /
# segment_merged one of its rooms split along PadSpan's wall, two merged into one; map_edit_unseen a split or merge
# its map did not show in time; names_map_data / names_boxes once a day, its rooms matched to PadSpan's by its "Map
# data" camera's room pixels or by its live map's room boxes; progress_robot / progress_estimate once a day, the
# Atlas showing how far a clean has got by the robot's own number or PadSpan's estimate (robot_progress.py);
# dock_pose_kept its dock's place and heading kept in a link made before PadSpan kept them; map_anchored its new map
# lined up from its dock during PadSpan's own mapping run; map_backed_up / backup_failed its saved map backed up on
# the robot, or Home Assistant refusing it; map_restored / restore_failed the map lined up put back from its copy, or
# refused (2026-11-30). Every kind alike (2026-12-01, the owner: "make sure my logic and feature set transfers to all
# supported robovacs"): kind_valetudo_rest once a day while its card reads a robot running Valetudo at its address
# (whose start_not_charging / start_battery_low now count too, the field rule's refusals, and no other run word; and
# since 2026-12-06 its rooms split, joined and named from its card's Set up, as the Dreame family's: segment_split,
# segment_merged, segment_renamed, map_edit_unseen);
# a group of rooms cleaned through Home Assistant's own room cleaning: area_ok the screen's one OK for its kind,
# area_sent sent (and area_sent_roborock / _ecovacs / _mqtt / _matter / _electrolux / _other: through which
# integration), area_unknown a
# room that is no area of Home Assistant's, area_not_mapped the robot's rooms not tied
# to those areas, area_no_service no such action in that Home Assistant, area_refused Home Assistant refused for
# another reason, area_stale an area tied to a room the robot no longer has (refused before sending), area_unstarted
# a clean sent that had not shown as cleaning a minute later (brief 2026-12-05 item 8); area_map_offered once a day, the robot's card proposing ties of its rooms to areas, area_map_written
# those ties written into Home Assistant on the owner's confirm (ws_robot_areas.py, 2026-12-06); which source gave
# the Atlas's percentage, once a day: progress_from_attr / progress_from_sensor the
# robot's own number from its vacuum's attribute or a progress sensor on its device, area_from_attr / area_from_sensor
# / area_from_stats the cleaned area behind PadSpan's estimate from the attribute, an area sensor, or a Valetudo robot's
# clean statistics. Several robots in one house (robot_fleet.py, 2026-12-01): fleet_2 / fleet_3 / fleet_4 / fleet_5
# once a day, how many robots the house has (only with two or more); robot_added / robot_removed a robot added or
# removed on the card; fleet_full one more refused at five. Every word has a literal call site. Counts only, never an
# entity, a name, a room, an area, a zone, a position, a heading or an address.
ROBOT_DRIVER_WORDS: tuple[str, ...] = ("attrs_objects", "attrs_pose_ok",
                                       "untested_ok", "start_busy", "goto_sent", "goto_there", "goto_unreachable",
                                       "arrived_idle", "arrived_moving", "arrived_other",
                                       "fresh_1_2", "fresh_3_9", "fresh_10_plus", "stop_same_frame", "stop_moved",
                                       "start_not_charging", "start_battery_low", "robot_silent",
                                       "kind_ha_vacuum", "kind_valetudo_mqtt", "picked", "mqtt_address_used",
                                       "control_start", "control_pause", "control_home", "control_failed",
                                       "state_unavailable", "plan_robot_map", "plan_padspan_rooms",
                                       "map_dock", "map_unknown", "map_changed",
                                       "kind_dreame", "goto_refused", "goto_slow", "dreame_not_located",
                                       "dreame_map_other", "status_unknown", "map_rooms", "frame_ok", "frame_moved",
                                       "frame_baseline", "held_job_stopped", "clean_zone_sent", "clean_segment_sent",
                                       "mapping_started", "map_saved", "map_unsaved", "segment_renamed",
                                       "map_working", "progress_robot", "progress_estimate",
                                       "segment_split", "segment_merged", "map_edit_unseen", "names_map_data",
                                       "names_boxes", "dock_pose_kept", "map_anchored", "map_backed_up",
                                       "backup_failed", "map_restored", "restore_failed",
                                       "kind_valetudo_rest", "area_ok", "area_sent", "area_unknown", "area_not_mapped",
                                       "area_no_service", "area_refused", "progress_from_attr", "progress_from_sensor",
                                       "area_from_attr", "area_from_sensor", "area_from_stats",
                                       "area_sent_roborock", "area_sent_ecovacs", "area_sent_mqtt", "area_sent_other",
                                       "area_sent_matter", "area_sent_electrolux",
                                       "area_map_offered", "area_map_written", "area_stale", "area_unstarted",
                                       "fleet_2", "fleet_3", "fleet_4", "fleet_5", "robot_added", "robot_removed",
                                       "fleet_full",
                                       # "New cleans start as" (robot_ha.set_start_mode): set before a clean, refused
                                       "start_mode_set", "start_mode_failed")
ROBOT_DRIVER_EVENTS: frozenset[str] = frozenset(f"robot_drv:{w}" for w in ROBOT_DRIVER_WORDS)
# A robot's map lined up with a floor that already has rooms (RL, ws_vacuum / vacuum_run, 2026-11-27): fit_shown a
# preview found where it fits, fit_none it found no clear place, fit_other_floor it fits another floor clearly better;
# linked / relinked the robot linked onto such a floor, first or again; adjusted linked where an administrator moved
# the fit shown, or placed the map by hand; frame_moved a run refused because the robot's map was no longer where its
# link put it (an unsaved map made again in another frame); the robot card's guided line-up (robot_lineup.py,
# 2026-11-30): auto_linked its saved map linked with no press, sure of the fit, lineup_suggested a fit shown for a
# press instead, lineup_pressed that fit linked by the press, floor_made a floor made from the robot's map, auto_undone
# an automatic line-up undone. Each with one literal
# vacuum_import.count_event site. Counts only, never a floor, a room, a name, a place or a network name or address.
ROBOT_LINK_WORDS: tuple[str, ...] = ("fit_shown", "fit_none", "fit_other_floor", "linked", "relinked", "adjusted",
                                     "frame_moved", "auto_linked", "lineup_suggested", "lineup_pressed", "floor_made",
                                     "auto_undone")
ROBOT_LINK_EVENTS: frozenset[str] = frozenset(f"robot_link:{w}" for w in ROBOT_LINK_WORDS)
# The Beacon improvement program (robot_beacon.py, 2026-11-27, off by default): on once a day while it is on with the
# link on; outing_padspan / outing_outside each clean by who started it; pause_made a reading made, pause_resumed one
# whose clean carried on, pause_failed a Pause that did not take, resume_failed one the robot did not carry on from,
# resume_after_restart one resumed after Home Assistant restarted, restart_asked one found too late to resume unasked;
# landed_on_return a Pause that met a return; skip_pressed Skip, cut_by_owner a reading someone else's command ended,
# bypass_on Bypass; f1_passed / f1_failed the first-run check, auto_off the program turning itself off; skip_outside,
# skip_mop, skip_battery, skip_frame, skip_not_heard, skip_budget, skip_error why a clean made no pause (each at most
# once a clean); tag_off the tag come off;
# dock_reading a nightly dock reading; natural_still a still recorded; pct_* and secs_* each clean's added share and
# seconds, one literal branch each. 2026-12-11, the calibration slider and the fell-off alarm: point_added a reading
# that became a calibration point, points_not_backed_up a clean's points not added for a failed backup, points_undone
# a clean's points taken out by its Undo; tag_off_live the live check through a clean found the tag lying still,
# tag_off_dock the after-clean dock reading did not match the tag at the dock, tag_back_on a later clean proved it back
# on, tag_back_owner "It's back on" pressed, tag_off_notified the phone told once for a clean. 2026-12-14: tag_off_wrong
# a clean's own live "fell off" undone by the same clean proving the tag rode the robot (nobody pressed "It's back on").
# 2026-12-22: link_refused a clean's end found a reading not yet decided recorded through another link than the robovac's
# now (a floor moved, or its move undone, since), which stays out of calibration; at most once a clean. 2026-12-22:
# room_read a small room's whole visit recorded as one reading (robot.beacon.small_rooms, off by default), room_short
# a visit to one given up as too short (under 30 s or 4 places inside). 2026-12-24: take_back_not_backed_up a clean's
# points found not good taken out with no backup, none could be made (robot_beacon._take_back: they go out all the same).
# Counts only, never a room, a place, a cell, a heading, an entity, a network name or address.
ROBOT_DWELL_WORDS: tuple[str, ...] = (
    "on", "outing_padspan", "outing_outside",
    "pause_made", "pause_resumed", "pause_failed", "resume_failed", "resume_after_restart", "restart_asked",
    "landed_on_return", "skip_pressed", "cut_by_owner", "bypass_on", "f1_passed", "f1_failed", "auto_off",
    "skip_outside", "skip_mop", "skip_battery", "skip_frame", "skip_not_heard", "skip_budget", "skip_error",
    "tag_off", "dock_reading", "natural_still", "room_read", "room_short",
    # A mapping run PadSpan started (Map this floor, 2026-11-30): its outing opened, and a resume it did not carry on.
    "mapping_outing", "mapping_resume_failed",
    # A floor's reached floor seeded from the robot's saved map (2026-12-01), once a map.
    "seeded",
    "pct_0_9", "pct_10_19", "pct_20_30", "secs_0_119", "secs_120_299", "secs_300_plus",
    # The calibration slider's points and the fell-off alarm (2026-12-11).
    "point_added", "points_not_backed_up", "points_undone", "take_back_not_backed_up",
    "tag_off_live", "tag_off_dock", "tag_back_on", "tag_back_owner", "tag_off_notified", "tag_off_wrong",
    # One clean's stops and the calibration points they became (2026-12-15: the 30 % alone decides how many, and a clean
    # with a level picked that adds nothing is the fault to look for), one of each a clean; clean_no_level: nobody has
    # picked a level, so its readings can add nothing.
    "clean_stops_0", "clean_stops_1_3", "clean_stops_4_8", "clean_stops_9_up",
    # Cut short (2026-12-15): a clean that stopped on an error with points in already, and one that cleaned on after it.
    "error_saved", "error_went_on",
    "clean_points_0", "clean_points_1_5", "clean_points_6_20", "clean_points_21_up", "clean_no_level",
    # Earlier cleans judged again (2026-12-15): looked at with some left to give, or none; and one added, by its points.
    # Every signal of a clean kept with where the robot was (2026-12-16, robot_signal.py), once a clean.
    "signal_kept",
    "earlier_looked", "earlier_none",
    "earlier_points_0", "earlier_points_1_5", "earlier_points_6_20", "earlier_points_21_up",
    "link_refused",
    # What the one rule makes of a clean (2026-12-25, ROBOT_RULE_WORDS below: their comment says each).
    "signal_cut_tag_off", "dock_left_out", "begun_under_alarm")
ROBOT_DWELL_EVENTS: frozenset[str] = frozenset(f"robot_dwell:{w}" for w in ROBOT_DWELL_WORDS)
# Its tightening (robot_tighten.py, 2026-11-29, both switches off by default): on a day the robot's room corrections
# were live, applied a day one moved a guess; batch_made a batch of corrections made after a clean, rollback the one
# before put back, undo every one archived and both switches off; heldout_worse / heldout_same / heldout_closer /
# heldout_closer_1m the corrections' median effect on readings they never saw, when a batch is made (at most once a
# batch); floor_on a day the room's floor was decided on its own, floor_flip the room's floor changed, floor_apart it
# came apart from the solve's floor. Counts only, never a room, a floor, a place, a distance, an entity or an address.
ROBOT_TIGHTEN_WORDS: tuple[str, ...] = (
    "on", "applied", "batch_made", "rollback", "undo",
    "heldout_worse", "heldout_same", "heldout_closer", "heldout_closer_1m",
    "floor_on", "floor_flip", "floor_apart")
ROBOT_TIGHTEN_EVENTS: frozenset[str] = frozenset(f"robot_tighten:{w}" for w in ROBOT_TIGHTEN_WORDS)
# Rooms and walls for the radio (presence_coordinator, 2026-12-21, each switch off by default), at most once a day
# each: innermost_on / outdoor_on a day positioning_innermost_room / positioning_outdoor_rooms was on (outdoor_on only
# in a house with an outdoor room), innermost_decided the smallest outline named a room the first stored would not
# have, outdoor_attributed a receiver in one of the house's outdoor rooms named the area of a device outside,
# walls_used a day positioning_wall_materials' proven correction placed devices. Counts only, never a room or a wall.
ROOM_RULES_WORDS: tuple[str, ...] = ("innermost_on", "innermost_decided", "outdoor_on", "outdoor_attributed", "walls_used")
ROOM_RULES_EVENTS: frozenset[str] = frozenset(f"room_rules:{w}" for w in ROOM_RULES_WORDS)
# A door or window linked to its sensor (presence_coordinator._resolve_door_attenuation, 2026-12-21: each kind now
# opens, a sensor that reads backwards is read the right way round, a cover opens), at most once a day each, a window
# (materials.barrier_kind) apart from a door: *_open_nonmetal one not of metal was read open and lost its loss,
# *_inverted one marked as reading backwards was read flipped, *_cover_open one linked to a cover was read open.
# Counts only, never a door, a window, a sensor or a room.
LINKED_DOOR_WORDS: tuple[str, ...] = tuple(f"{k}_{w}" for k in ("door", "window") for w in ("open_nonmetal", "inverted", "cover_open"))
LINKED_DOOR_EVENTS: frozenset[str] = frozenset(f"linked_doors:{w}" for w in LINKED_DOOR_WORDS)
# The walls' learnt correction (materials.judge via fabric_refresh, only while positioning_wall_materials is on), at
# most once a day each: what the house's own test said (better, kept, too_few, no_walls), and each class it learnt,
# in a band of dB: down_big (-4 or less), down (-4 to -1), flat (within 1), up (1 to 4), up_big (4 or more).
WALL_FIX_VERDICTS: tuple[str, ...] = ("better", "kept", "too_few", "no_walls")
WALL_FIX_BANDS: tuple[str, ...] = ("down_big", "down", "flat", "up", "up_big")
WALL_FIX_CLASSES: tuple[str, ...] = ("interior", "exterior", "glass", "masonry", "metal", "other")   # materials.CLASSES
WALL_FIX_WORDS: tuple[str, ...] = WALL_FIX_VERDICTS + tuple(f"{c}_{b}" for c in WALL_FIX_CLASSES for b in WALL_FIX_BANDS)
WALL_FIX_EVENTS: frozenset[str] = frozenset(f"wall_fix:{w}" for w in WALL_FIX_WORDS)


def wall_fix_band(db: float) -> str:
    """A class's correction as a band of WALL_FIX_BANDS."""
    return "down_big" if db <= -4 else "down" if db <= -1 else "flat" if db < 1 else "up" if db < 4 else "up_big"


def wall_fix_words(walls: dict) -> list[str]:
    """The events for one judgement of the walls' correction (materials.judge's answer): its verdict, and each class it
    learnt with its band. Words from the closed lists only."""
    out = []
    if walls.get("why") in WALL_FIX_VERDICTS:
        out.append(f"wall_fix:{walls['why']}")
    for c, d in sorted((walls.get("corr") or {}).items()):
        if c in WALL_FIX_CLASSES and isinstance(d, (int, float)) and not isinstance(d, bool):
            out.append(f"wall_fix:{c}_{wall_fix_band(float(d))}")
    return out
# What the robot found (ws_vacuum.py, vacuum_findings.found, 2026-11-29, on the robot card only while the Beacon program
# is on): <group>_shown once a day for each group the card showed (placement, operation, mapping,
# calibration, doors); <group>_ignored one Ignored; placement_applied / placement_undone a receiver moved where the
# robot found it, and moved back; doors_applied / doors_undone a door answer that changed the walls, and its Undo;
# answer_<word> each door question's answer (door_open, door_closed, open_space, merge, wall, later). Each word has one
# literal vacuum_import.count_event(_daily) site. Counts only, never a room, a place, a receiver, a point or an address.
ROBOT_FOUND_WORDS: tuple[str, ...] = (
    "placement_shown", "placement_applied", "placement_ignored", "placement_undone",
    "operation_shown", "operation_ignored", "mapping_shown", "mapping_ignored",
    "calibration_shown", "calibration_ignored", "doors_shown", "doors_ignored", "doors_applied", "doors_undone",
    "answer_door_open", "answer_door_closed", "answer_open_space", "answer_merge", "answer_wall", "answer_later")
ROBOT_FOUND_EVENTS: frozenset[str] = frozenset(f"robot_found:{w}" for w in ROBOT_FOUND_WORDS)
# Drawing rooms (views/maps.js, 2026-11-15): a room's name pressed above the plan in the Setup Wizard, the plan clicked
# with no room chosen, and rooms or receivers the wizard saved without Save Layout.
WIZARD_DRAW_WORDS: tuple[str, ...] = ("name", "no_room", "kept")
WIZARD_DRAW_EVENTS: frozenset[str] = frozenset(f"wizard_draw:{k}" for k in WIZARD_DRAW_WORDS)
# The AI Task chosen for photos (env.ai, 0.38.187), only where one is chosen:
# local (Ollama), cloud (OpenAI, Google, Anthropic, Home Assistant Cloud…),
# unknown (another integration) or unready (chosen, but gone, blind to
# pictures, or Home Assistant too old). Never its name or entity.
AI_TASK_WORDS: tuple[str, ...] = ("local", "cloud", "unknown", "unready")


def ai_task_word(hass: HomeAssistant) -> str | None:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not str(((st.data if st else {}) or {}).get("atlas_3d_ai_task_entity") or "").strip():
        return None
    try:
        from .ws_house3d_photo import ai_task  # noqa: PLC0415
        ai = ai_task(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("telemetry:ai_task_word")
        return None
    if not ai.get("ready"):
        return "unready"
    return "local" if ai.get("local") is True else "cloud" if ai.get("local") is False else "unknown"
# The panels' own measurements (www/padspan-ha/client_perf.js — the same lists
# there, held equal by tests/test_telemetry.py). Once a minute while a panel
# is on screen: its frame rate, and where the browser tells (Chromium) its
# JavaScript heap, by the kind of view showing — the Atlas, the 3D house
# ("sim"), anything else. Once per page load: the class of device it runs on
# (the browser's own coarse memory figure, CPU threads, WebGL 2, touch). What
# the Atlas and the 3D house need of the screen they run on — the half of the
# minimum requirements the HA machine's numbers cannot say. Buckets only.
CLIENT_VIEWS: tuple[str, ...] = ("atlas", "sim", "other")
CLIENT_FPS: tuple[str, ...] = ("lt10", "10_24", "24_45", "45up")
CLIENT_HEAP: tuple[str, ...] = ("lt128m", "128_256m", "256_512m", "512m_1g", "1g_up")
CLIENT_DEV: tuple[str, ...] = ("mem_lt1g", "mem_1g", "mem_2g", "mem_4g", "mem_8g_up", "mem_unknown",
                               "cores_1_2", "cores_3_4", "cores_5_8", "cores_9_up", "cores_unknown",
                               "webgl2_yes", "webgl2_no", "touch_yes", "touch_no",
                               # Do sensor states reach the panel with last_reported? (a steady
                               # room's temperature stays fresh by it, 0.38.126)
                               "lastrep_yes", "lastrep_no",
                               # The engine and the graphics chip's family (the page words, below)
                               "engine_chromium", "engine_webkit", "engine_gecko",
                               "gpu_intel", "gpu_amd", "gpu_nvidia", "gpu_apple", "gpu_mali", "gpu_adreno",
                               "gpu_software", "gpu_other")
# The screen a panel runs on (client_perf.js CLIENT_SCREEN, held equal by
# tests/test_perf_memory.py): resolution by its long side in device pixels,
# orientation, pixel density, kind of screen, one monitor or more. Buckets
# only, never a size. client_screen_seen: one per screen per report window
# (note_screen), so the report says how many screens a house runs.
CLIENT_SCREEN: tuple[str, ...] = ("res_lt720", "res_720", "res_1080", "res_1440", "res_4k", "res_5k_up",
                                  "orient_land", "orient_port", "dpr_1", "dpr_1_5", "dpr_2", "dpr_3_up",
                                  "kind_phone", "kind_tablet", "kind_desktop", "kind_large",
                                  "screens_1", "screens_2up", "screens_unknown")
# The page words (2026-12-22, the graphics review's decision D4; client_perf.js
# CLIENT_PAGES and CLIENT_BUSY, held equal by tests/test_perf_memory.py). Once a
# minute, from the same 3 s window as client_fps (which keeps its meaning), by
# the page the screen shows: client_fps_view:<page>:<fps bucket>, and
# client_busy:<page>:<bucket>, the share of the main thread taken (from how
# late a 10 ms timer ran, so every engine). Once per page load, two more
# client_dev words: the browser's engine (engine_*, by feature tests) and the
# graphics chip's maker family (gpu_*, from the WebGL renderer string mapped to
# the family; software = drawn by the processor; nothing when there is no
# WebGL or the browser won't say). Never a GPU model, a browser string or a
# page address.
CLIENT_PAGES: tuple[str, ...] = ("overview_house", "overview_flat", "overview_grid", "purelive", "training", "traceback",
                                 "calibration", "atlas_flat", "atlas_3d", "mapping", "other")
CLIENT_BUSY: tuple[str, ...] = ("lt10", "10_30", "30_60", "60up")
# client_load:<entry>:<s> (the graphics review's G7): how long a first screen
# took to draw (the Overview's map, the flat Atlas's map card, the 3D house's
# first frame), from navigation or from when PadSpan's page began, once per page
# load and only for the screen the page opened on (first_open.js
# CLIENT_LOAD_ENTRIES and CLIENT_LOAD).
CLIENT_LOAD_ENTRIES: tuple[str, ...] = ("overview", "atlas_flat", "atlas_3d")
CLIENT_LOAD: tuple[str, ...] = ("lt1", "1_3", "3_6", "6up")
CLIENT_EVENTS: frozenset[str] = frozenset(
    {f"client_fps:{v}:{b}" for v in CLIENT_VIEWS for b in CLIENT_FPS}
    | {f"client_heap:{v}:{b}" for v in CLIENT_VIEWS for b in CLIENT_HEAP}
    | {f"client_dev:{d}" for d in CLIENT_DEV}
    | {f"client_screen:{w}" for w in CLIENT_SCREEN}
    | {"client_screen_seen"}
    | {f"client_fps_view:{p}:{b}" for p in CLIENT_PAGES for b in CLIENT_FPS}
    | {f"client_busy:{p}:{b}" for p in CLIENT_PAGES for b in CLIENT_BUSY}
    | {f"client_load:{e}:{b}" for e in CLIENT_LOAD_ENTRIES for b in CLIENT_LOAD}
)

# The graphics review's fix counters (2026-12-22, decision D4, its appendix E),
# each sent only from the screen it measures. Counts only: nothing names a
# device, a room, a page address or a GPU model.
#   overview_live:<form>:moved      a poll moved a marker on that live map, once per page load: the
#                                   Overview's tilted map (house), Flat map (flat) or room grid
#                                   (room_grid), or Pure Live's map (purelive). views/overview.js
#                                   OVERVIEW_LIVE_FORMS, held equal by tests/test_telemetry.py
#   atlas_poll:<look>:<ms>          the median of each minute's Atlas polls (lights_panel.js _poll, its
#                                   redraw timed), flat or 3d by the 3D house on screen: lt20, 20_50,
#                                   50_100, 100up ms (client_perf.js ATLAS_POLL_MS)
#   house3d_context_restored        the 3D house got its graphics back after the browser took them,
#                                   once per page load
# The house3d_ words here are views/live_aboard_house.js GFX_EVENTS (held equal by tests/test_gfx_report_words.py).
#   house3d_retry:<from>:<result>   each (capped) retry made by itself after context_lost, slow_gpu, load, and
#                                   from 2026-12-24 error and no_webgl too: ok, fail
#   house3d_frame:<ms>              the median frame of each drawing run of 30 frames or more: lt17,
#                                   17_34, 34_67, 67up ms
#   house3d_quality:<w>             what Auto chose, once per page load: high_fast (frames of 20 ms or
#                                   less), high, low, flat
#   house3d_rebuild:<ms>            the longest block of a full rebuild: lt100, 100_250, 250_500, 500up ms
#   house3d_ambient:<kind>:<min>    how long a run of moving things lasted (rain, snow, fan, people,
#                                   pulse), at its end: lt1, 1_10, 10_60, 60up min
OVERVIEW_LIVE_FORMS: tuple[str, ...] = ("house", "flat", "room_grid", "purelive")
ATLAS_POLL_LOOKS: tuple[str, ...] = ("flat", "3d")
ATLAS_POLL_MS: tuple[str, ...] = ("lt20", "20_50", "50_100", "100up")
HOUSE3D_RETRY_FROM: tuple[str, ...] = ("context_lost", "slow_gpu", "load", "error", "no_webgl")
HOUSE3D_RETRY_RESULTS: tuple[str, ...] = ("ok", "fail")
HOUSE3D_FRAME_MS: tuple[str, ...] = ("lt17", "17_34", "34_67", "67up")
HOUSE3D_QUALITY: tuple[str, ...] = ("high_fast", "high", "low", "flat")
HOUSE3D_REBUILD_MS: tuple[str, ...] = ("lt100", "100_250", "250_500", "500up")
HOUSE3D_AMBIENT_KINDS: tuple[str, ...] = ("rain", "snow", "fan", "people", "pulse")
HOUSE3D_AMBIENT_MIN: tuple[str, ...] = ("lt1", "1_10", "10_60", "60up")
GFX_FIX_EVENTS: frozenset[str] = frozenset(
    {f"overview_live:{f}:moved" for f in OVERVIEW_LIVE_FORMS}
    | {f"atlas_poll:{k}:{b}" for k in ATLAS_POLL_LOOKS for b in ATLAS_POLL_MS}
    | {"house3d_context_restored"}
    | {f"house3d_retry:{f}:{r}" for f in HOUSE3D_RETRY_FROM for r in HOUSE3D_RETRY_RESULTS}
    | {f"house3d_frame:{b}" for b in HOUSE3D_FRAME_MS}
    | {f"house3d_quality:{w}" for w in HOUSE3D_QUALITY}
    | {f"house3d_rebuild:{b}" for b in HOUSE3D_REBUILD_MS}
    | {f"house3d_ambient:{k}:{b}" for k in HOUSE3D_AMBIENT_KINDS for b in HOUSE3D_AMBIENT_MIN}
)

# Wall screens (panel.js, and lights_panel.js: the sidebar Atlas), once per
# page load after two and a half minutes. wall_screen:<panel>:kiosk (?kiosk=1),
# :fullscreen_idle (a window filling the screen, untouched for two minutes:
# what a self-reload after an update treats as a wall), :fullscreen_used, or
# :windowed. wall_reload:<panel>:kiosk|fullscreen: this page is the build a
# self-reload went for (0.38.145); :stuck: it reloaded and came back on the
# old build. view_link:kept|forensics_off|edition: a ?view= link (#93) stayed
# open, or went back to the menu (Forensics off, or no such view in this
# edition). Never the URL or the screen's size.
SCREEN_PANELS: tuple[str, ...] = ("panel", "atlas")
SCREEN_KINDS: tuple[str, ...] = ("kiosk", "fullscreen_idle", "fullscreen_used", "windowed")
RELOAD_OUTCOMES: tuple[str, ...] = ("kiosk", "fullscreen", "stuck")
VIEW_LINK_OUTCOMES: tuple[str, ...] = ("kept", "forensics_off", "edition")
SCREEN_EVENTS: frozenset[str] = frozenset(
    {f"wall_screen:{p}:{k}" for p in SCREEN_PANELS for k in SCREEN_KINDS}
    | {f"wall_reload:{p}:{k}" for p in SCREEN_PANELS for k in RELOAD_OUTCOMES}
    | {f"view_link:{k}" for k in VIEW_LINK_OUTCOMES}
    # Home Assistant's sidebar hidden or shown again from PadSpan's toolbar
    # (0.38.153): used at all, and whether people come back to it.
    | {"ha_sidebar:hidden", "ha_sidebar:shown"}
    # 4K wall mode (0.38.159, ?kiosk=1 on the sidebar Atlas): the scale it
    # runs at (the screen against 1080p, bucketed) and whether Wake Lock held
    # the screen on. Never the screen's size itself.
    | {f"wall_ui:{b}" for b in ("1", "1.5", "2", "3", "4", "6")}
    | {"wall_awake:on", "wall_awake:off"}
    # Sized from the screen's resolution (auto) or from its size and the
    # viewing distance (room: Settings → Wall screens, or the screen's link).
    | {"wall_fit:auto", "wall_fit:room"}
    # How full a wall's flat map opened (views/atlas_fit.js): fine, far back
    # (a small house in a lot of space), or far back and moved in by the wall.
    | {"wall_fill:ok", "wall_fill:low", "wall_fill:closer"}
)

# The Atlas page's own controls (UI review 2026-12-24: the rail was not counted at all), each time, counts only:
# which of the rail's drawers was opened by its button (atlas_rail:layers ☰ Filter, :presets ★, :view ⚙); the
# "Showing: … only" sign's ✕ pressed (atlas_filter:clear) and a tap on a device the type filter dims
# (atlas_filter:dimmed_tap), lights_map.js; ctrl or ⌘ + the wheel (or a trackpad's pinch) zooming the flat map, once a
# page load (atlas_zoom:wheel; the plain wheel scrolls the page and is not counted).
ATLAS_RAIL_DRAWERS: tuple[str, ...] = ("layers", "presets", "view")
# The Atlas regrouped (2026-12-25, views/atlas_homes.js HOME_NAMES and SET_NAMES, the same words): the layout a page
# drew, once a page load (atlas_layout:classic|rail|homes, lights_panel.js _layoutSay, every house's); each time, a home
# opened by its rail button (atlas_home:layers|scenes|announce|screen) and a Layers set picked (atlas_set:<set>).
# Its file (views/atlas_homes.js) that did not arrive, once a page load (the rail layout's controls shown meanwhile), and
# each try at it by itself after that, worked or failed (lights_map.js homesModule, as house3d_fallback/retry:load).
ATLAS_LAYOUTS: tuple[str, ...] = ("classic", "rail", "homes")
ATLAS_HOMES: tuple[str, ...] = ("layers", "scenes", "announce", "screen")
ATLAS_SETS: tuple[str, ...] = ("everyday", "lights", "comfort", "security", "cleaning", "everything")
ATLAS_RAIL_EVENTS: frozenset[str] = frozenset(
    {f"atlas_rail:{d}" for d in ATLAS_RAIL_DRAWERS}
    | {"atlas_filter:clear", "atlas_filter:dimmed_tap", "atlas_zoom:wheel"}
)
ATLAS_HOMES_EVENTS: frozenset[str] = frozenset(
    {f"atlas_layout:{w}" for w in ATLAS_LAYOUTS} | {f"atlas_home:{w}" for w in ATLAS_HOMES} | {f"atlas_set:{w}" for w in ATLAS_SETS}
    | {"atlas_homes_fallback:load", "atlas_homes_retry:load:ok", "atlas_homes_retry:load:fail"}
    | {"atlas_set:own"}                              # Layers' "My own": this screen's own lines brought back (atlas_homes.js OWN)
)
# Every Atlas control by what a press changes (2026-12-25, the UI review's cause 7 "Counting"; lights_panel.js
# ATLAS_CONTROLS, the same words, held equal by tests/test_telemetry.py): one word per thing a press changes, the same
# word in every layout, with the layout the page drew as the second part: atlas_ctl:<classic|rail|homes>:<control>.
# A press counts, one that failed too; nothing the page does by itself (a wall flying home, a restore at load). Gathered
# on the screen and sent at most once a minute as one message (telemetry_event's counts), never while the report is
# off. Words from these fixed lists only: never a room, a device, a person, a scene's or a preset's name, never text.
ATLAS_CTL_WALLS: tuple[str, ...] = ("cut", "up", "down", "glass", "roof")
ATLAS_CTL_CAMERA: tuple[str, ...] = ("tilted", "top")
ATLAS_CTL_GOTO: tuple[str, ...] = ("whole_house", "find_active", "room", "saved_view", "save_view", "home_view", "set_home")
# The device kinds of "Show only one kind" (views/lights_map.js LIGHT_CLASSES; all: the filter let go).
ATLAS_CTL_KINDS: tuple[str, ...] = ("all", "light", "strip", "fan", "motion", "temp", "humidity", "air", "lock", "door", "flood", "wifi")
ATLAS_CTL_SCREEN: tuple[str, ...] = ("full", "hide", "howto", "where", "look", "save_view", "reset_view")
ATLAS_CTL_CARDS: tuple[str, ...] = ("light", "lock", "sensor", "room", "floor", "person", "tag", "robovac")
# Drawers and menus opened: the rail's ☰ (filter), ★ (presets), ⚙ (view) and ⋯ (show); the regrouped panels; Live
# Aboard's Views ▾, Walls ▾ and the narrow bar's View ▾ (view_3d); the regrouped Go to ▾.
ATLAS_CTL_MENUS: tuple[str, ...] = ("filter", "presets", "view", "show", "layers", "scenes", "screen", "views", "walls", "view_3d", "goto")
ATLAS_CONTROLS: tuple[str, ...] = (
    ("floor", "floor_all", "flat", "3d", "zoom_in", "zoom_out", "zoom_fit")
    + tuple(f"walls:{w}" for w in ATLAS_CTL_WALLS) + tuple(f"camera:{w}" for w in ATLAS_CTL_CAMERA) + ("turn",)
    + tuple(f"goto:{w}" for w in ATLAS_CTL_GOTO) + ("walk",)
    + tuple(f"set:{w}" for w in ATLAS_SETS + ("own",)) + tuple(f"kind:{k}" for k in ATLAS_CTL_KINDS)
    + tuple(f"line:{k}" for k in HOUSE3D_SHOW_ITEMS + ("explode",)) + ("heatmap",)
    + ("scene_apply", "scene_off", "scene_save", "scene_delete", "vacation", "announce_open", "announce_send")
    + tuple(f"screen:{w}" for w in ATLAS_CTL_SCREEN) + tuple(f"card:{w}" for w in ATLAS_CTL_CARDS)
    + tuple(f"menu:{w}" for w in ATLAS_CTL_MENUS) + ("defaults",)
)
ATLAS_CTL_EVENTS: frozenset[str] = frozenset(f"atlas_ctl:{lay}:{c}" for lay in ATLAS_LAYOUTS for c in ATLAS_CONTROLS)
# The most one message may carry, and the most one name may add (a minute's presses on one screen).
ATLAS_CTL_BATCH_MAX = 64
ATLAS_CTL_N_MAX = 600

# What the Overview tab actually drew (views/overview.js OVERVIEW_SHOWN, held
# equal by tests/test_telemetry.py), once per page load per word, live data
# only (2026-10-22: the classic screen changes with how far a house
# got through setup, which settings alone cannot tell):
#   house        the isometric house with its beacons (rooms drawn)
#   house_empty  the house frame, but no floor holds a room yet
#   floor_plan   no rooms drawn: the uploaded floor-plan picture instead
#   room_grid    no rooms drawn and no picture: the plain room grid
#   flat         the flat 2D map (overview_2d_mode)
#   atlas        "Overview shows the Atlas" (Pro), on its Map side
#   atlas_3d     the same, with this browser's Map / 3D switch on 3D (picked:
#                a screen that can't draw it shows the flat map, counted
#                by house3d_fallback:*)
#   basic        the screen was in Basic mode (sent with one of the above)
# Words only. The Map / 3D choice is read, never written.
OVERVIEW_SHOWN: tuple[str, ...] = ("house", "house_empty", "floor_plan", "room_grid",
                                   "flat", "atlas", "atlas_3d", "basic")
OVERVIEW_EVENTS: frozenset[str] = frozenset(f"overview_shown:{k}" for k in OVERVIEW_SHOWN)

# ── The opt-in made complete for the stable after 0.38.360 (2026-12-25, the owner: "Make sure opt in is complete, and
# includes info for all new features"). Each family is counted only while the report is on (bump), in words from these
# lists only; never a name, a room, a device, a key, an address or a place. Held by tests/test_telemetry_optin_complete.py.
#
# Where a page's Atlas layout came from (lights_panel.js _layoutSay, beside atlas_layout:<layout>, once a page load):
# the house's own setting (house), or this screen's own ?layout=, kept by its browser (link). The house's setting itself
# is the word "homes" in features.ov_atlas.
ATLAS_LAYOUT_SRC_EVENTS: frozenset[str] = frozenset(f"atlas_layout_src:{w}" for w in ("house", "link"))
# The Overview's ⟳ 90° (views/overview.js): each press (pressed); the Overview opened already turned, as this browser
# keeps it (opened_turned, once a page load); Live Tracker drawn turned the same (tracker_turned, once a page load,
# views/purelive.js).
OVERVIEW_TURN_WORDS: tuple[str, ...] = ("pressed", "opened_turned", "tracker_turned")
OVERVIEW_TURN_EVENTS: frozenset[str] = frozenset(f"overview_turn:{w}" for w in OVERVIEW_TURN_WORDS)
# The key reader (ws_key_reader.py: a spare iPhone that reads a visitor's phone key): Add a phone pressed (armed); a key
# offered while PadSpan waits, not heard on the air now, or heard (offer, offer_verified); an offer refused: not
# waiting, unreadable, a beacon's id (offer_refused_not_armed, offer_refused_invalid, offer_refused_not_an_irk); a Save:
# the key saved, or one PadSpan already had (saved, saved_again), refused for want of a backup or by the key store
# (save_backup_failed, save_refused); a Home Assistant person made by it (person_new); the person's tracker given at
# once, left for when the phone is heard, or not given (tracker_now, tracker_later, tracker_none), and one left for
# later given once the phone was heard (tracker_given). The keys it saves count apart in health.irks_by_source
# ("key_reader").
KEY_READER_WORDS: tuple[str, ...] = ("armed", "offer", "offer_verified", "offer_refused_not_armed", "offer_refused_invalid",
                                     "offer_refused_not_an_irk", "saved", "saved_again", "save_backup_failed",
                                     "save_refused", "person_new", "tracker_now", "tracker_later", "tracker_none",
                                     "tracker_given")
KEY_READER_EVENTS: frozenset[str] = frozenset(f"key_reader:{w}" for w in KEY_READER_WORDS)
# The PadSpan iPhone app's side in Home Assistant. Its page opened (app_page:opened, lights_panel.js _screenReport, once
# a page load, two and a half minutes in, as the screens are counted; the page is never a wall screen, so not among them). Walk for true positions (lidar_walk.py): a walk started;
# a start refused: not a room scan, the scan not placed, the phone not heard (start_refused_no_scan,
# start_refused_not_placed, start_refused_unknown_device); a Stop saved, by the points it added in bands, or none
# (saved_1_5, saved_6_20, saved_21_up, saved_none), and one that left poses out for being off the scan's floor
# (off_floor); a Stop refused: PadSpan loading, the scan not placed or gone, no backup (stop_refused_not_ready,
# stop_refused_not_placed, stop_refused_no_scan, backup_failed); a start or a Stop refused because the scan's plan was
# moved to another floor and not lined up there since (start_refused_line_up_here, stop_refused_line_up_here: 2026-12-28,
# counted apart from not placed); a walk ended unsaved: the app silent an hour, a new walk
# of the same phone, a save that failed partway (ended_silent, ended_replaced, ended_failed); a scan's placement read
# again (arkit_read). And a LiDAR walk removed on the Cleanup card (robot_cleanup:walk_removed, cleanup.async_act).
LIDAR_WALK_WORDS: tuple[str, ...] = ("started", "start_refused_no_scan", "start_refused_not_placed",
                                     "start_refused_unknown_device", "saved_1_5", "saved_6_20", "saved_21_up",
                                     "saved_none", "off_floor", "stop_refused_not_ready", "stop_refused_not_placed",
                                     "stop_refused_no_scan", "backup_failed", "ended_silent", "ended_replaced",
                                     "ended_failed", "arkit_read", "start_refused_line_up_here", "stop_refused_line_up_here")
IPHONE_APP_EVENTS: frozenset[str] = frozenset({"app_page:opened", "robot_cleanup:walk_removed"}
                                              | {f"lidar_walk:{w}" for w in LIDAR_WALK_WORDS})
# Backups before presses that change calibration (calibration_store.async_backup_first, 0.38.371-374): a press refused
# because calibration's backup could not be made, whichever press it was (refused: a tool, the verifier, a walk, a map's
# delete, a robovac's Undo); of those, a map's delete (map_delete_refused) and a robovac's Undo (undo_refused); and a
# map's delete refused while calibration was still loading (map_delete_not_loaded, ws_maps._refused_for). Each should
# stay near none: a count is a house whose storage could not be written, or a delete pressed during a start.
CAL_BACKUP_WORDS: tuple[str, ...] = ("refused", "map_delete_refused", "undo_refused", "map_delete_not_loaded")
CAL_BACKUP_EVENTS: frozenset[str] = frozenset(f"cal_backup:{w}" for w in CAL_BACKUP_WORDS)
# What a robovac clean may teach, the one rule (robot_beacon_score.refused / drive_rule, 0.38.374), once a clean as it
# is written (robot_beacon._write_outing), only for a clean whose map check passed: its tag came off, so the signal map
# stops at its last reading with the tag on (signal_cut_tag_off), and of those, one whose dock readings are left out
# (dock_left_out); a clean begun under the last clean's standing "fell off" alarm, which counts only from the moment it
# was back on (begun_under_alarm).
# In ROBOT_DWELL_WORDS too, as every robot_dwell word (tests/test_robot_beacon_counters.py).
ROBOT_RULE_WORDS: tuple[str, ...] = ("signal_cut_tag_off", "dock_left_out", "begun_under_alarm")
ROBOT_RULE_EVENTS: frozenset[str] = frozenset(e for e in ROBOT_DWELL_EVENTS if e.split(":", 1)[1] in ROBOT_RULE_WORDS)
# A room scan's press refused, nothing done, because what its card showed has changed since (refused_changed) or its
# page is older than PadSpan (refused_old_page) (scan_history.same_as_shown, 0.38.374): scan_history:* for a place's
# Take, floor_stack:* for Floors stacked's Move and its Undo. In SCAN_HISTORY_WORDS and FLOOR_STACK_WORDS, as every
# word of those families (tests/test_scan_storeys.py).
SCAN_SHOWN_WORDS: tuple[str, ...] = ("refused_changed", "refused_old_page")
SCAN_SHOWN_EVENTS: frozenset[str] = frozenset(f"{f}:{w}" for f in ("scan_history", "floor_stack") for w in SCAN_SHOWN_WORDS)
# The one-time move of PadSpan's entities off ids made from a phone's key onto PadSpan IDs (entity_identity
# .move_to_padspan_ids, 0.38.371), at the start that does it: entities renamed, entities set aside (another held the
# id), devices changed, each counted by its number. Later starts find nothing and count nothing.
ID_RENAME_WORDS: tuple[str, ...] = ("renamed", "aside", "devices")
ID_RENAME_EVENTS: frozenset[str] = frozenset(f"id_rename:{w}" for w in ID_RENAME_WORDS)
# A notice about the house (an alarm, the robovac's beacon, Vacation Mode; presence_coordinator.async_send_follow_notice)
# and what came of it: a target took it (sent), only Home Assistant's own notification showed it (shown), not even that
# (none), or it waited for Home Assistant to finish starting (later). count_house_notice is the one call; shown and none
# are the field signal of an alarm that reached nobody.
HOUSE_NOTICE_KINDS: tuple[str, ...] = ("alarm", "robovac", "vacation")
HOUSE_NOTICE_RESULTS: tuple[str, ...] = ("sent", "shown", "none", "later")
HOUSE_NOTICE_EVENTS: frozenset[str] = frozenset(f"house_notice:{k}:{r}" for k in HOUSE_NOTICE_KINDS for r in HOUSE_NOTICE_RESULTS)
OPTIN_COMPLETE_EVENTS: frozenset[str] = (ATLAS_LAYOUT_SRC_EVENTS | OVERVIEW_TURN_EVENTS | KEY_READER_EVENTS | IPHONE_APP_EVENTS
                                         | CAL_BACKUP_EVENTS | ROBOT_RULE_EVENTS | SCAN_SHOWN_EVENTS | ID_RENAME_EVENTS
                                         | HOUSE_NOTICE_EVENTS)
# Which channel the installed build is (build_info.CHANNEL, stamped by scripts/release.py at each release: "stable" for a
# stable, "beta" for a beta), env.channel, one word: so the stable's houses are read apart from the testers'.
CHANNEL_WORDS: tuple[str, ...] = ("stable", "beta")
# On a day too full for every usage counter, the rarest go first, but a word with one of these anywhere in it last
# (build_payload, _kept_last): a refusal, a failure, a backup that could not be made are what a fix's field signal is.
_KEPT_LAST: tuple[str, ...] = ("refused", "fail", "not_backed_up")


def _kept_last(k: str) -> bool:
    """A refusal or failure word (the reason may follow it), or a house notice that reached no one."""
    return any(w in k for w in _KEPT_LAST) or (k.startswith("house_notice:") and k.endswith((":none", ":shown")))


def count_house_notice(hass: HomeAssistant, kind: str, result: str) -> None:
    """One notice about the house and what came of it (HOUSE_NOTICE_EVENTS): result is the sender's answer, "sent",
    "shown", "later", or "" for none. A kind or result off the lists counts nothing. Never raises, as bump."""
    try:
        event = f"house_notice:{kind}:{result or 'none'}"
    except Exception:  # noqa: BLE001 — counting never changes what PadSpan does (bump)
        _quiet_error("telemetry:count_house_notice")
        return
    bump(hass, event)

# The switches whose ON/OFF is reported (booleans only, by name). Every name
# here must be READ by something outside the settings plumbing — a switch
# that drives nothing is not a feature, and reporting it would put a fiction
# in the data (tests/test_telemetry.py holds the list to that).
_FEATURE_FLAGS: tuple[str, ...] = (
    "quiet_mode", "lights_showcase", "lights_fit_rooms", "lights_hide_untouched",
    "lights_hide_device_codes", "lights_isolux", "lights_automorph_enabled",
    "lights_show_beacons",
    "lights_panel_enabled", "panels_admin_only", "radio_map_enabled", "distortion_map_enabled",
    "occupancy_hybrid_enabled", "rssi_capture_enabled", "forensics_enabled",
    "mac_rotation_bridging", "beacon_profiling_enabled",
    "espresense_mqtt_enabled", "tasmota_ble_enabled", "mqtt_publish_enabled", "bermuda_ignore",
    "phone_wizard_enabled", "overview_show_walls", "overview_show_outdoor",
    "overview_2d_mode", "overview_persistent_pins",
    "walk_to_identify_enabled",
    "adaptive_floor_detection", "apple_auto_classify", "aggressive_ble_reseed",
    "ha_entity_tracker_enabled", "ha_entity_area_enabled", "ha_entity_distance_enabled",
    "ha_entity_scanner_distance_enabled", "ha_entity_occupancy_enabled",
    "tags_room_events_enabled", "tags_nfc_identify_enabled", "tags_phone_autolink_enabled",
    "update_check_enabled", "onboarding_completed",
    "atlas_3d_enabled", "low_memory_mode",
    # Pro: the Atlas as Overview (0.38.137) — whether anyone wants it as the front door.
    "overview_atlas",
)
# 0.38.160's switches, all off by default: whether anyone turns them on.
# Sent ONLY when on (true), so a house that never touches them sends exactly
# the report it always did. The last three are on when non-zero or non-empty,
# reported as on only, never the number or what's in them.
# Setting -> its word in the report (a word of its own: what a setting holds,
# such as the director's entities, never goes, only that it is on).
_FEATURE_ON_ONLY: dict[str, str] = {
    "atlas_live_colours": "live_colours", "atlas_alert_pulse": "alert_pulse",
    "atlas_heatmap_enabled": "heatmap", "subzones_enabled": "subzones",
    # 2026-11-23, off by default: open screens reloaded and spoken to (screens.py).
    "screens_remote_enabled": "screens_remote",
    "room_reason_attribute": "room_reason", "roomplan_import_enabled": "plan_scan_import",
    "wall_fully": "wall_fully", "hold_last_room_s": "room_hold",
    # Calmer 3D at night (2026-12-22, the graphics review's D1, off by default): on only.
    "wall_night_low_fps": "wall_night_low_fps",
    "wall_floor_cycle_s": "wall_floor_cycle", "atlas_3d_director": "director",
    "enhanced_security": "enhanced_security",
    # A backup AI Task is set (Settings → AI): yes only, never which one.
    "atlas_3d_ai_task_backup_entity": "ai_backup",
    # AI map-building research (experimental, 2026-11): on only; an untouched house sends what it always did.
    "ai_plans_enabled": "ai_plans",
    # Build from plans: advanced plan alignment (Claude, experimental, 2026-11): on only.
    "ai_plan_build_enabled": "ai_plan_build",
    # 0.38.178: several wall screens (Settings → Optimize for scale).
    "optimize_for_scale": "scale",
    # #118: a small machine's longer refresh (Settings → Low-power refresh, off by default): on only, never how long.
    "low_power_refresh_s": "low_power_refresh",
    "guest_tags_enabled": "guest_tags",
    # Yesterday at home's morning message (2026-11-25, off by default): on only.
    "yesterday_home_enabled": "yesterday_home",
    # Lights follow people (2026-11-24, off by default): on only.
    "lights_follow_enabled": "lights_follow",
    # Tell a person (2026-12-06, off by default): on only.
    "tell_enabled": "tell",
    # Ripple's Zigbee motion read as Ripple (ripple.py, 2026-11-29, off by default): on only.
    "ripple_enabled": "ripple",
    # Ripple's radio links on the classic layout's Atlas (ripple.py, 2026-12-22, off by default): on only.
    "atlas_ripple_enabled": "ripple_links",
    # 0.38.165's positioning settings, all off by default.
    "positioning_pick_better": "pick_better", "positioning_unsure": "unsure",
    "positioning_sensor_fusion": "fusion",
    # The room's floor decided on its own (robot_beacon_tighten.py, 2026-11-29, off by default): on only.
    "positioning_room_floor": "room_floor",
    # Rooms and walls for the radio (2026-12-21, off by default): the smallest outline wins, a deck or patio is outdoors,
    # the walls' correction learnt by class. On only.
    "positioning_innermost_room": "innermost_room", "positioning_outdoor_rooms": "outdoor_rooms",
    "positioning_wall_materials": "wall_materials",
    # Still things stay where they are (still_watch.py) and the floor by the house's own test (floor_choice.py),
    # 2026-12-14, both off by default: on only.
    "positioning_stay_put": "stay_put", "positioning_floor_choice": "floor_choice",
    # Devices followed on the house's signal map (signal_locator.py, 2026-12-16, off by default): on only.
    "positioning_signal_map": "signal_map",
    # The drawn house's shape in positioning (house_shape.py, 2026-12-21), each off by default: on only.
    "positioning_floor_loss": "floor_loss", "positioning_heights": "room_heights", "positioning_stairs": "stairs_gate",
    # The rooms you can walk between, read by the room vote (room_graph.py, 2026-12-21, off by default): on only.
    "positioning_room_connections": "room_connections",
    # Closed doors are walls for that vote (room_graph.closed_doors, 2026-12-22, off by default): on only.
    "closed_doors_are_walls": "closed_doors",
    # Parked things outside show as Outside (2026-12-21, off by default): on only.
    "positioning_parked_outside": "parked_outside",
    # Held readings count in all of positioning (presence_coordinator._held_longer, 2026-12-25, off by default): on only.
    "positioning_held_readings": "held_readings",
    # 0.38.167: Calibration's Walk a room tab (on by default since 2026-11-22).
    "calibration_room_walk": "room_walk",
    # Themes (0.38.157): Light for everyone, Day on Pro; the stored switch,
    # so a lapsed Pro still says day_theme. theme_palette is in the ENUMS.
    "day_theme": "day_theme", "light_theme": "light_theme",
    # Settings → "Show lengths in feet and inches" (2026-11-12), off by default: on only.
    "units_feet": "units_feet",
}
# Small enumerations reported by value (each from a fixed vocabulary in
# ws_settings; anything unexpected is dropped by assert_shareable's length rule).
_FEATURE_ENUMS: tuple[str, ...] = ("data_mode", "cpu_mode", "lights_automorph_style", "theme_palette")
# Quiet mode's share of objects hidden (env.quiet_hidden, only when it is on).
QUIET_HIDDEN_BUCKETS: tuple[str, ...] = ("lt25", "25_50", "50_75", "gt75")


# Points PadSpan takes by itself from pinned beacons (beacon_auto_calibrate): its ON/OFF alone said nothing, as it was
# on for every house until December 2026 whether anybody had looked or not (on in 76 of 84 reports). So the word is who
# said so (settings_store.auto_points_stamp): "kept" = on because it always was, nobody's choice; "on" / "off" =
# somebody pressed it; "waiting" = the switch on but the house's choice not made, so PadSpan takes none until somebody
# chooses (settings_store.auto_points_state: a calibration file set aside before the choice could be made). A house
# that never had such points and never pressed it sends nothing.
AUTO_POINTS_WORDS: tuple[str, ...] = ("kept", "on", "off", "waiting")


def auto_points_word(settings: dict[str, Any]) -> str | None:
    from .settings_store import auto_points_state  # noqa: PLC0415
    by, on = settings.get("beacon_auto_by"), settings.get("beacon_auto_calibrate") is True
    if auto_points_state(settings) == "waiting":
        return "waiting"
    return ("on" if on else "off") if by == "chosen" else "kept" if by == "kept" and on else None


def _num_or(v: Any, default: float) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


# What each Overview screen is set to (2026-10-22: "show what each
# screen uses if they vary, ... doesn't eat up too much room"): per screen, a
# list of words from OVERVIEW_SET, ONLY for settings changed from
# settings_store's default, and no key at all for a screen on its defaults,
# so most houses send nothing. Never the numbers behind a word. The 3D list
# only while the 3D house is on. Switches the report already sends on their
# own (walls, outdoor, pins, Showcase, live colours, the director...) are not
# repeated. Which screen the Overview actually shows is counted from the
# screen itself (OVERVIEW_EVENTS).
OVERVIEW_SET: dict[str, tuple[str, ...]] = {
    # The floor gap, offset and focus are shared with the Atlas's floor
    # stack; listed once, here.
    "ov_house": ("gap_tight", "gap_wide", "gap_custom", "offset", "one_floor", "trails"),
    "ov_atlas": ("zoom_lt1", "zoom_1_2", "zoom_gt2", "classic", "no_emergency", "no_weather",
                 "weather_lt1", "weather_gt1",
                 "homes",         # the regrouped Atlas, "five homes", as the house's setting (atlas_layout_homes)
                 # How long a temperature or humidity stays shown (atlas_reading_fresh_h, 1 by default: 1, 2, 4 or 6 h).
                 "reading_2h", "reading_4h", "reading_6h"),
    "ov_3d": ("q_low", "q_high", "people", "tags", "library", "contrast", "no_weather", "look_own", "look_studio"),
}


def _overview_features(settings: dict[str, Any]) -> dict[str, Any]:
    """features' per-screen lists (see OVERVIEW_SET); {} on defaults."""
    g = settings.get
    gap = _num_or(g("overview_iso_floor_gap"), 150)
    zoom = _num_or(g("overview_iso_zoom"), 1.0)
    house = []
    if gap != 150:
        house.append("gap_tight" if gap < 120 else "gap_wide" if gap > 180 else "gap_custom")
    if _num_or(g("overview_iso_horiz_gap"), 0) != 0:
        house.append("offset")
    if _num_or(g("overview_iso_focus"), 0) != 0:   # 0 = All floors
        house.append("one_floor")
    if g("overview_show_trails") is True:
        house.append("trails")
    atlas = []
    if zoom != 1.0:
        atlas.append("zoom_lt1" if zoom < 1.0 else "zoom_1_2" if zoom <= 2.0 else "zoom_gt2")
    if g("atlas_layout_v2") is False:
        atlas.append("classic")
    elif g("atlas_layout_homes") is True:          # editions.js atlasLayoutOf: regrouped only on the rail layout
        atlas.append("homes")
    if g("atlas_emergency_button") is False:
        atlas.append("no_emergency")
    if g("atlas_weather_enabled") is False:
        atlas.append("no_weather")
    else:
        ws = _num_or(g("atlas_weather_strength"), 1.0)
        if ws != 1.0:
            atlas.append("weather_lt1" if ws < 1.0 else "weather_gt1")
    # The house's window for readings (sensor_reports.py): reading_reported:shown reads by it.
    if g("atlas_reading_fresh_h") in (2, 4, 6) and not isinstance(g("atlas_reading_fresh_h"), bool):
        atlas.append(f"reading_{int(g('atlas_reading_fresh_h'))}h")
    d3 = []
    if g("atlas_3d_enabled") is True:
        q = g("atlas_3d_quality")
        if q in ("low", "high"):
            d3.append("q_" + q)
        d3 += [w for w, k in (("people", "atlas_3d_people"), ("tags", "atlas_3d_tags"),
                              ("library", "atlas_3d_library"), ("contrast", "atlas_3d_contrast")) if g(k) is True]
        if g("atlas_3d_weather") is False:
            d3.append("no_weather")
        if g("atlas_3d_look") == "own":
            d3.append("look_own")
        elif g("atlas_3d_look") == "studio":
            d3.append("look_studio")
    return {k: v for k, v in (("ov_house", house), ("ov_atlas", atlas), ("ov_3d", d3)) if v}


def _quiet_hidden(obj_list: list[Any], followed: Any) -> str | None:
    """Share of the snapshot's objects quiet mode hides (not labelled,
    identified or followed), bucketed; None with no objects."""
    objs = [o for o in obj_list if isinstance(o, dict)]
    if not objs:
        return None
    fol = {str(a).upper() for a in (followed or []) if a}
    hidden = sum(1 for o in objs if not o.get("user_label") and not o.get("identified")
                 and str(o.get("address") or o.get("key") or "").upper() not in fol)
    share = hidden / len(objs)
    return "lt25" if share < 0.25 else "25_50" if share < 0.5 else "50_75" if share < 0.75 else "gt75"

# Saved Showcase "look" presets (Mapping -> Lights) — the owner: "add presets and
# their components into the opt-in records" so popular combinations across
# installs can surface as a shared "Top 10" pulldown (see popular_presets.py
# and server/popular_presets.php). Every one of these fields is already the
# same trust tier as the live lights_automorph_style/lights_showcase_theme
# ENUMS reported in `features` above — a theme key, a style key, a few
# booleans, three small numbers — just captured as a considered, SAVED
# combination rather than momentary state. A preset's user-typed NAME is
# never included: it is the one field on a preset a person could put
# something personal into, and popularity only needs the values.
_PRESET_VALUE_KEYS: tuple[str, ...] = (
    "lights_showcase", "lights_showcase_theme", "lights_fit_rooms",
    "lights_isolux", "lights_show_beacons", "lights_hide_device_codes",
    "lights_hide_untouched", "lights_automorph_enabled",
    "lights_automorph_room_pct", "lights_automorph_hardness",
    "lights_automorph_style", "lights_automorph_subtlety",
)
# Even though up to 50 presets can be saved, only a courtesy sample is
# shared — plenty for popularity counting, nowhere near the whole list.
_PRESET_SHARE_CAP = 10

# Load and hardware — 2026-09-29: "Add load numbers and CPU info to
# opt-in for this type of decision in future", "need to watch the pi installs
# for max outs". perf_sampler.py measures; this is what of it may leave, and
# assert_shareable holds env.hw and health.perf to exactly these keys and
# words (_check_load_sections) — a closed list, like EVENTS, and nested under
# keys the receiver already allows (server/telemetry.php refuses any new
# top-level key, and a receiver not redeployed would drop every report).
HW_VALUES: dict[str, tuple[str, ...]] = {
    "ram": ("1g", "2g", "4g", "8g", "16g", "16g+", "unknown"),      # up to N GB
    "arch": ("x86_64", "x86", "aarch64", "armv7", "armv6", "other", "unknown"),
    "install": ("os", "supervised", "container", "core", "other", "unknown"),
    "board": ("rpi2", "rpi3", "rpi4", "rpi5", "rpi_other", "green", "yellow", "odroid", "tinker",
              "khadas", "vm", "generic_x86_64", "generic_aarch64", "other", "unknown"),
}
HW_MAX_CPUS = 64                     # "64" reads "64 or more"
# Report name → (perf_sampler metric, statistics). `_pc` values are whole
# percents, everything else two significant figures; `per_h` is how many per
# hour over the window. Memory available reports its LOW end — that is where
# a machine runs out. A metric with nothing measured is left out (a machine
# without /proc has no memory figures); `samples` says how much of the window
# the once-a-minute sampler covered, and `over` how many of those samples hit
# each limit (perf_sampler.OVER_*: load above 1 per CPU, HA above 90% of one
# core, under 10% memory available, loop lag over 1 s).
PERF_METRICS: dict[str, tuple[str, tuple[str, ...]]] = {
    "load_pc": ("load", ("p50", "p95", "max")),        # 1-min load per CPU
    "cpu_pc": ("cpu", ("p50", "p95", "max")),          # HA's process, of one core
    "cpu_all_pc": ("cpu", ("p50", "p95", "max")),      # ... of all cores
    "rss_mb": ("rss", ("p50", "max")),                 # HA's process
    "mem_avail_pc": ("mem", ("p50", "p05", "min")),    # host
    "swap_mb": ("swap", ("p50", "max")),               # host, used
    "lag_ms": ("lag", ("p50", "p95", "max")),          # event loop
    "snap_ms": ("snap", ("p50", "p95", "max", "per_h")),    # live snapshot build
    "cycle_ms": ("cycle", ("p50", "p95", "max", "per_h")),  # presence poll (incl. its snapshot fetch)
    # Issue #91: the per-object pipeline inside that poll, how many objects
    # it smoothed and how many it listed as background (unidentified, not
    # heard for a minute), and the Lost & Found records held — whether the
    # skip is doing its job, and that nothing grows without end.
    "loop_ms": ("loop", ("p50", "p95", "max")),
    # The snapshot build by phase: Bluetooth fetch, the walk over Home
    # Assistant's states and registries, the object list (history replay,
    # dedup), enrichment — and how many HA states there are. A third of the
    # installs reporting take 1.4-18 s per build, all with Bermuda installed.
    "snap_ble_ms": ("snap_ble", ("p50", "p95")),
    "snap_ha_ms": ("snap_ha", ("p50", "p95")),
    "snap_objects_ms": ("snap_objects", ("p50", "p95")),
    "snap_enrich_ms": ("snap_enrich", ("p50", "p95")),
    # 0.38.133: "ha" was 90%+ of every slow build in the reports (13-16 s on
    # two VMs with ~5k states, where 12k states elsewhere take 60 ms). Its CPU
    # time (it never awaits) says whether that is PadSpan's own work or the
    # process starved by other threads; its parts say which walk it is.
    "snap_ha_cpu_ms": ("snap_ha_cpu", ("p50", "p95")),
    "snap_ha_areas_ms": ("snap_ha_areas", ("p50", "p95")),
    "snap_ha_tags_ms": ("snap_ha_tags", ("p50", "p95")),
    "snap_ha_radios_ms": ("snap_ha_radios", ("p50", "p95")),
    # #118: the build runs off the event loop but for its steps that must be
    # on it (the receivers' caches, Home Assistant's registries, the stores);
    # how long those held the loop, a build at a time. Next to snap: whether
    # a slow build still stalls Home Assistant.
    "snap_loop_ms": ("snap_loop", ("p50", "p95", "max")),
    # HA's registries (devices, entity rows) and the most devices sharing one
    # name: the receiver match was quadratic in that (4,000 → 1.5 s a build,
    # fixed 0.38.136); whether that shape is what slows the "ha" phase.
    "ha_devices_n": ("ha_devices", ("max",)),
    "ha_entities_n": ("ha_entities", ("max",)),
    "dev_same_name_max": ("dev_dup", ("max",)),
    # Per-receiver minimum signal (opt-in, 0.38.139): readings each poll kept
    # out of positioning, while any receiver has a floor set.
    "floor_dropped_n": ("floor_drop", ("p50", "max")),
    # How steady the house's own (identified) objects sit, per poll: how many,
    # the share with no room, receivers hearing each in the last 30 s, and room
    # changes per hour (all of them; per object = that over pos_objects_n).
    # The first measure in the report of whether positioning is any good.
    "pos_objects_n": ("pos_n", ("p50",)),
    "pos_unknown_pc": ("pos_unk", ("p50", "p95")),
    "pos_heard_n": ("pos_heard", ("p50",)),
    "pos_room_changes": ("pos_chg", ("per_h",)),
    # 0.38.165, each only while its setting is on: the share of the house's
    # objects marked unsure per poll (positioning_unsure), and polls where
    # motion sensors / usual moves changed a room (positioning_sensor_fusion).
    "pos_unsure_pc": ("pos_unsure", ("p50", "p95")),
    "fusion_changes": ("fusion_chg", ("per_h",)),
    # Occupancy estimates: Unknown phones counted, and confidence (0 low,
    # 1 medium, 2 high) and estimates per hour — phones through a wall.
    "occ_unknown_n": ("occ_unk", ("p50", "max")),
    "occ_conf": ("occ_conf", ("p50", "per_h")),
    # What the corrected wearable company numbers moved: addresses an estimate
    # counted because of them, addresses it no longer counted, and how many
    # people more or fewer the estimate says than the old numbers would. Only
    # from a house where it happened.
    "occ_wear_gain_n": ("occ_wear_gain", ("max", "per_h")),
    "occ_wear_lost_n": ("occ_wear_lost", ("max", "per_h")),
    "occ_wear_more_n": ("occ_wear_more", ("max",)),
    "occ_wear_fewer_n": ("occ_wear_fewer", ("max",)),
    "ha_states_n": ("states", ("max",)),
    # Bermuda troubleshooting (perf_sampler.padspan_sizes): its entities and
    # receiver devices, HA entities taken as tag candidates, and saved tags
    # that resolve to nothing (each one a walk over every state, per build).
    "bermuda_entities_n": ("bermuda_ents", ("max",)),
    "bermuda_devices_n": ("bermuda_rcv", ("max",)),
    "tag_candidates_n": ("tag_cands", ("max",)),
    "saved_tags_missing_n": ("saved_missing", ("max",)),
    # BLE/private-BLE objects merged into an iBeacon by their HA device in one
    # build — the match that never fired before 0.38.109; a large number here
    # would mean it merges more than it should.
    "merged_by_device_n": ("dev_merged", ("max",)),
    # The merges that go by a guess (same name, same maker data), what the guard
    # kept out of one (labelled, saved, pinned or calibrated), and how many BLE
    # objects a radio has given an address type. Read these before the merge
    # test itself changes. A house with no merges sends only the last.
    "merge_same_name_n": ("merge_name", ("max",)),
    "merge_same_data_n": ("merge_data", ("max",)),
    "merge_held_n": ("merge_held", ("max",)),
    "type_known_pc": ("type_known_pc", ("p50",)),
    # Object history rows on a non-resolvable private address (#91): someone's
    # only, a handful at most, once the strangers are gone (12,021 on one
    # install before).
    "nrpa_history_n": ("nrpa_hist", ("max",)),
    # A big crowd (#91, past 2,000 strangers in the history): the strangers
    # not heard for 15 minutes that the live update leaves out, loaded only
    # on request. objects_n still counts them; with snap_json_mb and
    # history_n this is the change seen from each house. Absent below.
    "objects_held_n": ("obj_held", ("p50", "max")),
    "smoothed_n": ("smoothed", ("p50", "max")),
    "background_n": ("background", ("max",)),
    "lostfound_n": ("lostfound", ("max",)),
    # PadSpan's own size (perf_sampler.padspan_sizes). 2026-10-05: the
    # low-memory version forces a safe maximum object count, and picking it
    # takes how many objects an install holds, what one costs and how fast a
    # busy street adds them — beside the RAM and memory figures above.
    "objects_n": ("objects", ("p50", "max")),          # in the live snapshot
    "history_n": ("history", ("p50", "max")),          # object history entries
    "obj_kb": ("obj_kb", ("p50", "max")),              # one history entry, estimated
    "history_mb": ("history_mb", ("p50", "max")),      # the whole history, estimated
    "ble_addrs_n": ("ble_addrs", ("p50", "max")),      # Bluetooth cache addresses
    "ble_mb": ("ble_mb", ("p50", "max")),              # the cache, estimated
    "ble_new_per_h": ("ble_new", ("p50", "max")),      # addresses new to it, per hour
    "ble_old_pc": ("ble_old", ("p50", "max")),         # share not heard for 15 min
    "esp_addrs_n": ("esp_addrs", ("p50", "max")),      # ESPresense cache addresses
    # The live snapshot: held between builds (a build holds a second one
    # while it runs), its size as JSON — what every open panel is sent every
    # 5 s — and how many of those requests an hour.
    "snap_held_mb": ("snap_mb", ("p50", "max")),
    "snap_json_mb": ("snap_json_mb", ("p50", "max")),
    "snap_req_per_h": ("snap_req", ("p50", "max")),
    # Home Assistant while each kind of view is on a screen (perf_sampler.
    # VIEW_CLASSES, from the panels' heartbeat; "none": no panel on a screen):
    # whether the Atlas or the 3D house (Live Aboard, "sim") costs the HA
    # machine anything, which decides whether a low-memory machine can keep
    # them. `n`: minutes, to the nearest 10.
    **{f"{v}_{m}": (f"{s}@{v}", st) for v in ("atlas", "sim", "other", "none")
       for m, s, st in (("cpu_pc", "cpu", ("p95", "n")), ("lag_ms", "lag", ("p95",)), ("rss_mb", "rss", ("max",)))},
}
PERF_OVER: tuple[str, ...] = ("load", "cpu", "mem", "lag")
# health.runs (perf_sampler.RunLog): Home Assistant starts since the last
# report, how many followed an unclean end (killed — out of memory, power),
# and the worst of each RUN_PEAKS value across all those runs. Kept on disk,
# because a run that dies takes the in-memory window with it.
RUNS_KEYS: tuple[str, ...] = ("starts", "unclean", "rss_mb", "mem_avail_pc", "swap_mb",
                              "objects_n", "history_n", "ble_addrs_n")

# What a report may contain at the top level — anything else is a bug.
_TOP_KEYS: frozenset[str] = frozenset({
    "schema", "install_id", "day", "version", "edition", "tier", "ha_version",
    "python", "env", "features", "usage", "health", "errors", "presets",
    "country", "language", "licence_group", "addons",
})
# One licence's homes, together: a code made from the key, never the key.
_GROUP_RE = re.compile(r"[0-9a-f]{16}")


def licence_group(key: str) -> str | None:
    """The licence's group code for the report (None without a key)."""
    k = str(key or "").strip().upper()
    if not k:
        return None
    import hashlib  # noqa: PLC0415
    return hashlib.sha256(("padspan-licence-group|" + k).encode()).hexdigest()[:16]
# HA's configured country (ISO 3166 alpha-2) and language (a short BCP 47
# tag: "en", "en-GB", "zh-Hant", "es-419"). Anything else is left out.
_COUNTRY_RE = re.compile(r"[A-Z]{2}")
_LANGUAGE_RE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,4})?")

# Identifier shapes that must never appear in any value.
_MAC_RE = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:\-.][0-9A-Fa-f]{2}){5}\b|\b[0-9A-Fa-f]{12}\b")   # 48:87:…, 48-87-…, 48.87.…, 48872D9DBC88
_UUID_RE = re.compile(r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b")
_HEX32_RE = re.compile(r"\b[0-9A-Fa-f]{32}\b")
_KEY_RE = re.compile(r"\bPSPAN-[A-Z0-9-]{8,}\b", re.I)
_IPV4_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_IPV6_RE = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}\b")
_ENTITY_RE = re.compile(r"\b[a-z_]{2,}\.[a-z0-9_]{2,}\b")          # light.kitchen_valance, sensor.x
# Contact details belong to "Become a tester" (tester.py), never to this report.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


# ── counting ─────────────────────────────────────────────────────────────────

def enabled(hass: HomeAssistant) -> bool:
    """Whether the house opted in. No hass at all (a test's engine made without one): off, as a house that never
    opted in; and off when its settings cannot be read. Never raises (callers ask it beside real work, as bump)."""
    try:
        st = (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(DATA_SETTINGS)
        return bool((st.data if st else {}).get("telemetry_enabled", False))
    except Exception:  # noqa: BLE001 — not known to be on: off
        _quiet_error("telemetry:enabled")
        return False


def event_allowed(name: str) -> bool:
    if name in OPTIN_COMPLETE_EVENTS or name in PHONE_TAGS_EVENTS:
        return True
    return (name in EVENTS or name in TAB_EVENTS or name in UI_ERRORS or ui_error_at_allowed(name) or name in OFFER_EVENTS
            or name in ROBOT_ATLAS_EVENTS
            or name in WEATHER_EVENTS or name in HOUSE3D_EVENTS or name in PHOTO_EVENTS or name in STAIR_EVENTS or name in READING_EVENTS
            or name in PLAN_AI_EVENTS or name in AI_USAGE_EVENTS or name in PLAN_BUILD_EVENTS
            or name in CLIENT_EVENTS or name in GFX_FIX_EVENTS or name in SCREEN_EVENTS or name in OVERVIEW_EVENTS or name in TIP_EVENTS
            or name in ATLAS_RAIL_EVENTS or name in ATLAS_HOMES_EVENTS or name in ATLAS_CTL_EVENTS
            or name in CAL_RESULTS_EVENTS or name in RADIO_VERIFY_EVENTS or name in SETUP_EVENTS or name in OPEN_EDGE_EVENTS or name in PLANS_TOOL_EVENTS
            or name in AI_WIZARD_EVENTS or name in SCALE_NUDGE_EVENTS or name in PLAN_UPLOAD_EVENTS
            or name in WIZARD_DRAW_EVENTS or name in ROUGH_PLAN_EVENTS or name in PLAN_CARRY_EVENTS or name in FIT_SUGGEST_EVENTS
            or name in SCAN_CORRECT_EVENTS or name in SCAN_GUESS_EVENTS or name in SCAN_OUTLINE_EVENTS or name in SCAN_LOFTS_EVENTS
            or name in SCAN_STOREY_EVENTS or name in SCAN_STAIRS_EVENTS or name in SCAN_HISTORY_EVENTS or name in FLOOR_STACK_EVENTS
            or name in TEAM_CARD_EVENTS or name in TEAM_SWITCH_EVENTS
            or name in ROBOT_RUN_EVENTS or name in ALARM_BUTTON_EVENTS or name in PRESET_BAR_EVENTS or name in OVERVIEW_UI_EVENTS or name in ROBOT_WIFI_EVENTS
            or name in ROBOT_DRIVER_EVENTS
            or name in ROBOT_LINK_EVENTS
            or name in ROBOT_DWELL_EVENTS
            or name in ROBOT_LEVEL_EVENTS
            or name in ROBOT_START_MODE_EVENTS
            or name in ROBOT_HOME_EVENTS
            or name in ROBOT_CLEANUP_EVENTS
            or name in RADIO_MODEL_EVENTS
            or name in FLOOR_CHOICE_EVENTS
            or name in HOUSE_SHAPE_EVENTS
            or name in STAY_PUT_EVENTS
            or name in ROOM_CONNECTIONS_EVENTS
            or name in RADAR_DISTANCE_EVENTS
            or name in PARKED_OUTSIDE_EVENTS
            or name in ALERT_SENT_EVENTS
            or name in ALERT_PLACES_EVENTS
            or name in HELD_READINGS_EVENTS
            or name in LOCATION_EVENTS
            or name in ROBOT_TIGHTEN_EVENTS
            or name in ROBOT_FOUND_EVENTS
            or name in ROOM_RULES_EVENTS or name in WALL_FIX_EVENTS or name in LINKED_DOOR_EVENTS
            or name in STARTER_HOUSE_EVENTS or name in YESTERDAY_HOME_EVENTS or name in LIGHTS_FOLLOW_EVENTS or name in SHARE_REPLAY_EVENTS
            or name in ROOM_CONTROLS_EVENTS or name in ENERGY_EVENTS or name in ADDON_EVENTS or name in FEATURE_TIP_EVENTS
            or name in TRIAL_END_CARD_EVENTS or name in TELL_EVENTS or name in LICENCE_EVENTS)


def bump(hass: HomeAssistant, event: str, n: int = 1) -> bool:
    """Count one occurrence. Silently ignored when off or unknown.

    Cheap enough to call from any write path: a dict increment when on, one
    lookup when off. Returns whether it counted.

    Never raises (2026-12-26): it is called right beside real work all over PadSpan (an alert's send, a tag's arrival,
    a saved label), most often unwrapped, and a counter that raised could lose that work. Whatever it is given (a name
    that is not a word, an amount that is not a number) and whatever state the counters are in (missing, damaged), a
    failure counts nothing, leaves every count as it was and is noted (quiet_errors, telemetry:bump). The save after a
    count never raises either (_persist_counters).
    """
    try:
        if not event_allowed(event) or not enabled(hass):
            return False
        add = max(1, int(n))
        counters: dict[str, int] = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_COUNTERS, {})
        total = int(counters.get(event, 0)) + add      # worked out first: a damaged count is never written over
        counters[event] = total
    except Exception:  # noqa: BLE001 — counting never changes what PadSpan does
        _quiet_error("telemetry:bump")
        return False
    _persist_counters(hass)
    return True


_DATA_SCREENS = "telemetry_screens"
_DATA_SCREENS_TAKEN = "telemetry_screens_taken"   # the last window's, until its report is sent
# Each screen's own words (2026-10-22: "first 5 screens in a house"):
# what its Overview drew, its kind of panel window, its resolution and kind
# of device. Kept per screen id for the window; the report gets the lists
# only (env.screens), never an id, and only from a house with two or more.
_DATA_SCREEN_WORDS = "telemetry_screen_words"
_DATA_SCREEN_WORDS_TAKEN = "telemetry_screen_words_taken"
SCREENS_LISTED = 5
_SCREEN_WORDS_MAX = 12


def screen_word(event: str) -> str | None:
    """The word an event gives its screen's list, or None."""
    if event in OVERVIEW_EVENTS:
        return event.split(":", 1)[1]
    if event in CLIENT_EVENTS and event.startswith(("client_screen:res_", "client_screen:kind_")):
        return event.split(":", 1)[1]
    if event in SCREEN_EVENTS and event.startswith("wall_screen:"):
        _, panel, kind = event.split(":")
        return f"{'atlaspage' if panel == 'atlas' else panel}_{kind}"
    return None


SCREEN_WORDS: frozenset[str] = frozenset(
    w for w in (screen_word(e) for e in OVERVIEW_EVENTS | CLIENT_EVENTS | SCREEN_EVENTS) if w)


def note_screen_word(hass: HomeAssistant, screen: str, event: str) -> None:
    """Add `event`'s word to this screen's list (the first five screens)."""
    w = screen_word(event)
    if not w or not isinstance(screen, str) or not re.fullmatch(r"[0-9a-f]{16}", screen):
        return
    lists: dict[str, list[str]] = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_SCREEN_WORDS, {})
    if screen not in lists:
        if len(lists) >= SCREENS_LISTED:
            return
        lists[screen] = []
    if w not in lists[screen] and len(lists[screen]) < _SCREEN_WORDS_MAX:
        lists[screen].append(w)


def _screens_listed(lists: Any) -> list[list[str]] | None:
    """env.screens: each screen's words, sorted; None under two screens."""
    if not isinstance(lists, dict) or len(lists) < 2:
        return None
    return sorted(sorted(v) for v in lists.values())


def note_screen(hass: HomeAssistant, screen: str, event: str = "client_screen_seen") -> bool:
    """Whether this screen (a browser's random id) is new for `event` in
    this report's window: client_screen_seen and each client_screen:* word
    count a screen once per report. Only the counts leave the box; the ids
    are forgotten with the window."""
    if not isinstance(screen, str) or not re.fullmatch(r"[0-9a-f]{16}", screen):
        return False
    seen: set[str] = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_SCREENS, set())
    key = f"{event}|{screen}"
    if key in seen or len(seen) >= 2000:
        return False
    seen.add(key)
    return True


# How much of the day the house's busiest single screen showed PadSpan (the
# owner, 2026-11-22: "get it so people want it up on one screen all the
# time"; one display at 90% or better is a dashboard adopted fully). The
# once-a-minute client_fps heartbeat carries its screen's id; each id's
# minutes are tallied for the window, all hours and 07:00-23:00 in Home
# Assistant's time zone, and kept with the window's counters on disk. The
# report gets only the busiest screen's minutes and the window's length
# (env.top_screen), never an id; the ids are forgotten with the window.
_DATA_SCREEN_MIN = "telemetry_screen_min"              # id -> [minutes, minutes 07-23]
_DATA_SCREEN_MIN_TAKEN = "telemetry_screen_min_taken"
_DATA_WINDOW_START = "telemetry_window_start"          # when this window began (epoch s)
_DATA_WINDOW_START_TAKEN = "telemetry_window_start_taken"
_DATA_SCREEN_BEAT = "_telemetry_screen_beat"           # id -> its last counted heartbeat
SCREEN_BEAT_MIN_S = 50          # faster than this: a second window in the same browser
_SCREEN_MIN_MAX = 50            # screens tallied per window
TOP_SCREEN_KEYS: tuple[str, ...] = ("min", "window_min", "min_7_23", "window_min_7_23")
_ID_RE = re.compile(r"[0-9a-f]{16}")


def _ha_tz(hass: HomeAssistant) -> Any:
    """Home Assistant's time zone, or UTC without one."""
    from zoneinfo import ZoneInfo  # noqa: PLC0415
    try:
        return ZoneInfo(getattr(getattr(hass, "config", None), "time_zone", None) or "UTC")
    except (KeyError, ValueError, TypeError):      # no zone by that name (ZoneInfoNotFoundError is a KeyError): UTC
        return timezone.utc


def _in_7_23(ts: float, tz: Any) -> bool:
    return 7 <= datetime.fromtimestamp(ts, tz).hour < 23


def minutes_7_23(start: float, end: float, tz: Any) -> int:
    """Whole minutes between `start` and `end` that fall from 07:00 to 23:00
    local time in `tz` (each local day's own, so a change of clocks is kept)."""
    if end <= start:
        return 0
    total = 0.0
    d = datetime.fromtimestamp(start, tz).date()
    last = datetime.fromtimestamp(end, tz).date()
    while d <= last:
        lo = max(start, datetime(d.year, d.month, d.day, 7, tzinfo=tz).timestamp())
        hi = min(end, datetime(d.year, d.month, d.day, 23, tzinfo=tz).timestamp())
        total += max(0.0, hi - lo)
        d += timedelta(days=1)
    return int(total // 60)


def _window_start(hass: HomeAssistant) -> float:
    dom = hass.data.setdefault(DOMAIN, {})
    start = dom.get(_DATA_WINDOW_START)
    if not isinstance(start, (int, float)) or isinstance(start, bool):
        start = dom[_DATA_WINDOW_START] = time.time()
    return float(start)


def note_screen_minute(hass: HomeAssistant, screen: str, now: float | None = None) -> bool:
    """One heartbeat from this screen: one minute of PadSpan on it, unless
    the screen's last counted one was under SCREEN_BEAT_MIN_S ago. Whether
    it counted."""
    if not isinstance(screen, str) or not _ID_RE.fullmatch(screen):
        return False
    now = time.time() if now is None else float(now)
    dom = hass.data.setdefault(DOMAIN, {})
    _window_start(hass)
    beats: dict[str, float] = dom.setdefault(_DATA_SCREEN_BEAT, {})
    last = beats.get(screen)
    if last is not None and 0 <= now - last < SCREEN_BEAT_MIN_S:
        return False
    tally: dict[str, list[int]] = dom.setdefault(_DATA_SCREEN_MIN, {})
    if screen not in tally:
        if len(tally) >= _SCREEN_MIN_MAX:
            return False
        tally[screen] = [0, 0]
    beats[screen] = now
    tally[screen][0] += 1
    if _in_7_23(now, _ha_tz(hass)):
        tally[screen][1] += 1
    return True


def _merge_screen_min(into: dict[str, list[int]], more: Any) -> dict[str, list[int]]:
    """`into` plus `more`'s minutes per screen (a saved file's: checked)."""
    out = {k: list(v) for k, v in into.items()}
    for sid, v in (more if isinstance(more, dict) else {}).items():
        if (not isinstance(sid, str) or not _ID_RE.fullmatch(sid) or not isinstance(v, list) or len(v) != 2
                or not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in v)):
            continue
        if sid not in out:
            if len(out) >= _SCREEN_MIN_MAX:
                continue
            out[sid] = [0, 0]
        out[sid] = [out[sid][0] + v[0], out[sid][1] + v[1]]
    return out


def top_screen(tally: Any, start: Any, end: float, tz: Any) -> dict[str, int] | None:
    """env.top_screen: the busiest screen's minutes, all hours and 07-23,
    each capped at the window's length, and the window's length for both."""
    if not isinstance(start, (int, float)) or isinstance(start, bool):
        return None
    window = max(0, int((end - start) // 60))
    window_day = minutes_7_23(float(start), end, tz)
    rows = list((tally or {}).values()) if isinstance(tally, dict) else []
    return {"min": min(window, max((r[0] for r in rows), default=0)), "window_min": window,
            "min_7_23": min(window_day, max((r[1] for r in rows), default=0)), "window_min_7_23": window_day}


# The window's counters on disk too (0.38.177): they lived only in memory, so
# a restart before the day's report took them with it. A house restarted four
# times on the day its calibration points went to zero, and its report could
# not say whether anyone had cleared them. Saved two minutes after a count;
# taken and given back like the in-memory ones; read back once per start.
COUNTERS_STORE_KEY = "padspan_ha.telemetry_counters"
_DATA_COUNTERS_STORE = "_telemetry_counters_store"
COUNTERS_SAVE_DELAY_S = 120


def _counters_store(hass: HomeAssistant) -> Any:
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(_DATA_COUNTERS_STORE)
    if st is None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        st = dom[_DATA_COUNTERS_STORE] = Store(hass, 1, COUNTERS_STORE_KEY)
    return st


_DATA_COUNTERS_SAVE_DUE = "_telemetry_counters_save_due"


def _persist_counters(hass: HomeAssistant, now: bool = False) -> None:
    """Save the window now, or once within COUNTERS_SAVE_DELAY_S of a count.
    Not Store.async_delay_save: that restarts its wait on every call, and on
    a house counting every few seconds (irk_unresolved_rpa) it never saved."""
    # Only ever on Home Assistant's event loop. bump() can be called from code
    # running in a worker thread, and there async_call_later and
    # async_create_task are refused: the save was created and never run
    # (a real house, 2026-10-29: "calls hass.async_create_task from a thread
    # other than the event loop", telemetry.py _due, since 0.38.177).
    try:
        tid = getattr(hass, "loop_thread_id", None)
        if isinstance(tid, int) and threading.get_ident() != tid:
            hass.loop.call_soon_threadsafe(_persist_counters, hass, now)
            return
        dom = hass.data.setdefault(DOMAIN, {})
        st = _counters_store(hass)

        def _snap() -> dict:
            out: dict[str, Any] = {"counters": dict(dom.get(_DATA_COUNTERS) or {})}
            if dom.get(_DATA_SCREEN_MIN):
                out["screen_min"] = {k: list(v) for k, v in dom[_DATA_SCREEN_MIN].items()}
            if isinstance(dom.get(_DATA_WINDOW_START), (int, float)):
                out["window_start"] = dom[_DATA_WINDOW_START]
            # How each phone is followed and how well (phone_report.py), only once it has counted.
            from . import phone_report as _phones  # noqa: PLC0415
            _ph = _phones.saved(hass)
            if _ph:
                out["phones"] = _ph
            return out
        if now:
            hass.async_create_task(st.async_save(_snap()))
            return
        if dom.get(_DATA_COUNTERS_SAVE_DUE):
            return
        from homeassistant.helpers.event import async_call_later  # noqa: PLC0415

        # A callback: without it Home Assistant runs a plain function given
        # to async_call_later in a worker thread, where creating the task is refused.
        @callback
        def _due(_now: Any = None) -> None:
            dom[_DATA_COUNTERS_SAVE_DUE] = False
            hass.async_create_task(st.async_save(_snap()))
        dom[_DATA_COUNTERS_SAVE_DUE] = True
        async_call_later(hass, COUNTERS_SAVE_DELAY_S, _due)
    except Exception as err:  # noqa: BLE001 — counting must never fail anything
        _quiet_error("telemetry:persist_counters")
        _LOGGER.debug("Telemetry counters not saved: %s", err)


def merge_saved_counters(counters: dict[str, int], saved: Any) -> dict[str, int]:
    """The in-memory window plus what the last run had saved, names still on
    the closed list only (a name dropped from it since is not sent)."""
    out = dict(counters)
    raw = saved.get("counters") if isinstance(saved, dict) else None
    for k, v in (raw if isinstance(raw, dict) else {}).items():
        if isinstance(k, str) and event_allowed(k) and isinstance(v, int) and not isinstance(v, bool) and v > 0:
            out[k] = int(out.get(k, 0)) + v
    return out


async def async_restore_counters(hass: HomeAssistant) -> None:
    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get("_telemetry_counters_restored"):
        return
    dom["_telemetry_counters_restored"] = True
    try:
        # A file of the wrong kind is set aside and said, not written over below.
        from .safe_store import async_load_readable  # noqa: PLC0415
        saved = await async_load_readable(_counters_store(hass), lambda d: isinstance(d, dict))
    except Exception as err:  # noqa: BLE001
        _quiet_error("telemetry:restore_counters")
        _LOGGER.debug("Telemetry counters not read back: %s", err)
        return
    if enabled(hass):
        dom[_DATA_COUNTERS] = merge_saved_counters(dom.get(_DATA_COUNTERS) or {}, saved)
        # Each screen's minutes and when the window began, from before the restart.
        if isinstance(saved, dict):
            dom[_DATA_SCREEN_MIN] = _merge_screen_min(dom.get(_DATA_SCREEN_MIN) or {}, saved.get("screen_min"))
            st0 = saved.get("window_start")
            if isinstance(st0, (int, float)) and not isinstance(st0, bool) and 0 < st0 <= time.time():
                dom[_DATA_WINDOW_START] = min(float(st0), _window_start(hass))
            # The phones' counts from before the restart (phone_report.py), checked word by word.
            from . import phone_report as _phones  # noqa: PLC0415
            _phones.restore(hass, saved.get("phones"))
        _window_start(hass)
    _persist_counters(hass, now=True)


def _take_counters(hass: HomeAssistant) -> dict[str, int]:
    """The counters since the last report — and reset them."""
    dom = hass.data.setdefault(DOMAIN, {})
    out = dict(dom.get(_DATA_COUNTERS) or {})
    dom[_DATA_COUNTERS] = {}
    dom[_DATA_SCREENS_TAKEN] = dom.get(_DATA_SCREENS) or set()
    dom[_DATA_SCREENS] = set()
    dom[_DATA_SCREEN_WORDS_TAKEN] = dom.get(_DATA_SCREEN_WORDS) or {}
    dom[_DATA_SCREEN_WORDS] = {}
    dom[_DATA_SCREEN_MIN_TAKEN] = dom.get(_DATA_SCREEN_MIN) or {}
    dom[_DATA_WINDOW_START_TAKEN] = _window_start(hass)
    dom[_DATA_SCREEN_MIN] = {}
    dom[_DATA_SCREEN_BEAT] = {}
    dom[_DATA_WINDOW_START] = time.time()
    _persist_counters(hass, now=True)
    return out


def _take_windows(hass: HomeAssistant) -> tuple[dict[str, int], dict[str, int], set[str], Any, Any]:
    """The usage counters, WARNING+ log counts, keys that resolved, the load
    window and the phones' window since the last report — and reset them. The
    send holds what it took, so two sends at once each give back only theirs."""
    usage = _take_counters(hass)
    _quiet_errors.mark_reported()
    errors: dict[str, int] = {}
    ids: set[str] = set()
    perf = None
    try:
        from .ws_common import _log_handler  # noqa: PLC0415
        if _log_handler is not None:
            errors = _log_handler.take_counts()
    except Exception:
        _quiet_error("telemetry:take_log_counts")
        pass
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        _r = _resolvers.get(id(hass))
        if _r is not None:
            ids = _r.take_resolved_ids()
    except Exception:
        _quiet_error("telemetry:take_resolvers")
        pass
    try:
        from . import perf_sampler  # noqa: PLC0415
        perf = perf_sampler.take_window(hass)
    except Exception:
        _quiet_error("telemetry:take_perf")
        pass
    # The phones' window (phone_report.py), and the counters file saved again
    # without it (_take_counters saved it before).
    phones = None
    try:
        from . import phone_report  # noqa: PLC0415
        phones = phone_report.take_window(hass)
        if not phones.empty():
            _persist_counters(hass, now=True)
    except Exception:  # noqa: BLE001
        _quiet_error("telemetry:take_phones")
    return usage, errors, ids, perf, phones


def _give_back_windows(hass: HomeAssistant, taken: tuple[dict[str, int], dict[str, int], set[str], Any, Any]) -> None:
    """A send that failed: what it took goes with the next report, on top of
    whatever was counted meanwhile."""
    usage, errors, ids, perf, *rest = taken
    _quiet_errors.unmark_reported()
    try:
        from . import perf_sampler  # noqa: PLC0415
        perf_sampler.give_back_window(hass, perf)
    except Exception:
        _quiet_error("telemetry:give_back_perf")
        pass
    try:
        from . import phone_report  # noqa: PLC0415
        phone_report.give_back_window(hass, rest[0] if rest else None)
    except Exception:  # noqa: BLE001
        _quiet_error("telemetry:give_back_phones")
    counters = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_COUNTERS, {})
    for k, v in usage.items():
        counters[k] = int(counters.get(k, 0)) + int(v)
    dom = hass.data[DOMAIN]
    # Each screen's minutes, and the window starts where the taken one did.
    dom[_DATA_SCREEN_MIN] = _merge_screen_min(dom.pop(_DATA_SCREEN_MIN_TAKEN, None) or {}, dom.get(_DATA_SCREEN_MIN))
    _taken_start = dom.pop(_DATA_WINDOW_START_TAKEN, None)
    if isinstance(_taken_start, (int, float)):
        dom[_DATA_WINDOW_START] = min(float(_taken_start), _window_start(hass))
    _persist_counters(hass, now=True)
    # The screens it counted go back with their counts, so they aren't counted again.
    dom.setdefault(_DATA_SCREENS, set()).update(dom.pop(_DATA_SCREENS_TAKEN, None) or set())
    # The screens' lists too: the taken ones first, then any new, five at most.
    merged = dict(dom.pop(_DATA_SCREEN_WORDS_TAKEN, None) or {})
    for sid, words in (dom.get(_DATA_SCREEN_WORDS) or {}).items():
        if sid in merged:
            merged[sid] = (merged[sid] + [w for w in words if w not in merged[sid]])[:_SCREEN_WORDS_MAX]
        elif len(merged) < SCREENS_LISTED:
            merged[sid] = words
    dom[_DATA_SCREEN_WORDS] = merged
    try:
        from .ws_common import _log_handler  # noqa: PLC0415
        if _log_handler is not None:
            for k, v in errors.items():
                _log_handler.counts[k] = _log_handler.counts.get(k, 0) + v
    except Exception:
        _quiet_error("telemetry:give_back_log_counts")
        pass
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        _r = _resolvers.get(id(hass))
        if _r is not None:
            _r._resolved_ids_window |= ids
    except Exception:
        _quiet_error("telemetry:give_back_resolvers")
        pass


# ── the report ───────────────────────────────────────────────────────────────

def _uptime_bucket(seconds: float) -> str:
    if seconds < 3600:
        return "<1h"
    if seconds < 86400:
        return "<1d"
    if seconds < 7 * 86400:
        return "1-7d"
    return ">7d"


def _len(x: Any) -> int:
    try:
        return len(x)
    except Exception:
        _quiet_error("telemetry:len")
        return 0


def _sig2(v: Any) -> int | float | None:
    """Two significant figures: 4123 → 4100, 3.456 → 3.5, 0.0123 → 0.012."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    if v <= 0:
        return 0
    r = round(v, 1 - math.floor(math.log10(v)))
    return int(r) if r >= 10 else r


def _hw_payload(hass: HomeAssistant) -> dict[str, Any]:
    """env.hw: the hardware class, each word from HW_VALUES."""
    from . import perf_sampler  # noqa: PLC0415
    raw = perf_sampler.hw_class(hass)
    cpus = raw.get("cpus")
    hw: dict[str, Any] = {"cpus": min(cpus, HW_MAX_CPUS) if isinstance(cpus, int) and cpus > 0 else 0}
    for k, allowed in HW_VALUES.items():
        v = raw.get(k)
        hw[k] = v if v in allowed else "unknown"
    return hw


# How Home Assistant keeps a placed temperature or humidity readout fresh.
# The Atlas and Live Aboard show a reading only while it is under an hour old
# (lights_map.js gatherLights: last_reported, else last_updated). HA moves
# last_changed only when the number changes, last_updated also on an attribute
# change, last_reported (2024.3+) on every report, so a steady room goes stale
# by the first two while its sensor keeps reporting. Counted by each clock
# (under an hour), how many states carry last_reported at all, and how old
# the newest report is: whether 0.38.126's switch to last_reported holds in
# real houses, and how often sensors report. Counts only.
TEMP_AGES: tuple[str, ...] = ("lt5m", "5_15m", "15_60m", "1_6h", "6h_up")


def _temp_fresh_note(st: Any, now: Any, tf: dict[str, Any]) -> None:
    try:
        float(st.state)
    except (TypeError, ValueError, AttributeError):
        return
    try:
        ages = {}
        for key, attr in (("changed", "last_changed"), ("updated", "last_updated"), ("reported", "last_reported")):
            t = getattr(st, attr, None)
            ages[key] = (now - t).total_seconds() if isinstance(t, datetime) else None
    except Exception:
        _quiet_error("telemetry:temp_fresh_note")
        return
    tf["n"] += 1
    for key, a in ages.items():
        if a is not None and 0 <= a < 3600:
            tf[key] += 1
    if ages["reported"] is not None:
        tf["has_lr"] += 1
    a = ages["reported"] if ages["reported"] is not None else ages["updated"]
    if a is not None:
        b = "lt5m" if a < 300 else "5_15m" if a < 900 else "15_60m" if a < 3600 else "1_6h" if a < 21600 else "6h_up"
        tf["age"][b] = tf["age"].get(b, 0) + 1


def _history_days(hass: HomeAssistant) -> float | None:
    try:
        from .ws_common import _object_history_ttl_s  # noqa: PLC0415
        return round(_object_history_ttl_s(hass) / 86400.0, 2)
    except Exception:
        _quiet_error("telemetry:history_days")
        return None


def _ble_max_age_s(settings: dict[str, Any]) -> int:
    """As the live snapshot reads it (snapshot_builder): 60 s to 4 h, default 4 h."""
    try:
        v = settings.get("ble_max_age_s")
        return 14400 if v is None else max(60, min(14400, int(v)))
    except (TypeError, ValueError):
        return 14400


def _to_hour(n: int) -> int:
    """To the nearest 60 once-a-minute samples (an hour), halves up."""
    return (int(n) + 30) // 60 * 60


def _perf_payload(w: Any, cpus: int, now: float | None = None) -> dict[str, Any]:
    """health.perf from a perf_sampler.PerfWindow, shaped by PERF_METRICS.

    `samples` is to the nearest hour (60 samples): to the minute, a window
    shorter than a day would say when Home Assistant last restarted. So is
    each `over` count of 30 or more — a machine over a limit the whole time
    counts every sample — while a smaller one says nothing of the uptime
    and stays exact; with no sample count to stand beside (under half an
    hour) there are none."""
    out: dict[str, Any] = {"samples": _to_hour(w.samples)}
    hours = w.hours(now)
    for name, (metric, stats) in PERF_METRICS.items():
        h = w.hists.get(metric)
        if h is None or not h.n:
            continue
        scale = 1.0
        if name == "cpu_all_pc":
            if not cpus:
                continue
            scale = 1.0 / cpus
        d: dict[str, Any] = {}
        for s in stats:
            if s == "per_h":
                if hours > 0:
                    d[s] = _sig2(h.n / hours)
                continue
            if s == "n":
                d[s] = (h.n + 5) // 10 * 10
                continue
            v = h.hi if s == "max" else h.lo if s == "min" else h.quantile(int(s[1:]) / 100)
            if v is None:
                continue
            v *= scale
            d[s] = int(round(v)) if name.endswith("_pc") else _sig2(v)
        out[name] = d
    if out["samples"]:
        over = {k: int(w.over.get(k, 0)) for k in PERF_OVER}
        out["over"] = {k: c if c < 30 else _to_hour(c) for k, c in over.items()}
    return out


def _runs_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """health.runs from a RunLog's counts: whole counts, whole percents,
    everything else two significant figures; a peak never measured is left
    out."""
    out: dict[str, Any] = {}
    for k in RUNS_KEYS:
        v = raw.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            continue
        out[k] = int(v) if k in ("starts", "unclean") else int(round(v)) if k.endswith("_pc") else _sig2(v)
    return out


# bluetooth_live.receiver_type's words, and the two MQTT feeds, told by source.
RECEIVER_TYPES: tuple[str, ...] = ("esphome", "shelly", "ha_adapter", "ruuvi", "other")


def _object_detail(obj_list: list) -> dict[str, int]:
    """How much the house's objects say about themselves: of `total` Bluetooth
    objects, how many have a real name, a maker, and a type. `maker_*` splits
    the makers by how they are known (one level deep, so stats.php adds them
    up), "guess" being the built-in address list with no receiver's word that
    the address is fixed. `name_*` says where each best name came from, `what`
    how many have a type read from the broadcast, `addr_*` how many a radio says
    are fixed or rotating. Counts only, never a name, a maker or an address."""
    out = {"total": 0, "named": 0, "maker": 0, "type": 0}
    for o in obj_list:
        if not isinstance(o, dict) or o.get("kind") not in ("ble", "ibeacon", "private_ble"):
            continue
        out["total"] += 1
        # A label, or what a plain device broadcasts: an iBeacon's `name` is mostly
        # PadSpan's own "iBeacon xxxxxxxx".
        name = str(o.get("user_label") or (o.get("name") if o.get("kind") == "ble" else "") or "").strip()
        if name and name.upper() != str(o.get("address") or "").upper():
            out["named"] += 1
        how = o.get("maker_source") if o.get("company_name") else "guess" if o.get("maker_guess") else None
        if how:
            out["maker"] += 1
            out[f"maker_{how}"] = out.get(f"maker_{how}", 0) + 1
        if o.get("service_owner") and not o.get("company_name"):  # not a maker, so not in `maker`
            out["maker_service_uuid"] = out.get("maker_service_uuid", 0) + 1
        if o.get("device_type") or o.get("auto_class"):
            out["type"] += 1
        source = o.get("name_source") or ("maker" if o.get("best_name") else None)  # left off when it's maker
        if source:
            k = f"name_{source}"
            out[k] = out.get(k, 0) + 1
        if o.get("what_it_is"):
            out["what"] = out.get("what", 0) + 1
        if o.get("address_kind"):
            k = f"addr_{o['address_kind']}"
            out[k] = out.get(k, 0) + 1
    return out


def _padspan_device_ids(hass: HomeAssistant) -> dict[str, int]:
    """PadSpan's devices in HA's registry, and the ids each has built up (0.38.105
    and older added one each time an object's id changed). Counts only. Near
    zero on any install that never ran those versions."""
    from homeassistant.helpers import device_registry as _dr  # noqa: PLC0415
    from .util import ha_devices as _ha_devices  # noqa: PLC0415
    counts: list[int] = []
    names: dict[str, int] = {}
    for dev in _ha_devices(_dr.async_get(hass)):
        ids = [i for i in dev.identifiers if i and i[0] == DOMAIN]
        if not ids:
            continue
        counts.append(len(ids))
        name = str(dev.name_by_user or dev.name or "")
        names[name] = names.get(name, 0) + 1
    if not counts:
        return {}
    return {"devices": len(counts), "ids": sum(counts), "most": max(counts),
            "over_10": sum(1 for n in counts if n > 10),
            "same_name": sum(n for name, n in names.items() if name and n > 1)}


def _rooms_and_walls(model: Any, barriers: list) -> dict[str, Any]:
    """env.wall_classes ({class: walls}, materials.wall_class, "open" an open edge), env.linked_walls (the same, of
    the doors and windows linked to a sensor), env.inverted_walls (how many of those are marked as reading backwards),
    env.nested_rooms (rooms drawn inside a bigger one on their floor: where positioning_innermost_room decides) and
    env.outdoor_rooms ({kind: rooms} on the house's floors, presence_rules.outdoor_rooms). Counts only, each left out
    at none."""
    out: dict[str, Any] = {}
    try:
        from .materials import wall_class  # noqa: PLC0415
        from .presence_rules import nested_rooms  # noqa: PLC0415
        walls: dict[str, int] = {}
        linked: dict[str, int] = {}
        inverted = 0
        for b in barriers:
            if isinstance(b, dict):
                c = wall_class(b.get("material")) or "open"
                walls[c] = walls.get(c, 0) + 1
                if b.get("linked_entity_id"):
                    linked[c] = linked.get(c, 0) + 1
                    inverted += b.get("invert_state") is True
        if walls:
            out["wall_classes"] = walls
        if linked:
            out["linked_walls"] = linked
        if inverted:
            out["inverted_walls"] = inverted
        if model is not None and hasattr(model, "outdoor_rooms"):
            nested = nested_rooms(model.room_geometry_m() or {})
            if nested:
                out["nested_rooms"] = nested
            kinds: dict[str, int] = {}
            for k in model.outdoor_rooms().values():
                kinds[k] = kinds.get(k, 0) + 1
            if kinds:
                out["outdoor_rooms"] = kinds
    except Exception:
        _quiet_error("telemetry:payload_rooms_walls")
    return out


def _positioning_now(coord) -> dict[str, int]:
    """What the engine did with the house's own objects this poll.

    Read from the coordinator's poll result — the same dict the live
    snapshot overlays onto objects — because the cached snapshot never
    carries `outside` or the solver's counts: both are attached per request
    inside ws_live_snapshot, so reading them off the cache reported 0 on
    every install, forever. Gated on is_identified_object, the engine's own
    test, so the count is of the house and not of the neighbourhood.
    """
    out = {"positioned": 0, "outside": 0, "points": 0, "receivers": 0, "floor_split": 0}
    data = getattr(coord, "data", None)
    ident = getattr(coord, "is_identified_object", None)
    if not isinstance(data, dict) or not callable(ident):
        return out
    for key, v in data.items():
        if not isinstance(v, dict):
            continue
        try:
            if not ident(key):
                continue
        except Exception:
            _quiet_error("telemetry:positioning_now")
            continue
        if v.get("x_m") is not None and v.get("y_m") is not None:
            out["positioned"] += 1
        if v.get("outside"):
            out["outside"] += 1
        if v.get("placed_by") == "map":                # named only where the setting is on
            out["map"] = out.get("map", 0) + 1
        if v.get("placed_by") in ("points", "receivers"):
            out[v["placed_by"]] += 1
            # The points and the receivers on different floors (_placed's points_split), with or without "Floor unsure"
            # where the signal map never measured, which is counted on its own (LOCATION_EVENTS floor_unsure:unmeasured).
            out["floor_split"] += v.get("points_split") is True
    return out


def build_payload(hass: HomeAssistant, *, consume: bool = False) -> dict[str, Any]:
    """The report. `consume` resets the usage counters (a real send does;
    the Preview does not, so previewing never loses a day's counts)."""
    from .licence import edition as _edition, hass_tier as _tier  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    st = dom.get(DATA_SETTINGS)
    settings: dict[str, Any] = (st.data if st else {}) or {}

    try:
        from homeassistant.const import __version__ as _HA_VERSION  # noqa: PLC0415
        ha_version = str(_HA_VERSION)
    except Exception:
        _quiet_error("telemetry:payload_ha_version")
        ha_version = ""

    # Environment — sizes of things, from the stores that own them.
    fab = getattr(dom.get(DATA_FABRIC), "data", None) or {}
    floors = fab.get("floors") if isinstance(fab.get("floors"), dict) else {}
    rooms = sum(_len(f.get("rooms") or {}) for f in floors.values() if isinstance(f, dict))
    mdl = getattr(dom.get(DATA_MODEL), "data", None) or {}
    maps = getattr(dom.get(DATA_MAPS), "data", None) or {}
    _mw_moved, _mw_left = (
        n if isinstance(n, int) else 0
        for n in (getattr(dom.get(DATA_MAPS), "legacy_moved", 0), getattr(dom.get(DATA_MAPS), "legacy_left", 0)))
    snap_entry = dom.get("snapshot_cache")
    snap = snap_entry[1] if isinstance(snap_entry, tuple) and len(snap_entry) == 2 and isinstance(snap_entry[1], dict) else {}
    ble = snap.get("ble") if isinstance(snap.get("ble"), dict) else {}
    objects = snap.get("objects") if isinstance(snap.get("objects"), dict) else {}
    summary = objects.get("summary") if isinstance(objects.get("summary"), dict) else {}
    resolver = summary.get("resolver") if isinstance(summary.get("resolver"), dict) else {}
    diag = ble.get("diag") if isinstance(ble.get("diag"), dict) else {}
    obj_list = objects.get("list") if isinstance(objects.get("list"), list) else []
    # A big crowd (#91): the list as it was before, a build's listed and held
    # devices together, so these counts don't step when the update starts
    # leaving them out (the held answer ensure_snapshot worked out, and the
    # update of its build).
    if summary.get("held_old"):
        try:
            from .snapshot_builder import held_for_report  # noqa: PLC0415
            _pair = held_for_report(hass)
            if _pair is not None:
                obj_list = list(_pair[0]) + list(_pair[1])
        except Exception:
            _quiet_error("telemetry:held_objects")

    integrations = {}
    for name in ("private_ble_device", "bermuda", "esphome", "mqtt", "bluetooth", "mobile_app", "ibeacon", "espresense"):
        try:
            integrations[name] = _len(hass.config_entries.async_entries(name))
        except Exception:
            _quiet_error("telemetry:payload_integrations")
            integrations[name] = 0

    radios = [r for r in (ble.get("radios") or []) if isinstance(r, dict)]
    scanner_kinds = {
        # "ip_known" = the scanner exposes diagnostic sensors PadSpan reads
        # (an ESPHome proxy set up with the config library); "espresense" by
        # source; the rest are proxies without diagnostics or local adapters.
        "ip_known": sum(1 for r in radios if r.get("ip")),
        "espresense": sum(1 for r in radios if str(r.get("source") or "").lower().startswith("espresense")),
    }
    scanner_kinds["tasmota"] = sum(1 for r in radios if not r.get("ip")
                                   and str(r.get("source") or "").lower().startswith("tasmota_"))
    scanner_kinds["other"] = max(0, len(radios) - scanner_kinds["ip_known"] - scanner_kinds["espresense"]
                                 - scanner_kinds["tasmota"])
    # What each receiver is (bluetooth_live.receiver_type): the split "other"
    # above can't give, which says how many homes' receivers pass on an address
    # type or a full broadcast. Fixed words and counts, zeros left out.
    scanner_types: dict[str, int] = {}
    for r in radios:
        src = str(r.get("source") or "").lower()
        k = ("espresense" if src.startswith("espresense") else "tasmota" if src.startswith("tasmota_")
             else r.get("receiver_type") if r.get("receiver_type") in RECEIVER_TYPES else "other")
        scanner_types[k] = scanner_types.get(k, 0) + 1
    # Where each receiver's one name came from (ws_common.radio_display,
    # 0.38.132): the user's HA name, HA's device name, the scanner's own, its
    # area, or nothing but its source. Fixed words and counts, zeros left out.
    from .ws_common import NAME_FROM  # noqa: PLC0415
    scanner_names: dict[str, int] = {}
    for r in radios:
        k = r.get("name_from")
        if k in NAME_FROM:
            scanner_names[k] = scanner_names.get(k, 0) + 1
    scanner_state = {
        "lost": sum(1 for r in radios if r.get("lost")),
        "disabled": sum(1 for r in radios if r.get("disabled")),
        "excluded": _len(settings.get("excluded_scanners") or []),
    }
    # BLE scan mode. HA 2026.6 changed the default for every proxy from active
    # to auto, overriding what each device's own firmware config asked for, and
    # most people will not have noticed. Counting what installs actually run is
    # the only way to see whether the fleet at large is now scanning passively.
    #
    # BOTH are reported because they answer different questions. `requested` is
    # the CHOICE — the ESPHome config-entry option, or a deliberate pin. `mode`
    # is the momentary state, and an AUTO scanner reads "passive" almost all of
    # the time because it is only promoted to active in short windows. Reading
    # one for the other is the mistake this whole feature came out of.
    #
    # Counts only. A scan mode is one of four fixed words and says nothing about
    # the device, the house, or the person.
    _MODES = ("active", "passive", "auto")

    def _mode_counts(field: str) -> dict[str, int]:
        out = {m: 0 for m in _MODES}
        out["unknown"] = 0
        for r in radios:
            v = r.get(field)
            v = str(v).lower() if v is not None else ""
            out[v if v in out and v != "unknown" else "unknown"] += 1
        return out

    scan_modes = _mode_counts("scan_mode")
    scan_modes_requested = _mode_counts("requested_scan_mode")
    by_kind: dict[str, int] = {}
    for o in obj_list:
        if isinstance(o, dict):
            k = str(o.get("kind") or "?")[:16]
            by_kind[k] = by_kind.get(k, 0) + 1
    cal = getattr(dom.get("calibration"), "data", None) or {}
    cal_points = cal.get("points") if isinstance(cal.get("points"), list) else []
    # Beacon auto-calibration marks its points in the LABEL (`[auto] …`,
    # presence_coordinator / calibration_store.prune_auto_points); there has
    # never been a `source` key, and reading one counted zero on every install.
    # A robot vacuum run's points (`[robot] …`, 2026-11-24) are PadSpan's too.
    from .calibration_store import is_owner_point  # noqa: PLC0415
    cal_auto = sum(1 for p in cal_points if isinstance(p, dict) and not is_owner_point(p.get("label")))
    # Points that never got a floor. Since #54 such a point is no longer
    # assumed to be on the ground — it stays 2D — which fixed the phantom
    # elevation but left the point contributing nothing to the storey it was
    # actually captured on. That is invisible from the panel: the point is
    # there, it looks captured, and the floor quietly has fewer than it shows.
    # `async_backfill_floors` repairs them; this is how an install that needs
    # repairing says so without anyone having to notice first.
    cal_no_floor = sum(1 for p in cal_points if isinstance(p, dict)
                       and not str(p.get("floor_id") or "").strip())

    # Is the building described, or is it defaults wearing a building's shape?
    # A floor with no explicit floor_to_floor_m or base_elevation_m falls back
    # to DEFAULT_FLOOR_TO_FLOOR_M, and a scanner with no z_m has no mounting
    # height — either one leaves cross-floor positioning with nothing to
    # separate storeys by. PadSpan is developed against one house, where both
    # are always set, so this is the case the developer cannot see at all.
    mdl_floors = [f for f in (mdl.get("floors") or []) if isinstance(f, dict)]

    def _explicit(f: dict[str, Any]) -> bool:
        for k in ("floor_to_floor_m", "base_elevation_m"):
            v = f.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return True
        return False

    floors_with_height = sum(1 for f in mdl_floors if _explicit(f))
    # Rooms given their own height (room_meta height_m, Live Aboard's tall
    # rooms): whether anyone uses it. A count, never which rooms.
    _rm = mdl.get("room_meta") if isinstance(mdl.get("room_meta"), dict) else {}
    rooms_with_height = sum(1 for v in _rm.values() if isinstance(v, dict) and isinstance(v.get("height_m"), (int, float))
                            and not isinstance(v.get("height_m"), bool))
    _rooms_walls = _rooms_and_walls(dom.get(DATA_MODEL), fab.get("rf_barriers_m") or [])
    _z_vals = [float(v["z_m"]) for v in (fab.get("scanner_positions_m") or {}).values()
               if isinstance(v, dict) and isinstance(v.get("z_m"), (int, float))
               and not isinstance(v.get("z_m"), bool)]
    scanner_z_distinct = len({round(z, 2) for z in _z_vals})
    coord = dom.get("presence_coordinator")
    _pos = _positioning_now(coord)
    # Registered keys that resolved at least one address in the window — the
    # answer to "does the IRK path work anywhere". Read without resetting on
    # a preview; a send resets it with the other windows.
    resolving = 0
    _identity = {"total": 0, "resolving": 0, "silent": 0, "by_source": {}, "has_any": False}
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        _res = _resolvers.get(id(hass))
        if _res is not None:
            _ids = _res.take_resolved_ids() if consume else set(_res._resolved_ids_window)
            resolving = len(_ids)
            _identity = _res.identity_breakdown(_ids)
    except Exception:
        _quiet_error("telemetry:payload_irk_resolving")
        resolving = 0

    # Read-only self-check: maps this install cannot draw.
    #
    # It used to count DISAGREEMENT — the gap between a map's metric record
    # and its stack — under four headings. There is one placement now, so all
    # four read zero on every install and are gone rather than reported as a
    # clean bill of health nobody earned. What is left is a record that is not
    # a placement, a map with no placement at all, and a house with no metre
    # scale (which draws nothing, silently, and had no counter at all).
    _geometry_faults = 0
    _fault_unreadable = 0
    _fault_unplaced = 0
    _no_world_frame = False
    _has_anchor = False
    try:
        from . import fabric_truth as _ft  # noqa: PLC0415
        _mdl_store = dom.get(DATA_MODEL)
        _maps_list = maps.get("maps") or []
        if _mdl_store is not None:
            _faults = _ft.map_geometry_faults(_maps_list, _mdl_store)
            _geometry_faults = len(_faults)
            for _f in _faults:
                # The terms the gate fired on, as the gate named them.
                _terms = _f.get("terms") or []
                if "unreadable" in _terms:
                    _fault_unreadable += 1
                if "unplaced" in _terms:
                    _fault_unplaced += 1
                if "no_world_frame" in _terms:
                    _no_world_frame = True
            # "Does this house have a metre scale" is whether the GAUGE is
            # readable, not whether it remembers which picture it came from.
            _has_anchor = _ft.metre_gauge(_mdl_store) is not None
    except Exception:
        _quiet_error("telemetry:payload_geometry_faults")
        pass

    # A floor whose rooms are a different size than the map they were built
    # from — possible even when the map itself is now perfectly measured,
    # because rooms are traced once and never re-derive. Counts only; no
    # floor names, no coordinates. No total field: every fault is exactly one
    # of the two terms, so the total is just their sum and a third number
    # would only spend budget saying so.
    _room_undersized = 0
    _room_oversized = 0
    _maps_divergent = 0
    try:
        from . import fabric_truth as _ft  # noqa: PLC0415
        _mdl_store = dom.get(DATA_MODEL)
        _maps_list = maps.get("maps") or []
        if _mdl_store is not None:
            _rfaults = _ft.room_footprint_faults(_mdl_store.room_geometry_m(), _maps_list, _mdl_store)
            for _rf in _rfaults:
                _terms = _rf.get("terms") or []
                if "undersized" in _terms:
                    _room_undersized += 1
                if "oversized" in _terms:
                    _room_oversized += 1
            # Maps whose trace and committed fabric drifted apart as a group
            # — the state that hid rjbutler's trimmed floors for weeks. A
            # count of maps, nothing about the building.
            _maps_divergent = len(_ft.room_divergence_faults(
                _mdl_store.room_geometry_m(), _maps_list, _mdl_store))
    except Exception:
        _quiet_error("telemetry:payload_room_footprints")
        pass

    # Placement adoption by CLASS, not just a single "placed_lights" total —
    # which of the newer classes (motion, flood, humidity, air quality,
    # lock...) people have actually started using since they shipped, a
    # question "placed_lights" alone could never answer. Counts only:
    # entity_id strings themselves never leave this function
    # (assert_shareable refuses anything entity-id-shaped).
    #
    # CORRECTED 2026-09-19 (Phase 2a registry audit): this used to bucket by
    # bare domain prefix alone — binary_sensor.* was ALL counted as
    # "motion_sensor" even though that domain also covers door/window and
    # flood/moisture sensors, and sensor.* was ALL counted as "temp_sensor"
    # even though it also covers humidity and air-quality; lock.* wasn't
    # counted in any bucket. Now looks up each placed entity's real
    # device_class from hass.states — the same test light_codes.js's own
    # classifiers use, kept intentionally approximate here (no enum-sensor-
    # by-name heuristic for the bathroom-outlet air-quality case) since this
    # is a telemetry bucket, not the source of truth for what the map draws.
    _AQ_DEVICE_CLASSES = {
        "aqi", "pm25", "pm10", "pm1",
        "volatile_organic_compounds", "volatile_organic_compounds_parts",
        "carbon_dioxide", "carbon_monoxide",
        "nitrogen_dioxide", "nitrogen_monoxide", "ozone", "sulphur_dioxide",
    }
    _light_ids = list((fab.get("light_positions_m") or {}).keys())
    placed_by_domain = {
        "light": 0, "fan": 0, "lock": 0, "motion_sensor": 0, "door_sensor": 0,
        "flood_sensor": 0, "alarm_sensor": 0, "temp_sensor": 0, "humidity_sensor": 0,
        "air_quality_sensor": 0, "other": 0,
    }
    _tf: dict[str, Any] = {"n": 0, "changed": 0, "updated": 0, "reported": 0, "has_lr": 0, "age": {}}
    _emergency = 0      # env.emergency_count: the Atlas's Emergency devices placed (EMERGENCY_DEVICE_CLASSES)
    _tf_now = datetime.now(timezone.utc)
    for _eid in _light_ids:
        _eid = str(_eid)
        if _eid.startswith("light."):
            placed_by_domain["light"] += 1
        elif _eid.startswith("fan."):
            placed_by_domain["fan"] += 1
        elif _eid.startswith("lock."):
            placed_by_domain["lock"] += 1
        elif _eid.startswith("binary_sensor.") or _eid.startswith("sensor."):
            _st = hass.states.get(_eid)
            _dc = _st.attributes.get("device_class") if _st else None
            if _eid.startswith("binary_sensor.") and _dc in EMERGENCY_DEVICE_CLASSES:
                _emergency += 1
            if _dc in ("motion", "occupancy"):
                placed_by_domain["motion_sensor"] += 1
            elif _dc in ("door", "window"):
                placed_by_domain["door_sensor"] += 1
            elif _dc == "moisture":
                placed_by_domain["flood_sensor"] += 1
            elif _dc in ("smoke", "gas", "carbon_monoxide"):
                placed_by_domain["alarm_sensor"] += 1
            elif _dc == "humidity":
                placed_by_domain["humidity_sensor"] += 1
                _temp_fresh_note(_st, _tf_now, _tf)
            elif _dc in _AQ_DEVICE_CLASSES:
                placed_by_domain["air_quality_sensor"] += 1
            elif _dc == "temperature" or (_eid.startswith("sensor.") and _dc is None):
                placed_by_domain["temp_sensor"] += 1
                if _st is not None:
                    _temp_fresh_note(_st, _tf_now, _tf)
            else:
                placed_by_domain["other"] += 1
        else:
            placed_by_domain["other"] += 1

    # Pro-only per-light type override (WLED/partition/plain) — one of the
    # few settings that only does anything at pro tier (see light_codes.js
    # isWledLight/isPartitionLight honouring it first), so counting it by
    # chosen kind is a direct read on advanced-tier feature adoption rather
    # than just "is this install on pro".
    _overrides = settings.get("light_type_overrides") or {}
    type_overrides_by_kind: dict[str, int] = {}
    if isinstance(_overrides, dict):
        for v in _overrides.values():
            k = str(v)[:16] if v else "?"
            type_overrides_by_kind[k] = type_overrides_by_kind.get(k, 0) + 1

    # Apple Find My tags (findmy.py). `on_air` / `separated`: Find My
    # addresses heard in the last LIVE_S by type, and how many of them are
    # away from their owner — read off the snapshot's own adverts, so it says
    # whether following tags would matter here with bridging OFF too.
    # `tracked`: the tags the bridge follows, by type; `tracked_live` on the
    # air now; `tracked_carried` on an address other than the one they were
    # first known by — only while bridging is ON: the bridge stays in memory
    # after the switch goes off ("Not this tag" loads it too), holding tags
    # nothing follows any more. Zeros are left out, as the cap refuses the
    # whole report; an empty `findmy` is "counted, none here", no key at all
    # a report from before it. Fixed type keys and counts; no address leaves
    # findmy.py.
    from . import findmy as _fm  # noqa: PLC0415
    _fm_parts: dict[str, Any] = dict(_fm.on_air(ble.get("advertisements")))
    _fm_bridge = dom.get("findmy_bridge")        # snapshot_builder._FINDMY: there once bridging has run
    if settings.get("mac_rotation_bridging") and isinstance(_fm_bridge, _fm.FindMyBridge):
        _fm_parts.update(_fm_bridge.stats(time.time()))
    findmy: dict[str, Any] = {}
    for _part, _v in _fm_parts.items():
        if isinstance(_v, dict):
            _v = {k: n for k, n in _v.items() if n}
        if _v:
            findmy[_part] = _v

    env = {
        "scanners": len(radios),
        "scanner_kinds": scanner_kinds,
        "scanner_types": scanner_types,
        "scanner_names": scanner_names,
        # Receivers with a minimum signal set (opt-in; a count, never which).
        "scanner_floors": len(settings.get("scanner_min_rssi") or {}) if isinstance(settings.get("scanner_min_rssi"), dict) else 0,
        "scanner_state": scanner_state,
        "scan_modes": scan_modes,
        "scan_modes_requested": scan_modes_requested,
        "floors": _len(floors) or _len(mdl.get("floors") or []),
        "rooms": rooms,
        "placed_lights": _len(fab.get("light_positions_m") or {}),
        "placed_by_domain": placed_by_domain,
        "temp_fresh": _tf if _tf["n"] else None,
        # Leak, smoke, gas and CO alarms placed on the map: a count, only from a house with one.
        **({"emergency_count": _emergency} if _emergency else {}),
        "light_type_overrides_by_kind": type_overrides_by_kind,
        "walls": _len(fab.get("rf_barriers_m") or []),
        "maps": _len(maps.get("maps") or []),
        # This start's move of floor plans out of the public www/ folder
        # (0.38.143): images moved, and any left because a file of the same
        # name was already in the new folder. Only when one is not zero.
        **({"maps_www": {"moved": _mw_moved, "left": _mw_left}} if (_mw_moved or _mw_left) else {}),
        "scanner_positions": _len(fab.get("scanner_positions_m") or {}),
        "beacon_positions": _len(fab.get("beacon_positions_m") or {}),
        "calibration_points": _len(cal_points),
        "calibration_auto_points": cal_auto,
        "calibration_no_floor": cal_no_floor,
        "floors_with_height": floors_with_height,
        "rooms_with_height": rooms_with_height,
        **_rooms_walls,
        "scanners_with_z": len(_z_vals),
        "irks": _len(settings.get("irk_devices") or []),
        "followed": _len(settings.get("followed_addrs") or []),
        "findmy": findmy,
        # The two settings that size the object list: days an unidentified
        # object stays in the history, and the oldest advert a snapshot takes.
        "object_history_days": _history_days(hass),
        "ble_max_age_s": _ble_max_age_s(settings),
        "objects_total": _len(obj_list),
        "objects_identified": sum(1 for o in obj_list if isinstance(o, dict) and o.get("identified")),
        "objects_by_kind": by_kind,
        "object_detail": _object_detail(obj_list),
        "integrations": integrations,
    }
    # The hardware class and the load it runs at (perf_sampler.py) — so a
    # question like "does this feature max out a Pi" is answered per class
    # of machine rather than from the developer's one VM.
    try:
        env["hw"] = _hw_payload(hass)
    except Exception:
        _quiet_error("telemetry:payload_hw")
        pass
    # Which channel this build is (CHANNEL_WORDS: build_info.CHANNEL, stamped by the release), one word.
    from .build_info import CHANNEL as _channel  # noqa: PLC0415
    if _channel in CHANNEL_WORDS:
        env["channel"] = _channel
    # Split levels (room_meta floor_raise_m, 0.38.190), only from a house
    # with one: how many rooms are raised and how many sunk. Counts, never
    # which rooms or by how much.
    _up = sum(1 for v in _rm.values() if isinstance(v, dict) and isinstance(v.get("floor_raise_m"), (int, float))
              and not isinstance(v.get("floor_raise_m"), bool) and v["floor_raise_m"] > 0)
    _down = sum(1 for v in _rm.values() if isinstance(v, dict) and isinstance(v.get("floor_raise_m"), (int, float))
                and not isinstance(v.get("floor_raise_m"), bool) and v["floor_raise_m"] < 0)
    if _up or _down:
        env["split_levels"] = {"raised": _up, "sunk": _down}
    # Outdoor surfaces (room_meta surface), only from a house with one: how
    # many rooms have each. Counts, never which rooms.
    _paved = sum(1 for v in _rm.values() if isinstance(v, dict) and v.get("surface") == "pavers_2ft")
    if _paved:
        env["room_surfaces"] = {"pavers_2ft": _paved}
    # Live Aboard's stairs (0.38.193), only from a house with some and its 3D
    # file loaded: how many, how many the AI read off a plan and were kept,
    # how many are a few steps within one floor. Counts only.
    try:
        from .setup_checks import house3d_pieces, stairs_summary  # noqa: PLC0415
        _stairs = stairs_summary(house3d_pieces(hass))
        if _stairs:
            env["stairs"] = _stairs
    except Exception:
        _quiet_error("telemetry:payload_house3d")
        pass
    # Radars linked to a distance (subzones.linked_radars), only from a house
    # with one: a count from the store, never which radar, room or sensor.
    try:
        from .subzones import linked_radars  # noqa: PLC0415
        _radars = len(linked_radars(hass))
        if _radars:
            env["radars_linked"] = _radars
    except Exception:
        _quiet_error("telemetry:payload_radars")
    # Alerts on Auto-detect not saved with their places yet (alert_recipients.report_word): why the house waits, one
    # word of alert_recipients.WAIT_WORDS, only while it does; never what it waits for by name.
    try:
        from .alert_recipients import report_word as _alerts_waiting  # noqa: PLC0415
        _aw = _alerts_waiting(hass)
        if _aw:
            env["alerts_waiting"] = _aw
    except Exception:
        _quiet_error("telemetry:payload_alerts_waiting")
    # How the update's save went (alert_recipients.report_counts): counts and one yes/no, left out while the alerts are
    # not loaded and from a saved house with no Follow alert; never an alert, a target or an address.
    try:
        from .alert_recipients import report_counts as _alert_counts  # noqa: PLC0415
        _ac = _alert_counts(hass)
        if _ac is not None:
            env["alert_counts"] = _ac
    except Exception:
        _quiet_error("telemetry:payload_alert_counts")
    # Automations and scripts naming an old phone tag id now (ws_common.phone_keys_stats), only above 0, in bands
    # (heldout.count_bucket); never a tag, an id or an automation. The tags replaced are a saved usage count
    # (PHONE_TAGS_EVENTS); the rule's other counts are not sent.
    try:
        from .heldout import count_bucket as _band  # noqa: PLC0415
        from .ws_common import phone_keys_stats  # noqa: PLC0415
        _pw = phone_keys_stats(hass)["phone_tag_waiting"]
        if _pw > 0:
            env["phone_tag_waiting"] = _band(_pw)
    except Exception:
        _quiet_error("telemetry:payload_phone_tags")
    # Parked things outside, only while it is on and something is chosen: how many things the owner chose
    # (parked_things.clean), a count, never which.
    if settings.get("positioning_parked_outside") is True:
        from .parked_things import clean as _parked_clean  # noqa: PLC0415
        _parked_n = len(_parked_clean(settings.get("parked_things")))
        if _parked_n:
            env["parked_things"] = _parked_n
    # Quiet mode on only (a panel filter the backend never applies): how much
    # of the house it hides. A quiet-off report is exactly what it was.
    if settings.get("quiet_mode") is True:
        _qh = _quiet_hidden(obj_list, settings.get("followed_addrs"))
        if _qh:
            env["quiet_hidden"] = _qh
    # Held-out accuracy (heldout.py), only where calibration gave one: each
    # method's rooms-right and median error as bucket words, and which did
    # better. The last result the coordinator has; never computed here.
    try:
        from .heldout import report_buckets  # noqa: PLC0415
        _ho = report_buckets(getattr(dom.get("presence_coordinator"), "_heldout", None))
        if _ho:
            env["heldout"] = _ho
    except Exception:
        _quiet_error("telemetry:payload_heldout")
        pass
    # The daily location checks (location_truth.py), only with enough this week:
    # what they were made with (the robovac or calibration spots), and the
    # right floors and rooms as bucket words.
    try:
        from .location_truth import report_buckets as _lt_buckets  # noqa: PLC0415
        from .location_truth_store import today as _lt_today  # noqa: PLC0415
        _lts = dom.get(DATA_LOCATION_TRUTH)
        _lt = _lt_buckets(_lts.days, _lt_today()) if _lts is not None else None
        if _lt:
            env["location_truth"] = _lt
    except Exception:
        _quiet_error("telemetry:payload_location_truth")
        pass
    # Walk a room (room_walk.py), only while it is on and a walk was saved:
    # rooms walked as a bucket word, and whether the last walk moved k-NN's
    # held-out rooms-right up, down or not at all: the pair stored at walk
    # time, never today's score against it.
    try:
        from .room_walk import report_buckets as _rw_buckets  # noqa: PLC0415
        _cal = dom.get(DATA_CALIBRATION)
        _cd = getattr(_cal, "data", None) or {}
        from .room_walk import change_word as _rw_change  # noqa: PLC0415
        _rwd = _cd.get("room_walk") or {}
        _chg = _rw_change(_rwd.get("before"), _rwd.get("after"))
        _rw = _rw_buckets(settings, list(_cd.get("points") or []), _chg)
        if _rw:
            env["room_walk"] = _rw
    except Exception:
        _quiet_error("telemetry:payload_room_walk")
        pass
    # The rooms you can walk between (room_graph.py), only from a house with
    # some links stored: each kind, derived and the owner's, edited and off,
    # as count bands; and, only while positioning_room_connections is on, the
    # house's own test of it (fabric_refresh's last answer, rooms right as
    # bands). Never a room, a place or an id.
    try:
        from . import room_graph as _rg  # noqa: PLC0415
        from .fabric_refresh import radio as _radio  # noqa: PLC0415
        from .room_connections import on as _rc_on  # noqa: PLC0415
        _verdict = _radio(hass).get("connections") if _rc_on(hass) else None
        _rc = _rg.report(mdl.get(_rg.KEY), _verdict)
        if _rc:
            env["room_connections"] = _rc
    except Exception:
        _quiet_error("telemetry:payload_room_connections")
        pass
    _age = install_age_word(settings.get("first_seen_ts"), time.time())
    if _age:
        env["install_age"] = _age
    _heard = heard_word(settings.get("telemetry_heard"))
    if _heard:
        env["heard_from"] = _heard
    # What the owner wants PadSpan for (onboarding.purpose_keys): the keys ticked, only when one is.
    from .onboarding import purpose_keys as _purpose_keys  # noqa: PLC0415
    _purpose = _purpose_keys(settings.get("purpose"))
    if _purpose:
        env["purpose"] = _purpose
    # How the first-run question went (onboarding.PURPOSE_ASK_WORDS), only from an install that was asked.
    from .onboarding import PURPOSE_ASK_WORDS as _ASK_WORDS  # noqa: PLC0415
    if settings.get("purpose_ask") in _ASK_WORDS:
        env["purpose_ask"] = settings["purpose_ask"]
    # Enhanced security on with no choice on record: its one question, only from a home asked it (settings_store).
    # "due" = on, not answered, nothing hidden in its entities; "kept" = on, chosen, hidden (ws_common.entities_hidden).
    from .settings_store import SECURITY_ASK_WORDS as _SEC_WORDS  # noqa: PLC0415
    if settings.get("enhanced_security_ask") in _SEC_WORDS:
        env["security_ask"] = settings["enhanced_security_ask"]
    # Which store keeps this copy up to date, and how many automations and
    # scripts use PadSpan (report_context.py): one word and two counts.
    try:
        from .report_context import install_store, used_in  # noqa: PLC0415
        env["store"] = install_store(hass)
        _used = used_in(hass)
        if _used is not None:
            env["used_in"] = _used
    except Exception as err:
        _quiet_error("telemetry:payload_store_used_in")
        _LOGGER.debug("Telemetry: store / used_in left out: %s", err)
    # Guest tags (guest_tags.report_buckets): words only, never a name, only where on and used.
    try:
        from .guest_tags import report_buckets as _guest_buckets  # noqa: PLC0415
        _gb = _guest_buckets(hass, time.time())
        if _gb:
            env["guest"] = _gb
    except Exception:
        _quiet_error("telemetry:payload_guest")
        pass
    # Room timing off the default, and a registry floor named outside (presence_cfg_words).
    try:
        try:
            from homeassistant.helpers import floor_registry as _fr  # noqa: PLC0415
            _fids = [f.floor_id for f in _fr.async_get(hass).async_list_floors()]
        except Exception:
            _quiet_error("telemetry:payload_floor_ids")
            _fids = []
        _pc = presence_cfg_words(settings, _fids)
        if _pc:
            env["presence_cfg"] = _pc
    except Exception:
        _quiet_error("telemetry:payload_presence_cfg")
        pass
    # The plans by where they came from and how far each kind has got (plan_sources), only with a plan.
    try:
        from .scan_history import PLACES_COUNTS  # noqa: PLC0415
        _ps = plan_sources((getattr(dom.get(DATA_MAPS), "data", None) or {}).get("maps"),
                           (getattr(dom.get(DATA_MODEL), "data", None) or {}).get("map_transforms"), dom.get(PLACES_COUNTS))
        if _ps:
            env["plans"] = _ps
    except Exception:
        _quiet_error("telemetry:payload_plans")
        pass
    # The AI Task chosen for photos (ai_task_word), only where one is chosen.
    try:
        _ai = ai_task_word(hass)
        if _ai:
            env["ai"] = {"task": _ai}
    except Exception:
        _quiet_error("telemetry:payload_ai_task")
        pass
    # Getting to a map (ai_wizard.report_env), only from a house with a plan
    # whose setup isn't finished, or that used the helper: the step it is stuck
    # at, how old its plan is, and the AI helper's rule as words. Those houses
    # also say whether Claude can read their plans (plan_ai.unlock_event, the
    # master switch on or not) and whether a usable Claude is set up but not
    # chosen. A house that finished setup sends exactly what it sent before.
    try:
        from . import ai_wizard as _wiz  # noqa: PLC0415
        _mp = _wiz.report_env(hass, time.time())
        if _mp:
            env["mapping"] = _mp
            from . import plan_ai as _pa  # noqa: PLC0415
            _u = _pa.unlock(hass)
            env.setdefault("ai", {})["claude"] = _pa.unlock_event(_u)
            if not _u.get("ok") and _pa.claude_unchosen(hass):
                env["ai"]["claude_available"] = "yes"
    except Exception:
        _quiet_error("telemetry:payload_ai_mapping")
        pass
    # Vacation Mode (vacation_mode.report_buckets), only where it was used.
    try:
        from .vacation_mode import _VM_LOG, report_buckets as _vac_buckets  # noqa: PLC0415
        _vlog = dom.get(_VM_LOG)
        _vac = _vac_buckets(settings, list(getattr(_vlog, "entries", None) or []), time.time())
        if _vac:
            env["vacation"] = _vac
    except Exception:
        _quiet_error("telemetry:payload_vacation")
        pass
    # Energy (energy.report): counts only, only while it is on.
    try:
        from .energy import report as _energy_report  # noqa: PLC0415
        _en = _energy_report(hass, settings)
        if _en:
            env["energy"] = _en
    except Exception:
        _quiet_error("telemetry:payload_energy")
    # Ripple (ripple.report): counts only, only from a house with Ripple's sensors.
    try:
        from .ripple import report as _ripple_report  # noqa: PLC0415
        from .ws_occupancy import _entity_area_name  # noqa: PLC0415
        _rp = _ripple_report(hass, lambda eid: _entity_area_name(hass, eid))
        if _rp:
            env["ripple"] = _rp
    except Exception:
        _quiet_error("telemetry:payload_ripple")
    # Power teams and the house's colour bulbs (power_teams_report), only from a house with either.
    try:
        _pt = power_teams_report(hass, settings.get("power_teams"))
        if _pt:
            env["power_teams"] = _pt
    except Exception:
        _quiet_error("telemetry:payload_power_teams")
        pass
    features = {k: bool(settings.get(k)) for k in _FEATURE_FLAGS}
    features.update(_overview_features(settings))
    for k, word in _FEATURE_ON_ONLY.items():
        if settings.get(k):
            features[word] = True
    _ap = auto_points_word(settings)
    if _ap:
        features["auto_points"] = _ap
    for k in _FEATURE_ENUMS:
        v = settings.get(k)
        if isinstance(v, str) and 0 < len(v) <= 16:
            features[k] = v
    presets: list[dict[str, Any]] = []
    for p in (settings.get("lights_showcase_presets") or [])[:_PRESET_SHARE_CAP]:
        if not isinstance(p, dict):
            continue
        vals = p.get("values")
        if not isinstance(vals, dict):
            continue
        presets.append({k: vals[k] for k in _PRESET_VALUE_KEYS if k in vals})
    started = dom.get(_DATA_STARTED)
    health = {
        "crypto_ok": bool(resolver.get("crypto_ok", True)),
        "ble_callback_active": diag.get("callback_active") is not False,
        "ble_diag_ok": diag.get("ok") is not False,
        # NOT a resolution health metric, whatever the ratio looks like.
        # count_rpas() counts every structurally-resolvable address on the
        # air, which is every rotating device in radio range and therefore
        # mostly other people's phones. This describes the radio ENVIRONMENT
        # — how crowded it is, which bears on history size and CPU. Read
        # identity health from irks_* below, never from these two.
        "rpas_seen": int(resolver.get("rpa_count") or 0),
        "rpas_resolved": int(resolver.get("resolved") or 0),
        "resolver_errors": _len(resolver.get("errors") or []),
        "irk_devices_resolving": resolving,
        # Registered identities, and how many of them produced nothing at all.
        # `irks_silent` is the failure this report previously could not see: a
        # key that never matches looked exactly like a key nobody added.
        "irks_total": int(_identity.get("total") or 0),
        "irks_silent": int(_identity.get("silent") or 0),
        # Zeros above are only readable next to this. "None configured" and
        # "none working" are the same number and completely different bugs.
        "has_any_identity": bool(_identity.get("has_any")),
        # Which door the identities came in by, and which door actually works.
        # Fixed labels from PrivateBLEResolver.IDENTITY_SOURCES — no names.
        # "irk_capture" is a key saved from an irk-capture ESP32 (the phone
        # wizard, or the IRK Manager after Auto-detect); irk_capture_boards
        # below counts the ESP32s themselves.
        "irks_by_source": {k: v.get("total", 0)
                           for k, v in (_identity.get("by_source") or {}).items()},
        "irks_resolving_by_source": {k: v.get("resolving", 0)
                                     for k, v in (_identity.get("by_source") or {}).items()},
        "outside_now": _pos["outside"],
        "coverage_floor_active": getattr(coord, "_coverage_floor", None) is not None,
        # Identified objects the engine placed this poll, and judged outside.
        "positioned_now": _pos["positioned"],
        # What placed them: the match with the calibration points, the solve from the receivers' places, or the signal
        # map; and how many of them the first two put on different floors (presence_coordinator._placed).
        **({"placed_by": _by} if (_by := {k: _pos[k] for k in ("points", "receivers", "map", "floor_split") if _pos.get(k)}) else {}),
        # How long since HA (re)started, coarsely — restart churn is a health
        # signal; a start time finer than that would be one thing too many.
        "uptime": _uptime_bucket(time.monotonic() - started) if isinstance(started, (int, float)) else "unknown",
        # Maps whose stored scale and stored placement no longer describe the
        # same picture, and whether one of them is the map anchoring the house
        # (which makes rooms wrong on every OTHER floor too). A COUNT and a
        # flag — no map names, no coordinates, nothing about the building.
        # This class of bug cost a user weeks of screenshots to surface once.
        "maps_geometry_faulted": _geometry_faults,
        "geometry_fault_unreadable": _fault_unreadable,
        "geometry_fault_unplaced": _fault_unplaced,
        # The one condition that blanks a working house: placements on disk
        # and no scale to draw them at.
        "geometry_no_world_frame": _no_world_frame,
        # Floors whose rooms are a different size than the map they were
        # built from — the failure mode `maps_geometry_faulted` above cannot
        # see, because it only checks a map against itself. Rooms are traced
        # once and never re-derive, so a map can be fixed today and its rooms
        # can still be wrong from before. Counts only.
        "room_footprint_undersized": _room_undersized,
        "room_footprint_oversized": _room_oversized,
        # Maps whose two room records disagree by one shared factor.
        "maps_divergent": _maps_divergent,
        # NULL, not zero, and deliberately still here. It counted maps whose
        # solved matrix and whose decomposed fields described different
        # footprints — a state that needed two stored copies of one placement
        # to exist in. There is one copy, so the question has no answer, and a
        # ZERO in a series that used to carry real counts reads as "fixed"
        # rather than "unaskable". `maps_affine` and `anchor_is_affine` went
        # the other way: they described which KIND of stack a map had, and a
        # map does not have a stack.
        "stack_desync": None,
        # The three "is it set up at all" flags. Each is only meaningful on a
        # multi-storey house, so each carries the floor test in it rather than
        # leaving a bare False to be misread as a fault on a bungalow.
        "has_metre_anchor": _has_anchor,
        "floors_all_default": bool(len(mdl_floors) > 1 and floors_with_height == 0),
        "scanner_z_uniform": bool(len(mdl_floors) > 1 and len(radios) > 1
                                  and scanner_z_distinct <= 1),
        # How each scanner was matched to its HA device. `ambiguous` is the
        # one that matters: it means two scanners are named so that one
        # contains the other, which is the condition that used to assign an
        # area to the wrong radio (issue #65) and now refuses instead. A count
        # of installs carrying that naming is the only way to know whether the
        # refusal is rare or whether people hit it constantly and need the
        # names checked at setup. `unresolved` says the scanner has no HA
        # device at all, which is a different problem wearing the same face.
        # Counts by outcome only — never which radios, never their names.
        "radios_ambiguous": sum(1 for r in radios if r.get("device_match") == "ambiguous"),
        "radios_unresolved": sum(1 for r in radios if r.get("device_match") == "none"),
        "radios_matched_partial": sum(1 for r in radios if r.get("device_match") == "partial"),
    }
    # The Shelly rules' use (0.38.175: a scanner matched to its Shelly by its
    # network MAC + 2; 0.38.176: a scanner device with no area takes its
    # Shelly's), in the last snapshot built. Only from a house where one did.
    _sr = ble.get("shelly_rules") if isinstance(ble.get("shelly_rules"), dict) else {}
    for _k, _key in (("mac", "radios_shelly_mac"), ("area_via", "radios_area_via")):
        if isinstance(_sr.get(_k), int) and _sr[_k] > 0:
            health[_key] = _sr[_k]
    # Forensics switched on, in live mode, but not recording because the
    # licence no longer reaches Pro (0.38.191: it used to go on recording).
    # Only from a house with Forensics on.
    try:
        if settings.get("forensics_enabled") is True and settings.get("data_mode") == "live":
            from .forensics_store import _recording_enabled  # noqa: PLC0415
            health["forensics_paused_licence"] = not _recording_enabled(hass)
    except Exception:
        _quiet_error("telemetry:payload_forensics_paused")
        pass
    # Rooms on one floor drawn over each other by more than 10 cm (0.38.193):
    # a hand-traced outline past its wall, which can put a flight of stairs
    # or a device in the wrong room. Pairs counted; only with rooms drawn.
    try:
        from .setup_checks import rooms_overlapping  # noqa: PLC0415
        _geo = dom.get(DATA_MODEL).room_geometry_m() if dom.get(DATA_MODEL) is not None else {}
        if _geo:
            health["rooms_overlap"] = rooms_overlapping(_geo)
    except Exception:
        _quiet_error("telemetry:payload_rooms_overlap")
        pass
    # Plans placed out of shape (setup_checks.plans_out_of_shape, 2026-11-16): a count, only with a plan placed.
    try:
        from .setup_checks import plans_out_of_shape  # noqa: PLC0415
        _tf = (getattr(dom.get(DATA_MODEL), "data", None) or {}).get("map_transforms") or {}
        if _tf:
            health["plans_out_of_shape"] = len(plans_out_of_shape((getattr(dom.get(DATA_MAPS), "data", None) or {}).get("maps"), _tf))
    except Exception:
        _quiet_error("telemetry:payload_plans_out_of_shape")
        pass
    # 0.38.122's fixes, read at the report. Each is left out, not a 0, when
    # what it reads is not there, and a failure leaves out only that one.
    # #149: calibration points whose room is no room (an [auto] point with a
    # pin's device label) — should stop growing.
    try:
        if dom.get("calibration") is not None:
            from homeassistant.helpers import area_registry as _ar  # noqa: PLC0415
            _known = {str(r) for f in floors.values() if isinstance(f, dict) for r in (f.get("rooms") or {})}
            _known |= {str(a.name) for a in _ar.async_get(hass).async_list_areas()}
            _pt_rooms = (str(p.get("room") or "") for p in cal_points if isinstance(p, dict))
            health["cal_points_phantom_room_n"] = sum(1 for r in _pt_rooms if r and r not in _known)
            # 0.38.177: the last report had points, this one none, and no
            # clear was recorded in between (calibration_points_seen, kept by
            # send_now and by every clear) — calibration lost, not cleared.
            # Only with the calibration store loaded, as above.
            _seen = settings.get("calibration_points_seen")
            if isinstance(_seen, int) and not isinstance(_seen, bool) and _seen > 0 and not cal_points:
                health["calibration_points_vanished"] = True
    except Exception as err:
        _quiet_error("telemetry:payload_cal_phantom_rooms")
        _LOGGER.debug("Telemetry: calibration health left out: %s", err)
    # 0.38.177: fewer maps than the last report, with no delete recorded in
    # between (maps_seen, kept by send_now and by every delete).
    try:
        _maps_seen = settings.get("maps_seen")
        _maps_now = _len(maps.get("maps") or [])
        if isinstance(_maps_seen, int) and not isinstance(_maps_seen, bool) and _maps_now < _maps_seen \
                and dom.get(DATA_MAPS) is not None:
            health["maps_vanished"] = True
    except Exception as err:
        _quiet_error("telemetry:payload_maps_vanished")
        _LOGGER.debug("Telemetry: cal_points_phantom_room_n left out: %s", err)
    # #147: Beacon Tune pins on a device that moves (tune_save_plan.js
    # tuneBeaconHeld: private_ble or followed; a Bermuda entity is a fixed
    # beacon too, so not counted) —
    # should not grow.
    try:
        if isinstance(objects.get("list"), list):
            _live = {o.get("key"): o for o in obj_list if isinstance(o, dict)}
            _followed = {str(f).upper() for f in (settings.get("followed_addrs") or []) if f}
            _movers = 0
            for _k in (fab.get("beacon_positions_m") or {}):
                _o = _live.get(_k)
                if _o is not None and (_o.get("kind") == "private_ble" or any(
                        str(_o.get(f) or "").upper() in _followed
                        for f in ("key", "address", "entity_id", "canonical_id"))):
                    _movers += 1
            health["pinned_movers_n"] = _movers
    except Exception as err:
        _quiet_error("telemetry:payload_pinned_movers")
        _LOGGER.debug("Telemetry: pinned_movers_n left out: %s", err)
    # #153: PadSpan trackers and sensors registered again as <entity_id>_2 —
    # should not grow.
    try:
        from homeassistant.helpers import entity_registry as _er  # noqa: PLC0415
        _ids = {str(e.entity_id) for e in _er.async_get(hass).entities.values()
                if e.platform == DOMAIN and str(e.entity_id).startswith(("device_tracker.", "sensor."))}
        _bases = (re.fullmatch(r"(.+)_\d+", _eid) for _eid in _ids)
        health["entity_dup_n"] = sum(1 for _m in _bases if _m and _m.group(1) in _ids)
    except Exception as err:
        _quiet_error("telemetry:payload_entity_dups")
        _LOGGER.debug("Telemetry: entity_dup_n left out: %s", err)
    try:
        _ids = _padspan_device_ids(hass)
        if _ids:
            health["device_ids"] = _ids
    except Exception as err:
        _quiet_error("telemetry:payload_device_ids")
        _LOGGER.debug("Telemetry: device_ids left out: %s", err)
    # How many irk-capture ESP32s (github.com/DerekSeaman/irk-capture) this
    # Home Assistant has. With irks_by_source["irk_capture"] above: how many
    # homes get phone keys that way, and whether those keys work. A count
    # only, read here once per report; never a name, an entity id or a key.
    try:
        from .ws_irk import _irk_capture_devices  # noqa: PLC0415
        health["irk_capture_boards"] = len(_irk_capture_devices(hass))
    except Exception as err:
        _quiet_error("telemetry:payload_irk_capture_boards")
        _LOGGER.debug("Telemetry: irk_capture_boards left out: %s", err)
    # Each phone, watch and tablet by kind and by the way it is followed, and
    # how well each way worked since the last report (phone_report.py): does
    # anything but a key follow an iPhone? Kinds, ways, shares and counts only.
    # One that fails its own check is left out alone (checked_section), never the report.
    try:
        from . import phone_report as _phones  # noqa: PLC0415
        _ph = _phones.checked_section(
            hass, _phones.take_window(hass) if consume else _phones.window(hass),
            getattr(coord, "data", None), ble.get("advertisements"), getattr(coord, "is_identified_object", None))
        if _ph is not None:
            health["phones"] = _ph
    except Exception as err:
        _quiet_error("telemetry:payload_phones")
        _LOGGER.debug("Telemetry: phones left out: %s", err)
    try:
        from . import perf_sampler as _ps  # noqa: PLC0415
        _pw = _ps.take_window(hass) if consume else _ps.window(hass)
        health["perf"] = _perf_payload(_pw, _ps.cached_cpus(hass) or 0)
        _log = _ps.run_log(hass)
        _runs = _pw.runs if consume else (_log.peek() if _log is not None else None)
        if _runs is not None:
            health["runs"] = _runs_payload(_runs)
    except Exception:
        _quiet_error("telemetry:payload_perf")
        pass
    # Errors handled quietly since the last report (quiet_errors.py): fixed
    # site names and counts, never an error's text. Only when any fired.
    _quiet = _quiet_errors.report_counts(consume)
    if _quiet:
        health["quiet_errors"] = _quiet
    usage = _take_counters(hass) if consume else dict(dom.get(_DATA_COUNTERS) or {})
    _drops = usage.pop("proxy_rate_drop", 0)
    if isinstance(_drops, int) and _drops > 0:
        usage[f"proxy_rate_drops:{_proxy_drop_bucket(_drops)}"] = 1
    try:
        from .onboarding import report_events as _onb_events  # noqa: PLC0415
        for _ev in _onb_events(settings):
            usage[_ev] = 1
    except Exception as err:
        _quiet_error("telemetry:payload_onboarding")
        _LOGGER.debug("Telemetry: onboarding left out: %s", err)
    _screens = _screens_listed(dom.get(_DATA_SCREEN_WORDS_TAKEN if consume else _DATA_SCREEN_WORDS))
    if _screens:
        env["screens"] = _screens
    _top = top_screen(dom.get(_DATA_SCREEN_MIN_TAKEN if consume else _DATA_SCREEN_MIN),
                      dom.get(_DATA_WINDOW_START_TAKEN) if consume else _window_start(hass), time.time(), _ha_tz(hass))
    if _top is not None:
        env["top_screen"] = _top
    # The add-ons (addon_report.py): read before the usage counters can be trimmed for size below.
    addons: dict[str, Any] | None = None
    try:
        addons = _addon_report.section(hass, settings, usage, env)
    except Exception as err:
        _quiet_error("telemetry:payload_addons")
        _LOGGER.debug("Telemetry: add-ons left out: %s", err)
    # WARNING+ log lines by module since the last report — the "what broke"
    # signal for the parts of the code the developer cannot exercise.
    errors: dict[str, int] = {}
    try:
        from .ws_common import _log_handler  # noqa: PLC0415
        if _log_handler is not None:
            errors = _log_handler.take_counts() if consume else dict(_log_handler.counts)
    except Exception:
        _quiet_error("telemetry:payload_log_counts")
        errors = {}

    import sys as _sys  # noqa: PLC0415
    payload = {
        "schema": SCHEMA,
        "install_id": str(settings.get("telemetry_install_id") or ""),
        "day": time.strftime("%Y-%m-%d", time.gmtime()),
        "version": BUILD_VERSION,
        "edition": _edition(),
        "tier": _tier(hass),
        "ha_version": ha_version,
        "python": f"{_sys.version_info.major}.{_sys.version_info.minor}",
        "env": env,
        "features": features,
        "usage": usage,
        "health": health,
        "errors": errors,
        "presets": presets,
    }
    if addons:
        payload["addons"] = addons
    # Where installs are and which translations matter: only what the person
    # set in Home Assistant, never anything looked up from the address.
    cfg = getattr(hass, "config", None)
    country, language = getattr(cfg, "country", None), getattr(cfg, "language", None)
    if isinstance(country, str) and _COUNTRY_RE.fullmatch(country.strip().upper()):
        payload["country"] = country.strip().upper()
    if isinstance(language, str) and _LANGUAGE_RE.fullmatch(language.strip()):
        payload["language"] = language.strip()
    # Only from a key on more than two homes (the ones that need the report):
    # a house with one or two sends exactly what it always did.
    _sd = (lambda s: s.data if s else {})(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS))
    _grp = licence_group(str(_sd.get("forensics_license_key") or ""))
    from .licence_homes import rule_homes as _rule_homes  # noqa: PLC0415
    if _grp and _rule_homes(_sd) > 2:     # PadSpan's homes (homes_padspan), else every home (an older server)
        payload["licence_group"] = _grp
    # The quiet-error counts ride only when there is room: on a day too full
    # they are the first to go, before any preset or usage counter.
    if len(json.dumps(payload)) > _MAX_BYTES:
        health.pop("quiet_errors", None)
    # The cap refuses the WHOLE report, and a refused one keeps its counters,
    # so the next is no smaller: one busy day silenced an install until HA
    # restarted. The presets are a courtesy sample (popular_presets.py) — on
    # a day too full for all ten, fewer go, and the counts still do.
    while presets and len(json.dumps(payload)) > _MAX_BYTES:
        presets.pop()
    # Then the phones' rows (phone_report.shrink), the least kind first and the
    # iPhones last, before any usage counter goes.
    _ph = health.get("phones")
    if isinstance(_ph, dict) and len(json.dumps(payload)) > _MAX_BYTES:
        from .phone_report import shrink as _phones_shrink  # noqa: PLC0415
        while len(json.dumps(payload)) > _MAX_BYTES and _phones_shrink(_ph):
            pass
    # Then the rarest usage counters (fewest counts first), so a day with
    # more kinds of event than fit still reports; how many went is said.
    if len(json.dumps(payload)) > _MAX_BYTES and usage:
        dropped = 0
        # A refusal or a failure is rare and the field signal itself (the audit's C13): those go last.
        for k in sorted(usage, key=lambda k: (_kept_last(k), usage[k], k)):
            del usage[k]
            dropped += 1
            health["usage_dropped"] = dropped
            if len(json.dumps(payload)) <= _MAX_BYTES:
                break
    return payload


def assert_shareable(payload: dict[str, Any]) -> None:
    """Refuse a report that carries anything identifier-shaped.

    Walks every key and value. Raises ValueError naming the offence. The
    install id is exempt from the UUID rule by position (it IS a UUID, by
    design, and nothing else); every other UUID/MAC/32-hex/key/IP anywhere
    is a bug — the report is built from counts, so there is no honest way
    for one to be there.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload is not a dict")
    extra = set(payload.keys()) - _TOP_KEYS
    if extra:
        raise ValueError(f"unexpected top-level keys: {sorted(extra)}")

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(str(k), path + "." + str(k) + "<key>")
                walk(v, path + "." + str(k))
        elif isinstance(node, (list, tuple)):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        elif isinstance(node, str):
            if path == ".install_id":
                if node and not _UUID_RE.fullmatch(node):
                    raise ValueError("install_id is not a UUID")
                return
            if path == ".country" and not _COUNTRY_RE.fullmatch(node):
                raise ValueError("country is not a two-letter code")
            if path == ".language" and not _LANGUAGE_RE.fullmatch(node):
                raise ValueError("language is not a language tag")
            if path == ".licence_group":
                if not _GROUP_RE.fullmatch(node):
                    raise ValueError("licence_group is not a group code")
                return
            # Most specific first, so the message names the real shape (a
            # UUID's tail is also twelve hex digits).
            for name, rx in (("UUID", _UUID_RE), ("32-hex", _HEX32_RE), ("licence key", _KEY_RE),
                             ("MAC address", _MAC_RE), ("IP address", _IPV4_RE),
                             ("IPv6 address", _IPV6_RE), ("email address", _EMAIL_RE),
                             ("entity id", _ENTITY_RE)):
                if rx.search(node):
                    raise ValueError(f"{name} in {path}")
            if len(node) > 64:
                raise ValueError(f"string too long in {path}")
        elif node is None or isinstance(node, (bool, int, float)):
            return
        else:
            raise ValueError(f"unexpected value type {type(node).__name__} in {path}")

    walk(payload, "")
    _check_load_sections(payload)
    if len(json.dumps(payload)) > _MAX_BYTES:
        raise ValueError("payload too large")


# env.phone_tag_waiting: heldout.count_bucket's bands above 0 (it is sent only above 0).
PHONE_TAG_BANDS: tuple[str, ...] = ("1_2", "3_5", "6_10", "gt10")
# PadSpan's old phone tags taken out of Home Assistant's tag list at the start that did it (tag_integration
# .remove_key_tags), by their number; later starts find none and count none.
PHONE_TAGS_EVENTS: frozenset[str] = frozenset({"phone_tags:replaced"})


def _check_load_sections(payload: dict[str, Any]) -> None:
    """env.hw and health.perf carry only the keys and words listed in
    HW_VALUES / PERF_METRICS / PERF_OVER, and only finite, non-negative
    numbers (health.quiet_errors: only the site names in quiet_errors.SITES,
    each with a count) — the generic walk refuses identifier SHAPES; this refuses
    anything that is not on the list at all (a board's model string, a
    hostname, a NaN the receiver could not parse)."""
    def _num(v: Any, path: str, *, allow_none: bool = False) -> None:
        if v is None and allow_none:
            return
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise ValueError(f"not a count in {path}")

    env = payload.get("env")
    # The opt-in made complete (2026-12-25): the channel one word; the walls' and rooms' maps keyed by fixed words only
    # (materials.CLASSES and "open" an open edge; presence_rules' outdoor kinds), each with a count; and the plain
    # counts whole numbers. They come from code lists today: this holds them there (the audit's C12).
    if isinstance(env, dict):
        if "channel" in env and env["channel"] not in CHANNEL_WORDS:
            raise ValueError("env.channel not in the vocabulary")
        from .materials import CLASSES as _wall_kinds  # noqa: PLC0415
        for key, kinds in (("wall_classes", (*_wall_kinds, "open")), ("linked_walls", (*_wall_kinds, "open")),
                           ("outdoor_rooms", ("open", "covered"))):
            if key in env:
                m = env[key]
                if not isinstance(m, dict) or not all(k in kinds for k in m):
                    raise ValueError(f"env.{key} not in the vocabulary")
                for k, v in m.items():
                    _num(v, f"env.{key}.{k}")
        for key in ("radars_linked", "parked_things", "nested_rooms", "inverted_walls"):
            if key in env and (isinstance(env[key], bool) or not isinstance(env[key], int) or env[key] < 0):
                raise ValueError(f"env.{key} is not a count")
        if "phone_tag_waiting" in env and env["phone_tag_waiting"] not in PHONE_TAG_BANDS:
            raise ValueError("env.phone_tag_waiting not in the vocabulary")
    if isinstance(env, dict) and "quiet_hidden" in env and env["quiet_hidden"] not in QUIET_HIDDEN_BUCKETS:
        raise ValueError("env.quiet_hidden not in the vocabulary")
    if isinstance(env, dict) and "heldout" in env:
        from .heldout import BETTER_WORDS, COUNT_BUCKETS, MEDIAN_BUCKETS, ROOM_BUCKETS  # noqa: PLC0415
        ho = env["heldout"]
        words = {"knn_room": ROOM_BUCKETS, "sp_room": ROOM_BUCKETS, "knn_med": MEDIAN_BUCKETS,
                 "sp_med": MEDIAN_BUCKETS, "better": BETTER_WORDS,
                 "untest": COUNT_BUCKETS, "disagree": COUNT_BUCKETS,
                 "knn_unplaced": COUNT_BUCKETS, "sp_unplaced": COUNT_BUCKETS}
        if not isinstance(ho, dict) or not all(k in words and v in words[k] for k, v in ho.items()):
            raise ValueError("env.heldout not in the vocabulary")
    if isinstance(env, dict) and "location_truth" in env:
        from .heldout import ROOM_BUCKETS  # noqa: PLC0415
        lt = env["location_truth"]
        words = {"by": ("robovac", "spots"), "floor": ROOM_BUCKETS, "room": ROOM_BUCKETS}
        if not isinstance(lt, dict) or not all(k in words and v in words[k] for k, v in lt.items()):
            raise ValueError("env.location_truth not in the vocabulary")
    if isinstance(env, dict) and "room_walk" in env:
        from .room_walk import CHANGE_WORDS, WALKS_BUCKETS  # noqa: PLC0415
        rw = env["room_walk"]
        words = {"walks": WALKS_BUCKETS, "change": CHANGE_WORDS}
        if not isinstance(rw, dict) or not all(k in words and v in words[k] for k, v in rw.items()):
            raise ValueError("env.room_walk not in the vocabulary")
    if isinstance(env, dict) and "room_connections" in env:
        from .heldout import COUNT_BUCKETS, ROOM_BUCKETS  # noqa: PLC0415
        from .room_graph import KINDS  # noqa: PLC0415
        rc = env["room_connections"]
        words = {**{k: COUNT_BUCKETS for k in (*KINDS, "derived", "owner", "edited", "off")},
                 "test": ("better", "kept", "too_few"), "before": ROOM_BUCKETS, "after": ROOM_BUCKETS}
        if not isinstance(rc, dict) or not all(k in words and v in words[k] for k, v in rc.items()):
            raise ValueError("env.room_connections not in the vocabulary")
    if isinstance(env, dict) and "install_age" in env and env["install_age"] not in INSTALL_AGE_WORDS:
        raise ValueError("env.install_age not in the vocabulary")
    if isinstance(env, dict) and "heard_from" in env and env["heard_from"] not in HEARD_WORDS:
        raise ValueError("env.heard_from not in the vocabulary")
    if isinstance(env, dict) and "purpose" in env:
        from .onboarding import purpose_keys as _purpose_keys  # noqa: PLC0415
        pp = env["purpose"]
        if not isinstance(pp, list) or not pp or _purpose_keys(pp) != pp:
            raise ValueError("env.purpose not in the vocabulary")
    if isinstance(env, dict) and "purpose_ask" in env:
        from .onboarding import PURPOSE_ASK_WORDS  # noqa: PLC0415
        if env["purpose_ask"] not in PURPOSE_ASK_WORDS:
            raise ValueError("env.purpose_ask not in the vocabulary")
    if isinstance(env, dict) and "security_ask" in env:
        from .settings_store import SECURITY_ASK_WORDS  # noqa: PLC0415
        if env["security_ask"] not in SECURITY_ASK_WORDS:
            raise ValueError("env.security_ask not in the vocabulary")
    if isinstance(env, dict) and "emergency_count" in env:
        ec = env["emergency_count"]
        if isinstance(ec, bool) or not isinstance(ec, int) or ec < 1:
            raise ValueError("env.emergency_count is not a count above 0")
    if isinstance(env, dict) and ("store" in env or "used_in" in env):
        from .report_context import STORE_WORDS, USED_IN_KEYS  # noqa: PLC0415
        if "store" in env and env["store"] not in STORE_WORDS:
            raise ValueError("env.store not in the vocabulary")
        used = env.get("used_in", {})
        if not isinstance(used, dict) or not all(
                k in USED_IN_KEYS and isinstance(v, int) and not isinstance(v, bool) and v >= 0 for k, v in used.items()):
            raise ValueError("env.used_in is not two counts")
    if isinstance(env, dict) and "guest" in env:
        from .guest_tags import REPORT_WORDS as _GW  # noqa: PLC0415
        gst = env["guest"]
        if not isinstance(gst, dict) or not all(k in _GW and v in _GW[k] for k, v in gst.items()):
            raise ValueError("env.guest not in the vocabulary")
    if isinstance(env, dict) and "ai" in env:
        a = env["ai"]
        words = {"task": AI_TASK_WORDS, "claude": PLAN_BUILD_UNLOCK, "claude_available": ("yes",)}
        if not isinstance(a, dict) or not a or not all(k in words and v in words[k] for k, v in a.items()):
            raise ValueError("env.ai not in the vocabulary")
    if isinstance(env, dict) and "mapping" in env:
        from .ai_wizard import MAPPING_WORDS  # noqa: PLC0415
        mp = env["mapping"]
        if not isinstance(mp, dict) or "stuck" not in mp or not all(k in MAPPING_WORDS and v in MAPPING_WORDS[k] for k, v in mp.items()):
            raise ValueError("env.mapping not in the vocabulary")
    if isinstance(env, dict) and "plans" in env:
        pl = env["plans"]
        if not isinstance(pl, dict) or not pl or not all(
                (k in PLAN_SOURCES and v in PLAN_STAGES) or ((k in PLAN_SCAN_COUNTS or (k.endswith("_n") and k[:-2] in PLAN_SOURCES))
                                                             and v in PLAN_COUNT_WORDS)
                for k, v in pl.items()):
            raise ValueError("env.plans not in the vocabulary")
    if isinstance(env, dict) and "presence_cfg" in env:
        pc = env["presence_cfg"]
        if not isinstance(pc, dict) or not all(k in PRESENCE_CFG_WORDS and v in PRESENCE_CFG_WORDS[k] for k, v in pc.items()):
            raise ValueError("env.presence_cfg not in the vocabulary")
    if isinstance(env, dict) and "vacation" in env:
        from .vacation_mode import REPORT_WORDS as _VW  # noqa: PLC0415
        vac = env["vacation"]
        if not isinstance(vac, dict) or not all(k in _VW and v in _VW[k] for k, v in vac.items()):
            raise ValueError("env.vacation not in the vocabulary")
    if isinstance(env, dict) and "power_teams" in env:
        pt = env["power_teams"]

        def _count(v: Any) -> bool:
            return isinstance(v, int) and not isinstance(v, bool) and v >= 0
        if not isinstance(pt, dict) or not pt or not all(
                (k in POWER_TEAM_COUNTS and _count(v))
                or (k in POWER_TEAM_WORDS and isinstance(v, dict) and all(w in POWER_TEAM_WORDS[k] and _count(n) for w, n in v.items()))
                for k, v in pt.items()):
            raise ValueError("env.power_teams not in the vocabulary")
    if isinstance(env, dict) and "energy" in env:
        from .energy import report_ok as _energy_ok  # noqa: PLC0415
        if not _energy_ok(env["energy"]):
            raise ValueError("env.energy not in the vocabulary")
    if isinstance(env, dict) and "ripple" in env:
        from .ripple import report_ok as _ripple_ok  # noqa: PLC0415
        if not _ripple_ok(env["ripple"]):
            raise ValueError("env.ripple not in the vocabulary")
    if isinstance(env, dict) and "top_screen" in env:
        ts = env["top_screen"]
        if (not isinstance(ts, dict) or set(ts) != set(TOP_SCREEN_KEYS)
                or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in ts.values())
                or ts["min"] > ts["window_min"] or ts["min_7_23"] > ts["window_min_7_23"]):
            raise ValueError("env.top_screen is not four minute counts")
    if isinstance(env, dict) and "screens" in env:
        scr = env["screens"]
        if (not isinstance(scr, list) or len(scr) > SCREENS_LISTED
                or not all(isinstance(s, list) and len(s) <= _SCREEN_WORDS_MAX
                           and all(w in SCREEN_WORDS for w in s) for s in scr)):
            raise ValueError("env.screens not lists of screen words")
    feats = payload.get("features")
    if isinstance(feats, dict):
        for k, words in OVERVIEW_SET.items():
            if k in feats and not (isinstance(feats[k], list) and all(w in words for w in feats[k])):
                raise ValueError(f"features.{k} not in the vocabulary")
    hw = env.get("hw") if isinstance(env, dict) else None
    if hw is not None:
        if not isinstance(hw, dict):
            raise ValueError("env.hw is not a dict")
        for k, v in hw.items():
            if k == "cpus":
                if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= HW_MAX_CPUS:
                    raise ValueError("env.hw.cpus out of range")
            elif k in HW_VALUES:
                if v not in HW_VALUES[k]:
                    raise ValueError(f"env.hw.{k} not in the vocabulary")
            else:
                raise ValueError(f"unexpected key in env.hw: {str(k)[:32]}")
    health = payload.get("health")
    perf = health.get("perf") if isinstance(health, dict) else None
    if perf is not None:
        if not isinstance(perf, dict):
            raise ValueError("health.perf is not a dict")
        for k, v in perf.items():
            if k == "samples":
                _num(v, "health.perf.samples")
            elif k == "over":
                if not isinstance(v, dict):
                    raise ValueError("health.perf.over is not a dict")
                for ok, ov in v.items():
                    if ok not in PERF_OVER:
                        raise ValueError(f"unexpected key in health.perf.over: {str(ok)[:32]}")
                    _num(ov, f"health.perf.over.{ok}")
            elif k in PERF_METRICS:
                if not isinstance(v, dict):
                    raise ValueError(f"health.perf.{k} is not a dict")
                for sk, sv in v.items():
                    if sk not in PERF_METRICS[k][1]:
                        raise ValueError(f"unexpected key in health.perf.{k}: {str(sk)[:32]}")
                    _num(sv, f"health.perf.{k}.{sk}", allow_none=True)
            else:
                raise ValueError(f"unexpected key in health.perf: {str(k)[:32]}")
    runs = health.get("runs") if isinstance(health, dict) else None
    if runs is not None:
        if not isinstance(runs, dict):
            raise ValueError("health.runs is not a dict")
        for k, v in runs.items():
            if k not in RUNS_KEYS:
                raise ValueError(f"unexpected key in health.runs: {str(k)[:32]}")
            _num(v, f"health.runs.{k}")
    if isinstance(health, dict) and "quiet_errors" in health:
        _quiet_errors.check_report(health["quiet_errors"])
    if isinstance(health, dict) and "phones" in health:
        from .phone_report import check as _phones_check  # noqa: PLC0415
        _phones_check(health["phones"])
    if "addons" in payload:
        _addon_report.check(payload["addons"])


# ── the schedule ─────────────────────────────────────────────────────────────

async def ensure_install_id(hass: HomeAssistant) -> str:
    """Mint the anonymous id on first use; return it."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        return ""
    cur = str(st.data.get("telemetry_install_id") or "")
    if cur and _UUID_RE.fullmatch(cur):
        return cur
    new = str(uuid.uuid4())
    await st.async_set(telemetry_install_id=new)
    return new


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _days_since_report(hass: HomeAssistant) -> int:
    """Whole UTC days since the last report went (a large number: never)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    try:
        last = date.fromisoformat(str((st.data if st else {}).get("telemetry_last_day") or ""))
        return (date.fromisoformat(_today()) - last).days
    except ValueError:
        return 10_000


async def ensure_snapshot(hass: HomeAssistant) -> None:
    """Make sure there IS a snapshot to read the environment from.

    Half the report — scanners, objects, resolver health — comes from the
    live snapshot, which is built on demand and cached. A report sent ten
    minutes after a restart, with nobody looking at the panel, would
    otherwise say "0 scanners, 0 objects" about a full house. Measured on
    the first real send: exactly that. The builder serves its own cache when
    one is fresh, so this costs nothing when the panel is open.
    """
    try:
        from .snapshot_builder import _live_snapshot  # noqa: PLC0415
        snap = await _live_snapshot(hass)
        # A big crowd: the strangers the update leaves out, counted with it
        # (objects_total and the rest) as they were before (#91).
        if (((snap or {}).get("objects") or {}).get("summary") or {}).get("held_old"):
            from .snapshot_builder import held_objects  # noqa: PLC0415
            await held_objects(hass)
    except Exception as err:
        _quiet_error("telemetry:ensure_snapshot")
        _LOGGER.debug("Telemetry could not build a snapshot: %s", err)


async def ensure_hw(hass: HomeAssistant) -> None:
    """Make sure env.hw names the installation type and board, not
    "unknown" because the sampler's first tick has not come yet. Detected
    once; a no-op after that."""
    try:
        from . import perf_sampler  # noqa: PLC0415
        await perf_sampler.async_ensure_hw(hass)
    except Exception as err:
        _quiet_error("telemetry:ensure_hw")
        _LOGGER.debug("Telemetry could not read the hardware class: %s", err)


async def ensure_plan_ai(hass: HomeAssistant) -> None:
    """Load the plan AI's store in a house with a plan (it loads on first use),
    so env.mapping's rule knows whether Line up or Rooms from plans was used
    when nobody has opened the Plans tool since the restart."""
    try:
        if (getattr(hass.data.get(DOMAIN, {}).get(DATA_MAPS), "data", None) or {}).get("maps"):
            from .plan_ai import async_get_store  # noqa: PLC0415
            await async_get_store(hass)
    except Exception as err:
        _quiet_error("telemetry:ensure_plan_ai")
        _LOGGER.debug("Telemetry could not read the plan AI's store: %s", err)


async def ensure_ripple(hass: HomeAssistant) -> None:
    """Work Ripple's links out (ripple.async_links: off the event loop, kept while nothing changes) so env.ripple's link
    counts are this house's as it is now, also when no Atlas has asked since the restart. Nothing while Ripple isn't read."""
    try:
        from .ripple import async_links  # noqa: PLC0415
        await async_links(hass)
    except Exception as err:
        _quiet_error("telemetry:ensure_ripple")
        _LOGGER.debug("Telemetry could not read Ripple's links: %s", err)


async def ensure_scan_places(hass: HomeAssistant) -> None:
    """Work the room scans' places out (scan_history.places_now: off the event loop, each place's model kept while
    nothing changes) so env.plans counts this house's places and captures as they are now (PLAN_SCAN_COUNTS), also when
    nothing has read them since the restart. Nothing in a house with no room scan."""
    try:
        maps = (getattr(hass.data.get(DOMAIN, {}).get(DATA_MAPS), "data", None) or {}).get("maps") or []
        if any(isinstance(m, dict) and m.get("kind") == "scan" for m in maps):
            from .scan_history import places_now  # noqa: PLC0415
            await places_now(hass)
    except Exception as err:
        _quiet_error("telemetry:ensure_scan_places")
        _LOGGER.debug("Telemetry could not read the room scans' places: %s", err)


async def send_now(hass: HomeAssistant, *, force: bool = False) -> dict[str, Any]:
    """Build, check, POST. Returns {"sent": bool, "reason": str, "bytes": n}.

    At most one report per UTC day: the day of the last successful send is
    persisted (`telemetry_last_day`), so a restart or reload does not send
    again — the scheduler fires after every start (async_setup_telemetry). `force` is the
    "Send a report now" button. The windows (counters, log counts, resolved
    keys) are taken once the report has passed the gate, before the POST is
    awaited — what is counted while it is in flight belongs to the next
    report (review, 2026-09-27: taken after the await, it went with neither)
    — and a failed send gives them back, so a refused or failed send keeps
    the day's counts for the next attempt.
    """
    if not enabled(hass):
        return {"sent": False, "reason": "disabled", "bytes": 0}
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not force and st and str(st.data.get("telemetry_last_day") or "") == _today():
        return {"sent": False, "reason": "already sent today", "bytes": 0}
    await ensure_install_id(hass)
    await ensure_snapshot(hass)
    await ensure_hw(hass)
    await ensure_plan_ai(hass)
    await ensure_ripple(hass)
    await ensure_scan_places(hass)
    payload = build_payload(hass, consume=False)
    try:
        assert_shareable(payload)
    except ValueError as err:
        _LOGGER.error("Telemetry report refused before sending: %s", err)
        return {"sent": False, "reason": f"refused: {err}", "bytes": 0}
    body = json.dumps(payload).encode()
    # Nothing awaited since build_payload: these are what the report holds.
    taken = _take_windows(hass)
    try:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415
        session = async_get_clientsession(hass)
        async with session.post(TELEMETRY_URL, data=body,
                                headers={"Content-Type": "application/json"}, timeout=15) as resp:
            ok = 200 <= resp.status < 300
            if not ok:
                _LOGGER.debug("Telemetry HTTP %s", resp.status)
                _give_back_windows(hass, taken)
                return {"sent": False, "reason": f"http {resp.status}", "bytes": len(body)}
            try:
                reply = await resp.json(content_type=None)
            except Exception:
                _quiet_error("telemetry:send_reply_json")
                reply = None
    except Exception as err:  # network errors are expected and non-fatal
        _quiet_error("telemetry:send_post")
        _LOGGER.debug("Telemetry send failed: %s", err)
        _give_back_windows(hass, taken)
        return {"sent": False, "reason": "network", "bytes": len(body)}
    if st:
        try:
            # The licence word this report said, so the next one can say when it changed (addons.was).
            _seen = st.data.get(_addon_report.SEEN_KEY) if isinstance(st.data.get(_addon_report.SEEN_KEY), dict) else {}
            _lic = (payload.get("addons") or {}).get("licence")
            await st.async_set(telemetry_last_day=_today(),
                               calibration_points_seen=int((payload.get("env") or {}).get("calibration_points") or 0),
                               maps_seen=int((payload.get("env") or {}).get("maps") or 0),
                               **({_addon_report.SEEN_KEY: {**_seen, "licence": _lic}} if _lic else {}))
        except Exception:
            _quiet_error("telemetry:send_last_day")
            pass
    # A new install's first steps went: never again (onboarding.py).
    try:
        from .onboarding import async_mark_reported  # noqa: PLC0415
        await async_mark_reported(hass, [k for k in payload.get("usage") or {} if k in ONBOARDING_EVENTS])
    except Exception as err:
        _quiet_error("telemetry:send_onboarding")
        _LOGGER.debug("Telemetry: onboarding not marked sent: %s", err)
    # The reply may carry a free-year Pro invite (pro_invite.py). Never fatal.
    try:
        from .pro_invite import store_from_reply  # noqa: PLC0415
        await store_from_reply(hass, reply)
    except Exception as err:
        _quiet_error("telemetry:send_pro_invite")
        _LOGGER.debug("Pro invite from the report reply not kept: %s", err)
    return {"sent": True, "reason": "", "bytes": len(body)}


async def async_send_removed(hass: HomeAssistant) -> bool:
    """PadSpan is being deleted from Home Assistant: one last report from a
    house whose report is on, so the developer can tell "removed" from "the
    machine is off". It carries the anonymous id, the day, the version and the
    one flag (usage.integration_removed), and nothing about the house. A
    house with the report off sends nothing. Never blocks or fails the removal."""
    try:
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        data = getattr(st, "data", None)
        if not isinstance(data, dict):
            from homeassistant.helpers.storage import Store  # noqa: PLC0415
            from .const import SETTINGS_STORE_KEY  # noqa: PLC0415
            data = await Store(hass, 1, SETTINGS_STORE_KEY).async_load()
        if not isinstance(data, dict) or data.get("telemetry_enabled") is not True:
            return False
        install_id = str(data.get("telemetry_install_id") or "")
        if not _UUID_RE.fullmatch(install_id):
            return False
        payload = {"schema": SCHEMA, "install_id": install_id, "day": time.strftime("%Y-%m-%d", time.gmtime()),
                   "version": BUILD_VERSION, "usage": {"integration_removed": 1}}
        assert_shareable(payload)
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415
        async with async_get_clientsession(hass).post(
                TELEMETRY_URL, data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"}, timeout=5) as resp:
            return 200 <= resp.status < 300
    except Exception as err:  # noqa: BLE001 - the removal goes ahead whatever happens here
        _quiet_error("telemetry:send_removed")
        _LOGGER.debug("Telemetry: the removal was not reported: %s", err)
        return False


def reset_windows(hass: HomeAssistant) -> None:
    """Start the usage and error windows now — called at opt-in, so the first
    report carries nothing from before the person said yes."""
    hass.data.setdefault(DOMAIN, {})[_DATA_COUNTERS] = {}
    hass.data[DOMAIN][_DATA_SCREENS] = set()
    hass.data[DOMAIN][_DATA_SCREEN_WORDS] = {}
    hass.data[DOMAIN][_DATA_SCREEN_MIN] = {}
    hass.data[DOMAIN][_DATA_SCREEN_BEAT] = {}
    hass.data[DOMAIN][_DATA_WINDOW_START] = time.time()
    # The phones' window before the file is written, so the file holds none of it either.
    try:
        from . import phone_report  # noqa: PLC0415
        phone_report.reset_window(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("telemetry:reset_phones")
    _persist_counters(hass, now=True)
    _quiet_errors.mark_reported()
    try:
        from .ws_common import _log_handler  # noqa: PLC0415
        if _log_handler is not None:
            _log_handler.take_counts()
    except Exception:
        _quiet_error("telemetry:reset_log_counts")
        pass
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        _r = _resolvers.get(id(hass))
        if _r is not None:
            _r.take_resolved_ids()
    except Exception:
        _quiet_error("telemetry:reset_resolvers")
        pass
    try:
        from . import perf_sampler  # noqa: PLC0415
        perf_sampler.reset_window(hass)
    except Exception:
        _quiet_error("telemetry:reset_perf")
        pass


def async_setup_telemetry(hass: HomeAssistant) -> None:
    """Schedule the daily report (idempotent across reloads). Runs only when on.

    Also starts the load sampler (perf_sampler.py): one 60 s timer, itself
    idempotent, that measures only while the report is on."""
    from homeassistant.helpers.event import async_call_later, async_track_time_interval  # noqa: PLC0415

    dom = hass.data.setdefault(DOMAIN, {})
    dom.setdefault(_DATA_STARTED, time.monotonic())
    try:
        hass.async_create_task(async_restore_counters(hass))
    except Exception as err:  # noqa: BLE001
        _quiet_error("telemetry:setup_restore_counters")
        _LOGGER.debug("Telemetry counters not restored: %s", err)
    try:
        from . import perf_sampler  # noqa: PLC0415
        perf_sampler.async_start(hass)
    except Exception as err:
        _quiet_error("telemetry:setup_perf")
        _LOGGER.debug("Load sampler not started: %s", err)
    if dom.get(_DATA_UNSUBS):
        return

    async def _run(_now: Any = None) -> None:
        if enabled(hass):
            await send_now(hass)

    async def _first(_now: Any = None) -> None:
        # Once per install, report on or not: the moved features this house had in use (addon_report.py).
        try:
            await _addon_report.async_note_moved(hass)
        except Exception as err:
            _quiet_error("telemetry:note_moved")
            _LOGGER.debug("Telemetry: moved features not noted: %s", err)
        if _days_since_report(hass) >= _STALE_DAYS:
            await _run()
            return
        unsubs = hass.data.get(DOMAIN, {}).get(_DATA_UNSUBS)
        if unsubs is not None:          # not stopped meanwhile
            unsubs.append(async_call_later(hass, _STEADY_S - _FIRST_DELAY_S, _run))

    dom[_DATA_UNSUBS] = [
        async_call_later(hass, _FIRST_DELAY_S, _first),
        async_track_time_interval(hass, _run, _INTERVAL),
    ]


def async_stop_telemetry(hass: HomeAssistant) -> None:
    for unsub in hass.data.get(DOMAIN, {}).pop(_DATA_UNSUBS, []) or []:
        try:
            unsub()
        except Exception:
            _quiet_error("telemetry:stop_unsub")
            pass
    try:
        from . import perf_sampler  # noqa: PLC0415
        perf_sampler.async_stop(hass)
    except Exception:
        _quiet_error("telemetry:stop_perf")
        pass
