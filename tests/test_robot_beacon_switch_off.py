"""With "Also read small rooms" off, the Beacon improvement program is byte for byte what it was before it (review,
2026-12-22): the same scripted cleans, every output dumped, against dumps made by the code of origin/main dce3d6ff0
(release v0.38.370), which has no such switch.

The house has a 5 m² Pantry with a survey cell in it (a room whose cell the switch sets aside, robot_beacon.survey_kept),
a Kitchen and a Hall cell; four cleans, two natural stills in the first (one in the Hall, a point on Heavy; one in the
Pantry by its cell, refused as "survey"); vacuuming (pauses), mopping (none), and the switch saved off; and a fifth
clean whose still is decided on its last tick before it ends idle (no dock listen to give the still's write time:
robot_beacon._finish_outing's wait for it). Each dump: the records, the manifest's survey, visits, points added,
counts, floor reached, reference and last cleans, calibration, the usage counts, the robovac card's block (less the
switch's own key), the scores (less "bytes": the records' size on disk, whose line endings are the platform's), and
every command sent. Ids and a point's spot group are made the same each run; times are the rig's clock.

The fixtures (tests/fixtures/robot/beacon_off/*.json.gz) were made by this file run on origin/main's tree (git archive
dce3d6ff0) with PADSPAN_GOLDEN_WRITE set to a folder: then it writes them and checks nothing. Nothing in the repo sets
it (no conftest, no workflow), and with CI set (as every CI run is) it refuses to write: set it only by hand, to make
them anew from a released version.
"""

from __future__ import annotations

import gzip
import itertools
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_beacon_plan as P
from custom_components.padspan_ha import robot_beacon_store as BS
from custom_components.padspan_ha import vacuum_use as vu
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha import ws_robot_beacon as wrb
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DOMAIN
from tests.robot_beacon_rig import RX, Rig, rssi_at
from tests.robot_beacon_world import FLOOR, ROOMS
from tests.test_robot_calibration_slider import _Cal
from tests.test_vacuum_run import _ws

GOLDEN = Path(__file__).parent / "fixtures" / "robot" / "beacon_off"
CASES = [("vacuum_1", "vacuum", {"on": True}, False), ("mop_1", "mop", {"on": True}, False),
         ("vacuum_2", "vacuum", {"on": True, "small_rooms": False}, False), ("mop_late_still", "mop", {"on": True}, True)]


def _house() -> dict:
    pantry = {"floor_id": FLOOR, "type": "poly", "points_m": [[5.5, 0.0], [8.0, 0.0], [8.0, 2.0], [5.5, 2.0]]}
    hall = {"floor_id": FLOOR, "type": "poly",
            "points_m": [[4.0, 0.0], [5.5, 0.0], [5.5, 2.0], [8.0, 2.0], [8.0, 3.0], [4.0, 3.0]]}
    return {"Kitchen": ROOMS["Kitchen"], "Hall": hall, "Pantry": pantry, "Office": ROOMS["Office"]}


def _cell(cid: str, room: str, seq: int) -> dict:
    _f, x, y = P.cell_centre(cid)
    return {"id": cid, "x_m": x, "y_m": y, "room": room, "seq": seq, "made": "bo_00000000"}


async def _dump(monkeypatch, tmp_path, mode: str, beacon: dict, late: bool = False) -> str:
    n = itertools.count(1)
    monkeypatch.setattr(BS, "new_id", lambda prefix: f"{prefix}_{next(n):08x}")
    monkeypatch.setattr(vu, "os", SimpleNamespace(urandom=lambda k: bytes(k)))     # a point's spot group id
    rig = Rig(monkeypatch, tmp_path, beacon=dict(beacon))
    rooms = _house()
    rig.hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: rooms)
    rig.robot.mode = mode
    rig.vs.data["robot"]["level"] = "heavy"
    # Heard 10 times a receiver, so a still can become a point: the Hall's does, the Pantry's (by its cell) is "survey".
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    rig.cal = _Cal()
    rig.hass.data[DOMAIN][DATA_CALIBRATION] = rig.cal

    async def _backup(hass, note, keys, **kw):
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    rig.store.data["survey"] = {FLOOR: [_cell("main:13:2", "Pantry", 1), _cell("main:4:2", "Kitchen", 2),
                                        _cell("main:10:4", "Hall", 3)]}
    rig.eng.start()
    rig.mark()
    rig.begin()
    for i in range(70):
        await rig.tick(move=not (20 <= i < 24 or 40 <= i < 43))        # standing still twice: natural stills
        await rig.drain()
    await rig.dock()
    await rig.drain()
    for _ in range(3):
        rig.begin()
        rig.mark()
        for _ in range(30):
            await rig.tick()
            await rig.drain()
        await rig.dock()
        await rig.drain()
    if late:                                                            # a still decided on the clean's last tick
        rig.begin()
        rig.mark()
        for i in range(16):
            await rig.tick(move=not 12 <= i < 15)
            await rig.drain()
        rig.robot.status, rig.robot.active = "idle", False                 # over at once: no dock listen
        await rig.tick(move=False)
        await rig.drain()
    res = (await _ws(wrb.ws_robot_beacon_results, rig.hass)).result
    res["bytes"] = None                                                 # the records' size on disk: the platform's
    st = rb.status_block(rig.hass, rig.vs)
    st.pop("small_rooms", None)                                         # the switch's own key: none before it
    man = {k: rig.store.data.get(k) for k in ("survey", "visits", "added", "counts", "reached", "reference", "outings")}
    dump = {"recs": await rig.records(), "man": man, "cal": rig.cal.points, "counted": rig.counted, "status": st,
            "results": res, "commands": rig.commands()}
    return json.dumps(dump, sort_keys=True, default=str, indent=1)


@pytest.mark.parametrize("name, mode, beacon, late", CASES)
async def test_with_small_rooms_off_every_output_is_byte_for_byte_origin_mains(monkeypatch, tmp_path, name, mode, beacon,
                                                                               late):
    text = await _dump(monkeypatch, tmp_path, mode, beacon, late)
    name = f"{name}.json.gz"
    out = os.environ.get("PADSPAN_GOLDEN_WRITE")
    if out:
        assert not os.environ.get("CI"), "PADSPAN_GOLDEN_WRITE writes the fixtures and checks nothing: never in CI"
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / name).write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
        return
    want = gzip.decompress((GOLDEN / name).read_bytes()).decode("utf-8")
    assert text == want, f"{name}: the switch off is no longer origin/main's"
