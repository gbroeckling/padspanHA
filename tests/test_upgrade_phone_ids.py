# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every phone's PadSpan ID is what it was in 0.38.375, after the upgrade (the final review's probe, kept as a test).
PYTEST_DONT_REWRITE

0.38.375's own device_registry.py (tests/upgrade/device_registry_0_38_375.py, exactly as that release shipped it: the
suite's checkout has no history to read it from) and this one, each over the same 0.38.375-shaped device list: phones
saved under each spelling the old code could store, one saved twice, one saved by promotion, and phones never saved.
Every row the same; every saved device still found by its own keys, so its label still applies; no entity left
unprovided.

A phone's ID is what its entities, its tag id and the snapshot's padspan_id go by (entity_identity.padspan_id_of:
the saved device's when the key resolves to one, else the ID worked out from the key). Keys are made up per run and
never printed; a failure names the case only.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
# sha256 of tests/upgrade/device_registry_0_38_375.py (LF line ends): git show a651d74eb:custom_components/padspan_ha/device_registry.py
SHIPPED_SHA256 = "92c559e9f197539e7ad7389bf98d99c76c243746616ba7a586cda2e9e748d5ef"
K = [os.urandom(16).hex() for _ in range(8)]


def _old_module():
    """device_registry.py as v0.38.375 (a651d74eb) shipped it, loaded beside the current one."""
    src = (ROOT / "tests" / "upgrade" / "device_registry_0_38_375.py").read_text(encoding="utf-8")
    name = "custom_components.padspan_ha._device_registry_375"
    spec = importlib.util.spec_from_loader(name, loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "custom_components.padspan_ha"
    sys.modules[name] = mod
    exec(compile(src, "device_registry_375.py", "exec"), mod.__dict__)
    return mod


def _dev(pid, *values, random=True):
    d = {"padspan_id": pid, "created_at": "2026-12-01T00:00:00+00:00", "label": f"label {pid}", "labeled_at": None,
         "device_type": "unknown", "identities": [{"kind": "irk", "value": v} for v in values], "merged_from": [],
         "meta": {}}
    if random:
        d["random_id"] = True
    return d


def _store(old):
    """The device list a 0.38.375 house can hold: phones saved under each spelling the old code wrote (the resolver's
    irk:<hex>, Follow's IRK:<HEX> through the alert backfill, ESPresense's ble:IRK:<HEX>), one phone saved twice (once
    by each spelling, labelled separately), and one saved by promotion (its ID the one worked out from its key)."""
    U = [k.upper() for k in K]
    promoted = old.key_padspan_id(f"ble:IRK:{U[5]}")
    return {
        "ps_000000000001": _dev("ps_000000000001", f"irk:{K[0]}"),
        "ps_000000000002": _dev("ps_000000000002", f"IRK:{U[1]}"),
        "ps_000000000003": _dev("ps_000000000003", f"ble:IRK:{U[2]}"),
        "ps_000000000004": _dev("ps_000000000004", f"irk:{K[3]}"),
        "ps_000000000005": _dev("ps_000000000005", f"ble:IRK:{U[3]}"),
        promoted: _dev(promoted, f"ble:IRK:{U[5]}", random=False),
    }


# The keys live objects carry: the resolver's irk:<hex>, ESPresense's ble:IRK:<HEX>; 6 and 7 never saved.
def _live():
    U = [k.upper() for k in K]
    return {
        "saved irk:": f"irk:{K[0]}",
        "saved irk:, its ESPresense object (unsaved)": f"ble:IRK:{U[0]}",
        "saved as IRK: (upper), heard by the resolver": f"irk:{K[1]}",
        "saved as ble:IRK:, heard by ESPresense": f"ble:IRK:{U[2]}",
        "saved twice, heard by the resolver": f"irk:{K[3]}",
        "saved twice, heard by ESPresense": f"ble:IRK:{U[3]}",
        "promoted ESPresense phone": f"ble:IRK:{U[5]}",
        "unsaved, heard by ESPresense": f"ble:IRK:{U[6]}",
        "unsaved, heard by the resolver": f"irk:{K[7]}",
    }


def _id(mod, reg, key):
    pid = reg.resolve(key)
    return str(pid) if pid and reg.get(pid) else mod.key_padspan_id(key)


def _reg(mod, devices):
    reg = mod.DeviceRegistry(SimpleNamespace(data={}))
    reg._devices = {pid: {**d, "identities": [dict(i) for i in d["identities"]]} for pid, d in devices.items()}
    reg._rebuild_index()
    return reg


@pytest.fixture(scope="module")
def before_after():
    from custom_components.padspan_ha import device_registry as new
    old = _old_module()
    devices = _store(old)
    r_old, r_new = _reg(old, devices), _reg(new, devices)
    return {case: (_id(old, r_old, key), _id(new, r_new, key)) for case, key in _live().items()}, r_new, devices


@pytest.mark.parametrize("case", list(_live()))
def test_probe_a_phones_padspan_id_is_what_it_was(before_after, case):
    ids, _reg_new, _devices = before_after
    before, after = ids[case]
    assert before == after, f"{case}: its PadSpan ID changed on the upgrade"


def test_probe_every_saved_device_is_still_found_by_its_own_key(before_after):
    _ids, reg, devices = before_after
    lost = [pid for pid, d in devices.items() if not any(reg.resolve(i["value"]) == pid for i in d["identities"])]
    assert not lost, f"{len(lost)} saved device(s) no longer found by any of their own keys"


@pytest.mark.parametrize("case", list(_live()))
def test_probe_an_entity_named_after_the_old_id_moves_to_the_new_one(before_after, case):
    """move_to_padspan_ids renames a label entity's unique_id from the ID it was named after to the one its phone goes
    by now (_padspan_id_for over _saved_names), keeping its entity_id. Where nothing maps the old ID to the new one, the
    old entity stays unprovided (unavailable) and a new one is made beside it: automations naming it break."""
    from custom_components.padspan_ha.entity_identity import _padspan_id_for, _saved_names
    ids, reg, _devices = before_after
    before, after = ids[case]
    if before == after:
        return
    assert _padspan_id_for(reg, _saved_names(reg), before) == after, f"{case}: its entities are not moved to its new ID"


def test_every_saved_device_keeps_its_label(before_after):
    """A label reaches the objects of the device a key resolves to: each saved device's own keys still find it."""
    _ids, reg, devices = before_after
    for pid, d in devices.items():
        for ident in d["identities"]:
            found = reg.resolve(ident["value"])
            assert found == pid and reg.get(found).get("label") == d["label"], "a saved device's label no longer applies"


def test_the_vendored_copy_is_what_0_38_375_shipped():
    """Its own fingerprint: the copy is that release's file, changed by nobody since (git show a651d74eb:...)."""
    import hashlib
    raw = (ROOT / "tests" / "upgrade" / "device_registry_0_38_375.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == SHIPPED_SHA256
