"""Events: doses of the schedule stored in the pump."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DoserConfigEntry
from .entity import DoserEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: DoserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    async_add_entities(ScheduledDose(c, "scheduled_dose", h) for h in range(1, c.heads + 1))


class ScheduledDose(DoserEntity, EventEntity):
    """``due``: the schedule says the pump doses now. ``confirmed``: the pump was seen dosing."""

    _attr_translation_key = "scheduled_dose"
    _attr_icon = "mdi:calendar-check"
    _attr_event_types = ["due", "confirmed"]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        listeners = self.coordinator.schedule_listeners
        listeners.append(self._on_event)
        self.async_on_remove(lambda: listeners.remove(self._on_event))

    @property
    def available(self) -> bool:
        return True

    @callback
    def _on_event(self, head: int, kind: str, attributes: dict[str, Any]) -> None:
        if head == self.head:
            self._trigger_event(kind, attributes)
            self.async_write_ha_state()
