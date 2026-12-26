"""Uji modul torrent: dipasang sungguhan dari PyPI, lalu mengunduh dari pembagi di komputer ini.

Jalankan: python test_torrent.py   (perlu internet untuk memasang modulnya)
"""
import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

import engine
import keamanan
import torrent
from engine import ACTIVE, DONE, FAILED, PAUSED, Manager

TMP = tempfile.mkdtemp()
os.environ["ARTIA_DATA"] = os.path.join(TMP, "data")

# Pembagi dijalankan sebagai proses sendiri memakai modul yang sama. Modulnya disalin dulu,
# supaya uji penghapusan tidak terhalang oleh berkas yang sedang dipakai proses ini.
SEED = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
import libtorrent as lt
base, tracker, rate = sys.argv[2], sys.argv[3], int(sys.argv[4])
s = lt.session({"listen_interfaces": "127.0.0.1:0", "enable_dht": False, "enable_lsd": False,
                "enable_upnp": False, "enable_natpmp": False, "upload_rate_limit": rate})
f = lt.ip_filter()
f.add_rule("0.0.0.0", "255.255.255.255", 1 << lt.session.global_peer_class_id)
s.set_peer_class_filter(f)
s.apply_settings({"allow_multiple_connections_per_ip": True})
for name in os.listdir(base):
    t = lt.create_torrent(lt.list_files(os.path.join(base, name)))
    t.add_tracker(tracker)
    lt.set_piece_hashes(t, base)
    buf = lt.bencode(t.generate())
    p = lt.load_torrent_buffer(buf)
    magnet = lt.make_magnet_uri(p)
    p.save_path = base
    p.flags = lt.torrent_flags.seed_mode                   # tanpa auto_managed, supaya langsung membagikan
    s.add_torrent(p)
    with open(os.path.join(sys.argv[5], name + ".torrent"), "wb") as f:
        f.write(buf)
    with open(os.path.join(sys.argv[5], name + ".magnet"), "w") as f:
        f.write(magnet + "&x.pe=127.0.0.1:%d" % s.listen_port())
