"""Demo workload for the canary-guard lab (stdlib only).

Serves /metrics in Prometheus text format and generates its own traffic.
ERROR_RATE and EXTRA_LATENCY_MS let one instance behave like a bad canary.
"""

from __future__ import annotations

import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ERROR_RATE = float(os.environ.get("ERROR_RATE", "0.01"))
EXTRA_LATENCY_MS = float(os.environ.get("EXTRA_LATENCY_MS", "0"))
RPS = float(os.environ.get("RPS", "40"))
BUCKETS = [0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.5]

lock = threading.Lock()
requests = {"200": 0, "500": 0}
bucket_counts = [0] * len(BUCKETS)
duration_sum = 0.0
duration_count = 0


def simulate_request() -> None:
    global duration_sum, duration_count
    latency = random.lognormvariate(-3.0, 0.5) + EXTRA_LATENCY_MS / 1000.0
    code = "500" if random.random() < ERROR_RATE else "200"
    with lock:
        requests[code] += 1
        for i, b in enumerate(BUCKETS):
            if latency <= b:
                bucket_counts[i] += 1
        duration_sum += latency
        duration_count += 1


def traffic() -> None:
    while True:
        simulate_request()
        time.sleep(random.expovariate(RPS))


def render() -> str:
    with lock:
        out = ["# TYPE demo_requests_total counter"]
        out += [f'demo_requests_total{{code="{c}"}} {n}' for c, n in requests.items()]
        out.append("# TYPE demo_request_duration_seconds histogram")
        out += [
            f'demo_request_duration_seconds_bucket{{le="{b}"}} {bucket_counts[i]}'
            for i, b in enumerate(BUCKETS)
        ]
        out.append(f'demo_request_duration_seconds_bucket{{le="+Inf"}} {duration_count}')
        out.append(f"demo_request_duration_seconds_sum {duration_sum}")
        out.append(f"demo_request_duration_seconds_count {duration_count}")
    return "\n".join(out) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = render().encode() if self.path == "/metrics" else b"ok\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    threading.Thread(target=traffic, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
