"""Shared pytest fixtures and HA module stubs for PadSpan HA unit tests.

This conftest installs lightweight stubs for the ``homeassistant`` package tree
so that ``custom_components.padspan_ha`` can be imported without a real HA
installation.  The stubs are registered in ``sys.modules`` at *conftest load
time* (i.e. before any test module is collected/imported).
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock

# ---------------------------------------------------------------------------
# 1.  Build a dict of every ``homeassistant.*`` module that is imported
#     (directly or transitively) by the code under test.  Each entry is a
#     fresh ``ModuleType`` so attribute access works like a real module.
# ---------------------------------------------------------------------------

_HA_MODULE_NAMES: list[str] = [
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.device_tracker",
    "homeassistant.components.http",
    "homeassistant.components.http.auth",
    "homeassistant.components.sensor",
    "homeassistant.components.websocket_api",
    "homeassistant.config_entries",
    "homeassistant.core",
    "homeassistant.exceptions",
    "homeassistant.helpers",
    "homeassistant.helpers.aiohttp_client",
    "homeassistant.helpers.area_registry",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.entity_platform",
    "homeassistant.helpers.entity_registry",
    "homeassistant.helpers.start",
    "homeassistant.helpers.storage",
    "homeassistant.helpers.typing",
    "homeassistant.helpers.update_coordinator",
    "homeassistant.helpers.recorder",
    "homeassistant.components.recorder",
    "homeassistant.components.recorder.history",
    "homeassistant.util",
    "homeassistant.util.dt",
]

_ha_mods: dict[str, ModuleType] = {}
for _name in _HA_MODULE_NAMES:
    _ha_mods[_name] = ModuleType(_name)

# ---------------------------------------------------------------------------
# 2.  Populate the stub modules with the specific *names* that the production
#     code imports.  Anything not listed here falls back to MagicMock via
#     ``__getattr__`` on ModuleType (we patch that below).
# ---------------------------------------------------------------------------

# homeassistant.core
_core = _ha_mods["homeassistant.core"]
_core.HomeAssistant = MagicMock  # type: ignore[attr-defined]
_core.ServiceCall = MagicMock    # type: ignore[attr-defined]
_core.State = MagicMock          # type: ignore[attr-defined]
def _callback(fn):
    # As Home Assistant's own: marks fn, which is how its scheduler tells a
    # callback (run on the event loop) from a plain function (run in a worker
    # thread). A test can then check that what is scheduled is a callback.
    try:
        fn._hass_callback = True
    except AttributeError:
        pass
    return fn


_core.callback = _callback   # type: ignore[attr-defined]

# homeassistant.exceptions — what a service raises to tell the caller why (screens.py)
class _HomeAssistantError(Exception):
    pass


_ha_mods["homeassistant.exceptions"].HomeAssistantError = _HomeAssistantError   # type: ignore[attr-defined]

# homeassistant.config_entries
_ce = _ha_mods["homeassistant.config_entries"]
_ce.ConfigEntry = MagicMock  # type: ignore[attr-defined]


class _FakeConfigFlow:
    """Stand-in for config_entries.ConfigFlow."""
    DOMAIN = ""
    VERSION = 1

    def __init_subclass__(cls, domain: str = "", **kw: object) -> None:
        cls.DOMAIN = domain  # type: ignore[attr-defined]


class _FakeOptionsFlow:
    """Stand-in for config_entries.OptionsFlowWithReload."""
    config_entry = MagicMock()

    def add_suggested_values_to_schema(self, schema: Any, options: Any) -> Any:
        return schema


_ce.ConfigFlow = _FakeConfigFlow  # type: ignore[attr-defined]
_ce.OptionsFlowWithReload = _FakeOptionsFlow  # type: ignore[attr-defined]

# homeassistant.components.http — map_image_view.py's base class and signer
class _FakeHomeAssistantView:
    """Stand-in for http.HomeAssistantView (only class attributes are read)."""
    url: str = ""
    name: str = ""
    requires_auth: bool = True


_ha_mods["homeassistant.components.http"].HomeAssistantView = _FakeHomeAssistantView  # type: ignore[attr-defined]
_ha_mods["homeassistant.components.http"].KEY_AUTHENTICATED = "ha_authenticated"  # type: ignore[attr-defined]


def _fake_sign_path(hass: Any, path: str, expiration: Any, *, refresh_token_id: Any = None) -> str:
    # Like the real one, every call returns a different signature (the real
    # one carries its issue time), so a test can tell a reused link from a
    # fresh one.
    _fake_sign_path.calls += 1  # type: ignore[attr-defined]
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}authSig={refresh_token_id}.{_fake_sign_path.calls}"  # type: ignore[attr-defined]


_fake_sign_path.calls = 0  # type: ignore[attr-defined]
_ha_mods["homeassistant.components.http.auth"].async_sign_path = _fake_sign_path  # type: ignore[attr-defined]

# homeassistant.helpers.storage
_ha_mods["homeassistant.helpers.storage"].Store = MagicMock  # type: ignore[attr-defined]

# homeassistant.helpers.typing
_ha_mods["homeassistant.helpers.typing"].ConfigType = dict  # type: ignore[attr-defined]

# homeassistant.helpers.update_coordinator
_uc = _ha_mods["homeassistant.helpers.update_coordinator"]


class _SubscriptableBase:
    """Base class that supports subscript syntax (e.g. Cls[dict[str, Any]])."""
    def __class_getitem__(cls, item: Any) -> type:
        return cls


class _FakeDataUpdateCoordinator(_SubscriptableBase):
    """Stand-in for DataUpdateCoordinator that is subscriptable.

    Accepts the real HA constructor signature so subclasses (e.g.
    PresenceCoordinator) can be built via their REAL ``__init__`` in tests.
    ``hass`` and ``update_interval`` are stored because production code reads
    them (``self.hass.data``, ``self.update_interval.total_seconds()``).
    """

    def __init__(
        self,
        hass: Any = None,
        logger: Any = None,
        *,
        name: str = "",
        update_interval: Any = None,
        **kwargs: Any,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.name = name
        self.update_interval = update_interval
        self.data: Any = None


class _FakeCoordinatorEntity(_SubscriptableBase):
    """Stand-in for CoordinatorEntity that is subscriptable.

    Sets self.coordinator like the real base class — needed the moment any
    subclass's properties read self.coordinator (e.g. device_tracker.py's
    PadSpanDeviceTracker), not just the ones already exercised by tests.
    """

    def __init__(self, coordinator: Any, *args: Any, **kwargs: Any) -> None:
        self.coordinator = coordinator

    def get_initial_entity_options(self) -> Any:
        """Home Assistant's Entity has none of its own."""
        return None


