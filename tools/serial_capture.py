#!/usr/bin/env python3
"""Passive serial capture: writes everything the board prints, with timestamps.

The port is opened with DTR and RTS held low so the auto-reset circuit stays
idle: opening the port must not reset the board. Usage:
    serial_capture.py <port> <seconds> <logfile>
"""
import re
import sys
import time

import serial

port, seconds, logfile = sys.argv[1], float(sys.argv[2]), sys.argv[3]
s = serial.Serial()
s.port, s.baudrate, s.timeout = port, 115200, 0.2
s.dtr = False
s.rts = False
s.open()
start = time.time()
pending = b""
raw = open(logfile + ".raw", "wb")
with open(logfile, "w", buffering=1) as log:
    log.write(f"# capture of {port} started {time.strftime('%H:%M:%S')} for {seconds:.0f}s\n")
    while time.time() - start < seconds:
        data = s.read(1024)
        raw.write(data)
        raw.flush()
        pending += data
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            text = re.sub(r"[^\x20-\x7e]", ".", line.decode("latin-1").rstrip("\r"))
            if text.strip(". "):
                log.write(f"[{time.time() - start:6.1f}s] {text[:200]}\n")
    log.write("# capture ended\n")