print(s.listen_port(), flush=True)
sys.stdin.read()
"""


class Tracker(http.server.BaseHTTPRequestHandler):
    port = 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        peers = b"\x7f\0\0\1" + Tracker.port.to_bytes(2, "big")
        body = b"d8:intervali60e5:peers6:" + peers + b"e"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass                                                      # prosesnya sudah ditutup


def share(base, out, lib):
    """Bagikan setiap isi folder base. File .torrent dan link magnetnya ditulis ke folder out."""
    os.makedirs(out, exist_ok=True)
    script = os.path.join(TMP, "bagi.py")
    with open(script, "w") as f:
        f.write(SEED)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tracker)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p = subprocess.Popen(
        [sys.executable, "-W", "ignore", script, lib, base, f"http://127.0.0.1:{srv.server_address[1]}/announce",
         "3000000", out], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    Tracker.port = int(p.stdout.readline())
    return p


def until(test, seconds=30):
    end = time.time() + seconds
    while not test():
        if time.time() > end:
            raise AssertionError("habis waktu")
        time.sleep(.02)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print(torrent.install())
        cls.web, cls.out = os.path.join(TMP, "bagi"), os.path.join(TMP, "torrent")
        pack = os.path.join(cls.web, "Paket Uji", "dalam")
        os.makedirs(pack)
        for path, n in (("Paket Uji/satu.bin", 3_000_000), ("Paket Uji/dalam/dua é.bin", 2_000_000),
                        ("Paket Uji/pasang.exe", 50_000),
                        ("film.mkv", 4_000_000), ("besar.iso", 12_000_000)):
            with open(os.path.join(cls.web, path), "wb") as f:
                f.write(os.urandom(n))
        lib = os.path.join(TMP, "lib")
        shutil.copytree(torrent._folder(), lib)
        cls.seed = share(cls.web, cls.out, lib)

    @classmethod
    def tearDownClass(cls):
        torrent.CLIENT.shutdown()
        cls.seed.stdin.close()
        cls.seed.wait()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        if not torrent.installed():
            torrent.install()

    def manager(self, **settings):
        m = Manager(tempfile.mkdtemp(dir=TMP))
        m.apply_settings({"folder": os.path.join(m.dir, "out"), "scan": False, **settings})
        self.addCleanup(m.close)
        return m

    def file(self, name):
        return os.path.join(self.out, name + ".torrent")

    def magnet(self, name):
        with open(os.path.join(self.out, name + ".magnet")) as f:
            return f.read()

    def done(self, d):
        until(lambda: d.status in (DONE, FAILED))
        self.assertEqual((d.status, d.error), (DONE, ""))

    def test_magnet_all_files(self):
        m = self.manager()
        got = torrent.inspect(self.magnet("Paket Uji"), folder=m.dir)
        self.assertEqual((got["name"], len(got["files"])), ("Paket Uji", 3))
        d = m.add_torrent(got)
        self.done(d)
        self.assertEqual(d.path, os.path.join(m.dir, "out", "Torrent", "Paket Uji"))
        for n in ("satu.bin", "dalam/dua é.bin", "pasang.exe"):
            self.assertEqual(sha(os.path.join(self.web, "Paket Uji", n)), sha(os.path.join(d.path, n)))
        self.assertEqual(os.listdir(d.folder), ["Paket Uji"])         # tanpa sisa folder sementara
        self.assertEqual(d.got, d.total)
        if os.name == "nt":
            with open(os.path.join(d.path, "pasang.exe") + ":Zone.Identifier") as f:
                self.assertIn("ZoneId=3", f.read())
        # Muat ulang dari simpanan, lalu hapus beserta foldernya.
        self.assertIsInstance(m._item(d.to_dict()), torrent.Torrent)
        state = d.state
        m.remove(d, delete_file=True).join()
        self.assertFalse(os.path.exists(d.path) or os.path.exists(state))

    def test_chosen_files_only(self):
        m = self.manager(by_category=False)
        got = torrent.inspect(self.file("Paket Uji"), folder=m.dir)
        one = next(f for f in got["files"] if f[1].endswith("satu.bin"))
        d = m.add_torrent(got, {one[0]})
        self.done(d)
        self.assertEqual(d.path, os.path.join(m.dir, "out", "Paket Uji"))
        self.assertEqual(os.listdir(d.path), ["satu.bin"])
        self.assertEqual(d.total, 3_000_000)

    def test_single_file_and_repeat(self):
        m = self.manager()
        d = m.add_torrent(torrent.inspect(self.file("film.mkv"), folder=m.dir))
        self.done(d)
        self.assertEqual(sha(d.path), sha(os.path.join(self.web, "film.mkv")))
        first = d.finished
        m.restart(d)
        until(lambda: d.status == DONE and d.finished != first)
        self.assertTrue(os.path.exists(d.path))

    def test_pause_resume_and_restart_app(self):
        m = self.manager(speed_limit_kb=1500)
        d = m.add_torrent(torrent.inspect(self.file("besar.iso"), folder=m.dir))
        until(lambda: d.got > 1_500_000 or d.status != ACTIVE and d.error)
        self.assertEqual(torrent.CLIENT.rate, 1500 * 1024)
        m.pause(d)
        d.run.thread.join(20)
        kept = d.got
        self.assertEqual(d.status, PAUSED)
        time.sleep(1)
        self.assertEqual(d.got, kept)
        m.resume(d)
        until(lambda: d.got > kept + 1_000_000)
        m.close()                                                     # tutup selagi berjalan
        kept = d.got
        m2 = Manager(m.dir)
        self.addCleanup(m2.close)
        m2.apply_settings({"speed_limit_kb": 0})
        d2 = m2.items[0]
        self.assertEqual((d2.status, d2.got), (PAUSED, kept))
        seen = []
        real = d2._progress
        d2._progress = lambda msg: (seen.append(msg["done"]), real(msg))
        m2.resume(d2)
        self.done(d2)
        self.assertGreater(max(seen[:2]), 1_000_000, "harus melanjutkan, bukan mengulang")
        self.assertEqual(sha(d2.path), sha(os.path.join(self.web, "besar.iso")))

    def test_remove_module_while_running(self):
        m = self.manager(speed_limit_kb=1000)
        d = m.add_torrent(torrent.inspect(self.file("besar.iso"), folder=m.dir))
        until(lambda: d.got > 500_000)
        torrent.remove(m)
        self.assertFalse(torrent.installed() or os.path.exists(torrent._root()))
        self.assertIsNone(torrent.CLIENT.p)
        self.assertEqual(d.status, PAUSED)
        m.resume(d)
        until(lambda: d.status == FAILED)
        self.assertIn("belum terpasang", d.error)
        self.assertRaises(engine.Fatal, torrent.inspect, self.file("film.mkv"), None, m.dir)
        torrent.install()
        m.apply_settings({"speed_limit_kb": 0})
        m.resume(d)
        self.done(d)
        self.assertEqual(sha(d.path), sha(os.path.join(self.web, "besar.iso")))

    def test_threat_in_folder(self):
        for name, new in (("scanner", lambda: "ada"), ("scan", lambda path, stop: (keamanan.THREAT, "Uji"))):
            p = mock.patch.object(keamanan, name, new)
            p.start()
            self.addCleanup(p.stop)
        m = self.manager(scan=True)
        d = m.add_torrent(torrent.inspect(self.file("Paket Uji"), folder=m.dir))
        self.done(d)
        until(lambda: d.scan == keamanan.THREAT)

    def test_module_crash(self):
        m = self.manager(speed_limit_kb=1000)
        d = m.add_torrent(torrent.inspect(self.file("besar.iso"), folder=m.dir))
        until(lambda: d.got > 0)
        torrent.CLIENT.p.kill()
        until(lambda: d.status == FAILED)
        self.assertIn("berhenti tiba-tiba", d.error)
        m.apply_settings({"speed_limit_kb": 0})
        m.resume(d)
        self.done(d)

    def test_bad_input(self):
        m = self.manager()
        bad = os.path.join(TMP, "rusak.torrent")
        with open(bad, "wb") as f:
            f.write(b"<html>bukan torrent</html>")
        for s in (bad, "magnet:?xt=urn:btih:123"):
            with self.assertRaisesRegex(engine.Fatal, "tidak valid"):
                torrent.inspect(s, folder=m.dir)
        self.assertEqual(os.listdir(os.path.join(m.dir, "torrent")), [])

    def test_cancel_magnet(self):
        stop = threading.Event()
        threading.Timer(1, stop.set).start()
        t = time.time()
        self.assertIsNone(torrent.inspect("magnet:?xt=urn:btih:" + "a" * 40, stop))
        self.assertLess(time.time() - t, 5)

    def test_corrupt_module(self):
        torrent.remove(self.manager())
        key = f"{torrent._python()}-{torrent._platform()}"
        with mock.patch.dict(torrent.SHA256, {key: "0" * 64}):
            with self.assertRaisesRegex(engine.Fatal, "rusak"):
                torrent.install()
        self.assertFalse(torrent.installed())
        with mock.patch.object(torrent, "HERE", TMP):                 # prosesnya tidak bisa jalan
            with self.assertRaisesRegex(engine.Fatal, "tidak bisa dijalankan"):
                torrent.install()
        self.assertFalse(os.path.exists(torrent._root()))

    def test_is_magnet(self):
        self.assertTrue(torrent.is_magnet("magnet:?xt=urn:btih:" + "a" * 40))
        self.assertTrue(torrent.is_magnet("MAGNET:?dn=x&xt=urn:btmh:1220ab"))
        for u in ("https://x/a.torrent", "magnet:?dn=x", "", "magnet"):
            self.assertFalse(torrent.is_magnet(u))


if __name__ == "__main__":
    unittest.main(verbosity=2)
