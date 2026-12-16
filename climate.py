"""Adds support for tvr thermostat units."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import math
from typing import Any

import voluptuous as vol

from homeassistant.components.climate import (
    ATTR_PRESET_MODE,
    PLATFORM_SCHEMA,
    PRESET_ACTIVITY,
    PRESET_AWAY,
    PRESET_BOOST,
    PRESET_COMFORT,
    PRESET_HOME,
    PRESET_NONE,
    PRESET_SLEEP,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    CONF_NAME,
    CONF_UNIQUE_ID,
    EVENT_HOMEASSISTANT_START,
    PRECISION_HALVES,
    PRECISION_TENTHS,
    PRECISION_WHOLE,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    CoreState,
    HomeAssistant,
    State,
    callback,
    Event
)
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.helpers import issue_registry as ir
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    EventStateChangedData,
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.util import dt as dt_util


_LOGGER = logging.getLogger(__name__)

from .const import (
    DOMAIN,
    DEFAULT_TOLERANCE,
    DEFAULT_NAME,
    DEFAULT_HEATING_DEMAND,
    CONF_HEATER,
    CONF_HEATER_SECONDARY,
    CONF_SENSOR,
    CONF_MIN_TEMP,
    CONF_MAX_TEMP,
    CONF_TARGET_TEMP,
    CONF_AC_MODE,
    CONF_MIN_DUR,
    CONF_COLD_TOLERANCE,
    CONF_HOT_TOLERANCE,
    CONF_KEEP_ALIVE,
    CONF_INITIAL_HVAC_MODE,
    CONF_PRECISION,
    CONF_TEMP_STEP,
    CONF_WINDOWS,
    CONF_HEATING_DEMAND,
    CONF_BOOST,
    CONF_PRESENCE,
    CONF_AWAY_DELAY,
    CONF_HOME_DELAY,
    CONF_PRESETS,
    DEFAULT_AWAY_DELAY,
    DEFAULT_HOME_DELAY,
    SIGNAL_BOOST,
)

# Seconds to wait before closing the valves, in case heating is wanted again meanwhile
VALVE_CLOSE_DELAY = 10
# Seconds a window must stay open before heating pauses, and closed before it resumes
WINDOW_OPEN_DELAY = 120
WINDOW_CLOSE_DELAY = 5

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_HEATER): cv.entity_id,
        vol.Optional(CONF_HEATER_SECONDARY, default=''): cv.string,
        vol.Required(CONF_SENSOR): cv.entity_id,
        vol.Optional(CONF_WINDOWS, default=''): cv.string,
        vol.Optional(CONF_HEATING_DEMAND, default=DEFAULT_HEATING_DEMAND): cv.entity_id,
        vol.Optional(CONF_AC_MODE): cv.boolean,
        vol.Optional(CONF_MAX_TEMP): vol.Coerce(float),
        vol.Optional(CONF_MIN_DUR): cv.positive_time_period,
        vol.Optional(CONF_MIN_TEMP): vol.Coerce(float),
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_COLD_TOLERANCE, default=DEFAULT_TOLERANCE): vol.Coerce(float),
        vol.Optional(CONF_HOT_TOLERANCE, default=DEFAULT_TOLERANCE): vol.Coerce(float),
        vol.Optional(CONF_TARGET_TEMP): vol.Coerce(float),
        vol.Optional(CONF_KEEP_ALIVE): cv.positive_time_period,
        vol.Optional(CONF_INITIAL_HVAC_MODE): vol.In(
            [HVACMode.COOL, HVACMode.HEAT, HVACMode.OFF]
        ),
        vol.Optional(CONF_PRECISION): vol.In(
            [PRECISION_TENTHS, PRECISION_HALVES, PRECISION_WHOLE]
        ),
        vol.Optional(CONF_TEMP_STEP): vol.In(
            [PRECISION_TENTHS, PRECISION_HALVES, PRECISION_WHOLE]
        ),
        vol.Optional(CONF_UNIQUE_ID): cv.string,
    }
).extend({vol.Optional(v): vol.Coerce(float) for (k, v) in CONF_PRESETS.items()})


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """YAML is no longer used: hand the entry over to the UI once, then only remind."""
    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data=dict(config)
        )
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        "yaml_import",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="yaml_import",
    )


def _duration(value: dict | None) -> timedelta | None:
    """A duration stored in a config entry; empty or zero means not set."""
    if not value:
        return None
    duration = timedelta(**value)
    return duration if duration.total_seconds() > 0 else None


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up a thermostat from a config entry."""
    config = dict(entry.data)
    if entry.options:
        # Options hold the full editable set, so a cleared optional field stays cleared
        config = {CONF_NAME: entry.data[CONF_NAME], **entry.options}

    initial_hvac_mode = config.get(CONF_INITIAL_HVAC_MODE)
    presets: dict[str, float] = {
        key: float(config[value])
        for key, value in CONF_PRESETS.items()
        if config.get(value) is not None
    }

    unique_id = entry.unique_id or entry.entry_id
    thermostat = TVRThermostat(
                config[CONF_NAME],
                config[CONF_HEATER],
                config.get(CONF_HEATER_SECONDARY) or '',
                config[CONF_SENSOR],
                config.get(CONF_WINDOWS) or '',
                config.get(CONF_HEATING_DEMAND) or DEFAULT_HEATING_DEMAND,
                _number(config.get(CONF_MIN_TEMP)),
                _number(config.get(CONF_MAX_TEMP)),
                _number(config.get(CONF_TARGET_TEMP)),
                config.get(CONF_AC_MODE) or None,
                _duration(config.get(CONF_MIN_DUR)),
                float(config.get(CONF_COLD_TOLERANCE, DEFAULT_TOLERANCE)),
                float(config.get(CONF_HOT_TOLERANCE, DEFAULT_TOLERANCE)),
                _duration(config.get(CONF_KEEP_ALIVE)),
                HVACMode(initial_hvac_mode) if initial_hvac_mode else None,
                presets,
                _number(config.get(CONF_PRECISION)),
                _number(config.get(CONF_TEMP_STEP)),
                hass.config.units.temperature_unit,
                # Imported entries keep the unique id the YAML platform used
                unique_id,
    )
    # One device per thermostat, so the boost switch shows up next to it
    thermostat._attr_device_info = DeviceInfo(
        identifiers={(DOMAIN, unique_id)}, name=config[CONF_NAME]
    )
    if config.get(CONF_BOOST):
        # Boost is offered as a preset, so the thermostat card can show it as a button
        thermostat.enable_boost(unique_id)
    if config.get(CONF_PRESENCE):
        thermostat.enable_presence(
            config[CONF_PRESENCE],
            _duration(config.get(CONF_AWAY_DELAY, DEFAULT_AWAY_DELAY)),
            _duration(config.get(CONF_HOME_DELAY, DEFAULT_HOME_DELAY)),
        )
    async_add_entities([thermostat])


