"""Render a reading for the terminal and append it to a CSV log."""

from __future__ import annotations

import csv
import json
import os

#: Columns written first when a CSV log is created, so the common fields
#: keep a stable, readable order. Anything else follows alphabetically.
PREFERRED_COLUMNS = (
    "read_utc",
    "meter_ident",
    "meter_number",
    "firmware",
    "meter_datetime_local",
    "total_active_energy_kWh",
    "t1_kWh",
    "t2_kWh",
    "t3_kWh",
    "t4_kWh",
    "max_demand_import_kW",
    "max_demand_import_kW_time",
    "V_L1",
    "V_L2",
    "V_L3",
    "I_L1",
    "I_L2",
    "I_L3",
    "frequency_Hz",
    "apparent_power_kVA",
)


def render(reading: dict, fmt: str, indent: int | None = 2) -> str:
    """Format one reading as ``text`` or as JSON."""
    if fmt == "text":
        lines = [
            "=== IDENT ===",
            reading["meter_ident"],
            "",
            "=== OBIS BLOCK ===",
            reading.get("raw") or "(empty)",
        ]
        return "\n".join(lines)
    return json.dumps(reading, ensure_ascii=False, indent=indent)


def _flatten(values: dict) -> dict:
    """Drop the grouped list fields; CSV is for the flat scalar readings."""
    return {
        key: value
        for key, value in values.items()
        if not isinstance(value, (list, dict))
    }


def append_csv(path: str, reading: dict) -> None:
    """Append one reading to ``path``, creating it with a header if needed.

    An existing file keeps its header: meters report a different set of
    populated registers from read to read, and rewriting the header mid-file
    would produce a CSV that no longer parses as one table. Fields absent
    from the header are skipped rather than silently shifting columns.
    """
    row = {"read_utc": reading["read_utc"], "meter_ident": reading["meter_ident"]}
    row.update(_flatten(reading["values"]))

    header = None
    if os.path.exists(path):
        with open(path, "r", newline="", encoding="utf-8") as handle:
            header = next(csv.reader(handle), None)

    if not header:
        known = [column for column in PREFERRED_COLUMNS if column in row]
        header = known + sorted(set(row) - set(known))

    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        if handle.tell() == 0:
            writer.writeheader()
        writer.writerow(row)
