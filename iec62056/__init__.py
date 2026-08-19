"""Read IEC 62056-21 Mode C electricity meters over a serial line.

The protocol is generic; the OBIS name map and the observed handshake
quirks were validated against a MAKEL T715 three-phase meter over both an
optical probe and a USB-RS485 converter.
"""

from .obis import compact, parse_dump
from .protocol import ProtocolError, SPEED_CODES, read_meter

__version__ = "1.0.0"

__all__ = [
    "ProtocolError",
    "SPEED_CODES",
    "compact",
    "parse_dump",
    "read_meter",
    "__version__",
]
