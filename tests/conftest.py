import asyncio

import pytest
import pytest_socket
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jebao_doser import coordinator as coord

from .fake_pump import FakePump

DOMAIN = "jebao_doser"


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, socket_enabled):
    pytest_socket.socket_allow_hosts(["127.0.0.1"])


@pytest.fixture
async def pump(monkeypatch):
    fake = FakePump()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    init = coord.Doser.__init__
    monkeypatch.setattr(coord.Doser, "__init__", lambda self, host, **kw: init(self, host, port=port, **kw))
    monkeypatch.setattr(coord, "CONFIRM_TIMEOUT", 0.5)
    monkeypatch.setattr(coord, "STOP_RETRY_DELAY", 0.05)
    yield fake
    server.close()


@pytest.fixture
async def entry(hass, pump):
    entry = MockConfigEntry(domain=DOMAIN, title="Doser", data={"host": "127.0.0.1", "heads": 4})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    for _ in range(100):
        await asyncio.sleep(0.02)
        if entry.runtime_data.data:
            break
    assert entry.runtime_data.data
    await hass.async_block_till_done()
    yield entry
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)
