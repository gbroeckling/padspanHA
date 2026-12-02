"""Several robot vacuums in one house (robot_fleet.py; the owner, 2026-12-01, by form: up to five).

Robot 1 keeps padspan_ha.vacuum and padspan_ha.vacuum_auth untouched; robots 2..5 each get their own two files and
their own VacuumStore; a request with no "robot" is robot 1's, exactly as before. The second robot of the owner's house
is a Roborock S5 Max on stock firmware through Home Assistant's core Roborock integration, beside the P10 (Tasshack
dreame_vacuum): its shapes are tests/robot_fakes.py's (core vacuum entity, CLEAN_AREA, its image entity, its
clean_percent / cleaning_area sensors and battery sensor on its device).
"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest
import voluptuous as vol

from custom_components.padspan_ha import robot_fleet as rf
from custom_components.padspan_ha import robot_progress as rpg
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_atlas as wra
from custom_components.padspan_ha import ws_robot_beacon as wrb
from custom_components.padspan_ha import ws_robot_fleet as wrf
from custom_components.padspan_ha import ws_robot_setup as wrs
from custom_components.padspan_ha import ws_robot_tighten as wrt
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.robot_fakes import CARD_BUTTONS, FakeHaVacuum, VacuumEntityFeature as VF
from tests.test_robot_atlas import REST_ROOMS, _counted
from tests.test_robot_dreame import _p10
from tests.test_robot_ha import _ConnCtx, _wsc

S5 = "vacuum.roborock_s5_max"
AREAS = [{"id": "kitchen", "name": "Kitchen"}, {"id": "hall", "name": "Hall"}]
KH = {"id": "p_s5kh01", "name": "Kitchen + hall", "rooms": ["Kitchen", "Hall"]}


class _Files:
    """Home Assistant's .storage as the stores see it: one JSON document per key, in memory."""

    def __init__(self) -> None:
        self.docs: dict[str, object] = {}
        files = self

        class Store:
            def __init__(self, hass, version, key) -> None:
                self.hass, self.key = hass, key

            async def async_load(self):
                return files.docs.get(self.key)

            async def async_save(self, data) -> None:
                files.docs[self.key] = data

            async def async_remove(self) -> None:
                files.docs.pop(self.key, None)

            def async_delay_save(self, fn, delay) -> None:
                files.docs[self.key] = fn()
        self.Store = Store


@pytest.fixture
def files(monkeypatch):
    f = _Files()
    monkeypatch.setattr(sys.modules["homeassistant.helpers.storage"], "Store", f.Store)
    return f


def _two(monkeypatch, files):
    """The owner's house: the P10 (robot 1, linked, picked in Home Assistant) and the Roborock S5 Max in Home
    Assistant, not yet added."""
    h, vs1, dre, rob = _p10(monkeypatch)
    reg = vr_registry(monkeypatch)
    FakeHaVacuum(h, reg, S5, name="Roborock S5 Max", platform="roborock", device_id="s5max1",
                 manufacturer="Roborock", model="roborock.vacuum.s5e",
                 features=CARD_BUTTONS | VF.STATE | VF.CLEAN_AREA, battery=91)
    reg.add("image.roborock_s5_max_erdgeschoss", "roborock", "s5max1_map_Erdgeschoss", "s5max1")
    h.states.set("image.roborock_s5_max_erdgeschoss", "2026-12-01T10:00:00+00:00",
                 {"entity_picture": "/api/image_proxy/image.roborock_s5_max_erdgeschoss?token=x"})
    reg.add("sensor.roborock_s5_max_cleaning_progress", "roborock", "clean_percent_s5max1", "s5max1",
            translation_key="clean_percent")
    reg.add("sensor.roborock_s5_max_cleaning_area", "roborock", "cleaning_area_s5max1", "s5max1",
            translation_key="cleaning_area")
    h.states.set("sensor.roborock_s5_max_cleaning_progress", "0", {"unit_of_measurement": "%"})
    h.states.set("sensor.roborock_s5_max_cleaning_area", "0", {"unit_of_measurement": "m²"})
    reg.area_list = AREAS
    reg.mappings[S5] = {"kitchen": ["16"], "hall": ["17"]}
    calls: list = []
    h.services.handlers[("vacuum", "clean_area")] = lambda data: calls.append(data)
    return h, vs1, dre, reg, calls


