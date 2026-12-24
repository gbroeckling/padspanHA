"""The live snapshot builder gives exactly the stored output.

tests/golden_snapshot.py builds one fixed house (stand-ins for Home
Assistant's areas, devices, entities and states; PadSpan's own stores; a
fixed list of adverts handed to BluetoothLive on a simulated clock) and runs
snapshot_builder._build_live_snapshot at six moments over twenty minutes.
Each build's whole snapshot, and what the builder kept for the next build,
must be what is stored in tests/golden/snapshot/builds.json.

This is what lets snapshot_builder.py be restructured: the same output
before and after. A behaviour change on purpose changes the file:

    python -m tests.regen_goldens snapshot

and its diff shows which values of which build changed.
"""

from __future__ import annotations

import pytest

from custom_components.padspan_ha import snapshot_builder as SB
from tests import golden_snapshot as gsn
from tests import golden_tools as gt

pytestmark = gt.FULL_EDITION_ONLY


@pytest.fixture(scope="module")
def builds() -> list[dict]:
    return gsn.run()


def test_the_builder_gives_the_stored_output(builds) -> None:
    gt.check_whole("snapshot", "builds", builds, gsn.label)


def test_a_second_run_gives_the_same_output(builds) -> None:
    """Nothing is left behind by a run that the next one picks up."""
    assert gt.lines(gsn.run()) == gt.lines(builds)


def test_the_house_takes_the_builder_through_what_it_is_there_for(builds) -> None:
    """Each line is one thing the builder does, seen in the stored builds."""
    snaps = [b["snapshot"] for b in builds]
    objs = [{o["key"]: o for o in s["objects"]["list"]} for s in snaps]
    first, last = objs[0], objs[-1]

    # Every kind of object.
    assert {o["kind"] for o in first.values()} == {"entity", "ble", "private_ble", "ibeacon"}
    # Receivers matched to Home Assistant's devices and areas; one it no
    # longer lists, marked lost in the settings; network details from entities.
    radios = {r["source"]: r for r in snaps[0]["ble"]["radios"]}
    assert radios[gsn.KITCHEN]["area_name"] == "Kitchen" and radios[gsn.KITCHEN]["ip"] == "192.0.2.10"
    assert radios[gsn.LOUNGE]["display_name"] == "Lounge Proxy"
    assert radios[gsn.GONE]["lost"] is True and "area_name" not in radios[gsn.GONE]
    # Tracked entities: one of Bermuda's device (its Area sensor), one by a
    # word in its name, one that is a Home Assistant device with an address.
    assert [t["entity_id"] for t in snaps[0]["tags"]] == [
        "device_tracker.tile_keys", "sensor.beacon1_room", "sensor.phone_area"]
    # An iBeacon with a label; one whose address changed; two on a maker's default id, kept apart.
    bike = first["ibeacon:" + gsn.UUID_BIKE + ":1:2"]
    assert bike["user_label"] == "Bike" and bike["identified"]
    rot = "ibeacon:" + gsn.UUID_ROTATES + ":7:9"
    assert first[rot]["all_addresses"] == [gsn.ROT_A] and gsn.ROT_B in last[rot]["all_addresses"]
    twins = [k for k in first if k.startswith("ibeacon:" + gsn.UUID_FACTORY)]
    assert len(twins) == 2
    # A private address resolved, before and after it changed.
    phone = "irk:" + gsn._IRK.hex()
    assert first[phone]["address"] == gsn.PHONE_A and last[phone]["address"] == gsn.PHONE_B
    # Found through its key alone, with no label and no Home Assistant device: identified in every build, as every
    # view needs to show it (a phone saved by its key was drawn nowhere in Live Aboard, 2026-12-23).
    assert all(o[phone]["identified"] and not o[phone].get("user_label") and not o[phone].get("device")
               for o in objs if phone in o) and sum(phone in o for o in objs) == len(objs)
    # A Find My tag keeps its name across a change of address.
    keys = last["ble:" + gsn.KEYS_A]
    assert keys["findmy"] and keys["current_address"] == gsn.KEYS_B and keys["user_label"] == "Keys"
    assert "ble:" + gsn.KEYS_B in objs[1] and "ble:" + gsn.KEYS_B not in last
    # A guessing merge: one name on two random addresses is one object.
    assert objs[1]["ble:" + gsn.CAR_B]["_dedup_reason"] == "same_name:EX90" and "ble:" + gsn.CAR_A not in objs[1]
    # The three merges that go by the receivers that hear a device want the
    # signal and age equal to the last digit too: three bare random addresses
    # heard a moment apart stay three, and each pair heard at the same
    # instants with the same signal is one object.
    assert all("ble:" + a in first for a in gsn.BARE)
    for pair, reason in ((gsn.ECHO, "bare_random_mac"), (gsn.BANDS, "same_svc_uuids_scanners"),
                         (gsn.PODS, "apple_continuity:")):
        assert first["ble:" + pair[0]]["_dedup_reason"].startswith(reason) and "ble:" + pair[1] not in first
    # Adverts of one age come in address order, and the objects made from them.
    lamps = [k for k in first if k in {"ble:" + a for a in gsn.LAMPS}]
    assert lamps == sorted("ble:" + a for a in gsn.LAMPS) and lamps != ["ble:" + a for a in gsn.LAMPS]
    # What the settings hide (an address in the simple list, an address rule,
    # a beacon id), counted: not listed in any build.
    assert snaps[0]["objects"]["summary"]["ingest"]["masked_total"] == 3
    assert not any(k in o for o in objs for k in ("ble:" + gsn.TV, "ble:" + gsn.SIGN))
    assert not any(k.startswith("ibeacon:" + gsn.UUID_HIDDEN) for o in objs for k in o)
    # The object history: a labelled tag from the file, never heard here; a
    # tag heard once, still listed twenty minutes on.
    assert first["ble:C4:00:00:00:00:99"]["user_label"] == "Spare tag"
    assert builds[-1]["kept_for_the_next_build"]["object_history"]["ble:C4:00:00:00:00:99"]["user_label"] == "Spare tag"
    assert last["ble:" + gsn.OLD_TAG]["age_s"] > 1200
    assert builds[-1]["kept_for_the_next_build"]["saved_files"]["history"]["saves"] >= 2
    # Names from the tables, ids from the registry, rooms from the strongest receiver.
    assert first["ble:" + gsn.WATCH]["company_name"] == "Samsung Electronics"
    assert first["ble:" + gsn.DOG]["padspan_id"] == "ps_00000000d06c"
    assert first["ble:" + gsn.DOG]["room"] == "Kitchen"
    assert snaps[0]["scanner_health"][gsn.KITCHEN]["polls"] == 30


