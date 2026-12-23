"""The photo rule, enforced across the WHOLE frontend — not one feature at a time.

The owner's rule, stated the way he states it: an uploaded plan has two jobs. You
trace on it once to get shapes into the fabric, and you look at it when you ask
to look at it. It holds NOTHING. Delete every photo in the install and the
software still knows the house.

This rule has been "finished" three times and kept coming back, for one reason:
every pass fixed the instances someone could see, and the enforcement was
written as an ALLOWLIST of files to check. A list of files to check cannot
catch the file nobody thought about — which is exactly how Overview kept
deriving the building's storeys from a photo's alignment for months after the
photo divorce was declared done.

So this is inverted. EVERY view is checked. A file is exempt only if it is
named in _PHOTO_TOOLING below, and each exemption carries the reason it is
allowed. A new view is covered the moment it exists, by default, forever.

_QUARANTINE lists the files known to break the rule while the sweep lands. It
only ever shrinks. When it is empty, delete it, and this file becomes a flat
statement that the frontend does not use photographs for anything.
"""

from __future__ import annotations

import re
from pathlib import Path

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"

# What the rule actually forbids: deriving the BUILDING from a photograph.
#
# Patterns, not substrings, and each one is narrow on purpose. A guard that
# cries wolf is a guard people learn to skip: a plain substring test flagged
# `has_room_bounds` (a diagnostics column about a stored plan), the sentence
# "maps at z_level 0" inside help text, and mapImageUrl() doing the one thing
# photographs ARE for.
#
# Displaying an image on request is deliberately NOT on this list. Images stay
# keyed to the fabric so they can be looked at; that is the sanctioned use.
# NOTE what is absent: simply READING the map list. Reporting that six plans
# are uploaded, dumping them into a diagnostics blob, or finding one by id to
# show its image are all fine — those are the two sanctioned jobs. The sin is
# deriving the building's GEOMETRY from a photo, or refusing to draw without
# one, and the second of those has its own test below.
_FORBIDDEN = {
    "makeStackXform":  r"\bmakeStackXform\b",
    "imageAr":         r"\bimageAr\b",
    "metreAnchor":     r"\bmetreAnchor\b",
    "room_bounds":     r"\broom_bounds\b",
    "map_transforms":  r"\bmap_transforms\b",
    "stack_transform": r"\bstack_transform\b",
    # z_level as a PROPERTY being read, not the words in a help sentence.
    "z_level":         r"""(?:\.|\[["']|["'])z_level\b|\bz_level\s*[:=]""",
}

# Files allowed to touch photographs, and why. Anything not listed here is
# expected to be photo-free. Adding to this list is a deliberate act to be
# argued for in review, not a place to park a failure.
_PHOTO_TOOLING = {
    # Tracing a plan into the fabric IS the legitimate use. This is the editor:
    # upload, trace, align, measure. Photographs are its subject matter.
    "maps.js": "the plan editor — tracing a photo into the fabric",
    # The alignment maths itself. Only the editor should import it.
    "stack_transform.js": "the photo alignment module",
    # The experimental 2D flat map, lifted out of overview.js. Its subject IS
    # the photograph: it draws the uploaded plans and lays rooms over them in
    # image coordinates. That is the sanctioned use — look at the picture when
    # you ask to look at the picture — and separating it is what finally let
    # the house view be certified photo-free.
    "plan_viewer.js": "the plan viewer — shows the uploaded image on request",
    # Repairs room_bounds entries orphaned on old plans. That IS photo upkeep.
    "manage.js": "repairs orphaned room_bounds on stored plans",
    # The app shell. Its remaining mentions are the model's own state shape,
    # loading the model payload the plan editor needs, and the onboarding step
    # "have you measured a plan yet?" — which is a question about setup
    # progress, not about the building. Judged valid and left alone.
    "panel.js": "app shell — state shape, model load, onboarding setup steps",
    # The exact same "have you done this setup step yet" question panel.js
    # was already exempted for above — now shared with the Setup Wizard
    # (maps.js) so the two never quietly disagree (see
    # test_setup_status_parity.py). It answers a question about setup
    # progress, never the building's geometry.
    "setup_status.js": "onboarding/wizard setup-progress checks",
    # Let Claude draw your rooms: its check screen draws Claude's room
    # outlines over the plan picture, through the read plan's own metres
    # (stack_transform.metresToMapFrac), so the person can see whether they
    # fit. Looking at the picture is the point, as in plan_viewer.js.
    "ai_wizard.js": "the rooms helper — Claude's outlines over the plan picture to check",
}

