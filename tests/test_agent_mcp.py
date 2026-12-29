import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.store import AlertStore


class AgentMCPTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "mcp.db")
        app_module.LATEST = None
        app_module._agent_service = None

    def tearDown(self):
        self._tmp.cleanup()

    def _rpc(self, client, payload, headers):
        return client.post("/mcp/", json=payload, headers=headers)

    @staticmethod
    def _sse_json(resp):
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return json.loads(resp.text)

    def test_mcp_readonly_tool_surface(self):
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        with TestClient(app_module.app) as client:
            self.assertEqual(client.post("/api/demo/seed").status_code, 200)
            init = self._rpc(client, {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "test", "version": "1"}},
            }, headers)
            self.assertEqual(init.status_code, 200)
            self.assertIn("pitsentinel-safety-agent", init.text)
            listed = self._rpc(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, headers)
            self.assertEqual(listed.status_code, 200)
            names = [t["name"] for t in self._sse_json(listed)["result"]["tools"]]
            for expected in ("get_site_overview", "list_alerts", "get_alert_evidence",
                             "get_sensor_history", "inspect_alert_frame", "search_regulations", "summarize_shift"):
                self.assertIn(expected, names)
            self.assertNotIn("create_alert_task", names)
            self.assertEqual(len(names), 7)
            called = self._rpc(client, {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "list_alerts", "arguments": {"limit": 2}},
            }, headers)
            self.assertEqual(called.status_code, 200)
            self.assertIn("A-", called.text)
            self.assertIn("result", called.text)
            # MCP 只读面不能写
            bad = self._rpc(client, {
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "create_alert_task", "arguments": {}},
            }, headers)
            self.assertIn("error", bad.text.lower())


if __name__ == "__main__":
    unittest.main()
