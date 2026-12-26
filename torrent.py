"""Modul torrent yang bisa dipasang dan dihapus. Mesinnya, libtorrent, tidak ikut di pemasang utama."""
import hashlib
import json
import os
import platform
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

import engine
import keamanan
from engine import ACTIVE, DONE, FAILED, QUEUED, Download, Fatal, Run, Segment

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
# Versinya dikunci supaya yang terpasang selalu sama dengan yang sudah diuji. Kalau VERSION dinaikkan,
# ganti juga checksum di bawah; modul lama akan ditawarkan untuk diperbarui.
VERSION = "2.1.3"
SHA256 = {"cp313-win_amd64": "1c281deb5049370c7d5f0e0c09ebaa736644db8be003878bb2f1314ef3b33e37"}
WAIT = 180                             # detik menunggu daftar isi dari link magnet
IDLE = 20                              # detik sebelum proses torrent yang menganggur dimatikan

_busy = threading.Lock()
_removing = threading.Event()


# ---------- pasang dan hapus ----------
def _root():
    return os.path.join(engine.data_dir(), "modul-torrent")


def _python():
    return "cp%d%d" % sys.version_info[:2]


def _folder():
    return os.path.join(_root(), f"{VERSION}-{_python()}")


def installed():
    return os.path.exists(os.path.join(_folder(), "lengkap.txt"))


def outdated():
    """Ada modul dari versi aplikasi sebelumnya yang perlu diganti."""
    try:
        return not installed() and any(re.match(r"\d", n) for n in os.listdir(_root()))
    except OSError:
        return False


def _platform():
    if os.name == "nt":
        return "win_amd64" if struct.calcsize("P") == 8 else "win32"
    return ("macosx" if sys.platform == "darwin" else "manylinux"), platform.machine()


def _pick(urls):
    want, py = _platform(), _python()
    for u in urls:
        tail = u["filename"].partition(f"-{py}-{py}-")[2]
        if tail and (tail == want + ".whl" if isinstance(want, str) else all(w in tail for w in want)):
            return u
    raise Fatal("Modul torrent belum tersedia untuk komputer ini.")


def install():
    """Unduh modul dari PyPI, cocokkan checksumnya, lalu pastikan benar-benar bisa jalan."""
    def get(url):
        with engine._opener.open(urllib.request.Request(url, headers={"User-Agent": "Artia"}), timeout=60) as r:
            return r.read()

    with _busy:
        if installed():
            return "Modul torrent sudah terpasang."
        CLIENT.shutdown()
        try:
            f = _pick(json.loads(get(f"https://pypi.org/pypi/libtorrent/{VERSION}/json"))["urls"])
            if not f["url"].startswith("https://files.pythonhosted.org/"):
                raise Fatal("Sumber modul tidak dikenal.")
            data = get(f["url"])
        except (OSError, ValueError, KeyError, engine.http.client.HTTPException) as e:
            raise Fatal("Gagal mengunduh modul torrent. Periksa koneksi internet.") from e
        want = SHA256.get(f"{_python()}-{_platform()}") or f["digests"]["sha256"]
        if hashlib.sha256(data).hexdigest() != want:
            raise Fatal("Berkas modul rusak. Coba lagi.")
        try:
            _wipe()
            os.makedirs(_folder())
            path = os.path.join(_folder(), "paket.whl")
            with open(path, "wb") as out:
                out.write(data)
            with zipfile.ZipFile(path) as z:
                z.extractall(_folder())
            os.unlink(path)
            CLIENT.check()
            with open(os.path.join(_folder(), "lengkap.txt"), "w") as out:
                out.write(VERSION)
        except (OSError, zipfile.BadZipFile) as e:
            CLIENT.shutdown()
            _wipe()
            raise Fatal(f"Modul torrent gagal dipasang: {getattr(e, 'strerror', None) or e}") from e
        except Fatal:
            CLIENT.shutdown()
            _wipe()
            raise
    return "Modul torrent terpasang."


