"""Uji pembaruan otomatis dan unduhan video memakai server lokal. Jalankan: python test_pembaruan.py"""
import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import engine
import pembaruan
import video

WEB = tempfile.mkdtemp()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=WEB))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"


class Update(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        for p in (mock.patch.dict(os.environ, ARTIA_DATA=self.data, ARTIA_FEED="uji"),
                  mock.patch.object(pembaruan, "FEED", BASE + "/latest")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.data, True)

    def release(self, version, body=b"pemasang", digest=None, asset=pembaruan.ASSET):
        with open(os.path.join(WEB, asset), "wb") as f:
            f.write(body)
        with open(os.path.join(WEB, "latest"), "w") as f:
            json.dump({"tag_name": "v" + version, "assets": [{
                "name": asset, "browser_download_url": f"{BASE}/{asset}",
                "digest": digest or "sha256:" + hashlib.sha256(body).hexdigest()}]}, f)

    def test_newer(self):
        self.release("99.1.0")
        d = pembaruan.fetch()
        self.assertEqual(d["version"], "99.1.0")
        with open(d["path"], "rb") as f:
            self.assertEqual(f.read(), b"pemasang")
        self.release("99.2.0", b"lebih baru")
        new = pembaruan.fetch()
        self.assertEqual(new["version"], "99.2.0")
        self.assertFalse(os.path.exists(d["path"]))

    def test_same_or_older(self):
        for v in (pembaruan.VERSION, "0.1.0"):
            self.release(v)
            self.assertIsNone(pembaruan.fetch())
        self.assertIsNone(pembaruan.ready())

    def test_corrupt_or_unsigned(self):
        for digest in ("sha256:" + "0" * 64, "md5:1"):
            self.release("99.1.0", digest=digest)
            self.assertRaises(engine.Fatal, pembaruan.fetch)
            self.assertIsNone(pembaruan.ready())

    def test_foreign_host(self):
        self.release("99.1.0")
        del os.environ["ARTIA_FEED"]
        self.assertRaises(engine.Fatal, pembaruan.fetch)

    def test_no_installer_yet(self):
        self.release("99.1.0", asset="lain.zip")
        self.assertIsNone(pembaruan.fetch())

    def test_offline(self):
        with mock.patch.object(pembaruan, "FEED", "http://127.0.0.1:9/x"):
            self.assertRaises(engine.Fatal, pembaruan.fetch)

    def test_continue_after_update(self):
        m = engine.Manager(self.data)
        a, b = m.add(BASE + "/a.zip"), m.add(BASE + "/b.zip")
        m._closing.set()
        m._ticker.join()
        a.status, b.status = engine.QUEUED, engine.PAUSED
        m.close(resume=True)
        with mock.patch.object(engine.Manager, "_tick"):
            m = engine.Manager(self.data)
            self.assertEqual([d.status for d in m.items], [engine.QUEUED, engine.PAUSED])
            m.close()


@unittest.skipUnless(video._tool("ffmpeg"), "perlu FFmpeg")
class VideoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        master = "#EXTM3U\n"
        for h, rate in ((360, 400000), (720, 1200000)):
            w = h * 16 // 9
            subprocess.run([video._tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}:d=4",
                            "-f", "lavfi", "-i", "sine=d=4", "-c:v", "mpeg2video", "-b:v", str(rate), "-c:a", "aac",
                            "-shortest", "-hls_time", "1", "-hls_list_size", "0", os.path.join(WEB, f"v{h}.m3u8")],
                           check=True)
            master += f"#EXT-X-STREAM-INF:BANDWIDTH={rate},RESOLUTION={w}x{h},CODECS=\"mp4v.20.9,mp4a.40.2\"\nv{h}.m3u8\n"
        with open(os.path.join(WEB, "film.m3u8"), "w") as f:
            f.write(master)

    def test_download(self):
        info = video.inspect(BASE + "/film.m3u8")
        self.assertEqual([r for r, _ in info["video"]], [720, 360])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            m = engine.Manager(os.path.join(tmp, "data"))
            m.apply_settings({"folder": os.path.join(tmp, "out")})
            ds = [m.add_video(BASE + "/film.m3u8", quality=360, label="Uji"),
                  m.add_video(BASE + "/film.m3u8", audio=True, quality=128, label="Uji")]
            end = time.time() + 90
            while any(d.status not in (engine.DONE, engine.FAILED) for d in ds) and time.time() < end:
                time.sleep(.1)
            self.assertEqual([d.error for d in ds], ["", ""])
            self.assertEqual([d.name for d in ds], ["Uji.mp4", "Uji.mp3"])
            for d in ds:
                self.assertGreater(os.path.getsize(d.path), 10000)
                self.assertFalse(os.path.exists(d.part))
            probe = subprocess.run([video._tool("ffprobe"), "-v", "error", "-show_entries", "stream=height",
                                    "-of", "csv=p=0", ds[0].path], capture_output=True, text=True).stdout
            self.assertIn("360", probe)
            m.save()
            self.assertIsInstance(m._item(ds[0].to_dict()), video.Video)
            m.remove(ds[1], delete_file=True).join()
            self.assertFalse(os.path.exists(ds[1].path))
            m.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
