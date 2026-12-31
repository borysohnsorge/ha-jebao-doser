"""The bundled pump library, and what it can raise."""

import asyncio

from .gizwits import (
    MAX_DOSE_SECONDS, Dose, Doser, ProtocolError, SchemaError, calibrating, dosing, encode_schedule, interval,
    schedule, schedule_enabled,
)

# everything the library can raise while talking to the pump (ConnectionError is an OSError)
PUMP_ERRORS = (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError, ProtocolError, SchemaError)

__all__ = [
    "MAX_DOSE_SECONDS", "PUMP_ERRORS", "Dose", "Doser", "ProtocolError", "SchemaError", "calibrating", "dosing",
    "encode_schedule", "interval", "schedule", "schedule_enabled",
]
