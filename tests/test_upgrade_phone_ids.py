# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every phone's PadSpan ID, and the entity names that follow it, on an upgrade from the last stable (0.38.360) and
from the last beta (0.38.375). PYTEST_DONT_REWRITE

The final review's probe, kept as a test, with a second baseline. Each release's own device_registry.py
(tests/upgrade/device_registry_0_38_<n>.py, exactly as it shipped, fingerprinted: the suite's checkout has no history
to read it from) and this one, each over the device list that release could hold: phones saved under each spelling it
could store (the resolver's irk:<hex>, Follow's IRK:<HEX> through the alert backfill, ESPresense's ble:IRK:<HEX>), one
saved twice, one saved by promotion (its ID the one worked out from its key), and phones never saved. 0.38.360 marked
no saved ID as random; 0.38.375 does.

- A phone's PadSpan ID (what the snapshot's padspan_id, Follow links and, since 0.38.370, its entities and tag id go
  by): the saved device's when its key resolves to one, else the one worked out from the key. The same before and
  after, for every row, from either release.
- Its label entities' unique_id key: 0.38.360 named an irk: key's entities after the key itself, any other after its
  saved PadSpan ID, else its canonical id (its sensor._stable_uid_key, below as it shipped). 0.38.370 named them after
  the PadSpan ID (entity_identity.stable_uid_key) and renames older ones at every start (move_to_padspan_ids). A row
  that differs from 0.38.360 must be one that rename maps to the new name, and must be what 0.38.375 already gives:
  that difference is 0.38.370's, not this branch's. Keys are made up per run and never printed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
K = [os.urandom(16).hex() for _ in range(8)]
# sha256 of each vendored file (LF line ends): git show <release>:custom_components/padspan_ha/device_registry.py
SHIPPED = {
    "0.38.375": ("a651d74eb", "92c559e9f197539e7ad7389bf98d99c76c243746616ba7a586cda2e9e748d5ef"),
    "0.38.360": ("ad61c33e2", "35347538bfe4a7b76ffb26d6374dfeaa0af2d0e817f4fa232a28d8c0eb6303f7"),
}


def _file(release: str) -> Path:
    return ROOT / "tests" / "upgrade" / f"device_registry_{release.replace('.', '_')}.py"