def vr_registry(monkeypatch):
    from custom_components.padspan_ha import robot_ha as rh
    return rh.registry(None)        # test_robot_ha._ha patched it to its FakeRegistry


def _add(h, **msg):
    return asyncio.run(_wsc(wrf.ws_robot_fleet_add, h, **msg))


def _list(h, admin=True, **msg):
    conn = _ConnCtx()
    conn.user = SimpleNamespace(is_admin=admin)
    asyncio.run(wrf.ws_robot_fleet(h, conn, {"id": 1, **msg}))
    return conn.result


def _plain(monkeypatch):
    """A house with robot 1's store loaded from the files and nothing else."""
    h = SimpleNamespace(data={DOMAIN: {}})
    from tests.robot_fakes import FakeServices, FakeStates
    h.states, h.services = FakeStates(), FakeServices()

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    monkeypatch.setattr(vi, "_counted_on", {})

    async def _silent(*a, **kw):        # no robot answers in these houses: the card says so (state.error)
        raise vr.RobotError("unreachable", "The robot did not answer")
    monkeypatch.setattr(vr, "robot_call", _silent)
    return h


# ── the files: robot 1's untouched, every other robot its own ─────────────────────────────────────────────────────

def test_robot_1_keeps_its_files_and_others_get_their_own():
    assert rf.store_key("1") == vi.VACUUM_STORE_KEY == "padspan_ha.vacuum"
    assert rf.auth_key("1") == vi.AUTH_STORE_KEY == "padspan_ha.vacuum_auth"
    assert [rf.store_key(i) for i in "2345"] == [f"padspan_ha.vacuum.{i}" for i in "2345"]
    assert [rf.auth_key(i) for i in "2345"] == [f"padspan_ha.vacuum_auth.{i}" for i in "2345"]
    assert rf.MAX_ROBOTS == 5 and rf.ROBOT_IDS == ("1", "2", "3", "4", "5")


def test_a_store_made_before_the_fleet_is_robot_1(files):
    vs = vi.VacuumStore.__new__(vi.VacuumStore)
    assert rf.rid_of(vs) == "1" and vs.robot_id == "1"
    h = SimpleNamespace(data={DOMAIN: {}})
    assert vi.VacuumStore(h).store.key == "padspan_ha.vacuum"
    two = vi.VacuumStore(h, "2")
    assert (two.store.key, two.auth_store.key, two.robot_id) == ("padspan_ha.vacuum.2", "padspan_ha.vacuum_auth.2", "2")


def test_one_robot_shows_nothing_of_the_fleet(monkeypatch, files):
    h = _plain(monkeypatch)
    vs1 = asyncio.run(rf.first(h))
    vs1.live = {"x_m": 1.0, "y_m": 2.0, "floor_id": "main", "map_id": "m", "ts": 9e12}
    vs1.data["link"] = {"enabled": True, "map_id": "m"}
    assert rf.entries(h) == [] and not rf.several(h)
    assert rf.snapshot_vacuums(h) is None                      # the snapshot keeps "vacuum" alone
    assert rf.robots(h) == [{"id": "1", "name": "Robot 1"}]


# ── every robot command takes "robot" ─────────────────────────────────────────────────────────────────────────────

def _robot_commands():
    return [*wsv.HANDLERS, *wra.WS_COMMANDS, *wrb.WS_COMMANDS, *wrt.WS_COMMANDS, *wrs.WS_COMMANDS]


def test_all_thirty_robot_commands_take_an_optional_robot():
    cmds = _robot_commands()
    assert len(cmds) == 30
    for h in cmds:
        keys = {str(k): k for k in h.ws_schema}
        assert "robot" in keys, h.__name__
        assert isinstance(keys["robot"], vol.Optional), h.__name__
        schema = vol.Schema({k: v for k, v in h.ws_schema.items() if str(k) == "robot"})
        assert schema({"robot": "5"}) == {"robot": "5"} and schema({}) == {}
        with pytest.raises(vol.Invalid):
            schema({"robot": "6"})


def test_an_unknown_robot_is_refused_before_the_handler_runs(monkeypatch, files):
    h = _plain(monkeypatch)
    asyncio.run(rf.first(h))
    conn = asyncio.run(_wsc(wsv.ws_vacuum_status, h, robot="3"))
    assert conn.error[0] == "unknown_robot" and conn.result is None
    assert rf.DATA_FLEET not in h.data[DOMAIN]                 # nothing was loaded for it


