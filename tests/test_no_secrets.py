import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".ruff_cache", "build", "dist", "backups"}
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pt", ".bin", ".npz", ".sqlite", ".gz", ".zip"}

PATTERNS = {
    "clave OpenAI": re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    "clave Anthropic": re.compile(r"\bsk-ant-[A-Za-z0-9\-_]{20,}"),
    "clave AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "clave Google": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "token GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "token Slack": re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}"),
    "clave privada": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
}


class NoSecretsTests(unittest.TestCase):
    def iter_files(self):
        for path in ROOT.rglob("*"):
            if not path.is_file() or path.suffix.lower() in SKIP_SUFFIXES:
                continue
            if SKIP_DIRS & set(path.relative_to(ROOT).parts):
                continue
            if path.stat().st_size > 1_000_000:
                continue
            yield path

    def test_no_hardcoded_credentials(self):
        findings = []
        for path in self.iter_files():
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for name, pattern in PATTERNS.items():
                for match in pattern.finditer(text):
                    findings.append(f"{path.relative_to(ROOT)}: {name} ({match.group(0)[:8]}…)")
        self.assertEqual(findings, [])

    def test_env_example_has_no_values(self):
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key in {"PORT", "NEXUS_HOST", "NEXUS_PRIVATE_MODE"}:
                continue
            self.assertEqual(value, "", f"{key} no debe traer valor en .env.example")

    def test_gitignore_covers_local_state(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for entry in (".venv/", ".env", "backups/", ".nexus_memory.sqlite", "nexus/docs/uploads/"):
            self.assertIn(entry, text)


if __name__ == "__main__":
    unittest.main()
