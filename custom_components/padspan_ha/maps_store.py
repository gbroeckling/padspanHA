# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
PadSpan HA — Maps Store
========================
Persists floor-plan map metadata (name, floor, room bounds, receivers, beacons,
alignment stack) and the associated PNG image files on disk.

Data layout:
  - Metadata: .storage/padspan_ha.maps  →  {"maps": [MapDict, ...]}
  - Images:   padspan_ha/maps/{map_id}.png under the config dir, served only
              to a logged-in user (map_image_view.py)

Each map dict holds:
  - id, name, created, updated
  - image: {filename, width, height, sha256, ...}
  - receivers: [{id, label, x, y, room, source}, ...]    (scanner pin positions)
  - beacons:   [{id, label, key, x, y, kind}, ...]       (beacon pin positions)
  - lights:    LEGACY, read once by the lights_to_metres migration and never
               written again — a light is placed in metres in the fabric
               (light_positions_m).
  - room_bounds: {roomName: {type:"poly", points:[[x,y],...]} | {type:"circle",...}}
  - calibration: {mode, px_per_meter, reference_points}
  - stack: {z_level, ceiling_height_m, ref_map_id, tie_ins}  (everything about
    a map that is NOT its placement — the placement is `model.map_transforms`)
  - floor_id, notes

