# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Linking a robot vacuum's map onto a floor that already has rooms (views/robovac_link.js; robot_contracts.md §8, §22).

2026-11-27: the owner's P10 maps a floor that already has its plan and rooms. Mapping → Layout → Import from a robot
vacuum now draws the robot's map over that floor's rooms where the suggested fit puts it, with PadSpan's room names
and the fit's score; it can be moved by hand (or placed by hand when no fit is found) and is linked keeping the rooms.
Read again for a robot already linked, it says whether the robot's map has moved since (a new map). The robot's card
offers the re-fit when its map check says the map moved. RUN by tests/js/robovac_link.mjs from the contract's
fixtures (tests/fixtures/robot/); the card's side by tests/js/robovac_card.mjs (case "refit").
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_link.mjs"
_FIX = Path(__file__).parent / "fixtures" / "robot"
_NODE = shutil.which("node")


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["fit-shown", "fit-not-linkable", "no-fit", "fit-floor", "adjust", "relink", "refused",
                                  "refit", "not-admin", "block", "german",
                                  # set up on a real house (2026-11-29)
                                  "block-setup",
                                  # Roborock Custom Map's image entity (2026-12-06)
                                  "block-image"])
def test_robovac_link(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def test_the_block_loads_the_link_part_only_where_used_and_reads_every_preview_for_a_floor():
    vi = _src("vacuum_import.js")
    lazy = "import(`./robovac_link.js${new URL(import.meta.url).search}`)"
    assert vi.count("import(`./robovac_link.js") == vi.count(lazy) == 2 and "await import(`./robovac_link.js" not in vi
    assert "\nimport " not in vi
    # The fit part under a preview read for a floor with rooms; the re-fit in the link.
    assert "if (p.floor && p.floor.empty === false) {" in vi and ".then(L => L.fitPart(ctx, fit, p, st.previewFloor || floorId, linked," in vi
    assert ".then(L => L.refitPart(ctx, refit, lk, run))" in vi
    # One preview call, and it always names its floor (the Rooms card's, or the link's for a re-fit).
    assert vi.count('"padspan_ha/vacuum_import_preview"') == 1
    assert 'wsCall("padspan_ha/vacuum_import_preview", { ...args, floor_id: fl })' in vi
    # Its words written since 2026-11-29 are group robot's, through the views' i18n.js with its ?v= stamp (the rest of
    # the block is still English only).
    assert "const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`)" in vi
    cov = (_ROOT / "scripts" / "i18n_coverage.py").read_text(encoding="utf-8")
    assert '"views/vacuum_import.js"' in cov[cov.index('"robot": ('):cov.index('"robot2": (')]


def test_the_link_part_calls_only_the_commit_and_imports_only_its_words():
    src = _src("robovac_link.js")
    assert "fetch(" not in src and "XMLHttpRequest" not in src and "/api/v2" not in src
    assert re.findall(r'"padspan_ha/([a-z_]+)"', src) == ["vacuum_import_commit"]
    assert re.findall(r"import\(`\./([a-z_0-9]+\.js)", src) == ["i18n.js"]
    # The fit is shown before it is written: nothing is sent until the link button is pressed.
    assert src.count("ctx.actions.wsCall(") == 1
    commit = src[src.index("async function commit(ctx, F) {"):src.index("/** Where the link reads the robot's map")]
    assert "keep_rooms: true" in commit and "if (F.adj) args.fit = {" in commit


def test_the_card_offers_the_refit_only_for_a_moved_map_and_never_on_a_wall():
    card = _src("robovac_card.js")
    assert card.count("W.refitLine(kit)") == 1
    assert 'if (W && (moved === "map_changed" || moved === "map_unknown")) need.appendChild(W.refitLine(kit));' in card
    assert card.index("W.refitLine(kit)") > card.index("    if (wall) return;\n    sheet.appendChild(mk(\"div\", `${C.h};font-size:15px;color:#5eead4;margin-top:20px`, t(\"Setup and results\")));\n    const url = s.robot && s.robot.url;")
    works = _src("robovac_works.js")
    line = works[works.index("export function refitLine(kit) {"):works.index("/** Home Assistant's own router")]
    assert 'a.href = IMPORT_PATH + "&robot=refit";' in line and "kit.api.openImport({ refit: true, robot: kit.robot })" in line   # the card's robot (robot_fleet.py)
    assert "if (o && o.refit) v.refit = true;" in works
    # panel.js reads ?robot=refit at a page load and on Home Assistant's location-changed while it is open (the Atlas
    # as Overview, Mapping's Atlas builder), one helper for both; the card harness runs that handler (case "refit").
    panel = (_WWW / "panel.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    deep = panel[panel.index("// ── URL deep-link"):panel.index("this._urlLinksSeen = window.location.search;   // _urlLinks")]
    assert deep.count("this._robotRefitLink(q);") == 1 and panel.count("this._robotRefitLink(q)") == 2
    links = panel[panel.index("  _urlLinks(){"):panel.index("  _robotRefitLink(q){")]
    assert "if(this._robotRefitLink(q)){" in links and 'this._openCountedView("maps");' in links
    assert 'if(this.isConnected){ this._wakeUp("ha-location"); this._urlLinks(); }' in panel
    assert "this.state._vacuumImport = { open: true, refit: true };" in panel[panel.index("  _robotRefitLink(q){"):]


def test_every_request_the_screens_send_the_server_takes(run):
    """The joined check (robot_contracts.md §13.4, §22.5): each distinct request the screens sent in the harness
    passes its handler's schema as Home Assistant applies it, refusing any key the schema does not declare. It fails
    until the RL Python package (feat/robot-relink) is merged beside this branch: before it, Home Assistant refuses
    the preview's floor_id, so every robot-map preview (a Valetudo address's, a camera's, a map file's) would fail."""
    import voluptuous as vol

    from custom_components.padspan_ha import ws_vacuum

    by_type = {h.ws_schema["type"]: h for h in ws_vacuum.HANDLERS}
    wire = run["wire"]
    assert {"padspan_ha/vacuum_import_preview", "padspan_ha/vacuum_import_commit"} <= {m["type"] for m in wire}
    assert any("fit" in m for m in wire) and any(m.get("url") for m in wire if m["type"].endswith("_preview"))
    refused = []
    for msg in wire:
        try:
            vol.Schema({vol.Required("id"): int, **by_type[msg["type"]].ws_schema})({"id": 1, **msg})
        except vol.Invalid as exc:
            refused.append(f"{msg['type']} {sorted(msg)}: {exc}")
    assert not refused, ("Home Assistant would refuse these requests. The RL Python package (feat/robot-relink) adds "
                         "the keys; this branch must not reach a beta without it (robot_contracts.md §22.5):\n"
                         + "\n".join(refused))


def test_the_words_are_group_robot():
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    assert any(str(p).replace("\\", "/").endswith("views/robovac_link.js") for p in cov.group_files()["robot"])
    keys = cov.keys_in([_WWW / "views" / "robovac_link.js"])
    assert "Link the robovac to this floor (keeps your rooms)" in keys and "Re-fit the robovac's map" in keys


def test_the_new_fixtures_keep_the_contracts_shapes():
    """preview_fit_floor.json is a preview as preview_fit.json is (the same keys, its fit's too); vacuum_status_linked.json
    carries every link key of robot_contracts.md §2.3 an RL commit writes."""
    fit, floor = (json.loads((_FIX / f"{n}.json").read_text(encoding="utf-8")) for n in ("preview_fit", "preview_fit_floor"))
    assert set(floor) == set(fit) and set(floor["fit"]) == set(fit["fit"]) and floor["rooms"] == [] and floor["fit"]["matches"] == []
    st = json.loads((_FIX / "vacuum_status_linked.json").read_text(encoding="utf-8"))
    assert set(st) == {"link", "walker", "pending", "live", "run", "runs"}
    assert {"enabled", "map_id", "floor_id", "to_m", "read", "ref", "format", "vacuum_entity", "dock", "robot_map_id",
            "kept_rooms", "fit", "room_match"} == set(st["link"])
    assert set(st["link"]["fit"]) == {"origin_x_m", "origin_y_m", "rotation_rad", "score"}
