"""Native-app server: journal tools and an external agent, without model inference."""

import argparse
import hashlib
import json
import secrets
import shlex
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit

from .exercise_matching import rank_exercises
from .server import Handler
from .store import CATALOG, Store, valid_date


def workspace_id(directory):
    return hashlib.sha256(str(Path(directory).resolve()).encode()).hexdigest()[:20]


def agent_settings(raw):
    provider = raw.get("provider", "codex")
    target = raw.get("target", "").strip()
    if provider not in ("codex", "claude", "custom"):
        raise ValueError("Choose Codex, Claude or a custom agent.")
    if len(target) > 2000:
        raise ValueError("Use a shorter agent link.")
    if target:
        parsed = urlsplit(target)
        if parsed.scheme not in ("https", "codex", "claude") or (
            parsed.scheme == "https" and not parsed.netloc
        ):
            raise ValueError("Use an https, codex or claude app link.")
        if parsed.username or parsed.password or any(ord(c) < 32 for c in target):
            raise ValueError("Use an agent link without credentials or control characters.")
    return {"provider": provider, "target": target}


class LocalSearch:
    def __init__(self, store):
        self.store = store

    def search_exercises(self, query, *, limit=30, tracked=False, body_part=""):
        allowed = None
        if tracked:
            allowed = {
                x["exercise_id"]
                for e in self.store.entries()
                if e["kind"] in ("workout", "home_workout")
                for x in e["exercises"]
            }
        if query:
            ids = rank_exercises(query, limit=len(CATALOG))
        else:
            ids = [e["id"] for e in CATALOG]
        catalog = {e["id"]: e for e in CATALOG}
        return [
            {**catalog[eid], "score": len(ids) - i}
            for i, eid in enumerate(ids)
            if (allowed is None or eid in allowed)
            and (not body_part or body_part in catalog[eid].get("bodyParts", []))
        ][:limit]


class DesktopServer(ThreadingHTTPServer):
    def __init__(self, address, directory, workspace=None):
        self.store = Store(directory)
        self.workspace = Path(workspace or directory).resolve()
        self.demo = False
        self.token = secrets.token_urlsafe(32)
        self.coach = SimpleNamespace(
            current_request=None, lock=threading.Lock(), retrieval=LocalSearch(self.store)
        )
        self.connections = SimpleNamespace(
            public=lambda: {"active": "external"},
            clear=lambda: self.config_path.unlink(missing_ok=True),
        )
        self.config_path = self.store.directory / "desktop-agent.json"
        super().__init__(address, DesktopHandler)

    def config(self):
        try:
            return agent_settings(json.loads(self.config_path.read_text()))
        except (OSError, ValueError, TypeError, AttributeError):
            return agent_settings({})

    def public_config(self):
        return {
            **self.config(),
            "workspace": str(self.workspace),
            "data_dir": str(self.store.directory.resolve()),
            "bridge": str(Path(__file__).resolve().parent / "journal_agent.py"),
            "python": sys.executable,
        }

    def handoff(self, body):
        day = valid_date(body.get("date"))
        kind = body.get("kind", "any")
        if kind not in (
            "any",
            "workout",
            "home_workout",
            "meal",
            "cardio",
            "creatine",
            "supplement",
            "sleep",
            "analysis",
        ):
            raise ValueError("Choose a logging or analysis task.")
        notes = body.get("notes", "")
        if not isinstance(notes, str) or len(notes) > 12000:
            raise ValueError("Keep your notes within 12,000 characters.")
        config = self.public_config()
        command = shlex.join([config["python"], config["bridge"], "--data-dir", config["data_dir"]])
        task = (
            "Analyze my saved fitness journal"
            if kind == "analysis"
            else f"Help me log {kind if kind != 'any' else 'my food, training or intake'}"
        )
        prompt = (
            f"{task} for {day}.\n{notes.strip()}\n\n"
            "This is my local Blaze Athletics journal. Read the current journal before writing; "
            "preserve existing entries and every workout set. Ask before guessing essential workout details. "
            "For meals, estimate protein, a realistic protein range and kcal; state portion assumptions. "
            "Save only when I ask to log or approve an estimate, then verify the saved entries. "
            "Analysis requests are read-only. Do not commit or push personal journal data.\n"
            f"Journal tools (local terminal):\n{command} --help\n"
            f"{command} state --date {day}\n"
            "Use catalog to find exercise IDs; save accepts JSON with a unique request_id UUID and entries array on stdin and needs --confirm. Reuse a request_id only on a retry, so repeated meals can be logged as separate events. "
            "Existing gym workouts require their ID and fingerprint to edit. "
            "If you cannot run local commands, ask me to connect the journal MCP server; do not claim anything was saved."
        )
        target = config["target"]
        if not target and config["provider"] == "codex":
            target = "codex://threads/new?" + urlencode(
                {"path": config["workspace"], "prompt": prompt}
            )
        elif not target:
            target = "https://claude.ai/new"
        return {"url": target, "prompt": prompt, "provider": config["provider"], "date": day}


class DesktopHandler(Handler):
    def send(self, value, status=200, mime="application/json; charset=utf-8"):
        path = urlsplit(self.path).path
        if status == 200 and isinstance(value, dict) and path == "/api/state":
            value = {
                **value,
                "desktop": self.server.public_config(),
                "messages": [],
                "drafts": [],
                "chat_hidden_drafts": [],
            }
        if status == 200 and path == "/" and isinstance(value, bytes):
            value = value.replace(
                b"</head>",
                b'<link rel="stylesheet" href="/desktop-agent.css"><script src="/desktop-agent.js" defer></script></head>',
            )
        return super().send(value, status, mime)

    def do_GET(self):
        if not self.trusted_host():
            return self.send({"error": "Use the local app address."}, 403)
        path = urlsplit(self.path).path
        if path == "/api/health":
            return self.send(
                {
                    "app": "blaze-desktop",
                    "demo": False,
                    "workspace_id": workspace_id(self.server.store.directory),
                }
            )
        if path in ("/api/chat-state", "/api/coach-status", "/api/coach-skills"):
            return self.send({"error": "Use your external agent."}, 410)
        return super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/desktop-settings", "/api/desktop-handoff"):
            allowed = (
                "/api/entry",
                "/api/delete",
                "/api/profile",
                "/api/supplements",
                "/api/draft-preview",
                "/api/approve",
                "/api/dismiss",
                "/api/reset",
            )
            if path not in allowed:
                return self.send(
                    {"error": "Built-in inference is disabled. Open your agent instead."}, 410
                )
            return super().do_POST()
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if not self.trusted_host() or self.headers.get("Origin", origin) != origin:
            return self.send({"error": "Request rejected."}, 403)
        if self.headers.get("X-App-Token") != self.server.token:
            return self.send({"error": "Reconnect to the app.", "code": "session_expired"}, 403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 64000 or self.headers.get_content_type() != "application/json":
                raise ValueError("Use a bounded JSON request.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Use a JSON object.")
            if path.endswith("settings"):
                config = agent_settings(body)
                temporary = self.server.config_path.with_suffix(".tmp")
                temporary.write_text(json.dumps(config))
                temporary.chmod(0o600)
                temporary.replace(self.server.config_path)
                return self.send(config)
            return self.send(self.server.handoff(body))
        except (ValueError, TypeError, AttributeError) as error:
            return self.send({"error": str(error)}, 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--port", type=int, default=8876)
    args = parser.parse_args()
    server = DesktopServer(("127.0.0.1", args.port), args.data_dir, args.workspace)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