# Files that still break the rule. SHRINKS ONLY. Never add to this.
_QUARANTINE = {
    "calibration.js",  # refuses to render twice without a photo
    "traceback.js",    # refuses to render; derives storeys
    "radio_map.js",    # heatmaps still in photo-fraction space
}


def _code_only(src: str) -> str:
    """Source with comment lines stripped, so prose about the rule is allowed."""
    return chr(10).join(l for l in src.splitlines() if not l.strip().startswith("//"))


def _offences(path: Path) -> list[str]:
    code = _code_only(path.read_text(encoding="utf-8"))
    return [name for name, pat in _FORBIDDEN.items() if re.search(pat, code)]


def _all_view_files() -> dict:
    out = {p.name: p for p in sorted(_VIEWS.glob("*.js"))}
    for extra in ("panel.js", "lights_panel.js"):
        p = _WWW / extra
        if p.exists():
            out[extra] = p
    return out


def test_the_guard_can_actually_fail():
    """A guard that matches nothing passes forever.

    Every pattern is proved against a line that must trip it. This exists
    because sharpening these patterns once broke every one of them at the same
    time, and the suite went green — which looked exactly like success.
    """
    samples = {
        "makeStackXform":  "const t = makeStackXform(stk, ar);",
        "imageAr":         "const a = imageAr(m);",
        "metreAnchor":     "const a = metreAnchor(m);",
        "room_bounds":     "for (const r of m.room_bounds) {}",
        "map_transforms":  "const t = map_transforms[m.id];",
        "stack_transform": 'import { x } from "./stack_transform.js";',
        "z_level":         "const z = m.stack.z_level || 0;",
    }
    assert set(samples) == set(_FORBIDDEN), "a pattern has no proof sample"
    for name, line in samples.items():
        assert re.search(_FORBIDDEN[name], line), f"pattern {name} matches nothing"
    # ...and must NOT fire on the things that are allowed.
    innocent = [
        'el("div", {}, String(m.has_room_bounds))',      # a diagnostics column
        "const imgUrl = ctx.helpers.mapImageUrl(mapData);",  # the viewer
        "text: 'Only maps at z_level 0 (ground level) are eligible'",  # help text
        "const maps = (ctx.state.maps && ctx.state.maps.list) || [];",  # reporting
        "pass: maps.length > 0, detail: `${maps.length} maps`",          # a QA row
    ]
    for line in innocent:
        hits = [n for n, p in _FORBIDDEN.items() if re.search(p, line)]
        assert not hits, f"{hits} fires on innocent code: {line}"


def test_no_view_outside_the_plan_editor_reads_a_photograph():
    """The rule itself. Every file, every release, no list to keep updated."""
    files = _all_view_files()
    assert len(files) >= 20, (
        "the view sweep found only {} files — the glob is wrong, and a guard "
        "that scans nothing passes forever: {}".format(len(files), sorted(files))
    )
    broken = {}
    for name, path in files.items():
        if name in _PHOTO_TOOLING or name in _QUARANTINE:
            continue
        bad = _offences(path)
        if bad:
            broken[name] = bad
    assert not broken, (
        "these files read a photograph and are not the plan editor: {}\n"
        "The fabric is the truth. Build the frame with fabricFrame() from "
        "iso_lights.js — it is exported, it is what the lights map draws "
        "with, and it needs no photo to exist.".format(broken)
    )


def test_the_quarantine_only_shrinks():
    """A file that has been swept must never quietly re-enter quarantine.

    This is the test that makes the job finishable. Every previous pass ended
    with someone believing it was done; this one ends when the set is empty,
    and cannot be declared done before then.
    """
    files = _all_view_files()
    stale = sorted(n for n in _QUARANTINE if n not in files)
    assert not stale, f"quarantine names files that no longer exist: {stale}"
    clean = sorted(n for n in _QUARANTINE if not _offences(files[n]))
    assert not clean, (
        "these files no longer break the rule — remove them from _QUARANTINE "
        "so they stay fixed: {}".format(clean)
    )


def test_a_house_with_no_photographs_is_still_a_house():
    """The rule as an executable sentence.

    No view outside the plan editor may refuse to render because the map list
    is empty. This single assertion is the one that would have caught all of
    it: Overview, calibration and traceback each bail to a placeholder when
    nobody has uploaded a picture, however complete the fabric is.
    """
    files = _all_view_files()
    bail = re.compile(r"if\s*\(\s*!?\s*(?:maps_list|maps\.list)[^)]{0,40}\.length")
    refuses = {}
    for name, path in files.items():
        if name in _PHOTO_TOOLING or name in _QUARANTINE:
            continue
        hits = bail.findall(_code_only(path.read_text(encoding="utf-8")))
        if hits:
            refuses[name] = len(hits)
    assert not refuses, (
        "these views refuse to draw when no photo has been uploaded: {}\n"
        "A house with rooms, floors and scanners in the fabric is a house.".format(refuses)
    )


