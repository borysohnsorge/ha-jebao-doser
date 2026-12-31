"""Local control of Jebao (Gizwits) aquarium dosing pumps, no cloud needed.

Bundled copy of https://github.com/m0s4ik/jebao-doser 0.3.0 (MIT, see LICENSE) with local fixes.
"""

from .doser import (
    MAX_DOSE_SECONDS, Dose, Doser, calibrating, dosing, encode_schedule, interval, schedule, schedule_enabled,
)
from .protocol import DeviceInfo, ProtocolError, discover
from .schema import DataPoints, SchemaError, get_schema, load_file

__all__ = [
    "MAX_DOSE_SECONDS", "DataPoints", "DeviceInfo", "Dose", "Doser", "ProtocolError", "SchemaError",
    "calibrating", "discover", "dosing", "encode_schedule", "get_schema", "interval", "load_file", "schedule", "schedule_enabled",
]
__version__ = "0.3.0+local"
