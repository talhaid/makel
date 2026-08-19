# IEC 62056-21 Meter Reader

Read electricity meters that speak **IEC 62056-21 Mode C** over a serial line, and get their OBIS registers back as named, typed JSON.

Developed and field-tested against a **MAKEL T715** three-phase meter, over both an optical probe and a USB-RS485 converter. The protocol itself is vendor-neutral, so meters from other manufacturers that implement Mode C should work; the OBIS name map is the part most likely to need extending.

```console
$ iec62056 --port COM4 --format compact
```

```json
{
  "meter_ident": "/MSY6<2>---(T715.K0Y.0000)",
  "read_utc": "2025-09-10T09:52:57.184213+00:00",
  "values": {
    "meter_number": "100000001",
    "firmware": "V10.20",
    "meter_datetime_local": "2025-09-10T12:52:54",
    "total_active_energy_kWh": 118.671,
    "t1_kWh": 45.221,
    "t2_kWh": 38.114,
    "t3_kWh": 21.902,
    "t4_kWh": 13.434,
    "max_demand_import_kW": 2.868,
    "max_demand_import_kW_time": "25-09-08,11:52",
    "V_L1": 230.4, "V_L2": 229.1, "V_L3": 231.8,
    "I_L1": 1.42, "I_L2": 1.08, "I_L3": 0.96,
    "frequency_Hz": 50.01,
    "apparent_power_kVA": 0.812,
    "tariff_periods": [
      { "period": 1, "t1": 41.008, "t2": 34.552, "t3": 19.771, "t4": 12.006 }
    ],
    "max_demand_periods": [
      { "period": 1, "kW": 2.541, "time": "25-08-27,19:14" }
    ]
  }
}
```

## Try it without a meter

A recorded data block ships with the repository, so the parser can be exercised with no hardware attached:

```bash
python -m iec62056 --replay examples/sample_dump.txt --format compact
```

`--replay` accepts any file containing a raw OBIS block. A leading identification line, if present, is used as `meter_ident`.

## Install

Requires Python 3.9+ and [pyserial](https://pyserial.readthedocs.io/).

```bash
git clone https://github.com/talhaid/makel.git
cd makel
pip install -e .
```

That installs an `iec62056` command. Without installing, `python -m iec62056` works the same from the repository root once `pip install -r requirements.txt` has run.

On Linux, serial port access usually needs group membership:

```bash
sudo usermod -a -G dialout $USER   # log out and back in
```

## Usage

```
iec62056 (--port PORT | --replay FILE) [options]
```

### Meter

| Option | Description |
|---|---|
| `--port PORT` | Serial port — `COM4` on Windows, `/dev/ttyUSB0` on Linux |
| `--address DIGITS` | Address one meter when several share a bus |
| `--force-code {0..6}` | Skip speed negotiation: `0`=300 … `5`=9600, `6`=19200 baud |
| `--rs485-rts` | Drive RTS for direction control, as some USB-RS485 converters require |
| `--timeout SECONDS` | How long to wait for the data block (default `6.0`) |
| `--replay FILE` | Parse a recorded block instead of opening a port |

### Output

| Option | Description |
|---|---|
| `--format {json,compact,text}` | Output shape (default `json`) |
| `--raw` | Include the raw OBIS block in JSON output |
| `--csv FILE` | Append each reading to a CSV log |
| `--every SECONDS` | Poll continuously instead of reading once |
| `--debug` | Trace the handshake on stderr |

### Formats

- **`json`** — every register the meter reported, including each historical billing period as its own `t1_kWh_01`-style key.
- **`compact`** — the same data with history folded into `tariff_periods` and `max_demand_periods` arrays and never-populated slots dropped. Meters report a fixed number of period registers whether or not they have been used, so a raw parse is mostly zeroes.
- **`text`** — the identification message and the raw block, unparsed. Useful when adding support for a new meter.

### Examples

```bash
# One reading, every register
iec62056 --port COM4

# Log to CSV once a minute
iec62056 --port COM4 --format compact --every 60 --csv readings.csv

# RS485 converter that needs RTS direction control
iec62056 --port /dev/ttyUSB0 --rs485-rts

# Meter that will not negotiate: force 19200 baud
iec62056 --port COM4 --force-code 6 --debug

# Inspect the raw block while adding a new meter
iec62056 --port COM4 --format text
```

With `--every`, each reading is printed as a single JSON line so the stream can be piped straight into a log processor. A failed read is reported on stderr and the loop continues, since a meter is expected to be intermittently unreachable over a long collection.

## Use as a library

```python
from iec62056 import compact, parse_dump, read_meter

ident, block = read_meter(port="COM4", timeout=6.0)
values = compact(parse_dump(block))
print(values["total_active_energy_kWh"])
```

`parse_dump` is pure text processing with no serial dependency, so it can be tested and reused against captured blocks.

## How Mode C works

1. **Sign-on** — open the port at 300 baud, 7E1, and send `/?!` (or `/?<address>!`).
2. **Identification** — the meter replies `/XXXZ<ident>`, where `XXX` is the manufacturer ID and `Z` is the baud rate identification character.
3. **Acknowledge** — send `<ACK>0Z0` to request that speed, then switch the local port to it.
4. **Data block** — the meter transmits its OBIS registers, terminated by `!`.

Three deviations from that ideal are handled, all observed on real hardware:

- Some USB adapters never deliver the 300 baud reply, so the sign-on is retried at 9600.
- Some meters return the speed code as `<n>` rather than in the standard position; a trailing-digit scan is the last resort.
- A converter that cannot sustain the negotiated speed produces a clean handshake and an empty block, so 19200 and 9600 are retried before giving up.

## OBIS mapping

| OBIS | Field | | OBIS | Field |
|---|---|---|---|---|
| `0.0.0` | `meter_number` | | `1.6.0` | `max_demand_import_kW` |
| `0.2.0` | `firmware` | | `31.7.0` / `51.7.0` / `71.7.0` | `I_L1` / `I_L2` / `I_L3` |
| `0.9.1` / `0.9.2` | `clock_time` / `clock_date` | | `32.7.0` / `52.7.0` / `72.7.0` | `V_L1` / `V_L2` / `V_L3` |
| `1.8.0` | `total_active_energy_kWh` | | `9.7.0` | `apparent_power_kVA` |
| `1.8.1`–`1.8.4` | `t1_kWh`–`t4_kWh` | | `14.7.0` | `frequency_Hz` |

Unmapped addresses are kept under their numeric form — `0.8.0` becomes `0_8_0`, with its unit in `0_8_0_unit` — so nothing the meter reports is discarded. Extend `OBIS_NAMES` in [`iec62056/obis.py`](iec62056/obis.py) to name more of them.

`meter_datetime_local` combines the meter's own date and time registers. It is the meter's local clock, which carries no UTC offset and may drift; `read_utc` is the host's timestamp for the read.

## Troubleshooting

**`No identification message received`**
Check the port name and the wiring, confirm no other program holds the port open, and try `--rs485-rts` if using an RS485 converter. `--debug` shows each handshake step.

**Empty or truncated data block**
Raise `--timeout`, or pin the speed with `--force-code 5` (9600). Long or poor-quality cable runs often will not sustain 19200 baud.

**`Permission denied` on Linux**
Add yourself to the `dialout` group as shown above rather than running as root.

## License

MIT — see [LICENSE](LICENSE).

## Disclaimer

Provided as-is for monitoring and educational use. Ensure you are permitted to connect to the meter you are reading; metering equipment is frequently subject to regulation and utility sealing requirements.