# ── The picture rule (the owner, 2026-12-22) ─────────────────────────────────
# A plan's picture (an uploaded floor plan: a scanned blueprint, a photo, a PDF page) is for setting up and lining up
# ONLY: uploading and managing it, tracing rooms, setting its scale, lining it up (Line up floors, Point Align), the
# LiDAR scan's correction and line-up, and an AI reading a plan. Every other screen draws the house from its traced
# rooms in metres, and nothing may depend on a floor having a picture: a picture covers only part of a floor.
#
# The checks above are about deriving the building from a plan; they let a screen SHOW a picture, and the Radio
# verifier (0.38.365) did, copying Calibration's own picture screens, which no list had named. So this is per
# FUNCTION: every reference to a plan's picture, in every frontend file, must sit in a function named below with
# its reason. A new screen (a new function) that reaches for a picture fails here, in whichever file it is written.
# Adding a line here is a deliberate act to argue for in review, for setup or alignment only.
_PICTURE = {
    "mapImageUrl":    r"\bmapImageUrl\b",                      # the one helper that hands out a plan picture's link
    "image.filename": r"\bimage\??\.filename\b",               # a plan record's picture
    "<image":         r"<image\b",                             # an SVG picture
    "svg image":      r"createElementNS\([^)]*[\"']image[\"']",  # the same, built as an element
    "image_urls":     r"\b(?:maps_)?image_urls\b",             # the plan pictures' signed links, fetched
}

_PICTURE_SETUP = {
    "panel.js": {
        "mapImageUrl": "the helper itself: a plan picture's signed, versioned link (test_map_image_url.py)",
        "_ctx": "hands the helper to the views as ctx.helpers.mapImageUrl",
        "_getMapsList": "keeps the links that come with the plan list",
        "_renewMapImageUrls": "renews the signed links before they run out",
        "_sampleKind": "Sample mode's list of read-only commands names maps_image_urls",
    },
    "sample_house.js": {
        "createSampleHouse": "the Sample house answers maps_image_urls for its plans, for Mapping in Sample mode",
    },
    "views/maps.js": {
        "_edit": "Mapping → Edit: tracing rooms and placing receivers on a plan",
        "_libraryThumb": "Mapping → Library: each uploaded plan's thumbnail, to manage the uploads",
        "_export": "Mapping → Export: the plan picture downloaded and backed up as uploaded, and restored",
        "_combinedMapPng": "Mapping → Export: a plan picture with its traced rooms, downloaded",
        "_stack": "Mapping → Line up floors: lining plans up, Point Align and Bake",
        "_roomsTab": "Mapping → Rooms: a plan ghosted at its placement, to judge and fix its alignment",
    },
    "views/manage.js": {"render": "Manage → Maps: each uploaded plan's file name, to delete an upload"},
    "views/plan_measure.js": {"planFrame": "setting a plan's scale: the plan under the measuring layer"},
    "views/ai_wizard.js": {"textInset": "Let Claude draw your rooms: the printed length it read, cut from the plan, to check"},
    "views/live_aboard_plans.js": {"loadUrls": "Add data via plans: what the AI read on a plan, vetted over that plan"},
    "views/scan_correct.js": {"drawing": "a LiDAR scan correcting its plan: the scan over the plan"},
    "views/scan_lineup.js": {"overlayStage": "a LiDAR scan lined up with its plan by hand"},
    "views/scan_history.js": {"drawing": "a LiDAR scan's history: what its scans know together, over the scan, to take or keep"},
    "views/scan_lofts.js": {"drawing": "a LiDAR scan's lofts, over the scan, to keep or set aside"},
    # Pictures that are not a plan's.
    "views/radio_map.js": {"isoStoreyHeatmapSVG": "its own heat map, computed and placed as one picture: no plan"},
    "views/wifi.js": {"floorSVG": "its own Wi-Fi coverage, computed and placed as one picture over the rooms: no plan"},
    "views/robovac_link.js": {"svg": "the robovac's own map picture, lined up with the floor's rooms"},
    "views/robovac_own.js": {"drawing": "the robovac's own map picture on its card (the owner asked to see it)"},
}

