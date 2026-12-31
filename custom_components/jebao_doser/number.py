"""Numbers remembered across restarts: manual dose and flow of each head, calibration volume."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DoserConfigEntry
from .const import DEFAULT_CALIBRATION_ML, DEFAULT_MANUAL_ML, MAX_MANUAL_ML
from .entity import DoserEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: DoserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    entities: list[RestoreNumber] = [CalibrationVolume(c, "calibration_volume")]
    for h in range(1, c.heads + 1):
        entities += [ManualDose(c, "manual_dose", h), Flow(c, "flow", h)]
    async_add_entities(entities)


class ManualDose(DoserEntity, RestoreNumber):
    _attr_translation_key = "manual_dose"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0.5
    _attr_native_max_value = MAX_MANUAL_ML
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfVolume.MILLILITERS
    _attr_mode = NumberMode.BOX

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        value = last.native_value if last and last.native_value else DEFAULT_MANUAL_ML
        self.coordinator.manual_ml[self.head] = value

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> float:
        return self.coordinator.manual_ml.get(self.head, DEFAULT_MANUAL_ML)

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.manual_ml[self.head] = value
        self.async_write_ha_state()


class Flow(DoserEntity, RestoreNumber):
    """Measured flow of a head, used for doses started from Home Assistant. Set by the calibration."""

    _attr_translation_key = "flow"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = 500
    _attr_native_step = 0.1
    _attr_native_unit_of_measurement = "mL/min"
    _attr_mode = NumberMode.BOX

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        # only a value the user or a calibration set: otherwise follow the integration option
        state = await self.async_get_last_state()
        if last and last.native_value and state and state.attributes.get("measured"):
            self.coordinator.flow[self.head] = last.native_value

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> float:
        return self.coordinator.flow.get(self.head, self.coordinator.ml_per_minute)

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        return {"measured": self.head in self.coordinator.flow}

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.flow[self.head] = value
        self.async_write_ha_state()


class CalibrationVolume(DoserEntity, RestoreNumber):
    """Volume at which the user stops the calibration (the pump takes 10, 20 ... 100 ml)."""

    _attr_translation_key = "calibration_volume"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 10
    _attr_native_max_value = 100
    _attr_native_step = 10
    _attr_native_unit_of_measurement = UnitOfVolume.MILLILITERS
    _attr_mode = NumberMode.BOX

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        self.coordinator.calibration_ml = int(last.native_value) if last and last.native_value else DEFAULT_CALIBRATION_ML

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> int:
        return self.coordinator.calibration_ml

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.calibration_ml = round(value / 10) * 10
        self.async_write_ha_state()
