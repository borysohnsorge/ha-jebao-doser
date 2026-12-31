"""Local control of Jebao (Gizwits) aquarium dosing pumps."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DEFAULT_MAX_ML_PER_DAY, DOMAIN
from .coordinator import DoserCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.EVENT, Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]

type DoserConfigEntry = ConfigEntry[DoserCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
DOSE_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("head"): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
        vol.Exclusive("ml", "amount"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=100)),
        vol.Exclusive("seconds", "amount"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=120)),
    }
)

CLEAR_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("head"): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
    }
)


def _doses(value: dict) -> dict[str, int]:
    """{"05:00": 10} with whole ml; times are normalised to HH:MM."""
    if not isinstance(value, dict) or not value:
        raise vol.Invalid('expected times and ml, e.g. {"05:00": 10}')
    out: dict[str, int] = {}
    for at, ml in value.items():
        key = cv.time(at).strftime("%H:%M")
        if key in out:
            raise vol.Invalid(f"{key} is given twice")
        if isinstance(ml, bool) or not isinstance(ml, (int, float)) or ml != int(ml):
            raise vol.Invalid(f"{key}: whole ml only")
        out[key] = vol.Range(min=1, max=9999)(int(ml))
    return out


SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("head"): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
        vol.Required("doses"): _doses,
        vol.Optional("interval_days"): vol.All(vol.Coerce(int), vol.Range(min=0, max=30)),
        vol.Optional("enabled"): cv.boolean,
        vol.Optional("max_ml_per_day", default=DEFAULT_MAX_ML_PER_DAY): vol.All(vol.Coerce(int), vol.Range(min=1)),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def dose(call: ServiceCall) -> None:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or not hasattr(entry, "runtime_data"):
            raise ServiceValidationError("Unknown or not loaded Jebao doser")
        if "ml" not in call.data and "seconds" not in call.data:
            raise ServiceValidationError("Give either ml or seconds")
        await entry.runtime_data.async_dose(call.data["head"], call.data.get("ml"), call.data.get("seconds"))

    async def clear_schedule(call: ServiceCall) -> None:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or not hasattr(entry, "runtime_data"):
            raise ServiceValidationError("Unknown or not loaded Jebao doser")
        await entry.runtime_data.async_clear_schedule(call.data["head"])

    async def set_schedule(call: ServiceCall) -> None:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or not hasattr(entry, "runtime_data"):
            raise ServiceValidationError("Unknown or not loaded Jebao doser")
        d = call.data
        await entry.runtime_data.async_set_schedule(
            d["head"], d["doses"], d.get("interval_days"), d.get("enabled"), d["max_ml_per_day"]
        )

    hass.services.async_register(DOMAIN, "set_schedule", set_schedule, schema=SCHEDULE_SCHEMA)
    hass.services.async_register(DOMAIN, "dose", dose, schema=DOSE_SCHEMA)
    hass.services.async_register(DOMAIN, "clear_schedule", clear_schedule, schema=CLEAR_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DoserConfigEntry) -> bool:
    coordinator = DoserCoordinator(hass, entry)
    entry.runtime_data = coordinator
    coordinator.doser.start()
    entry.async_on_unload(entry.add_update_listener(_reload))

    async def stopping(_event) -> None:
        await coordinator.async_abort_calibration("Home Assistant is stopping")

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stopping))
    entry.async_on_unload(coordinator.async_track_schedule())
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DoserConfigEntry) -> bool:
    await entry.runtime_data.async_abort_calibration("integration reloaded")
    await entry.runtime_data.doser.stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _reload(hass: HomeAssistant, entry: DoserConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
