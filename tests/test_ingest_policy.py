"""The ingest policy — what becomes an object, and what it costs.

Written against the case that prompted it (issue: a garage keypad rotating its
private address every 1.6 seconds, ~54,000 objects a day) and against the case
it has to survive: a commercial site where nobody can enumerate MACs by hand.
"""

from __future__ import annotations

import pytest

from custom_components.padspan_ha.ingest_policy import (
    ALLOW,
    MASK,
    Identity,
    IngestPolicy,
    Rule,
)

# The identity a fast-rotating iBeacon presents. Everything but `addr` is the
# same on every advertisement; `addr` is different every 1.6 seconds.
KEYPAD_KEY = "ibeacon:e2c56db5-dffb-48d2-b060-d0f5a71096e0:1:7"


def _keypad(addr: str) -> Identity:
    return Identity(addr=addr, key=KEYPAD_KEY,
                    uuid="e2c56db5-dffb-48d2-b060-d0f5a71096e0", name="")


def test_an_empty_policy_masks_nothing():
    policy = IngestPolicy.from_settings({})
    assert policy.active is False
    assert policy.decide(_keypad("AA:BB:CC:DD:EE:FF")) == (ALLOW, "")


def test_a_rotating_device_is_masked_by_its_stable_key_not_its_mac():
    """The point of the whole design.

    The device wears a different MAC every 1.6s, so a MAC-keyed exclusion would
    stop working before the user finished typing it. The stable key does not
    move, so one entry covers every rotation, forever.
    """
    policy = IngestPolicy.from_settings({"excluded_objects": [KEYPAD_KEY]})
    rotations = [f"7A:11:22:33:44:{i:02X}" for i in range(50)]
    assert all(policy.is_masked(_keypad(mac)) for mac in rotations)
    assert policy.masked["excluded by the user"] == 50


def test_masking_is_case_and_whitespace_insensitive():
    """These keys get pasted between installs and typed by hand."""
    policy = IngestPolicy.from_settings({"excluded_objects": ["  " + KEYPAD_KEY.upper() + "  "]})
    assert policy.is_masked(_keypad("AA:BB:CC:DD:EE:01"))


def test_a_whole_uuid_can_be_masked_across_every_major_and_minor():
    """What a site with a hundred identical tags actually needs.

    Enumerating stable keys works for one keypad and not for a floor of
    contractor tags that share a UUID and differ only by minor.
    """
    policy = IngestPolicy.from_settings({
        "ingest_rules": [{
            "action": "mask",
            "reason": "contractor tags",
            "match": {"uuids": ["e2c56db5-dffb-48d2-b060-d0f5a71096e0"]},
        }],
    })
    for minor in range(1, 200):
        ident = Identity(addr="7A:11:22:33:44:55",
                         key=f"ibeacon:e2c56db5-dffb-48d2-b060-d0f5a71096e0:1:{minor}",
                         uuid="e2c56db5-dffb-48d2-b060-d0f5a71096e0")
        assert policy.is_masked(ident)
    assert policy.masked["contractor tags"] == 199


def test_a_vendor_can_be_masked_by_oui():
    policy = IngestPolicy.from_settings({
        "ingest_rules": [{"action": "mask", "reason": "signage",
                          "match": {"ouis": ["48:87:2D"]}}],
    })
    assert policy.is_masked(Identity(addr="48:87:2D:00:11:22"))
    assert not policy.is_masked(Identity(addr="AA:BB:CC:00:11:22"))


def test_an_allow_rule_carves_an_exception_out_of_a_broad_mask():
    """Mask a whole vendor except the two tags we actually issued.

    Without this, a broad mask has to be written as an inverted list of
    everything else, which nobody maintains correctly.
    """
    policy = IngestPolicy.from_settings({
        "ingest_rules": [
            {"action": "allow", "reason": "our own tags",
             "match": {"addrs": ["48:87:2D:00:00:01"]}},
            {"action": "mask", "reason": "that vendor",
             "match": {"ouis": ["48:87:2D"]}},
        ],
    })
    assert not policy.is_masked(Identity(addr="48:87:2D:00:00:01"))
    assert policy.is_masked(Identity(addr="48:87:2D:99:99:99"))


