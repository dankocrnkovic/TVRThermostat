"""Config and options flow: the presence fields."""
from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tvr_thermostat.const import DOMAIN

from conftest import CONFIG


def _fields(result) -> set[str]:
    return {str(key) for key in result["data_schema"].schema}


async def test_user_step_offers_presence(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert {"presence_sensor", "away_delay", "home_delay"} <= _fields(result)

    data = {
        "name": "Bedroom",
        "heater": "climate.bedroom_valve",
        "target_sensor": "sensor.bedroom",
        "presence_sensor": "binary_sensor.bedroom_occupancy",
    }
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["presence_sensor"] == "binary_sensor.bedroom_occupancy"
    assert result["data"]["away_delay"] == {"hours": 0, "minutes": 0, "seconds": 10}
    assert result["data"]["home_delay"] == {"hours": 0, "minutes": 0, "seconds": 5}


async def test_options_offer_presence(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=CONFIG, unique_id="living_room")
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert {"presence_sensor", "away_delay", "home_delay"} <= _fields(result)