Coordinate convention: all positions are normalised 0-1 fractions of the image
dimensions (x = left-to-right, y = top-to-bottom).
"""

import asyncio
import base64
import filecmp
import hashlib
import logging
import math
import os
import shutil
import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import MAPS_STORE_KEY, MAPS_DIR, DEFAULT_FLOOR_ID, MAX_HEIGHT_M
from .safe_store import async_load_readable, wrap_store
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

MAX_MAP_BYTES = 20 * 1024 * 1024  # 20 MB decoded limit — prevents OOM on large uploads
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def maps_dir_for(hass: HomeAssistant) -> Path:
    """Where map images live: <config>/padspan_ha/maps.

    Not under www/: everything there is served at /local/ WITHOUT a login, so
    a floor plan kept there could be fetched by anyone who has the URL.
    """
    return Path(hass.config.path(MAPS_DIR))


def legacy_maps_dir_for(hass: HomeAssistant) -> Path:
    """Where map images lived up to 0.38.142: <config>/www/padspan_ha/maps."""
    return Path(hass.config.path("www")) / MAPS_DIR


def _move_one(src: Path, dest: Path) -> None:
    """Move one file so that dest is either absent or complete, never partial.

    A rename is atomic on the same disk (the usual case: both folders are under
    /config). Across disks it is a copy to a temporary name, renamed into place
    only once complete, and the source is deleted last.
    """
    try:
        os.rename(src, dest)
        return
    except OSError:
        pass
    tmp = dest.with_name(dest.name + ".part")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    src.unlink()


def _move_legacy_images(old_dir: Path, new_dir: Path) -> tuple[int, int]:
    """Move map images out of the public www/ folder. Blocking: run in a thread.

    Never overwrites. A name already in new_dir: if the two files are the
    same bytes (a move cut short after the copy), the public copy is deleted;
    if they differ, both are kept and the caller logs it. A move that fails
    leaves the image in the old folder, where the next start finds it again.
    The old folder is removed only once it is empty. Returns (moved, left).
    """
    if not old_dir.is_dir():
        return 0, 0
    new_dir.mkdir(parents=True, exist_ok=True)
    moved = left = 0
    for f in list(old_dir.iterdir()):
        if not f.is_file() or f.suffix.lower() not in _IMAGE_SUFFIXES:
            continue
        dest = new_dir / f.name
        if dest.exists():
            try:
                if filecmp.cmp(f, dest, shallow=False):
                    f.unlink()
                    moved += 1
                    continue
            except OSError:
                pass
            left += 1
            continue
        try:
            _move_one(f, dest)
            moved += 1
        except OSError:
            left += 1
    # Tidy the empty folders away; rmdir refuses a folder that isn't empty,
    # so anything still there (a kept duplicate, a stray file) stays put.
    for d in (old_dir, old_dir.parent):
        try:
            d.rmdir()
        except OSError:
            break
    return moved, left

def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

def _sha256(data: bytes) -> str:
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


@dataclass
class MapsStore:
    """Manages floor-plan map metadata and image files.

    Images live on disk at <config>/padspan_ha/maps/{map_id}.png and reach
    the panel only through map_image_view.py, which needs a login.
    Metadata lives in HA Storage (.storage/padspan_ha.maps).
    """

    hass: HomeAssistant
    store: Store
    maps_dir: Path
    # This default_factory is dead code: @dataclass only generates __init__
    # when the class doesn't define its own, and this class does (below) —
    # so the factory never runs and `data` is always set by the explicit
    # __init__ instead. Left as the field's declared default only so the
    # dataclass machinery (repr, field introspection) still sees a type and
    # a sane fallback; not something a future edit here should rely on.
    data: dict[str, Any] = field(default_factory=lambda: {"maps": []})

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._raw_store = Store(hass, 1, MAPS_STORE_KEY)
        self.store = wrap_store(self._raw_store, hass, "maps", house=True)
        self.maps_dir = maps_dir_for(hass)
        self.data = {"maps": []}
        # What this start's move out of www/ did — for the opt-in report
        # (env.maps_www), read after startup because settings may not be
        # loaded yet when this runs.
        self.legacy_moved = 0
        self.legacy_left = 0

    async def async_setup(self) -> None:
        """Load stored map data and ensure the image directory exists.

        Also normalises legacy map dicts to include all expected fields
        (receivers, beacons, calibration, room_bounds, stack, etc.) so
        downstream code never needs defensive .get() chains.
        """
        await asyncio.to_thread(self.maps_dir.mkdir, parents=True, exist_ok=True)
        # A folder that can't be listed (permissions) must not cost every map:
        # an error here used to abort setup before the store was loaded.
        try:
            moved, left = await asyncio.to_thread(
                _move_legacy_images, legacy_maps_dir_for(self.hass), self.maps_dir)
        except OSError as exc:
            _LOGGER.warning("Could not move map images out of %s: %s",
                            legacy_maps_dir_for(self.hass), exc)
            moved, left = 0, 1
        self.legacy_moved, self.legacy_left = moved, left
        if moved:
            _LOGGER.info("Moved %d map image(s) out of www/ to %s", moved, self.maps_dir)
        if left:
            _LOGGER.warning(
                "%d floor plan image(s) are still in %s, which Home Assistant serves "
                "without a login: a different file of the same name is already in %s, "
                "or the move failed. Nothing was overwritten. Compare the two and "
                "delete the copy in www/ once you have the one you want.",
                left, legacy_maps_dir_for(self.hass), self.maps_dir)
        loaded = await async_load_readable(self.store, lambda d: isinstance(d, dict) and "maps" in d)
        if isinstance(loaded, dict) and "maps" in loaded:
            self.data = loaded
        else:
            self.data = {"maps": []}

        # Normalise existing maps — fill in fields added in later versions
        _migrated_open_barriers = False
        for m in self.data.get("maps", []):
            m.setdefault("receivers", [])
            m.setdefault("beacons", [])
            m.setdefault("calibration", {"mode": "none", "px_per_meter": None, "reference_points": []})
            m.setdefault("notes", "")
            m.setdefault("floor_id", DEFAULT_FLOOR_ID)
            m.setdefault("room_bounds", {})
            # Normalize receivers to include optional fields
            recs = m.get("receivers") or []
            if isinstance(recs, list):
                for r in recs:
                    if isinstance(r, dict):
                        r.setdefault("room", "")
                        r.setdefault("source", "")
            m.setdefault("stack", {"z_level": 0, "ceiling_height_m": 2.4})
            m.setdefault("created", _now_iso())
            m.setdefault("updated", m.get("created", _now_iso()))
            # One-time migration (P0-11.3): a frontend falsy-zero bug
            # (`_matAtten[mat] || 6`) saved "open" (no wall) barriers with
            # attenuation_dbm 6 instead of 0. Material is stored, so reset.
            for bar in m.get("rf_barriers") or []:
                if (
                    isinstance(bar, dict)
                    and bar.get("material") == "open"
                    and bar.get("attenuation_dbm") not in (0, 0.0)
                ):
                    bar["attenuation_dbm"] = 0.0
                    _migrated_open_barriers = True

        # Only re-save if normalization added missing fields
        import json
        if (json.dumps(self.data, sort_keys=True) != json.dumps(loaded, sort_keys=True) if loaded else True) or _migrated_open_barriers:
            await self.store.async_save(self.data)

    def list_maps(self) -> list[dict[str, Any]]:
        return list(self.data.get("maps", []))

    def get_map(self, map_id: str) -> dict[str, Any] | None:
        for m in self.data.get("maps", []):
            if m.get("id") == map_id:
                return m
        return None

    def image_file(self, filename: str, *, must_exist: bool) -> Path | None:
        """The image's path inside maps_dir, or None if it escapes (or, with
        must_exist, isn't there). Touches the disk: call it in a thread.
        """
        fp = (self.maps_dir / str(filename)).resolve()
        if not fp.is_relative_to(self.maps_dir.resolve()):
            return None
        if must_exist and not fp.exists():
            return None
        return fp

    async def async_add_map(self, name: str, filename: str, mime: str, width: int, height: int, png_base64: str, floor_id: str | None = None, *, allow_no_image: bool = False, scale_nudge: bool = False, kind: str | None = None, starter: dict[str, Any] | None = None) -> dict[str, Any]:
        """Create a new map from an uploaded PNG image.

        Writes the image file to disk, creates the metadata dict with default
        stack/calibration/bounds, and persists to storage.

        `allow_no_image` is for a backup restore only: a backup may hold a map
        whose picture could not be exported, and refusing it would lose its
        stack, calibration, rooms and pins with it. With the flag and an empty
        payload the map is created with no picture file (`image.missing`), at
        the backup's own dimensions; Replace Image puts the picture back.

        `scale_nudge`: Mapping → Upload's "Set this plan's scale now" waits on
        this plan (`scale_nudge: True` on its record) until its Later or its
        Save ends it (async_end_scale_nudge).

        `kind`: only what the person made plain (PLAN_KINDS). A picture is taken
        for a proper, to-scale plan unless they said otherwise: "sketch" (their
        own drawing, not to scale) or "blank" (no picture at all: a blank floor
        of the size they typed, blank_plan_png).

        `starter`: a blank floor the starter house made (starter_house.py), a rough start: {made, rooms: {room:
        corners in metres, as made}}. The panel reads it to say so and to tell its boxes from rooms drawn since.
        """
        raw = _decoded_png(png_base64, allow_empty=allow_no_image)
        no_image = allow_no_image and not raw
        map_id = os.urandom(8).hex()
        file_name = f"{map_id}.png"
        if not no_image:
            file_path = self.maps_dir / file_name
            await asyncio.to_thread(file_path.write_bytes, raw)

        info = {
            "id": map_id,
            "name": (name or "Untitled Map")[:120],
            "created": _now_iso(),
            "updated": _now_iso(),
            "image": {
                "filename": file_name,
                "original_filename": (filename or "map")[:180],
                "mime": "image/png",
                "original_mime": (mime or "image/*")[:80],
                "width": int(width or 0),
                "height": int(height or 0),
                "size_bytes": len(raw),
                "sha256": _sha256(raw) if raw else "",
            },
            "calibration": {"mode": "none", "px_per_meter": None, "reference_points": []},
            "receivers": [],
            "beacons": [],
            "room_bounds": {},
            "floor_id": str(floor_id or DEFAULT_FLOOR_ID)[:40],
            "notes": "",
            # No placement. A new picture is not anywhere until somebody
            # measures it or places it, and saying so is what lets
            # `map_geometry_faults` report it as `unplaced` instead of drawing
            # it at a fabricated size in the corner of the house.
            "stack": {"z_level": 0, "ceiling_height_m": 2.4},
        }
        if no_image:
            info["image"]["missing"] = True
        if scale_nudge:
            info["scale_nudge"] = True
        if kind in PLAN_KINDS:
            info["kind"] = kind
        if isinstance(starter, dict):
            info["starter"] = starter

        self.data.setdefault("maps", [])
        self.data["maps"].append(info)
        await self.store.async_save(self.data)
        return info

    async def async_set_kind(self, map_id: str, kind: str | None) -> bool:
        """A plan said to be a sketch (not to scale), or no longer. False when nothing changed."""
        m = self.get_map(map_id)
        if not m or m.get("kind") in ("blank", "scan") or (kind is not None and kind not in PLAN_KINDS) or m.get("kind") == kind:
            return False
        if kind is None:
            m.pop("kind", None)
        else:
            m["kind"] = kind
        m["updated"] = _now_iso()
        await self.store.async_save(self.data)
        return True

    async def async_end_scale_nudge(self, map_id: str) -> bool:
        """The upload's "Set this plan's scale now" ended for this plan, for good
        (its Later, or its Save). False when it wasn't waiting."""
        m = self.get_map(map_id)
        if not m or not m.pop("scale_nudge", None):
            return False
        await self.store.async_save(self.data)
        return True

    async def async_update_map(self, map_id: str, *, receivers: list[dict[str, Any]] | None = None, beacons: list[dict[str, Any]] | None = None, calibration: dict[str, Any] | None = None, notes: str | None = None, floor_id: str | None = None, room_bounds: dict[str, Any] | None = None, stack: dict | None = None) -> dict[str, Any]:
        """Update map metadata — only fields that are not None are changed.

        Each field is validated and sanitised (coords clamped 0-1, strings
        truncated, etc.) before being stored.  A field the payload does not
        STATE is unchanged, never reset — the same rule the placement writer
        enforces, for the same reason.
        """
        m = self.get_map(map_id)
        if not m:
            raise KeyError("not_found")

        if isinstance(receivers, list):
            clean: list[dict[str, Any]] = []
            for r in receivers:
                if not isinstance(r, dict):
                    continue
                rx = {
                    "id": str(r.get("id") or "")[:80],
                    "label": str(r.get("label") or "")[:120],
                    "x": _frac(r.get("x")),
                    "y": _frac(r.get("y")),
                    "room": str(r.get("room") or "")[:120],
                    "source": str(r.get("source") or "")[:80],
                }
                if rx["id"] or rx["label"]:
                    clean.append(rx)
            m["receivers"] = clean

        if isinstance(beacons, list):
            clean_bk: list[dict[str, Any]] = []
            for bk in beacons:
                if not isinstance(bk, dict):
                    continue
                entry = {
                    "id": str(bk.get("id") or f"bk_{os.urandom(4).hex()}")[:80],
                    "label": str(bk.get("label") or "")[:120],
                    "key": str(bk.get("key") or "")[:200],
                    "x": _frac(bk.get("x")),
                    "y": _frac(bk.get("y")),
                    "kind": str(bk.get("kind") or "")[:20],
                }
                if entry["key"]:
                    clean_bk.append(entry)
            m["beacons"] = clean_bk

        if isinstance(calibration, dict):
            m["calibration"] = {
                "mode": str(calibration.get("mode") or "none"),
                "px_per_meter": calibration.get("px_per_meter"),
                "reference_points": calibration.get("reference_points") or [],
            }

        if notes is not None:
            m["notes"] = str(notes)[:10000]

        if floor_id is not None:
            m["floor_id"] = str(floor_id or DEFAULT_FLOOR_ID)[:40]

        if isinstance(room_bounds, dict):
            # room_bounds: { roomName: {type:"poly", points:[[x,y],...]} | {type:"circle", cx,cy,r} }
            clean_rb: dict[str, Any] = {}
            for room, b in room_bounds.items():
                if not isinstance(room, str) or not isinstance(b, dict):
                    continue
                rname = room[:120]
                btype = str(b.get("type") or "poly")
                if btype == "poly":
                    pts = b.get("points")
                    if not isinstance(pts, list) or len(pts) < 3:
                        continue
                    clean_pts = []
                    for p in pts:
                        if not isinstance(p, (list, tuple)) or len(p) < 2 or _number(p[0]) is None                                 or _number(p[1]) is None:
                            continue
                        clean_pts.append([_frac(p[0]), _frac(p[1])])
                    if len(clean_pts) >= 3:
                        clean_rb[rname] = {"type": "poly", "points": clean_pts}
                elif btype == "circle":
                    try:
                        cx = float(b.get("cx") or 0.5)
                        cy = float(b.get("cy") or 0.5)
                        rr = float(b.get("r") or 0.12)
                        cx = max(0.0, min(1.0, cx))
                        cy = max(0.0, min(1.0, cy))
                        rr = max(0.01, min(0.5, rr))
                        clean_rb[rname] = {"type": "circle", "cx": cx, "cy": cy, "r": rr}
                    except Exception:
                        _quiet_error("maps_store:update_map")
                        continue
            m["room_bounds"] = clean_rb

        if isinstance(stack, dict):
            # THE STACK IS NOT A PLACEMENT ANY MORE. Everything that said
            # where a map sits — `x_offset`, `y_offset`, `scale`,
            # `scale_x_adj`, `rotation`, `ref_ar`, `_m`, `_m_ar`,
            # `is_master` — is gone, because it was a second copy of
            # `map_transforms` and two stored copies of one fact drift. What
            # is left is the residue that is genuinely not derivable from a
            # placement: which storey the map is on, how tall that storey is,
            # the tie-in constraints (now in metres), the provenance of what it
            # was aligned against, and a legacy `floor_id` some views still
            # read.
            #
            # The preserve block that used to be here — eight `elif`s reading
            # the old stack for a field the payload omitted — went with them.
            # It existed because a partial save would otherwise snap a map
            # back to scale 1.0 at the origin, which is the "absent means
            # delete" defect. Absent still means unchanged, but there are four
            # fields now instead of thirteen and one rule covers all of them.
            old_stk: dict[str, Any] = m.get("stack") or {}

            def _kept(key: str, default: Any) -> Any:
                """A field is changed only by a payload that STATES it."""
                return stack[key] if key in stack else old_stk.get(key, default)

            _z, _ceiling = _number(_kept("z_level", 0)), _number(_kept("ceiling_height_m", 2.4))
            new_stack: dict[str, Any] = {
                "z_level": max(0, min(20, int(_z if _z is not None else 0))),
                "ceiling_height_m": max(1.5, min(MAX_HEIGHT_M, _ceiling if _ceiling is not None else 2.4)),
            }
            # `floor_id` is preserved although nothing writes it any more:
            # three panel views still read it as a fallback ahead of the map's
            # own `floor_id`, so dropping it here would silently move a legacy
            # map to another storey. It is not a placement, so it is not this
            # release's to remove — but it IS a second copy of one fact and
            # the readers should be collapsed onto `m["floor_id"]`.
            _fl = _kept("floor_id", None)
            if _fl:
                new_stack["floor_id"] = str(_fl)
            _ref = _kept("ref_map_id", None)
            if _ref:
                new_stack["ref_map_id"] = str(_ref)
            _ties = _kept("tie_ins", None)
            if isinstance(_ties, list) and _ties:
                new_stack["tie_ins"] = _ties
            m["stack"] = new_stack

        m["updated"] = _now_iso()
        await self.store.async_save(self.data)
        return m

    async def async_replace_image(
        self,
        map_id: str,
        png_base64: str,
        width: int,
        height: int,
        crop: dict | None = None,
        skip_frac_renorm: bool = False,
        pixel_op: dict | None = None,
    ) -> dict[str, Any]:
        """Replace the PNG for an existing map and renormalize stored coordinates.

        crop (optional) describes the region of the *original* image that was
        kept: {fx0, fy0, fx1, fy1} as 0-1 fractions.  pixel_op (optional)
        describes a baked rotate/scale, {deg, sx, sy} in the canvas form
        p' = c_new + R(deg)·diag(sx, sy)·(p − c_old) — the same declaration
        `async_recompute_transform_for_map` composes the placement from.

        THE INVARIANT, learned twice (issue #62, both halves): a map carries
        two kinds of fractional data, and an image edit owes each a different
        debt.

          IMAGE-ANCHORED — `room_bounds`, the hand trace OF this picture.
          Its only truth is "these fractions of this image". When the image
          moves, the trace moves with it, HERE, in the same call,
          unconditionally. There is no metre-space copy to re-derive it from
          (`async_rederive_map_fracs` refuses it, correctly — f3466fc is what
          re-deriving it looked like), so any edit that skips it leaves it
          pointing at a picture that no longer exists. That skip was the trim
          bug: `skip_frac_renorm` covered the trace for months, and every
          measured map trimmed in that window kept pre-trim traces that no
          code path could ever correct.

          FABRIC-ANCHORED — receivers and beacons. Their truth is metres in
          the fabric; their fractions are a rendering. `skip_frac_renorm`
          exists for exactly them: a metre-model caller re-derives these
          fractions from the fabric afterwards, and doing it here too would
          be two writers. The flag now covers ONLY this kind.
        """
        m = self.get_map(map_id)
        if not m:
            raise KeyError("not_found")
        # Checked before anything is touched: a payload that is not a PNG was
        # written over the plan's picture as it came.
        raw = _decoded_png(png_base64)
        _scan_stale(m)

        # Old dims, captured before they are overwritten — the pixel_op
        # arithmetic is centred on the old canvas.
        _old_w = int((m.get("image") or {}).get("width") or 0)
        _old_h = int((m.get("image") or {}).get("height") or 0)

        # Overwrite the same file so the browser cache-busts via map.updated timestamp
        file_path = await asyncio.to_thread(
            self.image_file, m["image"]["filename"], must_exist=False)
        if file_path is None:
            raise ValueError("Invalid filename")
        await asyncio.to_thread(file_path.write_bytes, raw)

        m["image"]["width"]      = int(width)
        m["image"]["height"]     = int(height)
        m["image"]["size_bytes"] = len(raw)
        m["image"]["sha256"]     = _sha256(raw)
        m["image"].pop("missing", None)

        # An extend snapshot describes the picture it was taken from. This
        # is a different picture now, so a later revert reading it would
        # crop the wrong rectangle out of the wrong image and renormalize
        # every fraction through ratios that describe neither.
        m.pop("_pre_extend", None)

        # ── Image-anchored data follows its image. No flag reaches this. ──
        # Precedence mirrors async_recompute_transform_for_map exactly: a
        # declared bake wins, a crop applies only without one. The two layers
        # transform the placement and the trace through the SAME op or the
        # invariant breaks quietly — no client sends both today, and if one
        # ever does, both layers must still agree on which one happened.
        if pixel_op and _old_w > 0 and _old_h > 0 and int(width) > 0 and int(height) > 0:
            # The declared bake, in fraction space: centre the old canvas,
            # apply R(deg)·diag(sx, sy), re-centre on the new canvas. Exact
            # for every invertible bake, rotation with anisotropic stretch
            # included — the same guarantee the placement composition gives.
            _theta = math.radians(float(pixel_op.get("deg", 0) or 0))
            _bsx = float(pixel_op.get("sx", 1) or 1)
            _bsy = float(pixel_op.get("sy", 1) or 1)
            _ct, _st = math.cos(_theta), math.sin(_theta)
            _nw, _nh = float(width), float(height)
            def _bake(px: float, py: float) -> tuple[float, float]:
                dx = (float(px) - 0.5) * _old_w * _bsx
                dy = (float(py) - 0.5) * _old_h * _bsy
                return (max(0.0, min(1.0, 0.5 + (dx * _ct - dy * _st) / _nw)),
                        max(0.0, min(1.0, 0.5 + (dx * _st + dy * _ct) / _nh)))
            # A circle's radius is a width fraction; the bake changes how
            # many pixels — and how much house — that fraction spans. Ratio
            # of mean canvas extents: 1 for a pure rotate (dims swap), 1 for
            # a proportional resample, the stretch itself for a stretch.
            _r_scale = ((_old_w * _bsx + _old_h * _bsy) / (_nw + _nh)) if (_nw + _nh) > 0 else 1.0
            self._renorm_room_bounds_xy(m, _bake, r_scale=_r_scale)
            if not skip_frac_renorm:
                # No metre model, so no re-derive is coming for the pins —
                # they take the same bake the trace just took, or a rotate
                # on an unmeasured map leaves them pointing at the wrong
                # corner of the house forever (nothing else can fix them:
                # there are no metres to re-derive from).
                for _pin in list(m.get("receivers", [])) + list(m.get("beacons", [])):
                    _pin["x"], _pin["y"] = _bake(_pin.get("x", 0), _pin.get("y", 0))
        elif crop:
            fx0 = float(crop.get("fx0", 0))
            fy0 = float(crop.get("fy0", 0))
            fw = float(crop.get("fx1", 1)) - fx0
            fh = float(crop.get("fy1", 1)) - fy0
            if fw > 0 and fh > 0:
                def _bx(px: float) -> float:
                    return max(0.0, min(1.0, (float(px) - fx0) / fw))
                def _by(py: float) -> float:
                    return max(0.0, min(1.0, (float(py) - fy0) / fh))
                # The retained region magnifies by 1/fw × 1/fh; a radius is
                # one number, so it takes the mean magnification — exact for
                # a proportional trim, principled for a lopsided one. The
                # old code never scaled it, so a measured-map trim shrank
                # every circle room's real-world size by the trimmed-off
                # fraction (and the reconcile's convergence check would then
                # refuse the room forever, r_m being off).
                self._renorm_room_bounds(m, _bx, _by, r_scale=2.0 / (fw + fh))

        # ── Fabric-anchored overlays: only when no caller re-derives them. ──
        if crop and not skip_frac_renorm:
            fx0 = float(crop.get("fx0", 0))
            fy0 = float(crop.get("fy0", 0))
            fw = float(crop.get("fx1", 1)) - fx0
            fh = float(crop.get("fy1", 1)) - fy0
            if fw > 0 and fh > 0:
                def _rx(px: float) -> float:
                    return max(0.0, min(1.0, (float(px) - fx0) / fw))
                def _ry(py: float) -> float:
                    return max(0.0, min(1.0, (float(py) - fy0) / fh))
                for r in m.get("receivers", []):
                    r["x"] = _rx(r.get("x", 0))
                    r["y"] = _ry(r.get("y", 0))
                for bk in m.get("beacons", []):
                    bk["x"] = _rx(bk.get("x", 0))
                    bk["y"] = _ry(bk.get("y", 0))

        m["updated"] = _now_iso()
        await self.store.async_save(self.data)
        return m

    @staticmethod
    def _renorm_room_bounds(m: dict, fx, fy, r_scale: float = 1.0) -> None:
        """Remap every room_bounds fraction through per-axis functions."""
        for b in m.get("room_bounds", {}).values():
            if isinstance(b, dict):
                if b.get("type") == "poly" and isinstance(b.get("points"), list):
                    b["points"] = [[fx(p[0]), fy(p[1])] for p in b["points"] if len(p) >= 2]
                elif b.get("type") == "circle":
                    b["cx"] = fx(b.get("cx", 0.5))
                    b["cy"] = fy(b.get("cy", 0.5))
                    b["r"] = max(0.005, min(0.5, float(b.get("r", 0.12)) * r_scale))

    @staticmethod
    def _renorm_room_bounds_xy(m: dict, f, r_scale: float = 1.0) -> None:
        """Remap every room_bounds fraction through one (x, y) → (x, y)
        function — for ops where the axes mix (a rotation)."""
        for b in m.get("room_bounds", {}).values():
            if isinstance(b, dict):
                if b.get("type") == "poly" and isinstance(b.get("points"), list):
                    b["points"] = [list(f(p[0], p[1])) for p in b["points"] if len(p) >= 2]
                elif b.get("type") == "circle":
                    b["cx"], b["cy"] = f(b.get("cx", 0.5), b.get("cy", 0.5))
                    b["r"] = max(0.005, min(0.5, float(b.get("r", 0.12)) * r_scale))

    async def async_prune_stale_receivers(self, known_sources: set[str], known_names: set[str]) -> int:
        """Remove receivers from all maps that don't match any known radio.

        Only prunes receivers with an EMPTY source field (legacy data).
        Receivers with a non-empty source are always kept — the user placed
        them intentionally and the source may simply be temporarily offline.

        Returns the number of receivers removed.
        """
        removed = 0
        dirty = False
        for m in self.data.get("maps", []):
            recs = m.get("receivers")
            if not isinstance(recs, list) or not recs:
                continue
            before = len(recs)
            m["receivers"] = [
                r for r in recs
                if r.get("source")  # non-empty source → always keep
                or (r.get("label") or "") in known_names
            ]
            diff = before - len(m["receivers"])
            if diff > 0:
                removed += diff
                dirty = True
        if dirty:
            await self.store.async_save(self.data)
        return removed

    @staticmethod
    def receiver_key(rx: dict) -> str:
        """A plan receiver's source: `source`, or `id` on the older records (as the migrations read them)."""
        return str((rx or {}).get("source") or (rx or {}).get("id") or "")

    async def async_remove_receiver_by_source(self, source: str) -> int:
        """Remove receivers matching a specific source from all maps.

        Matches if r["id"] == source or r["source"] == source.
        Returns the number of receivers removed.
        """
        removed = 0
        dirty = False
        for m in self.data.get("maps", []):
            recs = m.get("receivers")
            if not isinstance(recs, list) or not recs:
                continue
            before = len(recs)
            m["receivers"] = [
                r for r in recs
                if (r.get("id") or "") != source
                and (r.get("source") or "") != source
            ]
            diff = before - len(m["receivers"])
            if diff > 0:
                removed += diff
                dirty = True
        if dirty:
            await self.store.async_save(self.data)
        return removed

    async def async_delete_map(self, map_id: str) -> None:
        m = self.get_map(map_id)
        if not m:
            return
        fn = m.get("image", {}).get("filename")
        if fn:
            fp = await asyncio.to_thread(self.image_file, fn, must_exist=True)
            if fp is not None:
                try:
                    await asyncio.to_thread(fp.unlink)
                except Exception:
                    _quiet_error("maps_store:delete_map")
                    pass
        self.data["maps"] = [x for x in self.data.get("maps", []) if x.get("id") != map_id]
        await self.store.async_save(self.data)

    async def async_extend_canvas(
        self,
        map_id: str,
        pad_left: float,
        pad_right: float,
        pad_top: float,
        pad_bottom: float,
        model_store: Any = None,
    ) -> dict[str, Any]:
        """Extend a map's PNG canvas with dark padding and renormalise all
        stored coordinates.

        pad_* values are in normalised (0-1) space of the CURRENT image.
        e.g. pad_left=0.2 means add 20% of the current width to the left.

        Returns the updated map dict and stores ``_pre_extend`` snapshot
        for undo.

        `model_store` is not optional in effect: padding the canvas changes
        what the picture covers, so the placement moves with it or every
        fraction on this map converts to metres that are wrong by the pad.
        See `ModelStore.async_rebase_placement`, which is where that one
        operation lives for all four image ops. The default is None only
        because an install with no model store has no placement to move.
        """
        m = self.get_map(map_id)
        if not m:
            raise KeyError("not_found")
        _scan_stale(m)

        img = m.get("image") or {}
        old_w = int(img.get("width") or 800)
        old_h = int(img.get("height") or 600)

        # Pixels to add on each side
        add_l = max(0, int(round(pad_left * old_w)))
        add_r = max(0, int(round(pad_right * old_w)))
        add_t = max(0, int(round(pad_top * old_h)))
        add_b = max(0, int(round(pad_bottom * old_h)))

        if add_l + add_r + add_t + add_b == 0:
            return m  # nothing to do

        new_w = old_w + add_l + add_r
        new_h = old_h + add_t + add_b

        # Read existing PNG
        fn = img.get("filename")
        if not fn:
            raise ValueError("Map has no image file")
        fp = await asyncio.to_thread(self.image_file, fn, must_exist=True)
        if fp is None:
            raise ValueError("Image file not found")
        old_png = await asyncio.to_thread(fp.read_bytes)

        # Extend the PNG using Canvas-style compositing
        new_png = await asyncio.to_thread(
            _extend_png, old_png, old_w, old_h, new_w, new_h, add_l, add_t)
        await asyncio.to_thread(fp.write_bytes, new_png)

        # Save pre-extend snapshot for undo
        m["_pre_extend"] = {
            "width": old_w,
            "height": old_h,
            "pad_left": add_l,
            "pad_right": add_r,
            "pad_top": add_t,
            "pad_bottom": add_b,
        }

        # Update image dimensions
        m["image"]["width"] = new_w
        m["image"]["height"] = new_h
        m["image"]["size_bytes"] = len(new_png)
        m["image"]["sha256"] = _sha256(new_png)

        # Renormalise all stored coordinates
        fw = old_w / new_w
        fh = old_h / new_h
        ox = add_l / new_w
        oy = add_t / new_h

        def _rx(px: float) -> float:
            return ox + float(px) * fw

        def _ry(py: float) -> float:
            return oy + float(py) * fh

        for r in m.get("receivers", []):
            r["x"] = _rx(r.get("x", 0))
            r["y"] = _ry(r.get("y", 0))

        for bk in m.get("beacons", []):
            bk["x"] = _rx(bk.get("x", 0))
            bk["y"] = _ry(bk.get("y", 0))


        for b in m.get("room_bounds", {}).values():
            if isinstance(b, dict):
                if b.get("type") == "poly" and isinstance(b.get("points"), list):
                    b["points"] = [[_rx(p[0]), _ry(p[1])] for p in b["points"] if len(p) >= 2]
                elif b.get("type") == "circle":
                    b["cx"] = _rx(b.get("cx", 0.5))
                    b["cy"] = _ry(b.get("cy", 0.5))
                    # Radius is one number; take the mean of the two axis
                    # factors — exact for a proportional extend, principled
                    # for a lopsided one (same convention as the crop path).
                    b["r"] = float(b.get("r", 0.12)) * ((fw + fh) / 2.0)

        # The picture now covers more world than it did, so the placement
        # covers more world than it did. In OLD image fractions the new canvas
        # spans from -add_l/old_w to (old_w + add_r)/old_w — a crop rectangle
        # bigger than the picture, which is all a pad is.
        if model_store is not None:
            await model_store.async_rebase_placement(
                map_id, -add_l / old_w, -add_t / old_h, new_w / old_w, new_h / old_h)

        m["updated"] = _now_iso()
        await self.store.async_save(self.data)
        return m

    async def async_revert_extend(self, map_id: str, model_store: Any = None) -> dict[str, Any] | None:
        """Revert a canvas extension using the saved ``_pre_extend`` snapshot.

        Returns the updated map or None if no snapshot exists.
        """
        m = self.get_map(map_id)
        if not m:
            return None
        pre = m.get("_pre_extend")
        if not pre:
            return None
        _scan_stale(m)

        old_w = int(pre["width"])
        old_h = int(pre["height"])
        add_l = int(pre["pad_left"])
        add_t = int(pre["pad_top"])
        new_w = m["image"]["width"]
        new_h = m["image"]["height"]

        # Read current (extended) PNG and crop back to original
        fn = (m.get("image") or {}).get("filename")
        if fn:
            fp = await asyncio.to_thread(self.image_file, fn, must_exist=True)
            if fp is not None:
                cur_png = await asyncio.to_thread(fp.read_bytes)
                orig_png = await asyncio.to_thread(
                    _crop_png, cur_png, new_w, new_h, add_l, add_t, old_w, old_h)
                if orig_png:
                    await asyncio.to_thread(fp.write_bytes, orig_png)
                    m["image"]["size_bytes"] = len(orig_png)
                    m["image"]["sha256"] = _sha256(orig_png)

        m["image"]["width"] = old_w
        m["image"]["height"] = old_h

        # Reverse the coordinate renormalisation
        fw = old_w / new_w
        ox = add_l / new_w
        fh = old_h / new_h
        oy = add_t / new_h

        def _ux(px: float) -> float:
            return max(0.0, min(1.0, (float(px) - ox) / fw)) if fw > 0 else 0.5

        def _uy(py: float) -> float:
            return max(0.0, min(1.0, (float(py) - oy) / fh)) if fh > 0 else 0.5

        for r in m.get("receivers", []):
            r["x"] = _ux(r.get("x", 0))
            r["y"] = _uy(r.get("y", 0))

        for bk in m.get("beacons", []):
            bk["x"] = _ux(bk.get("x", 0))
            bk["y"] = _uy(bk.get("y", 0))


        for b in m.get("room_bounds", {}).values():
            if isinstance(b, dict):
                if b.get("type") == "poly" and isinstance(b.get("points"), list):
                    b["points"] = [[_ux(p[0]), _uy(p[1])] for p in b["points"] if len(p) >= 2]
                elif b.get("type") == "circle":
                    b["cx"] = _ux(b.get("cx", 0.5))
                    b["cy"] = _uy(b.get("cy", 0.5))
                    # Inverse of the mean-based scale applied in
                    # async_extend_canvas (same convention as the crop path).
                    _r_mean = (fw + fh) / 2.0
                    b["r"] = float(b.get("r", 0.12)) / _r_mean if _r_mean > 0 else 0.12

        # And back: in the EXTENDED image's fractions the original picture
        # spans from add_l/new_w across old_w/new_w, which undoes the rebase
        # the extend applied — exactly, because both go through one function.
        if model_store is not None:
            await model_store.async_rebase_placement(map_id, ox, oy, fw, fh)

        del m["_pre_extend"]
        m["updated"] = _now_iso()
        await self.store.async_save(self.data)
        return m