_uc.DataUpdateCoordinator = _FakeDataUpdateCoordinator  # type: ignore[attr-defined]
_uc.UpdateFailed = Exception                             # type: ignore[attr-defined]
_uc.CoordinatorEntity = _FakeCoordinatorEntity           # type: ignore[attr-defined]

# homeassistant.helpers.entity_platform
_ha_mods["homeassistant.helpers.entity_platform"].AddEntitiesCallback = MagicMock  # type: ignore[attr-defined]

# homeassistant.helpers — registries (area, device, entity)
for _reg in ("area_registry", "device_registry", "entity_registry"):
    # These are used as ``helpers.area_registry.async_get(hass)`` etc.
    pass  # MagicMock default __getattr__ handles them

# homeassistant.helpers.start: Home Assistant has started already (a test
# that wants it still starting replaces async_at_started).
def _at_started(hass, at_start_cb):
    at_start_cb(hass)
    return lambda: None


_ha_mods["homeassistant.helpers.start"].async_at_started = _at_started  # type: ignore[attr-defined]

# homeassistant.helpers.aiohttp_client
_ha_mods["homeassistant.helpers.aiohttp_client"].async_get_clientsession = MagicMock  # type: ignore[attr-defined]

# homeassistant.components.device_tracker
_dt = _ha_mods["homeassistant.components.device_tracker"]


class _FakeSourceType:
    """Stand-in for device_tracker.SourceType (a StrEnum in real HA)."""
    GPS = "gps"
    ROUTER = "router"
    BLUETOOTH = "bluetooth"
    BLUETOOTH_LE = "bluetooth_le"


