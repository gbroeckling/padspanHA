"""Tests for the daily update check (version parsing + enable gate)."""

from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.padspan_ha.const import DOMAIN, DATA_SETTINGS
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS, licence_key_hash
from custom_components.padspan_ha.update_check import _enabled, _parse_version


def test_default_enabled() -> None:
    assert DEFAULT_SETTINGS["update_check_enabled"] is True


def test_parse_version() -> None:
    assert _parse_version("0.21.10") == (0, 21, 10)
    assert _parse_version("v1.2.3") == (1, 2, 3)
    assert _parse_version("garbage") is None
    assert _parse_version(None) is None
    assert _parse_version("0.21.10") > _parse_version("0.21.9")
    assert _parse_version("0.22.0") > _parse_version("0.21.10")


def _hass_with(settings: dict) -> MagicMock:
    hass = MagicMock()
    st = MagicMock()
    st.data = settings
    hass.data = {DOMAIN: {DATA_SETTINGS: st}}
    return hass


def test_enabled_gate() -> None:
    assert _enabled(_hass_with({})) is True  # default on
    assert _enabled(_hass_with({"update_check_enabled": False})) is False
    assert _enabled(_hass_with({"update_check_enabled": True})) is True
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    assert _enabled(hass) is True  # store missing → default on


# ── Daily licence recheck: a trial upgraded in place stops reading as a trial ──

import json  # noqa: E402
import sys  # noqa: E402
import types  # noqa: E402
from unittest.mock import AsyncMock  # noqa: E402

import pytest  # noqa: E402

from custom_components.padspan_ha.update_check import _revalidate_license  # noqa: E402


def _server_says(monkeypatch, payload: dict) -> None:
    """The licence server answers `payload` to the call (POST) and to the old
    form it falls back to (GET) when the answer does not confirm the hash."""
    class _Resp:
        status = 200
        headers: dict = {}

        async def text(self):
            return json.dumps(payload)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    session = MagicMock()
    session.get = MagicMock(return_value=_Resp())
    session.post = MagicMock(return_value=_Resp())
    mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
    mod.async_get_clientsession = lambda hass: session
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", mod)
    iid = types.ModuleType("homeassistant.helpers.instance_id")
    iid.async_get = AsyncMock(return_value="m1")
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.instance_id", iid)


@pytest.mark.asyncio
@pytest.mark.parametrize("plan,expect", [("lifetime", False), ("pro", False), ("trial", True)])
async def test_the_recheck_records_whether_the_key_is_a_trial(monkeypatch, plan, expect):
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "license_is_trial": True,
                       "forensics_license_expires": "2026-12-27 00:00:00", "license_tier": "bright"})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": True, "plan": plan, "tier": "pro" if plan != "trial" else "bright",
                               "expires_at": "2099-12-31 00:00:00" if plan == "lifetime" else "2026-12-27 00:00:00"})
    await _revalidate_license(hass)
    if expect:
        assert "license_is_trial" not in (st.async_set.call_args.kwargs if st.async_set.called else {})
    else:
        assert st.async_set.call_args.kwargs["license_is_trial"] is False


@pytest.mark.asyncio
async def test_a_server_that_does_not_name_the_plan_changes_nothing(monkeypatch):
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "license_is_trial": True,
                       "forensics_license_expires": "2026-12-27 00:00:00"})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": True, "expires_at": "2026-12-27 00:00:00"})
    await _revalidate_license(hass)
    assert not st.async_set.called


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", ["2099-12-31 00:00:00", "2027-10-01T00:00:00+00:00", ""])
async def test_a_revoked_key_expires_now_even_with_a_date_ahead(monkeypatch, stored):
    """A revoked annual or lifetime key (its date put in the past, which the
    licence server answers "expired") kept Pro on until the stored date (2099
    for lifetime)."""
    from datetime import datetime, timezone
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": stored})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": False, "status": "expired"})
    await _revalidate_license(hass)
    written = datetime.fromisoformat(st.async_set.call_args.kwargs["forensics_license_expires"])
    assert abs((datetime.now(timezone.utc) - written).total_seconds()) < 60


