"""Penghubung ekstensi browser: server kecil yang hanya bisa diakses dari komputer ini."""
import http.server
import json
import os
import re
import threading
import urllib.request

from versi import VERSION

PORT = 17654
extension_version = ""                     # diisi aplikasi; ekstensi memuat ulang dirinya bila berbeda
HEADERS = ("Cookie", "Referer", "User-Agent")
_ORIGIN = re.compile(r"(chrome|moz)-extension://[\w-]+")


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"      # di Windows opsi ini mengizinkan port ganda


def start(on_add, on_show):
    """on_add(list[dict]) dan on_show() dipanggil dari thread server. OSError jika port sudah dipakai."""

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *a):
            pass

        def reply(self, code, data):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/ping":
                self.reply(200, {"app": "artia", "version": VERSION, "extension": extension_version})
            elif self.path == "/show" and self.headers.get("X-Artia"):   # situs web tidak bisa mengirim header ini
                on_show()
                self.reply(200, {"ok": True})
            else:
                self.reply(404, {})

        def do_POST(self):
            # Situs web biasa tidak bisa memalsukan Origin, jadi hanya ekstensi yang diterima.
            if not _ORIGIN.fullmatch(self.headers.get("Origin") or ""):
                return self.reply(403, {"error": "ditolak"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if self.path != "/add" or not 0 < n <= 1_000_000:
                    raise ValueError
                items = []
                for x in json.loads(self.rfile.read(n))["items"][:200]:
                    url = str(x["url"])
                    if not url.startswith(("http://", "https://")):
                        raise ValueError
                    h = {k: re.sub(r"[\r\n]", "", str(v))
                         for k, v in (x.get("headers") or {}).items() if k in HEADERS and v}
                    items.append({"url": url, "headers": h, "video": x.get("video") is True})
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.reply(400, {"error": "data tidak valid"})
            on_add(items)
            self.reply(200, {"ok": True})

    srv = Server(("127.0.0.1", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def already_running(show=False):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{PORT}/ping", timeout=2) as r:
            running = json.load(r).get("app") == "artia"
        if running and show:
            req = urllib.request.Request(f"http://127.0.0.1:{PORT}/show", headers={"X-Artia": "1"})
            opener.open(req, timeout=2).close()
        return running
    except (OSError, ValueError, AttributeError):
        return False
