# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Old phone tags in the opt-in usage report: the tags replaced at the update, a saved usage count made at the start
that replaces them (phone_tags:replaced, telemetry.PHONE_TAGS_EVENTS, only with the report on), and the automations and
scripts still naming an old tag id, read when the report is built (env.phone_tag_waiting, from
ws_common.phone_keys_stats, a band, only above 0, held to the vocabulary); the phone-key rule's other counts are not
sent; the reader counts installs by channel and never reads an older report's missing key as 0; Install Base names
both."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

from custom_components.padspan_ha import tag_integration as TI
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_phone_tag_ids import _Tags
from tests.test_telemetry import _hass

_ROOT = Path(__file__).resolve().parents[1]
_NOT_SENT = ("phone_tags_removed", "keys_hidden_member", "keys_member_refused", "panel_members")
_K = "0123456789abcdef0123456789abcdef"     # made up for the run's tag ids, never printed


def _summary():
    spec = importlib.util.spec_from_file_location("telemetry_summary_phone_tags", _ROOT / "server" / "telemetry_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _with(removed=0, waiting=0, others=0):
    h = _hass()
    st = C._key_stats(h)  # noqa: SLF001
    st.update(phone_tags_removed=removed, phone_tag_waiting=waiting, keys_hidden_member=others, keys_member_refused=others)
    if others:
        st["members"].update({"a", "b"})
    return h


def _counted(h) -> dict:
    return dict(h.data[DOMAIN].get(T._DATA_COUNTERS) or {})  # noqa: SLF001


def _replace(h, monkeypatch):
    monkeypatch.setattr(TI, "is_old_key_tag", lambda hass, tag_id: str(tag_id).startswith("padspan_irk_"))
    h.data["tag"] = _Tags([f"padspan_irk_{_K}", f"padspan_irk_{_K[::-1]}", "kitchen_nfc"])
    return asyncio.run(TI.remove_key_tags(h))


def test_the_tags_replaced_are_counted_once_at_the_start_that_replaces_them(monkeypatch):
    h = _hass()
    assert _replace(h, monkeypatch) == 2
    assert _counted(h).get("phone_tags:replaced") == 2
    assert asyncio.run(TI.remove_key_tags(h)) == 0            # the next start finds none: no more
    p = T.build_payload(h)
    assert p["usage"]["phone_tags:replaced"] == 2 and "phone_tags_removed" not in p["env"]
    T.assert_shareable(p)


def test_with_the_report_off_nothing_is_kept_or_sent(monkeypatch):
    h = _with(waiting=1)
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    assert _replace(h, monkeypatch) == 2
    assert T._DATA_COUNTERS not in h.data[DOMAIN]  # noqa: SLF001
    assert asyncio.run(T.send_now(h, force=True)) == {"sent": False, "reason": "disabled", "bytes": 0}


def test_a_failing_count_never_stops_the_removal(monkeypatch):
    def _boom(*_a, **_k):
        raise RuntimeError("count")
    monkeypatch.setattr(T, "bump", _boom)
    h = _hass()
    assert _replace(h, monkeypatch) == 2 and h.data["tag"].async_items() == [{"id": "kitchen_nfc"}]


@pytest.mark.parametrize("n,band", [(1, "1_2"), (2, "1_2"), (4, "3_5"), (9, "6_10"), (40, "gt10")])
def test_the_automations_waiting_are_sent_as_their_band_and_accepted(n, band):
    p = T.build_payload(_with(removed=n, waiting=n, others=7))
    assert p["env"]["phone_tag_waiting"] == band
    T.assert_shareable(p)
    assert not any(k in str(p) for k in _NOT_SENT)


def test_nothing_at_nought():
    assert "phone_tag_waiting" not in T.build_payload(_with())["env"]


@pytest.mark.parametrize("value", [3, "3", "lots", "0", True, f"padspan_irk_{_K}"])
def test_a_made_up_value_is_refused(value):
    with pytest.raises(ValueError):
        T.assert_shareable({"install_id": "", "env": {"phone_tag_waiting": value}})


def test_only_its_one_usage_word_is_allowed():
    assert T.event_allowed("phone_tags:replaced")
    assert not T.event_allowed("phone_tags:removed") and not T.event_allowed(f"phone_tags:{_K}")


def test_a_failing_read_leaves_the_rest_of_the_report(monkeypatch):
    def _boom(_h):
        raise RuntimeError("stats")
    monkeypatch.setattr(C, "phone_keys_stats", _boom)
    p = T.build_payload(_with(waiting=3))
    assert "phone_tag_waiting" not in p["env"] and p["env"]


def test_the_reader_counts_installs_by_channel_and_an_older_report_is_not_a_nought():
    S = _summary()
    latest = {
        "s1": {"install_id": "s1", "version": "0.38.376", "env": {"channel": "stable", "phone_tag_waiting": "1_2"}},
        "s2": {"install_id": "s2", "version": "0.38.376", "env": {"channel": "stable"}},
        "b1": {"install_id": "b1", "version": "0.38.377", "env": {"channel": "beta", "phone_tag_waiting": "gt10"},
               "usage": {"phone_tags:replaced": 5}},
        "old": {"install_id": "old", "version": "0.38.360", "env": {}, "usage": {"phone_tags:replaced": 9}},
    }
    # s2 replaced its tags at the update, in an earlier report of the window.
    reports = list(latest.values()) + [{"install_id": "s2", "version": "0.38.376", "env": {"channel": "stable"},
                                        "usage": {"phone_tags:replaced": 2}}]
    lines = S.phone_tags_section(latest, reports)
    assert lines[0].startswith("Old phone tags: 3 installs on a version that says it (stable 2, beta 1)")
    replaced = next(ln for ln in lines if "replaced at the update" in ln)
    assert "7 tags" in replaced and "2 installs (stable 1, beta 1)" in replaced
    still = next(ln for ln in lines if "still naming one" in ln)
    assert "2 installs (stable 1, beta 1); 1_2 1, gt10 1" in still
    none = S.phone_tags_section({"old": latest["old"]}, [latest["old"]])
    assert none == ["Old phone tags: 0 installs on a version that says it (stable 0, beta 0)", "  none can say it yet"]
    assert S._PHONE_TAG_BANDS == T.PHONE_TAG_BANDS and {S._PHONE_TAGS_REPLACED} == T.PHONE_TAGS_EVENTS  # noqa: SLF001
    assert "phone_tags_section(latest, reports)" in (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")


def test_install_base_names_both():
    ib = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    assert '"phone_tags:replaced":' in ib and "phone_tag_waiting: " in ib
