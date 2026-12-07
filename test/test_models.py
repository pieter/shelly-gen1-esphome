#!/usr/bin/env python3
"""The adoption packages in models/: every file must hand the dashboard its own address, in the shape build_site.py expects.

Needs PyYAML (it comes with ESPHome); skipped without it.
"""
import glob
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    import yaml
except ImportError:   # pragma: no cover
    yaml = None


@unittest.skipUnless(yaml, "PyYAML is not installed")
class ModelFileTests(unittest.TestCase):
    def files(self):
        return sorted(glob.glob(os.path.join(ROOT, "models", "*.yaml")))

    def test_every_model_file_points_at_itself(self):
        for path in self.files():
            name = os.path.basename(path)
            with open(path) as f:
                doc = yaml.safe_load(f)
            url = doc["dashboard_import"]["package_import_url"]
            self.assertEqual(url, f"github://pieter/shelly-gen1-esphome/models/{name}@main", name)
            self.assertLessEqual(len(url), 123, "the bootstrap's placeholder URL holds 123 characters")
            self.assertEqual(doc["esphome"]["project"]["name"], "shelly-gen1-esphome.bootstrap", name)
            self.assertIn("ap", doc["wifi"], f"{name}: without Wi-Fi settings it must open the setup network")
            self.assertEqual(doc["esp8266"]["board"], "esp01_1m", name)

    def test_model_files_belong_to_known_models(self):
        with open(os.path.join(ROOT, "tools", "model_info.json")) as f:
            info = json.load(f)
        for path in self.files():
            code = os.path.basename(path)[:-5]
            if code != "generic":
                self.assertIn(code, info, f"models/{code}.yaml is not a model in tools/model_info.json")
                self.assertNotEqual(info[code]["status"], "excluded", code)

    def test_the_shelly_1_has_its_relay_and_input(self):
        with open(os.path.join(ROOT, "models", "SHSW-1.yaml")) as f:
            doc = yaml.safe_load(f)
        self.assertEqual([(s["name"], s["pin"]) for s in doc["switch"]], [("Relay", "GPIO4")])
        self.assertEqual([(b["name"], b["pin"]) for b in doc["binary_sensor"]], [("Input", "GPIO5")])


if __name__ == "__main__":
    unittest.main()