# ── Pure-Python PNG manipulation ──────────────────────────────────────────────
# We can't use Pillow (not in HA's dependency tree).  Instead we do minimal
# PNG chunk parsing, zlib inflate/deflate, and manual scanline filter reversal.
# These functions support the canvas-extend and crop-revert features.

def _extend_png(old_png: bytes, old_w: int, old_h: int,
                new_w: int, new_h: int,
                offset_x: int, offset_y: int) -> bytes:
    """Create a new PNG with the original image placed at (offset_x, offset_y)
    on a larger dark canvas.  Uses raw RGBA scanline construction + zlib.
    Falls back to returning the original PNG on error.
    """
    try:
        # Decode original PNG to raw RGBA pixels
        old_pixels = _decode_png_to_rgba(old_png, old_w, old_h)
        if not old_pixels:
            # Can't decode — return original as-is
            return old_png

        # Build new RGBA buffer (dark background: #0a1a10 fully opaque)
        bg = b'\x0a\x1a\x10\xff'
        new_row_bytes = new_w * 4
        rows: list[bytes] = []
        for y in range(new_h):
            src_y = y - offset_y
            if 0 <= src_y < old_h:
                # Build row: left pad + old row data + right pad
                old_row_start = src_y * old_w * 4
                left = bg * offset_x if offset_x > 0 else b''
                mid = old_pixels[old_row_start:old_row_start + old_w * 4]
                right_pad = new_w - offset_x - old_w
                right = bg * right_pad if right_pad > 0 else b''
                row = left + mid + right
            else:
                row = bg * new_w
            # PNG filter byte (0 = None)
            rows.append(b'\x00' + row[:new_row_bytes])

        raw_data = b''.join(rows)
        return _encode_rgba_to_png(raw_data, new_w, new_h)
    except Exception:
        _quiet_error("maps_store:extend_png")
        return old_png  # safety fallback


