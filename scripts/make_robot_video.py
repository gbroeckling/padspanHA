#!/usr/bin/env python
"""Build the robot vacuum video: the tutorial cut with subtitles, and the two marketing cuts.

    python scripts/make_robot_video.py --captures DIR

THE ARC is make_marketing_video.py's: the question, one beat per capability, how
to get it. Its look and its parts are that script's too (imported, not copied):
the forest-green ground, the accent, the caption type over a scrim, the mark.

THE PICTURES are real. Seven beats are recordings of the real panel (the Atlas,
the robot's card) over a fake Home Assistant fed from a real house, taken frame
by frame at twice the pixels on a 30 fps clock (Chrome's own screencast drops to
a few frames a second at that size), so a beat can move in on the part that
matters and stay sharp. The furniture beat is a still drawn from
the robot's own map: the floor it reached, the house's rooms over it, and the
furniture shapes Furnish offers to place. The captures hold that house, so they
are not in the repository: DIR holds one folder per recording (f00000.jpg ...
and times.json, each frame's time), furnish_base.png and
furnish_full.png, and stills/ (the guide's pictures, at twice the pixels).

THREE CUTS from one pass over the pictures:
  tools/demo/media/robot-vacuum.mp4        the tutorial (1920x1080): no words
                                           burned in; the words are its
                                           subtitles, robot-vacuum.en.vtt and
                                           robot-vacuum.de.vtt, same timings
  images/padspan-robot-vacuum.mp4          marketing, 1920x1080, captions burned in
  images/padspan-robot-vacuum-square.mp4   marketing, 1080x1080 for social feeds
The guide's pictures go beside the tutorial in tools/demo/media/ (served at
/demo/media/, see tools/demo/build.py): robot-vacuum-poster.jpg and
robot-vacuum-<still>.jpg. H.264 at CRF 28 and no audio track, as the
marketing video has none.

No accuracy number appears anywhere: none may be published.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from make_marketing_video import (  # noqa: E402
    ACC, BOLD, DIM, F_END, F_END_SUB, FADE, FPS, H, INK, REG, ROOT, W, _ease, _ground, _mark, _scrim, font,
)

MEDIA = ROOT / "tools" / "demo" / "media"
OUT_TUTORIAL = MEDIA / "robot-vacuum.mp4"
OUT_WIDE = ROOT / "images" / "padspan-robot-vacuum.mp4"
OUT_SQUARE = ROOT / "images" / "padspan-robot-vacuum-square.mp4"
ICON = ROOT / "custom_components" / "padspan_ha" / "brand" / "icon.png"
SQ = 1080
CRF = "28"

# A beat: (source, pieces, wide moves, square moves, English, German).
#   source   a recording's folder, "furnish" (the two stills, crossfaded), "title" or "end"
#   pieces   (from s, to s, seconds) of the recording, in order: from == to holds that frame
#   moves    (at s, zoom, centre x, centre y): the window on the picture, eased between; zoom 1 is the
#            whole picture (wide) or its full height (square), the centre is a fraction of the picture
#   words    (headline, line under it): the burned caption and the subtitle cue
BEATS = [
    ("title", [(0, 0, 4.0)], [], [],
     ("Your robot vacuum knows your house", "PadSpan puts it to work"),
     ("Dein Saugroboter kennt dein Haus", "PadSpan lässt ihn für dich arbeiten")),
    ("atlas", [(0, 8.4, 8.4)],
     [(0, 1.0, .5, .5), (1.6, 1.0, .5, .5), (3.6, 1.6, .55, .75), (4.6, 1.6, .55, .75), (6.2, 1.6, .70, .75),
      (8.4, 1.62, .70, .75)],
     [(0, 1.0, .5, .5), (1.6, 1.0, .5, .5), (3.6, 1.1, .55, .7), (4.6, 1.1, .55, .7), (6.2, 1.0, .71, .7),
      (8.4, 1.01, .71, .7)],
     ("Your robot on your floor plan", "Where it is and how far the clean has got; the round button in the corner opens its card"),
     ("Dein Roboter auf deinem Grundriss", "Wo er ist und wie weit er ist; der runde Knopf in der Ecke öffnet seine Karte")),
    ("card", [(0, 9.3, 9.3)],
     [(0, 1.0, .5, .5), (1.7, 1.0, .5, .5), (3.2, 1.4, .5, .44), (9.3, 1.42, .5, .44)],
     [(0, 1.0, .74, .6), (1.7, 1.0, .74, .6), (3.2, 1.3, .5, .44), (9.3, 1.32, .5, .44)],
     ("One round button opens the robot's card", "Start, Pause, Dock and your cleaning presets; a preset is asked first"),
     ("Ein runder Knopf öffnet die Karte des Roboters", "Starten, Pausieren, Zur Station und deine Reinigungs-Presets; ein Preset fragt erst nach")),
    ("map", [(0, 7.6, 7.6)],
     [(0, 1.3, .5, .42), (7.6, 1.36, .5, .42)], [(0, 1.12, .5, .42), (7.6, 1.16, .5, .42)],
     ("Its map, drawn clean", "PadSpan draws the robot's map without its clutter: on its own, or under your rooms"),
     ("Seine Karte, sauber gezeichnet", "PadSpan zeichnet die Karte des Roboters ohne Beiwerk: allein oder unter deinen Räumen")),
    ("setup", [(0, 8.7, 8.7)],
     [(0, 1.3, .5, .5), (8.7, 1.36, .5, .5)], [(0, 1.12, .5, .5), (8.7, 1.16, .5, .5)],
     ("Set up on its card, one step at a time", "Map the floor, line it up with yours, name its rooms, back up its map: the next step is marked"),
     ("Einrichten auf seiner Karte, Schritt für Schritt", "Stockwerk kartieren, ausrichten, Räume benennen, Karte sichern: der nächste Schritt ist markiert")),
    ("settings", [(0.1, 8.5, 8.4)],
     [(0, 1.3, .5, .6), (8.4, 1.36, .5, .6)], [(0, 1.12, .5, .58), (8.4, 1.16, .5, .58)],
     ("Every setting of the robot", "Suction, cleaning mode, volume, do not disturb: changed right here"),
     ("Jede Einstellung des Roboters", "Saugstärke, Reinigungsmodus, Lautstärke, Nicht stören: direkt hier")),
    ("beacon", [(0.1, 8.5, 8.4)],
     [(0, 1.3, .5, .6), (8.4, 1.36, .5, .6)], [(0, 1.12, .5, .58), (8.4, 1.16, .5, .58)],
     ("The robot as a moving reference point", "Beacon improvement program: short pauses as it cleans make room tracking better"),
     ("Der Roboter als wandernder Bezugspunkt", "Beacon-Verbesserungsprogramm: kurze Pausen beim Saugen machen die Raumerkennung besser")),
    ("found", [(0.1, 8.7, 8.6)],
     [(0, 1.3, .5, .6), (8.6, 1.36, .5, .6)], [(0, 1.12, .5, .58), (8.6, 1.16, .5, .58)],
     ("What the robot found", "Radios placed wrong, missing rooms, doors and open spaces: you decide"),
     ("Was der Roboter gefunden hat", "Falsch platzierte Empfänger, fehlende Räume, Türen und offene Bereiche: du entscheidest")),
    ("furnish", [(0, 7.5, 7.5)],
     [(0, 1.0, .5, .48), (7.5, 1.12, .5, .48)], [(0, 1.0, .36, .48), (7.5, 1.1, .36, .48)],
     ("Furniture from the robot's map", "Beds, sofas, counters, an island: pick what each one is, and place it"),
     ("Möbel aus der Karte des Roboters", "Betten, Sofas, Arbeitsflächen, eine Kochinsel: auswählen und platzieren")),
    ("end", [(0, 0, 6.0)], [], [],
     ("PadSpan HA for Home Assistant", "Robot vacuum add-on, or included in PadSpan Pro · padspan.traks.ca"),
     ("PadSpan HA für Home Assistant", "Add-on Saugroboter, oder in PadSpan Pro enthalten · padspan.traks.ca")),
]
END_LINES = [  # the end card, in make_marketing_video.render_end's words and order
    (F_END, "traks", INK),
    (F_END_SUB, "PadSpan HA for Home Assistant", DIM),
    (F_END_SUB, "Robot vacuum add-on, or included in PadSpan Pro", DIM),
    (F_END_SUB, "Install through HACS", ACC),
    (F_END_SUB, "padspan.traks.ca", INK),
]
# The guide's pictures: stills/<name>.png -> tools/demo/media/robot-vacuum-<name>.jpg (the Atlas at 1920 wide).
STILLS = ["atlas-button", "robot-card-top", "robot-card-setup", "robot-card-map-robot", "robot-card-map-both",
          "robot-card-settings", "robot-card-beacon", "robot-card-found"]
POSTER_AT = (1, 7.6)
# The robot sits at the foot of the Atlas, so that beat's caption goes at the top; over the card's own text a
# caption gets the scrim twice, so the words on screen don't fight the words of the caption.
CAPTION_TOP = {"atlas"}
DARKER = {"card", "map", "setup", "settings", "beacon", "found"}  # the Atlas beat, the robot cleaning with its percentage


def _dur(beat) -> float:
    return sum(p[2] for p in beat[1])


def _src_time(pieces, t: float) -> float:
    for a, b, n in pieces:
        if t <= n:
            return a + (b - a) * (t / n if n else 0)
        t -= n
    return pieces[-1][1]


def _move(keys, t: float):
    if t <= keys[0][0]:
        return keys[0][1:]
    for (t0, *a), (t1, *b) in zip(keys, keys[1:]):
        if t <= t1:
            e = _ease((t - t0) / (t1 - t0))
            return tuple(x + (y - x) * e for x, y in zip(a, b))
    return keys[-1][1:]


class Recording:
    """A recording's folder: a frame is kept until the next one, so time t shows the last frame at or before it."""

    def __init__(self, folder: pathlib.Path):
        self.folder = folder
        self.times = json.loads((folder / "times.json").read_text())["times"]
        self.t0 = self.times[0]
        self._at, self._img = -1, None

    def frame(self, t: float) -> Image.Image:
        i = 0
        for k, ts in enumerate(self.times):
            if ts - self.t0 <= t:
                i = k
            else:
                break
        if i != self._at:
            self._at, self._img = i, Image.open(self.folder / f"f{i:05d}.jpg").convert("RGB")
        return self._img


