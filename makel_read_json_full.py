#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MAKEL T715 (IEC 62056-21 / Mode C) okuyucu
- /?! sorgusu -> IDENT
- ACK 0{speedcode}0 -> daha hızlı hıza geçiş
- OBIS dökümünü parse edip JSON yazdırır
Kullanım:
  python makel_read_json_full.py --port COM4 [--force-code 6] [--compact] [--debug]
"""

import argparse, re, sys, json, time
from datetime import datetime, timezone
import serial
from serial.serialutil import SerialException
import collections

SPEED_MAP = {
    "0": 300, "1": 600, "2": 1200, "3": 2400, "4": 4800, "5": 9600, "6": 19200
}

PRINTABLE = set(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}

def clean_bytes(b: bytes) -> str:
    return ''.join(chr(x) if x in PRINTABLE else '' for x in b)

def debug_print(enabled, *a, **k):
    if enabled:
        print(*a, **k)

def send_ident(port, debug=False):
    port.reset_input_buffer()
    port.reset_output_buffer()
    port.write(b"/?!\r\n")
    port.flush()
    line = port.readline()  # \r\n
    s = clean_bytes(line).strip()
    debug_print(debug, f"[RX 300] IDENT: {repr(s if s else line)}")
    if not s.startswith("/"):
        return None
    return s

def speed_code_from_ident(ident: str) -> str | None:
    # Ör: /MSY6<2>---(T715.K0Y.2251)
    m = re.search(r"<([0-6])>", ident)
    if m:
        return m.group(1)
    # Bazı sayaçlar IDENT içinde kod döndürmez; None döner
    return None

def send_ack_and_switch(port, code: str, stay_at_300=False, debug=False):
    # ACK + mode '0' + code + '0' + CRLF
    pkt = b"\x06" + b"0" + code.encode("ascii") + b"0\r\n"
    port.write(pkt)
    port.flush()
    debug_print(debug, f"[TX ACK] {pkt!r} ({'stay @ 300' if stay_at_300 else 'switch'})")
    time.sleep(0.20)
    if not stay_at_300:
        new_baud = SPEED_MAP.get(code, 300)
        port.baudrate = new_baud
        debug_print(debug, f"[SWITCH] {new_baud}")

def read_dump(port, debug=False, read_timeout=4.0, max_bytes=200000) -> str:
    t0 = time.time()
    buf = bytearray()
    # Bazı sayaçlar SOH (0x01) / STX (0x02) ile başlatır; hepsini al.
    while True:
        if time.time() - t0 > read_timeout:
            break
        if port.in_waiting:
            buf.extend(port.read(port.in_waiting))
            if len(buf) > max_bytes:
                break
            # OBIS metni '!' ile biter, ardından CR/LF/CRC gelebilir
            if b"!\r\n" in buf or b"!\n" in buf or buf.endswith(b"!"):
                # küçük bir ek bekleme
                time.sleep(0.05)
                buf.extend(port.read(port.in_waiting))
                break
        else:
            time.sleep(0.02)
    text = clean_bytes(bytes(buf))
    if debug:
        print("----- RAW OBIS START -----")
        print(text)
        print("----- RAW OBIS END -----")
    # Bazı sayaçlarda başta STX (0x02) var; sorun değil.
    return text

# ---------- OBIS PARSE ----------

def value_unit_to_float(s: str):
    # "000118.671*kWh" -> (118.671, "kWh")
    m = re.match(r"\s*([+-]?\d+(?:\.\d+)?)\*(\w+)\s*$", s)
    if not m:
        return None, None
    return float(m.group(1)), m.group(2)

def number_star_unit(s: str):
    # "15*min" -> (15.0, "min")
    m = re.match(r"\s*([+-]?\d+(?:\.\d+)?)\*(\w+)\s*$", s)
    if not m:
        return None, None
    return float(m.group(1)), m.group(2)

def to_float_if_value_with_unit(s: str):
    v, u = value_unit_to_float(s)
    if u:
        return v, u
    try:
        return float(s), None
    except ValueError:
        return s, None

def parse_obis_dump(text: str) -> dict:
    out = {}
    # satıra böl
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("!"):
            continue

        # Genelleştirilmiş pattern:
        #  OBIS[*n](VALUE)[(EXTRA)]
        m = re.match(r"^([0-9]+\.[0-9]+(?:\.[0-9]+)?)(?:\*(\d+))?\(([^)]*)\)(?:\(([^)]*)\))?$", line)
        if not m:
            # firmware / sayaç no gibi özel durumlar:
            # 0.2.0(V10.20) zaten yukarıdaki regex'e düşer.
            # 0.0.0(200822764)
            continue

        obis, star, v1, v2 = m.group(1), m.group(2), m.group(3), m.group(4)

        def put(k, v):
            out[k] = v

        # Özel eşlemeler
        if obis == "0.2.0":  # Firmware
            put("firmware", v1)
            continue
        if obis == "0.9.1":
            put("clock_time", v1)
            continue
        if obis == "0.9.2":
            put("clock_date", v1)
            continue
        if obis == "0.9.5":
            put("0_9_5", v1)
            continue

        if obis == "1.8.0":
            val, unit = value_unit_to_float(v1)
            if unit:
                put("total_active_energy_kWh", val)
            else:
                put("total_active_energy", v1)
            continue

        if obis in ("1.8.1", "1.8.2", "1.8.3", "1.8.4"):
            val, unit = value_unit_to_float(v1)
            idx = {"1.8.1":"t1_kWh","1.8.2":"t2_kWh","1.8.3":"t3_kWh","1.8.4":"t4_kWh"}[obis]
            if star:  # geçmiş dönemler
                key = f"{idx}_{star}"
                put(key, val if unit else v1)
                if unit: put(key+"_unit", unit)
            else:
                if unit:
                    put(idx, val)
                else:
                    put(idx, v1)
            continue

        if obis == "1.6.0":  # Maksimum demand import
            val, unit = value_unit_to_float(v1)
            if star:
                base = f"max_demand_import_kW_{star}"
                put(base, val if unit else v1)
                if unit: put(base + "_unit", unit)
                if v2: put(base + "_time", v2)
            else:
                if unit: put("max_demand_import_kW", val)
                else: put("max_demand_import", v1)
                if v2: put("max_demand_import_kW_time", v2)
            continue

        # DST / yaz saati gibi bayraklar
        if obis == "96.6.1":
            put("dst_enabled", v1)
            continue

        # Genel sakla (96.90.n gibi)
        key_base = obis.replace('.', '_')
        if star:
            key_base = f"{key_base}_{star}"
        # Değerin içeriğine göre dönüştür
        if "*" in v1 and re.match(r"^\s*[\d\.\-]+\*\w+\s*$", v1):
            num, unit = number_star_unit(v1)
            put(key_base, num if num is not None else v1)
            if unit: put(key_base + "_unit", unit)
        else:
            # mümkünse sayıya çevir
            num, unit = to_float_if_value_with_unit(v1)
            if unit:
                put(key_base, num)
                put(key_base + "_unit", unit)
            else:
                put(key_base, v1)
        if v2:  # ikinci parantez (genelde tarih-saat)
            put(key_base + "_time", v2)

    # sayaç saati ISO (yerel) – varsa:
    if "clock_date" in out and "clock_time" in out:
        try:
            # "25-09-10","12:52:54" -> 2025-09-10T12:52:54
            d = out["clock_date"]
            t = out["clock_time"]
            Y = 2000 + int(d.split("-")[0])
            mo = int(d.split("-")[1]); da = int(d.split("-")[2])
            hh, mm, ss = [int(x) for x in t.split(":")]
            dt = datetime(Y, mo, da, hh, mm, ss)
            out["meter_datetime_local"] = dt.isoformat()
        except Exception:
            pass

    return out

# ---------- COMPACT (sade) görünüm ----------

def compactize(parsed: dict) -> dict:
    p = dict(parsed)  # kopya
    tariff_periods = collections.defaultdict(dict)
    maxd_periods = []

    # 1) Tarife dönemleri: t1_kWh_n .. t4_kWh_n
    for k in list(p.keys()):
        m = re.match(r"^(t[1-4]_kWh)_(\d+)$", k)
        if m:
            name, idx = m.group(1), int(m.group(2))
            val = p[k]
            if isinstance(val, (int, float)) and val > 0:
                # 't1','t2','t3','t4' kısa anahtar
                tariff_periods[idx][name[:2]] = val
            # temizlik
            del p[k]
            unitk = k + "_unit"
            if unitk in p:
                del p[unitk]

    if tariff_periods:
        out = []
        for idx in sorted(tariff_periods):
            row = {"period": idx}
            row.update(tariff_periods[idx])
            if any(isinstance(v,(int,float)) and v > 0 for v in row.values()):
                out.append(row)
        if out:
            p["tariff_periods"] = out

    # 2) Maksimum demand geçmişi: max_demand_import_kW_n (+ optional time)
    for k in list(p.keys()):
        m = re.match(r"^max_demand_import_kW_(\d+)$", k)
        if m:
            idx = int(m.group(1))
            val = p.get(k)
            tm = p.pop(f"max_demand_import_kW_{idx}_time", None)
            unitk = f"max_demand_import_kW_{idx}_unit"
            if unitk in p:
                p.pop(unitk, None)
            # boşları at
            p.pop(k, None)
            if isinstance(val, (int, float)) and val <= 0:
                continue
            if tm in (None, "00-00-00,00:00"):
                tm = None
            item = {"period": idx, "kW": val}
            if tm:
                item["time"] = tm
            maxd_periods.append(item)

    if maxd_periods:
        maxd_periods.sort(key=lambda x: x["period"])
        p["max_demand_periods"] = maxd_periods

    # 3) 0.8.0/0.8.4 gibi süreler: _unit zaten kaldı; bir şey yapmaya gerek yok.
    # 4) Tamamen boş / '00-00-00,00:00' metinli alanları istersen kaldır:
    for k in list(p.keys()):
        v = p[k]
        if v in ("", "00-00-00,00:00", "99-99-99,99:99"):
            del p[k]

    return p

# ---------- YÜRÜTME ----------

def one_read(args):
    try:
        ser = serial.Serial(args.port, 300, bytesize=7, parity=serial.PARITY_EVEN, stopbits=1, timeout=2)
    except SerialException as e:
        print(f"HATA: Seri port açılamadı: {e}", file=sys.stderr)
        sys.exit(2)

    debug_print(args.debug, f"[OPEN] 300 7E1")

    ident = send_ident(ser, debug=args.debug)
    if not ident:
        # Bazı dongle/sürücüler 300'de takılabiliyor; 9600 deneyip tekrar 300'e dönmek gerekebilir
        debug_print(args.debug, "[TRY] 9600 for ident")
        try:
            ser.baudrate = 9600
            ser.write(b"/?!\r\n"); ser.flush()
            ident2 = clean_bytes(ser.readline()).strip()
            if ident2.startswith("/"):
                ident = ident2
        except Exception:
            pass
        if not ident:
            print("HATA: Kimlik satırı alınamadı. Bağlantı/ayarları kontrol edin.", file=sys.stderr)
            ser.close()
            sys.exit(3)

    print_ident = ident
    debug_print(args.debug, f"[RX 300] IDENT: {print_ident!r}")

    code = None
    if args.force_code is not None:
        code = str(args.force_code)
    else:
        code = speed_code_from_ident(ident) or "0"

    # Bazı sayaçlarda 300->yüksek hıza geçiş daha stabil; ACK'ı 300'de yolla, sonra hız değiştir.
    stay_300 = (code == "0")
    send_ack_and_switch(ser, code, stay_at_300=stay_300, debug=args.debug)
    if not stay_300 and code in SPEED_MAP:
        # Birçok sayaç 19200'e geçiyor (code=6)
        pass

    # Döküm oku
    text = read_dump(ser, debug=args.debug, read_timeout=args.timeout)
    ser.close()

    vals = parse_obis_dump(text)
    if args.compact:
        vals = compactize(vals)

    data = {
        "meter_ident": ident,
        "read_utc": datetime.now(timezone.utc).isoformat(),
        "values": vals
    }
    # JSON çıktı
    print(json.dumps(data, ensure_ascii=False, indent=2))

def main():
    ap = argparse.ArgumentParser(description="Makel sayaç JSON okuyucu")
    ap.add_argument("--port", required=True, help="Seri port (örn. COM4, /dev/ttyUSB0)")
    ap.add_argument("--force-code", type=int, choices=range(0,7),
                    help="Hız kodunu zorla (0..6). Örn. 6 → 19200 baud")
    ap.add_argument("--timeout", type=float, default=4.0, help="Okuma zaman aşımı (sn)")
    ap.add_argument("--compact", action="store_true",
                    help="Tekrarlı/boş alanları grupla ve sadeleştir")
    ap.add_argument("--debug", action="store_true", help="Ayrıntılı günlük")
    args = ap.parse_args()
    one_read(args)

if __name__ == "__main__":
    main()