# ── adding, routing, isolation ────────────────────────────────────────────────────────────────────────────────────

def test_the_s5_max_is_offered_with_its_tier_and_added_as_robot_2(monkeypatch, files):
    got = _counted(monkeypatch)
    h, vs1, dre, reg, calls = _two(monkeypatch, files)
    assert "choices" not in _list(h, admin=False, choices=True)            # names only, for anyone
    lst = _list(h, choices=True)
    assert lst["max"] == 5 and [r["id"] for r in lst["robots"]] == ["1"]
    # The P10 is robot 1 already: never offered again. The S5 Max with its kind and tier (robot_ha.vacuum_entities).
    offered = {c["entity_id"]: c for c in lst["choices"]}
    assert dre.eid not in offered and offered[S5]["platform"] == "roborock" and offered[S5]["tier"]
    conn = _add(h, entity_id=S5)
    assert conn.error is None and conn.result["robot"] == {"id": "2", "entity_id": S5, "url": "", "name": "Roborock S5 Max"}
    assert [r["id"] for r in conn.result["robots"]] == ["1", "2"] and S5 not in {c["entity_id"] for c in conn.result["choices"]}
    vs2 = h.data[DOMAIN][rf.DATA_FLEET]["2"]
    assert files.docs["padspan_ha.vacuum.2"]["robot"] == {"url": "", "entity": S5}
    assert vs1.data["fleet"][0]["id"] == "2" and vs2.data["fleet"] == []
    # Robot 1's own data is as it was: still the P10, still linked.
    assert vs1.data["robot"]["entity"] == dre.eid and vs1.link_on() is not None
    assert "robot_drv:robot_added" in got
    # Added twice, or robot 1's own: refused.
    assert _add(h, entity_id=S5).error[0] == "already_added"
    assert _add(h, entity_id=dre.eid).error[0] == "already_added"
    assert _add(h, entity_id="vacuum.nothing").error[0] == "not_vacuum"
    assert _add(h).error[0] == "invalid"


def test_requests_go_to_the_robot_they_name_and_none_to_robot_1(monkeypatch, files):
    h, vs1, dre, reg, calls = _two(monkeypatch, files)
    _add(h, entity_id=S5)
    vs2 = h.data[DOMAIN][rf.DATA_FLEET]["2"]
    p1 = [dict(p) for p in vs1.data["robot"].get("presets") or []]
    conn = asyncio.run(_wsc(wsv.ws_vacuum_robot_set, h, robot="2", presets=[{"name": KH["name"], "rooms": KH["rooms"]}]))
    assert conn.error is None
    assert [p["name"] for p in vs2.data["robot"]["presets"]] == [KH["name"]]
    assert (vs1.data["robot"].get("presets") or []) == p1                # robot 1 untouched
    asyncio.run(_wsc(wsv.ws_vacuum_robot_set, h, wifi_moving=True))       # no robot named: robot 1
    assert vs1.data["robot"]["wifi_moving"] is True and "wifi_moving" not in vs2.data["robot"]
    # Its status reads the S5 Max through Home Assistant, robot 1's the P10.
    s2 = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h, robot="2")).result
    assert s2["driver"]["entity_id"] == S5 and s2["state"]["status"] == "docked" and s2["state"]["battery"] == 91
    assert s2["driver"]["camera"] == "image.roborock_s5_max_erdgeschoss"     # its map picture
    s1 = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h)).result
    assert s1["driver"]["entity_id"] == dre.eid


