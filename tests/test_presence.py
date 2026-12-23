"""Presence: an away pause that follows presence changes and yields to a person's change."""
from __future__ import annotations

from conftest import (
    PAUSED_PRESENCE,
    PAUSED_WINDOW,
    PRESENCE,
    ROOM,
    THERMOSTAT,
    WINDOWS,
    Home,
    make_home,
)
from pytest_homeassistant_custom_component.common import mock_restore_cache

from homeassistant.core import Context, HomeAssistant, State


async def test_heats_while_somebody_present(home: Home) -> None:
    assert home.away is False
    assert home.action == "heating"
    assert home.valve == "heat"


async def test_leaving_holds_the_away_temperature_after_the_delay(home: Home) -> None:
    home.set(PRESENCE, "off")
    await home.wait(seconds=9)
    assert home.away is False
    assert home.valve == "heat"

    await home.wait(seconds=2)
    assert home.away is True
    # 19 °C is above the away temperature of 16 °C: the valve closes
    assert home.action == "idle"
    assert home.valve == "off"
    # What is wanted is still shown, so schedules compare against it
    assert home.state.state == "heat"
    assert home.target == 21


async def test_away_temperature_keeps_a_cold_room_warm(hass: HomeAssistant, freezer, person) -> None:
    home = await make_home(hass, freezer, person, room=15.0)
    await home.heat(21)
    await home.leave()
    assert home.away is True
    assert home.action == "heating"

    home.set(ROOM, 16.5)
    await home.settle()
    assert home.action == "idle"


async def test_without_away_temperature_heating_is_off(hass: HomeAssistant, freezer, person) -> None:
    home = await make_home(hass, freezer, person, room=12.0, away_temp=None)
    await home.heat(21)
    assert home.valve == "heat"

    await home.leave()
    assert home.action == "idle"
    assert home.valve == "off"

    home.set(ROOM, 10.0)
    await home.settle()
    assert home.valve == "off"


async def test_away_temperature_never_raises_a_lower_target(home: Home) -> None:
    await home.call("set_temperature", temperature=15)
    await home.leave()
    home.set(ROOM, 15.5)
    await home.settle()
    # Wanted 15 °C, away 16 °C: the pause keeps the lower one
    assert home.action == "idle"


async def test_coming_home_resumes_after_the_delay(home: Home) -> None:
    await home.leave()
    home.set(PRESENCE, "on")
    await home.wait(seconds=4)
    assert home.away is True

    await home.wait(seconds=2)
    assert home.away is False
    assert home.action == "heating"
    assert home.valve == "heat"


async def test_a_short_absence_does_not_pause(home: Home) -> None:
    home.set(PRESENCE, "off")
    await home.wait(seconds=5)
    home.set(PRESENCE, "on")
    await home.wait(seconds=20)
    assert home.away is False
    assert home.valve == "heat"


async def test_schedule_while_away_changes_only_what_is_wanted(home: Home) -> None:
    await home.leave()
    # Scheduler and automations call without a user
    await home.call("set_temperature", temperature=23)
    assert home.away is True
    assert home.target == 23
    assert home.valve == "off"

    await home.come_home()
    assert home.action == "heating"
    assert home.target == 23


async def test_schedule_turning_off_while_away_stays_off(home: Home) -> None:
    await home.leave()
    await home.call("set_hvac_mode", hvac_mode="off")
    await home.come_home()
    assert home.state.state == "off"
    assert home.valve == "off"


async def test_person_setting_temperature_ends_the_pause(home: Home) -> None:
    await home.leave()
    await home.call("set_temperature", context=home.person, temperature=22)
    assert home.away is False
    assert home.action == "heating"
    assert home.valve == "heat"


async def test_person_turning_on_ends_the_pause(home: Home) -> None:
    await home.call("set_hvac_mode", hvac_mode="off")
    await home.leave()
    await home.call("turn_on", context=home.person)
    assert home.away is False
    assert home.state.state == "heat"
    assert home.valve == "heat"


async def test_person_choosing_the_same_preset_ends_the_pause(home: Home) -> None:
    await home.call("set_preset_mode", preset_mode="comfort")
    await home.leave()
    await home.call("set_preset_mode", context=home.person, preset_mode="comfort")
    assert home.away is False
    assert home.valve == "heat"


async def test_person_change_wins_over_a_pending_absence(home: Home) -> None:
    home.set(PRESENCE, "off")
    await home.wait(seconds=5)
    await home.call("set_temperature", context=home.person, temperature=22)
    await home.wait(seconds=20)
    assert home.away is False
    assert home.valve == "heat"