class _FakeTrackerEntity:
    """Stand-in for device_tracker.TrackerEntity (subclassed in device_tracker.py).

    `state` resolves the way HA's does (2026.7.4 and 2026.9.3 alike):
    location_name first, then the zone latitude/longitude fall in. The stub
    has no zones, so any position reads as "home".
    """

    @property
    def location_name(self) -> str | None:
        return None

    @property
    def state(self) -> str | None:
        if self.location_name is not None:
            return self.location_name
        if self.latitude is not None and self.longitude is not None:
            return "home"
        return None


_dt.SourceType = _FakeSourceType      # type: ignore[attr-defined]
_dt.TrackerEntity = _FakeTrackerEntity  # type: ignore[attr-defined]

# homeassistant.components.sensor
_sensor = _ha_mods["homeassistant.components.sensor"]


class _FakeSensorEntity:
    """Stand-in for SensorEntity (subclassed in sensor.py)."""
    pass


_sensor.SensorEntity = _FakeSensorEntity   # type: ignore[attr-defined]
_sensor.SensorStateClass = MagicMock()     # type: ignore[attr-defined]  # an instance: sensor.py reads .MEASUREMENT at import

# homeassistant.components.websocket_api
_ws = _ha_mods["homeassistant.components.websocket_api"]
_ws.async_register_command = MagicMock  # type: ignore[attr-defined]
def _ws_command(schema):
    """Record the command schema on the handler.

    Real HA validates incoming messages against this schema and rejects any
    key it doesn't declare, so the schema is part of the handler's contract —
    keep it reachable from tests instead of discarding it.
    """
    def _decorate(fn):
        fn.ws_schema = schema
        return fn
    return _decorate


_ws.websocket_command = _ws_command  # type: ignore[attr-defined]
_ws.async_response = lambda fn: fn    # type: ignore[attr-defined]
_ws.require_admin = lambda fn: fn     # type: ignore[attr-defined]

# homeassistant.util.slugify — Home Assistant's own, on the library it uses (python-slugify): a notify service
# is named with it ("Zoë's Pixel" -> mobile_app_zoe_s_pixel), and ws_companion matches phones to services by it.
def _ha_slugify(text: str | None, *, separator: str = "_") -> str:
    from slugify import slugify as _unicode_slug  # noqa: PLC0415
    if text == "" or text is None:
        return ""
    slug = _unicode_slug(text, separator=separator)
    return "unknown" if slug == "" else slug


_ha_mods["homeassistant.util"].slugify = _ha_slugify  # type: ignore[attr-defined]

# homeassistant.util.dt
def _fake_utcnow() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)


def _fake_as_local(value: datetime) -> datetime:
    # Real HA converts to hass.config's configured timezone; the stub has
    # no house to be configured, so "local" is UTC's own naive wall-clock
    # here — good enough for anything that only needs a real, consistent
    # datetime object back (vacation_mode.py's day-of-week/time-of-day
    # bucketing), not an actual UTC-offset test.
    return value.replace(tzinfo=None) if value.tzinfo else value


_ha_mods["homeassistant.util.dt"].utcnow = _fake_utcnow  # type: ignore[attr-defined]
_ha_mods["homeassistant.util.dt"].as_local = _fake_as_local  # type: ignore[attr-defined]
_ha_mods["homeassistant.util.dt"].utc_from_timestamp = (  # type: ignore[attr-defined]
    lambda ts: datetime.fromtimestamp(ts, tz=timezone.utc))

# homeassistant.helpers.recorder / homeassistant.components.recorder(.history)
# Default: a healthy recorder with no history for anything (tests override
# get_instance/get_last_state_changes per-scenario via monkeypatch on these
# SAME stub module attributes — production code imports both names locally,
# inside the function, every call, so a monkeypatch here is always seen).
class FakeRecorderInstance:
    def __init__(self, recording: bool = True, backlog: int = 0, migration_in_progress: bool = False) -> None:
        self.recording = recording
        self.backlog = backlog
        self.migration_in_progress = migration_in_progress

    async def async_add_executor_job(self, target, *args):
        return target(*args)


def _default_get_instance(hass):
    return FakeRecorderInstance()


def _default_get_last_state_changes(hass, number_of_states, entity_id):
    return {}


_ha_mods["homeassistant.helpers.recorder"].get_instance = _default_get_instance  # type: ignore[attr-defined]
_ha_mods["homeassistant.components.recorder.history"].get_last_state_changes = _default_get_last_state_changes  # type: ignore[attr-defined]

