#!/usr/bin/env python3
"""Unit tests and metadata validation for openmediavault-pwmfan."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DAEMON_PATH = REPO_ROOT / "usr" / "sbin" / "omv-pwmfan"


def load_daemon_module():
    loader = importlib.machinery.SourceFileLoader("omv_pwmfan", str(DAEMON_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TestOmvPwmfan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_daemon_module()

    def test_normalize_config_defaults_and_bool_parsing(self):
        cfg = self.mod.normalize_config({})
        self.assertFalse(cfg["pwm_invert"])
        self.assertTrue(cfg["hdd_standby"])

        for truthy in (True, 1, "1", "true", "TRUE", "yes", "on"):
            cfg = self.mod.normalize_config({"pwm_invert": truthy, "hdd_standby": truthy})
            self.assertTrue(cfg["pwm_invert"], f"Expected True for {truthy!r}")
            self.assertTrue(cfg["hdd_standby"], f"Expected True for {truthy!r}")

        for falsy in (False, 0, "0", "false", "FALSE", "no", "off", ""):
            cfg = self.mod.normalize_config({"pwm_invert": falsy, "hdd_standby": falsy})
            self.assertFalse(cfg["pwm_invert"], f"Expected False for {falsy!r}")
            self.assertFalse(cfg["hdd_standby"], f"Expected False for {falsy!r}")

        cfg = self.mod.normalize_config(
            {"speed1": -10, "speed2": 30, "speed3": 65, "speed4": 150, "failsafe_speed": 120}
        )
        self.assertEqual(cfg["speed1"], 0)
        self.assertEqual(cfg["speed4"], 100)
        self.assertEqual(cfg["failsafe_speed"], 100)

    def test_effective_duty_and_compute_duty_cycle(self):
        period = 40000
        # Normal Active-High mode
        self.assertEqual(self.mod.effective_duty_percent(0, invert=False), 0)
        self.assertEqual(self.mod.effective_duty_percent(30, invert=False), 30)
        self.assertEqual(self.mod.effective_duty_percent(100, invert=False), 100)
        self.assertEqual(self.mod.compute_duty_cycle(period, 0, invert=False), 0)
        self.assertEqual(self.mod.compute_duty_cycle(period, 30, invert=False), 12000)
        self.assertEqual(self.mod.compute_duty_cycle(period, 100, invert=False), 40000)

        # Inverted Active-Low mode
        self.assertEqual(self.mod.effective_duty_percent(0, invert=True), 100)
        self.assertEqual(self.mod.effective_duty_percent(10, invert=True), 90)
        self.assertEqual(self.mod.effective_duty_percent(30, invert=True), 70)
        self.assertEqual(self.mod.effective_duty_percent(65, invert=True), 35)
        self.assertEqual(self.mod.effective_duty_percent(100, invert=True), 0)
        self.assertEqual(self.mod.compute_duty_cycle(period, 0, invert=True), 40000)
        self.assertEqual(self.mod.compute_duty_cycle(period, 10, invert=True), 36000)
        self.assertEqual(self.mod.compute_duty_cycle(period, 30, invert=True), 28000)
        self.assertEqual(self.mod.compute_duty_cycle(period, 65, invert=True), 14000)
        self.assertEqual(self.mod.compute_duty_cycle(period, 100, invert=True), 0)

        # Clamping out-of-range inputs
        self.assertEqual(self.mod.compute_duty_cycle(period, -20, invert=True), 40000)
        self.assertEqual(self.mod.compute_duty_cycle(period, 120, invert=True), 0)

    def test_set_fan_speed_writes_expected_duty_cycle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            duty_path = os.path.join(tmpdir, "duty_cycle")
            self.mod.set_fan_speed(tmpdir, 40000, 30, invert=False)
            self.assertEqual(Path(duty_path).read_text(encoding="utf-8"), "12000")

            self.mod.set_fan_speed(tmpdir, 40000, 30, invert=True)
            self.assertEqual(Path(duty_path).read_text(encoding="utf-8"), "28000")

            # Failsafe 100% with Active-Low -> physical duty_cycle 0
            self.mod.set_fan_speed(tmpdir, 40000, 100, invert=True)
            self.assertEqual(Path(duty_path).read_text(encoding="utf-8"), "0")

    def test_calculate_speed_monotonic_curve(self):
        cfg = self.mod.normalize_config(
            {
                "temp1": 25,
                "temp2": 30,
                "temp3": 40,
                "speed1": 10,
                "speed2": 30,
                "speed3": 65,
                "speed4": 100,
                "pwm_invert": True,
            }
        )
        self.assertEqual(self.mod.calculate_speed(24.9, cfg), 10)
        self.assertEqual(self.mod.calculate_speed(25.0, cfg), 30)
        self.assertEqual(self.mod.calculate_speed(29.9, cfg), 30)
        self.assertEqual(self.mod.calculate_speed(30.0, cfg), 65)
        self.assertEqual(self.mod.calculate_speed(39.9, cfg), 65)
        self.assertEqual(self.mod.calculate_speed(40.0, cfg), 100)
        self.assertEqual(self.mod.calculate_speed(55.0, cfg), 100)

    def test_write_status_records_logical_and_physical_duty(self):
        orig_status_path = self.mod.STATUS_PATH
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                status_file = os.path.join(tmpdir, "status.json")
                self.mod.STATUS_PATH = status_file
                cfg = self.mod.normalize_config({"pwm_invert": True, "pwm_channel": 1})
                self.mod.write_status(cfg, 31.0, 65)
                payload = json.loads(Path(status_file).read_text(encoding="utf-8"))
                self.assertEqual(payload["speed"], 65)
                self.assertTrue(payload["pwm_invert"])
                self.assertEqual(payload["pwm_duty_percent"], 35)
                self.assertEqual(payload["pwm_channel"], 1)
                self.assertEqual(payload["temperature"], 31.0)
        finally:
            self.mod.STATUS_PATH = orig_status_path

    def test_datamodels_and_workbench_assets_valid_and_include_pwm_invert(self):
        dm_dir = REPO_ROOT / "usr" / "share" / "openmediavault" / "datamodels"
        wb_dir = REPO_ROOT / "usr" / "share" / "openmediavault" / "workbench"

        json_files = sorted(dm_dir.glob("*.json"))
        self.assertGreaterEqual(len(json_files), 2)
        for jf in json_files:
            with jf.open("r", encoding="utf-8") as fh:
                json.load(fh)

        conf_dm = json.loads((dm_dir / "conf.service.pwmfan.json").read_text(encoding="utf-8"))
        self.assertIn("pwm_invert", conf_dm["properties"])
        self.assertEqual(conf_dm["properties"]["pwm_invert"]["type"], "boolean")
        self.assertFalse(conf_dm["properties"]["pwm_invert"]["default"])

        rpc_dm = json.loads((dm_dir / "rpc.pwmfan.json").read_text(encoding="utf-8"))
        self.assertIn("pwm_invert", rpc_dm[0]["params"]["properties"])
        self.assertEqual(rpc_dm[0]["params"]["properties"]["pwm_invert"]["type"], "boolean")
        self.assertTrue(rpc_dm[0]["params"]["properties"]["pwm_invert"]["required"])

        yaml_files = sorted(wb_dir.rglob("*.yaml"))
        self.assertGreaterEqual(len(yaml_files), 5)
        for yf in yaml_files:
            with yf.open("r", encoding="utf-8") as fh:
                yaml.safe_load(fh)

        form_yaml = yaml.safe_load(
            (wb_dir / "component.d" / "omv-services-pwmfan-settings-form-page.yaml").read_text(
                encoding="utf-8"
            )
        )
        field_names = [f.get("name") for f in form_yaml["data"]["config"]["fields"] if "name" in f]
        self.assertIn("pwm_invert", field_names)
        pwm_invert_field = next(
            f for f in form_yaml["data"]["config"]["fields"] if f.get("name") == "pwm_invert"
        )
        self.assertEqual(pwm_invert_field["type"], "checkbox")
        self.assertFalse(pwm_invert_field["value"])

    def test_postinst_daemon_reload_before_restart(self):
        postinst_path = REPO_ROOT / "debian" / "postinst"
        res = subprocess.run(
            ["sh", "-n", str(postinst_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)

        content = postinst_path.read_text(encoding="utf-8")
        reload_cmd = "systemctl daemon-reload"
        restart_cmd = "systemctl restart openmediavault-pwmfan.service"
        self.assertIn(reload_cmd, content)
        self.assertIn(restart_cmd, content)
        self.assertLess(content.index(reload_cmd), content.index(restart_cmd))


if __name__ == "__main__":
    unittest.main()