def _window(src: Image.Image, z: float, cx: float, cy: float, w: int, h: int) -> Image.Image:
    sw, sh = src.size
    wh = sh / z
    ww = wh * w / h
    left = min(max(cx * sw - ww / 2, 0), sw - ww)
    top = min(max(cy * sh - wh / 2, 0), sh - wh)
    return src.resize((w, h), Image.BICUBIC, box=(left, top, left + ww, top + wh), reducing_gap=2.0)


def _wrap(d: ImageDraw.ImageDraw, text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        nxt = f"{cur} {word}".strip()
        if cur and d.textlength(nxt, font=f) > width:
            lines.append(cur)
            cur = word
        else:
            cur = nxt
    return lines + [cur]


class Look:
    """The type for one frame size: the marketing video's sizes on 1920x1080, smaller on the square."""

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        wide = w > h
        self.margin = 120 if wide else 72
        self.head, self.sub = (font(BOLD, 62), font(REG, 38)) if wide else (font(BOLD, 54), font(REG, 34))
        self.title, self.title_sub = (font(BOLD, 92), font(REG, 44)) if wide else (font(BOLD, 80), font(REG, 40))

    def caption(self, img: Image.Image, head: str, sub: str, p: float, top: bool = False, darker: bool = False) -> None:
        d = ImageDraw.Draw(img)
        width = self.w - 2 * self.margin
        heads, subs = _wrap(d, head, self.head, width), _wrap(d, sub, self.sub, width)
        block = 82 * len(heads) + 50 * len(subs)
        # the scrim reaches well above the caption, however many lines it wrapped to
        band = max(400, block + 300)
        if top:  # make_marketing_video's scrim, upside down
            flipped = img.transpose(Image.FLIP_TOP_BOTTOM)
            self._scrims(flipped, darker, band)
            img.paste(flipped.transpose(Image.FLIP_TOP_BOTTOM))
        else:
            self._scrims(img, darker, band)
        # the caption slides into place as it settles, as in make_marketing_video.render_shot
        settle = int(14 * (1 - _ease(min(1.0, p * 6))))
        y = (96 - settle) if top else (self.h - 82 - block + settle)
        d.line([(self.margin, y - 22), (self.margin + 96, y - 22)], fill=ACC, width=5)
        for line in heads:
            d.text((self.margin, y), line, font=self.head, fill=INK)
            y += 82
        for line in subs:
            d.text((self.margin, y), line, font=self.sub, fill=DIM)
            y += 50
        _mark(d, self.w, self.h)

    def _scrims(self, img: Image.Image, darker: bool, band: int) -> None:
        for _ in range(2 if darker else 1):
            _scrim(img, band)

    def centred(self, d, lines, y: float) -> None:
        for f, text, col, gap in lines:
            for line in _wrap(d, text, f, self.w - 2 * self.margin):
                d.text(((self.w - d.textlength(line, font=f)) / 2, y), line, font=f, fill=col)
                y += f.size * 1.25
            y += gap


def _icon_card(w: int, h: int) -> Image.Image:
    """The tutorial's title and end: no words on screen (they are its subtitles), the product's icon."""
    img = _ground(w, h)
    icon = Image.open(ICON).convert("RGBA")
    icon.thumbnail((260, 260), Image.LANCZOS)
    img.paste(icon, ((w - icon.width) // 2, (h - icon.height) // 2 - 30), icon)
    ImageDraw.Draw(img).line([(w / 2 - 130, h / 2 + 130), (w / 2 + 130, h / 2 + 130)], fill=ACC, width=5)
    return img


def _title(look: Look, beat, p: float) -> Image.Image:
    img = _ground(look.w, look.h)
    d = ImageDraw.Draw(img)
    head, sub = beat[4]
    dy = int(20 * (1 - _ease(min(1.0, p * 3))))
    n = len(_wrap(d, head, look.title, look.w - 2 * look.margin))
    y = look.h / 2 - 40 - n * look.title.size * 1.25 + dy
    look.centred(d, [(look.title, head, INK, 30)], y)
    d.line([(look.w / 2 - 150, look.h / 2 + 6), (look.w / 2 + 150, look.h / 2 + 6)], fill=ACC, width=5)
    look.centred(d, [(look.title_sub, sub, DIM, 0)], look.h / 2 + 44)
    return img


def _end(look: Look) -> Image.Image:
    img = _ground(look.w, look.h)
    d = ImageDraw.Draw(img)
    look.centred(d, [(f, t, c, 40 if t == "traks" else 8) for f, t, c in END_LINES], look.h / 2 - 210)
    d.line([(look.w / 2 - 130, look.h / 2 - 98), (look.w / 2 + 130, look.h / 2 - 98)], fill=ACC, width=5)
    return img


class Cuts:
    """Each output frame of the three cuts, from one look at the pictures."""

    def __init__(self, captures: pathlib.Path):
        self.rec = {b[0]: Recording(captures / b[0]) for b in BEATS if b[0] not in ("title", "end", "furnish")}
        self.furnish = [Image.open(captures / n).convert("RGB") for n in ("furnish_base.png", "furnish_full.png")]
        self.wide, self.square = Look(W, H), Look(SQ, SQ)
        self.icon = {(W, H): _icon_card(W, H)}
        self._fixed: dict = {}

    def beat(self, i: int, t: float) -> tuple[Image.Image, Image.Image, Image.Image]:
        """(tutorial, wide marketing, square marketing) of beat i at t seconds into it."""
        b = BEATS[i]
        src, pieces, wide_keys, sq_keys, words = b[0], b[1], b[2], b[3], b[4]
        p = t / _dur(b)
        if src in ("title", "end"):
            if src not in self._fixed:
                self._fixed[src] = (self.icon[(W, H)], _end(self.wide), _end(self.square))
            if src == "end":
                return self._fixed[src]
            return self.icon[(W, H)], _title(self.wide, b, p), _title(self.square, b, p)
        if src == "furnish":
            k = _ease((t - 1.6) / 1.4)
            pic = Image.blend(*self.furnish, k) if 0 < k < 1 else self.furnish[int(k >= 1)]
        else:
            pic = self.rec[src].frame(_src_time(pieces, t))
        tut = _window(pic, *_move(wide_keys, t), W, H)
        wide = tut.copy()
        how = {"top": src in CAPTION_TOP, "darker": src in DARKER}
        self.wide.caption(wide, *words, p, **how)
        sq = _window(pic, *_move(sq_keys, t), SQ, SQ)
        self.square.caption(sq, *words, p, **how)
        return tut, wide, sq


def _clamp(i: int, t: float) -> float:
    return min(max(t, 0.0), _dur(BEATS[i]))


def frames(cuts: Cuts):
    """Every frame, with make_marketing_video's half-and-half cross-fade over FADE frames at each boundary."""
    starts, acc = [], 0
    for b in BEATS:
        starts.append(acc)
        acc += int(round(_dur(b) * FPS))
    total = acc
    for f in range(total):
        i = max(k for k, s in enumerate(starts) if s <= f)
        end = starts[i + 1] if i + 1 < len(starts) else total
        t = (f - starts[i]) / FPS
        here = cuts.beat(i, _clamp(i, t))
        other, a = None, 0.0
        if i > 0 and f - starts[i] < FADE // 2:
            other, a = cuts.beat(i - 1, _clamp(i - 1, _dur(BEATS[i - 1]) + t)), 0.5 - (f - starts[i]) / FADE
        elif i + 1 < len(BEATS) and end - f <= FADE // 2:
            other, a = cuts.beat(i + 1, _clamp(i + 1, (f - end) / FPS)), 0.5 - (end - f) / FADE
        if other is not None and a > 0:
            here = tuple(Image.blend(x, y, a) for x, y in zip(here, other))
        yield f, here


def _ffmpeg(path: pathlib.Path, w: int, h: int) -> subprocess.Popen:
    ff = shutil.which("ffmpeg")
    if not ff:
        sys.exit("ffmpeg not found on PATH")
    path.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([
        ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS),
        "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", CRF, "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-an", str(path)], stdin=subprocess.PIPE)


def _stamp(s: float) -> str:
    ms = int(round(s * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def vtt(lang: int) -> str:
    """The subtitles: one cue per beat, its two lines, a little inside the beat so cues never touch."""
    out, at = ["WEBVTT", ""], 0.0
    for n, b in enumerate(BEATS, 1):
        d = _dur(b)
        head, sub = b[4 + lang]
        out += [str(n), f"{_stamp(at + (0.15 if n > 1 else 0.0))} --> {_stamp(at + d - 0.15)}", head, sub, ""]
        at += d
    return "\n".join(out)


def stills(captures: pathlib.Path) -> None:
    for name in STILLS:
        im = Image.open(captures / "stills" / f"{name}.png").convert("RGB")
        if name == "atlas-button":
            im = im.resize((W, H), Image.LANCZOS)
        im.save(MEDIA / f"robot-vacuum-{name}.jpg", quality=86, optimize=True, progressive=True)
    Image.open(captures / "furnish_full.png").convert("RGB").resize((W, H), Image.LANCZOS).save(
        MEDIA / "robot-vacuum-furnish-robot-map.jpg", quality=86, optimize=True, progressive=True)


def build(captures: pathlib.Path) -> None:
    MEDIA.mkdir(parents=True, exist_ok=True)
    stills(captures)
    (MEDIA / "robot-vacuum.en.vtt").write_text(vtt(0), encoding="utf-8", newline="\n")
    (MEDIA / "robot-vacuum.de.vtt").write_text(vtt(1), encoding="utf-8", newline="\n")
    cuts = Cuts(captures)
    poster_f = int(round((sum(_dur(b) for b in BEATS[:POSTER_AT[0]]) + POSTER_AT[1]) * FPS))
    procs = [_ffmpeg(OUT_TUTORIAL, W, H), _ffmpeg(OUT_WIDE, W, H), _ffmpeg(OUT_SQUARE, SQ, SQ)]
    n = 0
    for n, imgs in frames(cuts):
        if n == poster_f:
            imgs[0].save(MEDIA / "robot-vacuum-poster.jpg", quality=86, optimize=True, progressive=True)
        for proc, im in zip(procs, imgs):
            proc.stdin.write(im.tobytes())
        if n % 300 == 0:
            print(f"  {n / FPS:5.1f} s")
    for proc in procs:
        proc.stdin.close()
        if proc.wait():
            sys.exit("ffmpeg failed")
    print(f"{n + 1} frames ({(n + 1) / FPS:.1f} s at {FPS} fps)")
    for p in (OUT_TUTORIAL, OUT_WIDE, OUT_SQUARE):
        print(f"{p.relative_to(ROOT)}  {p.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--captures", type=pathlib.Path, default=ROOT / "build" / "robot" / "captures",
                    help="the recordings and stills (kept out of the repository: they show a real house)")
    build(ap.parse_args().captures)
