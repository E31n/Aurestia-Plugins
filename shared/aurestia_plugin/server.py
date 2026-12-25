"""The HTTP side of a plugin."""

from __future__ import annotations

import contextlib
import hmac
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .source import PluginError, Source

log = logging.getLogger(__name__)
MAX_BODY = 64 * 1024
LOCAL = {"127.0.0.1", "localhost", "[::1]"}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # The app asks all sources at once when it starts. Five, the default, turns some of them away.
    request_queue_size = 64

    def __init__(self, address: tuple[str, int], source: Source, token: str | None = None):
        super().__init__(address, Handler)
        self.source = source
        self.token = token
        self.local = address[0] in ("127.0.0.1", "localhost", "::1")


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"
    server_version = "aurestia-plugin"
    timeout = 60

    def handle(self) -> None:
        with contextlib.suppress(ConnectionError):
            super().handle()

    def do_GET(self) -> None:
        self._answer("GET")

    def do_POST(self) -> None:
        self._answer("POST")

    def _answer(self, method: str) -> None:
        try:
            if method == "GET" and self._page():
                return
            body = self._body()
            status, reply = 200, self._route(method, body)
        except PluginError as error:
            status = error.status
            reply = {"code": error.code, "message": error.message, "retryAfterMs": error.retry_after_ms}
        except Exception:
            log.exception("%s %s", method, urlsplit(self.path).path)
            status, reply = 500, {"code": "unavailable", "message": "the plugin failed", "retryAfterMs": None}
        data = json.dumps(reply, ensure_ascii=False).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:
            # The app did not want to wait, or was closed.
            self.close_connection = True

    def _page(self) -> bool:
        self._allowed()
        url = urlsplit(self.path)
        page = self.server.source.page(url.path, {key: values[0] for key, values in parse_qs(url.query).items()})
        if page is None:
            return False
        data = page.html.encode()
        self.send_response(302 if page.to else page.status)
        if page.to:
            self.send_header("Location", page.to)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)
        return True

    def _body(self) -> dict[str, Any]:
        length = self.headers.get("Content-Length", "0")
        if not length.isdigit() or int(length) > MAX_BODY:
            self.close_connection = True
            raise PluginError("invalid", "the request is too large")
        raw = self.rfile.read(int(length))
        if not raw:
            return {}
        try:
            value = json.loads(raw)
        except ValueError as error:
            raise PluginError("invalid", "the request is not JSON") from error
        if not isinstance(value, dict):
            raise PluginError("invalid", "the request is not an object")
        return value

    def _allowed(self) -> None:
        # A page in the browser must not reach a service on this computer under a name of its own.
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        if self.server.local and host not in LOCAL:
            raise PluginError("unauthorized", "unknown host")

    def _route(self, method: str, body: dict[str, Any]) -> Any:
        self._allowed()
        url = urlsplit(self.path)
        parts = [unquote(part) for part in url.path.strip("/").split("/")]
        source = self.server.source
        token = self.server.token
        if parts == ["manifest"] and method == "GET":
            return source.manifest(token is not None)
        if token and not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), f"Bearer {token}".encode()
        ):
            raise PluginError("unauthorized", "the token is wrong")
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        limit = query.get("limit", "50")
        count = max(1, min(int(limit), 1000)) if limit.isdigit() else 50
        match method, parts:
            case "GET", ["health"]:
                return source.health()
            case "GET", ["search"]:
                return {"items": source.search(query.get("q", ""), count), "cursor": None}
            case "GET", ["tracks", id]:
                return source.track(id)
            case "GET", ["albums", id]:
                return source.album(id)
            case "GET", ["artists", id]:
                return source.artist(id)
            case "GET", ["lyrics", id]:
                return {"items": source.lyrics(id)}
            case "GET", ["similar", id]:
                return {"items": source.similar(id, count)}
            case "GET", ["playlists"]:
                return {"items": source.playlists()}
            case "GET", ["playlists", id]:
                return source.playlist(id)
            case "GET", ["changes"]:
                return source.changes(query.get("cursor", ""))
            case "POST", ["stream", id]:
                kbps = body.get("maxKbps")
                accept = body.get("accept")
                return source.stream(
                    id,
                    kbps if isinstance(kbps, int) else None,
                    [name for name in accept if isinstance(name, str)] if isinstance(accept, list) else [],
                )
        raise PluginError("unsupported", "this source does not do that")

    def log_message(self, format: str, *args: Any) -> None:
        log.debug(format, *args)