def test_a_rule_that_matches_nothing_is_refused():
    """An empty match must not become "match everything".

    This setting gets copied between sites. A rule with no criteria that
    silently masked the whole building would be discovered weeks later.
    """
    policy = IngestPolicy.from_settings({
        "ingest_rules": [{"action": "mask", "reason": "oops", "match": {}}],
    })
    assert policy.rules == []
    assert not policy.is_masked(_keypad("AA:BB:CC:DD:EE:FF"))
    assert Rule(action=MASK, reason="empty").matches(_keypad("AA:BB:CC:DD:EE:FF")) is False


def test_malformed_rules_are_survived_not_raised():
    """Settings can be hand-edited, and ingest must never be the thing that dies."""
    policy = IngestPolicy.from_settings({
        "excluded_objects": [None, "", "  ", KEYPAD_KEY],
        "ingest_rules": ["nonsense", 42, None, {"match": "not-a-dict"}, {}],
    })
    assert policy.is_masked(_keypad("AA:BB:CC:DD:EE:FF"))
    assert policy.decide(Identity(addr="11:22:33:44:55:66"))[0] == ALLOW


def test_the_oui_of_a_random_address_never_masks_on_its_own():
    """A resolvable private address has random top bits.

    Its "OUI" is not a vendor, so an OUI rule must only fire when someone has
    explicitly asked for that prefix — never as a side effect of another rule.
    """
    policy = IngestPolicy.from_settings({"excluded_objects": [KEYPAD_KEY]})
    other = Identity(addr="7A:11:22:33:44:55", key="ibeacon:other:1:1")
    assert not policy.is_masked(other)


def test_diagnostics_say_what_was_hidden_and_why():
    """A silent filter is indistinguishable from a bug."""
    policy = IngestPolicy.from_settings({
        "excluded_objects": [KEYPAD_KEY],
        "ingest_rules": [{"action": "mask", "reason": "signage",
                          "match": {"ouis": ["48:87:2D"]}}],
    })
    for i in range(5):
        policy.is_masked(_keypad(f"7A:00:00:00:00:{i:02X}"))
    for i in range(3):
        policy.is_masked(Identity(addr=f"48:87:2D:00:00:{i:02X}"))
    diag = policy.diagnostics()
    assert diag["rules"] == 2
    assert diag["masked_total"] == 8
    assert diag["masked_by_reason"]["excluded by the user"] == 5
    assert diag["masked_by_reason"]["signage"] == 3


def test_the_saving_is_the_whole_point():
    """One device at a 1.6s rotation, over a day, masked by one entry."""
    policy = IngestPolicy.from_settings({"excluded_objects": [KEYPAD_KEY]})
    per_day = int(86400 / 1.6)
    masked = sum(1 for i in range(per_day) if policy.is_masked(_keypad(f"7A:{i % 256:02X}:00:00:00:01")))
    assert masked == per_day == 54000


def test_a_key_may_be_written_as_the_address_or_any_key_the_device_is_listed_under():
    """An entry copied from the object list hides the object it came from: a
    plain device's address (any case), its "ble:" key, one beacon of a pack."""
    plain = Identity(addr="C4:00:00:00:00:81")
    for entry in ("C4:00:00:00:00:81", "c4:00:00:00:00:81", "ble:C4:00:00:00:00:81"):
        assert IngestPolicy.from_settings({"excluded_objects": [entry]}).is_masked(plain), entry
    assert not IngestPolicy.from_settings({"excluded_objects": ["C4:00:00:00:00:82"]}).is_masked(plain)

    one_of_a_pack = Identity(addr="C4:00:00:00:00:41", key=KEYPAD_KEY, also=(KEYPAD_KEY + ":C4:00:00:00:00:41",))
    its_twin = Identity(addr="C4:00:00:00:00:42", key=KEYPAD_KEY, also=(KEYPAD_KEY + ":C4:00:00:00:00:42",))
    policy = IngestPolicy.from_settings({"excluded_objects": [KEYPAD_KEY + ":C4:00:00:00:00:41"]})
    assert policy.is_masked(one_of_a_pack) and not policy.is_masked(its_twin)


def test_a_device_met_twice_in_one_poll_can_be_asked_about_without_counting_it_again():
    policy = IngestPolicy.from_settings({"excluded_objects": [KEYPAD_KEY]})
    assert policy.is_masked(_keypad("7A:00:00:00:00:01"))
    assert policy.is_masked(_keypad("7A:00:00:00:00:01"), count=False)
    assert policy.diagnostics()["masked_total"] == 1