def _wipe():
    """Hapus semua berkas modul. True jika tidak ada yang tersisa."""
    for _ in range(20):                                    # antivirus bisa menahan berkasnya sesaat
        shutil.rmtree(_root(), ignore_errors=True)
        if not os.path.exists(_root()):
            return True
        time.sleep(.25)
    return False


def remove(manager):
    """Hapus modul. Unduhan yang belum selesai dijeda dan bisa dilanjutkan kalau modulnya dipasang lagi."""
    with _busy:
        _removing.set()
        try:
            for d in list(manager.items):
                if isinstance(d, Torrent):
                    if d.status in (ACTIVE, QUEUED):
                        manager.pause(d)
                    if d.run and d.run.thread:
                        d.run.thread.join(20)
            CLIENT.shutdown()
            if not _wipe():
                raise Fatal("Sebagian berkas modul masih dipakai. Tutup dan buka lagi Artia, lalu coba lagi.")
        finally:
            _removing.clear()
    return "Modul torrent sudah dihapus."


# ---------- penghubung ke torrent_proses.py ----------
class Client:
    """Menyalakan proses torrent saat dibutuhkan dan mematikannya saat tidak ada pekerjaan."""

    def __init__(self):
        self.lock = threading.RLock()
        self.queues, self.p, self.ready, self.rate, self.timer = {}, None, None, 0, None

    def _start(self):
        if self.p and self.p.poll() is None:
            return
        cmd = [sys.executable, "--modul-torrent"] if getattr(sys, "frozen", False) else \
            [sys.executable, os.path.join(HERE, "torrent_proses.py")]
        self.ready, self.rate = queue.Queue(), 0
        self.p = subprocess.Popen(cmd + [_folder()], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._listen, args=(self.p, self.ready), daemon=True).start()

    def _listen(self, p, ready):
        why = "Modul torrent berhenti tiba-tiba. Coba lagi."
        for line in p.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "id" not in msg:
                ready.put(msg)
                if msg["event"] == "rusak":
                    why = "Modul torrent tidak bisa dijalankan. Hapus modulnya, lalu pasang lagi."
                continue
            with self.lock:
                q = self.queues.get(msg["id"])
            if q:
                q.put(msg)
        ready.put({"event": "rusak", "text": "berhenti"})
        with self.lock:
            if self.p is p:
                self.p = None
                for q in self.queues.values():
                    q.put({"event": "galat", "text": why})

    def check(self):
        """Pastikan modul yang baru dipasang bisa jalan di komputer ini."""
        with self.lock:
            self._start()
            ready = self.ready
        try:
            msg = ready.get(timeout=60)                    # antivirus bisa memeriksanya dulu
        except queue.Empty:
            msg = {"event": "rusak", "text": "tidak merespons"}
        if msg["event"] != "siap":
            raise Fatal(f"Modul torrent tidak bisa dijalankan, mungkin diblokir antivirus ({msg['text'][:80]}).")
        self._rest()

    def open(self, key):
        with self.lock:
            if _removing.is_set() or not installed():
                raise Fatal("Modul torrent belum terpasang. Klik Torrent di kiri untuk memasangnya.")
            if self.timer:
                self.timer.cancel()
                self.timer = None
            self._start()
            q = self.queues[key] = queue.Queue()
            return q

    def send(self, **msg):
        with self.lock:
            try:
                self.p.stdin.write(json.dumps(msg).encode() + b"\n")
                self.p.stdin.flush()
            except (OSError, ValueError, AttributeError):
                pass                                       # prosesnya mati; _listen yang mengabari

    def limit(self, rate):
        with self.lock:
            if rate != self.rate:
                self.rate = rate
                self.send(cmd="batas", rate=rate)

    def close(self, key):
        with self.lock:
            self.queues.pop(key, None)
        self._rest()

    def _rest(self):
        with self.lock:
            if self.p and not self.queues:
                if self.timer:
                    self.timer.cancel()
                self.timer = threading.Timer(IDLE, self._idle)
                self.timer.daemon = True
                self.timer.start()

    def _idle(self):
        with self.lock:
            if not self.queues:
                self.shutdown()

    def shutdown(self):
        """Tutup prosesnya. Data lanjutan disimpan dulu olehnya."""
        with self.lock:
            p, self.p = self.p, None
            for q in self.queues.values():
                q.put({"event": "galat", "text": "Modul torrent ditutup."})
        if not p:
            return
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


