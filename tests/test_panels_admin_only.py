# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""PadSpan HA and the Atlas in the sidebar for administrators only (#114).

Off by default, so every home is as it was. On, both panels are registered with
Home Assistant's own require_admin, which neither lists them for anyone else nor
opens them at their address. Only an administrator changes it, whatever Enhanced
security says, and the sidebar follows at once.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import panel
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests.test_conversion import _fake_panel_custom, _load
from tests.test_telemetry import _hass


def _conn(admin: bool) -> MagicMock:
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin)
    return conn


async def _registered(monkeypatch, settings: dict) -> list[dict]:
    calls = _fake_panel_custom(monkeypatch)
    store, _, _ = await _load({"atlas_default_v1_applied": True, **settings})
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: store}}
    await panel.async_setup_panel(hass)
    return calls


def test_everyone_sees_padspan_unless_someone_says_otherwise() -> None:
    assert DEFAULT_SETTINGS["panels_admin_only"] is False


@pytest.mark.parametrize("saved,want", [({}, False), ({"panels_admin_only": False}, False), ({"panels_admin_only": True}, True)])
async def test_both_panels_carry_the_choice(monkeypatch, saved, want) -> None:
    calls = await _registered(monkeypatch, {"lights_panel_enabled": True, **saved})
    assert [(c["frontend_url_path"], c["require_admin"]) for c in calls] == [("padspan-ha", want), ("padspan-lights", want),
                                                                            ("padspan-app", want)]


async def test_without_settings_the_panel_still_registers_for_everyone(monkeypatch) -> None:
    """A store that did not load: PadSpan is there as it always was, not locked away."""
    calls = _fake_panel_custom(monkeypatch)
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    await panel.async_setup_panel(hass)
    assert [(c["frontend_url_path"], c["require_admin"]) for c in calls] == [("padspan-ha", False), ("padspan-app", False)]


async def _set(monkeypatch, admin: bool, before: bool, again=None, **msg) -> tuple[dict, MagicMock, AsyncMock]:
    hass = _hass()
    hass.data[DOMAIN][DATA_SETTINGS].data.update(panels_admin_only=before, enhanced_security=False)
    setup = again or AsyncMock()
    monkeypatch.setattr(panel, "async_setup_panel", setup)
    conn = _conn(admin)
    await WS.ws_settings_set(hass, conn, {"id": 1, "type": "padspan_ha/settings_set", **msg})
    return hass.data[DOMAIN][DATA_SETTINGS].data, conn, setup


async def test_switched_the_sidebar_follows_at_once(monkeypatch) -> None:
    data, conn, setup = await _set(monkeypatch, True, False, panels_admin_only=True)
    assert data["panels_admin_only"] is True and not conn.send_error.called
    assert setup.await_count == 1
    data, _, setup = await _set(monkeypatch, True, True, panels_admin_only=False)
    assert data["panels_admin_only"] is False and setup.await_count == 1


async def test_the_panels_are_left_alone_when_nothing_changed(monkeypatch) -> None:
    for msg in ({"panels_admin_only": True}, {"light_theme": True}):
        _, _, setup = await _set(monkeypatch, True, True, **msg)
        assert setup.await_count == 0, msg


async def test_only_an_administrator_chooses_with_enhanced_security_off(monkeypatch) -> None:
    data, conn, setup = await _set(monkeypatch, False, True, panels_admin_only=False, light_theme=True)
    assert data["panels_admin_only"] is True and setup.await_count == 0
    assert conn.send_error.call_args[0][1] == "unauthorized"
    assert not data.get("light_theme"), "a refused message changes nothing"


async def test_a_sidebar_that_cannot_be_changed_keeps_the_choice_and_says_so(monkeypatch, caplog) -> None:
    data, conn, _ = await _set(monkeypatch, True, False, again=AsyncMock(side_effect=RuntimeError("no")), panels_admin_only=True)
    assert data["panels_admin_only"] is True and not conn.send_error.called
    assert "Restart Home Assistant" in caplog.text


def test_the_switch_comes_back_to_its_own_card() -> None:
    """Home Assistant draws the page afresh when its panel changes, so the address must already lead back here
    (panel.js reads view, tab and part). Seen on a real Home Assistant 2026.12.2: without it the press ended on
    another screen."""
    js = (Path(panel.__file__).parent / "www" / "padspan-ha" / "views" / "settings.js").read_text(encoding="utf-8")
    card = js[js.index("// ── Who sees PadSpan (#114)"):js.index("// ── Help improve PadSpan")]
    assert '["tab", "presence"], ["part", "who_sees"]' in card and '"data-focus-part": "who_sees"' in card
    assert card.index("history.replaceState(") < card.index("settingsSet({ panels_admin_only")