def test_the_quick_test_says_exactly_whether_a_rule_decides():
    """could_match() is asked before any rule is tried, and for every row of
    the object history: it must say yes exactly when some rule matches."""
    uuid = "e2c56db5-dffb-48d2-b060-d0f5a71096e0"
    policies = [IngestPolicy.from_settings(s) for s in (
        {},
        {"excluded_objects": [KEYPAD_KEY]},
        {"excluded_objects": ["c4:00:00:00:00:81", "ble:C4:00:00:00:00:82", KEYPAD_KEY + ":C4:00:00:00:00:41"]},
        {"ingest_rules": [{"match": {"uuids": [uuid]}}]},
        {"ingest_rules": [{"match": {"ouis": ["48:87:2D"]}}]},
        {"ingest_rules": [{"match": {"addrs": ["AA:BB:CC:00:11:22"]}}]},
        {"ingest_rules": [{"action": "allow", "match": {"keys": ["entity:sensor.x"]}},
                          {"match": {"ouis": ["C4:00:00"], "uuids": [uuid]}}]},
        {"ingest_rules": [{"match": {"names": ["sd:0xfef1"]}}]},
    )]
    identities = [
        Identity(), _keypad("7A:11:22:33:44:55"), Identity(key=KEYPAD_KEY.upper()),
        Identity(addr="C4:00:00:00:00:81"), Identity(addr="c4:00:00:00:00:82"), Identity(addr="C4:00:00:00:00:83"),
        Identity(addr="C4:00:00:00:00:41", key="ibeacon:other:1:1", also=(KEYPAD_KEY + ":C4:00:00:00:00:41",)),
        Identity(addr="48:87:2D:00:00:01"), Identity(addr="48:87"), Identity(addr="AA:BB:CC:00:11:22"),
        Identity(key="ibeacon:other:1:1", uuid=uuid.upper()), Identity(key="entity:sensor.x"),
        Identity(addr="C4:00:00:00:00:21", key="entity:sensor.x"), Identity(key="irk:00ff", also=("", "ble:x")),
        Identity(addr="06:24:82:96:2B:C0", name="sd:0xfef1"), Identity(addr="06:24:82:96:2B:C1", name=" SD:0XFEF1 "),
        Identity(addr="06:24:82:96:2B:C2", name="sd:0xfcf1"),
    ]
    for policy in policies:
        for ident in identities:
            assert policy.could_match(ident.addr, (ident.key, *ident.also), ident.uuid, ident.name) \
                == any(rule.matches(ident) for rule in policy.rules), (policy.rules, ident)


# One name ESPresense gave a service's adverts, on every passer-by's
# non-resolvable private address (#91): key, address and OUI all rotate.
BUCKET = "sd:0xfef1"


def _passer_by(i: int, name: str = BUCKET) -> Identity:
    addr = "%02X:24:82:96:2B:%02X" % ((i % 0x40) | 0x02, i & 0xFF)
    return Identity(addr=addr, key="", name=name)


def test_a_device_with_nothing_lasting_but_its_name_is_masked_by_the_name():
    policy = IngestPolicy.from_settings({"ingest_rules": [
        {"reason": "fef1 crowd", "match": {"names": [BUCKET]}}]})
    assert policy.active
    assert all(policy.is_masked(_passer_by(i)) for i in range(200))
    assert policy.masked == {"fef1 crowd": 200}
    # Exactly that name, in any case and with spaces around it: not another
    # service's name, nor a device with no name at all.
    assert policy.is_masked(_passer_by(1, " SD:0XFEF1 "))
    assert not policy.is_masked(_passer_by(1, "sd:0xfcf1"))
    assert not policy.is_masked(_passer_by(1, ""))
    assert not policy.is_masked(_passer_by(1, "sd:0xfef1 2"))


def test_a_name_rule_alone_is_a_rule_and_an_allow_still_wins_first():
    assert len(IngestPolicy.from_settings({"ingest_rules": [{"match": {"names": [BUCKET]}}]}).rules) == 1
    assert IngestPolicy.from_settings({"ingest_rules": [{"match": {"names": ["", "  "]}}]}).rules == []
    policy = IngestPolicy.from_settings({"ingest_rules": [
        {"action": "allow", "match": {"addrs": [_passer_by(7).addr]}},
        {"match": {"names": [BUCKET]}}]})
    assert not policy.is_masked(_passer_by(7))
    assert policy.is_masked(_passer_by(8))
