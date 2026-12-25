import http.client
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nexus' / 'src'))
import server


class FakeProcess:
    """Sustituye a subprocess.Popen en las pruebas de tareas."""

    def __init__(self, returncode=0, timeout=False):
        self.pid = 999_999
        self.returncode = None
        self._returncode = returncode
        self._timeout = timeout
        self.terminated = False

    def wait(self, timeout=None):
        if self._timeout and not self.terminated:
            raise subprocess.TimeoutExpired('cmd', timeout)
        self.returncode = self._returncode
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.terminated = True
        self.returncode = -9


class TaskTests(unittest.TestCase):
    def setUp(self):
        with server._TASK_LOCK:
            for name in server._TASKS:
                server._TASKS[name] = False
                server._TASK_CANCEL[name] = False
                server._TASK_RESULTS[name] = {'state': 'idle'}
        server._TASK_LOADED['done'] = True
        server._PROC.clear()

    def test_records_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'ROOT', Path(tmp)), \
             patch.object(server.subprocess, 'Popen', return_value=FakeProcess(returncode=2)):
            server._run_task('train', 1)
        self.assertEqual(server._TASK_RESULTS['train']['state'], 'failed')
        self.assertEqual(server._TASK_RESULTS['train']['returncode'], 2)
        self.assertFalse(server._TASKS['train'])

    def test_timeout_and_success(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'ROOT', Path(tmp)):
            with patch.object(server.subprocess, 'Popen', return_value=FakeProcess(timeout=True)):
                server._run_task('eval', None)
            self.assertEqual(server._TASK_RESULTS['eval']['state'], 'timed_out')
            with patch.object(server.subprocess, 'Popen', return_value=FakeProcess(returncode=0)):
                server._run_task('eval', None)
            self.assertEqual(server._TASK_RESULTS['eval']['state'], 'succeeded')

    def test_cancel_marks_task_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'ROOT', Path(tmp)):
            with server._TASK_LOCK:
                server._TASKS['eval'] = True
                server._TASK_CANCEL['eval'] = True
            with patch.object(server.subprocess, 'Popen', return_value=FakeProcess(returncode=-15)):
                server._run_task('eval', None)
        self.assertEqual(server._TASK_RESULTS['eval']['state'], 'cancelled')

    def test_task_endpoint_requires_authentication(self):
        with server._RATE_LOCK:
            server._RATE.clear()
        httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {'NEXUS_ADMIN_TOKEN': 'secret'}):
                for token, expected in [('', 403), ('secret', 200)]:
                    conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port)
                    conn.request('GET', '/api/tasks', headers={'X-Nexus-Admin-Token': token})
                    response = conn.getresponse()
                    self.assertEqual(response.status, expected)
                    body = response.read()
                    if expected == 200:
                        self.assertIn(b'"state": "idle"', body)
                    conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