def test_a_preset_cleans_the_areas_on_the_robot_named_only(monkeypatch, files):
    got = _counted(monkeypatch)
    h, vs1, dre, reg, calls = _two(monkeypatch, files)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: REST_ROOMS)
    _add(h, entity_id=S5)
    vs2 = h.data[DOMAIN][rf.DATA_FLEET]["2"]
    vs2.data["robot"]["presets"] = [dict(KH)]
    before = len(h.services.calls)
    conn = asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, robot="2", action="preset", preset_id=KH["id"], confirm=True,
                            ok_areas=True))
    assert conn.error is None and conn.result["robot"] == "2"
    assert calls == [{"cleaning_area_id": ["kitchen", "hall"], "entity_id": S5}]
    sent = h.services.calls[before:]
    assert {c["data"].get("entity_id") for c in sent} == {S5}             # nothing to the P10
    assert vs2.data["robot"]["ok_area_kinds"] == ["ha_vacuum:roborock"] and "ok_area_kinds" not in vs1.data["robot"]
    assert "robot_drv:area_sent_roborock" in got
    # The same preset id on robot 1 is no preset of its own.
    assert asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, action="preset", preset_id=KH["id"],
                            confirm=True)).error[0] in ("no_preset", "not_charging", "battery_low_run")
    assert len(calls) == 1


def test_the_atlas_names_every_robot_and_its_progress_is_its_own(monkeypatch, files):
    h, vs1, dre, reg, calls = _two(monkeypatch, files)
    one = asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h)).result
    assert "robots" not in one and "robot" not in one                     # one robot: the answer as it always was
    _add(h, entity_id=S5)
    s5 = [s for s in h.states.async_all("vacuum") if s.entity_id == S5][0]
    h.states.set(S5, "cleaning", dict(s5.attributes))
    h.states.set("sensor.roborock_s5_max_cleaning_progress", "37", {"unit_of_measurement": "%"})
    for k in [k for k in h.data[DOMAIN] if str(k).startswith(wra.DATA_ATLAS)]:
        h.data[DOMAIN].pop(k)
    a2 = asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h, robot="2")).result
    assert a2["robot"] == "2" and a2["state"]["status"] == "cleaning" and a2["progress"]["pct"] == 37
    assert [(r["id"], r["name"]) for r in a2["robots"]][1] == ("2", "Roborock S5 Max")
    assert {r["id"]: r["status"] for r in a2["robots"]}["2"] == "cleaning"
    a1 = asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h)).result
    assert a1["robot"] == "1" and "progress" not in a1                    # the P10 is docked: no number


def test_runs_have_an_engine_per_robot(monkeypatch, files):
    h, vs1, dre, reg, calls = _two(monkeypatch, files)
    _add(h, entity_id=S5)
    vs2 = h.data[DOMAIN][rf.DATA_FLEET]["2"]
    e1, e2 = vr.engine(h, vs1), vr.engine(h, vs2)
    assert e1 is not e2 and h.data[DOMAIN][vr.DATA_RUN] is e1 and h.data[DOMAIN][vr.DATA_RUN + ":2"] is e2
    assert vr.engine_now(h, vs2) is e2
    asyncio.run(vr.async_shutdown_run(h))
    assert vr.DATA_RUN not in h.data[DOMAIN] and vr.DATA_RUN + ":2" not in h.data[DOMAIN]


# ── five, and no more; removing; a factory reset ──────────────────────────────────────────────────────────────────

def test_five_robots_and_no_sixth(monkeypatch, files):
    got = _counted(monkeypatch)
    h = _plain(monkeypatch)
    asyncio.run(rf.first(h))
    for i in range(2, 6):
        conn = _add(h, url=f"http://192.168.1.{50 + i}")
        assert conn.error is None and conn.result["robot"]["id"] == str(i)
        assert conn.result["robot"]["name"] == f"192.168.1.{50 + i}"
    assert [r["id"] for r in rf.robots(h)] == ["1", "2", "3", "4", "5"]
    assert all(f"padspan_ha.vacuum.{i}" in files.docs for i in "2345")
    assert _add(h, url="http://192.168.1.99").error[0] == "fleet_full" and "robot_drv:fleet_full" in got
    assert _add(h, url="http://192.168.1.52/").error[0] in ("fleet_full", "already_added")
    # Each its own store: its Valetudo address, its login file.
    stores = {rf.rid_of(vs): vs for vs in rf.loaded(h)}
    assert vr.robot_base(stores["4"]) == "http://192.168.1.54" and vr.robot_base(stores["1"]) == ""
    conn = asyncio.run(_wsc(wsv.ws_vacuum_robot_set, h, robot="3", user="robot3", password="pw3"))
    assert conn.error is None and files.docs["padspan_ha.vacuum_auth.3"] == {"user": "robot3", "password": "pw3"}
    assert "padspan_ha.vacuum_auth" not in files.docs and stores["2"].basic_auth() is None
    # The daily gauge, with five.
    rf.snapshot_vacuums(h)
    assert "robot_drv:fleet_5" in got


