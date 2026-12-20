"""The tvr_thermostat component."""
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PLATFORMS  # noqa: F401


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one thermostat from a config entry."""
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    # The thermostat first: the boost switch and the pause sensors look it up in the entity registry
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.CLIMATE])
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform.SWITCH, Platform.BINARY_SENSOR]
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Options changed: reload so they take effect without a restart."""
    await hass.config_entries.async_reload(entry.entry_id)
