# makel_read_json.py
# pip install pyserial
import argparse, time, re, json, sys
import serial
from datetime import datetime, timezone

SPEED_MAP = {"0":300,"1":600,"2":1200,"3":2400,"4":4800,"5":9600,"6":19200}

def open_port(port, baud):
    return serial.Serial(
        port=port, baudrate=baud, bytesize=serial.SEVENBITS,
        parity=serial.PARITY_EVEN, stopbits=serial.STOPBITS_ONE,
        timeout=3
    )

def read_line(s, to=3.0):
    t0=time.time(); buf=b""
    while time.time()-t0<to:
        b=s.read(1)
        if not b: continue
        buf += b
        if b==b"\n": break
    return buf.decode("ascii","ignore")

def read_until_bang(s, to=8.0):
    t0=time.time(); buf=b""
    while time.time()-t0<to:
        b=s.read(1)
        if not b: continue
        buf += b
        if b==b"!": break
    return buf.decode("ascii","ignore")

def speed_code_from_ident(ident:str)->str:
    """
    /MSY6<2>---(T715.K0Y.2251) gibi kimliklerde
    MSY'den hemen sonraki rakam (0-6) genelde hız kodu olur.
    Bulamazsak fallback: ilk [0-6] veya '5'
    """
    m = re.search(r"/MSY([0-6])", ident)
    if m: return m.group(1)
    m = re.search(r"/.*?([0-6])", ident)
    return m.group(1) if m else "5"

def handshake_and_dump(port, serial_no=None, force_code=None, debug=False):
    s = open_port(port, 300)
    req = f"/?MSY{serial_no}!\r\n" if serial_no else "/?!\r\n"
    if debug: print(f"[TX 300] {req.strip()}")
    s.write(req.encode()); ident = read_line(s, 3.0).strip()
    if debug: print(f"[RX 300] IDENT: {ident!r}")

    if not ident.startswith("/"):
        # bazı cihazlar 9600'da yanıtlayabiliyor
        s.baudrate = 9600
        if debug: print("[TRY] 9600 for ident")
        s.write(req.encode()); ident = read_line(s, 2.0).strip()
        if not ident.startswith("/"):
            raise RuntimeError("Kimlik alınamadı")

    code = force_code if force_code is not None else speed_code_from_ident(ident)
    target = SPEED_MAP.get(code, 9600)
    if debug: print(f"[INFO] speed code={code} → {target} baud")

    # ACK + mode (Mode C, 7E1)
    ack = b"\x06" + f"0{code}0\r\n".encode()
    if debug: print(f"[TX 300] ACK: {ack}")
    s.write(ack); s.flush(); time.sleep(0.25)

    # hedef baud'a geç
    s.baudrate = target
    if debug: print(f"[SWITCH] {target} baud")
    dump = read_until_bang(s, 8.0)
    s.close()
    return ident, dump

# --- basit OBIS ayrıştırıcı ---
OBIS_MAP = {
    "0.0.0":"meter_number",
    "0.2.0":"firmware",
    "0.9.1":"time",
    "0.9.2":"date",
    "1.8.0":"total_active_energy_kWh",
    "1.8.1":"t1_kWh",
    "1.8.2":"t2_kWh",
    "1.8.3":"t3_kWh",
    "1.8.4":"t4_kWh",
    "1.6.0":"max_demand_import_kW",
    "32.7.0":"V_L1",
    "52.7.0":"V_L2",
    "72.7.0":"V_L3",
    "31.7.0":"I_L1",
    "51.7.0":"I_L2",
    "71.7.0":"I_L3",
    "14.7.0":"frequency_Hz",
    "9.7.0":"apparent_power_kVA"
}

VAL_RE = re.compile(r"^(\d+\.\d+\.\d+)\(([^)]*)\)")
def parse_obis_dump(text:str)->dict:
    out = {}
    for line in text.splitlines():
        m = VAL_RE.match(line.strip())
        if not m: continue
        code,val = m.group(1), m.group(2)
        key = OBIS_MAP.get(code, code.replace(".","_"))
        out[key] = val
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--serial")
    ap.add_argument("--force-code", choices=list("0123456"))
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    ident, dump = handshake_and_dump(args.port, args.serial, args.force_code, args.debug)
    data = {
        "meter_ident": ident,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "values": parse_obis_dump(dump),
        "raw": dump
    }
    print(json.dumps(data, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("HATA:", e)
        sys.exit(1)
