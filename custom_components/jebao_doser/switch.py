"""Switches: the pump's own schedule of each head."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DoserConfigEntry
from .entity import DoserEntity
from .lib import schedule_enabled


async def async_setup_entry(
    hass: HomeAssistant, entry: DoserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    async_add_entities(ScheduleSwitch(c, "schedule_enabled", h) for h in range(1, c.heads + 1))


class ScheduleSwitch(DoserEntity, SwitchEntity):
    _attr_translation_key = "schedule_enabled"
    _attr_icon = "mdi:calendar-clock"

    @property
    def is_on(self) -> bool:
        return schedule_enabled(self.coordinator.data or {}, self.head)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_schedule_enabled(self.head, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_schedule_enabled(self.head, False)