# ── Off the event loop (#118) ───────────────────────────────────────────────

def _watch(record, what, fn):
    def watched(*a, **kw):
        record(what)
        return fn(*a, **kw)
    return watched


def test_the_build_works_off_the_loop_and_reads_the_house_only_on_it(monkeypatch) -> None:
    """The six builds again, with every way into Home Assistant and PadSpan's
    own state watched: hass itself (its data, states and config entries),
    the label store and the device registry, Bluetooth's cache, the IRK
    resolver, the Find My bridge, the shared beacon ids and the name links.
    Each is touched only on the thread the event loop runs in, and the
    build's own work (snapshot_builder._build) runs in another. The output
    is the stored output still."""
    import threading
    from types import SimpleNamespace as NS
    from custom_components.padspan_ha import beacon_identity as BI
    from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY, DATA_OBJECTS, DOMAIN

    loop_thread = threading.get_ident()     # gsn.run() runs its loop here
    touched: list[tuple[str, int]] = []
    built_in: list[int] = []

    def record(what):
        touched.append((what, threading.get_ident()))

    class _Watched(dict):
        """hass.data, and hass.data[DOMAIN]: each read and write noted."""

    for name in ("__getitem__", "__setitem__", "__contains__", "__iter__", "get", "setdefault", "pop", "update",
                 "items", "keys", "values"):
        setattr(_Watched, name, _watch(record, f"data.{name}", getattr(dict, name)))

    real_house = gsn._house

    def _house():
        hass, stores = real_house()
        dom = _Watched(hass.data[DOMAIN])
        for key in (DATA_OBJECTS, DATA_DEVICE_REGISTRY):
            store = dict.__getitem__(dom, key)
            for meth in ("get", "get_label", "all", "resolve", "resolve_or_create", "index_keys", "get_label_by_key",
                         "all_labeled", "frozen", "remember_ephemeral"):
                if hasattr(store, meth):
                    setattr(store, meth, _watch(record, f"{key}.{meth}", getattr(store, meth)))
        hass.data = _Watched({DOMAIN: dom})
        hass.states = NS(**{n: _watch(record, f"states.{n}", getattr(hass.states, n)) for n in ("async_all", "get")})
        hass.config_entries = NS(async_entries=_watch(record, "config_entries", hass.config_entries.async_entries))
        return hass, stores

    monkeypatch.setattr(gsn, "_house", _house)
    for cls, meths in ((gsn._bl.BluetoothLive, ("take_snapshot", "get_snapshot", "known_type", "known_type_now")),
                       (gsn.PrivateBLEResolver, ("resolve_address", "count_rpas", "has_devices")),
                       (gsn.F.FindMyBridge, ("step", "identity_of", "addresses_of", "to_state")),
                       (gsn.LF.LabelLinks, ("step", "needs_row", "has_notes", "to_state")),
                       (BI.SharedBeacons, ("tick", "hear", "id_of", "key_for", "is_shared", "moved", "in_use_together"))):
        for meth in meths:
            monkeypatch.setattr(cls, meth, _watch(record, f"{cls.__name__}.{meth}", getattr(cls, meth)))
    real_advance = SB._advance

    def advance(*a):
        built_in.append(threading.get_ident())
        return real_advance(*a)

    monkeypatch.setattr(SB, "_advance", advance)
    builds = gsn.run()

    off_the_loop = sorted({what for what, at in touched if at != loop_thread})
    assert not off_the_loop, f"read or changed off the event loop: {off_the_loop}"
    assert {w for w, _t in touched} >= {"states.async_all", "BluetoothLive.take_snapshot", "FindMyBridge.step",
                                        "LabelLinks.step", "SharedBeacons.hear", f"{DATA_OBJECTS}.frozen",
                                        "data.get"}, "the watch saw too little to mean anything"
    assert built_in and loop_thread not in built_in, "the build's own work ran on the event loop"
    gt.check_whole("snapshot", "builds", builds, gsn.label)


def test_only_the_steps_on_the_loop_ever_name_hass() -> None:
    """snapshot_builder._build has no `hass`: only the functions it hands to the
    loop do (their first parameter), so nothing in the worker thread can
    reach Home Assistant or hass.data by accident."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(SB._build))
    outside: list[int] = []

    def walk(node: ast.AST, in_step: bool) -> None:
        for child in ast.iter_child_nodes(node):
            step = in_step
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                step = in_step or (bool(child.args.args) and child.args.args[0].arg == "hass")
            if isinstance(child, ast.Name) and child.id == "hass" and not in_step:
                outside.append(child.lineno)
            walk(child, step)

    fn = tree.body[0]
    assert isinstance(fn, ast.FunctionDef) and fn.name == "_build" and not fn.args.args
    walk(fn, False)
    assert not outside, f"_build names hass outside a step on the loop (lines {outside} of the function)"
