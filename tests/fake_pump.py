"""A fake Gizwits doser on a local TCP port, laid out like an ESP8266 module."""

import asyncio
import time

from custom_components.jebao_doser.gizwits.protocol import build_packet, read_packet
from custom_components.jebao_doser.gizwits.schema import BUNDLED, load_file

SCHEMA_FILE = next(BUNDLED.glob("*.json"))
IDLE_LIMIT = 14


class FakePump:
    def __init__(self) -> None:
        self.dp = load_file(SCHEMA_FILE)
        self.key = SCHEMA_FILE.stem.encode()
        self.pos = {a["name"]: a["position"] for a in self.dp.attrs}
        self.state = bytearray(self.dp.length)
        self.cal_runs: list[float] = []
        self.ignore_stop = 0
        self._cal_start: float | None = None
        self._bits(1, 1)
        for h in range(1, 5):
            off = self.pos[f"CH{h}SWTime"]["byte_offset"]
            self.state[off : off + 96] = b"".join(bytes([i, 5, 0, 10 if i == 6 else 0]) for i in range(24))

    def _bits(self, mask: int, value: int) -> None:
        size = self.dp._groups[0]
        word = int.from_bytes(self.state[:size], "big") & ~mask | value
        self.state[:size] = word.to_bytes(size, "big")

    @property
    def status(self) -> dict:
        return self.dp.decode(bytes(self.state))

    def _write(self, body: bytes) -> None:
        n = (max(a["id"] for a in self.dp.writable) + 8) // 8
        flags, data = int.from_bytes(body[:n], "big"), body[n:]
        for a in self.dp.writable:
            if not flags >> a["id"] & 1:
                continue
            pos = a["position"]
            off = pos["byte_offset"]
            if pos["unit"] == "bit":
                size = self.dp._groups[off]
                mask = ((1 << pos["len"]) - 1) << pos["bit_offset"]
                value = int.from_bytes(data[off : off + size], "big") & mask
                if a["name"] == "CALSW" and not value and self.ignore_stop:
                    self.ignore_stop -= 1
                    continue
                self._bits(mask, value)
            else:
                self.state[off : off + pos["len"]] = data[off : off + pos["len"]]
        on = self.status["CALSW"]
        if on and self._cal_start is None:
            self._cal_start = time.monotonic()
        elif not on and self._cal_start is not None:
            self.cal_runs.append(time.monotonic() - self._cal_start)
            self._cal_start = None

    async def handle(self, reader, writer) -> None:
        def send(cmd, payload=b""):
            writer.write(build_packet(cmd, payload))

        try:
            while True:
                cmd, p = await asyncio.wait_for(read_packet(reader), IDLE_LIMIT)
                if cmd == 0x06:
                    send(0x07, b"\0\x03abc")
                elif cmd == 0x08:
                    send(0x09, b"\0")
                elif cmd == 0x13:
                    versions = b"00ESP826" b"04020037" b"03010100" b"03030000" b"00000000" + bytes(8)
                    send(0x14, versions + b"\0\x20" + self.key)
                elif cmd == 0x15:
                    send(0x16)
                elif cmd == 0x93 and p[4] == 2:
                    send(0x94, p[:4] + b"\x03" + bytes(self.state))
                elif cmd == 0x93 and p[4] == 1:
                    self._write(p[5:])
                    send(0x91, b"\x04" + bytes(self.state))
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError):
            pass
        finally:
            writer.close()
