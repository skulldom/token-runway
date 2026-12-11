"""假的用量台：本地起一个只回 /api/snapshots 的小服务，测试和演示用。"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class FakeDesk:
    """用 with 打开；base_url 就是它的地址。payload 是 /api/snapshots 要回的内容。"""

    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.requests = 0
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        desk = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 —— 基类规定的方法名
                if self.path != "/api/snapshots":
                    self.send_error(404)
                    return
                desk.requests += 1
                body = json.dumps(desk.payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002 —— 基类签名
                return  # 不往控制台刷访问日志

        return Handler

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def __enter__(self) -> "FakeDesk":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