CLIENT = Client()


# ---------- isi torrent ----------
def is_magnet(url):
    return bool(re.match(r"magnet:\?\S*xt=urn:bt(ih|mh):", url.strip(), re.I))


def _state(manager_dir, key):
    return os.path.join(manager_dir, "torrent", key)


def inspect(source, stop=None, folder=None):
    """Baca daftar isi dari link magnet atau file .torrent. None jika dihentikan lewat stop."""
    stop = stop or threading.Event()
    base = os.path.join(folder or engine.data_dir(), "torrent")
    os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="baca-", dir=base)
    key, keep = os.path.basename(tmp), False
    try:
        q = CLIENT.open(key)
        CLIENT.send(cmd="baca", id=key, source=source.strip(), out=os.path.join(tmp, "isi.dat"))
        end = time.monotonic() + WAIT
        while not stop.is_set():
            try:
                msg = q.get(timeout=.2)
            except queue.Empty:
                if time.monotonic() > end:
                    raise Fatal("Belum ada pengguna yang membagikan torrent ini. Coba lagi nanti.")
                continue
            if msg["event"] == "galat":
                raise Fatal(msg["text"])
            if msg["event"] == "isi":
                if not msg["files"]:
                    raise Fatal("Torrent ini tidak berisi file.")
                keep = True
                return {"dir": tmp, "name": msg["name"], "files": msg["files"], "magnet": msg["magnet"]}
        return None
    except OSError as e:
        raise Fatal(f"Torrent tidak bisa dibaca: {e.strerror or e}") from e
    finally:
        CLIENT.send(cmd="henti", id=key)
        CLIENT.close(key)
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)


def discard(got):
    shutil.rmtree(got["dir"], ignore_errors=True)


# ---------- unduhan ----------
def _long(p):
    """Isi torrent sering punya alamat lebih dari 260 huruf, yang ditolak Windows tanpa awalan ini."""
    p = os.path.abspath(p)
    return "\\\\?\\" + p if os.name == "nt" and not p.startswith("\\\\") else p


