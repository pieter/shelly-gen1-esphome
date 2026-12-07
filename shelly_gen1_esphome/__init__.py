"""Convert a Shelly Gen1 to your own ESPHome firmware with one ordinary stock update.

Standard library only, so it also runs with the plain python3 inside the ESPHome container.
"""
import os
import sys

__version__ = "0.1.0"

HERE = os.path.dirname(os.path.abspath(__file__))


def _resource_dir(name: str) -> str:
    # Installed wheel: shelly_gen1_esphome/<name> (pyproject.toml force-include).
    # Source checkout (also editable installs): the directory next to this package.
    for d in (os.path.join(HERE, name), os.path.join(os.path.dirname(HERE), name)):
        if os.path.isdir(d):
            return d
    raise FileNotFoundError(f"{name}/ not found next to the shelly_gen1_esphome package")


TOOLS_DIR = _resource_dir("tools")   # mkslot.py, mkpackage.py, verify_package.py, models.json, model_info.json
STUB_DIR = _resource_dir("stub")     # stub sources and linker script, for --build-stub

# The tools are plain scripts that import each other by name; put them on the path.
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)
