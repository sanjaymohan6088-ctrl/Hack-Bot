from __future__ import annotations

import threading
import time
import os
from collections import deque
from dataclasses import dataclass


from flask import Flask, jsonify, render_template

# Import your existing backend logic
import Hackathon as backend

app = Flask(__name__, static_folder="static", template_folder="static")


@dataclass
class LogMessage:
    role: str  # "user" | "mentor" | "system"
    text: str
    ts: float


_CHAT_SESSIONS_FILE = "chat_sessions.json"


def _read_sessions_file() -> list[dict]:
    try:
        if not os.path.exists(_CHAT_SESSIONS_FILE):
            return []
        import json

        with open(_CHAT_SESSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            return []
    except Exception:
        return []


def _write_sessions_file(sessions: list[dict]) -> None:
    import json

    tmp = _CHAT_SESSIONS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sessions, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _CHAT_SESSIONS_FILE)


def _new_session_id() -> str:
    import uuid

    return str(uuid.uuid4())


class BotController:
    def __init__(self):
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._logs = deque(maxlen=200)
        self._lock = threading.Lock()

        self.session_id: str = _new_session_id()
        self.session_created_at: float = time.time()
        self._session_logs: list[LogMessage] = []


    def add_log(self, role: str, text: str):
        with self._lock:
            msg = LogMessage(role=role, text=text, ts=time.time())
            self._logs.append(msg)
            self._session_logs.append(msg)


    def get_logs(self):
        with self._lock:
            return [
                {"role": m.role, "text": m.text, "ts": m.ts}
                for m in list(self._logs)
            ]

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _persist_current_session(self):
        # Persist only if there is content
        if not self._session_logs:
            return

        sessions = _read_sessions_file()
        sessions.append(
            {
                "session_id": self.session_id,
                "created_at": self.session_created_at,
                "logs": [
                    {"role": m.role, "text": m.text, "ts": m.ts}
                    for m in self._session_logs
                ],
            }
        )
        _write_sessions_file(sessions)

    def start_new_session(self):
        with self._lock:
            # Persist previous session before clearing
            self._persist_current_session()
            self.session_id = _new_session_id()
            self.session_created_at = time.time()
            self._logs.clear()
            self._session_logs = []

    def start(self):
        if self.is_running():
            return

        self._stop_event.clear()

        def run_bot():
            try:
                # Patch backend callbacks/stop flag
                backend.set_stop_event(self._stop_event)
                backend.set_log_callback(self.add_log)

                # Run backend loop (non-blocking from Flask perspective)
                backend.run_bot_loop()
            except Exception as e:
                self.add_log("system", f"Bot crashed: {e}")

        self._thread = threading.Thread(target=run_bot, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()



controller = BotController()


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/start")
def start():
    controller.start()
    return jsonify({"ok": True, "running": controller.is_running()})


@app.post("/stop")
def stop():
    controller.stop()
    return jsonify({"ok": True, "running": controller.is_running()})


@app.get("/logs")
def logs():
    return jsonify({"logs": controller.get_logs(), "running": controller.is_running()})


@app.get("/history")
def history():
    sessions = _read_sessions_file()
    # Return minimal info; UI can display session list + optionally last message
    response = []
    for s in sessions:
        logs = s.get("logs", [])
        last = logs[-1] if logs else None
        response.append(
            {
                "session_id": s.get("session_id"),
                "created_at": s.get("created_at"),
                "message_count": len(logs),
                "last_message": last,
            }
        )
    return jsonify({"sessions": response})


@app.post("/restart")
def restart():
    # Persist/close current session and start a new one
    try:
        controller.stop()
    except Exception:
        pass

    # Persist and reset current in-memory logs
    controller.start_new_session()

    return jsonify({"ok": True, "session_id": controller.session_id})


if __name__ == "__main__":


    # Recommended for local testing
    app.run(host="127.0.0.1", port=5000, debug=True)