class Torrent(Download):
    """Satu torrent. Antrean, jeda, dan jadwal mengikuti Download biasa."""
    FIELDS = Download.FIELDS + ("label", "root", "files", "size")
    tag, own_limit = "BT", True

    def __init__(self, manager, url, got=None, files=None, **kw):
        super().__init__(manager, url, **kw)
        self.resumable, self.stage, self.peers = True, "", 0
        self.label, self.root, self.files, self.size = "", "", [], 0
        if got:
            chosen = [f for f in got["files"] if files is None or f[0] in set(files)]
            self.root = got["files"][0][1].split("/")[0]
            if self.root in ("", ".", ".."):
                raise ValueError("nama file di torrent tidak valid")
            self.label = engine.clean_name(got["name"])
            self.files, self.size = [f[0] for f in chosen], sum(f[2] for f in chosen)
            self.total = self.size
            os.replace(got["dir"], self.state)

    def to_dict(self):
        return dict(super().to_dict(), torrent=True)

    @property
    def title(self):
        return self.name or self.label or "Torrent"

    @property
    def state(self):
        return _state(self.m.dir, self.id)

    @property
    def part(self):
        """Folder sementara di sebelah hasil akhirnya."""
        return os.path.join(self.folder or "", f".artia-{self.id}")

    def cleanup(self):
        if self.folder:
            shutil.rmtree(_long(self.part), ignore_errors=True)
        engine._unlink(os.path.join(self.state, "lanjut.dat"))

    def forget(self):
        shutil.rmtree(self.state, ignore_errors=True)

    def delete(self):
        if os.path.isdir(self.path):
            shutil.rmtree(_long(self.path), ignore_errors=True)
        else:
            super().delete()

    def reset(self):
        super().reset()
        self.total = self.size

    def start(self):
        with self.lock:
            old = self.run
            self.status, self.error, self.stage = ACTIVE, "", "Menghubungi pengguna lain…"
            self.peers = 0
            self.samples.clear()
            self.run = run = Run()
        run.thread = threading.Thread(target=self._main, args=(run, old), daemon=True)
        run.thread.start()

    def _progress(self, msg):
        with self.lock:
            total = msg["total"] or self.size
            self.total, self.peers = total, msg["peers"]
            self.speed = float(msg["rate"])
            self.segments = [Segment(0, max(total, 1) - 1, msg["done"])]
            self.segments[0].busy = True
        self.stage = "Memeriksa file yang sudah ada…" if msg["checking"] else \
            "" if msg["peers"] else "Mencari pengguna yang membagikan torrent ini…"

    def _main(self, run, old):
        opened = False
        try:
            engine._finish(old)
            if run.stop.is_set():
                return
            q, opened = CLIENT.open(self.id), True
            with self.lock:
                if not self.folder:
                    base = self.m.settings["folder"]
                    self.folder = os.path.join(base, "Torrent") if self.m.settings["by_category"] else base
                if not self.probed:
                    self.m.reserve(self, self.label)
                    self.probed = True
            os.makedirs(self.part, exist_ok=True)
            if shutil.disk_usage(self.folder).free < self.size - self.got:
                raise Fatal("Ruang disk tidak cukup")
            isi, lanjut = (os.path.join(self.state, n) for n in ("isi.dat", "lanjut.dat"))
            CLIENT.send(cmd="unduh", id=self.id, resume=lanjut if os.path.exists(lanjut) else isi, out=lanjut,
                        save=os.path.abspath(self.part), files=self.files)
            while not run.stop.is_set():
                CLIENT.limit(self.m.torrent_rate)
                try:
                    msg = q.get(timeout=.2)
                except queue.Empty:
                    continue
                if msg["event"] == "maju":
                    self._progress(msg)
                elif msg["event"] == "galat":
                    raise Fatal(msg["text"])
                elif msg["event"] == "selesai":
                    break
            if run.stop.is_set():
                self._halted(q)
                return
            self.stage = "Merapikan file…"
            self._store(run)
        except Exception as e:
            with self.lock:
                if run is self.run and self.status == ACTIVE:
                    self.status, self.speed = FAILED, 0.0
                    self.error = str(e) if isinstance(e, Fatal) else \
                        f"Gagal menulis ke disk: {getattr(e, 'strerror', None) or e}"
        finally:
            run.stop.set()
            if opened:
                CLIENT.close(self.id)
            self.stage = ""
            self.m.dirty = True

    def _halted(self, q):
        """Tunggu sampai torrentnya benar-benar dilepas dan data lanjutannya tersimpan."""
        CLIENT.send(cmd="henti", id=self.id)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            try:
                if q.get(timeout=.5)["event"] in ("berhenti", "galat", "selesai"):
                    return
            except queue.Empty:
                pass

    def _store(self, run):
        made = os.path.join(self.part, self.root)
        if not os.path.exists(_long(made)):
            raise Fatal("Hasil unduhan tidak ditemukan, mungkin diamankan antivirus.")
        for folder, _, names in os.walk(_long(self.part)):
            for n in names:
                keamanan.mark(os.path.join(folder, n), self.url)
        for wait in (.2, .5, 1, 2, 4, 0):                  # berkas bisa masih dipegang sesaat oleh antivirus
            try:
                with self.lock:
                    if run.stop.is_set() or run is not self.run:
                        return
                    if os.path.exists(self.path):
                        self.name = self.m.free_name(self.folder, self.name, self)
                    os.replace(_long(made), _long(self.path))
                    self.total = self.size
                    self.segments = [Segment(0, max(self.size, 1) - 1, self.size)]
                    self.scan = self.m.scan_state()
                    self.status, self.finished, self.speed = DONE, time.time(), 0.0
                break
            except PermissionError:
                if not wait:
                    raise
                time.sleep(wait)
        self.cleanup()
        self.m.on_done(self)
