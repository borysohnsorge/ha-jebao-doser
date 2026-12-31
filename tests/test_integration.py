import asyncio
from datetime import timedelta

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.data_entry_flow import FlowManagerIndexView
from homeassistant.util import dt as dt_util

from custom_components.jebao_doser import coordinator as coord
from custom_components.jebao_doser.gizwits import doser as lib_doser, encode_schedule, schedule

DOMAIN = "jebao_doser"


def eid(hass, entry, platform, key):
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
    assert found, key
    return found


async def press(hass, entry, key):
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, entry, "button", key)}, blocking=True)


async def set_schedule(hass, entry, **data):
    await hass.services.async_call(DOMAIN, "set_schedule", {"config_entry_id": entry.entry_id, **data}, blocking=True)


async def test_config_flow_reads_esp8266_key(hass, pump):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"host": "127.0.0.1"})
    assert result["step_id"] == "details", result.get("errors")


def test_heartbeat_below_module_limit():
    assert lib_doser.PING_INTERVAL < 14


async def test_calibration(hass, entry, pump):
    await hass.services.async_call(
        "number", "set_value", {"entity_id": eid(hass, entry, "number", "calibration_volume"), "value": 20}, blocking=True
    )
    await press(hass, entry, "start_calibration_2")
    assert pump.status["CALSW"] and pump.status["CALSet"] == "校准2" and pump.status["Calib1"] == 20
    assert hass.states.get(eid(hass, entry, "binary_sensor", "calibrating")).state == "on"
    with pytest.raises(HomeAssistantError):
        await press(hass, entry, "start_calibration_3")
    with pytest.raises(HomeAssistantError):
        await press(hass, entry, "dose_1")
    await asyncio.sleep(1)
    await press(hass, entry, "stop_calibration")
    assert not pump.status["CALSW"] and len(pump.cal_runs) == 1
    flow = hass.states.get(eid(hass, entry, "number", "flow_2"))
    assert float(flow.state) == pytest.approx(20 * 60 / pump.cal_runs[0], rel=0.1)
    assert flow.attributes["measured"] is True
    assert float(hass.states.get(eid(hass, entry, "number", "flow_1")).state) == 50


async def test_calibration_refused_with_schedule_on(hass, entry, pump):
    switch = {"entity_id": eid(hass, entry, "switch", "schedule_enabled_3")}
    await hass.services.async_call("switch", "turn_on", switch, blocking=True)
    assert pump.status["Timer3ON"]
    with pytest.raises(HomeAssistantError, match="schedule"):
        await press(hass, entry, "start_calibration_1")
    assert not pump.cal_runs and not pump.status["CALSW"]
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    assert not pump.status["Timer3ON"]


async def test_calibration_time_limit(hass, entry, pump, monkeypatch):
    monkeypatch.setattr(coord, "NOMINAL_ML_PER_MINUTE", 3000)  # limit 0.6 s for 10 ml
    await press(hass, entry, "start_calibration_1")
    await asyncio.sleep(1.5)
    assert not pump.status["CALSW"] and len(pump.cal_runs) == 1
    assert 1 not in entry.runtime_data.flow


async def test_calibration_stop_is_retried(hass, entry, pump):
    await press(hass, entry, "start_calibration_1")
    pump.ignore_stop = 3
    await press(hass, entry, "stop_calibration")
    assert not pump.status["CALSW"]


async def test_calibration_stop_never_confirmed(hass, entry, pump):
    await press(hass, entry, "start_calibration_1")
    pump.ignore_stop = 10
    with pytest.raises(HomeAssistantError, match="unplug"):
        await press(hass, entry, "stop_calibration")
    assert 1 not in entry.runtime_data.flow
    await press(hass, entry, "stop_calibration")
    assert not pump.status["CALSW"]


async def test_unload_stops_calibration(hass, entry, pump):
    await press(hass, entry, "start_calibration_1")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not pump.status["CALSW"]


async def test_set_schedule(hass, entry, pump):
    before = pump.status
    await set_schedule(hass, entry, head=2, doses={"05:00": 10, "08:30": 12}, interval_days=2, enabled=True)
    now = pump.status
    assert schedule(now, 2) == [{"time": "05:00", "amount": 10}, {"time": "08:30", "amount": 12}]
    assert now["IntervalT2"] == 2 and now["Timer2ON"]
    changed = {k for k in now if now[k] != before[k]}
    assert changed == {"CH2SWTime", "IntervalT2", "Timer2ON"}


@pytest.mark.parametrize(
    ("doses", "error"),
    [
        ({"05:00": 101}, HomeAssistantError),
        ({"05:00": 1, "05:30": 1}, HomeAssistantError),
        ({"05:00": 1.5}, vol.Invalid),
        ({"25:00": 1}, vol.Invalid),
        ({}, vol.Invalid),
    ],
)
async def test_set_schedule_rejects(hass, entry, pump, doses, error):
    before = bytes(pump.state)
    with pytest.raises(error):
        await set_schedule(hass, entry, head=1, doses=doses)
    assert bytes(pump.state) == before


def test_encode_schedule_unknown_layout():
    with pytest.raises(ValueError):
        encode_schedule({"05:00": 1}, b"\x07" * 96)
    assert encode_schedule({"05:00": 1}, bytes(96))[20:24] == b"\x05\x00\x00\x01"


