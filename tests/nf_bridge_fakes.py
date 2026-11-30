from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


class _Handler(BaseHTTPRequestHandler):
    nf_points: dict[str, float] = {}
    nf_uuids: dict[str, str] = {}
    cosim_session: str = "test-session"
    cosim_outputs: dict[str, float] = {}
    cosim_actuators: list[dict[str, Any]] = []
    last_patch: list[dict[str, Any]] = []
    mode: str = "documented"

    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def _read_json(self) -> Any:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return None
        return json.loads(self.rfile.read(length))

    def _send(self, code: int, payload: Any = None) -> None:
        body = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/v1/bacnet/configuration":
            points = [
                {"name": name, "uuid": uid} for name, uid in _Handler.nf_uuids.items()
            ]
            self._send(200, {"points": points})
            return
        if path == "/api/v1/bacnet/local":
            rows = [{"name": k, "present_value": v} for k, v in _Handler.nf_points.items()]
            self._send(200, {"points": rows})
            return
        if path.startswith("/v1/sessions/") and path.endswith("/outputs"):
            query = parse_qs(urlparse(self.path).query)
            roles = query.get("roles", query.get("role", [""]))[0].split(",")
            values = [
                {"role_id": role, "value": _Handler.cosim_outputs.get(role, 0.0), "unit": "C"}
                for role in roles
                if role
            ]
            if _Handler.mode == "legacy":
                items = [{"role": v["role_id"], "val": v["value"], "u": v["unit"]} for v in values]
                self._send(200, {"items": items})
            else:
                self._send(200, {"values": values})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        body = self._read_json()
        if path == "/v1/sessions":
            if _Handler.mode == "legacy":
                body = {"data": {"id": _Handler.cosim_session, "t": "2024-06-01T12:00:00Z"}}
            else:
                body = {"session_id": _Handler.cosim_session, "simulation_time": "2024-06-01T12:00:00Z"}
            self._send(200, body)
            return
        if path.endswith("/actuators") and body:
            if _Handler.mode == "legacy":
                items = body.get("items", [])
                _Handler.cosim_actuators.extend(items)
            else:
                _Handler.cosim_actuators.extend(body.get("values", []))
            self._send(200, {"accepted": len(_Handler.cosim_actuators)})
            return
        if path.endswith("/step"):
            self._send(200, {"simulation_time": "2024-06-01T12:01:00Z", "completed": True})
            return
        self._send(404)

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/v1/bacnet/local":
            body = self._read_json() or {}
            rows = body.get("points", [])
            _Handler.last_patch = rows
            for row in rows:
                for name, uid in _Handler.nf_uuids.items():
                    if uid == row.get("uuid"):
                        _Handler.nf_points[name] = float(row["present_value"])
            self._send(200, {"updated": len(rows)})
            return
        self._send(404)

    def do_DELETE(self) -> None:
        self._send(204)


def start_fake_server() -> tuple[HTTPServer, threading.Thread]:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def reset_fakes() -> None:
    _Handler.nf_points = {}
    _Handler.nf_uuids = {}
    _Handler.cosim_outputs = {}
    _Handler.cosim_actuators = []
    _Handler.last_patch = []
    _Handler.mode = "documented"