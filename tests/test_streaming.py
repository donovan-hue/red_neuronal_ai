import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import tools
from agent import Agent


def cfg(**overrides):
    base = {"agent": {"memory_db": "", "max_steps": 2, "temperature": 0.2, "top_p": 0.9,
                      "max_tokens": 80, "compact_prompt": True, "trajectory_exemplars": 0,
                      "verify": True, "reflect": False, "guard": True, "self_consistency": 1,
                      "max_seconds": 5},
            "rag": {"top_k": 4}}
    base["agent"].update(overrides)
    return base


class StreamingEngine:
    kind = "api"

    def __init__(self, chunks):
        self.chunks = chunks
        self.streamed = 0

    def choice(self, *_args):
        return []

    def complete(self, *_args, **_kwargs):
        return "".join(self.chunks)

    def stream(self, *_args, **_kwargs):
        self.streamed += 1
        for chunk in self.chunks:
            yield chunk

    def info(self):
        return {"kind": "fake"}


class StreamingTests(unittest.TestCase):
    def test_only_final_answer_is_emitted(self):
        engine = StreamingEngine(["Respuesta final: ", "42"])
        agent = Agent(cfg(), engine, memory=tools.Memory(":memory:"))
        emitted = []
        try:
            result = agent.solve("¿Cuál es la respuesta?", k=1, on_token=emitted.append)
        finally:
            agent.memory.c.close()
        self.assertEqual("".join(emitted), "42")
        self.assertEqual(result["answer"], "42")
        self.assertEqual(engine.streamed, 1)

    def test_action_output_is_not_streamed_to_user(self):
        engine = StreamingEngine(['Accion: {"tool": "calc", "args": {"expr": "3*4"}}',
                                  "\nRespuesta final: 12"])
        agent = Agent(cfg(), engine, memory=tools.Memory(":memory:"))
        emitted = []
        try:
            result = agent.solve("Hola", k=1, on_token=emitted.append)
        finally:
            agent.memory.c.close()
        self.assertEqual("".join(emitted), "12")
        self.assertNotIn("Accion", "".join(emitted))
        self.assertEqual(result["answer"], "12")

    def test_budget_stops_generation(self):
        class Slow(StreamingEngine):
            def stream(self, *_args, **_kwargs):
                import time
                for chunk in self.chunks:
                    time.sleep(0.05)
                    yield chunk

        engine = Slow(["Respuesta final: 1", "2"])
        agent = Agent(cfg(max_seconds=0.001), engine, memory=tools.Memory(":memory:"))
        try:
            result = agent.solve("Hola", k=1)
        finally:
            agent.memory.c.close()
        self.assertIsInstance(result["answer"], str)

    def test_agent_without_stream_uses_complete(self):
        class Basic(StreamingEngine):
            def __init__(self):
                super().__init__(["Respuesta final: 7"])
            stream = None

        engine = Basic()
        engine.__class__ = type("NoStream", (StreamingEngine,), {"stream": None})
        agent = Agent(cfg(), engine, memory=tools.Memory(":memory:"))
        emitted = []
        try:
            result = agent.solve("Hola", k=1, on_token=emitted.append)
        finally:
            agent.memory.c.close()
        self.assertEqual(result["answer"], "7")
        self.assertEqual(emitted, [])


if __name__ == "__main__":
    unittest.main()
