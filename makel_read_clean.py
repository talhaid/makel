import argparse, time, re, json, sys, csv
import serial
from datetime import datetime, timezone
from serial.rs485 import RS485Settings

SPEED_MAP = {"0":300,"1":600,"2":1200,"3":2400,"4":4800,"5":9600,"6":19200}

def open_port(port, baud, use_rts=False):
    s = serial.Serial(
        port=port, baudrate=baud, bytesize=serial.SEVENBITS,
        parity=serial.PARITY_EVEN, stopbits=serial.STOPBITS_ONE,
        timeout=2, write_timeout=2
    )
    if use_rts:
        s.rs485_mode = RS485Settings(rts_level_for_tx=True, rts_level_for_rx=False,
                                     delay_before_tx=0, delay_before_rx=0)
    return s

def read_line(s, to=3.0):
    t0=time.time(); buf=b""
    while time.time()-t0<to:
        b=s.read(1)
        if not b: continue
        buf+=b
        if b==b"\n": break
    return buf.decode("ascii","ignore")

def read_until_bang(s, to=10.0):
    t0=time.time(); buf=b""
    while time.time()-t0<to:
        b=s.read(1)
        if not b: continue
        buf+=b
        if b==b"!": break
    return buf.decode("ascii","ignore")

def extract_code(ident):
    m=re.search(r"/MSY([0-6])", ident)
    if m: return m.group(1)
    m=re.findall(r"([0-6])", ident)
    return m[-1] if m else "5"

def handshake_dump(port, serial_no=None, force_code=None, use_rts=False, debug=False):
    req = f"/?MSY{serial_no}!\r\n" if serial_no else "/?!\r\n"
    for first_baud in (300,9600):  # bazı cihazlar 9600'da da yanıtlar
        s=open_port(port, first_baud, use_rts)
        s.reset_input_buffer(); s.reset_output_buffer()
        if debug: print(f"[OPEN] {first_baud} 7E1")
        s.write(req.encode()); s.flush()
        ident=read_line(s,3.0).strip()
        if debug: print(f"[RX {first_baud}] IDENT: {ident!r}")
        if ident.startswith("/"):
            code = force_code if force_code is not None else extract_code(ident)
            target=SPEED_MAP.get(code,9600)
            ack=b"\x06"+f"0{code}0\r\n".encode()
            if debug: print(f"[TX ACK] {ack} @ {first_baud}")
            s.write(ack); s.flush(); time.sleep(0.3)
            s.baudrate=target
            if debug: print(f"[SWITCH] {target}")
            dump=read_until_bang(s, 12.0)
            s.close()
            return ident,dump
        s.close()
    raise RuntimeError("Kimlik alınamadı")

# ---------- OBIS parsing ----------
# satır örnekleri:
# 1.8.0(000118.671*kWh)
# 1.6.0(002.868*kW)(25-09-08,11:52)
OBIS_VALUE = re.compile(r"^(\d+\.\d+\.\d+)(\*\d+)?\(([^)]*)\)(?:\(([^)]*)\))?$")

def _to_float(val_with_unit):
    # "000118.671*kWh" -> 118.671
    if not val_with_unit: return None
    v = val_with_unit.split('*')[0]
    v = v.replace(',', '.')  # ihtimale karşı
    try:
        return float(v)
    except ValueError:
        return None

