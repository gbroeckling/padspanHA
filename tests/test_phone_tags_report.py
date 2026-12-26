# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Old phone tags in the opt-in usage report (env.phone_tags_removed, env.phone_tag_waiting, from
ws_common.phone_keys_stats): bands, each only above 0, held to the vocabulary; the phone-key rule's other counts are not
sent; nothing goes with the report off; the reader counts installs by channel and never reads an older report's
missing key as 0; Install Base names both."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_telemetry import _hass

_ROOT = Path(__file__).resolve().parents[1]
_NOT_SENT = ("keys_hidden_member", "keys_member_refused", "panel_members")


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


@pytest.mark.parametrize("n,band", [(1, "1_2"), (2, "1_2"), (4, "3_5"), (9, "6_10"), (40, "gt10")])
def test_each_is_sent_as_its_band_and_accepted(n, band):
    p = T.build_payload(_with(removed=n, waiting=n, others=7))
    assert p["env"]["phone_tags_removed"] == band and p["env"]["phone_tag_waiting"] == band
    T.assert_shareable(p)
    text = str(p)
    assert not any(k in text for k in _NOT_SENT)


def test_nothing_at_nought():
    env = T.build_payload(_with())["env"]
    assert "phone_tags_removed" not in env and "phone_tag_waiting" not in env


@pytest.mark.parametrize("value", [3, "3", "lots", "0", True, "padspan_irk_0123456789abcdef"])
def test_a_made_up_value_is_refused(value):
    for key in ("phone_tags_removed", "phone_tag_waiting"):
        with pytest.raises(ValueError):
            T.assert_shareable({"install_id": "", "env": {key: value}})


def test_with_the_report_off_nothing_goes():
    h = _with(removed=3, waiting=1)
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    assert asyncio.run(T.send_now(h, force=True)) == {"sent": False, "reason": "disabled", "bytes": 0}


def test_a_failing_read_leaves_the_rest_of_the_report(monkeypatch):
    def _boom(_h):
        raise RuntimeError("stats")
    monkeypatch.setattr(C, "phone_keys_stats", _boom)
    p = T.build_payload(_with(removed=3))
    assert "phone_tags_removed" not in p["env"] and p["env"]


def test_the_reader_counts_installs_by_channel_and_an_older_report_is_not_a_nought():
    S = _summary()
    latest = {
        "s1": {"install_id": "s1", "version": "0.38.376", "env": {"channel": "stable", "phone_tag_waiting": "1_2"}},
        "s2": {"install_id": "s2", "version": "0.38.376", "env": {"channel": "stable"}},
        "b1": {"install_id": "b1", "version": "0.38.377", "env": {"channel": "beta", "phone_tags_removed": "3_5",
                                                                  "phone_tag_waiting": "gt10"}},
        "old": {"install_id": "old", "version": "0.38.360", "env": {"phone_tags_removed": "1_2"}},
    }
    # s2 replaced its tags at the update, said in an earlier report of the window (a restart since says nothing).
    reports = list(latest.values()) + [{"install_id": "s2", "version": "0.38.376",
                                        "env": {"channel": "stable", "phone_tags_removed": "1_2"}}]
    lines = S.phone_tags_section(latest, reports)
    assert lines[0].startswith("Old phone tags: 3 installs on a version that says it (stable 2, beta 1)")
    replaced = next(ln for ln in lines if "replaced at the update" in ln)
    assert "2 installs (stable 1, beta 1); 1_2 1, 3_5 1" in replaced
    still = next(ln for ln in lines if "still naming one" in ln)
    assert "2 installs (stable 1, beta 1); 1_2 1, gt10 1" in still
    none = S.phone_tags_section({"old": latest["old"]}, [latest["old"]])
    assert none == ["Old phone tags: 0 installs on a version that says it (stable 0, beta 0)", "  none can say it yet"]
    assert S._PHONE_TAG_BANDS == T.PHONE_TAG_BANDS  # noqa: SLF001
    assert "phone_tags_section(latest, reports)" in (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")


def test_install_base_names_both():
    ib = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    assert "phone_tags_removed: " in ib and "phone_tag_waiting: " in ib
