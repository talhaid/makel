import argparse, time, re, json, sys, serial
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

def read_line(s, to=2.5):
    t0=time.time(); buf=b""
    while time.time()-t0<to:
        b=s.read(1)
        if not b: continue
        buf+=b
        if b==b"\n": break
    return buf.decode("ascii","ignore")

def read_until_bang(s, to=8.0):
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

def handshake(port, serial_no=None, force_code=None, use_rts=False, debug=False):
    req = f"/?MSY{serial_no}!\r\n" if serial_no else "/?!\r\n"
    for first_baud in (300,9600):  # bazı cihazlar 9600'da da dinliyor
        s=open_port(port, first_baud, use_rts)
        s.reset_input_buffer(); s.reset_output_buffer()
        if debug: print(f"[OPEN] {first_baud} 7E1")
        s.write(req.encode()); s.flush()
        ident=read_line(s,3.0).strip()
        if debug: print(f"[RX {first_baud}] IDENT: {ident!r}")
        if ident.startswith("/"):
            code = force_code if force_code else extract_code(ident)
            target=SPEED_MAP.get(code,9600)
            ack=b"\x06"+f"0{code}0\r\n".encode()
            if debug: print(f"[TX ACK] {ack} (stay @ {first_baud})")
            s.write(ack); s.flush(); time.sleep(0.3)
            s.baudrate=target
            if debug: print(f"[SWITCH] {target}")
            dump=read_until_bang(s, 10.0)
            s.close()
            return ident,dump
        s.close()
    raise RuntimeError("Kimlik alınamadı (port meşgul/ayar yanlış olabilir)")

def parse_obis(text):
    obis_map={"0.0.0":"meter_number","0.2.0":"firmware","0.9.1":"time","0.9.2":"date",
              "1.8.0":"total_kWh","1.8.1":"t1_kWh","1.8.2":"t2_kWh","1.8.3":"t3_kWh",
              "1.8.4":"t4_kWh","1.6.0":"max_demand_kW",
              "32.7.0":"V_L1","52.7.0":"V_L2","72.7.0":"V_L3",
              "31.7.0":"I_L1","51.7.0":"I_L2","71.7.0":"I_L3","14.7.0":"freq_Hz","9.7.0":"S_kVA"}
    out={}
    for line in text.splitlines():
        m=re.match(r"^(\d+\.\d+\.\d+)\(([^)]*)\)", line.strip())
        if m:
            key=obis_map.get(m.group(1), m.group(1).replace(".","_"))
            out[key]=m.group(2)
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--serial")
    ap.add_argument("--force-code", choices=list("0123456"))
    ap.add_argument("--rs485-rts", action="store_true")
    ap.add_argument("--debug", action="store_true")
    a=ap.parse_args()

    ident,dump=handshake(a.port, a.serial, a.force_code, a.rs485_rts, a.debug)
    data={"meter_ident":ident,"timestamp":datetime.now(timezone.utc).isoformat(),
          "values":parse_obis(dump),"raw":dump}
    print(json.dumps(data, ensure_ascii=False, indent=2))

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print("HATA:", e); sys.exit(1)
