#!/usr/bin/env python3
"""Passive serial capture: writes everything the board prints, with timestamps.

The port is opened with DTR and RTS held low so the auto-reset circuit stays idle: opening the port
must not reset the board. If the adapter drops out (USB bounce) it is reopened as soon as it is back
and the log says so; that needs the device node to reappear in the process's /dev. Usage:
    [BAUD=115200] serial_capture.py <port> <seconds> <logfile>
"""
import os
import re
import sys
import time

import serial

port, seconds, logfile = sys.argv[1], float(sys.argv[2]), sys.argv[3]
baud = int(os.environ.get("BAUD", "115200"))
start = time.time()
pending = b""
raw = open(logfile + ".raw", "wb")


def opened():
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, baud, 0.2
    s.dtr = False
    s.rts = False
    s.open()
    return s


with open(logfile, "w", buffering=1) as log:
    def note(msg):
        log.write(f"[{time.time() - start:6.1f}s] # {msg}\n")

    log.write(f"# capture of {port} started {time.strftime('%H:%M:%S')} for {seconds:.0f}s at {baud} baud\n")
    s = None
    while time.time() - start < seconds:
        if s is None:
            try:
                s = opened()
                note("port open")
            except (serial.SerialException, OSError):
                time.sleep(0.05)
                continue
        try:
            data = s.read(1024)
        except (serial.SerialException, OSError):
            note("adapter dropped out, waiting for it")
            try:
                s.close()
            except Exception:
                pass
            s = None
            continue
        raw.write(data)
        raw.flush()
        pending += data
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            text = re.sub(r"[^\x20-\x7e]", ".", line.decode("latin-1").rstrip("\r"))
            if text.strip(". "):
                log.write(f"[{time.time() - start:6.1f}s] {text[:200]}\n")
    log.write("# capture ended\n")