def _crop_png(png_data: bytes, cur_w: int, cur_h: int,
              crop_x: int, crop_y: int,
              crop_w: int, crop_h: int) -> bytes | None:
    """Crop a PNG back to a sub-region. Returns new PNG bytes or None on error."""
    try:
        pixels = _decode_png_to_rgba(png_data, cur_w, cur_h)
        if not pixels:
            return None

        rows: list[bytes] = []
        for y in range(crop_h):
            src_y = crop_y + y
            if 0 <= src_y < cur_h:
                start = (src_y * cur_w + crop_x) * 4
                row = pixels[start:start + crop_w * 4]
                # Pad if needed
                if len(row) < crop_w * 4:
                    row += b'\x0a\x1a\x10\xff' * (crop_w - len(row) // 4)
            else:
                row = b'\x0a\x1a\x10\xff' * crop_w
            rows.append(b'\x00' + row)

        raw_data = b''.join(rows)
        return _encode_rgba_to_png(raw_data, crop_w, crop_h)
    except Exception:
        _quiet_error("maps_store:crop_png")
        return None


def _number(value: Any) -> float | None:
    """A finite number as a float, or None for anything else (a payload's
    junk, a NaN)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        out = float(value)
    except ValueError:
        return None
    return out if math.isfinite(out) else None


def _frac(value: Any) -> float:
    """An image fraction as stored: clamped to the picture; 0 for anything
    that is not a finite number, as for a missing one."""
    v = _number(value)
    return 0.0 if v is None else max(0.0, min(1.0, v))


def _decoded_png(png_base64: str, *, allow_empty: bool = False) -> bytes:
    """A plan's picture as the panel sends it: base64 of a PNG of at most
    MAX_MAP_BYTES. ValueError, in words the panel shows, for anything else.
    `allow_empty`: a backup restore's map whose picture could not be exported
    (async_add_map's allow_no_image); otherwise an empty payload would be
    written as a 0-byte picture the map can never show."""
    # Oversized uploads are refused before decoding (no out-of-memory).
    if len(png_base64) > (MAX_MAP_BYTES * 4) // 3 + 4:
        raise ValueError(f"Map image exceeds {MAX_MAP_BYTES // (1024*1024)} MB limit")
    try:
        raw = base64.b64decode(png_base64)
    except ValueError:
        raise ValueError("Map image is not valid base64") from None
    if len(raw) > MAX_MAP_BYTES:
        raise ValueError(f"Map image exceeds {MAX_MAP_BYTES // (1024*1024)} MB limit")
    if not raw and not allow_empty:
        raise ValueError("Map image is empty")
    if raw and raw[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError("Map image is not a PNG")
    return raw


def _decode_png_to_rgba(png_data: bytes, expected_w: int, expected_h: int) -> bytes | None:
    """Minimal PNG decoder → raw RGBA pixels.  Handles 8-bit RGBA and RGB."""
    try:
        if png_data[:8] != b'\x89PNG\r\n\x1a\n':
            return None

        pos = 8
        width = height = bit_depth = color_type = 0
        idat_chunks: list[bytes] = []
        palette: list[tuple[int, int, int]] = []

        while pos < len(png_data):
            length = struct.unpack(">I", png_data[pos:pos + 4])[0]
            chunk_type = png_data[pos + 4:pos + 8]
            chunk_data = png_data[pos + 8:pos + 8 + length]
            pos += 12 + length

            if chunk_type == b'IHDR':
                width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk_data[:10])
            elif chunk_type == b'PLTE':
                for i in range(0, len(chunk_data), 3):
                    palette.append((chunk_data[i], chunk_data[i + 1], chunk_data[i + 2]))
            elif chunk_type == b'IDAT':
                idat_chunks.append(chunk_data)
            elif chunk_type == b'IEND':
                break

        if width != expected_w or height != expected_h:
            return None
        if bit_depth != 8:
            return None

        raw = zlib.decompress(b''.join(idat_chunks))

        # Determine bytes per pixel and convert to RGBA
        if color_type == 6:    # RGBA
            bpp = 4
        elif color_type == 2:  # RGB
            bpp = 3
        elif color_type == 3:  # Indexed
            bpp = 1
        elif color_type == 0:  # Greyscale
            bpp = 1
        elif color_type == 4:  # Greyscale + alpha
            bpp = 2
        else:
            return None

        # Reconstruct scanlines (apply PNG filters)
        stride = width * bpp
        scanlines = _unfilter_png(raw, width, height, bpp, stride)
        if not scanlines:
            return None

        # Convert to RGBA
        rgba = bytearray(width * height * 4)
        for y in range(height):
            row = scanlines[y * stride:(y + 1) * stride]
            for x in range(width):
                off = (y * width + x) * 4
                if color_type == 6:  # RGBA
                    rgba[off:off + 4] = row[x * 4:x * 4 + 4]
                elif color_type == 2:  # RGB
                    rgba[off:off + 3] = row[x * 3:x * 3 + 3]
                    rgba[off + 3] = 255
                elif color_type == 3:  # Indexed
                    idx = row[x]
                    if idx < len(palette):
                        r, g, b = palette[idx]
                        rgba[off] = r; rgba[off + 1] = g; rgba[off + 2] = b; rgba[off + 3] = 255
                    else:
                        rgba[off:off + 4] = b'\x00\x00\x00\xff'
                elif color_type == 0:  # Greyscale
                    v = row[x]
                    rgba[off] = v; rgba[off + 1] = v; rgba[off + 2] = v; rgba[off + 3] = 255
                elif color_type == 4:  # Greyscale + alpha
                    v = row[x * 2]
                    a = row[x * 2 + 1]
                    rgba[off] = v; rgba[off + 1] = v; rgba[off + 2] = v; rgba[off + 3] = a
        return bytes(rgba)
    except Exception:
        _quiet_error("maps_store:decode_png_to_rgba")
        return None


def _unfilter_png(raw: bytes, width: int, height: int, bpp: int, stride: int) -> bytes | None:
    """Apply PNG scanline filters to reconstruct pixel data."""
    try:
        result = bytearray(height * stride)
        row_size = stride + 1  # +1 for filter byte
        for y in range(height):
            filt = raw[y * row_size]
            row_raw = raw[y * row_size + 1:y * row_size + 1 + stride]
            if len(row_raw) < stride:
                row_raw = row_raw + b'\x00' * (stride - len(row_raw))
            dst_off = y * stride
            prev_off = (y - 1) * stride if y > 0 else -1

            if filt == 0:  # None
                result[dst_off:dst_off + stride] = row_raw
            elif filt == 1:  # Sub
                for i in range(stride):
                    a = result[dst_off + i - bpp] if i >= bpp else 0
                    result[dst_off + i] = (row_raw[i] + a) & 0xFF
            elif filt == 2:  # Up
                for i in range(stride):
                    b = result[prev_off + i] if prev_off >= 0 else 0
                    result[dst_off + i] = (row_raw[i] + b) & 0xFF
            elif filt == 3:  # Average
                for i in range(stride):
                    a = result[dst_off + i - bpp] if i >= bpp else 0
                    b = result[prev_off + i] if prev_off >= 0 else 0
                    result[dst_off + i] = (row_raw[i] + (a + b) // 2) & 0xFF
            elif filt == 4:  # Paeth
                for i in range(stride):
                    a = result[dst_off + i - bpp] if i >= bpp else 0
                    b = result[prev_off + i] if prev_off >= 0 else 0
                    c = result[prev_off + i - bpp] if prev_off >= 0 and i >= bpp else 0
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    result[dst_off + i] = (row_raw[i] + pr) & 0xFF
            else:
                result[dst_off:dst_off + stride] = row_raw
        return bytes(result)
    except Exception:
        _quiet_error("maps_store:unfilter_png")
        return None


def _scan_stale(m: dict[str, Any]) -> None:
    """A scanned plan's furniture and room outlines are places on its PICTURE (ws_maps_scan_create). Once the picture
    is cut, turned or extended they point at the wrong spots, and nothing re-derives them (review 2026-11-16: an
    extend to the left put a table 1.25 m off), so they go: the guide is gone, never wrong."""
    sc = m.get("scan")
    if isinstance(sc, dict):
        sc.pop("furniture", None)
        sc.pop("rooms", None)
        sc.pop("corners", None)
        # The lofts it shows (scan_lofts.py) are places on the picture too: those asked or set aside go with their rise and
        # hints; a kept one stays, without its picture places, for its Undo (what Keep wrote is in metres).
        sc.pop("rises", None)
        sc.pop("loft_hints", None)
        kept = [{k: v for k, v in lf.items() if k not in ("outline", "edges")} for lf in sc.get("lofts") or []
                if isinstance(lf, dict) and lf.get("state") == "kept"]
        if kept:
            sc["lofts"] = kept
        else:
            sc.pop("lofts", None)


# What a plan is, where the person made it plain; no key: a proper, to-scale plan (the default, never asked).
PLAN_KINDS: tuple[str, ...] = ("sketch", "blank", "scan")
BLANK_PX_PER_M, BLANK_MAX_PX = 100, 1600        # a blank floor's picture: this fine, its longer side at most this
BLANK_MIN_M, BLANK_MAX_M = 2.0, 200.0           # a floor's width and depth, typed


def blank_plan_png(across_m: float, down_m: float) -> tuple[bytes, int, int]:
    """A blank floor for a house with no plan picture: white, a faint line every metre, a dark edge. To scale by
    construction (the same pixels per metre both ways), so its scale is exact. (png, width, height)."""
    g, w, h, _ppm = _metre_sheet(across_m, down_m, edge=3)
    return _grey_png(g, w, h), w, h


def _metre_sheet(across_m: float, down_m: float, edge: int = 0) -> tuple[list[bytearray], int, int, float]:
    """A white sheet to scale, a faint line every metre, a dark edge `edge` pixels wide: (rows of greys, w, h, px/m)."""
    ppm = min(BLANK_PX_PER_M, BLANK_MAX_PX / max(across_m, down_m))
    w, h = max(8, round(across_m * ppm)), max(8, round(down_m * ppm))
    cols = bytearray(b"\xff" * w)
    for i in range(1, int(across_m) + 1):
        x = round(i * ppm)
        if x < w:
            cols[x] = 0xD8
    metre_rows = {round(i * ppm) for i in range(1, int(down_m) + 1)}
    g = [bytearray(b"\xd8" * w) if y in metre_rows else bytearray(cols) for y in range(h)]
    for y in range(h):
        if y < edge or y >= h - edge:
            g[y] = bytearray(b"\x30" * w)
        else:
            for x in list(range(edge)) + list(range(w - edge, w)):
                g[y][x] = 0x30
    return g, w, h, ppm


def _grey_png(g: list[bytearray], w: int, h: int) -> bytes:
    return _encode_rgba_to_png(b"".join(b"\x00" + b"".join(bytes((v, v, v, 255)) for v in row) for row in g), w, h)


SCAN_WALL_M, SCAN_GAP_M = 0.14, 0.06          # a scanned wall as drawn; a door's or window's line in the gap it leaves


def _stroke(g: list[bytearray], w: int, h: int, a: tuple[float, float], b: tuple[float, float], half: float, grey: int) -> None:
    """A line from a to b (pixels), `half` pixels either side, painted `grey`."""
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    ln2 = dx * dx + dy * dy
    for y in range(max(0, int(min(ay, by) - half)), min(h, int(max(ay, by) + half) + 2)):
        row = g[y]
        for x in range(max(0, int(min(ax, bx) - half)), min(w, int(max(ax, bx) + half) + 2)):
            t = 0.0 if ln2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ln2))
            if (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2 <= half * half:
                row[x] = grey


def scan_plan_png(frame: dict[str, Any]) -> tuple[bytes, int, int]:
    """A room scan as a floor plan picture (roomplan_import.plan_frame's walls and openings, in metres from the
    picture's corner): the metre sheet, each wall a dark line, a doorway cut out of it with a thin line across, a
    window a lighter line in the wall. To scale by construction. (png, width, height)."""
    g, w, h, ppm = _metre_sheet(frame["across_m"], frame["down_m"])
    px = lambda p: (p[0] * ppm, p[1] * ppm)  # noqa: E731
    half = max(1.5, SCAN_WALL_M * ppm / 2)
    for o in frame.get("objects") or []:                    # furniture, faint: what makes a room recognisable
        (cx, cy), (sx, sy), ang = o["center_m"], o["size_m"], math.radians(float(o.get("angle_deg") or 0.0))
        if not (0.2 <= sx <= 6 and 0.2 <= sy <= 6):
            continue
        c, s = math.cos(ang), math.sin(ang)
        box = [px((cx + dx * c - dy * s, cy + dx * s + dy * c)) for dx, dy in ((-sx / 2, -sy / 2), (sx / 2, -sy / 2), (sx / 2, sy / 2), (-sx / 2, sy / 2))]
        for i in range(4):
            _stroke(g, w, h, box[i - 1], box[i], 0.8, 0xB8)
    for a, b in frame.get("walls") or []:
        _stroke(g, w, h, px(a), px(b), half, 0x28)
    for o in frame.get("openings") or []:
        window = o.get("kind") == "window"
        _stroke(g, w, h, px(o["a_m"]), px(o["b_m"]), half + 0.5, 0xB0 if window else 0xFF)
        _stroke(g, w, h, px(o["a_m"]), px(o["b_m"]), max(0.8, SCAN_GAP_M * ppm / 2), 0x28 if window else 0x90)
    return _grey_png(g, w, h), w, h


def _encode_rgba_to_png(filtered_data: bytes, width: int, height: int) -> bytes:
    """Encode pre-filtered RGBA scanline data into a PNG file."""
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat_data = zlib.compress(filtered_data, 6)

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    png = b'\x89PNG\r\n\x1a\n'
    png += _chunk(b'IHDR', ihdr_data)
    png += _chunk(b'IDAT', idat_data)
    png += _chunk(b'IEND', b'')
    return png
