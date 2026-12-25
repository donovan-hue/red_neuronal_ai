import random
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import corpus
import synth


class SyllogismTests(unittest.TestCase):
    def test_labels_match_the_premises(self):
        for seed in range(200):
            question, answer = synth.syllogism(random.Random(seed))
            with self.subTest(seed=seed, question=question):
                self.assertIn(answer, {"si", "no"})
                self.assertIn("Premisa 1:", question)
                self.assertIn("Premisa 2:", question)
                if "Premisa 1: algunos" in question or "Premisa 1: algunas" in question:
                    self.assertEqual(answer, "no")
                elif "¿Se sigue que todo lo que" in question:
                    self.assertEqual(answer, "no")
                else:
                    self.assertEqual(answer, "si")


class RenderTests(unittest.TestCase):
    def test_cot_flag_changes_output(self):
        without = synth.render_train("2+2", "4", cot=False, i=1)
        with_cot = synth.render_train("2+2", "4", cot=True, why="Compruebo la suma.", i=1)
        self.assertNotEqual(without, with_cot)
        self.assertIn("Compruebo la suma.", with_cot)
        self.assertNotIn("Compruebo la suma.", without)
        self.assertIn("Respuesta final: 4", without)

    def test_why_is_used(self):
        first = synth.render_train("q", "1", cot=True, why="Motivo A", i=1)
        second = synth.render_train("q", "1", cot=True, why="Motivo B", i=1)
        self.assertIn("Motivo A", first)
        self.assertIn("Motivo B", second)

    def test_tool_example_uses_final_marker(self):
        text = synth.render_tool_example("Calcula 2*3", "2*3", 6)
        self.assertIn("Respuesta final: 6", text)
        self.assertNotIn("Respuesta: 6", text)


class SplitTests(unittest.TestCase):
    def documents(self):
        return [{"src": "a.txt", "text": "texto de a " * 80},
                {"src": "b.txt", "text": "texto de b " * 80},
                {"src": "c.txt", "text": "texto de c " * 80}]

    def test_validation_holds_out_whole_books(self):
        train, val, info = corpus.split_docs(self.documents(), val_books=1)
        self.assertEqual(info["method"], "held-out-books")
        self.assertEqual(info["val_sources"], ["c.txt"])
        self.assertTrue(all(doc["src"] != "c.txt" for doc in train))
        self.assertTrue(all(doc["src"] == "c.txt" for doc in val))

    def test_single_source_warns_about_leakage(self):
        docs = [{"src": "only.txt", "text": f"fragmento {index} " * 40} for index in range(10)]
        _, val, info = corpus.split_docs(docs, val_books=1)
        self.assertEqual(info["method"], "tail-split-single-source")
        self.assertIn("warning", info)
        self.assertTrue(val)

    def test_dedupe_removes_exact_duplicates(self):
        docs = [{"src": "a", "text": "Hola   mundo"}, {"src": "b", "text": "hola mundo"},
                {"src": "c", "text": "otra cosa"}]
        unique, removed = corpus.dedupe_docs(docs)
        self.assertEqual(removed, 1)
        self.assertEqual(len(unique), 2)

    def test_zero_synth_share_means_zero_synthetic(self):
        cfg = {"data": {"synth_share": 0}}
        use, info = corpus.select_synth(cfg, [{"text": "x" * 1000}] * 10,
                                        ["bloque"] * 10, ["tool"] * 10)
        self.assertEqual(use, [])
        self.assertEqual(info["synth_blocks"], 0)

    def test_fingerprint_changes_with_split_settings(self):
        base = {"data": {"dir": "data", "min_doc_chars": 600, "synth_share": 0.1,
                         "synth_samples": 10, "seed": 1, "val_books": 1, "val_ratio": 0.02},
                "model": {"vocab_size": 100}}
        other = {**base, "data": {**base["data"], "val_books": 2}}
        self.assertNotEqual(corpus.dataset_fingerprint(base), corpus.dataset_fingerprint(other))


class EvalCliTests(unittest.TestCase):
    def test_empty_task_list_is_rejected(self):
        result = subprocess.run([sys.executable, str(ROOT / "nexus" / "src" / "eval.py"),
                                 "--tasks", ""], capture_output=True, text=True, timeout=120,
                                cwd=str(ROOT / "nexus"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no puede quedar vacío", result.stderr)


if __name__ == "__main__":
    unittest.main()