def parse_dump(text):
    out = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        m = OBIS_VALUE.match(ln)
        if not m: continue
        code, star_idx, value, extra = m.groups()  # extra: ikinci parantez (tarih-saat vs.)
        # bazı kodları isimlendirelim
        name_map = {
            "0.0.0":"meter_number",
            "0.2.0":"firmware",
            "0.9.1":"clock_time",
            "0.9.2":"clock_date",
            "1.8.0":"total_active_energy_kWh",
            "1.8.1":"t1_kWh",
            "1.8.2":"t2_kWh",
            "1.8.3":"t3_kWh",
            "1.8.4":"t4_kWh",
            "1.6.0":"max_demand_import_kW",
        }
        key = name_map.get(code, code.replace('.','_') + (star_idx or '').replace('*','_'))

        # değer dönüştürme
        if code.startswith("1.8."):  # kWh
            out[key] = _to_float(value)
        elif code=="1.6.0":          # kW + timestamp
            out[key] = _to_float(value)
            if extra and key=="max_demand_import_kW":
                # format: "YY-MM-DD,HH:MM" veya "25-09-08,11:52"
                out["max_demand_time"] = extra
        elif code in ("32.7.0","52.7.0","72.7.0","31.7.0","51.7.0","71.7.0","14.7.0","9.7.0"):
            # gerilim/akım/frekans/görünür güç: sayı çek
            out[key] = _to_float(value)
        else:
            # kalanları ham string olarak koy
            out[key] = value

    # tarih + saat → ISO
    if "clock_date" in out and "clock_time" in out:
        # "25-09-10" + "11:35:38" → "2025-09-10T11:35:38"
        try:
            d=out["clock_date"]; t=out["clock_time"]
            # YY-MM-DD formatında; 20xx varsayıyoruz
            y=2000+int(d[0:2]); m=int(d[3:5]); dd=int(d[6:8])
            hh=int(t[0:2]); mm=int(t[3:5]); ss=int(t[6:8])
            out["meter_datetime_local"]=f"{y:04d}-{m:02d}-{dd:02d}T{hh:02d}:{mm:02d}:{ss:02d}"
        except (ValueError, IndexError): pass

    return out

def one_read(args):
    ident, dump = handshake_dump(
        args.port, args.serial, args.force_code, args.rs485_rts, args.debug
    )
    data = {
        "meter_ident": ident,
        "read_utc": datetime.now(timezone.utc).isoformat(),
        "values": parse_dump(dump)
    }
    return data

def maybe_write_csv(csv_path, data):
    if not csv_path: return
    vals = data["values"]
    # CSV başlıklarını sabitle (ilk yazımda)
    fieldnames = [
        "read_utc","meter_ident",
        "meter_number","firmware","meter_datetime_local",
        "total_active_energy_kWh","t1_kWh","t2_kWh","t3_kWh","t4_kWh",
        "max_demand_import_kW","max_demand_time",
        "32_7_0","52_7_0","72_7_0","31_7_0","51_7_0","71_7_0","14_7_0","9_7_0"
    ]
    # fieldnames dışındakileri de yazalım (dinamik)
    extras = [k for k in vals.keys() if k not in set(fieldnames)]
    row = {k:"" for k in fieldnames + extras}
    row["read_utc"] = data["read_utc"]
    row["meter_ident"] = data["meter_ident"]
    for k,v in vals.items():
        row[k]=v
    write_header = False
    try:
        with open(csv_path, "r", newline="", encoding="utf-8") as _:
            pass
    except FileNotFoundError:
        write_header = True
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=row.keys())
        if write_header: w.writeheader()
        w.writerow(row)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="COM port (örn. COM4)")
    ap.add_argument("--serial", help="Aynı hatta birden çok sayaç varsa seri no (rakamlar)")
    ap.add_argument("--force-code", choices=list("0123456"), help="Hız kodunu zorla (5=9600, 6=19200)")
    ap.add_argument("--rs485-rts", action="store_true", help="Dönüştürücü yön için RTS istiyorsa")
    ap.add_argument("--every", type=int, default=0, help="Periyodik okuma saniyesi (0=tek sefer)")
    ap.add_argument("--csv", help="CSV log dosyası (opsiyonel)")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    if args.every<=0:
        data = one_read(args)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        maybe_write_csv(args.csv, data)
    else:
        while True:
            try:
                data = one_read(args)
                print(json.dumps(data, ensure_ascii=False))
                maybe_write_csv(args.csv, data)
            except Exception as e:
                print(json.dumps({"error": str(e), "ts": datetime.now(timezone.utc).isoformat()}))
            sys.stdout.flush()
            time.sleep(args.every)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("HATA:", e); sys.exit(1)