# The function a line is in: the nearest declaration above it of a named function (any depth), a class method (the
# panel's class, two spaces in) or a top-level const arrow. Deterministic, so a name here always means one place.
_DECL = (
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("),
    re.compile(r"^  (?:async\s+)?(?!(?:if|for|while|switch|catch|return)\b)([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{\s*$"),
    re.compile(r"^(?:export\s+)?(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"),
)


def _picture_uses(src: str) -> list[tuple[int, str, str]]:
    """(line, function, pattern) for every plan-picture reference outside a comment line."""
    out, fn = [], "(top level)"
    for n, line in enumerate(src.splitlines(), 1):
        s = line.strip()
        if s.startswith(("//", "/*", "*")):
            continue
        for rx in _DECL:
            m = rx.match(line)
            if m:
                fn = m.group(1)
                break
        out += [(n, fn, name) for name, pat in _PICTURE.items() if re.search(pat, line)]
    return out


def _frontend_files() -> dict:
    return {p.relative_to(_WWW).as_posix(): p for p in sorted(_WWW.rglob("*.js"))
            if "vendor" not in p.parts and "lib" not in p.parts}


def test_the_picture_guard_can_actually_fail():
    """Every pattern trips on a line it must, the function finder names the right place, and allowed code is left."""
    samples = {
        "mapImageUrl":    "const u = ctx.helpers.mapImageUrl(mapData);",
        "image.filename": "if (!mapData?.image?.filename) return;",
        "<image":         '`<image href="${u}" x="0" y="0" width="100" height="${vbH}"/>`',
        "svg image":      'const im = document.createElementNS(NS, "image");',
        "image_urls":     'call("maps_image_urls").then((r) => { urls = r.image_urls; });',
    }
    assert set(samples) == set(_PICTURE), "a pattern has no proof sample"
    for name, line in samples.items():
        assert re.search(_PICTURE[name], line), f"pattern {name} matches nothing"
    for line in ("const imageUrls = {};", "el('img', { src: '/padspan_ha_static/padspan-ha/assets/mark.svg' })",
                 "const has_image = !!m.image_count;", "const im = new Image(); im.src = blobUrl;"):
        assert not [n for n, p in _PICTURE.items() if re.search(p, line)], line
    src = ("function outer(ctx) {\n  const u = ctx.helpers.mapImageUrl(m);\n  function inner() {\n"
           "    return `<image href=\"x\"/>`;\n  }\n}\n// a comment with mapImageUrl\nexport const arrow = (m) => m.image.filename;\n"
           "class A {\n  async method(x) {\n    return this.image_urls;\n  }\n}\n")
    assert _picture_uses(src) == [(2, "outer", "mapImageUrl"), (4, "inner", "<image"), (8, "arrow", "image.filename"),
                                  (11, "method", "image_urls")], _picture_uses(src)


def test_no_screen_shows_a_plan_picture_outside_setup():
    """The owner's rule as a check: a plan's picture only where something is set up or lined up, named function by
    function. The Radio verifier, Calibration's Pin & Listen, Roam and Model, Settings → Scanner Map and Overview's
    flat map drew one; each draws the floor's traced rooms now, and is named nowhere below."""
    files = _frontend_files()
    assert len(files) >= 150, f"the sweep found only {len(files)} files: the glob is wrong"
    stray = []
    for rel, path in files.items():
        allowed = _PICTURE_SETUP.get(rel, {})
        stray += [f"{rel}:{n} {fn}() {name}" for n, fn, name in _picture_uses(path.read_text(encoding="utf-8"))
                  if fn not in allowed]
    assert not stray, (
        "a plan's picture outside setup and alignment (tests/test_photo_divorce.py _PICTURE_SETUP):\n  "
        + "\n  ".join(stray)
        + "\nDraw the floor from its traced rooms in metres (robovac_link.js houseSvg, as the Radio verifier and "
          "Calibration do) instead. Only setting up or lining up a plan may use its picture.")
    for name in ("views/radio_verifier.js", "views/calibration.js", "views/settings.js", "views/plan_viewer.js"):
        assert name not in _PICTURE_SETUP and not _picture_uses(files[name].read_text(encoding="utf-8")), name


def test_the_picture_allow_list_names_only_what_uses_a_picture():
    """It only shrinks: a function that no longer uses a plan's picture leaves the list, so it can't quietly start
    again; and every entry says why it is setup or alignment."""
    files = _frontend_files()
    gone = []
    for rel, fns in _PICTURE_SETUP.items():
        assert rel in files, f"{rel} is no frontend file"
        used = {fn for _, fn, _ in _picture_uses(files[rel].read_text(encoding="utf-8"))}
        gone += [f"{rel} {fn}()" for fn in fns if fn not in used]
        assert all(isinstance(why, str) and len(why) > 15 for why in fns.values()), rel
    assert not gone, f"these no longer use a plan's picture: take them off _PICTURE_SETUP: {gone}"
