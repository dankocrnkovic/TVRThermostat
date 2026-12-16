"""Constants for the TVR Thermostat integration."""
from homeassistant.components.climate import (
    PRESET_ACTIVITY,
    PRESET_AWAY,
    PRESET_COMFORT,
    PRESET_HOME,
    PRESET_SLEEP,
)
from homeassistant.const import CONF_NAME, Platform

DOMAIN = "tvr_thermostat"
PLATFORMS = [Platform.CLIMATE, Platform.SWITCH, Platform.BINARY_SENSOR]

DEFAULT_TOLERANCE = 0.3
DEFAULT_NAME = "TVR Thermostat"
DEFAULT_HEATING_DEMAND = "binary_sensor.heating_demand"

CONF_HEATER = "heater"
CONF_HEATER_SECONDARY = "heater_secondary"
CONF_SENSOR = "target_sensor"
CONF_MIN_TEMP = "min_temp"
CONF_MAX_TEMP = "max_temp"
CONF_TARGET_TEMP = "target_temp"
CONF_AC_MODE = "ac_mode"
CONF_MIN_DUR = "min_cycle_duration"
CONF_COLD_TOLERANCE = "cold_tolerance"
CONF_HOT_TOLERANCE = "hot_tolerance"
CONF_KEEP_ALIVE = "keep_alive"
CONF_INITIAL_HVAC_MODE = "initial_hvac_mode"
CONF_PRECISION = "precision"
CONF_TEMP_STEP = "target_temp_step"
CONF_WINDOWS = "windows_sensor"
CONF_HEATING_DEMAND = "heating_demand_sensor"
CONF_BOOST = "boost_device"
CONF_PRESENCE = "presence_sensor"
CONF_AWAY_DELAY = "away_delay"
CONF_HOME_DELAY = "home_delay"

# Presence must stay changed this long before the thermostat follows it
DEFAULT_AWAY_DELAY = {"hours": 0, "minutes": 0, "seconds": 10}
DEFAULT_HOME_DELAY = {"hours": 0, "minutes": 0, "seconds": 5}

# While boost runs, the boost device is set this much above the thermostat target
BOOST_OFFSET = 3
# The boost switch tells its thermostat (by unique id) whether boost is on
SIGNAL_BOOST = "tvr_thermostat_boost_{}"

CONF_PRESETS = {
    p: f"{p}_temp"
    for p in (
        PRESET_AWAY,
        PRESET_COMFORT,
        PRESET_HOME,
        PRESET_SLEEP,
        PRESET_ACTIVITY,
    )
}

# Stored as text in a config entry, because the UI dropdown works with text
PRECISIONS = ["0.1", "0.5", "1.0"]

# Stored as {"hours": .., "minutes": .., "seconds": ..} in a config entry
DURATION_KEYS = [CONF_MIN_DUR, CONF_KEEP_ALIVE, CONF_AWAY_DELAY, CONF_HOME_DELAY]

# Everything a config entry may hold
CONFIG_KEYS = [
    CONF_NAME,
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
    *CONF_PRESETS.values(),
]
