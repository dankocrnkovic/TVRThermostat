# TVR Thermostat: notes for Claude

Home Assistant custom integration `tvr_thermostat`. Each config entry is one room thermostat. It
drives one or two SONOFF Zigbee thermostatic radiator valves (TRVs, via Zigbee2MQTT) as on/off
valves from a separate room temperature sensor. A gas boiler heats all radiators. The boiler is
switched by the automation "Heating boiler control" through the Nest thermostat, from
`binary_sensor.heating_demand`. See README.md for what the integration does.

## Working with the user

- Talk to the user in Croatian. Everything inside Home Assistant is named in English: entity
  names, options, translations, log messages. Code, comments, README and this file are in English
  too.
- Heating is live in five rooms. Never deploy, restart HA, change options or edit Scheduler
  without asking first.
- Git repository, branch `main`, published at https://github.com/dankocrnkovic/TVRThermostat.
  Commit and push only when the user asks. Before changing anything that is deployed, keep a copy
  of the installed files.

## Layout

The integration is `custom_components/tvr_thermostat/` (the HACS layout); paths below are
relative to it unless they start at the repository root.

| Path | What |
|------|------|
| `__init__.py` | Entry setup. Forwards CLIMATE first, then SWITCH and BINARY_SENSOR, because those look the thermostat up in the entity registry. Options changes reload the entry. |
| `climate.py` | `TVRThermostat` (ClimateEntity + RestoreEntity): regulation, valves, window and presence pause, presets, YAML import. |
| `switch.py` | `<name> boost` switch: drives the boost device (an air conditioner) at target + `BOOST_OFFSET`. |
| `binary_sensor.py` | Diagnostic sensors `<name> paused by window` / `<name> paused by presence`, read from the thermostat's attributes. |
| `config_flow.py` | UI config flow and options flow (one schema, `_schema`), and the YAML import step. |
| `const.py` | Config keys, defaults and `CONFIG_KEYS` / `DURATION_KEYS`. |
| `manifest.json` | Version, category `climate.thermostats_heating`, links. |
| `translations/en.json`, `brand/` | UI texts and icons. |
| Root: `tests/`, `tools/`, `pyproject.toml`, `ruff.toml`, `requirements_test.txt` | Test and lint setup; never deployed. |
| Root: `hacs.json`, `.github/workflows/`, `LICENSE` | Publishing (see below). |
| Root: `docs/grijanje-stana.html` | Source of the household reference page "Grijanje stana" (Croatian, artifact https://claude.ai/artifact/QwA91Tw2E4MeDCXSYqdj7D). Local only: gitignored, never pushed or deployed. Update it when behaviour or settings change, and describe only how things work now: no history and no before/after comparisons. |

## Deploy

1. Bump `version` in `manifest.json`.
2. Copy the contents of `custom_components/tvr_thermostat/` (without `__pycache__/`) to
   `\\192.168.3.10\config\custom_components\TVR_Thermostat`, the folder the live install still
   uses. Check the copies with `cmp`. Switching the live install to HACS means HACS installs into
   `custom_components/tvr_thermostat`, and the old `TVR_Thermostat` folder must be removed in the
   same restart (two folders with one domain); ask the user first.
3. In HA, run Developer tools → YAML → Check configuration, then Restart. After the restart,
   check that all five entries are loaded, that the version is right and that the system log has
   no `tvr_thermostat` errors.

HA 2026.12.2 runs as a VM on the Synology. The `homeassistant` MCP server is often unreachable.
When it is, use the built-in browser at `http://192.168.3.10:8123`, signed in as the user.

Changing a room's options needs no restart: Settings → Devices & services → TVR Thermostat →
the room → Configure. The entry reloads.

## Tests (Windows)

```powershell
tools\setup-dev.ps1
.venv\Scripts\python -m pytest
```

- The tests run on Python 3.14 with `pytest-homeassistant-custom-component==0.13.375`. That is the
  latest release; it ships HA 2026.10.4, which is older than production (2026.12.2).
- `tools/windows_stubs` (`fcntl`, `resource`) is put on the venv path with a `.pth` file.
- `tests/conftest.py`:
  - Lets the event loop open its socket pair (`pytest_socket`).
  - Puts the repository root on `sys.path`, so `custom_components.tvr_thermostat` imports.
  - On HA versions without `native_target_temperature`, maps the `native_*` climate API onto the
    old names. This mapping is for tests only; production code uses `native_*`.
- There is no `tests/__init__.py`; tests import helpers with `from conftest import ...`.
- Lint with `.venv\Scripts\ruff check .` (Home Assistant's import order, `ruff.toml`).
- The autouse fixture `no_waits` patches `VALVE_CLOSE_DELAY`, `WINDOW_OPEN_DELAY` and
  `WINDOW_CLOSE_DELAY` to 0. Presence delays are real timers, advanced with `freezer` through
  `Home.wait()`.
- `Home.heat()` calls `set_hvac_mode` and `set_temperature` separately. The thermostat ignores
  `hvac_mode` when it arrives inside `set_temperature`. That is long-standing behaviour, not a
  test artefact.
- The `person` fixture is a `Context` with a user id: a change made by a person.

## Publishing

- Installed through HACS: `hacs.json` (releases only, zip asset `tvr_thermostat.zip`, needs HA
  2026.12). Same setup as `../AzureSpeech` and `../OpenAIAssistant`.
- `.github/workflows/validate.yml` runs tests, Ruff (versions pinned in `requirements_test.txt`),
  hassfest and the HACS action on pushes to `main`, pull requests and weekly. The HACS action also
  checks the GitHub repository's description and topics.
- `release.yml` runs on a `v*` tag, reuses validate.yml without the HACS job (`skip_hacs: true`),
  requires the tag to equal `version` in `manifest.json`, and publishes `tvr_thermostat.zip` (the
  integration folder's contents) as a GitHub release.
- To release: bump `version`, commit, push, then tag `v<version>` and push the tag.

## Presence design (1.4.0)

The code is in `climate.py`: `_async_init_presence`, `_async_presence_changed`,
`_async_person_override` and `_regulation_target`. Tests are in `tests/test_presence.py`.

- Presence acts only on a **change** between valid states (`on`/`off`), compared with the last
  valid value seen. `unavailable`/`unknown` neither count as a change nor reset that value.
  A change waits for `away_delay` (default 10 s) or `home_delay` (default 5 s). A newer change
  cancels the pending one.
- The pause (`_away`) is kept apart from what is wanted (hvac mode, target, preset). While the room
  is paused, it regulates on `min(target, away_temp)`. Without `away_temp`, heating is off. A
  thermostat that is off stays off.
- **A person ends the pause.** Every service handler first calls `_async_person_override()`. If
  `self._context.user_id` is set (app, dashboard, mobile app, voice), it cancels a pending presence
  change and ends the pause. Scheduler 3.3.9 runs every action with
  `Context(parent_id=...)` and no user id, even `scheduler.run_action`, so schedules and automations
  only change what is wanted.
- Keep the state shown in HA equal to what is wanted, never the away temperature. Scheduler's
  `action_has_effect` skips an action that matches the shown state.
- On restart, the attribute `away` is restored. Without it, the room starts paused only if
  presence is `off` at that moment. Presence events that arrive before startup are ignored.
- Known gap: if everyone leaves during an HA restart, the change is missed until presence changes
  again.
- The cooling integration (`U:\Danko\Documents\Repositories\Cooling_Thermostat`) uses the same
  semantics. Keep them identical.

## Live setup

| Room | Entity | Valves | Notes |
|------|--------|--------|-------|
| Living room | `climate.living_room_heating` | 2 | windows sensor, boost `switch.living_room_heating_boost` (Samsung AC) |
| Hallway | `climate.hallway_heating` | 1 | regulates on the valve's own temperature |
| Bathroom | `climate.bathroom_heating` | 1 | |
| Small room | `climate.small_room_heating` | 1 | windows sensor |
| Bedroom | `climate.bedroom_heating` | 1 | windows sensor |

- All rooms: `presence_sensor` = `binary_sensor.family_presence`, `away_temp` = 16, and the default
  delays.
- Scheduler sets the targets: a workday and a weekend schedule per room, with the condition
  `input_select.climate_mode` = Heating. The heating schedules do not check presence.
- The Nest cloud integration (`climate.living_room`) is kept on purpose. Nest over Matter
  (`climate.nest_thermostat`) does not implement ThermostatRunningState, so only the cloud entity
  has `hvac_action`. `sensor.heating_activity` (the boiler safety check) and HomeKit use the cloud
  entity. Don't propose removing it.