async def test_manual_dose_uses_flow(hass, entry, pump):
    entry.runtime_data.flow[1] = 300
    await press(hass, entry, "dose_1")  # 1 ml = 0.2 s
    assert not pump.status["channe1"]


async def open_editor(hass, entry, head):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["type"] == "menu"
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "schedule"})
    return await hass.config_entries.options.async_configure(flow["flow_id"], {"head": str(head)})


def form(*doses, **kw):
    return {
        "doses": [{"time": t, "ml": ml} for t, ml in doses], "interval_days": 0, "enabled": False,
        "max_ml_per_day": 100, **kw,
    }


async def test_schedule_editor(hass, entry, pump):
    flow = await open_editor(hass, entry, 2)
    assert flow["step_id"] == "edit"
    # the form must be serialisable for the frontend, and show the schedule of the pump
    view = FlowManagerIndexView(hass.config_entries.options)
    fields = {f["name"]: f for f in view._prepare_result_json(flow)["data_schema"]}
    assert fields["doses"]["description"]["suggested_value"] == [{"time": "06:05:00", "ml": 10}]
    configure = hass.config_entries.options.async_configure
    before = bytes(pump.state)
    flow = await configure(flow["flow_id"], form(("05:00:00", 10), ("05:30:00", 10)))
    assert flow["errors"] == {"base": "one_per_hour"}
    flow = await configure(flow["flow_id"], form(("05:00:00", 10), ("05:00:00", 10)))
    assert flow["errors"] == {"base": "one_per_hour"}
    flow = await configure(flow["flow_id"], form(("05:00:00", 101)))
    assert flow["errors"] == {"base": "over_limit"}
    assert bytes(pump.state) == before
    flow = await configure(flow["flow_id"], form(("05:00:00", 10), ("17:20:00", 7), interval_days=3, enabled=True))
    assert flow["reason"] == "schedule_written"
    assert schedule(pump.status, 2) == [{"time": "05:00", "amount": 10}, {"time": "17:20", "amount": 7}]
    assert pump.status["IntervalT2"] == 3 and pump.status["Timer2ON"]
    assert schedule(pump.status, 1) == [{"time": "06:05", "amount": 10}]


async def test_schedule_editor_empty(hass, entry, pump):
    flow = await open_editor(hass, entry, 1)
    data = form()
    del data["doses"]
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], data)
    assert flow["reason"] == "schedule_written" and schedule(pump.status, 1) == []


async def test_settings_still_saved(hass, entry, pump):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "settings"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"heads": 4, "ml_per_minute": 42})
    assert flow["type"] == "create_entry" and entry.options["ml_per_minute"] == 42


async def scheduled_dose(hass, entry, pump, monkeypatch, visible, interval_days=0):
    monkeypatch.setattr(coord, "WATCH_INTERVAL", 0.05)
    monkeypatch.setattr(coord, "WATCH_BEFORE", 0.1)
    monkeypatch.setattr(coord, "WATCH_AFTER", 0.3)
    entry.runtime_data.flow[2] = 500
    await set_schedule(hass, entry, head=2, doses={"08:30": 1}, enabled=True, interval_days=interval_days)
    c = entry.runtime_data
    at = dt_util.now().replace(hour=8, minute=30, second=0, microsecond=0)
    c._before_dose(at - timedelta(seconds=0.1))
    assert c._watch_task
    c._at_dose(at)
    state = hass.states.get(eid(hass, entry, "event", "scheduled_dose_2"))
    due = state.attributes.get("event_type")
    if visible:  # the pump changes its status without telling
        pump._bits(1 << 2, 1 << 2)
        await asyncio.sleep(0.2)
        pump._bits(1 << 2, 0)
    await asyncio.wait_for(c._watch_task, 3)
    await hass.async_block_till_done()
    return due, hass.states.get(eid(hass, entry, "event", "scheduled_dose_2")).attributes.get("event_type")


async def test_scheduled_dose_confirmed(hass, entry, pump, monkeypatch):
    assert await scheduled_dose(hass, entry, pump, monkeypatch, True) == ("due", "confirmed")
    assert hass.states.get(eid(hass, entry, "sensor", "last_dose_2")).state != "unknown"


async def test_scheduled_dose_not_reported(hass, entry, pump, monkeypatch):
    assert await scheduled_dose(hass, entry, pump, monkeypatch, False) == ("due", "due")
    assert hass.states.get(eid(hass, entry, "sensor", "last_dose_2")).state == "unknown"


async def test_scheduled_dose_with_interval_is_not_guessed(hass, entry, pump, monkeypatch):
    assert await scheduled_dose(hass, entry, pump, monkeypatch, False, interval_days=2) == (None, None)


async def test_no_event_when_schedule_off(hass, entry, pump):
    await set_schedule(hass, entry, head=2, doses={"08:30": 1}, enabled=False)
    at = dt_util.now().replace(hour=8, minute=30, second=0, microsecond=0)
    entry.runtime_data._at_dose(at)
    assert hass.states.get(eid(hass, entry, "event", "scheduled_dose_2")).state == "unknown"
