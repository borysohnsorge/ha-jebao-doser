"""Config flow: the pump's IP is enough, it hands out its own passcode."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import BooleanSelector, NumberSelector, ObjectSelector, SelectSelector

from .const import (
    CONF_HEADS, CONF_ML_PER_MINUTE, DEFAULT_HEADS, DEFAULT_MAX_ML_PER_DAY, DEFAULT_ML_PER_MINUTE, DOMAIN, MAX_HEADS,
)
from .coordinator import DoserCoordinator, schema_cache
from .lib import Doser, ProtocolError, SchemaError, interval, schedule, schedule_enabled

HEADS = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_HEADS))


class DoserConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._heads = DEFAULT_HEADS
        self._model: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
            doser = Doser(host, cache_dir=schema_cache(self.hass))
            try:
                await doser.read()
            except SchemaError:
                errors["base"] = "no_schema"
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ProtocolError):
                errors["base"] = "cannot_connect"
            else:
                self._host = host
                self._heads = doser.schema.heads or DEFAULT_HEADS
                self._model = doser.schema.product_name
                return await self.async_step_details()
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema({vol.Required(CONF_HOST): str}), errors=errors
        )

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=user_input["name"], data={CONF_HOST: self._host, CONF_HEADS: user_input[CONF_HEADS]}
            )
        return self.async_show_form(
            step_id="details",
            data_schema=vol.Schema(
                {
                    vol.Required("name", default="Jebao Doser"): str,
                    vol.Required(CONF_HEADS, default=self._heads): HEADS,
                }
            ),
            description_placeholders={"model": self._model or "?"},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DoserOptionsFlow()


DOSES = ObjectSelector(
    {
        "multiple": True,
        "label_field": "time",
        "description_field": "ml",
        "translation_key": "doses",
        "fields": {
            "time": {"required": True, "selector": {"time": {}}},
            "ml": {
                "required": True,
                "selector": {"number": {"min": 1, "max": 9999, "step": 1, "unit_of_measurement": "mL", "mode": "box"}},
            },
        },
    }
)
EDIT_SCHEMA = vol.Schema(
    {
        vol.Optional("doses"): DOSES,
        vol.Required("interval_days"): vol.All(
            NumberSelector({"min": 0, "max": 30, "step": 1, "mode": "box"}), vol.Coerce(int)
        ),
        vol.Required("enabled"): BooleanSelector(),
        vol.Required("max_ml_per_day"): vol.All(
            NumberSelector({"min": 1, "max": 9999, "step": 1, "unit_of_measurement": "mL", "mode": "box"}),
            vol.Coerce(int),
        ),
    }
)


class DoserOptionsFlow(OptionsFlow):
    """Integration settings, and an editor for the schedule stored in the pump."""

    _head = 1

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["schedule", "settings"])

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o, d = self.config_entry.options, self.config_entry.data
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HEADS, default=o.get(CONF_HEADS, d.get(CONF_HEADS, DEFAULT_HEADS))): HEADS,
                    vol.Required(CONF_ML_PER_MINUTE, default=o.get(CONF_ML_PER_MINUTE, DEFAULT_ML_PER_MINUTE)): vol.All(
                        vol.Coerce(float), vol.Range(min=1, max=500)
                    ),
                }
            ),
        )

    def _coordinator(self) -> DoserCoordinator | None:
        """The coordinator, if the pump is connected and its status is known."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return None
        coordinator: DoserCoordinator = self.config_entry.runtime_data
        return coordinator if coordinator.connected and coordinator.data else None

    async def async_step_schedule(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick a head. Its current schedule is shown next to its number."""
        if (coordinator := self._coordinator()) is None:
            return self.async_abort(reason="not_connected")
        if user_input is not None:
            self._head = int(user_input["head"])
            return await self.async_step_edit()
        options = []
        for head in range(1, coordinator.heads + 1):
            doses = schedule(coordinator.data, head)
            plan = f"{len(doses)} × / {sum(d['amount'] for d in doses)} ml" if doses else "-"
            mark = "✓" if schedule_enabled(coordinator.data, head) else "✗"
            options.append({"value": str(head), "label": f"{head}: {plan} {mark}"})
        return self.async_show_form(
            step_id="schedule",
            data_schema=vol.Schema(
                {vol.Required("head", default=str(self._head)): SelectSelector({"options": options, "mode": "list"})}
            ),
        )

    async def async_step_edit(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the doses of a head and write them to the pump."""
        if (coordinator := self._coordinator()) is None:
            return self.async_abort(reason="not_connected")
        head = self._head
        errors: dict[str, str] = {}
        details = ""
        if user_input is not None:
            items = user_input.get("doses") or []
            doses = {item["time"][:5]: int(item["ml"]) for item in items}
            total = sum(doses.values())
            if len({at[:2] for at in doses}) != len(items):
                errors["base"] = "one_per_hour"
            elif total > user_input["max_ml_per_day"]:
                errors["base"], details = "over_limit", str(total)
            else:
                try:
                    await coordinator.async_set_schedule(
                        head, doses, user_input["interval_days"], user_input["enabled"], user_input["max_ml_per_day"]
                    )
                except HomeAssistantError as err:
                    errors["base"], details = "not_written", str(err)
                else:
                    return self.async_abort(
                        reason="schedule_written",
                        description_placeholders={"head": str(head), "count": str(len(doses)), "total": str(total)},
                    )
            values = user_input
        else:
            data = coordinator.data
            doses_now = schedule(data, head)
            values = {
                "doses": [{"time": f"{d['time']}:00", "ml": d["amount"]} for d in doses_now],
                "interval_days": interval(data, head) or 0,
                "enabled": schedule_enabled(data, head),
                "max_ml_per_day": max(DEFAULT_MAX_ML_PER_DAY, sum(d["amount"] for d in doses_now)),
            }
        return self.async_show_form(
            step_id="edit",
            data_schema=self.add_suggested_values_to_schema(EDIT_SCHEMA, values),
            errors=errors,
            description_placeholders={"head": str(head), "details": details},
        )
