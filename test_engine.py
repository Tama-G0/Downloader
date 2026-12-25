"""Uji mesin unduhan memakai server lokal. Jalankan: python test_engine.py"""
import hashlib
import http.server
import os
import tempfile
import threading
import time
import unittest

import engine
from engine import Manager, DONE, PAUSED, FAILED, SCHEDULED

DATA = os.urandom(12 * 1024 * 1024 + 123)
SHA = hashlib.sha256(DATA).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    live = peak = 0
    lock = threading.Lock()
    etag = '"v1"'
    drops = 0
    cookies = {}
    delay = 0.004

    def log_message(self, *a):
        pass

    def do_GET(self):
        H = Handler
        p = self.path.split("?")[0]
        H.cookies[p] = self.headers.get("Cookie")
        if p == "/redir":
            port = self.server.server_address[1]
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/after.bin")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if p in ("/404", "/403"):
            return self.send_error(int(p[1:]))
        if p == "/empty.txt":
            self.send_response(416 if self.headers.get("Range") else 200)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if p == "/chunked":
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''lapor%20an.pdf")
            self.end_headers()
            for i in range(0, len(DATA), 1 << 20):
                c = DATA[i:i + (1 << 20)]
                self.wfile.write(b"%x\r\n" % len(c) + c + b"\r\n")
            return self.wfile.write(b"0\r\n\r\n")
        a, b, rng = 0, len(DATA) - 1, self.headers.get("Range")
        if rng and p != "/norange.bin" and self.headers.get("If-Range", H.etag) == H.etag:
            a, b = (int(x) for x in rng[6:].split("-"))
            with H.lock:
                H.live += 1
                H.peak = max(H.peak, H.live)
                over = p == "/limit2.bin" and H.live > 2
            if over:
                with H.lock:
                    H.live -= 1
                return self.send_error(503)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
        else:
            rng = None
            self.send_response(200)
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("ETag", H.etag)
        self.end_headers()
        try:
            i = a
            while i <= b:
                self.wfile.write(DATA[i:min(i + 65536, b + 1)])
                i += 65536
                time.sleep(H.delay)
                if p == "/flaky.bin" and i - a > 400000 and H.drops < 10:
                    H.drops += 1
                    self.close_connection = True
                    self.connection.close()
                    return
        except OSError:
            self.close_connection = True
        finally:
            if rng:
                with H.lock:
                    H.live -= 1


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a):
        pass


