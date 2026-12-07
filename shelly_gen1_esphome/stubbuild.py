"""Build the stub from source with the ESP8266 compiler that ESPHome downloads.

The same steps as scripts/build_stub.sh (which CI uses), so the result is byte-for-byte the same stub
for the same compiler. ESPHome fetches the compiler the first time it compiles anything for an ESP8266
(`esphome compile` any ESP8266 config once), and ships esptool.
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

from . import STUB_DIR

SOURCES = ["stub.c", "core.c", "sha256.c"]
HEADERS = ["core.h", "sha256.h"]
CC_FLAGS = ["-std=gnu99", "-Os", "-g", "-Wall", "-Wextra", "-ffreestanding", "-fno-builtin", "-nostdlib",
            "-mlongcalls", "-mno-text-section-literals", "-ffunction-sections", "-fdata-sections"]
LD_FLAGS = ["-nostdlib", "-nostartfiles", "-Wl,--no-check-sections", "-Wl,--gc-sections"]


class BuildError(Exception):
    pass


def find_compiler(override: str | None = None) -> str:
    """The xtensa-lx106-elf-gcc to use: CC / override, then PATH, then where ESPHome and PlatformIO keep it."""
    for cand in (override, os.environ.get("CC")):
        if cand:
            exe = shutil.which(cand)
            if exe:
                return exe
            raise BuildError(f"compiler {cand!r} not found")
    exe = shutil.which("xtensa-lx106-elf-gcc")
    if exe:
        return exe
    roots = [os.path.expanduser("~"), "/root"]
    patterns = []
    for r in roots:
        patterns += [f"{r}/.cache/esphome/arduino8266/toolchains/*/bin/xtensa-lx106-elf-gcc",
                     f"{r}/.platformio/packages/toolchain-xtensa*/bin/xtensa-lx106-elf-gcc"]
    pio = os.environ.get("PLATFORMIO_CORE_DIR")
    if pio:
        patterns.append(f"{pio}/packages/toolchain-xtensa*/bin/xtensa-lx106-elf-gcc")
    data = os.environ.get("ESPHOME_DATA_DIR")
    if data:
        patterns += [f"{data}/**/xtensa-lx106-elf-gcc", f"{os.path.dirname(data)}/**/xtensa-lx106-elf-gcc"]
    for r in roots:
        patterns += [f"{r}/.cache/**/xtensa-lx106-elf-gcc", f"{r}/.platformio/**/xtensa-lx106-elf-gcc"]
    for pat in patterns:
        hits = sorted(h for h in glob.glob(pat, recursive=True) if os.path.isfile(h))
        if hits:
            return hits[-1]
    raise BuildError(
        "no xtensa-lx106-elf-gcc found. ESPHome downloads it the first time it compiles an ESP8266 config: run "
        "`esphome compile` on any ESP8266 YAML here first (or use --yaml, which does that), or set CC.")


def _esptool() -> list[str]:
    try:
        import esptool  # noqa: F401
        return [sys.executable, "-m", "esptool"]
    except ImportError:
        for name in ("esptool", "esptool.py"):
            exe = shutil.which(name)
            if exe:
                return [exe]
    raise BuildError("esptool not found (it comes with ESPHome: run this where ESPHome is installed)")


def _run(cmd: list[str], cwd: str) -> None:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise BuildError(f"{os.path.basename(cmd[0])} failed:\n{(r.stdout + r.stderr).strip()[-2000:]}")


def build(compiler: str | None = None, src_dir: str = STUB_DIR) -> tuple[bytes, str]:
    """Compile the stub; returns (the stub image, the compiler used)."""
    cc = find_compiler(compiler)
    with tempfile.TemporaryDirectory(prefix="shelly-stub-") as tmp:
        for name in SOURCES + HEADERS + ["stub.ld"]:
            shutil.copy(os.path.join(src_dir, name), tmp)
        objs = []
        for src in SOURCES:
            obj = src[:-2] + ".o"
            _run([cc, *CC_FLAGS, "-c", src, "-o", obj], tmp)
            objs.append(obj)
        _run([cc, *LD_FLAGS, "-Wl,-Map=stub.map", "-T", "stub.ld", *objs, "-o", "stub.elf", "-lgcc"], tmp)
        _run([*_esptool(), "--chip", "esp8266", "elf2image", "--flash-mode", "dio", "--flash-freq", "40m",
              "--flash-size", "2MB", "--output", "stub.out", "stub.elf"], tmp)
        if os.path.exists(os.path.join(tmp, "stub.out0x10000.bin")):
            raise BuildError("unexpected irom segment in the stub image")
        for out in ("stub.out0x00000.bin", "stub.out"):
            path = os.path.join(tmp, out)
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    return f.read(), cc
    raise BuildError("esptool produced no image")
