# Jebao Doser for Home Assistant — local, no cloud (HACS)

> [!NOTE]
> **This is a fork of [m0s4ik/ha-jebao-doser](https://github.com/m0s4ik/ha-jebao-doser)** (version 0.3.1), developed separately. The original integration and its [jebao-doser](https://github.com/m0s4ik/jebao-doser) library are by **[m0s4ik](https://github.com/m0s4ik)**, MIT license. Please report problems with this version [here](https://github.com/borysohnsorge/ha-jebao-doser/issues), not to the original author.
>
> **Added in this fork:** pump calibration, editing the schedule stored in the pump, scheduled doses in Activity, flow per head, Polish translation, support for ESP8266 modules (`00ESP826`, firmware 04020037), a 5 s heartbeat (these modules drop a client after about 14 s of silence).
>
> Both use the domain `jebao_doser`: install only one of them.

[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Release](https://img.shields.io/github/v/release/borysohnsorge/ha-jebao-doser?label=release&color=blue)](https://github.com/borysohnsorge/ha-jebao-doser/releases/latest)
[![Validate](https://github.com/borysohnsorge/ha-jebao-doser/actions/workflows/validate.yml/badge.svg)](https://github.com/borysohnsorge/ha-jebao-doser/actions/workflows/validate.yml)
[![Home Assistant, minimum](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fborysohnsorge%2Fha-jebao-doser%2Fmain%2Fhacs.json&query=%24.homeassistant&suffix=%2B&label=Home%20Assistant&color=41BDF5&logo=homeassistant)](#versions)
[![Home Assistant, runs on](https://img.shields.io/badge/runs%20on%20HA-2026.12.4-success?logo=homeassistant)](#versions)
[![License: MIT](https://img.shields.io/github/license/borysohnsorge/ha-jebao-doser)](LICENSE)

<p align="center"><img src="images/jebao-doser-3.4.jpg" alt="Jebao DOSER 3.4 WiFi 4-head aquarium dosing pump" width="560"><br><sub>Jebao DOSER 3.4 WiFi (product image © Jebao)</sub></p>

Home Assistant custom integration for **Jebao WiFi aquarium dosing pumps**: tested on a Jebao **DOSER 3.4**. Other Gizwits based Jebao dosers (**DOSER 3.1**, **DOSER 3.2**, **MD 4.4**) may work, but were not tested with this fork. It controls the pump over the **local network** (local push), with no Jebao/Gizwits cloud and no account.

Internet is needed **once**, when you add a pump whose description is not included here (such as the ESP8266 version of the DOSER 3.4): the list of its parameters is downloaded from a public Gizwits server and then kept in Home Assistant.

See in Home Assistant when each head doses, the dosing schedule (times, ml per day, interval in days), the last dose of every head and the pump alarms, and use them in automations: for example a notification if a dose started from Home Assistant fails, or if the pump goes offline.

Includes a copy of the **[jebao-doser](https://github.com/m0s4ik/jebao-doser)** Python library by m0s4ik, with the fixes above (`custom_components/jebao_doser/gizwits`).

## Supported pumps

| Model | Heads | Status |
|---|---|---|
| Jebao **DOSER 3.4** WiFi | 4 | ✅ tested (firmware 04020037) |

Jebao DOSER 3.4 WiFi at a glance:

| | |
|---|---|
| Heads | 4 peristaltic heads |
| Flow | 50 ml/min per head (nominal, calibrate yours) |
| Power | 12 V, 6 W (user manual) |
| Size | 226 × 84 × 61 mm |
| Tubing | 1.5 m |
| Connectivity | Wi-Fi 2.4 GHz, Gizwits platform. Two versions: ESP8266 module (`00ESP826`, firmware 04020037, this fork is tested on it) and ESP32-C3 module with Bluetooth (firmware 04X3000R, tested by the original author) |
| Local protocol | TCP 12416, UDP 12414 (discovery) |

## Versions

The badges at the top show the latest [release](https://github.com/borysohnsorge/ha-jebao-doser/releases) and the minimum Home Assistant version from `hacs.json`.

| | |
|---|---|
| Runs on | Home Assistant **2026.12.4**, Home Assistant OS **18.4** |
| Minimum | Home Assistant **2025.8.0** (not tested on it) |
| Tested on a real pump | connection, manual dose, schedule editor, scheduled doses |
| Tested only with a simulated pump | calibration from Home Assistant |
| Automatic tests | newest Home Assistant test package, on every push to `main` and pull request |

| Version | Changes |
|---|---|
| **0.6.1** | no more status reads around scheduled doses, no `confirmed`: the pump never shows these doses |
| **0.6.0** | scheduled doses in Activity |
| **0.5.0** | schedule editor under *Configure* |
| **0.4.0** | calibration, `set_schedule`, schedule switches, flow per head, fixes for ESP8266 modules, Polish |
| 0.3.1 | last version of the original, where this fork starts |

The installed version is shown in Home Assistant under *Settings → Devices & services → Jebao Doser (local)*, and in HACS.

## Entities

Per head (`N` = 1…4):

| Entity | |
|---|---|
| `binary_sensor` Head N dosing | the head is running right now (not shown for scheduled doses, see [the limitation](#scheduled-doses-not-reported)) |
| `sensor` Head N schedule | the pump's own schedule: dose times; attributes `doses` (list of `{time, amount}`), `interval_days`, `enabled` |
| `sensor` Head N amount per day | ml per dosing day |
| `sensor` Head N interval | days between dosing days |
| `sensor` Head N last dose | timestamp of the last dose **not** started by the pump's schedule, attribute `duration` (s); kept across restarts |
| `button` Head N dose | runs the head for its manual dose |
| `number` Head N manual dose | amount of the manual dose (ml), remembered |
| `number` Head N flow | ml/min used for doses started from Home Assistant; set by the calibration, or by hand |
| `event` Head N scheduled dose | `due`: the pump's schedule has a dose now (calculated, **not** proof that it ran) |
| `switch` Head N schedule enabled | the pump's own schedule of the head on/off |
| `button` Head N start calibration | see [Calibration](#calibration) |

Pump: local connection, power, open circuit alarm, Wi-Fi module fault. Calibration: `number` calibration volume, `button` stop calibration, `binary_sensor` calibrating. Translations: English, Italian, Polish.

Manual doses (from Home Assistant, the app or the buttons on the pump) are pushed by the pump the moment they happen. **Scheduled doses are not reported by the pump** (they run, but it does not say so): to be sure a dose ran, let Home Assistant start it (see below) or watch the power draw of the pump's plug.

## Calibration

The pump stores how long each head needs for a volume. It runs from start to stop, and **you** stop it when the measuring cylinder shows the volume.

1. Switch off the schedule of every head (`switch` Head N schedule enabled). Keep the pump horizontal.
2. Fill the tube of the head (Head N dose), then put its outlet in an **empty measuring cylinder**, not in the tank.
3. Set **Calibration volume** (10 to 100 ml, in steps of 10) close to a single dose.
4. Press **Head N start calibration**, and **Stop calibration** exactly at that volume. A notification shows the time and the flow.
5. Check with a real dose into the cylinder, then switch the schedules back on.

Without a stop, the pump is stopped after three times the nominal duration (36 s for 10 ml, at most 240 s), and the calibration must be repeated. If the stop cannot be confirmed you get an error: **unplug the pump**. Stay next to it while it runs.

## Pump schedule

*Settings → Devices & services → Jebao Doser (local) → Configure (gear) → **Pump schedule***: choose a head, add, edit or remove doses (time and ml) and submit. The schedule is written to the pump and read back; the pump then doses by itself, without Home Assistant, by its own clock (local time).

The same from an automation or script, with `jebao_doser.set_schedule` (replaces every dose of the head):

```yaml
action: jebao_doser.set_schedule
data:
  config_entry_id: <your pump>
  head: 1
  doses: {"05:00": 10, "08:00": 10, "11:00": 10}   # whole ml, at most one dose per hour
  interval_days: 0       # optional, 0 = every day
  enabled: true          # optional
  max_ml_per_day: 100    # optional safety limit, default 100
```

## Dosing from Home Assistant

Press **Head N dose**, or use the action in automations:

```yaml
action: jebao_doser.dose
data:
  config_entry_id: <your pump>   # pick it in the UI editor
  head: 2
  ml: 4          # or: seconds: 5
```

The amount is turned into a run time with the flow of the head (`number` Head N flow). Until it is measured, the flow in the integration options is used (default 50 ml/min). Home Assistant waits for the pump to confirm the head started (up to 3 s), otherwise it stops it and raises an error. The stop is always sent, retried up to 4 times and waited for until the pump reports the head off: if it cannot be confirmed the action fails with an error (the pump may still be running), so an automation does not carry on as if the dose went fine. Up to 120 s per dose. Writes change only the head being dosed, like the vendor app: schedules are not touched.

## Install

**HACS**: *HACS → ⋮ → Custom repositories* → `https://github.com/borysohnsorge/ha-jebao-doser`, category *Integration* → install → restart Home Assistant.

**Coming from the original** (`m0s4ik/ha-jebao-doser`): remove it in HACS first, but keep the device under *Devices & services*. Then install this fork and restart: settings and entities stay.

**Manual**: copy `custom_components/jebao_doser` into your `config/custom_components/` and restart.

Then *Settings → Devices & services → Add integration → **Jebao Doser (local)*** and enter the pump's IP address. The model is read from the pump; check the number of heads (4 is suggested if the pump does not tell it). Give the pump a fixed IP (DHCP reservation).

<a id="scheduled-doses-not-reported"></a>

## ⚠️ Known limitation of the pump: scheduled doses are not reported

This is a behaviour of the **pump firmware**, not of this integration. Doses that run from the pump's **own schedule** (set here or in the Jebao app) are **not reported** by the pump at all: nothing on the local connection and nothing to the cloud (verified by the original author with packet captures, Jebao DOSER 3.4, firmware 04X3000R). So `Head N dosing` and `Head N last dose` only see doses started from Home Assistant, the app or the buttons on the pump.

Reading the status during a dose does not help either: on a DOSER 3.4 with firmware 04020037 (ESP8266 module), read about every second while a scheduled dose ran for 15 s, no field changed.

So `Head N scheduled dose` shows `due` at the scheduled time: calculated from the schedule in the pump, it does **not** prove that the pump dosed. With an interval above 0 there is no `due`, because the pump does not tell on which days it doses.

If you want to be sure every dose runs, **schedule the doses in Home Assistant** with the `jebao_doser.dose` action instead of the pump's schedule: the pump confirms each dose, and you can be notified if it does not. The price: start and stop are then separate commands over the network, so if the connection is lost during a dose the head can keep running. Clear the pump's own schedule to avoid double dosing, with the **`jebao_doser.clear_schedule`** action (head number) or in the Jebao app.

```yaml
automation:
  - alias: "Doser: head 2, 4 ml every 2 days at 17:30"
    triggers:
      - trigger: time
        at: "17:30:00"
    conditions:
      - condition: template   # every other day
        value_template: "{{ (now().date() - as_datetime('2026-01-01').date()).days % 2 == 0 }}"
    actions:
      - action: jebao_doser.dose
        continue_on_error: true
        data:
          config_entry_id: <your pump>
          head: 2
          ml: 4
      - if: "{{ states('sensor.jebao_doser_head_2_last_dose') in ['unknown', 'unavailable'] or (now() - states('sensor.jebao_doser_head_2_last_dose') | as_datetime).total_seconds() > 120 }}"
        then:
          - action: notify.notify
            data:
              message: "Doser: head 2 did not dose at 17:30"
```

## Notes

- `jebao_doser.clear_schedule` deletes the pump's own schedule of a head and switches it off (the clock icon in the Jebao app).
- The vendor app keeps working: the pump stays connected to its cloud.
- Security: anyone who can reach the pump on TCP 12416 can control it. Keep it on an isolated IoT network and allow that port only from Home Assistant.

The integration icon is the icon of the official Jebao Aqua app, used to identify the brand. Not affiliated with Jebao or Gizwits. MIT license.
