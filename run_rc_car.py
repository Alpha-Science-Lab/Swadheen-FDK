#!/usr/bin/env python3
import sys
import time
import serial
import subprocess

PORT = "/dev/ttyUSB1"
BAUD = 115200
HEX_FILE = "/home/jubaer/Desktop/hadesv_work/Swadheen-FDK/build/examples/c/rc_car/out.hex"

print("[1/3] Resetting FPGA target...")
subprocess.run(["openFPGALoader", "-b", "tangnano9k", "--reset"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.5)

print("[2/3] Connecting and uploading rc_car firmware...")
ser = serial.Serial(PORT, BAUD, timeout=1.0)
time.sleep(0.5)
ser.reset_input_buffer()

with open(HEX_FILE, "r") as f:
    lines = [l.strip() for l in f.readlines() if l.strip()]

for line in lines:
    ser.write((line + "\r\n").encode("utf-8"))
    ser.flush()
    start = time.time()
    while time.time() - start < 1.0:
        if ser.in_waiting:
            c = ser.read(1).decode("utf-8", errors="ignore")
            if c == ".":
                break
        time.sleep(0.001)

time.sleep(0.4)
if ser.in_waiting:
    banner = ser.read(ser.in_waiting).decode("utf-8", errors="ignore")
    print(banner.strip())

print("\n[3/3] SYSTEM READY: Bluetooth and USB UART are now LIVE on Pins 33 & 34.")
print("Send commands from your phone (F, B, L, R, H, +, -)...")

try:
    while True:
        if ser.in_waiting:
            data = ser.read(ser.in_waiting).decode("utf-8", errors="ignore")
            sys.stdout.write(data)
            sys.stdout.flush()
        time.sleep(0.05)
except KeyboardInterrupt:
    pass
finally:
    ser.close()
