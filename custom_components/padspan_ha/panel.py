# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
PadSpan HA — Panel Registration
=================================
Registers exactly ONE HA sidebar panel (``padspan-ha``).  Internal navigation
between views (Overview, Follow, Maps, etc.) happens inside the panel's JS —
we do NOT register separate panels per view.

The panel's ``module_url`` includes ``BUILD_ID`` as a cache-buster so that
HACS reloads (without full HA restart) always serve the latest JS module.

Optionally registers a second "Lights" panel when ``lights_panel_enabled``
is set in settings.

Always registers the PadSpan iPhone app's page, ``/padspan-app`` (APP_URL_PATH,
2026-12-23): the Atlas alone, full screen (lights_panel.js ``_app``), with no
sidebar entry (no title), so nothing changes in the sidebar of a house that has
no app; reachable on every tier and whether the Atlas page is on or not.
"""


import inspect
import logging
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, VERSION, DATA_PANEL_REGISTERED, DATA_SETTINGS
from .build_info import ASSET_ID, BUILD_ID
from .licence import edition
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

STATIC_URL = "/padspan_ha_static"
ICON_STATIC_URL = "/padspan_ha_int"
ICON_FILES = ("icon.png", "logo.png")
WEB_COMPONENT        = "padspan-ha-app"
LIGHTS_WEB_COMPONENT = "padspan-lights-app"
APP_URL_PATH         = "padspan-app"      # the iPhone app's Atlas (the module's words)

# The static paths registered in this run of Home Assistant. A path cannot be
# taken back, and the files behind it do not change while it runs, so each is
# registered once: the panel is set up again on every reload, and the second
# registration of a path was refused, fell through to the old call and logged
# Home Assistant's "register_static_path is deprecated" (2024.8 to 2025.7).
_STATIC_REGISTERED = "padspan_ha_static_paths"


async def _register_static(hass: HomeAssistant, static_dir: Path, url: str = STATIC_URL) -> None:
    done = hass.data.setdefault(_STATIC_REGISTERED, set())
    if url in done:
        return
    if await _register_static_once(hass, static_dir, url):
        done.add(url)


async def _register_static_once(hass: HomeAssistant, static_dir: Path, url: str) -> bool:
    # Three fallbacks, newest API first: HA has changed how integrations
    # register a static path more than once (StaticPathConfig is the current
    # signature; async_register_static_path and the synchronous
    # register_static_path are what it looked like on older cores). Trying
    # each in turn means this integration keeps working across the HA
    # versions users actually run, instead of pinning to one and breaking on
    # upgrade or downgrade. Silent on failure here on purpose — the only
    # signal that matters is whether ANY of the three worked.
    try:
        from homeassistant.components.http import StaticPathConfig  # type: ignore
        await hass.http.async_register_static_paths(
            [StaticPathConfig(url, str(static_dir), False)]
        )
        return True
    except Exception:
        _quiet_error("panel:static_path_config")
        pass

    try:
        await hass.http.async_register_static_path(url, str(static_dir), False)
        return True
    except Exception:
        _quiet_error("panel:static_path_async")
        pass

    try:
        hass.http.register_static_path(url, str(static_dir), False)
        return True
    except Exception:
        _quiet_error("panel:static_path_legacy")
        _LOGGER.debug("Static register fallback failed (url=%s)", url)
    return False

def _remove_panels(hass: HomeAssistant) -> None:
    """Remove the panels Home Assistant has registered, so they can be refreshed.

    Only the ones it actually has: removing an unknown panel logs "Removing
    unknown panel" on every fresh start (Atlas is often off)."""
    try:
        from homeassistant.components.frontend import async_remove_panel  # type: ignore
        panels = hass.data.get("frontend_panels") or {}   # frontend.DATA_PANELS
        for path in ("padspan-ha", "padspan-lights", APP_URL_PATH):
            if path in panels:
                async_remove_panel(hass, path)
    except Exception:
        _quiet_error("panel:remove_panels")
        pass


