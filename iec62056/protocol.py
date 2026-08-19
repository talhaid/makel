"""IEC 62056-21 Mode C client.

Exchange, as implemented here:

    1. Open the port at 300 baud, 7E1, and send the request message
       ``/?!`` (or ``/?<address>!`` when several meters share the line).
    2. The meter answers with an identification message of the form
       ``/XXXZ<ident>``, where ``XXX`` is the manufacturer ID and ``Z`` is
       the baud rate identification character.
    3. Acknowledge with ``<ACK>0Z0`` to request the negotiated speed, then
       switch the local port to that speed.
    4. Read the OBIS data block, which terminates with ``!``.
"""

from __future__ import annotations

import re
import sys
import time

import serial

try:  # RS485 direction control is not available on every platform/backend.
    from serial.rs485 import RS485Settings
except ImportError:  # pragma: no cover - depends on the pyserial build
    RS485Settings = None

#: Baud rate identification character -> line speed.
SPEED_CODES = {"0": 300, "1": 600, "2": 1200, "3": 2400, "4": 4800, "5": 9600, "6": 19200}

#: Speeds retried, in order, when the negotiated one yields an empty block.
FALLBACK_CODES = ("6", "5")

#: Address prefix used when targeting one meter on a shared bus. The tested
#: meters expect the manufacturer ID to be repeated here.
ADDRESS_PREFIX = "MSY"

_HANDSHAKE_BAUD = 300
#: Some converters never see the 300 baud reply; retry the request here.
_IDENT_RETRY_BAUD = 9600

_PRINTABLE = set(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}

_BAUD_CHAR = re.compile(r"^/[A-Za-z]{3}([0-6])")
_BAUD_BRACKET = re.compile(r"<([0-6])>")


class ProtocolError(RuntimeError):
    """The meter did not complete the Mode C exchange."""


def _log(debug, message):
    # stderr, so that piping stdout stays valid JSON even with --debug on.
    if debug:
        print(message, file=sys.stderr)


def _decode(raw: bytes) -> str:
    """Drop control bytes such as the leading STX/SOH some meters emit."""
    return "".join(chr(b) for b in raw if b in _PRINTABLE)


def open_port(port: str, baud: int, use_rts: bool = False) -> serial.Serial:
    """Open ``port`` at ``baud`` with the 7E1 framing the standard mandates."""
    handle = serial.Serial(
        port=port,
        baudrate=baud,
        bytesize=serial.SEVENBITS,
        parity=serial.PARITY_EVEN,
        stopbits=serial.STOPBITS_ONE,
        timeout=2,
        write_timeout=2,
    )
    if use_rts:
        if RS485Settings is None:
            raise ProtocolError("This pyserial build has no RS485 support; drop --rs485-rts.")
        handle.rs485_mode = RS485Settings(
            rts_level_for_tx=True,
            rts_level_for_rx=False,
            delay_before_tx=0,
            delay_before_rx=0,
        )
    return handle


def speed_code_from_ident(ident: str) -> str | None:
    """Extract the baud rate identification character from an ident message.

    ``/MSY6<2>---(T715.K0Y.0000)`` yields ``"6"``: the fourth character,
    immediately after the three-character manufacturer ID. A bracketed
    ``<n>`` form is accepted as a fallback, as is a trailing digit, because
    not every meter follows the standard layout here.
    """
    for pattern in (_BAUD_CHAR, _BAUD_BRACKET):
        match = pattern.search(ident)
        if match:
            return match.group(1)
    digits = re.findall(r"[0-6]", ident)
    return digits[-1] if digits else None


def _read_line(handle, timeout: float) -> str:
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while time.monotonic() < deadline:
        chunk = handle.read(1)
        if not chunk:
            continue
        buf.extend(chunk)
        if chunk == b"\n":
            break
    return _decode(bytes(buf))


def _read_block(handle, timeout: float, max_bytes: int = 200_000) -> str:
    """Collect the data block, which the standard terminates with ``!``."""
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while time.monotonic() < deadline:
        waiting = handle.in_waiting
        if not waiting:
            time.sleep(0.02)
            continue
        buf.extend(handle.read(waiting))
        if len(buf) > max_bytes:
            break
        if b"!" in buf:
            time.sleep(0.05)  # let the trailing CR/LF and BCC arrive
            buf.extend(handle.read(handle.in_waiting))
            break
    return _decode(bytes(buf))


def _request(address: str | None) -> bytes:
    target = f"{ADDRESS_PREFIX}{address}" if address else ""
    return f"/?{target}!\r\n".encode("ascii")


def _sign_on(handle, request: bytes, debug: bool) -> str | None:
    handle.reset_input_buffer()
    handle.reset_output_buffer()
    handle.write(request)
    handle.flush()
    ident = _read_line(handle, 3.0).strip()
    _log(debug, f"[RX {handle.baudrate}] IDENT: {ident!r}")
    return ident if ident.startswith("/") else None


def _acknowledge(handle, code: str, debug: bool) -> None:
    ack = b"\x06" + f"0{code}0\r\n".encode("ascii")
    _log(debug, f"[TX ACK] {ack!r}")
    handle.write(ack)
    handle.flush()
    time.sleep(0.3)
    handle.baudrate = SPEED_CODES.get(code, _HANDSHAKE_BAUD)
    _log(debug, f"[SWITCH] {handle.baudrate} baud")


def read_meter(
    port: str,
    address: str | None = None,
    force_code: str | None = None,
    use_rts: bool = False,
    timeout: float = 6.0,
    debug: bool = False,
) -> tuple[str, str]:
    """Run one full Mode C exchange.

    Returns the identification message and the raw OBIS data block. Raises
    :class:`ProtocolError` if the meter never identifies itself.
    """
    request = _request(address)
    ident = None

    for baud in (_HANDSHAKE_BAUD, _IDENT_RETRY_BAUD):
        handle = open_port(port, baud, use_rts)
        _log(debug, f"[OPEN] {baud} 7E1")
        try:
            ident = _sign_on(handle, request, debug)
            if ident is None:
                continue

            code = force_code or speed_code_from_ident(ident) or "5"
            _log(debug, f"[INFO] speed code={code} -> {SPEED_CODES.get(code)} baud")
            _acknowledge(handle, code, debug)
            block = _read_block(handle, timeout)
        finally:
            handle.close()

        if block.strip():
            return ident, block

        # A negotiated speed the converter cannot actually sustain shows up
        # as a clean handshake followed by an empty block. Retry the two
        # speeds these meters are most often willing to fall back to.
        _log(debug, "[RETRY] empty data block; trying fallback speeds")
        block = _retry_fallbacks(port, request, code, use_rts, timeout, debug)
        return ident, block

    raise ProtocolError(
        "No identification message received. Check the port, the wiring, "
        "and whether another program is holding the port open."
    )


def _retry_fallbacks(port, request, tried_code, use_rts, timeout, debug) -> str:
    for code in FALLBACK_CODES:
        if code == tried_code:
            continue
        _log(debug, f"[RETRY] forcing speed code {code} ({SPEED_CODES[code]} baud)")
        handle = None
        try:
            handle = open_port(port, _HANDSHAKE_BAUD, use_rts)
            if _sign_on(handle, request, debug) is None:
                continue
            _acknowledge(handle, code, debug)
            block = _read_block(handle, timeout)
            if block.strip():
                return block
        except (OSError, ProtocolError) as exc:
            _log(debug, f"[RETRY] speed code {code} failed: {exc}")
        finally:
            if handle is not None:
                handle.close()
    return ""
