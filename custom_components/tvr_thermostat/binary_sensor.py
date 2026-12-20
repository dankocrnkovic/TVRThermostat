"""Diagnostic sensors: is heating paused by the window or by presence?

Each sensor is on while the thermostat is switched on and its condition keeps it from
heating. They read the thermostat's own attributes, so they show exactly what the
thermostat decided, delays included.
"""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, EntityCategory, Platform
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    EventStateChangedData,
    async_track_state_change_event,
)

from .const import CONF_PRESENCE, CONF_WINDOWS, DOMAIN


@dataclass(frozen=True)
class PauseKind:
    key: str
    name: str
    icon: str
    config_key: str
    # Thermostat attribute that is True while paused
    attribute: str


KINDS = (
    PauseKind("paused_window", "paused by window", "mdi:window-open-variant", CONF_WINDOWS, "window_open"),
    PauseKind("paused_presence", "paused by presence", "mdi:home-export-outline", CONF_PRESENCE, "away"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """One sensor per configured condition; remove those whose condition was removed."""
    config = dict(entry.data)
    if entry.options:
        config = {CONF_NAME: entry.data[CONF_NAME], **entry.options}
    thermostat_uid = entry.unique_id or entry.entry_id
    registry = er.async_get(hass)
    thermostat_id = registry.async_get_entity_id(Platform.CLIMATE, DOMAIN, thermostat_uid)
    device = DeviceInfo(identifiers={(DOMAIN, thermostat_uid)}, name=config[CONF_NAME])

    entities = []
    for kind in KINDS:
        unique_id = f"{thermostat_uid}_{kind.key}"
        if config.get(kind.config_key):
            entities.append(
                PausedSensor(kind, f"{config[CONF_NAME]} {kind.name}", unique_id, thermostat_id, device)
            )
        elif stale := registry.async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, unique_id):
            registry.async_remove(stale)
    async_add_entities(entities)


class PausedSensor(BinarySensorEntity):
    """On while one condition keeps the thermostat from heating."""

    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        kind: PauseKind,
        name: str,
        unique_id: str,
        thermostat_id: str | None,
        device: DeviceInfo,
    ) -> None:
        self._kind = kind
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._attr_icon = kind.icon
        self._attr_device_info = device
        self._thermostat_id = thermostat_id
        self._attr_is_on = False
        self._attr_available = False

    async def async_added_to_hass(self) -> None:
        if self._thermostat_id is None:
            return
        self.async_on_remove(
            async_track_state_change_event(self.hass, [self._thermostat_id], self._async_changed)
        )
        self._update(self.hass.states.get(self._thermostat_id))

    @callback
    def _async_changed(self, event: Event[EventStateChangedData]) -> None:
        self._update(event.data["new_state"])
        self.async_write_ha_state()

    @callback
    def _update(self, state: State | None) -> None:
        if state is None or self._kind.attribute not in state.attributes:
            self._attr_available = False
            self._attr_is_on = False
            return
        self._attr_available = True
        self._attr_is_on = state.state != HVACMode.OFF and state.attributes[self._kind.attribute] is True
