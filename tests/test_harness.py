import http.client
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import harness  # noqa: E402
import server  # noqa: E402


class HarnessTests(unittest.TestCase):
    def test_arithmetic_and_units(self):
        cases = {
            "calcula (12+7)*3": "57",
            "el 15% de 240": "36",
            "mcm de 84 y 126": "252",
            "convierte 7 km a m": "7000",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(harness.answer(question)["answer"], expected)

    def test_date_question_answers(self):
        result = harness.answer("¿qué hora es?")
        self.assertEqual(result["via"], "now")
        self.assertTrue(result["answer"])

    def test_open_question_is_not_invented(self):
        self.assertIsNone(harness.answer("escribe un poema sobre el mar"))
        self.assertIsNone(harness.answer(""))

    def test_question_from_messages_cleans_wrapping(self):
        messages = [{"role": "system", "content": "x"},
                    {"role": "user", "content": "Pregunta: calcula 2+2"}]
        self.assertEqual(harness.question_from_messages(messages), "calcula 2+2")

    def test_stream_pieces_rebuild_the_text(self):
        text = "x" * 50
        self.assertEqual("".join(harness.stream_pieces(text, 24)), text)


class FakeIndex:
    def __len__(self):
        return 1

    def search(self, *_args, **_kwargs):
        return []


class ServerHarnessFallbackTests(unittest.TestCase):
    def setUp(self):
        with server._RATE_LOCK:
            server._RATE.clear()
        self.saved = dict(server._STATE)
        server._STATE.update(engine=None, agent=None, index=FakeIndex(),
                             err="sin torch en este dispositivo")
        # Este caso debe aislar el arnés, no detectar un motor real del teléfono.
        self.boot_patch = patch.object(server, "boot", return_value=None)
        self.boot_patch.start()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        self.boot_patch.stop()
        server._STATE.update(self.saved)

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=30)
        payload = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, dict(response.getheaders()), data

    def test_chat_answers_with_harness_without_engine(self):
        status, headers, body = self.request("POST", "/api/chat",
                                             {"message": "calcula (12+7)*3"})
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers["Content-Type"])
        events = [json.loads(line[6:]) for line in body.decode().splitlines()
                  if line.startswith("data: ")]
        kinds = [event["type"] for event in events]
        self.assertEqual(kinds[0], "start")
        self.assertIn("token", kinds)
        done = events[-1]
        self.assertEqual(done["type"], "done")
        self.assertEqual(done["answer"], "57")
        self.assertIn("arnés", done["verify_note"])

    def test_open_question_explains_the_limit(self):
        status, _, body = self.request("POST", "/api/chat",
                                       {"message": "escribe un poema sobre el mar"})
        self.assertEqual(status, 200)
        events = [json.loads(line[6:]) for line in body.decode().splitlines()
                  if line.startswith("data: ")]
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("arnés", events[-1]["message"])
        self.assertNotIn("/", events[-1]["message"])

    def test_openai_endpoint_uses_harness(self):
        status, _, body = self.request("POST", "/v1/chat/completions",
                                       {"messages": [{"role": "user", "content": "calcula 6*7"}]})
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["choices"][0]["message"]["content"], "42")
        self.assertEqual(payload["nexus"]["engine"], "harness")

    def test_openai_endpoint_streams_harness(self):
        status, headers, body = self.request(
            "POST", "/v1/chat/completions",
            {"stream": True, "messages": [{"role": "user", "content": "calcula 6*7"}]})
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers["Content-Type"])
        lines = [line[6:] for line in body.decode().splitlines()
                 if line.startswith("data: ")]
        self.assertEqual(lines[-1], "[DONE]")
        chunks = [json.loads(line) for line in lines[:-1]]
        text = "".join(chunk["choices"][0]["delta"].get("content", "")
                       for chunk in chunks)
        self.assertEqual(text, "42")

    def test_status_reports_harness_when_engine_missing(self):
        status, _, body = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["harness_available"])
        self.assertIsNone(payload["engine"])


if __name__ == "__main__":
    unittest.main()
