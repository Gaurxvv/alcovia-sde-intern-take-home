"""HTTP transport layer for the Alcovia assistant tool service."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from alcovia_tools.errors import err_response, ok_response
from alcovia_tools.store import DataStore
from alcovia_tools.tools import execute_tool, get_tool_definitions


class ToolHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer holding a shared DataStore."""

    def __init__(self, server_address: tuple[str, int], store: DataStore) -> None:
        self.store = store
        super().__init__(server_address, ToolHTTPHandler)


class ToolHTTPHandler(BaseHTTPRequestHandler):
    """Handles GET /tools, POST /tools/<tool_name>, and POST /reset."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _drain_body(self) -> bytes | None:
        """Read and return Content-Length bytes, or send 400 and close on invalid lengths."""
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return b""
        try:
            length = int(length_header)
        except ValueError:
            self.close_connection = True
            self._send_json(400, err_response("invalid_request", "Invalid Content-Length header."))
            return None
        if length < 0:
            self.close_connection = True
            self._send_json(400, err_response("invalid_request", "Invalid Content-Length header."))
            return None
        if length == 0:
            return b""
        raw = self.rfile.read(length)
        if len(raw) < length:
            self.close_connection = True
        return raw

    def _read_json_body(self) -> dict[str, Any] | None:
        raw = self._drain_body()
        if raw is None:
            return None
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.close_connection = True
            self._send_json(400, err_response("invalid_request", "Request body must be valid JSON."))
            return None
        if not isinstance(parsed, dict):
            self.close_connection = True
            self._send_json(400, err_response("invalid_request", "Request body must be a JSON object."))
            return None
        return parsed

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/tools":
            self._send_json(200, {"tools": get_tool_definitions()})
            return
        self._send_json(404, err_response("not_found", f"Unknown endpoint: {path}"))

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        store: DataStore = self.server.store  # type: ignore[attr-defined]

        if path == "/reset":
            if self._drain_body() is None:
                return
            store.reset()
            self._send_json(200, ok_response({"reset": True}))
            return

        if path.startswith("/tools/") and len(path) > len("/tools/"):
            tool_name = path[len("/tools/"):]
            if "/" in tool_name:
                self.close_connection = True
                self._send_json(404, err_response("not_found", f"Unknown endpoint: {path}"))
                return
            body = self._read_json_body()
            if body is None:
                return
            result = execute_tool(
                store=store,
                tool_name=tool_name,
                caller_id=body.get("caller_id"),
                role=body.get("role"),
                args=body.get("args", {}),
            )
            if (
                not result["ok"]
                and result["error"]["code"] == "not_found"
                and result["error"]["message"].startswith("Unknown tool:")
            ):
                self._send_json(404, result)
                return
            self._send_json(200, result)
            return

        self.close_connection = True
        self._send_json(404, err_response("not_found", f"Unknown endpoint: {path}"))


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    data_dir: Path | str = "data",
    log_path: Path | str = "actions_log.jsonl",
) -> ToolHTTPServer:
    """Create a configured ToolHTTPServer instance."""
    store = DataStore(data_dir=data_dir, log_path=log_path)
    return ToolHTTPServer((host, port), store)