def test_a_valetudo_address_added_twice_or_with_a_login_is_refused(monkeypatch, files):
    h = _plain(monkeypatch)
    asyncio.run(rf.first(h))
    assert _add(h, url="http://robot2.local").error is None
    assert _add(h, url="http://robot2.local/").error[0] == "already_added"
    assert _add(h, url="http://me:pw@robot3.local").error[0] == "bad_login"
    assert _add(h, url="ftp://robot3.local").error[0] == "invalid"


def test_removing_a_robot_deletes_its_files_and_robot_1_stays(monkeypatch, files):
    got = _counted(monkeypatch)
    h = _plain(monkeypatch)
    vs1 = asyncio.run(rf.first(h))
    _add(h, url="http://robot2.local")
    _add(h, url="http://robot3.local")
    asyncio.run(_wsc(wsv.ws_vacuum_robot_set, h, robot="2", user="u", password="p"))
    assert "padspan_ha.vacuum_auth.2" in files.docs
    conn = asyncio.run(_wsc(wrf.ws_robot_fleet_remove, h, robot="2"))
    assert conn.error is None and [r["id"] for r in conn.result["robots"]] == ["1", "3"]
    assert "padspan_ha.vacuum.2" not in files.docs and "padspan_ha.vacuum_auth.2" not in files.docs
    assert [e["id"] for e in vs1.data["fleet"]] == ["3"] and "robot_drv:robot_removed" in got
    assert asyncio.run(_wsc(wsv.ws_vacuum_status, h, robot="2")).error[0] == "unknown_robot"
    assert asyncio.run(_wsc(wrf.ws_robot_fleet_remove, h, robot="2")).error[0] == "unknown_robot"
    assert asyncio.run(_wsc(wrf.ws_robot_fleet_remove, h, robot="1")).error[0] == "first_robot"
    # The next one added takes the free id, starting empty.
    conn = _add(h, url="http://robot4.local")
    assert conn.result["robot"]["id"] == "2" and files.docs["padspan_ha.vacuum.2"]["robot"] == {"url": "http://robot4.local"}
    assert rf.loaded(h)[-1].auth == {"user": "", "password": ""}


def test_a_factory_reset_takes_every_added_robot(monkeypatch, files):
    h = _plain(monkeypatch)
    asyncio.run(rf.first(h))
    for i in range(2, 5):
        _add(h, url=f"http://robot{i}.local")
    assert asyncio.run(rf.async_reset_all(h)) == 3
    assert not any(k.startswith("padspan_ha.vacuum.") for k in files.docs)
    assert rf.DATA_FLEET not in h.data[DOMAIN]
    src = (rf.__file__.replace("robot_fleet.py", "ws_factory_reset.py"))
    text = open(src, encoding="utf-8").read()
    assert text.index("async_reset_all") < text.index("await _St(hass, 1, VACUUM_STORE_KEY).async_save(_default_data())")


def test_the_starts_load_every_robot_and_the_unload_stops_them(monkeypatch, files):
    h = _plain(monkeypatch)
    asyncio.run(rf.first(h))
    _add(h, url="http://robot2.local")
    _add(h, url="http://robot3.local")
    # A restart: only the files are left.
    h2 = _plain(monkeypatch)
    vs1 = vi.VacuumStore(h2)
    asyncio.run(vs1.async_load())
    h2.data[DOMAIN][vi.DATA_VACUUM] = vs1
    asyncio.run(rf.async_start_all(h2))
    assert [rf.rid_of(v) for v in rf.loaded(h2)] == ["1", "2", "3"]
    assert vr.robot_base(rf.loaded(h2)[2]) == "http://robot3.local"
    rf.stop_all(h2)
    assert rf.DATA_FLEET not in h2.data[DOMAIN] and [rf.rid_of(v) for v in rf.loaded(h2)] == ["1"]


# ── the snapshot, the backups ─────────────────────────────────────────────────────────────────────────────────────

