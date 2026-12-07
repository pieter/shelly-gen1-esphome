"""Compile an ESPHome YAML with the esphome command available here and find the resulting firmware.bin."""
import glob
import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import sys
import time


class EsphomeError(Exception):
    pass


def find_esphome(override: str | None = None) -> list[str]:
    if override:
        return shlex.split(override)
    exe = shutil.which("esphome")
    if exe:
        return [exe]
    if importlib.util.find_spec("esphome"):
        return [sys.executable, "-m", "esphome"]
    uvx = shutil.which("uvx")
    if uvx:
        return [uvx, "esphome"]
    raise EsphomeError(
        "no esphome command found. Run this inside the ESPHome container, install ESPHome (pip install esphome, "
        "or have uvx), pass --esphome 'CMD', or compile yourself and give the result with --bin.")


def _device_name(esphome: list[str], yaml: str) -> str | None:
    """The device's own `esphome: name:` from the resolved config (not a nested one such as `project: name:`)."""
    r = subprocess.run([*esphome, "config", yaml], capture_output=True, text=True)
    lines = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout).splitlines()
    in_block, indent = False, None
    for line in lines:
        if not in_block:
            in_block = line.rstrip() == "esphome:"
            continue
        if not line.strip():
            continue
        if not line[0].isspace():
            break   # the next top-level key
        if indent is None:
            indent = len(line) - len(line.lstrip())
        if len(line) - len(line.lstrip()) == indent:
            m = re.match(r"name:\s*['\"]?([^\s'\"]+)", line.strip())
            if m:
                return m.group(1)
    return None


def _firmware_path(esphome: list[str], yaml: str, started: float) -> str:
    yaml_dir = os.path.dirname(os.path.abspath(yaml))
    data_dirs = [d for d in (os.environ.get("ESPHOME_DATA_DIR"), os.path.join(yaml_dir, ".esphome")) if d]
    name = _device_name(esphome, yaml)
    if name:
        for d in data_dirs:
            p = os.path.join(d, "build", name, ".pioenvs", name, "firmware.bin")
            if os.path.isfile(p):
                return p
    # Fall back to the newest firmware.bin compiled since we started.
    hits = [h for d in data_dirs for h in glob.glob(os.path.join(d, "build", "*", ".pioenvs", "*", "firmware.bin"))]
    hits = [h for h in hits if os.path.getmtime(h) >= started - 2]
    if hits:
        return max(hits, key=os.path.getmtime)
    raise EsphomeError("the compile succeeded but no firmware.bin was found under the ESPHome build directory; "
                       "pass it with --bin")


def compile_yaml(yaml: str, override: str | None = None, log=print) -> str:
    """Run `esphome compile` and return the path of the firmware.bin it built."""
    if not os.path.isfile(yaml):
        raise EsphomeError(f"{yaml}: no such file")
    esphome = find_esphome(override)
    log(f"compiling {yaml} with {' '.join(esphome)} (this takes a few minutes the first time)")
    started = time.time()
    r = subprocess.run([*esphome, "compile", yaml])
    if r.returncode:
        raise EsphomeError(f"esphome compile failed (exit {r.returncode})")
    return _firmware_path(esphome, yaml, started)