async def test_remote_start_lasts_until_presence_really_changes(home: Home) -> None:
    await home.leave()
    await home.call("set_temperature", context=home.person, temperature=22)

    # Presence dropping out and coming back as it was is not a change
    home.set(PRESENCE, "unavailable")
    await home.wait(seconds=2)
    home.set(PRESENCE, "off")
    await home.wait(seconds=20)
    assert home.away is False
    assert home.valve == "heat"

    # Somebody comes home and leaves again: that pauses as usual
    await home.come_home()
    await home.leave()
    assert home.away is True


async def test_pause_sensor(home: Home) -> None:
    hass = home.hass
    assert hass.states.get(PAUSED_PRESENCE).state == "off"
    await home.leave()
    assert hass.states.get(PAUSED_PRESENCE).state == "on"
    # Switched off, nothing is paused
    await home.call("set_hvac_mode", hvac_mode="off")
    assert hass.states.get(PAUSED_PRESENCE).state == "off"
    await home.come_home()
    await home.call("set_hvac_mode", hvac_mode="heat")
    assert hass.states.get(PAUSED_PRESENCE).state == "off"


async def test_window_pause_sensor(home: Home) -> None:
    hass = home.hass
    assert hass.states.get(PAUSED_WINDOW).state == "off"
    home.set(WINDOWS, "on")
    await home.settle()
    assert hass.states.get(PAUSED_WINDOW).state == "on"
    assert home.valve == "off"
    home.set(WINDOWS, "off")
    await home.settle()
    assert hass.states.get(PAUSED_WINDOW).state == "off"


async def test_starts_with_the_window_open(hass: HomeAssistant, freezer, person) -> None:
    home = await make_home(hass, freezer, person, windows="on")
    assert home.state.attributes["window_open"] is True
    await home.heat(21)
    assert hass.states.get(PAUSED_WINDOW).state == "on"
    assert home.valve == "off"
    assert home.action == "idle"
    home.set(WINDOWS, "off")
    await home.settle()
    assert home.state.attributes["window_open"] is False
    assert home.valve == "heat"


async def test_no_presence_sensor_no_pause(hass: HomeAssistant, freezer, person) -> None:
    home = await make_home(hass, freezer, person, presence_sensor=None)
    await home.heat(21)
    home.set(PRESENCE, "off")
    await home.wait(seconds=20)
    assert "away" not in home.state.attributes
    assert hass.states.get(PAUSED_PRESENCE) is None
    assert home.valve == "heat"


async def test_starts_paused_when_nobody_present(hass: HomeAssistant, freezer, person) -> None:
    home = await make_home(hass, freezer, person, presence="off")
    assert home.away is True
    await home.heat(21)
    assert home.valve == "off"


async def test_presence_unknown_at_start_pauses_once_it_is_off(
    hass: HomeAssistant, freezer, person
) -> None:
    home = await make_home(hass, freezer, person, presence="unavailable")
    await home.heat(21)
    assert home.away is False
    await home.leave()
    assert home.away is True


async def test_restores_the_pause(hass: HomeAssistant, freezer, person) -> None:
    mock_restore_cache(hass, [State(THERMOSTAT, "heat", {"temperature": 21, "away": True})])
    # Presence is on now, but it did not change: the pause stays
    home = await make_home(hass, freezer, person)
    assert home.away is True
    assert home.target == 21
    await home.call("set_temperature", temperature=21)
    assert home.valve == "off"

    await home.leave()
    await home.come_home()
    assert home.away is False
    assert home.valve == "heat"


async def test_restores_a_remote_start(hass: HomeAssistant, freezer, person) -> None:
    mock_restore_cache(hass, [State(THERMOSTAT, "heat", {"temperature": 21, "away": False})])
    home = await make_home(hass, freezer, person, presence="off")
    assert home.away is False
    await home.call("set_temperature", temperature=21)
    assert home.valve == "heat"


async def test_restored_pause_kept_when_presence_shows_up_late(
    hass: HomeAssistant, freezer, person
) -> None:
    mock_restore_cache(hass, [State(THERMOSTAT, "heat", {"temperature": 21, "away": True})])
    home = await make_home(hass, freezer, person, presence="unavailable")
    home.set(PRESENCE, "on")
    await home.wait(seconds=10)
    assert home.away is True


async def test_pause_survives_an_options_reload(home: Home) -> None:
    await home.leave()
    entry = home.hass.config_entries.async_entries("tvr_thermostat")[0]
    home.set(PRESENCE, "on")  # changes while reloading do not count
    assert await home.hass.config_entries.async_reload(entry.entry_id)
    await home.settle()
    assert home.away is True


async def test_scheduler_context_is_not_a_person(home: Home) -> None:
    """Scheduler runs its actions in Context(parent_id=...) without a user."""
    await home.leave()
    await home.call(
        "set_temperature", context=Context(parent_id=home.person.id), temperature=22
    )
    assert home.away is True
