"""Loopback HTTP boundary for browser sessions and authenticated SSH peers."""

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 4 * 1024**2
SHARED_PAGES = frozenset(
    {"catalog", "workspace-report", "episode", "mesh", "frame", "frames"}
)


class ViewerServer(ThreadingHTTPServer):
    """Bound the number of concurrent requests, including idle sockets."""

    request_queue_size = 32

    def __init__(self, port, handler, peer=None):
        self.slots = threading.BoundedSemaphore(32)
        self.peer = peer
        if not peer:
            from .folder_picker import Reviews
            from .project_picker import Selections

            self.folder_reviews = Reviews()
            self.project_selections = Selections()
        self.prefix = "/" if peer else "/s/" + secrets.token_hex(32) + "/"
        super().__init__(("127.0.0.1", port), handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class ViewerHandler(BaseHTTPRequestHandler):
    timeout = 20

    def log_message(self, *args):
        # The private path and request arguments must never enter access logs.
        pass

    def parse_request(self):
        if not super().parse_request():
            return False
        peer = self.server.peer
        hosts = self.headers.get_all("Host", [])
        valid = {
            f"{host}:{self.server.server_port}" for host in ("localhost", "127.0.0.1")
        }
        if peer:
            # The forwarder's HTTPConnection addresses the Unix socket as loopback.
            valid.add("127.0.0.1")
        prefix = self.server.prefix
        path = self.path[: len(prefix)]
        if (
            len(hosts) != 1
            or hosts[0] not in valid
            or not secrets.compare_digest(path.encode(), prefix.encode())
            or (peer and not peer.authorized(self))
            or (
                not peer
                and self.headers.get("Sec-Fetch-Site", "none")
                not in ("same-origin", "none")
            )
        ):
            self.send({}, code=403)
            return False
        self.path = "/" + self.path[len(prefix) :]
        return True

    def read_object(self):
        sizes = self.headers.get_all("Content-Length", [])
        if (
            len(sizes) != 1
            or not sizes[0].isascii()
            or not sizes[0].isdecimal()
            or len(sizes[0]) > 10
            or not 0 < int(sizes[0]) <= MAX_BODY
            or "Transfer-Encoding" in self.headers
        ):
            self.send({}, code=413)
            return None
        if (
            self.headers.get_content_type() != "application/json"
            or len(self.headers.get_all("Content-Type", [])) != 1
        ):
            self.send({}, code=415)
            return None
        raw = self.rfile.read(int(sizes[0]))
        if len(raw) != int(sizes[0]):
            raise ValueError("Incomplete request")
        body = json.loads(raw.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        return body

    def send(self, data, mime="application/json", code=200, pixels=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        if pixels is not None:
            self.send_header("X-RobotOps-Pixels", str(pixels))
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)
