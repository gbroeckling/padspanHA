# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The iPhone key reader's save with a person, in a real Home Assistant (ws_key_reader.py).

The main suite stands in for Home Assistant's person integration, whose data it keeps in a different shape from one
version to the next (a tuple before 2026.12, PersonData since). Here the real one: a key offered while armed and saved
for a new person makes that person, whose entity is there at once; the tracker, made only once the phone is heard,
goes to that person as Home Assistant adds it (the tracker's own async_added_to_hass, tracker_made), and no other
tracker made then does; and a key saved for a person whose tracker is already there gets it at the Save, every tracker
it had kept.
"""

from __future__ import annotations

from homeassistant.setup import async_setup_component

from custom_components.padspan_ha import ws_key_reader as KR

from .conftest import DOMAIN, call

KEY = "0123456789abcdef0123456789abcdef"      # a made-up IRK
OTHER = "fedcba9876543210fedcba9876543210"


def _trackers(hass, person: str) -> list[str]:
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    entry = er.async_get(hass).async_get(person)
    return list(KR._people(hass).data[entry.unique_id]["device_trackers"])


def _padspan_trackers(hass, entry_id: str) -> dict[str, str]:
    """PadSpan's trackers, each by the name its device was made with: {name: entity_id}."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
    devices = dr.async_get(hass)
    return {devices.async_get(e.device_id).name: e.entity_id
            for e in er.async_entries_for_config_entry(er.async_get(hass), entry_id)
            if e.domain == "device_tracker" and e.device_id}


async def _offer(hass, admin, key: str) -> str:
    armed = await call(admin, {"type": f"{DOMAIN}/key_reader_arm", "minutes": 5})
    assert armed["success"], armed
    offered = await call(admin, {"type": f"{DOMAIN}/irk_offer", "irk_hex": key, "name_hint": "Kim's iPhone",
                                 "source": "iphone_reader", "reader_name": "Hall reader"})
    assert offered["success"], offered
    assert key not in str(offered).lower()
    return offered["result"]["offer_id"]


async def test_a_new_person_is_made_and_gets_the_tracker_once_it_is_made(hass, padspan, admin):
    assert await async_setup_component(hass, "person", {})
    await hass.async_block_till_done()
    assert KR._people(hass) is not None, "Home Assistant's person list, read as this version keeps it"
    await hass.data[DOMAIN]["settings"].async_set(data_mode="live")
    oid = await _offer(hass, admin, KEY)

    saved = await call(admin, {"type": f"{DOMAIN}/irk_offer_save", "offer_id": oid, "name": "Kim's iPhone",
                               "new_person_name": "Kim"})
    assert saved["success"], saved
    res = saved["result"]
    person = res["person_entity_id"]
    assert person and person.startswith("person."), res
    assert "person" not in res["could_not"] and "carries" not in res["could_not"], res
    # The phone is not heard in this house, so its tracker is not made yet: it goes to Kim once it is.
    assert res["tracker"] == "when_heard", res
    await hass.async_block_till_done()
    assert hass.states.get(person) is not None
    assert _trackers(hass, person) == []
    assert hass.data[DOMAIN]["settings"].data[KR.PENDING_TRACKERS] == {f"irk:{KEY}": person}

    # PadSpan hears the phone, and another named one: it makes both trackers (device_tracker.py), and Home Assistant
    # adding each runs its async_added_to_hass, which gives Kim hers and the other to nobody.
    coord = hass.data[DOMAIN]["presence_coordinator"]
    coord.data = {**(coord.data or {}),
                  f"irk:{OTHER}": {"kind": "private_ble", "user_label": "Someone else's phone", "age_s": 1},
                  f"irk:{KEY}": {"kind": "private_ble", "user_label": "Kim's iPhone", "age_s": 1}}
    coord.async_update_listeners()
    await hass.async_block_till_done()
    made = _padspan_trackers(hass, padspan.entry_id)
    assert {"Kim's iPhone", "Someone else's phone"} <= set(made), made
    assert _trackers(hass, person) == [made["Kim's iPhone"]]
    assert hass.data[DOMAIN]["settings"].data[KR.PENDING_TRACKERS] == {}
    assert hass.states.get(person).attributes.get("device_trackers") == [made["Kim's iPhone"]]
    # Who carries what (PadSpan's own) has the key too.
    assert hass.data[DOMAIN]["settings"].data["atlas_3d_carries"] == {person: [f"irk:{KEY}"]}


async def test_a_person_whose_tracker_is_there_gets_it_at_the_save(hass, padspan, admin, monkeypatch):
    assert await async_setup_component(hass, "person", {})
    await hass.async_block_till_done()
    item = await KR._people(hass).async_create_item({"name": "Sam", "device_trackers": ["device_tracker.sams_old"]})
    await hass.async_block_till_done()
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    person = er.async_get(hass).async_get_entity_id("person", "person", item["id"])
    assert person and hass.states.get(person) is not None
    await hass.data[DOMAIN]["settings"].async_set(data_mode="live")
    monkeypatch.setattr(KR, "_tracker_now", lambda h, key: "device_tracker.sams_iphone")
    oid = await _offer(hass, admin, OTHER)

    saved = await call(admin, {"type": f"{DOMAIN}/irk_offer_save", "offer_id": oid, "name": "Sam's iPhone",
                               "person_entity_id": person})
    assert saved["success"], saved
    assert saved["result"]["tracker"] == "added" and saved["result"]["could_not"] == [], saved
    await hass.async_block_till_done()
    assert _trackers(hass, person) == ["device_tracker.sams_old", "device_tracker.sams_iphone"]
