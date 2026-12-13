#!/usr/bin/env python3
import socket
import time
import sys
import os

BT_MAC = "00:25:09:E0:3D:9E"
CMD_PIPE = "/tmp/bt_cmd_pipe"

# Create command FIFO if not exists
if os.path.exists(CMD_PIPE):
    os.remove(CMD_PIPE)
os.mkfifo(CMD_PIPE)

print(f"Connecting to Bluetooth module ({BT_MAC})...")
sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
sock.settimeout(15.0)

try:
    sock.connect((BT_MAC, 1))
    print(">>> BLUETOOTH CONNECTED SUCCESSFULLY! <<<")
    print("Connection is now LOCKED OPEN.")
    print("Bluetooth module LED should now be slow-blinking or solid.")
except Exception as e:
    print(f"Connection failed: {e}")
    sys.exit(1)

sock.setblocking(False)

# Keep connection open and process incoming commands from pipe
print(f"Listening for commands on {CMD_PIPE}...")
sys.stdout.flush()

fifo = os.open(CMD_PIPE, os.O_RDONLY | os.O_NONBLOCK)

try:
    while True:
        # Check if new command arrived in pipe
        try:
            cmd = os.read(fifo, 128)
            if cmd:
                cmd_str = cmd.decode('utf-8', errors='ignore').strip()
                print(f"[BT LIVE] Sending command: {cmd_str}")
                sock.send(cmd_str.encode('utf-8') + b'\r\n')
                sys.stdout.flush()
        except OSError:
            pass

        # Check for telemetry from car
        try:
            data = sock.recv(1024)
            if data:
                text = data.decode('utf-8', errors='ignore').strip()
                print(f"[CAR TELEMETRY]: {text}")
                sys.stdout.flush()
        except Exception:
            pass

        time.sleep(0.05)

except KeyboardInterrupt:
    print("Exiting...")
finally:
    sock.close()
    if os.path.exists(CMD_PIPE):
        os.remove(CMD_PIPE)
    print("Bluetooth connection closed.")
