"""Parse an IEC 62056-21 data block into named, typed readings.

A data block is a sequence of lines shaped ``address(value)`` -- for
example ``1.8.0(000118.671*kWh)``. Two extensions appear on the tested
meters: a ``*n`` suffix on the address selects a historical billing
period, and a second parenthesised group carries the timestamp a maximum
demand value was recorded at.
"""

from __future__ import annotations

import re
from collections import defaultdict

#: OBIS address -> field name. Names encode the unit where the meter
#: reports one, so the unit is not repeated as a separate key.
OBIS_NAMES = {
    "0.0.0": "meter_number",
    "0.2.0": "firmware",
    "0.9.1": "clock_time",
    "0.9.2": "clock_date",
    "1.8.0": "total_active_energy_kWh",
    "1.8.1": "t1_kWh",
    "1.8.2": "t2_kWh",
    "1.8.3": "t3_kWh",
    "1.8.4": "t4_kWh",
    "1.6.0": "max_demand_import_kW",
    "31.7.0": "I_L1",
    "51.7.0": "I_L2",
    "71.7.0": "I_L3",
    "32.7.0": "V_L1",
    "52.7.0": "V_L2",
    "72.7.0": "V_L3",
    "9.7.0": "apparent_power_kVA",
    "14.7.0": "frequency_Hz",
    "96.6.1": "dst_enabled",
}

#: Fields whose value is an identifier or a formatted stamp, not a number.
TEXT_FIELDS = frozenset(
    {"meter_number", "firmware", "clock_time", "clock_date", "dst_enabled"}
)

#: Placeholders the meter writes into never-populated period registers.
EMPTY_VALUES = frozenset({"", "00-00-00,00:00", "99-99-99,99:99"})

_LINE = re.compile(
    r"^(?P<address>\d+\.\d+(?:\.\d+)?)"   # OBIS address
    r"(?:\*(?P<period>\d+))?"             # optional historical period
    r"\((?P<value>[^)]*)\)"               # value, optionally "number*unit"
    r"(?:\((?P<stamp>[^)]*)\))?$"         # optional timestamp
)
_NUMBER_UNIT = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\*(\w+)\s*$")


def split_value(raw: str) -> tuple[object, str | None]:
    """Split ``"000118.671*kWh"`` into ``(118.671, "kWh")``.

    Values without a unit are converted to float when possible and
    returned unchanged otherwise, so identifiers such as ``V10.20`` and
    ``25-09-10`` survive intact.
    """
    match = _NUMBER_UNIT.match(raw)
    if match:
        return float(match.group(1)), match.group(2)
    try:
        return float(raw), None
    except ValueError:
        return raw, None


def _iso_clock(values: dict) -> str | None:
    """Combine the meter's own date and time registers into ISO 8601.

    The meter reports a two-digit year and no UTC offset, so the result is
    local meter time and is named accordingly by the caller.
    """
    date, clock = values.get("clock_date"), values.get("clock_time")
    if not isinstance(date, str) or not isinstance(clock, str):
        return None
    try:
        year, month, day = (int(part) for part in date.split("-"))
        hour, minute, second = (int(part) for part in clock.split(":"))
        return f"{2000 + year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"
    except ValueError:
        return None


def parse_dump(text: str) -> dict:
    """Turn a raw data block into a flat dict of readings."""
    values: dict = {}

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("!"):
            continue
        match = _LINE.match(line)
        if not match:
            continue

        address = match.group("address")
        period = match.group("period")
        name = OBIS_NAMES.get(address, address.replace(".", "_"))
        key = f"{name}_{period}" if period else name

        if name in TEXT_FIELDS:
            values[key] = match.group("value")
            continue

        value, unit = split_value(match.group("value"))
        values[key] = value
        # Named fields carry their unit in the name; keep it only for the
        # addresses that fell through to the generic 1_2_3 form.
        if unit and address not in OBIS_NAMES:
            values[f"{key}_unit"] = unit
        if match.group("stamp"):
            values[f"{key}_time"] = match.group("stamp")

    iso = _iso_clock(values)
    if iso:
        values["meter_datetime_local"] = iso
    return values


def _collect_periods(values: dict, pattern: re.Pattern, build) -> list[dict]:
    """Pull ``name_<n>`` history keys out of ``values`` into a sorted list."""
    grouped: dict[int, dict] = defaultdict(dict)
    for key in list(values):
        match = pattern.match(key)
        if not match:
            continue
        period = int(match.group("period"))
        entry = build(values, key, match)
        values.pop(key, None)
        values.pop(f"{key}_unit", None)
        values.pop(f"{key}_time", None)
        if entry:
            grouped[period].update(entry)
    return [dict(period=period, **grouped[period]) for period in sorted(grouped)]


_TARIFF_KEY = re.compile(r"^(?P<tariff>t[1-4])_kWh_(?P<period>\d+)$")
_DEMAND_KEY = re.compile(r"^max_demand_import_kW_(?P<period>\d+)$")


def compact(values: dict) -> dict:
    """Group historical registers and drop the never-populated ones.

    Meters report a fixed number of billing period slots regardless of how
    many have been used, so a raw parse is mostly zeroes. This folds the
    used slots into ``tariff_periods`` and ``max_demand_periods``.
    """
    result = dict(values)

    def tariff(source, key, match):
        value = source[key]
        if isinstance(value, (int, float)) and value > 0:
            return {match.group("tariff"): value}
        return None

    def demand(source, key, match):
        value = source[key]
        if not isinstance(value, (int, float)) or value <= 0:
            return None
        stamp = source.get(f"{key}_time")
        entry = {"kW": value}
        if stamp and stamp not in EMPTY_VALUES:
            entry["time"] = stamp
        return entry

    tariff_periods = _collect_periods(result, _TARIFF_KEY, tariff)
    demand_periods = _collect_periods(result, _DEMAND_KEY, demand)
    if tariff_periods:
        result["tariff_periods"] = tariff_periods
    if demand_periods:
        result["max_demand_periods"] = demand_periods

    return {
        key: value
        for key, value in result.items()
        if not (isinstance(value, str) and value in EMPTY_VALUES)
    }
