import argparse, time, re, sys
import serial
try:
    from serial.rs485 import RS485Settings  # opsiyonel
except Exception:
    RS485Settings = None

SPEED_MAP = {"0":300,"1":600,"2":1200,"3":2400,"4":4800,"5":9600,"6":19200}

def open_port(port, baud, use_rts=False):
    s = serial.Serial(
        port=port, baudrate=baud, bytesize=serial.SEVENBITS,
        parity=serial.PARITY_EVEN, stopbits=serial.STOPBITS_ONE,
        timeout=2
    )
    if use_rts and RS485Settings is not None:
        # Bazı USB-RS485 dönüştürücüler yön kontrolünde RTS ister
        s.rs485_mode = RS485Settings(
            rts_level_for_tx=True, rts_level_for_rx=False,
            delay_before_tx=0, delay_before_rx=0
        )
    return s

def send_line(s, text):
    s.write(text.encode("ascii"))

def read_line(s, to=2.0):
    t0 = time.time(); buf = b""
    while time.time()-t0 < to:
        b = s.read(1)
        if not b: continue
        buf += b
        if b == b"\n": break
    return buf.decode("ascii", errors="ignore")

def read_until_bang(s, to=4.0):
    t0 = time.time(); buf = b""
    while time.time()-t0 < to:
        b = s.read(1)
        if not b: continue
        buf += b
        if b == b"!": break
    return buf.decode("ascii", errors="ignore")

def handshake_and_dump(port, serial_no=None, force_code=None, use_rts=False, debug=False):
    # 1) 300 baud'la tanışma
    s = open_port(port, 300, use_rts)
    req = f"/?MSY{serial_no}!\r\n" if serial_no else "/?!\r\n"
    if debug: print(f"[TX 300] {req.strip()}")
    send_line(s, req)
    ident = read_line(s, 2.0).strip()
    if debug: print(f"[RX 300] IDENT: {ident!r}")

    if not ident.startswith("/"):
        # bazı sayaçlar 9600'da dinleyebilir; bir kez 9600'da dene
        s.baudrate = 9600
        if debug: print("[SWITCH] try 9600 for ident")
        send_line(s, req)
        ident = read_line(s, 2.0).strip()
        if debug: print(f"[RX 9600] IDENT: {ident!r}")
        if not ident.startswith("/"):
            raise RuntimeError("Kimlik satırı alınamadı. Bağlantı/ayarları kontrol edin.")

    # 2) Hız kodu
    code = None
    if force_code:
        code = str(force_code)
    else:
        m = re.findall(r"([0-6])", ident)
        code = m[-1] if m else "5"   # m yoksa 9600 varsay
    target = SPEED_MAP.get(code, 9600)
    if debug: print(f"[INFO] speed code={code} → {target} baud")

    # 3) ACK + "0X0"
    ack = b"\x06" + f"0{code}0\r\n".encode()
    if debug: print(f"[TX 300] ACK+mode: {ack}")
    s.write(ack)
    s.flush()
    time.sleep(0.3)

    # 4) hedef baud'a geç ve dökümü topla
    s.baudrate = target
    if debug: print(f"[SWITCH] {target} baud")
    dump = read_until_bang(s, 6.0)
    s.close()

    # Dump gelmediyse alternatif olarak 9600/19200'u sırayla deneriz
    if not dump.strip():
        for alt_code in (("5","9600"),("6","19200")):
            if code == alt_code[0]:
                continue
            try:
                s = open_port(port, 300, use_rts)
                send_line(s, req); _ = read_line(s, 2.0)
                ack = b"\x06" + f"0{alt_code[0]}0\r\n".encode()
                if debug: print(f"[RETRY] force {alt_code[1]} baud")
                s.write(ack); s.flush(); time.sleep(0.3)
                s.baudrate = SPEED_MAP[alt_code[0]]
                dump = read_until_bang(s, 6.0)
                s.close()
                if dump.strip(): break
            except (OSError, RuntimeError) as e:
                if debug: print(f"[RETRY] {alt_code[1]} baud failed: {e}")
                try: s.close()
                except OSError: pass
        # hâlâ yoksa bırak
    return ident, dump

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="COM port (Windows: COM4 gibi; Linux: /dev/ttyUSB0)")
    ap.add_argument("--serial", help="Aynı hatta birden fazla sayaç varsa seri no (sadece rakamlar)")
    ap.add_argument("--force-code", choices=list("0123456"), help="Hız kodunu zorla (5=9600, 6=19200)")
    ap.add_argument("--rs485-rts", action="store_true", help="Dönüştürücü RTS ile yön kontrolü istiyorsa aç")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    ident, dump = handshake_and_dump(
        args.port, args.serial, args.force_code, args.rs485_rts, args.debug
    )
    print("\n=== IDENT ===")
    print(ident)
    print("\n=== DUMP (OBIS) ===")
    print(dump if dump else "(boş)")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("HATA:", e)
        sys.exit(1)
