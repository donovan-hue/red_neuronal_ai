import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import harness  # noqa: E402
import mini  # noqa: E402

DOCS = [
    "Dulcinea del Toboso es el ideal amoroso de Don Quijote y vive en su imaginación.",
    "El mcm de dos números se calcula multiplicando y dividiendo por el máximo común divisor.",
    "Sancho Panza acompaña a Don Quijote como escudero en sus aventuras por La Mancha.",
    "Un tren a 85 km/h recorre 510 km en seis horas de viaje continuo.",
]


class MiniRetrieverTests(unittest.TestCase):
    def setUp(self):
        self.model = mini.MiniRetriever(DOCS)
        self.stats = self.model.train(steps=200)

    def test_training_reduces_loss_and_retrieves(self):
        self.assertEqual(self.stats["steps"], 200)
        self.assertLess(self.stats["loss"], 1.0)
        cases = {
            "¿quién es Dulcinea del Toboso?": "Dulcinea",
            "¿quién acompaña a Don Quijote?": "Sancho",
            "¿cuánto recorre un tren a 85 km/h?": "tren",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                result = self.model.answer(question)
                self.assertIsNotNone(result)
                self.assertIn(expected, result["answer"])
                self.assertEqual(result["via"], "mini")

    def test_unknown_question_is_rejected(self):
        self.assertIsNone(self.model.answer("receta de paella valenciana con marisco"))

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            npz = str(Path(tmp) / "mini.npz")
            meta = str(Path(tmp) / "mini.json")
            self.model.save(npz, meta)
            loaded = mini.MiniRetriever.load(npz, meta)
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded.docs), len(DOCS))
        before = self.model.answer("¿quién es Sancho Panza?")["answer"]
        after = loaded.answer("¿quién es Sancho Panza?")["answer"]
        self.assertEqual(before, after)

    def test_missing_files_return_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(mini.MiniRetriever.load(str(Path(tmp) / "no.npz"),
                                                      str(Path(tmp) / "no.json")))

    def test_harness_uses_the_trained_model(self):
        with patch.object(mini, "load_default", return_value=self.model):
            result = harness.answer("¿quién es Sancho Panza?")
        self.assertEqual(result["via"], "mini")
        self.assertIn("Sancho", result["answer"])

    def test_harness_survives_model_errors(self):
        with patch.object(mini, "load_default", side_effect=RuntimeError("roto")):
            self.assertIsNone(harness.answer("¿quién es Sancho Panza?"))


if __name__ == "__main__":
    unittest.main()
