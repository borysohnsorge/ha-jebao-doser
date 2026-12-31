"""Holds the pump status pushed over the local connection."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from homeassistant.exceptions import HomeAssistantError

from .const import (
    CONF_HEADS, CONF_ML_PER_MINUTE, DEFAULT_CALIBRATION_ML, DEFAULT_HEADS, DEFAULT_ML_PER_MINUTE, DOMAIN,
    NOMINAL_ML_PER_MINUTE,
)
from .lib import (
    MAX_DOSE_SECONDS, PUMP_ERRORS, Dose, Doser, calibrating, dosing, encode_schedule, interval, schedule,
    schedule_enabled,
)

CONFIRM_TIMEOUT = 3
STOP_ATTEMPTS = 4
STOP_RETRY_DELAY = 1

CAL_STOP_ATTEMPTS = 10
WATCH_INTERVAL = 1
WATCH_BEFORE = 30  # seconds before a scheduled dose
WATCH_AFTER = 60  # and after its expected end: the clock of the pump may be off

_LOGGER = logging.getLogger(__name__)


def schema_cache(hass: HomeAssistant) -> str:
    return hass.config.path(".storage", DOMAIN)


@dataclass
class Calibration:
    """A calibration run in progress."""

    head: int
    ml: int
    started: float
    limit: float
    timer: asyncio.TimerHandle | None = None


class DoserCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """No polling: the pump pushes its full status after every change."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.heads: int = entry.options.get(CONF_HEADS, entry.data.get(CONF_HEADS, DEFAULT_HEADS))
        self.last_dose: dict[int, Dose] = {}
        self.ml_per_minute: float = entry.options.get(CONF_ML_PER_MINUTE, DEFAULT_ML_PER_MINUTE)
        self.manual_ml: dict[int, float] = {}
        self.flow: dict[int, float] = {}  # measured ml/min of each head, set by calibration
        self.calibration_ml: int = DEFAULT_CALIBRATION_ML
        self.calibration: Calibration | None = None
        self._cal_lock = asyncio.Lock()
        self._status_count = 0
        self._watched: dict[int, float] = {}  # head -> loop time until which its scheduled dose is awaited
        self._watch_task: asyncio.Task | None = None
        # called with head, event type and attributes of scheduled doses
        self.schedule_listeners: list[Callable[[int, str, dict[str, Any]], None]] = []
        self._dosing: set[int] = set()
        self.doser = Doser(
            entry.data[CONF_HOST],
            cache_dir=schema_cache(hass),
            on_status=self._on_status,
            on_dose=self._on_dose,
            on_connection=self._on_connection,
        )

    @property
    def connected(self) -> bool:
        return self.doser.connected

    @callback
    def _on_dose(self, dose: Dose) -> None:
        self.last_dose[dose.head] = dose
        if self._watched.pop(dose.head, None) is not None and dose.head not in self._dosing:
            self._schedule_event(dose.head, "confirmed", {"duration": dose.duration})

    @callback
    def _on_status(self, status: dict[str, Any]) -> None:
        self._status_count += 1
        self.async_set_updated_data(status)

    @callback
    def _on_connection(self, connected: bool) -> None:
        self.async_update_listeners()

    async def async_dose(self, head: int, ml: float | None = None, seconds: float | None = None) -> None:
        """Run a head for ``seconds``, or long enough for ``ml`` at the configured flow."""
        if not 1 <= head <= self.heads:
            raise HomeAssistantError(f"Head {head} does not exist")
        if seconds is None:
            seconds = (ml or 0) * 60.0 / self.flow.get(head, self.ml_per_minute)
        if not 0 < seconds <= MAX_DOSE_SECONDS:
            raise HomeAssistantError(f"Dose must last between 0 and {MAX_DOSE_SECONDS} s (asked {seconds:.1f} s)")
        if self.calibration or calibrating(self.data or {}):
            raise HomeAssistantError("The pump is being calibrated")
        if head in self._dosing:
            raise HomeAssistantError(f"Head {head} is already dosing")
        if not self.connected:
            raise HomeAssistantError("Pump not connected")
        self._dosing.add(head)
        started = asyncio.Event()
        remove = self.async_add_listener(lambda: dosing(self.data or {}, head) and started.set())
        error: Exception | None = None
        try:
            # the pump confirms by reporting the head as running: without it, stop and say so
            await self.doser.write(**{f"channe{head}": True})
            try:
                await asyncio.wait_for(started.wait(), CONFIRM_TIMEOUT)
            except TimeoutError:
                raise HomeAssistantError(f"The pump did not confirm head {head} started") from None
            await asyncio.sleep(seconds)
        except PUMP_ERRORS as err:
            error = err
            raise HomeAssistantError(f"Pump not reachable: {err}") from err
        finally:
            remove()
            # shielded: the stop must reach the pump even if the service call is cancelled
            if not await asyncio.shield(self._stop(head)):
                raise HomeAssistantError(
                    f"Could not stop head {head}: the pump may still be running, check it"
                ) from error

    async def _stop(self, head: int) -> bool:
        """Switch a head off, retrying until the pump reports it stopped. Always frees the head."""
        try:
            for attempt in range(1, STOP_ATTEMPTS + 1):
                stopped = asyncio.Event()
                remove = self.async_add_listener(lambda: not dosing(self.data or {}, head) and stopped.set())
                try:
                    await self.doser.write(**{f"channe{head}": False})
                    try:
                        await asyncio.wait_for(stopped.wait(), CONFIRM_TIMEOUT)
                        return True
                    except TimeoutError:
                        # no new status: fine if the last one already shows the head off
                        if self.data is not None and not dosing(self.data, head):
                            return True
                        _LOGGER.warning("Head %s: stop not confirmed (attempt %s/%s)", head, attempt, STOP_ATTEMPTS)
                except PUMP_ERRORS as err:
                    _LOGGER.warning("Head %s: stop failed (attempt %s/%s): %s", head, attempt, STOP_ATTEMPTS, err)
                finally:
                    remove()
                if attempt < STOP_ATTEMPTS:
                    await asyncio.sleep(STOP_RETRY_DELAY)
            _LOGGER.error("Could not stop head %s after %s attempts: the pump may still be running", head, STOP_ATTEMPTS)
            return False
        finally:
            self._dosing.discard(head)

    async def async_clear_schedule(self, head: int) -> None:
        """Delete the pump's own schedule of a head and switch it off (as in the vendor app)."""
        if not 1 <= head <= self.heads:
            raise HomeAssistantError(f"Head {head} does not exist")
        try:
            await self.doser.clear_schedule(head)
        except PUMP_ERRORS as err:
            raise HomeAssistantError(f"Pump not reachable: {err}") from err

    # ---- confirmed writes ------------------------------------------------

    async def _confirm(self, check: Callable[[dict[str, Any]], bool], values: dict[str, Any], attempts: int) -> bool:
        """Write ``values`` and read back until ``check`` accepts the pump's status."""
        for attempt in range(1, attempts + 1):
            fresh = asyncio.Event()

            try:
                await self.doser.write(**values)
                await asyncio.sleep(0.2)
                count = self._status_count

                def updated() -> None:
                    # only a status received after the write counts, not the last known one
                    if self._status_count > count and check(self.data or {}):
                        fresh.set()

                remove = self.async_add_listener(updated)
                try:
                    await self.doser.refresh()
                    await asyncio.wait_for(fresh.wait(), CONFIRM_TIMEOUT)
                    return True
                finally:
                    remove()
            except PUMP_ERRORS as err:
                _LOGGER.warning("Write not confirmed (attempt %s/%s): %s", attempt, attempts, err or type(err).__name__)
            if attempt < attempts:
                await asyncio.sleep(STOP_RETRY_DELAY)
        return False

    def _check_head(self, head: int) -> dict[str, Any]:
        if not 1 <= head <= self.heads:
            raise HomeAssistantError(f"Head {head} does not exist")
        if not self.connected or not self.data:
            raise HomeAssistantError("Pump not connected")
        return self.data

    async def async_set_schedule_enabled(self, head: int, enabled: bool) -> None:
        self._check_head(head)
        if enabled and self.calibration:
            raise HomeAssistantError("The pump is being calibrated")
        if not await self._confirm(lambda s: schedule_enabled(s, head) == enabled, {f"Timer{head}ON": enabled}, 3):
            raise HomeAssistantError(f"The pump did not confirm the schedule switch of head {head}")

    async def async_set_schedule(
        self, head: int, doses: dict[str, int], interval_days: int | None, enabled: bool | None, max_ml_per_day: int
    ) -> None:
        """Replace the pump's own schedule of a head."""
        data = self._check_head(head)
        total = sum(doses.values())
        if total > max_ml_per_day:
            raise HomeAssistantError(f"{total} ml per day is over the limit of {max_ml_per_day} ml")
        key = f"CH{head}SWTime"
        try:
            values: dict[str, Any] = {key: encode_schedule(doses, data[key])}
        except (KeyError, ValueError) as err:
            raise HomeAssistantError(f"Schedule not accepted: {err}") from err
        if interval_days is not None:
            values[f"IntervalT{head}"] = interval_days
        if enabled is not None:
            if enabled and self.calibration:
                raise HomeAssistantError("The pump is being calibrated")
            values[f"Timer{head}ON"] = enabled
        if not await self._confirm(lambda s: all(s.get(k) == v for k, v in values.items()), values, 3):
            raise HomeAssistantError(f"The pump did not confirm the new schedule of head {head}: check it")

    # ---- calibration -----------------------------------------------------
    # The pump runs from CALSW on to CALSW off and stores that time (time1) as the time
    # needed for Calib1 ml on the head selected by CALSet. The user stops it by hand.

    async def async_start_calibration(self, head: int) -> None:
        async with self._cal_lock:
            data = self._check_head(head)
            if not {"CALSW", "CALSet", "Calib1"} <= data.keys():
                raise HomeAssistantError("This pump model has no calibration")
            if self.calibration or calibrating(data):
                raise HomeAssistantError("A calibration is already running")
            if self._dosing or any(dosing(data, h) for h in range(1, self.heads + 1)):
                raise HomeAssistantError("A head is running: wait until it stops")
            if any(schedule_enabled(data, h) and schedule(data, h) for h in range(1, self.heads + 1)):
                raise HomeAssistantError("Switch off the schedule of every head first")
            ml = self.calibration_ml
            attr = next(a for a in self.doser.schema.attrs if a["name"] == "CALSet")
            names = attr.get("enum") or []
            selected = names[head - 1] if head <= len(names) else head - 1
            if not await self._confirm(
                lambda s: s.get("Calib1") == ml and s.get("CALSet") == selected, {"Calib1": ml, "CALSet": head - 1}, 3
            ):
                raise HomeAssistantError("The pump did not accept the calibration settings")
            limit = min(240.0, ml * 60 / NOMINAL_ML_PER_MINUTE * 3)
            self.calibration = cal = Calibration(head, ml, time.monotonic(), limit)
            cal.timer = self.hass.loop.call_later(limit, self._calibration_timeout)
            try:
                # one attempt: a repeated start would spoil the measured time
                if not await self._confirm(calibrating, {"CALSW": True}, 1):
                    raise HomeAssistantError(f"The pump did not confirm the calibration of head {head}")
            except BaseException:
                await asyncio.shield(self._end_calibration())
                raise
            self.async_update_listeners()

    @callback
    def _calibration_timeout(self) -> None:
        self.hass.async_create_task(self.async_abort_calibration("time limit reached"))

    async def _end_calibration(self) -> bool:
        cal, self.calibration = self.calibration, None
        if cal and cal.timer:
            cal.timer.cancel()
        stopped = await self._confirm(lambda s: not calibrating(s), {"CALSW": False}, CAL_STOP_ATTEMPTS)
        if not stopped:
            _LOGGER.error("Calibration stop not confirmed: the pump may still be running")
            self._notify("**The pump did not confirm the stop and may still be running. Unplug it.**")
        self.async_update_listeners()
        return stopped

    async def async_stop_calibration(self) -> None:
        """The cylinder shows the set volume: stop, and keep the measured flow."""
        cal, now = self.calibration, time.monotonic()
        stopped = await asyncio.shield(self._end_calibration())
        if not stopped:
            raise HomeAssistantError("Could not stop the calibration: the pump may still be running, unplug it")
        if cal is None:
            return
        seconds = now - cal.started
        self.flow[cal.head] = round(cal.ml * 60 / seconds, 1)
        self._notify(
            f"Head {cal.head}: {cal.ml} ml in {seconds:.1f} s ({self.flow[cal.head]} ml/min). "
            f"Time stored in the pump: {(self.data or {}).get('time1')} s. "
            "Check it with a dose into a measuring cylinder."
        )
        self.async_update_listeners()

    async def async_abort_calibration(self, reason: str) -> None:
        cal = self.calibration
        if cal is None:
            return
        await asyncio.shield(self._end_calibration())
        self._notify(f"Calibration of head {cal.head} aborted ({reason}). Repeat it: the pump may have stored a wrong time.")

    def _notify(self, message: str) -> None:
        persistent_notification.async_create(
            self.hass, message, title="Jebao Doser", notification_id=f"{DOMAIN}_{self.config_entry.entry_id}"
        )

    # ---- doses of the pump's own schedule --------------------------------
    # The pump does not push them. So its status is read every second around the time of a
    # dose: if the pump shows the head running, the dose is confirmed (and is the last dose).

    def async_track_schedule(self) -> Callable[[], None]:
        """Follow the schedule stored in the pump. Returns a function that stops it."""
        stops = [
            async_track_time_change(self.hass, self._before_dose, second=60 - WATCH_BEFORE),
            async_track_time_change(self.hass, self._at_dose, second=0),
        ]

        def stop() -> None:
            for remove in stops:
                remove()
            if self._watch_task:
                self._watch_task.cancel()

        return stop

    def _scheduled(self, at: datetime) -> dict[int, int]:
        """Heads with a dose at this minute, and its ml."""
        data = self.data or {}
        if not data.get("switch"):
            return {}
        clock = dt_util.as_local(at).strftime("%H:%M")
        return {
            head: d["amount"]
            for head in range(1, self.heads + 1)
            if schedule_enabled(data, head)
            for d in schedule(data, head)
            if d["time"] == clock
        }

    @callback
    def _before_dose(self, now: datetime) -> None:
        for head, ml in self._scheduled(now + timedelta(seconds=WATCH_BEFORE)).items():
            seconds = ml * 60 / self.flow.get(head, self.ml_per_minute)
            self._watched[head] = self.hass.loop.time() + WATCH_BEFORE + seconds + WATCH_AFTER
        if self._watched and (self._watch_task is None or self._watch_task.done()):
            self._watch_task = self.config_entry.async_create_background_task(
                self.hass, self._watch(), "jebao_doser scheduled doses"
            )

    @callback
    def _at_dose(self, now: datetime) -> None:
        for head, ml in self._scheduled(now).items():
            # with an interval, the pump does not tell on which days it doses
            if not interval(self.data or {}, head):
                self._schedule_event(head, "due", {"ml": ml, "pump_connected": self.connected})

    async def _watch(self) -> None:
        while self._watched:
            try:
                await self.doser.refresh()
            except PUMP_ERRORS as err:
                _LOGGER.debug("Status read failed: %s", err)
            await asyncio.sleep(WATCH_INTERVAL)
            now = self.hass.loop.time()
            for head, until in list(self._watched.items()):
                if now > until and not dosing(self.data or {}, head):
                    self._watched.pop(head, None)

    @callback
    def _schedule_event(self, head: int, kind: str, attributes: dict[str, Any]) -> None:
        for listener in list(self.schedule_listeners):
            listener(head, kind, attributes)
