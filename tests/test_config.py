import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import config


class ConfigTests(unittest.TestCase):
    def base(self):
        with (ROOT / "nexus" / "config.json").open(encoding="utf-8") as stream:
            return json.load(stream)

    def test_repository_config_is_valid(self):
        cfg = config.load(ROOT / "nexus" / "config.json")
        self.assertEqual(cfg["provider"], "auto")

    def test_rejects_bad_values_with_clear_messages(self):
        cases = [
            (lambda c: c["model"].update(d_model=0), "model.d_model"),
            (lambda c: c["model"].update(n_heads=3), "divisible"),
            (lambda c: c["data"].update(synth_share=1.5), "data.synth_share"),
            (lambda c: c["rag"].update(overlap=10_000), "rag.overlap"),
            (lambda c: c["server"].update(port=0), "server.port"),
            (lambda c: c["providers"]["openai"].update(base_url="http://x"), "https"),
            (lambda c: c["providers"]["openai"].update(kind="otro"), "kind"),
            (lambda c: c["agent"].update(max_steps=0), "agent.max_steps"),
            (lambda c: c["agent"].update(tools=["inexistente"]), "herramientas desconocidas"),
            (lambda c: c.update(routing={"mode": "auto", "default": "nadie"}), "routing.default"),
            (lambda c: c.update(mcp={"enabled": True, "servers": {"k": {}}}), "command"),
            (lambda c: c.update(mcp={"enabled": True, "servers": {"k": {
                "command": "python", "enabled": "no"}}}), "enabled"),
            (lambda c: c.update(mcp={"enabled": True, "servers": {"k": {
                "command": "python", "timeout": 0}}}), "timeout"),
            (lambda c: c.pop("providers"), "providers"),
        ]
        for mutate, expected in cases:
            with self.subTest(expected=expected):
                cfg = self.base()
                mutate(cfg)
                with self.assertRaises(config.ConfigError) as context:
                    config.validate(cfg)
                self.assertIn(expected, str(context.exception))

    def test_port_can_come_from_environment(self):
        cfg = self.base()
        self.assertEqual(config.validate(cfg, env={})["server"]["port"], 8080)
        validated = config.validate(cfg, env={"PORT": "9999"})
        self.assertEqual(validated["server"]["port"], 8080)  # valida el valor del entorno
        with self.assertRaises(config.ConfigError):
            config.validate(cfg, env={"PORT": "no-numero"})

    def test_load_applies_deployment_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(self.base()), encoding="utf-8")
            env = {"NEXUS_HOST": "0.0.0.0", "PORT": "9123",
                   "NEXUS_MEMORY_DB": "/tmp/memoria.sqlite"}
            with patch.dict(os.environ, env, clear=False):
                cfg = config.load(path)
            self.assertEqual(cfg["server"]["host"], "0.0.0.0")
            self.assertEqual(cfg["server"]["port"], 9123)
            self.assertEqual(cfg["agent"]["memory_db"], "/tmp/memoria.sqlite")

    def test_missing_and_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(config.ConfigError):
                config.load(Path(tmp) / "nada.json")
            broken = Path(tmp) / "broken.json"
            broken.write_text("{no json", encoding="utf-8")
            with self.assertRaises(config.ConfigError):
                config.load(broken)


if __name__ == "__main__":
    unittest.main()