def test_the_snapshot_lists_every_robot_with_a_spot(monkeypatch, files):
    got = _counted(monkeypatch)
    h = _plain(monkeypatch)
    vs1 = asyncio.run(rf.first(h))
    _add(h, url="http://robot2.local")
    _add(h, url="http://robot3.local")
    stores = {rf.rid_of(vs): vs for vs in rf.loaded(h)}
    for rid, x in (("1", 1.0), ("2", 4.0)):
        stores[rid].data["link"] = {"enabled": True, "map_id": f"m{rid}"}
        stores[rid].live = {"x_m": x, "y_m": 2.0, "floor_id": "main", "map_id": f"m{rid}", "ts": 9e12}
    out = rf.snapshot_vacuums(h)
    assert [(v["robot"], v["name"], v["x_m"]) for v in out] == [("1", "Robot 1", 1.0), ("2", "robot2.local", 4.0)]
    assert vi.live_position(h)["x_m"] == 1.0                              # "vacuum" stays robot 1's
    assert "robot_drv:fleet_3" in got


def test_a_backup_carries_every_robot_and_a_restore_reads_them_again(monkeypatch, files):
    h = _plain(monkeypatch)
    vs1 = asyncio.run(rf.first(h))
    _add(h, url="http://robot2.local")
    stores = {rf.rid_of(vs): vs for vs in rf.loaded(h)}
    stores["2"].data["robot"]["presets"] = [dict(KH)]
    kept = rf.backup_stores(h)
    assert set(kept) == {"padspan_ha.vacuum.2"} and kept["padspan_ha.vacuum.2"]["robot"]["presets"][0]["id"] == KH["id"]
    assert rf.is_robot_key("padspan_ha.vacuum.2") and not rf.is_robot_key("padspan_ha.vacuum")
    assert not rf.is_robot_key("padspan_ha.vacuum_auth.2")
    # A restore wrote the files: robot 2's again, robot 1's list now naming robots 2 and 3.
    files.docs["padspan_ha.vacuum.2"] = {**vi._default_data(), "robot": {"url": "http://robot2.local", "presets": []}}
    files.docs["padspan_ha.vacuum.3"] = {**vi._default_data(), "robot": {"url": "http://robot3.local"}}
    vs1.data["fleet"] = [{"id": "2", "url": "http://robot2.local", "entity_id": "", "name": "robot2.local"},
                         {"id": "3", "url": "http://robot3.local", "entity_id": "", "name": "robot3.local"}]
    before = stores["2"]
    # Only robot 1's store restored: robot 2 keeps what it has in memory; robot 3, newly listed, is loaded.
    asyncio.run(rf.async_after_restore(h, {"padspan_ha.vacuum"}))
    stores = {rf.rid_of(vs): vs for vs in rf.loaded(h)}
    assert set(stores) == {"1", "2", "3"} and stores["2"].data["robot"]["presets"][0]["id"] == KH["id"]
    assert vr.robot_base(stores["3"]) == "http://robot3.local"
    # Robot 2's store restored too: read again from its file, in place (the same object: a save it had waiting
    # writes what was restored).
    asyncio.run(rf.async_after_restore(h, {"padspan_ha.vacuum", "padspan_ha.vacuum.2"}))
    stores = {rf.rid_of(vs): vs for vs in rf.loaded(h)}
    assert stores["2"] is before and stores["2"].data["robot"]["presets"] == []
    # A restore whose robot 1 lists robot 3 no more: robot 3 stops, its files stay.
    vs1.data["fleet"] = vs1.data["fleet"][:1]
    asyncio.run(rf.async_after_restore(h, {"padspan_ha.vacuum"}))
    assert [rf.rid_of(v) for v in rf.loaded(h)] == ["1", "2"] and "padspan_ha.vacuum.3" in files.docs


def test_the_fleet_words_are_declared():
    for w in ("fleet_2", "fleet_3", "fleet_4", "fleet_5", "robot_added", "robot_removed", "fleet_full"):
        assert w in T.ROBOT_DRIVER_WORDS and T.event_allowed(f"robot_drv:{w}")


def test_progress_is_kept_per_robot(monkeypatch, files):
    h = _plain(monkeypatch)
    asyncio.run(rf.first(h))
    _add(h, url="http://robot2.local")
    vs1, vs2 = rf.loaded(h)
    rpg.note_start(vs2, "p_x")
    assert getattr(vs2, "_robot_job")["preset"] == "p_x" and getattr(vs1, "_robot_job", None) is None
