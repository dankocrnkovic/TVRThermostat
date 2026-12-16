"""Boost switch for a TVR thermostat: runs a second heat source until the target is reached."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_TEMPERATURE,
    CONF_NAME,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import EventStateChangedData, async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import BOOST_OFFSET, CONF_BOOST, DOMAIN, SIGNAL_BOOST

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the boost switch if a boost device is configured, otherwise clean it up."""
    config = dict(entry.data)
    if entry.options:
        config = {CONF_NAME: entry.data[CONF_NAME], **entry.options}

    thermostat_unique_id = entry.unique_id or entry.entry_id
    unique_id = f"{thermostat_unique_id}_boost"
    boost_entity_id = config.get(CONF_BOOST)
    registry = er.async_get(hass)

    if not boost_entity_id:
        # Boost device was removed from the options: do not leave a dead switch behind
        if stale := registry.async_get_entity_id("switch", DOMAIN, unique_id):
            registry.async_remove(stale)
        return

    async_add_entities(
        [
            TVRBoostSwitch(
                f"{config[CONF_NAME]} boost",
                unique_id,
                thermostat_unique_id,
                boost_entity_id,
                DeviceInfo(identifiers={(DOMAIN, thermostat_unique_id)}, name=config[CONF_NAME]),
            )
        ]
    )


class TVRBoostSwitch(SwitchEntity, RestoreEntity):
    """Heats with the boost device until the thermostat reaches its target."""

    _attr_should_poll = False
    _attr_icon = "mdi:heat-wave"

    def __init__(self, name, unique_id, thermostat_unique_id, boost_entity_id, device_info) -> None:
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._attr_device_info = device_info
        self._attr_is_on = False
        self._thermostat_unique_id = thermostat_unique_id
        self._thermostat_entity_id: str | None = None
        self._boost_entity_id = boost_entity_id
        self._boost_target: float | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        self._attr_is_on = last_state is not None and last_state.state == STATE_ON

        self._thermostat_entity_id = er.async_get(self.hass).async_get_entity_id(
            "climate", DOMAIN, self._thermostat_unique_id
        )
        if self._thermostat_entity_id is not None:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._thermostat_entity_id], self._async_thermostat_changed
                )
            )
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self._boost_entity_id], self._async_boost_device_changed
            )
        )
        self._async_notify_thermostat()

    def _async_publish(self) -> None:
        """Write the state and let the thermostat show it as its boost preset."""
        self.async_write_ha_state()
        self._async_notify_thermostat()

    def _async_notify_thermostat(self) -> None:
        async_dispatcher_send(
            self.hass, SIGNAL_BOOST.format(self._thermostat_unique_id), bool(self._attr_is_on)
        )

    def _temperatures(self) -> tuple[float | None, float | None]:
        """Target and current temperature of the thermostat this switch belongs to."""
        state = self.hass.states.get(self._thermostat_entity_id) if self._thermostat_entity_id else None
        if state is None:
            return None, None

        def number(key: str) -> float | None:
            try:
                return float(state.attributes.get(key))
            except (TypeError, ValueError):
                return None

        return number(ATTR_TEMPERATURE), number("current_temperature")

    def _boost_temperature(self, target: float) -> float:
        """Thermostat target plus the offset, within what the boost device accepts."""
        temperature = target + BOOST_OFFSET
        state = self.hass.states.get(self._boost_entity_id)
        try:
            temperature = min(temperature, float(state.attributes.get("max_temp")))
        except (AttributeError, TypeError, ValueError):
            pass
        return temperature

    async def _async_call(self, service: str, data: dict[str, Any], required: bool = False) -> None:
        try:
            await self.hass.services.async_call(
                "climate", service, {"entity_id": self._boost_entity_id, **data}, blocking=True
            )
        except Exception as ex:  # noqa: BLE001 - an optional setting must not stop the boost
            if required:
                raise
            _LOGGER.warning("%s: %s on %s failed: %s", self.name, service, self._boost_entity_id, ex)

    async def async_turn_on(self, **kwargs: Any) -> None:
        target, current = self._temperatures()
        if target is None:
            raise HomeAssistantError("The thermostat has no target temperature yet")
        if current is not None and current >= target:
            raise HomeAssistantError("The room is already at the target temperature")
        device = self.hass.states.get(self._boost_entity_id)
        if device is None or device.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            raise HomeAssistantError(f"{self._boost_entity_id} is not available")

        self._boost_target = self._boost_temperature(target)
        await self._async_call("set_hvac_mode", {"hvac_mode": "heat"}, required=True)
        await self._async_call("set_preset_mode", {"preset_mode": "smart"})
        await self._async_call("set_temperature", {"temperature": self._boost_target}, required=True)
        await self._async_call("set_swing_mode", {"swing_mode": "off"})
        await self._async_call("set_fan_mode", {"fan_mode": "auto"})
        self._attr_is_on = True
        self._async_publish()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self._boost_target = None
        self._async_publish()
        await self._async_call("turn_off", {}, required=True)

    async def _async_thermostat_changed(self, event: Event[EventStateChangedData]) -> None:
        """Stop at the target; follow the target if it is changed meanwhile."""
        if not self._attr_is_on:
            return
        target, current = self._temperatures()
        if target is None:
            return
        if current is not None and current >= target:
            _LOGGER.info("%s: target reached, turning off", self.name)
            await self.async_turn_off()
            return
        boost_target = self._boost_temperature(target)
        if boost_target != self._boost_target:
            self._boost_target = boost_target
            await self._async_call("set_temperature", {"temperature": boost_target})

    async def _async_boost_device_changed(self, event: Event[EventStateChangedData]) -> None:
        """The boost device was turned off by hand or by something else."""
        new_state = event.data["new_state"]
        if self._attr_is_on and new_state is not None and new_state.state == STATE_OFF:
            self._attr_is_on = False
            self._boost_target = None
            self._async_publish()
