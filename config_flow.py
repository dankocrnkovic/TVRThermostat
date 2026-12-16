"""Config flow for the TVR Thermostat integration."""
from datetime import timedelta

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.climate import HVACMode
from homeassistant.const import CONF_NAME, CONF_UNIQUE_ID
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    DOMAIN,
    CONF_HEATER,
    CONF_HEATER_SECONDARY,
    CONF_SENSOR,
    CONF_WINDOWS,
    CONF_PRESENCE,
    CONF_AWAY_DELAY,
    CONF_HOME_DELAY,
    CONF_HEATING_DEMAND,
    CONF_BOOST,
    CONF_AC_MODE,
    CONF_MIN_TEMP,
    CONF_MAX_TEMP,
    CONF_TARGET_TEMP,
    CONF_COLD_TOLERANCE,
    CONF_HOT_TOLERANCE,
    CONF_MIN_DUR,
    CONF_KEEP_ALIVE,
    CONF_INITIAL_HVAC_MODE,
    CONF_PRECISION,
    CONF_TEMP_STEP,
    CONF_PRESETS,
    CONFIG_KEYS,
    DURATION_KEYS,
    PRECISIONS,
    DEFAULT_TOLERANCE,
    DEFAULT_HEATING_DEMAND,
    DEFAULT_AWAY_DELAY,
    DEFAULT_HOME_DELAY,
)


def _temp_selector():
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=-50, max=100, step=0.1, mode=selector.NumberSelectorMode.BOX)
    )


def _tolerance_selector():
    # Negative values are allowed on purpose (stop heating before the target is reached)
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=-10, max=10, step=0.1, mode=selector.NumberSelectorMode.BOX)
    )


def _precision_selector():
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=PRECISIONS, mode=selector.SelectSelectorMode.DROPDOWN)
    )


def _schema(include_name):
    """Form shown when adding (with name) and when reconfiguring (without)."""
    fields = {}
    if include_name:
        fields[vol.Required(CONF_NAME)] = selector.TextSelector()
    fields.update({
        vol.Required(CONF_HEATER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="climate")
        ),
        vol.Optional(CONF_HEATER_SECONDARY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="climate")
        ),
        vol.Required(CONF_SENSOR): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
        ),
        vol.Optional(CONF_WINDOWS): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor")
        ),
        vol.Optional(CONF_PRESENCE): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor")
        ),
        vol.Optional(CONF_AWAY_DELAY, default=DEFAULT_AWAY_DELAY): selector.DurationSelector(),
        vol.Optional(CONF_HOME_DELAY, default=DEFAULT_HOME_DELAY): selector.DurationSelector(),
        vol.Required(CONF_HEATING_DEMAND, default=DEFAULT_HEATING_DEMAND): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor")
        ),
        vol.Optional(CONF_BOOST): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="climate")
        ),
        vol.Optional(CONF_MIN_TEMP): _temp_selector(),
        vol.Optional(CONF_MAX_TEMP): _temp_selector(),
        vol.Optional(CONF_TARGET_TEMP): _temp_selector(),
        vol.Required(CONF_COLD_TOLERANCE, default=DEFAULT_TOLERANCE): _tolerance_selector(),
        vol.Required(CONF_HOT_TOLERANCE, default=DEFAULT_TOLERANCE): _tolerance_selector(),
        vol.Optional(CONF_TEMP_STEP): _precision_selector(),
        vol.Optional(CONF_PRECISION): _precision_selector(),
        vol.Optional(CONF_INITIAL_HVAC_MODE): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[HVACMode.HEAT.value, HVACMode.COOL.value, HVACMode.OFF.value],
                translation_key="initial_hvac_mode",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(CONF_AC_MODE, default=False): selector.BooleanSelector(),
        vol.Optional(CONF_MIN_DUR): selector.DurationSelector(),
        vol.Optional(CONF_KEEP_ALIVE): selector.DurationSelector(),
    })
    for preset_key in CONF_PRESETS.values():
        fields[vol.Optional(preset_key)] = _temp_selector()
    return vol.Schema(fields)


def _from_yaml(config):
    """Turn a validated YAML platform entry into config entry data (JSON friendly)."""
    data = {}
    for key in CONFIG_KEYS:
        value = config.get(key)
        if value is None or value == '':
            continue
        if key in DURATION_KEYS:
            if isinstance(value, timedelta):
                seconds = int(value.total_seconds())
                value = {"hours": seconds // 3600, "minutes": seconds % 3600 // 60, "seconds": seconds % 60}
        elif key in (CONF_PRECISION, CONF_TEMP_STEP):
            value = str(float(value))
        elif key == CONF_INITIAL_HVAC_MODE:
            value = HVACMode(value).value
        elif key == CONF_AC_MODE:
            value = bool(value)
        elif isinstance(value, (int, float)):
            value = float(value)
        data[key] = value
    return data


class TVRThermostatConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Add a thermostat from the UI, or take one over from YAML."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema(True))

    async def async_step_import(self, import_data):
        """One-time import of a YAML platform entry."""
        data = _from_yaml(import_data)
        # Same unique id the YAML platform used, so the existing entity is kept
        await self.async_set_unique_id(import_data.get(CONF_UNIQUE_ID) or slugify(data[CONF_NAME]))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=data[CONF_NAME], data=data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return TVRThermostatOptionsFlow()


class TVRThermostatOptionsFlow(config_entries.OptionsFlow):
    """Change everything except the name."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        entry = self.config_entry
        current = dict(entry.options) if entry.options else dict(entry.data)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(_schema(False), current),
        )
