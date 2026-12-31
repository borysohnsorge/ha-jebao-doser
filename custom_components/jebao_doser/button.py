"""Buttons: manual dose, calibration start (per head) and calibration stop."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DoserConfigEntry
from .const import DEFAULT_MANUAL_ML
from .entity import DoserEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: DoserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    entities: list[ButtonEntity] = [StopCalibrationButton(c, "stop_calibration")]
    for h in range(1, c.heads + 1):
        entities += [DoseButton(c, "dose", h), StartCalibrationButton(c, "start_calibration", h)]
    async_add_entities(entities)


class DoseButton(DoserEntity, ButtonEntity):
    _attr_translation_key = "dose"
    _attr_icon = "mdi:water-plus"

    async def async_press(self) -> None:
        await self.coordinator.async_dose(self.head, ml=self.coordinator.manual_ml.get(self.head, DEFAULT_MANUAL_ML))


class StartCalibrationButton(DoserEntity, ButtonEntity):
    """Starts the head. It runs until the stop button is pressed (or the time limit)."""

    _attr_translation_key = "start_calibration"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:beaker-outline"

    async def async_press(self) -> None:
        await self.coordinator.async_start_calibration(self.head)


class StopCalibrationButton(DoserEntity, ButtonEntity):
    _attr_translation_key = "stop_calibration"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:stop-circle"

    @property
    def available(self) -> bool:
        return True  # a stop must always be possible to send

    async def async_press(self) -> None:
        await self.coordinator.async_stop_calibration()
