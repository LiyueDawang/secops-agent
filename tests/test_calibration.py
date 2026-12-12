"""LLM 计费校准：本地 OpenAI 兼容 mock。"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from secops.agent.llm.calibrate import CalibrationError, calibrate_endpoint
from secops.agent.llm.pricing import estimate_cost


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        body = json.dumps(
            {
                "choices": [{"message": {"content": "OK"}}],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 4,
                    "total_tokens": 16,
                },
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


def test_calibration_aggregates_usage_and_cost():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/v1"
        report = calibrate_endpoint(
            base,
            "test-key",
            "mock-model",
            runs=2,
            input_price=0.5,
            output_price=1.5,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert report["prompt_tokens"] == 24
    assert report["completion_tokens"] == 8
    assert report["total_tokens"] == 32
    assert report["priced"] is True
    assert report["cost_usd"] == 0.000024
    assert len(report["samples"]) == 2


def test_calibration_requires_key():
    with pytest.raises(CalibrationError, match="API key"):
        calibrate_endpoint("http://127.0.0.1:1/v1", "", "mock")


def test_price_table_environment(monkeypatch):
    monkeypatch.setenv(
        "SECOPS_LLM_PRICES",
        json.dumps({"priced-model": {"input": 1.0, "output": 2.0}}),
    )
    assert estimate_cost("priced-model", 1_000_000, 1_000_000) == 3.0