async def async_setup_panel(hass: HomeAssistant) -> None:
    hass.data.setdefault(DOMAIN, {})

    # Re-register panels whenever called (clear stale registrations first).
    # This ensures HACS reloads (without full restart) always get the new module_url/BUILD_ID.
    # Asked of Home Assistant's own panel list, not of DATA_PANEL_REGISTERED:
    # a config-entry reload clears that flag (async_unload_entry) while the
    # panel stays registered, so the re-register raised "Overwriting panel
    # padspan-ha" and logged "Panel re-registration failed" on every reload.
    _remove_panels(hass)
    hass.data[DOMAIN][DATA_PANEL_REGISTERED] = False

    await _register_static(hass, Path(__file__).parent / "www")
    # Floor-plan images, for logged-in users only (map_image_view.py)
    # A failure here must not cost the panel itself.
    try:
        from .map_image_view import async_register_map_image_view
        async_register_map_image_view(hass)
    except Exception:
        _LOGGER.exception("Map image view registration failed: floor plans will not show")
    # The integration's two images, at /padspan_ha_int/icon.png and
    # /padspan_ha_int/logo.png. Each is registered as one file (Home Assistant
    # serves a path that is a file at exactly its URL), so nothing else in
    # this folder has a URL.
    for _image in ICON_FILES:
        await _register_static(hass, Path(__file__).parent / _image, url=f"{ICON_STATIC_URL}/{_image}")

    from homeassistant.components import panel_custom

    # What the settings say about both panels, read once.
    _lights_on = _admin_only = False
    try:
        _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if _st and _st.data:
            _lights_on = bool(_st.data.get("lights_panel_enabled", False))
            _admin_only = bool(_st.data.get("panels_admin_only", False))
    except Exception:
        _quiet_error("panel:setup_panel")
        pass

    async def _register_panel(**kwargs: Any) -> None:
        ret = panel_custom.async_register_panel(require_admin=_admin_only, **kwargs)
        if inspect.isawaitable(ret):
            await ret

    await _register_panel(
        hass=hass,
        webcomponent_name=WEB_COMPONENT,
        frontend_url_path="padspan-ha",
        sidebar_title="PadSpan HA",
        # Radar for the presence product, a lamp for the lighting one — the
        # only visible difference in a Bright build besides its name.
        sidebar_icon="mdi:radar" if edition() == "full" else "mdi:lightbulb-on-outline",
        module_url=f"{STATIC_URL}/padspan-ha/panel.js?v={VERSION}&b={ASSET_ID}&cb=full",
        config={
            "title": "PadSpan HA",
            "icon": f"{STATIC_URL}/padspan-ha/assets/padspan-mark.svg",
            "logo": f"{STATIC_URL}/padspan-ha/assets/padspan-logo.svg",
            "version": VERSION,
        },
    )

    # Atlas panel — only register if enabled in settings (on by default since
    # 0.38.85; Settings → UI Structure turns it off)
    if _lights_on:
        await _register_panel(
            hass=hass,
            webcomponent_name=LIGHTS_WEB_COMPONENT,
            frontend_url_path="padspan-lights",
            sidebar_title="Atlas",
            sidebar_icon="mdi:lightbulb-group",
            module_url=f"{STATIC_URL}/padspan-ha/lights_panel.js?v={VERSION}&b={ASSET_ID}",
            config={
                "title": "Atlas",
                "version": VERSION,
            },
        )

    # The iPhone app's Atlas (the module's words): the same page and module, its config saying it is the app's; no title,
    # so no sidebar entry.
    await _register_panel(
        hass=hass,
        webcomponent_name=LIGHTS_WEB_COMPONENT,
        frontend_url_path=APP_URL_PATH,
        module_url=f"{STATIC_URL}/padspan-ha/lights_panel.js?v={VERSION}&b={ASSET_ID}",
        config={
            "title": "Atlas",
            "version": VERSION,
            "app": True,
        },
    )

    hass.data[DOMAIN][DATA_PANEL_REGISTERED] = True
    _LOGGER.info("PadSpan HA panel registered v%s (build %s)", VERSION, BUILD_ID)
