import asyncio
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pitsentinel.agent.config import AgentSettings
from pitsentinel.agent.llm import LLMClient, LLMError
from pitsentinel.agent.vision import VisionInspector


class _Handler(BaseHTTPRequestHandler):
    requested_models = []

    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        model = body.get("model")
        self.__class__.requested_models.append(model)
        if model == "bad":
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"upstream busy"}')
            return
        if model == "json-only":
            payload = {
                "choices": [{
                    "message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [{"id": "call_j", "type": "function",
                                        "function": {"name": "list_alerts", "arguments": "{\"limit\": 3}"}}],
                    }
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
            }
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if model == "empty":
            chunks = [{"choices": [{"delta": {}, "finish_reason": "stop"}]}]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for c in chunks:
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunks = [
            {"choices": [{"delta": {"role": "assistant", "content": "我先查"}}]},
            {"choices": [{"delta": {"content": "告警。"}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_1", "type": "function", "function": {"name": "list_alerts", "arguments": "{\"lim"}}
            ]}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": "it\": 5}"}}
            ]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}},
        ]
        for c in chunks:
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


class LLMClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _client(self, model="good", fallbacks=None):
        settings = AgentSettings(
            base_url=f"http://127.0.0.1:{self.port}",
            api_key="test-key",
            model=model,
            fallback_models=fallbacks or [],
        )
        return LLMClient(settings)

    def test_streaming_tool_calls_and_deltas(self):
        deltas = []
        result = asyncio.run(self._client().complete(
            [{"role": "user", "content": "查告警"}],
            tools=[{"type": "function", "function": {"name": "list_alerts", "parameters": {"type": "object"}}}],
            on_delta=lambda d: deltas.append(d),
        ))
        self.assertEqual(result.content, "我先查告警。")
        self.assertEqual(deltas, ["我先查", "告警。"])
        self.assertEqual(len(result.tool_calls), 1)
        self.assertEqual(result.tool_calls[0]["name"], "list_alerts")
        self.assertEqual(json.loads(result.tool_calls[0]["arguments"]), {"limit": 5})
        self.assertEqual(result.usage["total_tokens"], 28)
        self.assertEqual(result.endpoint, "primary")

    def test_fallback_model_on_503(self):
        result = asyncio.run(self._client(model="bad", fallbacks=["good"]).complete(
            [{"role": "user", "content": "你好"}], tools=[]
        ))
        self.assertEqual(result.endpoint, "fallback-1")
        self.assertEqual(result.content, "我先查告警。")

    def test_model_override_routes_to_requested_model(self):
        _Handler.requested_models.clear()
        result = asyncio.run(self._client(model="good", fallbacks=["good"]).complete(
            [{"role": "user", "content": "查"}], tools=[], model_override="json-only"
        ))
        self.assertEqual(result.tool_calls[0]["name"], "list_alerts")
        self.assertEqual(result.model, "json-only")
        self.assertEqual(_Handler.requested_models[-1], "json-only")

    def test_json_response_tool_calls(self):
        result = asyncio.run(self._client(model="json-only").complete(
            [{"role": "user", "content": "查"}], tools=[]
        ))
        self.assertEqual(result.tool_calls[0]["name"], "list_alerts")
        self.assertEqual(json.loads(result.tool_calls[0]["arguments"]), {"limit": 3})

    def test_empty_all_fail(self):
        with self.assertRaises(LLMError):
            asyncio.run(self._client(model="empty").complete([{"role": "user", "content": "x"}], tools=[]))
        with self.assertRaises(LLMError):
            asyncio.run(self._client(model="bad").complete([{"role": "user", "content": "x"}], tools=[]))

    def test_vision_unconfigured_and_missing_frame_degrade(self):
        v = VisionInspector(AgentSettings())
        res = asyncio.run(v.inspect_alert_frame({"id": "A-1", "evidence": {}}))
        self.assertTrue(res["degraded"])
        settings = AgentSettings(vlm_base_url="http://127.0.0.1:1", vlm_api_key="k", vlm_model="v")
        v2 = VisionInspector(settings)
        res2 = asyncio.run(v2.inspect_alert_frame({"id": "A-1", "evidence": {}}))
        self.assertTrue(res2["degraded"])
        self.assertIn("关键帧", res2["reason"])


if __name__ == "__main__":
    unittest.main()