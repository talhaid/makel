"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone

from . import __version__
from .obis import compact, parse_dump
from .output import append_csv, render
from .protocol import ProtocolError, SPEED_CODES, read_meter

_SPEED_HELP = ", ".join(f"{code}={baud}" for code, baud in SPEED_CODES.items())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iec62056",
        description="Read an IEC 62056-21 Mode C electricity meter over a serial line.",
        epilog="Without a meter to hand, --replay parses a recorded data block instead.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    source = parser.add_argument_group("meter")
    source.add_argument("--port", help="Serial port, e.g. COM4 or /dev/ttyUSB0")
    source.add_argument(
        "--address",
        help="Meter address, when several meters share one bus (digits only)",
    )
    source.add_argument(
        "--force-code",
        choices=sorted(SPEED_CODES),
        help=f"Skip speed negotiation and force a baud rate code ({_SPEED_HELP})",
    )
    source.add_argument(
        "--rs485-rts",
        action="store_true",
        help="Drive RTS for direction control, as some USB-RS485 converters require",
    )
    source.add_argument(
        "--timeout",
        type=float,
        default=6.0,
        metavar="SECONDS",
        help="How long to wait for the data block (default: %(default)s)",
    )
    source.add_argument(
        "--replay",
        metavar="FILE",
        help="Parse a recorded data block from FILE instead of opening a port",
    )

    out = parser.add_argument_group("output")
    out.add_argument(
        "--format",
        choices=("json", "compact", "text"),
        default="json",
        help="json: every register; compact: history grouped, empty slots "
             "dropped; text: identification plus the raw block (default: %(default)s)",
    )
    out.add_argument("--raw", action="store_true", help="Include the raw block in JSON output")
    out.add_argument("--csv", metavar="FILE", help="Append each reading to a CSV log")
    out.add_argument(
        "--every",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="Poll continuously at this interval instead of reading once",
    )
    out.add_argument("--debug", action="store_true", help="Trace the handshake on stderr")
    return parser


def _load_replay(path: str) -> tuple[str, str]:
    """Read a recorded capture, splitting off a leading ident line if present."""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("/"):
            return line.strip(), "\n".join(lines[index + 1:])
    return "(replay)", text


def acquire(args) -> dict:
    """Perform one read and shape it into the output record."""
    if args.replay:
        ident, block = _load_replay(args.replay)
    else:
        ident, block = read_meter(
            port=args.port,
            address=args.address,
            force_code=args.force_code,
            use_rts=args.rs485_rts,
            timeout=args.timeout,
            debug=args.debug,
        )

    values = parse_dump(block)
    if args.format == "compact":
        values = compact(values)

    reading = {
        "meter_ident": ident,
        "read_utc": datetime.now(timezone.utc).isoformat(),
        "values": values,
    }
    if args.raw or args.format == "text":
        reading["raw"] = block
    return reading


def _emit(args, reading, indent) -> None:
    print(render(reading, args.format, indent=indent))
    if args.csv:
        append_csv(args.csv, reading)
    sys.stdout.flush()


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.port and not args.replay:
        parser.error("one of --port or --replay is required")

    if args.every <= 0:
        try:
            _emit(args, acquire(args), indent=2)
        except ProtocolError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"error: serial port unavailable: {exc}", file=sys.stderr)
            return 2
        return 0

    # Continuous mode emits one JSON object per line so the stream can be
    # piped straight into a log processor. A failed read is reported and
    # the loop carries on: a meter is expected to be intermittently
    # unreachable over a long-running collection.
    while True:
        try:
            _emit(args, acquire(args), indent=None)
        except (ProtocolError, OSError) as exc:
            print(
                render(
                    {
                        "error": str(exc),
                        "read_utc": datetime.now(timezone.utc).isoformat(),
                    },
                    "json",
                    indent=None,
                ),
                file=sys.stderr,
            )
        try:
            time.sleep(args.every)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(main())