def _old_module(release: str):
    """That release's device_registry.py, loaded beside the current one."""
    name = f"custom_components.padspan_ha._device_registry_{release.replace('.', '_')}"
    spec = importlib.util.spec_from_loader(name, loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "custom_components.padspan_ha"
    sys.modules[name] = mod
    exec(compile(_file(release).read_text(encoding="utf-8"), f"device_registry_{release}.py", "exec"), mod.__dict__)
    return mod


def _worked_out(mod, key: str) -> str:
    """The ID a key's device has unsaved, as that module works it out (0.38.360 had no key_padspan_id)."""
    return mod._ephemeral_padspan_id(mod._normalize_key(key))


def _dev(pid, *values, random=True):
    d = {"padspan_id": pid, "created_at": "2026-12-01T00:00:00+00:00", "label": f"label {pid}", "labeled_at": None,
         "device_type": "unknown", "identities": [{"kind": "irk", "value": v} for v in values], "merged_from": [],
         "meta": {}}
    if random:
        d["random_id"] = True
    return d


def _store(old, release: str):
    U = [k.upper() for k in K]
    random = release != "0.38.360"                 # 0.38.360 wrote no random_id mark
    promoted = _worked_out(old, f"ble:IRK:{U[5]}")
    return {
        "ps_000000000001": _dev("ps_000000000001", f"irk:{K[0]}", random=random),
        "ps_000000000002": _dev("ps_000000000002", f"IRK:{U[1]}", random=random),
        "ps_000000000003": _dev("ps_000000000003", f"ble:IRK:{U[2]}", random=random),
        "ps_000000000004": _dev("ps_000000000004", f"irk:{K[3]}", random=random),
        "ps_000000000005": _dev("ps_000000000005", f"ble:IRK:{U[3]}", random=random),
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


CASES = list(_live())


def _id(mod, reg, key):
    pid = reg.resolve(key)
    return str(pid) if pid and reg.get(pid) else _worked_out(mod, key)


def _reg(mod, devices):
    reg = mod.DeviceRegistry(SimpleNamespace(data={}))
    reg._devices = {pid: {**d, "identities": [dict(i) for i in d["identities"]]} for pid, d in devices.items()}
    reg._rebuild_index()
    return reg


def _uid_0_38_360(reg, key: str, obj: dict) -> str:
    """0.38.360's sensor._stable_uid_key, as it shipped (ad61c33e2, sensor.py lines 228-252)."""
    if key.startswith(("irk:", "ibeacon:", "entity:")):
        return key
    if reg:
        pid = obj.get("padspan_id")
        if pid and reg.get(pid):
            return str(pid)
        rpid = reg.resolve(key)
        if rpid and reg.get(rpid):
            return str(rpid)
    if obj.get("canonical_id"):
        return str(obj["canonical_id"])
    return key


def _uid_now(reg, key: str, obj: dict) -> str:
    from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY, DOMAIN
    from custom_components.padspan_ha.entity_identity import stable_uid_key
    return stable_uid_key(SimpleNamespace(data={DOMAIN: {DATA_DEVICE_REGISTRY: reg}}), key, obj)


@pytest.fixture(scope="module", params=sorted(SHIPPED))
def upgrade(request):
    """{case: (ID before, ID after, uid key before, uid key after, uid key with 0.38.375)} for one baseline."""
    from custom_components.padspan_ha import device_registry as new
    release = request.param
    old, b375 = _old_module(release), _old_module("0.38.375")
    devices = _store(old, release)
    r_old, r_new, r_375 = _reg(old, devices), _reg(new, devices), _reg(b375, devices)
    rows = {}
    for case, key in _live().items():
        before, after = _id(old, r_old, key), _id(new, r_new, key)
        obj_old, obj_new = {"padspan_id": before, "canonical_id": key}, {"padspan_id": after, "canonical_id": key}
        uid_before = _uid_0_38_360(r_old, key, obj_old) if release == "0.38.360" else _uid_now(r_old, key, obj_old)
        rows[case] = (before, after, uid_before, _uid_now(r_new, key, obj_new),
                      _uid_now(r_375, key, {"padspan_id": _id(b375, r_375, key), "canonical_id": key}))
    return release, rows, r_new, devices


@pytest.mark.parametrize("case", CASES)
def test_a_phones_padspan_id_is_what_it_was(upgrade, case):
    release, rows, _reg_new, _devices = upgrade
    before, after = rows[case][:2]
    assert before == after, f"from {release}, {case}: its PadSpan ID changed on the upgrade"


@pytest.mark.parametrize("case", CASES)
def test_its_entities_keep_their_names_or_are_moved_to_them(upgrade, case):
    """Where the unique_id key differs from the baseline's, the rename at start (move_to_padspan_ids, through
    _padspan_id_for over _saved_names) maps the old name to the new one, so no entity is left unprovided; and the new
    one is what 0.38.375 already gives (this branch changes no entity's name)."""
    from custom_components.padspan_ha.entity_identity import _padspan_id_for, _saved_names, uid_safe
    release, rows, reg, _devices = upgrade
    _b, _a, uid_before, uid_after, uid_375 = rows[case]
    assert uid_after == uid_375, f"from {release}, {case}: this branch names its entities differently from 0.38.375"
    if uid_before != uid_after:
        assert _padspan_id_for(reg, _saved_names(reg), uid_safe(uid_before)) == uid_after, \
            f"from {release}, {case}: its entities are not moved to their new name"


def test_every_saved_device_is_still_found_by_its_own_keys_with_its_label(upgrade):
    release, _rows, reg, devices = upgrade
    for pid, d in devices.items():
        for ident in d["identities"]:
            found = reg.resolve(ident["value"])
            assert found == pid and reg.get(found).get("label") == d["label"], \
                f"from {release}: a saved device is no longer found by its own key, or its label no longer applies"


@pytest.mark.parametrize("release", sorted(SHIPPED))
def test_the_vendored_copy_is_what_the_release_shipped(release):
    raw = _file(release).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == SHIPPED[release][1], f"{release}'s copy has been changed"


def rows_table(release: str) -> list[tuple[str, bool, bool, str]]:
    """(case, ID same, entity name same, why it differs) for the report (python -m pytest ... -s prints none)."""
    from custom_components.padspan_ha import device_registry as new
    old, b375 = _old_module(release), _old_module("0.38.375")
    devices = _store(old, release)
    r_old, r_new, r_375 = _reg(old, devices), _reg(new, devices), _reg(b375, devices)
    out = []
    for case, key in _live().items():
        before, after = _id(old, r_old, key), _id(new, r_new, key)
        o_old, o_new = {"padspan_id": before, "canonical_id": key}, {"padspan_id": after, "canonical_id": key}
        ub = _uid_0_38_360(r_old, key, o_old) if release == "0.38.360" else _uid_now(r_old, key, o_old)
        ua = _uid_now(r_new, key, o_new)
        u375 = _uid_now(r_375, key, {"padspan_id": _id(b375, r_375, key), "canonical_id": key})
        why = "" if ub == ua else ("0.38.370 (entities by PadSpan ID), moved at start" if ua == u375 else "THIS BRANCH")
        out.append((case, before == after, ub == ua, why))
    return out
