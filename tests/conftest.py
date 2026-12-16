"""Fixtures: a fake radiator valve and a configured TVR thermostat."""
from __future__ import annotations

from datetime import timedelta
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _make_importable() -> None:
    """Expose the repository root as custom_components.tvr_thermostat.

    The integration lives at the root of this repository (it is copied to Home
    Assistant as it is), so the tests get a custom_components folder outside the
    repository whose tvr_thermostat entry links back to the root.
    """
    digest = hashlib.sha1(str(ROOT).encode()).hexdigest()[:8]
    base = Path(tempfile.gettempdir()) / f"tvr_thermostat_tests_{digest}"
    package = base / "custom_components"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text('"""Custom integrations (test shim)."""\n')
    link = package / "tvr_thermostat"
    if os.path.lexists(link) and not link.exists():
        os.rmdir(link)  # a dangling junction
    if not os.path.lexists(link):
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(ROOT), str(link))
        else:
            link.symlink_to(ROOT, target_is_directory=True)
    sys.path.insert(0, str(base))


_make_importable()

import pytest  # noqa: E402

from homeassistant.components.climate import (  # noqa: E402
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import UnitOfTemperature  # noqa: E402
from homeassistant.core import Context, HomeAssistant  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    MockConfigEntry,
    async_fire_time_changed,
    setup_test_component_platform,
)

from custom_components.tvr_thermostat import climate as tvr_climate  # noqa: E402
from custom_components.tvr_thermostat.const import DOMAIN  # noqa: E402

if not hasattr(ClimateEntity, "native_target_temperature"):
    # The newest test harness still runs a Home Assistant from before climate entities
    # moved to native_* temperatures (2026.12); map them the old way, for tests only.
    _TVR = tvr_climate.TVRThermostat
    _TVR._attr_temperature_unit = property(lambda self: self._attr_native_temperature_unit)
    _TVR.current_temperature = property(lambda self: self.native_current_temperature)
    _TVR.target_temperature = property(lambda self: self.native_target_temperature)

pytest_plugins = "pytest_homeassistant_custom_component"

if sys.platform == "win32":
    # Windows event loops wake themselves through a loopback socket pair,
    # which the harness's socket guard would block. Tests still make no network calls.
    import pytest_socket

    pytest_socket.disable_socket = lambda *args, **kwargs: None

THERMOSTAT = "climate.living_room"
VALVE = "climate.valve"
ROOM = "sensor.room"
WINDOWS = "binary_sensor.windows"
PRESENCE = "binary_sensor.presence"
DEMAND = "binary_sensor.heating_demand"
PAUSED_PRESENCE = "binary_sensor.living_room_paused_by_presence"
PAUSED_WINDOW = "binary_sensor.living_room_paused_by_window"

CONFIG: dict[str, Any] = {
    "name": "Living Room",
    "heater": VALVE,
    "target_sensor": ROOM,
    "windows_sensor": WINDOWS,
    "presence_sensor": PRESENCE,
    "away_delay": {"hours": 0, "minutes": 0, "seconds": 10},
    "home_delay": {"hours": 0, "minutes": 0, "seconds": 5},
    "heating_demand_sensor": DEMAND,
    "min_temp": 7.0,
    "max_temp": 30.0,
    "cold_tolerance": 0.3,
    "hot_tolerance": 0.3,
    "ac_mode": False,
    "away_temp": 16.0,
    "comfort_temp": 21.0,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    """The fixed waits of the thermostat (valve close, window) take no time in tests."""
    monkeypatch.setattr(tvr_climate, "VALVE_CLOSE_DELAY", 0)
    monkeypatch.setattr(tvr_climate, "WINDOW_OPEN_DELAY", 0)
    monkeypatch.setattr(tvr_climate, "WINDOW_CLOSE_DELAY", 0)


class FakeValve(ClimateEntity):
    """Thermostatic radiator valve that records every command."""

    _attr_name = "Valve"
    _attr_should_poll = False
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_min_temp = 5
    _attr_max_temp = 35
    _attr_target_temperature_step = 0.5
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self) -> None:
        self._attr_hvac_mode = HVACMode.OFF
        self._attr_target_temperature = 20

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        self._attr_target_temperature = kwargs["temperature"]
        self.async_write_ha_state()


class Home:
    """The thermostat under test, its valve and the house around it."""

    def __init__(self, hass: HomeAssistant, freezer, person: Context) -> None:
        self.hass = hass
        self.freezer = freezer
        # A change from the app: it carries the user who made it
        self.person = person

    def set(self, entity_id: str, state: Any) -> None:
        self.hass.states.async_set(entity_id, str(state))

    async def settle(self) -> None:
        await self.hass.async_block_till_done()

    async def wait(self, **delta: float) -> None:
        """Let time pass, firing timers on the way."""
        total = timedelta(**delta)
        step = timedelta(seconds=1)
        while total > timedelta(0):
            tick = min(step, total)
            self.freezer.tick(tick)
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.hass.async_block_till_done()
            total -= tick

    async def call(self, service: str, context: Context | None = None, **data: Any) -> None:
        """Call a thermostat service; without a context it comes from an automation."""
        await self.hass.services.async_call(
            "climate", service, {"entity_id": THERMOSTAT, **data}, blocking=True, context=context
        )
        await self.settle()

    async def heat(self, target: float) -> None:
        """What a schedule does: heat mode and a target, as two calls without a user."""
        await self.call("set_hvac_mode", hvac_mode="heat")
        await self.call("set_temperature", temperature=target)

    async def leave(self) -> None:
        self.set(PRESENCE, "off")
        await self.wait(seconds=11)

    async def come_home(self) -> None:
        self.set(PRESENCE, "on")
        await self.wait(seconds=6)

    @property
    def state(self):
        return self.hass.states.get(THERMOSTAT)

    @property
    def away(self) -> bool:
        return self.state.attributes["away"]

    @property
    def target(self) -> float:
        return self.state.attributes["temperature"]

    @property
    def action(self) -> str:
        return self.state.attributes["hvac_action"]

    @property
    def valve(self) -> str:
        return self.hass.states.get(VALVE).state


async def make_home(
    hass: HomeAssistant,
    freezer,
    person: Context,
    *,
    room: float = 19.0,
    presence: str = "on",
    **overrides: Any,
) -> Home:
    setup_test_component_platform(hass, "climate", [FakeValve()])
    assert await async_setup_component(hass, "climate", {"climate": {"platform": "test"}})
    await hass.async_block_till_done()

    hass.states.async_set(ROOM, str(room))
    hass.states.async_set(WINDOWS, "off")
    hass.states.async_set(PRESENCE, presence)
    hass.states.async_set(DEMAND, "on")

    config = {k: v for k, v in {**CONFIG, **overrides}.items() if v is not None}
    entry = MockConfigEntry(domain=DOMAIN, data=config, unique_id="living_room")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return Home(hass, freezer, person)


@pytest.fixture
def person(hass_admin_user) -> Context:
    return Context(user_id=hass_admin_user.id)


@pytest.fixture
async def home(hass: HomeAssistant, freezer, person: Context) -> Home:
    """Somebody present, room at 19 °C, heating to 21 °C as a schedule set it."""
    home = await make_home(hass, freezer, person)
    await home.heat(21)
    return home
