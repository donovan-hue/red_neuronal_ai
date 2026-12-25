#!/usr/bin/env python3
"""Prueba de carga mínima con hilos y latencias p50/p95.

Por defecto golpea `/api/health` (no consume motor). Con `--chat "texto"` envía
`POST /api/chat` con streaming SSE y mide el tiempo hasta el evento `done`.

Uso:
    python3 nexus/scripts/loadtest.py --url http://127.0.0.1:8080 --requests 50 --concurrency 5
    python3 nexus/scripts/loadtest.py --chat "hola" --token "$NEXUS_API_TOKEN"
"""
from __future__ import annotations

import argparse
import http.client
import json
import threading
import time
import urllib.parse


def one_request(host, port, path, payload, headers, timeout, out, index):
    start = time.perf_counter()
    status = None
    body = b""
    try:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.request("POST" if payload is not None else "GET", path,
                     body=json.dumps(payload).encode() if payload is not None else None,
                     headers=headers)
        response = conn.getresponse()
        status = response.status
        body = response.read()
        conn.close()
    except Exception as exc:
        out[index] = {"error": type(exc).__name__, "seconds": time.perf_counter() - start}
        return
    out[index] = {"status": status, "seconds": time.perf_counter() - start, "bytes": len(body),
                  "done": b"event: done" in body or b'"done"' in body}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Carga ligera contra NEXUS")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--chat", default="")
    parser.add_argument("--token", default="")
    args = parser.parse_args(argv)

    parsed = urllib.parse.urlsplit(args.url)
    host, port = parsed.hostname or "127.0.0.1", parsed.port or 80
    if args.chat:
        path, payload = "/api/chat", {"message": args.chat}
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if args.token:
            headers["X-Nexus-Api-Token"] = args.token
    else:
        path, payload = "/api/health", None
        headers = {"Accept": "application/json"}

    total = max(1, args.requests)
    workers = max(1, min(args.concurrency, total))
    results: list = [None] * total
    lock = threading.Lock()
    cursor = {"next": 0}

    def worker():
        while True:
            with lock:
                index = cursor["next"]
                if index >= total:
                    return
                cursor["next"] = index + 1
            one_request(host, port, path, payload, headers, args.timeout, results, index)

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    wall = time.perf_counter() - start

    ok = [r for r in results if r and r.get("status") == 200]
    errors = [r for r in results if not r or r.get("status") != 200]
    latencies = sorted(r["seconds"] for r in ok)
    def pct(p):
        if not latencies:
            return None
        return round(latencies[min(len(latencies) - 1, int(p * len(latencies)))], 3)
    summary = {
        "url": args.url, "path": path, "requests": total, "concurrency": workers,
        "wall_seconds": round(wall, 2), "ok": len(ok), "errors": len(errors),
        "requests_per_second": round(len(ok) / wall, 2) if wall else 0,
        "p50": pct(0.5), "p95": pct(0.95), "max": round(latencies[-1], 3) if latencies else None,
        "error_samples": [e.get("error") or e.get("status") for e in errors[:5]],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
