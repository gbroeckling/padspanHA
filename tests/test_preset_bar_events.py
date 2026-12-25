# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The preset bars' opt-in counts (review 2026-12-24, A1 and B3): a Whole house Set that found no light or fan to
remember, and a press the server or Home Assistant refused, by its button. So real houses show whether the fix of the
empty Set holds. A closed list, the same words the bar sends (views/lights_map.js barRefused), and a line each in the
summary. The bars' behaviour itself runs in tests/test_lights_panel_lifecycle.py (presetBars)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_LM = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "lights_map.js").read_text(encoding="utf-8")


def test_the_counts_are_the_words_the_bar_sends_and_no_more():
    sent = set(re.findall(r'barRefused\(\w+, "(\w+)"', _LM))
    assert sent == set(T.PRESET_BAR_REFUSED), sent
    assert 'sceneCount("preset_bar:set_empty")' in _LM
    assert "sceneCount(`preset_bar:refused:${what}`)" in _LM
    assert T.PRESET_BAR_EVENTS == {"preset_bar:set_empty"} | {f"preset_bar:refused:{w}" for w in sent}
    assert all(T.event_allowed(e) for e in T.PRESET_BAR_EVENTS)
    assert not T.event_allowed("preset_bar:refused:Evening") and not T.event_allowed("preset_bar:set")
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60",
                        "usage": {w: 1 for w in T.PRESET_BAR_EVENTS}})


def test_the_summary_names_each_count():
    spec = importlib.util.spec_from_file_location("telemetry_summary", _ROOT / "server" / "telemetry_summary.py")
    summ = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summ)
    assert {k for k, _name in summ._PRESET_BAR} == T.PRESET_BAR_EVENTS
    lines = summ.preset_bar_section([
        {"install_id": "a", "usage": {"preset_bar:set_empty": 2, "preset_bar:refused:delete": 1}},
        {"install_id": "b", "usage": {"preset_bar:set_empty": 1}}])
    assert lines[0].startswith("Preset bars")
    assert any("nothing to remember" in ln and ln.split()[-3:] == ["3", "2", "installs"] for ln in lines), lines
    assert any("Delete refused" in ln and ln.split()[-3:] == ["1", "1", "installs"] for ln in lines), lines
    assert summ.preset_bar_section([]) == ["Preset bars: empty Sets and refused presses (events; installs)", "  none reported"]
