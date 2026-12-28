# TVR Thermostat

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/dankocrnkovic)

A Home Assistant integration for room thermostats that drive thermostatic radiator valves
(TRVs) as plain on/off valves.

In each room, a separate temperature sensor measures the room and the thermostat decides when
to heat. It opens or closes one or two valves (any `climate` entity, such as a Zigbee TRV).
Valve closing is coordinated with the boiler, so the last open valve is never shut against a
running boiler. It also has:

- a window pause;
- a presence pause that still allows heating to be started remotely;
- presets;
- an optional "boost" from a second heat source, such as an air conditioner that can heat.

Each thermostat is a config entry, set up and changed in the UI.

> This is an independent, community-made integration. It is not affiliated with or supported by
> the Home Assistant project.

## Quick install

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dankocrnkovic&repository=TVRThermostat&category=integration)

1. Select the button above to open this repository in HACS on your Home Assistant, or add
   `https://github.com/dankocrnkovic/TVRThermostat` as a custom repository of type
   **Integration** in HACS.
2. Select **Download**, then restart Home Assistant.
3. Add one thermostat per room:

   [![Open your Home Assistant instance and start setting up TVR Thermostat.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tvr_thermostat)

You need a heating demand sensor that tells when the boiler runs (see
[Requirements](#requirements)). [Installation](#installation) has the details and the manual way.

## Requirements

- Home Assistant 2026.12 or later.
- For each room: a radiator valve exposed as a `climate` entity with `heat` and `off` modes (for
  example a Zigbee TRV), and a room temperature sensor.
- A **heating demand** binary sensor that is on while the boiler runs. The thermostats use it to
  decide when a valve may be closed (see [Closing against the boiler](#how-it-works)). The
  integration does not switch the boiler itself; an automation does that from the same sensor.

A template sensor that is on while any TVR thermostat is heating is enough:

```yaml
template:
  - binary_sensor:
      - name: Heating demand
        unique_id: heating_demand
        state: >
          {{ integration_entities('tvr_thermostat')
             | select('match', 'climate\.')
             | select('is_state_attr', 'hvac_action', 'heating')
             | list | count > 0 }}
```

Then let an automation switch the boiler (a relay, or a boiler thermostat set high or off)
when `binary_sensor.heating_demand` turns on and off. `binary_sensor.heating_demand` is the
default for the **Heating demand sensor** field.

## Installation

**With HACS** (recommended): see [Quick install](#quick-install). HACS installs the latest
release and offers updates.

**Manually:**

1. Download `tvr_thermostat.zip` from the latest
   [release](https://github.com/dankocrnkovic/TVRThermostat/releases) and unpack it into
   `config/custom_components/tvr_thermostat/`, or copy that folder from this repository.
2. Restart Home Assistant.
3. Settings → Devices & services → Add integration → **TVR Thermostat**. Add one entry per room.

To change a room later, go to its entry and choose **Configure**. The entry reloads; no restart
is needed.

Old `climate:` YAML entries with `platform: tvr_thermostat` are imported into the UI once and keep
their entity. After that, a repair issue asks you to remove the YAML.

## Configuration

| Field | Key | Default | Meaning |
|-------|-----|---------|---------|
| Name | `name` | – | Entity and device name. Only set when adding. |
| Radiator valve | `heater` | required | The valve (climate entity) this thermostat opens and closes. |
| Second radiator valve | `heater_secondary` | – | A second valve in the same room, driven together with the first. |
| Temperature sensor | `target_sensor` | required | The room temperature to regulate on. |
| Window sensor | `windows_sensor` | – | Heating pauses while it is on (open). |
| Presence sensor | `presence_sensor` | – | On while somebody is present: the family, or a room occupancy sensor. |
| Away for | `away_delay` | 10 s | How long presence must stay off before heating pauses. |
| Present for | `home_delay` | 5 s | How long presence must stay on before heating resumes. |
| Heating demand sensor | `heating_demand_sensor` | `binary_sensor.heating_demand` | On while the boiler is running. |
| Boost device | `boost_device` | – | A climate entity that can heat. Adds the boost switch and preset. |
| Minimum / maximum temperature | `min_temp`, `max_temp` | HA default | The range of the target. |
| Initial target temperature | `target_temp` | last target | Leave empty to continue from the last target. |
| Cold tolerance | `cold_tolerance` | 0.3 | Heating starts at target − cold tolerance. |
| Hot tolerance | `hot_tolerance` | 0.3 | Heating stops at target + hot tolerance. Can be negative, to stop below the target. |
| Target temperature step, Precision | `target_temp_step`, `precision` | HA default | 0.1, 0.5 or 1.0. |
| Initial mode | `initial_hvac_mode` | last mode | heat, cool or off after a restart. |
| Cooling mode | `ac_mode` | off | Only for a device that cools instead of heats. |
| Minimum cycle duration | `min_cycle_duration` | – | The shortest time between two switches; ignored for commands you give. |
| Keep-alive interval | `keep_alive` | – | Repeats the current on/off command at this interval. |
| Preset temperatures | `away_temp`, `comfort_temp`, `home_temp`, `sleep_temp`, `activity_temp` | – | A preset is offered only if its temperature is set. `away_temp` is also the temperature held during the presence pause. |

## Entities

For each entry, one device carries these entities:

- **Thermostat** (`climate`):
  - Modes: heat and off (cool and off in cooling mode).
  - Presets: none, plus each preset whose temperature is set, plus boost when a boost device is
    configured.
  - `hvac_action` is heating, idle or off. It reports the thermostat's own decision, not what
    the valve reports.
  - Attributes:
    - `window_open`, only with a window sensor: true while the window pause is active.
    - `away`, only with a presence sensor: true while the presence pause is active.
- **`<name> boost`** (`switch`): only with a boost device.
- **`<name> paused by window`** and **`<name> paused by presence`** (diagnostic `binary_sensor`):
  - Each exists only when its sensor is configured, and is removed when that sensor is removed
    from the options.
  - It is on while the thermostat is switched on and that condition keeps it from heating.
  - It follows the thermostat's attributes, so the delays are included.

## How it works

**Regulation.**
- Heating starts when the room falls to target − `cold_tolerance` and stops at target +
  `hot_tolerance`.
- The thermostat also re-checks whenever the room temperature, the target, the mode or a pause
  changes.

**Valves.**
- To open, the thermostat sets the valve to heat with a target of 35 °C, so it opens fully.
- To close, it sets the valve to off.
- With two valves, both get the same commands.

**Closing against the boiler.**
- When a room stops heating, the thermostat waits 10 s. It then closes the valves only if the
  heating demand sensor is on (or unknown), that is, if the boiler is still running for other
  rooms.
- If this was the last room heating, the valves stay open until the next time the heating
  demand turns on. They close then if this room is not asking for heat itself.
- This keeps water flowing while the boiler runs down.

**Window.**
- A window open for 2 minutes pauses heating: the valves close.
- Once it has been closed for 5 seconds, heating continues.
- A window that is already open when Home Assistant starts, or when the options are changed, pauses
  heating at once.

**Presence.**
- Presence acts only when it changes. When it turns off and stays off for `away_delay`, the room
  is held at `away_temp`. More precisely, it regulates on the lower of the target and
  `away_temp`. Without `away_temp`, heating is off.
- When presence turns on and stays on for `home_delay`, the pause ends.
- `unavailable` and `unknown` are not changes. Presence going off → unavailable → off does not
  pause heating again.
- A thermostat that is off stays off. The pause never starts heating.

**Remote start while away.**
- A change made by a person ends the pause: a new target, mode or preset, from a dashboard, the
  mobile app or a voice assistant. Such calls carry a user id. The change also cancels a presence
  change that is still waiting for its delay.
- Heating then runs normally until presence changes again.
- Schedules (the Scheduler integration) and automations call without a user id, so they never end
  the pause. While the room is away they only change the target and mode it returns to
  afterwards.
- The thermostat always shows that wanted target and mode, never the away temperature. Schedules
  therefore need no presence conditions.

**Restart.**
- The target, mode, preset and the pause are restored from the last state.
- Without a last state, the thermostat starts paused only if presence is off at that moment.
- Limitation: a presence change that happens while Home Assistant is down is noticed only at the
  next change.

**Presets.**
- Choosing a preset sets its temperature as the target and remembers the previous target.
  **none** brings the previous target back.

**Boost.**
- The boost preset (or the boost switch) sets the boost device to heat at target + 3 °C.
- Radiators keep working as usual.
- Boost cannot be turned on when the room is already at the target. It follows target changes and
  turns itself off when the room reaches the target.

## Development

```powershell
tools\setup-dev.ps1
.venv\Scripts\python -m pytest
```

- The setup creates `.venv` (Python 3.14) with `pytest-homeassistant-custom-component` and Ruff
  (`.venv\Scripts\ruff check .`).
- On Windows it adds small stand-ins for the Linux-only modules `fcntl` and `resource`.
- `tests/conftest.py` bridges the test harness's older Home Assistant version (climate
  `native_*` temperatures).
- The tests make no network calls. They cover the presence pause and remote start
  (`tests/test_presence.py`) and the config fields (`tests/test_config_flow.py`).
- GitHub Actions run the tests, Ruff, hassfest and the HACS checks on every push to `main`. A
  `v*` tag that matches the `version` in `manifest.json` publishes `tvr_thermostat.zip` as a
  release.

## License

MIT, see [LICENSE](LICENSE).