# ---------------------------------------------------------------------------
# 2.5  Wire each stub submodule onto its parent stub as a real attribute
#      (e.g. homeassistant.components.websocket_api = <that stub>).  Without
#      this, `from homeassistant.components import websocket_api` never finds
#      a real __dict__ entry on the parent and falls through to the fallback
#      __getattr__ below — which hands back an unrelated MagicMock instead of
#      the intended stub, silently turning every websocket_api-decorated
#      handler (and similar) into a MagicMock. Must run before step 3 so the
#      real attribute wins over the fallback.
# ---------------------------------------------------------------------------

for _name, _mod in _ha_mods.items():
    if "." not in _name:
        continue
    _parent_name, _, _leaf = _name.rpartition(".")
    _parent = _ha_mods.get(_parent_name)
    if _parent is not None:
        setattr(_parent, _leaf, _mod)

# ---------------------------------------------------------------------------
# 3.  Make every stub module return a MagicMock for any attribute that was
#     NOT explicitly set above.  This avoids KeyError / AttributeError for
#     names we forgot to list.
# ---------------------------------------------------------------------------

for _mod in _ha_mods.values():
    _original_getattr = getattr(type(_mod), "__getattr__", None)

    def _make_fallback(mod: ModuleType) -> Any:
        def _fallback(name: str) -> Any:
            return MagicMock()
        return _fallback

    _mod.__getattr__ = _make_fallback(_mod)  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 4.  Register all stub modules in sys.modules (only if not already present).
# ---------------------------------------------------------------------------

for _name, _mod in _ha_mods.items():
    sys.modules.setdefault(_name, _mod)


# ---------------------------------------------------------------------------
# 5.  Pytest fixtures
# ---------------------------------------------------------------------------

import pytest  # noqa: E402 — must come after sys.modules patching


# ---------------------------------------------------------------------------
# hass.async_create_task doubles (issue #96)
#
# A double that keeps the coroutine it is handed and never runs it left
# "coroutine ... was never awaited" warnings scattered over the suite, landing
# on whichever test the garbage collector happened to run in. A real missing
# await then hides among them. Doubles hand their coroutine to keep_task; a
# test may still run it, and any it didn't start is closed when the test ends.
# ---------------------------------------------------------------------------
import inspect as _inspect  # noqa: E402

_KEPT_TASKS: list = []


def keep_task(coro, *args, **kwargs):
    """A hass.async_create_task double: keeps the coroutine and returns it."""
    _KEPT_TASKS.append(coro)
    return coro


async def executor_job(func, *args):
    """A hass.async_add_executor_job double that runs `func` where Home
    Assistant does: in the loop's executor, off the event loop (the snapshot
    build's own work runs there, #118)."""
    import asyncio  # noqa: PLC0415
    return await asyncio.get_running_loop().run_in_executor(None, func, *args)


def background_task(coro, name=None, eager_start=True):
    """A hass.async_create_background_task double: a task on the running loop."""
    import asyncio  # noqa: PLC0415
    return asyncio.get_running_loop().create_task(coro, name=name)


@pytest.fixture(autouse=True)
def _close_unstarted_tasks():
    yield
    for coro in _KEPT_TASKS:
        if _inspect.iscoroutine(coro) and _inspect.getcoroutinestate(coro) == _inspect.CORO_CREATED:
            coro.close()
    _KEPT_TASKS.clear()


@pytest.fixture(autouse=True)
def _fresh_quiet_error_counts():
    """The quietly handled error counts (quiet_errors.py) live for the whole
    process: each test starts from none, so no test sees another's. So do the
    log's warning counts the usage report takes (ws_common._RingLogHandler.counts):
    a test's report must not carry what earlier tests in the same worker logged."""
    from custom_components.padspan_ha import quiet_errors
    from custom_components.padspan_ha import ws_common
    quiet_errors.reset()
    if ws_common._log_handler is not None:
        ws_common._log_handler.counts = {}
    yield