class TVRThermostat(ClimateEntity, RestoreEntity):
    """Representation of a Generic Thermostat device."""

    _attr_should_poll = False
    # Set by enable_boost() when a boost device is configured
    _boost_unique_id: str | None = None
    # Set by enable_presence() when a presence sensor is configured
    _presence_entity_id: str = ''
    _away_delay: timedelta | None = None
    _home_delay: timedelta | None = None

    def __init__(
        self,
        name: str,
        heater_entity_id: str,
        heater_secondary_entity_id: str,
        sensor_entity_id: str,
        windows_entity_id: str,
        heating_demand_entity_id: str,
        min_temp: float | None,
        max_temp: float | None,
        target_temp: float | None,
        ac_mode: bool | None,
        min_cycle_duration: timedelta | None,
        cold_tolerance: float,
        hot_tolerance: float,
        keep_alive: timedelta | None,
        initial_hvac_mode: HVACMode | None,
        presets: dict[str, float],
        precision: float | None,
        target_temperature_step: float | None,
        unit: UnitOfTemperature,
        unique_id: str | None,
    ) -> None:
        """Initialize the thermostat."""
        self.context = None
        self._attr_name = name
        self.heater_entity_id = heater_entity_id
        self.heater_secondary_entity_id = heater_secondary_entity_id
        self.sensor_entity_id = sensor_entity_id
        self.windows_entity_id = windows_entity_id
        self.heating_demand_entity_id = heating_demand_entity_id
        self.ac_mode = ac_mode
        self.min_cycle_duration = min_cycle_duration
        self._cold_tolerance = cold_tolerance
        self._hot_tolerance = hot_tolerance
        self._keep_alive = keep_alive
        self._hvac_mode = initial_hvac_mode
        self._saved_target_temp = target_temp or next(iter(presets.values()), None)
        self._temp_precision = precision
        self._temp_target_temperature_step = target_temperature_step
        if self.ac_mode:
            self._attr_hvac_modes = [HVACMode.COOL, HVACMode.OFF]
        else:
            self._attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
        self._active = False
        # True while this thermostat wants heat (valves open), False otherwise
        self._state: bool = False
        # When _state last changed; used to enforce min_cycle_duration
        self._last_switch_time: datetime | None = None
        self._cur_temp: float | None = None
        self._cur_windows_state: str = "off"
        self._temp_lock = asyncio.Lock()
        self._min_temp = min_temp
        self._max_temp = max_temp
        self._attr_preset_mode = PRESET_NONE
        self._target_temp = target_temp
        self._attr_native_temperature_unit = unit
        self._attr_unique_id = unique_id
        self._attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TURN_OFF | ClimateEntityFeature.TURN_ON
        if len(presets):
            self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE
            self._attr_preset_modes = [PRESET_NONE] + list(presets.keys())
        else:
            self._attr_preset_modes = [PRESET_NONE]
        self._presets = presets
        # Away pause: while nobody is present the room is held at the away preset
        # temperature (or heating is off). What is wanted (_hvac_mode, _target_temp)
        # is kept apart, so schedules may change it meanwhile and the thermostat
        # follows it again when the pause ends.
        self._away = False
        # The pause came from the last state; only a real presence change alters it
        self._away_restored = False
        # Last valid presence the thermostat saw (True = somebody present)
        self._presence_last: bool | None = None
        self._presence_pending: CALLBACK_TYPE | None = None
        self._started = False

    def enable_presence(
        self, entity_id: str, away_delay: timedelta | None, home_delay: timedelta | None
    ) -> None:
        """Pause heating while the presence sensor says nobody is present."""
        self._presence_entity_id = entity_id
        self._away_delay = away_delay
        self._home_delay = home_delay

    def enable_boost(self, unique_id: str) -> None:
        """Offer the boost switch of this thermostat as the preset "boost"."""
        self._boost_unique_id = unique_id
        self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE
        self._attr_preset_modes = [*self._attr_preset_modes, PRESET_BOOST]

    @callback
    def _async_boost_changed(self, is_on: bool) -> None:
        """The boost switch went on or off: show it as the preset."""
        if is_on:
            self._attr_preset_mode = PRESET_BOOST
        elif self._attr_preset_mode == PRESET_BOOST:
            self._attr_preset_mode = PRESET_NONE
        else:
            return
        self.async_write_ha_state()

    async def _async_set_boost(self, turn_on: bool) -> None:
        """Turn the boost switch of this thermostat on or off."""
        switch_id = er.async_get(self.hass).async_get_entity_id(
            "switch", DOMAIN, f"{self._boost_unique_id}_boost"
        )
        if switch_id is None:
            raise HomeAssistantError("The boost switch of this thermostat was not found")
        await self.hass.services.async_call(
            "switch",
            "turn_on" if turn_on else "turn_off",
            {"entity_id": switch_id},
            blocking=True,
        )

    async def async_added_to_hass(self) -> None:
        """Run when entity about to be added."""
        await super().async_added_to_hass()

        if self._boost_unique_id is not None:
            self.async_on_remove(
                async_dispatcher_connect(
                    self.hass,
                    SIGNAL_BOOST.format(self._boost_unique_id),
                    self._async_boost_changed,
                )
            )

        # Add listener
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self.sensor_entity_id], self._async_sensor_changed
            )
        )
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self.heater_entity_id], self._async_switch_changed
            )
        )
        if self.heater_secondary_entity_id !='':
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self.heater_secondary_entity_id], self._async_switch_changed
                )
            )

        if self.windows_entity_id != '':
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self.windows_entity_id], self._async_windows_changed
                )
            )


        if self._presence_entity_id:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._presence_entity_id], self._async_presence_changed
                )
            )
            self.async_on_remove(self._cancel_presence_pending)

        # Always listen for heating activity sensor changes (if present in HA)
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self.heating_demand_entity_id], self._async_heatingActivity_changed
            )
        )

        if self._keep_alive:
            self.async_on_remove(
                async_track_time_interval(
                    self.hass, self._async_control_heating, self._keep_alive
                )
            )

        # Check If we have an old state
        if (old_state := await self.async_get_last_state()) is not None:
            # If we have no initial temperature, restore
            if self._target_temp is None:
                # If we have a previously saved temperature
                if old_state.attributes.get(ATTR_TEMPERATURE) is None:
                    if self.ac_mode:
                        self._target_temp = self.max_temp
                    else:
                        self._target_temp = self.min_temp
                    _LOGGER.warning(
                        "Undefined target temperature, falling back to %s",
                        self._target_temp,
                    )
                else:
                    self._target_temp = float(old_state.attributes[ATTR_TEMPERATURE])
            if (
                self.preset_modes
                and old_state.attributes.get(ATTR_PRESET_MODE) in self.preset_modes
            ):
                self._attr_preset_mode = old_state.attributes.get(ATTR_PRESET_MODE)
            if not self._hvac_mode and old_state.state:
                self._hvac_mode = HVACMode(old_state.state)
            if self._presence_entity_id and isinstance(old_state.attributes.get("away"), bool):
                # Also keeps a pause ended from the app while away
                self._away = old_state.attributes["away"]
                self._away_restored = True

        else:
            # No previous state, try and restore defaults
            if self._target_temp is None:
                if self.ac_mode:
                    self._target_temp = self.max_temp
                else:
                    self._target_temp = self.min_temp
            _LOGGER.warning(
                "No previously saved temperature, setting to %s", self._target_temp
            )

        # Set default state to off
        if not self._hvac_mode:
            self._hvac_mode = HVACMode.OFF

        # After the last state is restored, so the startup sees it
        @callback
        def _async_startup(_: Event | None = None) -> None:
            """Init on startup."""
            sensor_state = self.hass.states.get(self.sensor_entity_id)
            self.context = Context()
            if self._presence_entity_id:
                self._async_init_presence()
            self._started = True
            if sensor_state and sensor_state.state not in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                self._async_update_temp(sensor_state)
            self.async_write_ha_state()
            switch_state = self.hass.states.get(self.heater_entity_id)
            if switch_state and switch_state.state not in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                self.hass.create_task(self._check_switch_initial_state())

        if self.hass.state is CoreState.running:
            _async_startup()
        else:
            self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_START, _async_startup)

    @property
    def precision(self) -> float:
        """Return the precision of the system."""
        if self._temp_precision is not None:
            return self._temp_precision
        return super().precision

    @property
    def target_temperature_step(self) -> float:
        """Return the supported step of target temperature."""
        if self._temp_target_temperature_step is not None:
            return self._temp_target_temperature_step
        # if a target_temperature_step is not defined, fallback to equal the precision
        return self.precision

    @property
    def native_current_temperature(self) -> float | None:
        """Return the sensor temperature."""
        return self._cur_temp

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Tell whether heating is paused because the window is open or nobody is present."""
        attrs: dict[str, Any] = {}
        if self.windows_entity_id != '':
            attrs["window_open"] = self._cur_windows_state == "on"
        if self._presence_entity_id:
            attrs["away"] = self._away
        return attrs or None

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return current operation."""
        return self._hvac_mode

    @property
    def hvac_action(self) -> HVACAction:
        """Return the current running hvac operation if supported.

        Need to be one of CURRENT_HVAC_*.
        """
        if self._hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if not self._is_device_active:
            return HVACAction.IDLE
        if self.ac_mode:
            return HVACAction.COOLING
        return HVACAction.HEATING

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""
        return self._target_temp

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set hvac mode."""
        self._async_person_override()
        if hvac_mode == HVACMode.HEAT:
            self._hvac_mode = HVACMode.HEAT
            await self._async_control_heating(force=True)
        elif hvac_mode == HVACMode.COOL:
            self._hvac_mode = HVACMode.COOL
            await self._async_control_heating(force=True)
        elif hvac_mode == HVACMode.OFF:
            self._hvac_mode = HVACMode.OFF
            if self._is_device_active:
                await self._async_heater_turn_off()
        else:
            _LOGGER.error("Unrecognized hvac mode: %s", hvac_mode)
            return
        # Ensure we update the current operation after changing the mode
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        resumed = self._async_person_override()
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            if resumed:
                await self._async_control_heating(force=True)
                self.async_write_ha_state()
            return
        self._target_temp = temperature
        await self._async_control_heating(force=True)
        self.async_write_ha_state()

    @property
    def min_temp(self) -> float:
        """Return the minimum temperature."""
        if self._min_temp is not None:
            return self._min_temp

        # get default temp from super class
        return super().min_temp

    @property
    def max_temp(self) -> float:
        """Return the maximum temperature."""
        if self._max_temp is not None:
            return self._max_temp

        # Get default temp from super class
        return super().max_temp

    async def _async_sensor_changed(
        self, event: Event[EventStateChangedData]
    ) -> None:
        """Handle temperature changes."""
        new_state = event.data["new_state"]
        if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return

        self._async_update_temp(new_state)
        await self._async_control_heating()
        self.async_write_ha_state()


    async def _async_heatingActivity_changed(
        self, event: Event[EventStateChangedData]
    ) -> None:
        """Handle boiler changes."""
        new_state = event.data["new_state"]
        if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        # Normalize state string and be case-insensitive
        ns = str(new_state.state).lower()
        if ns == STATE_ON and not self._state:
            await self._async_turn_off_valves()

    async def _async_windows_changed(
        self, event: Event[EventStateChangedData]
    ) -> None:
        """Handle temperature changes."""
        new_state = event.data["new_state"]
        if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        # Use case-insensitive comparison and compare state values (not objects)
        ns = str(new_state.state).lower()
        if ns == "on":
            await asyncio.sleep(WINDOW_OPEN_DELAY)
            current = self.hass.states.get(self.windows_entity_id)
            if current is not None and current.state == new_state.state:
                self._async_update_windows(new_state)
                await self._async_control_heating()
                self.async_write_ha_state()
        else:
            await asyncio.sleep(WINDOW_CLOSE_DELAY)
            current = self.hass.states.get(self.windows_entity_id)
            if current is not None and current.state == new_state.state:
                self._async_update_windows(new_state)
                await self._async_control_heating()
                self.async_write_ha_state()

    @callback
    def _async_init_presence(self) -> None:
        """At startup: remember presence as it is now; pause on it only without a last state."""
        state = self.hass.states.get(self._presence_entity_id)
        present = None
        if state is not None and state.state in (STATE_ON, STATE_OFF):
            present = state.state == STATE_ON
        self._presence_last = present
        if not self._away_restored:
            self._away = present is False

    @callback
    def _async_presence_changed(self, event: Event[EventStateChangedData]) -> None:
        """Follow presence only when it changes, after the away or home delay."""
        new_state = event.data["new_state"]
        if (
            not self._started
            or new_state is None
            or new_state.state not in (STATE_ON, STATE_OFF)
        ):
            return
        present = new_state.state == STATE_ON
        if present == self._presence_last:
            # Same as before (e.g. back from unavailable): not a change
            return
        first = self._presence_last is None
        self._presence_last = present
        if first and self._away_restored:
            # Presence was unknown at startup: the restored pause stays as it was
            return
        self._cancel_presence_pending()
        away = not present
        delay = self._away_delay if away else self._home_delay

        async def _async_settled(_now: datetime | None = None) -> None:
            self._presence_pending = None
            await self._async_set_away(away)

        if delay is None:
            self.hass.async_create_task(_async_settled())
        else:
            self._presence_pending = async_call_later(self.hass, delay, _async_settled)

    @callback
    def _cancel_presence_pending(self) -> None:
        if self._presence_pending is not None:
            self._presence_pending()
            self._presence_pending = None

    async def _async_set_away(self, away: bool) -> None:
        if away == self._away:
            return
        self._away = away
        _LOGGER.info(
            "%s: %s", self.entity_id, "nobody present, pausing" if away else "somebody present, resuming"
        )
        await self._async_control_heating(force=True)
        self.async_write_ha_state()

    @callback
    def _async_person_override(self) -> bool:
        """A person's change ends the away pause, so heating can be started remotely.

        Calls from the app, a dashboard, the mobile app or a voice assistant carry the
        user who made them; schedules (Scheduler) and automations carry none, so they
        only change what is wanted after the pause. Returns True if the pause ended.
        """
        if not self._presence_entity_id or self._context is None or self._context.user_id is None:
            return False
        # Also wins over a presence change that is still waiting for its delay
        self._cancel_presence_pending()
        if not self._away:
            return False
        self._away = False
        _LOGGER.info("%s: changed by a person while away, pause ended", self.entity_id)
        return True

    def _regulation_target(self) -> float | None:
        """The temperature to regulate on now; None while paused without an away temperature."""
        if not self._away:
            return self._target_temp
        away_temp = self._presets.get(PRESET_AWAY)
        if away_temp is None or self._target_temp is None:
            return None
        # The pause only ever lowers heating (or raises the cooling target)
        return max(self._target_temp, away_temp) if self.ac_mode else min(self._target_temp, away_temp)


    async def _check_switch_initial_state(self) -> None:
        """Prevent the device from keep running if HVACMode.OFF."""
        if self._hvac_mode == HVACMode.OFF and self._is_device_active:
            _LOGGER.warning(
                (
                    "The climate mode is OFF, but the switch device is ON. Turning off"
                    " device %s"
                ),
                self.heater_entity_id,
            )
            await self._async_heater_turn_off()

    @callback
    def _async_switch_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle heater switch state changes."""
        new_state = event.data["new_state"]
        old_state = event.data["old_state"]
        if new_state is None:
            return
        if old_state is None:
            self.hass.create_task(self._check_switch_initial_state())
        self.async_write_ha_state()

    @callback
    def _async_update_temp(self, state: State) -> None:
        """Update thermostat with latest state from sensor."""
        try:
            cur_temp = float(state.state)
            if not math.isfinite(cur_temp):
                raise ValueError(f"Sensor has illegal state {state.state}")
            self._cur_temp = cur_temp
        except ValueError as ex:
            _LOGGER.error("Unable to update from sensor: %s", ex)

    @callback
    def _async_update_windows(self, state: State) -> None:
        """Update thermostat with latest state from windows sensor."""
        try:
            cur_windows_state = state.state
            self._cur_windows_state = cur_windows_state
        except ValueError as ex:
            _LOGGER.error("Unable to update from sensor: %s", ex)

    async def _async_control_heating(
        self, time: datetime | None = None, force: bool = False
    ) -> None:
        """Check if we need to turn heating on or off."""
        async with self._temp_lock:
            if not self._active and None not in (
                self._cur_temp,
                self._target_temp,
            ):
                self._active = True
                _LOGGER.info(
                    (
                        "Obtained current and target temperature. "
                        "Generic thermostat active. %s, %s"
                    ),
                    self._cur_temp,
                    self._target_temp,
                )

            if not self._active or self._hvac_mode == HVACMode.OFF:
                return

            # If the `force` argument is True, we
            # ignore `min_cycle_duration`.
            # If the `time` argument is not none, we were invoked for
            # keep-alive purposes, and `min_cycle_duration` is irrelevant.
            # The heater is a climate entity (TRV) whose state does not reflect
            # our on/off decision, so we track the last switch time ourselves.
            if (
                not force
                and time is None
                and self.min_cycle_duration
                and self._last_switch_time is not None
                and dt_util.utcnow() - self._last_switch_time < self.min_cycle_duration
            ):
                return

            assert self._cur_temp is not None and self._target_temp is not None
            target = self._regulation_target()
            if target is None:
                # Away pause without an away temperature: heating is off
                too_cold, too_hot = self.ac_mode, not self.ac_mode
            else:
                too_cold = target >= self._cur_temp + self._cold_tolerance
                too_hot = self._cur_temp >= target + self._hot_tolerance
            if (self._cur_windows_state == "on"):
                _LOGGER.info("Turning off heater, windows open %s", self.heater_entity_id)
                await self._async_heater_turn_off()
            else:
                if self._is_device_active:
                    if (self.ac_mode and too_cold) or (not self.ac_mode and too_hot):
                        _LOGGER.info("Turning off heater %s", self.heater_entity_id)
                        await self._async_heater_turn_off()
                    elif time is not None:
                        # The time argument is passed only in keep-alive case
                        _LOGGER.info(
                            "Keep-alive - Turning on heater heater %s",
                            self.heater_entity_id,
                        )
                        await self._async_heater_turn_on()
                elif (self.ac_mode and too_hot) or (not self.ac_mode and too_cold):
                    _LOGGER.info("Turning on heater %s", self.heater_entity_id)
                    await self._async_heater_turn_on()
                elif time is not None:
                    # The time argument is passed only in keep-alive case
                    _LOGGER.info(
                        "Keep-alive - Turning off heater %s", self.heater_entity_id
                    )
                    await self._async_heater_turn_off()

    @property
    def _is_device_active(self) -> bool | None:
        # If the heater entity is missing, return None to indicate unknown
        state1 = self.hass.states.get(self.heater_entity_id)
        if not state1:
            return None

        # Get hvac_action values in a safe, lowercase form
        act1 = str(state1.attributes.get("hvac_action", "")).lower()

        act2 = ""
        if self.heater_secondary_entity_id:
            state2 = self.hass.states.get(self.heater_secondary_entity_id)
            if not state2:
                return None
            act2 = str(state2.attributes.get("hvac_action", "")).lower()

        # Consider the device active if either hvac_action indicates operation
        # or internal state flag `_state` was set by this entity
        return self._state #or any(a in ("heating", "cooling", "on") for a in (act1, act2))

    async def _async_heater_turn_on(self) -> None:
        """Turn heater toggleable device on."""
        if not self._state:
            self._last_switch_time = dt_util.utcnow()
        self._state = True
        self.async_write_ha_state()
        await self.hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": self.heater_entity_id, "temperature": 35},
            blocking=True,
            context=self.context,
        )
        if self.heater_secondary_entity_id != '':
            await self.hass.services.async_call(
                "climate",
                "set_temperature",
                {"entity_id": self.heater_secondary_entity_id, "temperature": 35},
                blocking=True,
                context=self.context,
            )

        await self.hass.services.async_call(
            "climate",
            "set_hvac_mode",
            {"entity_id": self.heater_entity_id, "hvac_mode": "heat"},
            blocking=True,
            context=self.context,
        )

        if self.heater_secondary_entity_id != '':
            await self.hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": self.heater_secondary_entity_id, "hvac_mode": "heat"},
                blocking=True,
                context=self.context,
            )
        

    async def _async_heater_turn_off(self) -> None:
        """Turn heater toggleable device off."""
        if self._state:
            self._last_switch_time = dt_util.utcnow()
        self._state = False
        self.async_write_ha_state()
        await asyncio.sleep(VALVE_CLOSE_DELAY)
        if self._state:
            # Turned back on while we were waiting
            return
        # Close the valves now only if the boiler is running (or its state is
        # unknown); otherwise _async_heatingActivity_changed closes them later.
        heating_demand = self.hass.states.get(self.heating_demand_entity_id)
        if (
            heating_demand is None
            or heating_demand.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            or str(heating_demand.state).lower() == STATE_ON
        ):
            await self._async_turn_off_valves()

    async def _async_turn_off_valves(self) -> None:
        """Close the valves of the primary and secondary TRV."""
        await self.hass.services.async_call(
            "climate",
            "set_hvac_mode",
            {"entity_id": self.heater_entity_id, "hvac_mode": "off"},
            blocking=True,
            context=self.context,
        )

        if self.heater_secondary_entity_id != '':
            await self.hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": self.heater_secondary_entity_id, "hvac_mode": "off"},
                blocking=True,
                context=self.context,
            )     

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode."""
        if preset_mode not in (self.preset_modes or []):
            raise ValueError(
                f"Got unsupported preset_mode {preset_mode}. Must be one of"
                f" {self.preset_modes}"
            )
        resumed = self._async_person_override()
        await self._async_apply_preset_mode(preset_mode)
        if resumed:
            # Paths that keep the target (same preset, boost) do not regulate themselves
            await self._async_control_heating(force=True)
            self.async_write_ha_state()

    async def _async_apply_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == self._attr_preset_mode:
            # I don't think we need to call async_write_ha_state if we didn't change the state
            return
        if self._boost_unique_id is not None:
            # Boost does not change the target; the switch reports back and sets the preset
            if preset_mode == PRESET_BOOST:
                await self._async_set_boost(True)
                return
            if self._attr_preset_mode == PRESET_BOOST:
                await self._async_set_boost(False)
                self._attr_preset_mode = PRESET_NONE
                if preset_mode == PRESET_NONE:
                    self.async_write_ha_state()
                    return
        if preset_mode == PRESET_NONE:
            self._attr_preset_mode = PRESET_NONE
            self._target_temp = self._saved_target_temp
            await self._async_control_heating(force=True)
        else:
            if self._attr_preset_mode == PRESET_NONE:
                self._saved_target_temp = self._target_temp
            self._attr_preset_mode = preset_mode
            self._target_temp = self._presets[preset_mode]
            await self._async_control_heating(force=True)

        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)