import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import limits


class TokenBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "budget.sqlite")

    def tearDown(self):
        self.tmp.cleanup()

    def test_daily_token_budget_is_cumulative(self):
        self.assertTrue(limits.reserve_daily_tokens(self.db, 100, 60, now=0))
        self.assertFalse(limits.reserve_daily_tokens(self.db, 100, 60, now=0))
        self.assertTrue(limits.reserve_daily_tokens(self.db, 100, 40, now=0))
        self.assertFalse(limits.reserve_daily_tokens(self.db, 100, 1, now=0))

    def test_budget_resets_next_utc_day(self):
        day = 86_400
        self.assertTrue(limits.reserve_daily_tokens(self.db, 10, 10, now=0))
        self.assertFalse(limits.reserve_daily_tokens(self.db, 10, 1, now=day - 1))
        self.assertTrue(limits.reserve_daily_tokens(self.db, 10, 1, now=day))

    def test_invalid_limits_and_zero_tokens(self):
        with self.assertRaises(ValueError):
            limits.reserve_daily_tokens(self.db, 0, 10)
        with self.assertRaises(ValueError):
            limits.reserve_daily_tokens(self.db, True, 10)
        # Un valor de tokens no válido se normaliza a 1 en lugar de bloquear.
        self.assertTrue(limits.reserve_daily_tokens(self.db, 5, 0))

    def test_unwritable_path_fails_closed(self):
        with self.assertRaises(limits.LimitStoreError):
            limits.reserve_daily_tokens("/no/existe/budget.sqlite", 10, 1)


if __name__ == "__main__":
    unittest.main()