# A per-object loop slower than presence_coordinator._LOOP_ON_LOOP_MAX_S moves
# the next loops to the compute worker (#91). On a busy test runner an ordinary
# poll can take that long, and the next one then awaits a MagicMock hass's
# executor ("'MagicMock' object can't be awaited", seen on GitHub's runner).
# So no test depends on how fast the runner is: the limit is never reached
# here. The tests of the move itself (tests/test_slow_cycle.py) set it back.
@pytest.fixture(autouse=True)
def _no_loop_move_on_a_slow_runner(monkeypatch):
    from custom_components.padspan_ha import presence_coordinator
    monkeypatch.setattr(presence_coordinator, "_LOOP_ON_LOOP_MAX_S", float("inf"))
    yield


# The day the licence's moments are read at (licence._clock): before December 1,
# 2026 (const.FREE_BASICS_FROM_TS), so a test reads the same rungs and the same
# add-ons on sale whatever day the suite runs. A test of the moment itself sets
# the clock (tests/test_free_basics_dec1.py) or passes `now`.
LICENCE_TODAY_TS = 1796040000.0  # 2026-11-30T12:00:00Z


@pytest.fixture(autouse=True)
def _licence_clock_before_dec1(monkeypatch):
    from custom_components.padspan_ha import licence
    monkeypatch.setattr(licence, "_clock", lambda: LICENCE_TODAY_TS)
    yield


class MockStore:
    """Minimal stand-in for homeassistant.helpers.storage.Store."""

    def __init__(self) -> None:
        self._data: Any = None

    async def async_load(self) -> Any:
        return self._data

    async def async_save(self, data: Any) -> None:
        self._data = data

    async def async_remove(self) -> None:
        self._data = None


class MockHass:
    """Minimal stand-in for homeassistant.core.HomeAssistant."""

    def __init__(self, tmp_path: Path) -> None:
        self._config_path = tmp_path
        self.config = MagicMock()
        self.config.path = lambda *parts: str(tmp_path.joinpath(*parts))

    async def async_add_executor_job(self, func, *args):
        return func(*args)


@pytest.fixture
def mock_hass(tmp_path: Path) -> MockHass:
    """Return a minimal mock HomeAssistant object backed by *tmp_path*."""
    return MockHass(tmp_path)


@pytest.fixture
def mock_store() -> MockStore:
    """Return a fresh MockStore instance."""
    return MockStore()


def seed_world_gauge(mdl: Any, maps: list) -> dict | None:
    """Seed a test model store's world gauge from these maps.

    R2 stopped measuring the house's metre scale on every read and started
    storing it, so a fixture that wants a world frame has to have one — the
    same way a real install gets one, from
    `ModelStore.async_ensure_world_gauge` at startup or on its first
    measurement. This is that, synchronously and without a store write, for
    fixtures that build `mdl.data` by hand.

    Returns the seed dict (or None), so a test can assert on what was chosen.
    """
    from custom_components.padspan_ha import fabric_truth

    g = fabric_truth.measure_world_gauge(maps, mdl)
    mdl.data["world_gauge"] = (
        {"m_per_unit": g["m_per_unit"], "source_map_id": g["source_map_id"]}
        if g else {"m_per_unit": None, "source_map_id": None}
    )
    return g


async def migration_backup(hass: Any, note: str, store_keys: list) -> str:
    """The auto-backup the migration is handed, for fixtures.

    Step 13 — the one-way placement conversion — deletes what it reads, so it
    refuses to run without a snapshot the same way `bright_import` does. A
    fixture that wants the conversion to happen has to supply one; a fixture
    that omits it is testing the refusal.
    """
    return "bk_test"


def maps_store_with(maps: list) -> Any:
    """A real MapsStore over an in-memory list of maps.

    A MagicMock is not enough any more: the placement conversion writes back
    through `async_update_map`, which is where a stack's placement fields are
    stripped, so a fixture that mocks it out is not exercising the thing that
    makes "one stored placement" true.
    """
    from unittest.mock import AsyncMock as _AM

    from custom_components.padspan_ha.maps_store import MapsStore

    ms = MapsStore.__new__(MapsStore)
    ms.hass = MagicMock()
    ms.store = _AM()
    ms.store.async_save = _AM()
    ms.maps_dir = Path(".")
    ms.data = {"maps": maps}
    return ms

# The built-in name tables. In Home Assistant the first snapshot loads them off
# the event loop; here, once for the whole session, so any test can read a maker.
from custom_components.padspan_ha import device_tables as _device_tables  # noqa: E402

_device_tables.load_tables()
