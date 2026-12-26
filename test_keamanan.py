"""Uji perlindungan file berbahaya. Jalankan: python test_keamanan.py

Di Windows, Microsoft Defender yang asli ikut diuji dengan file uji standar EICAR (tidak berbahaya).
"""
import functools
import http.server
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import engine
import keamanan
from engine import DONE, FAILED, Manager
from keamanan import GONE, SAFE, SCANNING, THREAT, UNKNOWN

# Dipecah supaya antivirus tidak menandai berkas uji ini sendiri.
EICAR = ("X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + "EICAR-STANDARD-" + "ANTIVIRUS-TEST-FILE!$H+H*").encode()
FOUND = """Scan starting...
Scan finished.
Scanning C:\\x\\a.exe found 1 threats.

<===========================LIST OF DETECTED THREATS==========================>
----------------------------- Threat information ------------------------------
Threat                  : Virus:DOS/EICAR_Test_File
Resources               : 1 total
    file                : C:\\x\\a.exe
-------------------------------------------------------------------------------
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def until(test, seconds=60):
    end = time.time() + seconds
    while not test():
        if time.time() > end:
            raise AssertionError("habis waktu")
        time.sleep(.02)


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        web = self.path("web")
        os.makedirs(web)
        with open(os.path.join(web, "alat.exe"), "wb") as f:
            f.write(b"MZ" + b"\0" * 5000)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=web))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_address[1]}/alat.exe?token=rahasia"

    def path(self, *a):
        return os.path.join(self.tmp.name, *a)

    def manager(self):
        m = Manager(self.path("data"))
        m.apply_settings({"folder": self.path("out"), "by_category": False})
        self.addCleanup(m.close)
        return m

    def fake(self, scan):
        """Ganti Defender dengan fungsi tiruan supaya alurnya teruji di semua sistem."""
        for name, new in (("scanner", lambda: "ada"), ("scan", scan)):
            p = mock.patch.object(keamanan, name, new)
            p.start()
            self.addCleanup(p.stop)

    def test_can_run(self):
        for n in ("a.exe", "A.EXE", "foto.jpg.scr", "x.bat", "x.ps1", "x.lnk", "x.msi", "x.js"):
            self.assertTrue(keamanan.can_run(n), n)
        for n in ("a.pdf", "exe", "a.exe.txt", "film.mp4", "a.zip"):
            self.assertFalse(keamanan.can_run(n), n)

    def test_disguised_name(self):
        self.assertEqual(engine.clean_name("foto\u202egpj.exe"), "fotogpj.exe")

    def test_verdict(self):
        self.assertEqual(keamanan.verdict(2, FOUND.replace("\n", "\r\n")), (THREAT, "Virus:DOS/EICAR_Test_File"))
        self.assertEqual(keamanan.verdict(0, "Scan starting...\nScan finished.\nScanning x found no threats.\n"), (SAFE, ""))
        # Kode 2 tanpa daftar ancaman berarti pemindaian gagal, dan tidak boleh disebut aman.
        self.assertEqual(keamanan.verdict(2, "CmdTool: Failed with hr = 0x800106ba."), (UNKNOWN, ""))

    def test_flow(self):
        for result in ((SAFE, ""), (THREAT, "Virus:Uji"), (UNKNOWN, ""), (GONE, "")):
            with self.subTest(result):
                gate, told = threading.Event(), []
                self.fake(lambda path, stop: gate.wait(20) and result)
                m = self.manager()
                m.threat_callback = told.append
                d = m.add(self.url)
                until(lambda: d.status in (DONE, FAILED))
                self.assertEqual((d.status, d.scan), (DONE, SCANNING))
                gate.set()
                until(lambda: d.scan != SCANNING)
                self.assertEqual((d.scan, d.threat), result)
                time.sleep(.1)
                self.assertEqual(told, [d] if result[0] == THREAT else [])
                m.save()
                self.assertEqual(engine.Download.from_dict(m, d.to_dict()).scan, result[0])
                m.remove(d, delete_file=True).join()

    def test_switch_off(self):
        self.fake(lambda path, stop: self.fail("tidak boleh dipindai"))
        m = self.manager()
        m.apply_settings({"scan": False})
        d = m.add(self.url)
        until(lambda: d.status in (DONE, FAILED))
        self.assertEqual((d.status, d.scan), (DONE, ""))

    def test_error_does_not_stop_queue(self):
        results = iter([OSError("rusak"), (SAFE, "")])

        def scan(path, stop):
            r = next(results)
            if isinstance(r, Exception):
                raise r
            return r
        self.fake(scan)
        m = self.manager()
        d = m.add(self.url)
        until(lambda: d.scan == UNKNOWN)
        m.rescan(d)
        until(lambda: d.scan == SAFE)

    def test_interrupted_scan_continues(self):
        self.fake(lambda path, stop: stop.wait(20) and None)
        m = self.manager()
        d = m.add(self.url)
        until(lambda: d.scan == SCANNING)
        m.close()
        self.fake(lambda path, stop: (SAFE, ""))
        m = self.manager()
        until(lambda: m.items[0].scan == SAFE)

    def test_restart_while_scanning(self):
        """Hasil pindai file lama tidak boleh menempel ke unduhan ulang."""
        gate, calls = threading.Event(), []

        def scan(path, stop):
            calls.append(path)
            if len(calls) == 1:
                gate.wait(20)
                return THREAT, "lama"
            return SAFE, ""
        self.fake(scan)
        m = self.manager()
        d = m.add(self.url)
        until(lambda: calls)
        first = d.finished
        m.restart(d)
        until(lambda: d.status == DONE and d.finished != first)
        gate.set()
        until(lambda: d.scan == SAFE)
        self.assertEqual(d.threat, "")

    def test_kill_on_close(self):
        """Menutup aplikasi menghentikan pemindaian, tanpa menunggu file besar selesai."""
        stop = threading.Event()
        with mock.patch.object(keamanan, "scanner", lambda: sys.executable), \
                mock.patch.object(keamanan.subprocess, "Popen", functools.partial(self._sleeper, keamanan.subprocess.Popen)):
            threading.Timer(.3, stop.set).start()
            t = time.time()
            self.assertIsNone(keamanan.scan(__file__, stop))
            self.assertLess(time.time() - t, 5)

    @staticmethod
    def _sleeper(real, args, **kw):
        return real([sys.executable, "-c", "import time; time.sleep(30)"], **kw)

    def test_missing_file(self):
        self.assertEqual(keamanan.scan(self.path("tidak-ada.exe")), (GONE, ""))

    @unittest.skipUnless(os.name == "nt", "hanya Windows")
    def test_mark(self):
        m = self.manager()
        d = m.add(self.url)
        until(lambda: d.status in (DONE, FAILED))
        with open(d.path + ":Zone.Identifier") as f:
            text = f.read()
        self.assertIn("[ZoneTransfer]\nZoneId=3\n", text)
        self.assertIn("HostUrl=http://127.0.0.1", text)
        self.assertNotIn("rahasia", text)

    @unittest.skipUnless(os.name == "nt", "hanya Windows")
    def test_real_defender(self):
        clean, bad = self.path("bersih é.txt"), self.path("uji.com")
        with open(clean, "w") as f:
            f.write("halo")
        self.assertEqual(keamanan.scan(clean), (SAFE, ""))
        try:
            with open(bad, "wb") as f:
                f.write(EICAR)
        except OSError:
            return                                     # perlindungan real-time langsung memblokirnya
        state, name = keamanan.scan(bad)
        print("EICAR:", state, name)
        self.assertIn(state, (THREAT, GONE))


if __name__ == "__main__":
    unittest.main(verbosity=1)
