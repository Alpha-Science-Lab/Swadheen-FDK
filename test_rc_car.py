#!/usr/bin/env python3
import sys
import time
import serial
import subprocess

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB1"
BAUD = 115200
HEX_FILE = sys.argv[2] if len(sys.argv) > 2 else "/home/jubaer/Desktop/hadesv_work/Swadheen-FDK/build/examples/c/rc_car/out.hex"

print(f"[1/3] Resetting FPGA target...")
subprocess.run(["openFPGALoader", "-b", "tangnano9k", "--reset"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.5)

print(f"[2/3] Opening {PORT} and uploading firmware...")
ser = serial.Serial(PORT, BAUD, timeout=1.0)
time.sleep(0.5)
ser.reset_input_buffer()

with open(HEX_FILE, "r") as f:
    lines = [l.strip() for l in f.readlines() if l.strip()]

for i, line in enumerate(lines):
    ser.write((line + "\r\n").encode("utf-8"))
    ser.flush()
    start = time.time()
    while time.time() - start < 1.0:
        if ser.in_waiting:
            c = ser.read(1).decode("utf-8", errors="ignore")
            if c == ".":
                break
        time.sleep(0.001)

# Read startup banner
time.sleep(0.4)
if ser.in_waiting:
    banner = ser.read(ser.in_waiting).decode("utf-8", errors="ignore")
    print(banner.strip())

print("\n[3/3] Sending command: 'F' (Forward)...")
ser.write(b"F\r\n")
ser.flush()
time.sleep(0.3)

if ser.in_waiting:
    resp = ser.read(ser.in_waiting).decode("utf-8", errors="ignore")
    print(f"Board response: {resp.strip()}")

print("\n>>> LIVE: Motors are set to FORWARD. Pins are now active for measurement.")
print(">>> Keeping serial session alive in background so FPGA RAM is not reset.")

try:
    while True:
        if ser.in_waiting:
            text = ser.read(ser.in_waiting).decode("utf-8", errors="ignore")
            print(text, end="", flush=True)
        time.sleep(0.5)
except KeyboardInterrupt:
    pass
finally:
    ser.close()