def wait(d, *states, t=60):
    end = time.time() + t
    while d.status not in states:
        if time.time() > end:
            raise AssertionError(f"habis waktu: {d.status} {d.error} {d.got}/{d.total}")
        time.sleep(0.02)


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.out = os.path.join(self.tmp.name, "out")
        self.m = self.manager()
        Handler.peak = Handler.drops = Handler.live = 0
        Handler.etag, Handler.delay = '"v1"', 0.004

    def manager(self):
        m = Manager(os.path.join(self.tmp.name, "data"))
        m.apply_settings({"folder": self.out, "by_category": True})
        return m

    def tearDown(self):
        self.m.close()
        self.tmp.cleanup()

    def check(self, d):
        with open(d.path, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), SHA)
        self.assertFalse(os.path.exists(d.part))

    def test_multi(self):
        d = self.m.add(self.base + "/film.mp4")
        wait(d, DONE, FAILED)
        self.check(d)
        self.assertGreaterEqual(Handler.peak, 6)
        self.assertTrue(d.folder.endswith("Video"))

    def test_same_name(self):
        ds = [self.m.add(self.base + "/a.zip") for _ in range(3)]
        for d in ds:
            wait(d, DONE, FAILED)
            self.check(d)
        self.assertEqual(sorted(d.name for d in ds), ["a (1).zip", "a (2).zip", "a.zip"])

    def test_pause_resume_and_reopen(self):
        Handler.delay = 0.03
        d = self.m.add(self.base + "/a.zip")
        for _ in range(4):
            while d.got < 1_000_000 or d.status != "mengunduh":
                time.sleep(0.01)
            self.m.pause(d)
            time.sleep(0.05)
            self.m.resume(d)
        time.sleep(0.6)
        self.m.close()
        before = d.got
        self.m = self.manager()
        d = self.m.items[0]
        self.assertEqual(d.status, PAUSED)
        self.assertEqual(d.got, before)
        self.assertGreater(before, 0)
        Handler.delay = 0.004
        self.m.resume(d)
        wait(d, DONE, FAILED)
        self.check(d)

    def test_flaky(self):
        d = self.m.add(self.base + "/flaky.bin")
        wait(d, DONE, FAILED)
        self.assertEqual(d.error, "")
        self.check(d)
        self.assertEqual(Handler.drops, 10)

    def test_connection_limit(self):
        d = self.m.add(self.base + "/limit2.bin")
        wait(d, DONE, FAILED)
        self.assertEqual(d.error, "")
        self.check(d)

    def test_norange_and_chunked(self):
        a = self.m.add(self.base + "/norange.bin")
        b = self.m.add(self.base + "/chunked")
        for d in (a, b):
            wait(d, DONE, FAILED)
            self.check(d)
        self.assertEqual(b.name, "lapor an.pdf")

    def test_empty(self):
        d = self.m.add(self.base + "/empty.txt")
        wait(d, DONE, FAILED)
        self.assertEqual(os.path.getsize(d.path), 0)

    def test_errors(self):
        for p in ("/404", "/403"):
            d = self.m.add(self.base + p)
            wait(d, FAILED, DONE, t=5)
            self.assertEqual(d.status, FAILED)
            self.assertIn(p[1:], d.error)
        for bad in ("file:///etc/passwd", "ftp://x/y", "halo"):
            self.assertRaises(ValueError, self.m.add, bad)

    def test_changed_on_server(self):
        Handler.delay = 0.03
        d = self.m.add(self.base + "/a.zip")
        while d.got < 1_000_000:
            time.sleep(0.01)
        self.m.pause(d)
        Handler.etag, Handler.delay = '"v2"', 0.004
        self.m.resume(d)
        wait(d, FAILED, DONE)
        self.assertIn("berubah", d.error)
        self.m.restart(d)
        wait(d, DONE)
        self.check(d)

    def test_speed_limit(self):
        self.m.apply_settings({"speed_limit_kb": 4096})
        t = time.time()
        d = self.m.add(self.base + "/a.zip")
        wait(d, DONE, FAILED)
        self.assertGreater(time.time() - t, 2.5)
        self.check(d)

    def test_queue_limit(self):
        self.m.apply_settings({"max_active": 1})
        ds = [self.m.add(self.base + "/a.zip") for _ in range(3)]
        most = 0
        while any(d.status != DONE for d in ds):
            most = max(most, sum(d.status == "mengunduh" for d in ds))
            time.sleep(0.01)
        self.assertEqual(most, 1)

    def test_schedule(self):
        self.assertTrue(engine.in_window("23:00", "06:00", "02:00"))
        self.assertFalse(engine.in_window("23:00", "06:00", "12:00"))
        self.assertFalse(engine.in_window("08:00", "10:00", "10:00"))
        self.m.apply_settings({"schedule_start": "00:00", "schedule_stop": "00:00"})
        d = self.m.add(self.base + "/a.zip", scheduled=True)
        time.sleep(0.8)
        self.assertEqual(d.status, SCHEDULED)
        self.m.apply_settings({"schedule_stop": "24:00"})
        wait(d, DONE, FAILED)
        self.check(d)

    def test_cookie_not_leaked(self):
        d = self.m.add(self.base + "/redir", headers={"Cookie": "rahasia=1"})
        wait(d, DONE, FAILED)
        self.check(d)
        self.assertEqual(Handler.cookies["/redir"], "rahasia=1")
        self.assertIsNone(Handler.cookies["/after.bin"])
        self.m.save()
        with open(self.m.file) as f:
            self.assertNotIn("rahasia", f.read())

    def test_remove_cleans_part(self):
        Handler.delay = 0.03
        d = self.m.add(self.base + "/a.zip")
        while d.got < 500_000:
            time.sleep(0.01)
        part = d.part
        self.assertTrue(os.path.exists(part))
        self.m.remove(d).join()
        self.assertFalse(os.path.exists(part))

    def test_import_old(self):
        import json
        base = os.path.join(self.tmp.name, "pindah")
        os.makedirs(os.path.join(base, "Lajur"))
        part = os.path.join(base, "a.zip")
        open(part + ".lajur", "wb").close()
        d = self.m.add(self.base + "/a.zip", scheduled=True).to_dict()
        d.update(folder=base, name="a.zip", status=PAUSED)
        with open(os.path.join(base, "Lajur", "data.json"), "w") as f:
            json.dump({"settings": {"connections": 5, "extension_seen": True}, "items": [d]}, f)
        m = Manager(os.path.join(base, "Artia Downloader"))
        self.assertEqual((m.settings["connections"], m.settings["extension_seen"]), (5, False))
        self.assertTrue(os.path.exists(m.items[0].part))
        m.close()

    def test_names(self):
        self.assertEqual(engine.clean_name("../../a:b?.txt"), "_.._a_b_.txt")
        self.assertEqual(engine.clean_name("con.txt"), "_con.txt")


if __name__ == "__main__":
    unittest.main(verbosity=1)
