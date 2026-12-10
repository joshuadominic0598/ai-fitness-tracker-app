import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from unittest.mock import patch

from fitness_tracker.desktop import DesktopServer, agent_settings
from fitness_tracker.journal_agent import journal_state, mcp, save_entries
from fitness_tracker.store import Store


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = DesktopServer(("127.0.0.1", 0), self.temp.name, self.temp.name)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()
        self.temp.cleanup()

    def post(self, path, body, token=True, origin=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-App-Token"] = self.server.token
        if origin:
            headers["Origin"] = origin
        request = urllib.request.Request(
            self.url + "/api/" + path, json.dumps(body).encode(), headers
        )
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    def test_handoff_is_date_first_and_never_saves_or_sends(self):
        reply = self.post(
            "desktop-handoff", {"date": "2026-12-10", "kind": "meal", "notes": "Fish curry"}
        )
        parsed = urllib.parse.urlsplit(reply["url"])
        query = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(parsed.scheme, "codex")
        self.assertIn("Fish curry", query["prompt"][0])
        self.assertIn("2026-12-10", reply["prompt"])
        self.assertEqual(query["path"], [str(Path(self.temp.name).resolve())])
        self.assertEqual(self.server.store.entries(), [])
        self.assertEqual(self.server.store.messages(), [])
        self.assertEqual(self.server.store.drafts(), [])
        with self.assertRaises(urllib.error.HTTPError):
            self.post("desktop-handoff", {"date": "", "kind": "meal"})

    def test_existing_chat_claude_and_inference_disabled(self):
        target = "codex://threads/example"
        self.post("desktop-settings", {"provider": "codex", "target": target})
        self.assertEqual(self.post("desktop-handoff", {"date": "2026-12-10"})["url"], target)
        self.post("desktop-settings", {"provider": "claude", "target": ""})
        self.assertEqual(
            self.post("desktop-handoff", {"date": "2026-12-10"})["url"], "https://claude.ai/new"
        )
        for endpoint in (
            "chat",
            "transcribe",
            "connections",
            "connection-test",
            "models",
            "new-chat",
        ):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post(endpoint, {})
            self.assertEqual(error.exception.code, 410)

    def test_settings_and_handoff_require_session_and_origin(self):
        for endpoint in ("desktop-settings", "desktop-handoff"):
            for token, origin in [(False, None), (True, "https://other.example")]:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.post(endpoint, {"date": "2026-12-10"}, token, origin)
                self.assertEqual(error.exception.code, 403)
        for target in (
            "file:///etc/passwd",
            "javascript:alert(1)",
            "http://example.com",
            "https://user:secret@example.com",
        ):
            with self.assertRaises(ValueError):
                agent_settings({"target": target})

    def test_native_assets_and_manual_logging_still_work(self):
        with urllib.request.urlopen(self.url) as response:
            self.assertIn(b"desktop-agent.js", response.read())
        result = self.post(
            "entry", {"kind": "meal", "date": "2026-12-10", "description": "Eggs", "protein": 13}
        )
        with urllib.request.urlopen(self.url + "/api/state") as response:
            state = json.load(response)
        self.assertEqual(state["entries"][0]["id"], result["id"])
        self.assertEqual(state["connections"], {"active": "external"})
        self.assertEqual(state["messages"], [])
        with urllib.request.urlopen(self.url + "/api/exercise-search?q=hammer%20curl") as response:
            self.assertEqual(json.load(response)["items"][0]["id"], "Hammer_Curls")
        self.assertFalse(hasattr(self.server.coach, "chat"))


class JournalAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_atomic_save_duplicate_replay_and_stale_workout_guard(self):
        workout = {
            "date": "2026-12-10",
            "exercises": [
                {"exercise_id": "Dumbbell_Bicep_Curl", "sets": [{"weight": 7.5, "reps": 12}]}
            ],
        }
        payload = {
            "request_id": str(uuid.uuid4()),
            "entries": [{"kind": "workout", "data": workout}],
        }
        saved = save_entries(self.store, payload)["saved"][0]
        self.assertTrue(save_entries(self.store, payload)["replayed"])
        current = journal_state(self.store)["entries"][0]
        changed = {**workout, "notes": "new"}
        with self.assertRaisesRegex(ValueError, "workout exists"):
            save_entries(
                self.store,
                {
                    "request_id": str(uuid.uuid4()),
                    "entries": [{"kind": "workout", "data": changed}],
                },
            )
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            save_entries(
                self.store,
                {
                    "request_id": str(uuid.uuid4()),
                    "entries": [{"kind": "workout", "id": saved["id"], "data": changed}],
                },
            )
        save_entries(
            self.store,
            {
                "request_id": str(uuid.uuid4()),
                "entries": [
                    {
                        "kind": "workout",
                        "id": saved["id"],
                        "fingerprint": current["fingerprint"],
                        "data": changed,
                    }
                ],
            },
        )
        meal = {"kind": "meal", "data": {"date": "2026-12-10", "description": "Egg", "protein": 6}}
        with self.assertRaisesRegex(ValueError, "changed"):
            save_entries(
                self.store,
                {
                    "request_id": str(uuid.uuid4()),
                    "entries": [
                        meal,
                        {
                            "kind": "workout",
                            "id": saved["id"],
                            "fingerprint": current["fingerprint"],
                            "data": workout,
                        },
                    ],
                },
            )
        self.assertEqual(len(self.store.entries()), 1)

    def test_repeated_meals_are_distinct_but_retries_are_not(self):
        meal = {
            "kind": "meal",
            "data": {"date": "2026-12-10", "description": "Coffee", "protein": 6},
        }
        first = {"request_id": str(uuid.uuid4()), "entries": [meal]}
        save_entries(self.store, first)
        save_entries(self.store, first)
        self.assertEqual(len(self.store.entries()), 1)
        save_entries(self.store, {"request_id": str(uuid.uuid4()), "entries": [meal]})
        self.assertEqual(len(self.store.entries()), 2)
        with self.assertRaisesRegex(ValueError, "different entries"):
            save_entries(
                self.store,
                {
                    "request_id": first["request_id"],
                    "entries": [{"kind": "meal", "data": {**meal["data"], "protein": 9}}],
                },
            )
        self.store.reset()
        with self.store.connect() as con:
            self.assertIsNone(
                con.execute(
                    "SELECT name FROM sqlite_master WHERE name='agent_save_requests'"
                ).fetchone()
            )

    def test_mcp_read_search_and_save_use_same_validators(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "save_entries",
                    "arguments": {
                        "request_id": str(uuid.uuid4()),
                        "entries": [
                            {
                                "kind": "meal",
                                "data": {
                                    "date": "2026-12-10",
                                    "description": "Eggs",
                                    "protein": 13,
                                },
                            }
                        ],
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "journal_state", "arguments": {"date": "2026-12-10"}},
            },
        ]
        output = io.StringIO()
        with (
            patch("sys.stdin", io.StringIO("\n".join(json.dumps(r) for r in requests))),
            patch("sys.stdout", output),
        ):
            mcp(self.store)
        responses = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(responses), 4)
        self.assertEqual(responses[1]["result"]["tools"][0]["name"], "journal_state")
        state = json.loads(responses[-1]["result"]["content"][0]["text"])
        self.assertEqual(state["entries"][0]["protein"], 13)


if __name__ == "__main__":
    unittest.main()