@pytest.mark.asyncio
async def test_repeated_invalid_answers_never_stretch_the_grace(monkeypatch):
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2026-01-01T00:00:00+00:00",
                       "license_refused_keys": [licence_key_hash("PSPAN-AAAA")]})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": False, "status": "expired"})
    await _revalidate_license(hass)
    assert not st.async_set.called


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["activation_rate", "needs_report"])
async def test_a_paused_or_unreported_home_is_said_and_loses_pro_after_the_grace(monkeypatch, status):
    """A month's pause on new homes, or a third-to-fifth home with its report
    off (a copy of a home among them), is said in Settings, and the owner's
    rule (2026-12-04) treats it as a refusal: the key's end is now, and the
    grace any key gets runs (it kept Pro for good)."""
    from datetime import datetime, timezone
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01T00:00:00+00:00",
                       "license_home_status": ""})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": False, "status": status, "expires_at": "2027-10-01 00:00:00"})
    await _revalidate_license(hass)
    calls = [c.kwargs for c in st.async_set.call_args_list]
    assert calls[0] == {"license_home_status": status}
    written = datetime.fromisoformat(calls[-1]["forensics_license_expires"])
    assert abs((datetime.now(timezone.utc) - written).total_seconds()) < 60


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["activation_limit", "homes_frozen", "removed", "expired", "invalid"])
async def test_other_refusals_still_expire_now(monkeypatch, status):
    # A status the licence server doesn't give ("revoked", none) changes nothing: tests/test_r1_licence.py.
    from datetime import datetime, timezone
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01T00:00:00+00:00"})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": False, "status": status})
    await _revalidate_license(hass)
    written = datetime.fromisoformat(st.async_set.call_args.kwargs["forensics_license_expires"])
    assert abs((datetime.now(timezone.utc) - written).total_seconds()) < 60


# ── The update notice names the store that keeps this copy ────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("store,says", [
    ("marketplace", "Update via the Marketplace."),
    ("hacs", "Update via HACS."),
    ("manual", "installed by hand: update it with padspan_ha.zip from the release."),
    ("unknown", "Update via the Marketplace or HACS."),
])
async def test_the_update_notice_names_the_store_that_keeps_this_copy(monkeypatch, store, says):
    """It said "Update via HACS" on a Marketplace install too. The store is the
    usage report's (report_context.install_store), read from Home Assistant
    alone: no network, and when it can't be read, words that fit both."""
    from custom_components.padspan_ha import report_context, server_http, update_check
    monkeypatch.setattr(server_http, "request", AsyncMock(return_value=(200, json.dumps({"latest_stable": "999.0.0"}))))
    monkeypatch.setattr(report_context, "install_store", lambda hass: store)
    shown = []
    pn = types.ModuleType("homeassistant.components.persistent_notification")
    pn.async_create = lambda hass, message, **kw: shown.append(message)
    monkeypatch.setitem(sys.modules, "homeassistant.components.persistent_notification", pn)
    await update_check._check(_hass_with({}))
    assert len(shown) == 1 and says in shown[0]
    assert store == "hacs" or "HACS." not in shown[0].replace("Marketplace or HACS.", "")


@pytest.mark.asyncio
async def test_a_removed_home_is_said_in_settings_and_expires_as_before(monkeypatch):
    from datetime import datetime, timezone
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01T00:00:00+00:00",
                       "license_home_status": ""})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": False, "status": "removed"})
    await _revalidate_license(hass)
    calls = [c.kwargs for c in st.async_set.call_args_list]
    assert calls[0] == {"license_home_status": "removed"}
    written = datetime.fromisoformat(calls[-1]["forensics_license_expires"])
    assert abs((datetime.now(timezone.utc) - written).total_seconds()) < 60


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["needs_update"])
async def test_a_paused_home_still_takes_a_renewed_date_but_never_an_earlier_one(monkeypatch, status):
    # needs_update (an add-on key newer than this PadSpan) is the one answer that refuses nothing; a paused or
    # unreported home is a refusal since R1 (test_a_paused_or_unreported_home_is_said_and_loses_pro_after_the_grace).
    hass = _hass_with({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01T00:00:00+00:00",
                       "license_home_status": status})
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    _server_says(monkeypatch, {"valid": False, "status": status, "expires_at": "2028-10-01 00:00:00"})
    await _revalidate_license(hass)
    st.async_set.assert_called_once_with(forensics_license_expires="2028-10-01 00:00:00")
    st.async_set.reset_mock()
    _server_says(monkeypatch, {"valid": False, "status": status, "expires_at": "2026-01-01 00:00:00"})
    await _revalidate_license(hass)
    assert not st.async_set.called
