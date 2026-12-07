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
    r = subprocess.run([*esphome, "config", yaml], capture_output=True, text=True)
    text = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)
    m = re.search(r"^esphome:\s*\n(?:[ \t]+.*\n|\s*\n)*?[ \t]+name:\s*['\"]?([^\s'\"]+)", text, re.M)
    return m.group(1) if m else None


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
