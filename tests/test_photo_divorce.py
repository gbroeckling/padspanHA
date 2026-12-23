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

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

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
    # The experimental 2D flat map, lifted out of overview.js (separating it is
    # what let the house view be certified photo-free). It frames a floor by its
    # plans' placements (stack_transform.mapXform) and draws the rooms traced on
    # them in that frame. It draws no plan's picture: its Map layer went on
    # 2026-12-22 (the owner: a picture is for setting up and lining up only).
    # floorRooms: a floor's rooms traced only on its plans, in metres through
    # their placements, for Calibration and Settings → Scanner Map to draw the
    # floor whole (their traces, never their pictures).
    "plan_viewer.js": "the plan viewer — frames a floor by its plans' placements, and a floor's plan-only traces in metres; no picture",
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
    # Draws no picture and needs none since 2026-12-22, but reads plans' placements: a point's place on its plan
    # (_planFrac), a floor traced only on its plans (_floorRooms), Tune's and Beacon Tune's plan pins and z_level.
    "calibration.js",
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
    "views/manage.js": {"_uploadName": "Manage → Maps: an uploaded plan's file name, to say which upload a row deletes"},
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

# The function a line is in: the nearest declaration above it of a named function (any depth), a function expression
# bound to a name (any depth: `const draw = function (…) {`), the default export (its own name, else "default": an
# anonymous one is a place of its own, never the function above it), a class method (the panel's class, two spaces
# in) or a top-level const arrow. Deterministic, so a name here always means one place.
_DECL = (
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("),
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?function\b"),
    re.compile(r"^export\s+default\s+(?:async\s+)?(?:function\b\s*\*?\s*([A-Za-z_$][\w$]*)?|class\b\s*([A-Za-z_$][\w$]*)?"
               r"|\(|[A-Za-z_$][\w$]*\s*=>)"),
    re.compile(r"^  (?:async\s+)?(?!(?:if|for|while|switch|catch|return)\b)([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{\s*$"),
    re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"),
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
                fn = next((g for g in m.groups() if g), None) or "default"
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
           "class A {\n  async method(x) {\n    return this.image_urls;\n  }\n}\n"
           # A function expression bound to a name, at any depth, and a default export, named or not: each its own
           # place, never the function above it (outer2, which could be an allowed name).
           "function outer2() {\n  const draw = function (m) {\n    return ctx.helpers.mapImageUrl(m);\n  };\n}\n"
           "export default function (ctx) {\n  return `<image/>`;\n}\n"
           "export default async (ctx) => ctx.helpers.mapImageUrl(ctx.m);\n"
           "export default function named(ctx) {\n  return m.image?.filename;\n}\n")
    assert _picture_uses(src) == [(2, "outer", "mapImageUrl"), (4, "inner", "<image"), (8, "arrow", "image.filename"),
                                  (11, "method", "image_urls"), (16, "draw", "mapImageUrl"), (20, "default", "<image"),
                                  (22, "default", "mapImageUrl"), (24, "named", "image.filename")], _picture_uses(src)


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


# ── The picture rule, on what the screens really draw ───────────────────────
# The checks above read the source. This one renders the screens that drew a plan's picture until 2026-12-22, with
# every way to a picture's link (ctx.helpers.mapImageUrl, the maps_image_urls and maps_list answers) handing out a
# sentinel, and searches everything each screen made for it (tests/js/no_plan_pictures.mjs): a screen that reaches a
# picture by a road the patterns above don't know still fails here. Run against 0.38.370 it finds the picture in every
# one of them (the flat map's when its Map button is pressed); its control proves it finds one drawn each way.
_NODE = shutil.which("node")
_SENTINEL = "PADSPAN-PLAN-PICTURE-SENTINEL"


@pytest.fixture(scope="module")
def drawn() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "no_plan_pictures.mjs"), str(_WWW), _SENTINEL],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{r.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_no_screen_draws_a_plan_picture_when_rendered(drawn):
    shown = {k: v for k, v in drawn.items() if k != "control"}
    assert set(shown) == {"calibration:setup", "calibration:pin", "calibration:roam", "calibration:model", "calibration:radios",
                          "calibration:pin:traced", "calibration:roam:outline", "settings:scannermap", "overview:flat"}
    errors = {k: v["error"][:600] for k, v in shown.items() if v["error"]}
    assert not errors, errors
    pictures = {k: v["hits"][:3] for k, v in shown.items() if v["hits"]}
    assert not pictures, f"a plan's picture drawn outside setup and alignment: {pictures}"
    # ...and each screen really drew its floor (a harness that draws nothing finds nothing).
    html = {k: v["html"] for k, v in shown.items()}
    assert "Select which floor you're calibrating." in shown["calibration:setup"]["text"]
    for k in ("calibration:pin", "calibration:roam", "calibration:model", "calibration:pin:traced"):
        assert "<svg" in html[k] and "data-cal-point" in html[k], k
    assert "data-cal-pin" in html["calibration:pin"] and "data-cal-target" in html["calibration:roam"]
    assert html["calibration:radios"].count("data-radio=") >= 2
    assert "data-scanner-map" in html["settings:scannermap"] or "data-scanner-estimate" in html["settings:scannermap"]
    assert "<svg" in html["overview:flat"]
    # A floor whose rooms are traced on its plan only is drawn from those traces; one with a plan with a scale and no
    # room yet from that plan's outline: both take points, as with the plan's picture in 0.38.370.
    assert ">Den</text>" in html["calibration:pin:traced"] and ">Nook</text>" in html["calibration:pin:traced"]
    assert "data-cal-outline" in html["calibration:roam:outline"] and "data-cal-target" in html["calibration:roam:outline"]
    # The Scanner Map draws a floor's rooms still on a plan only the same way (plan_viewer.js floorRooms, Calibration's),
    # and says how many of a floor's points are kept in metres only, which no plan's Clear reaches; Model's points list
    # names such a point's floor, never "?".
    assert ">Den</text>" in html["settings:scannermap"] and ">Nook</text>" in html["settings:scannermap"]
    assert "1 point on this floor is kept in metres only, on no plan" in shown["settings:scannermap"]["text"]
    assert "Main · 2 receivers" in shown["calibration:model"]["text"] and "? · " not in shown["calibration:model"]["text"]
    # Model's per-plan lines (the owner, 2026-12-23: "Keep Model's per-plan lines"): each floor's plans with their
    # points checked against each other, Health's rows in metres, under that floor; a plan with no point here under none.
    model = shown["calibration:model"]["text"]
    main, upper = model.index("Main4 pts"), model.index("Upper1 pts")
    assert main < model.index("Electrical.jpg20.80m1.90m") < model.index("Valance1.jpg1——") < upper
    assert upper < model.index("Upper.jpg12.50m3.10m") and "Gone.jpg" not in model


def test_the_rendered_picture_check_finds_one(drawn):
    c = drawn["control"]
    assert not c["error"] and c["calls"] == 1
    assert [h.split(" ", 2)[:2] for h in c["hits"]] == [["<div>", "_html:"], ["<img>", "src:"], ["<image>", "@href:"],
                                                        ["<div>", "style:"]], c["hits"]

