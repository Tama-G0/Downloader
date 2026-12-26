"""Mesin unduhan Artia Downloader: multi-koneksi, jeda/lanjut, antrean, jadwal, batas kecepatan.

Hanya memakai pustaka bawaan Python. Tidak bergantung pada tampilan (GUI).
"""
import collections
import datetime
import http.client
import json
import mimetypes
import os
import queue
import re
import shutil
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import keamanan

CHUNK = 64 * 1024
MIN_SPLIT = 1024 * 1024      # sisa minimum sebuah bagian agar layak dibelah dua
MAX_RETRY = 6
TIMEOUT = 20
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")

QUEUED, ACTIVE, PAUSED, DONE, FAILED, SCHEDULED = (
    "antre", "mengunduh", "dijeda", "selesai", "gagal", "terjadwal")

CATEGORIES = {
    "Video": "mp4 mkv avi mov webm flv wmv m4v mpg mpeg 3gp ts",
    "Musik": "mp3 flac wav m4a aac ogg opus wma",
    "Dokumen": "pdf doc docx xls xlsx ppt pptx txt csv epub odt ods rtf",
    "Arsip": "zip rar 7z tar gz bz2 xz iso zst",
    "Program": "exe msi apk dmg deb rpm appimage pkg msix",
    "Gambar": "jpg jpeg png gif webp svg bmp tif tiff heic",
}
_EXT = {e: c for c, exts in CATEGORIES.items() for e in exts.split()}

DEFAULTS = {
    "folder": os.path.join(os.path.expanduser("~"), "Downloads"),
    "by_category": True,
    "connections": 8,
    "max_active": 3,
    "speed_limit_kb": 0,
    "clipboard": True,
    "theme": "system",
    "auto_browser": True,
    "auto_update": True,
    "scan": True,
    "extension_seen": False,
    "schedule_start": "23:00",
    "schedule_stop": "06:00",
}


class Fatal(Exception):
    """Kesalahan yang tidak akan sembuh dengan mencoba lagi."""


class Rejected(OSError):
    """Server menolak koneksi tambahan."""


def category_of(name):
    return _EXT.get(name.rsplit(".", 1)[-1].lower() if "." in name else "", "Lainnya")


def valid_url(url):
    try:
        p = urllib.parse.urlsplit(url)
        return p.scheme in ("http", "https") and bool(p.hostname)
    except ValueError:
        return False


def clean_url(url):
    """Enkode spasi dan huruf non-ASCII supaya bisa dikirim lewat HTTP."""
    p = urllib.parse.urlsplit(url.strip())
    host = p.netloc
    if not host.isascii():
        host = host.encode("idna").decode()
    safe = "%/:=&?~#+!$,;'@()*[]"
    return urllib.parse.urlunsplit((p.scheme, host, urllib.parse.quote(p.path, safe),
                                    urllib.parse.quote(p.query, safe), ""))


def clean_name(name):
    # Karakter pembalik arah teks bisa menyamarkan "gpj.exe" menjadi "exe.jpg".
    name = re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", name)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem = "_" + stem
    return (stem[:180 - len(ext[:20])] + ext[:20]) or "unduhan"


def name_from(headers, url):
    cd = headers.get("Content-Disposition") or ""
    try:                                     # http.client membaca header sebagai latin-1
        cd = cd.encode("latin-1").decode("utf-8")
    except UnicodeError:
        pass
    m = re.search(r"filename\*\s*=\s*([\w-]+)'[^']*'([^;]+)", cd, re.I)
    name = ""
    if m:
        try:
            name = urllib.parse.unquote(m[2].strip().strip('"'), encoding=m[1])
        except LookupError:
            pass
    if not name:
        m = re.search(r'filename\s*=\s*(?:"([^"]*)"|([^;]+))', cd, re.I)
        if m:
            name = urllib.parse.unquote((m[1] or m[2] or "").strip())
    if not name:
        name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").split("/")[-1])
    name = clean_name(name)
    if "." not in name:
        ctype = (headers.get("Content-Type") or "").split(";")[0].strip()
        if ctype != "application/octet-stream":
            name += mimetypes.guess_extension(ctype) or ""
    return name


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Ikuti pengalihan, tapi jangan bocorkan cookie ke situs lain."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_url(newurl):
            raise Fatal("Server mengalihkan ke alamat yang tidak didukung")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old_p, new_p = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
            if (old_p.scheme, old_p.netloc) != (new_p.scheme, new_p.netloc):
                for h in ("Cookie", "Authorization"):
                    new.remove_header(h)
        return new


def _tls():
    """Sertifikat sistem ditambah daftar Mozilla: Windows baru sering belum punya semuanya."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


_opener = urllib.request.build_opener(_Redirect, urllib.request.HTTPSHandler(context=_tls()))


class Limiter:
    """Batas kecepatan gabungan untuk semua unduhan."""

    def __init__(self):
        self.rate = 0
        self._next = 0.0
        self._lock = threading.Lock()

    def take(self, n, stop):
        if self.rate <= 0:
            return
        with self._lock:
            now = time.monotonic()
            self._next = max(self._next, now) + n / self.rate
            wait = self._next - now
        stop.wait(wait)


class Segment:
    __slots__ = ("start", "end", "pos", "busy")

    def __init__(self, start, end, pos=None):
        self.start, self.end = start, end          # end inklusif; None = ukuran tidak diketahui
        self.pos = start if pos is None else pos
        self.busy = False

    @property
    def left(self):
        return 1 if self.end is None else self.end + 1 - self.pos


class Run:
    """Satu sesi pengunduhan; dibuat baru tiap kali mulai atau lanjut."""

    def __init__(self):
        self.stop = threading.Event()
        self.alive = 0
        self.rejects = 0
        self.error = None
        self.file = None
        self.thread = None
        self.workers = []


class Download:
    FIELDS = ("id", "url", "folder", "name", "total", "resumable", "probed", "etag", "status",
              "error", "connections", "scheduled", "added", "finished", "referer",
              "scan", "threat")
    tag = ""                                           # tulisan di lencana kartu; kosong = jenis filenya
    own_limit = False                                  # True jika punya pembatas kecepatan sendiri

    def __init__(self, manager, url, folder=None, name="", connections=8, headers=None,
                 scheduled=False):
        self.m = manager
        self.id = uuid.uuid4().hex[:10]
        self.url = clean_url(url)
        self.folder = folder
        self.name = clean_name(name) if name else ""
        self.connections = connections
        # Cookie hanya disimpan di memori, tidak pernah ditulis ke disk.
        self.headers = {k: v for k, v in (headers or {}).items() if v}
        self.referer = self.headers.pop("Referer", "")
        self.scheduled = scheduled
        self.status = SCHEDULED if scheduled else QUEUED
        self.total = None
        self.resumable = self.probed = False
        self.etag = self.error = ""
        self.scan = self.threat = ""                   # hasil pindai, lihat keamanan.py
        self.added, self.finished = time.time(), None
        self.segments = []
        self.lock = threading.RLock()
        self.run = None
        self.speed = 0.0
        self.samples = collections.deque(maxlen=8)

    # ---------- simpan / muat ----------
    def to_dict(self):
        with self.lock:
            d = {k: getattr(self, k) for k in self.FIELDS}
            d["segments"] = [[s.start, s.end, s.pos] for s in self.segments]
        return d

    @classmethod
    def from_dict(cls, manager, d):
        o = cls(manager, d["url"])
        for k in cls.FIELDS:
            if k in d:
                setattr(o, k, d[k])
        o.segments = [Segment(*s) for s in d.get("segments", [])]
        if o.status in (ACTIVE, QUEUED):
            o.status = PAUSED
        return o

    # ---------- info ----------
    @property
    def path(self):
        return os.path.join(self.folder or "", self.name)

    @property
    def part(self):
        return self.path + ".artia"

    def cleanup(self):
        """Buang bagian yang belum selesai."""
        if self.name and self.folder:
            _unlink(self.part)

    def forget(self):
        """Buang data tambahan saat unduhan dihapus dari daftar."""

    def delete(self):
        """Hapus hasil unduhan dari disk."""
        _unlink(self.path)

    @property
    def got(self):
        with self.lock:
            return sum(s.pos - s.start for s in self.segments)

    @property
    def title(self):
        return self.name or urllib.parse.unquote(
            urllib.parse.urlsplit(self.url).path.split("/")[-1]) or self.url

    # ---------- kendali ----------
    def start(self):
        with self.lock:
            self.status, self.error = ACTIVE, ""
            self.samples.clear()
            # Salinan baru: sisa thread dari sesi lama tidak bisa mengubah bagian ini.
            self.segments = [Segment(s.start, s.end, s.pos) for s in self.segments]
            self.run = run = Run()
        run.thread = threading.Thread(target=self._main, args=(run,), daemon=True)
        run.thread.start()

    def halt(self, status):
        with self.lock:
            if self.run:
                self.run.stop.set()
            self.status, self.speed = status, 0.0

    def reset(self):
        with self.lock:
            self.segments, self.probed, self.total = [], False, None
            self.etag, self.finished = "", None
            self.scan = self.threat = ""

    # ---------- jaringan ----------
    def _open(self, extra):
        h = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
        if self.referer:
            h["Referer"] = self.referer
        h.update(self.headers)
        h.update(extra)
        return _opener.open(urllib.request.Request(self.url, headers=h), timeout=TIMEOUT)

    def _probe(self):
        try:
            r = self._open({"Range": "bytes=0-0"})
        except urllib.error.HTTPError as e:
            if e.code != 416:
                raise
            r = self._open({})
        with r:
            hd = r.headers
            m = re.match(r"bytes 0-0/(\d+)", hd.get("Content-Range") or "")
            if r.status == 206 and m:
                total, resumable = int(m[1]), True
            else:
                cl = hd.get("Content-Length") or ""
                total, resumable = (int(cl) if cl.isdigit() else None), False
            etag = hd.get("ETag") or ""
            if not etag or etag.startswith("W/"):
                etag = hd.get("Last-Modified") or ""
            name = name_from(hd, r.url)
        with self.lock:
            self.total, self.resumable, self.etag = total, resumable, etag
            self.m.reserve(self, name)
            self.probed = True

    def _prepare_file(self, run):
        try:
            os.makedirs(self.folder, exist_ok=True)
            fresh = not self.segments or not os.path.exists(self.part)
            with self.lock:
                if fresh or not self.resumable:
                    self.segments = []
                    if self.total != 0:
                        self.segments = [Segment(0, None if self.total is None else self.total - 1)]
                    if self.total and shutil.disk_usage(self.folder).free < self.total:
                        raise Fatal("Ruang disk tidak cukup")
            run.file = open(self.part, "w+b" if fresh else "r+b", buffering=0)
            if fresh and self.total:
                _make_sparse(run.file)
                run.file.truncate(self.total)
        except OSError as e:
            raise Fatal(f"Tidak bisa menulis file: {e.strerror or e}")

    def _claim(self, run):
        """Ambil bagian yang menganggur, atau belah dua bagian terbesar yang sedang jalan."""
        with self.lock:
            for s in self.segments:
                if not s.busy and s.left > 0:
                    s.busy = True
                    return s
            if self.resumable:
                big = max((s for s in self.segments if s.busy), key=lambda s: s.left, default=None)
                if big and big.left >= MIN_SPLIT:
                    mid = big.pos + big.left // 2
                    new = Segment(mid, big.end)
                    new.busy = True
                    big.end = mid - 1
                    self.segments.append(new)
                    return new
            run.alive -= 1
            return None

    def _fetch(self, run, seg):
        with self.lock:
            pos, end = seg.pos, seg.end
            if not self.resumable:
                seg.pos = pos = 0
        extra = {}
        if self.resumable:
            extra["Range"] = f"bytes={pos}-{end}"
            if self.etag:
                extra["If-Range"] = self.etag
        with self._open(extra) as r:
            if self.resumable:
                m = re.match(r"bytes (\d+)-\d+/(\d+|\*)", r.headers.get("Content-Range") or "")
                same = m and int(m[1]) == pos and m[2] in ("*", str(self.total))
                if r.status != 206 or not same:
                    raise Rejected("File di server sudah berubah. Pilih Unduh ulang.")
            while not run.stop.is_set():
                data = r.read1(CHUNK)
                if not data:
                    break
                with self.lock:
                    if run.stop.is_set():
                        return
                    if seg.end is not None:
                        data = data[:seg.left]
                    try:
                        run.file.seek(seg.pos)
                        view = memoryview(data)
                        while view:
                            view = view[run.file.write(view):]
                    except OSError as e:
                        raise Fatal(f"Gagal menulis ke disk: {e.strerror or e}")
                    seg.pos += len(data)
                    if seg.end is not None and seg.left <= 0:
                        return
                self.m.limiter.take(len(data), run.stop)
        if run.stop.is_set():
            return
        with self.lock:
            if seg.end is None:                       # ukuran baru diketahui setelah habis
                run.file.truncate(seg.pos)
                self.total, seg.end = seg.pos, seg.pos - 1
            elif seg.left > 0:
                raise ConnectionError("Koneksi terputus")

    def _worker(self, run):
        fails, seg = 0, None
        try:
            while not run.stop.is_set():
                seg = self._claim(run)
                if seg is None:
                    return
                before = seg.pos
                try:
                    self._fetch(run, seg)
                    fails = 0
                except (OSError, http.client.HTTPException) as e:
                    if run.stop.is_set():
                        return
                    code = getattr(e, "code", None)
                    with self.lock:
                        progressed = seg.pos > before and self.resumable
                        fails = 1 if progressed else fails + 1
                        if code or isinstance(e, Rejected):
                            run.rejects += 1
                        if run.alive > 1:              # koneksi lain masih jalan: serahkan padanya
                            run.alive -= 1
                            return
                    if isinstance(e, Rejected) or code in (400, 401, 403, 404, 410) \
                            or fails > MAX_RETRY:
                        raise Fatal(explain(e))
                    run.stop.wait(min(2 ** fails, 20))
                finally:
                    seg.busy = False
        except Exception as e:
            with self.lock:
                run.error = run.error or (str(e) if isinstance(e, Fatal) else explain(e))
                run.stop.set()

    def _spawn(self, run):
        with self.lock:
            run.alive += 1
        t = threading.Thread(target=self._worker, args=(run,), daemon=True)
        run.workers.append(t)
        t.start()

    def _main(self, run):
        try:
            for attempt in range(MAX_RETRY):
                if self.probed:
                    break
                try:
                    self._probe()
                except (OSError, http.client.HTTPException) as e:
                    code = getattr(e, "code", 0)
                    if 400 <= code < 500 and code not in (408, 429) or attempt == MAX_RETRY - 1:
                        raise Fatal(explain(e))
                    run.stop.wait(min(2 ** attempt, 20))
                if run.stop.is_set():
                    return
            self._prepare_file(run)
            want = self.connections if self.resumable else 1
            if self.segments:
                for _ in range(want):
                    self._spawn(run)
            last, checked = self.got, time.monotonic()
            while run.alive > 0 and not run.stop.is_set():
                run.stop.wait(0.1)
                if time.monotonic() - checked >= 5:    # pulihkan koneksi yang sempat putus
                    now_got = self.got
                    if now_got > last and run.alive < want and run.rejects < 3:
                        self._spawn(run)
                    last, checked = now_got, time.monotonic()
            for t in run.workers:
                t.join()
            run.file.close()
            if run.error:
                raise Fatal(run.error)
            with self.lock:
                if run.stop.is_set() or run is not self.run:
                    return
                if any(s.left > 0 for s in self.segments):
                    raise Fatal("Unduhan tidak lengkap. Coba lanjutkan lagi.")
                keamanan.mark(self.part, self.url)
                if os.path.exists(self.path):
                    old = self.part
                    self.name = self.m.free_name(self.folder, self.name, self)
                    os.replace(old, self.path)
                else:
                    os.replace(self.part, self.path)
                self.total = self.got
                self.scan = self.m.scan_state()
                self.status, self.finished, self.speed = DONE, time.time(), 0.0
                self.headers = {}
            self.m.on_done(self)
        except Exception as e:
            with self.lock:
                if run is self.run and self.status == ACTIVE:
                    self.status, self.speed = FAILED, 0.0
                    self.error = str(e) if isinstance(e, Fatal) else explain(e)
        finally:
            run.stop.set()
            if run.file:
                run.file.close()
            self.m.dirty = True


def explain(e):
    if getattr(e, "winerror", None) in (225, 226):         # ERROR_VIRUS_INFECTED, ERROR_VIRUS_DELETED
        return "Diblokir antivirus karena file ini terdeteksi berbahaya."
    code = getattr(e, "code", None)
    if code in (401, 403):
        return f"Akses ditolak ({code}). Link mungkin kedaluwarsa atau perlu login; ambil ulang dari browser."
    if code in (404, 410):
        return f"File tidak ditemukan di server ({code})."
    if code:
        return f"Server menjawab dengan kesalahan {code}."
    if isinstance(e, Rejected):
        return str(e)
    if isinstance(e, TimeoutError) or "timed out" in str(e):
        return "Server tidak merespons."
    reason = getattr(e, "reason", None) or e
    if "CERTIFICATE" in str(reason).upper():
        return "Sertifikat keamanan situs tidak valid."
    return f"Koneksi gagal: {reason}"


def _make_sparse(f):
    """Di Windows, cegah NTFS mengisi nol ke file besar saat menulis di tengah."""
    if os.name != "nt":
        return
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32")
        k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID,
                                      wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
        n = wintypes.DWORD()
        k.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()), 0x900C4, None, 0, None, 0,
                          ctypes.byref(n), None)
    except Exception:
        pass                                            # hanya optimasi


def data_dir():
    if os.environ.get("ARTIA_DATA"):
        return os.environ["ARTIA_DATA"]
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "Artia Downloader")


def saved(key):
    """Baca satu pengaturan tanpa membuka seluruh aplikasi."""
    try:
        with open(os.path.join(data_dir(), "data.json"), encoding="utf-8") as f:
            return json.load(f)["settings"][key]
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULTS[key]


def in_window(start, stop, now=None):
    now = now or datetime.datetime.now().strftime("%H:%M")
    return start <= now < stop if start <= stop else (now >= start or now < stop)


class Manager:
    def __init__(self, folder=None):
        self.dir = folder or data_dir()
        os.makedirs(self.dir, exist_ok=True)
        self.file = os.path.join(self.dir, "data.json")
        self.settings = dict(DEFAULTS)
        self.items = []
        self.lock = threading.RLock()
        self.save_lock = threading.Lock()
        self.limiter = Limiter()
        self.torrent_rate = 0
        self.dirty = False
        self.done_callback = self.threat_callback = None
        self.scans = queue.Queue()
        self._closing = threading.Event()
        self._import_old()
        self._load()
        self._continue()
        self.apply_settings({})
        self._ticker = threading.Thread(target=self._tick_loop, daemon=True)
        self._ticker.start()
        for d in self.items:                            # pindaian yang terpotong saat aplikasi ditutup
            if d.status == DONE and d.scan == keamanan.SCANNING:
                self.scans.put(d)
        self._scanner = threading.Thread(target=self._scan_loop, daemon=True)
        self._scanner.start()

    # ---------- penyimpanan ----------
    def _import_old(self):
        """Ambil daftar unduhan dari versi lama, saat aplikasi ini masih bernama Lajur."""
        old = os.path.join(os.path.dirname(os.path.abspath(self.dir)), "Lajur", "data.json")
        if os.path.exists(self.file) or not os.path.exists(old):
            return
        try:
            with open(old, encoding="utf-8") as f:
                d = json.load(f)
            d["settings"]["extension_seen"] = False             # ekstensinya perlu dipasang ulang
            for x in d["items"]:
                part = os.path.join(x.get("folder") or "", x.get("name") or "")
                if x.get("status") != DONE and x.get("name") and os.path.exists(part + ".lajur"):
                    os.replace(part + ".lajur", part + ".artia")
            with open(self.file, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _load(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                d = json.load(f)
            self.settings.update({k: v for k, v in d["settings"].items() if k in DEFAULTS})
            self.items = [self._item(x) for x in d["items"]]
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            os.replace(self.file, self.file + ".rusak")
            return
        extra = os.path.join(self.dir, "torrent")            # sisa pilihan torrent yang batal ditambahkan
        if os.path.isdir(extra):
            for name in set(os.listdir(extra)) - {x.id for x in self.items}:
                shutil.rmtree(os.path.join(extra, name), ignore_errors=True)

    def _continue(self):
        """Lanjutkan unduhan yang terpotong oleh pembaruan aplikasi."""
        path = os.path.join(self.dir, "lanjut.json")
        try:
            with open(path, encoding="utf-8") as f:
                ids = json.load(f)
            os.unlink(path)
        except (OSError, ValueError):
            return
        for d in self.items:
            if d.id in ids:
                self.resume(d)

    def _item(self, d):
        if d.get("video"):
            from video import Video
            return Video.from_dict(self, d)
        if d.get("torrent"):
            from torrent import Torrent
            return Torrent.from_dict(self, d)
        return Download.from_dict(self, d)

    def save(self):
        with self.save_lock:
            self.dirty = False
            with self.lock:
                d = {"settings": self.settings, "items": [x.to_dict() for x in self.items]}
            tmp = self.file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.file)

    def apply_settings(self, new):
        self.settings.update(new)
        self.limiter.rate = self.settings["speed_limit_kb"] * 1024
        self.dirty = True

    # ---------- nama file ----------
    def free_name(self, folder, name, me):
        with self.lock:
            used = {os.path.normcase(x.path) for x in self.items
                    if x is not me and x.name and x.folder and x.status != DONE}
        stem, ext = os.path.splitext(name)
        cand, n = name, 1
        while True:
            p = os.path.join(folder, cand)
            if os.path.normcase(p) not in used and not os.path.exists(p) \
                    and not os.path.exists(p + ".artia"):
                return cand
            cand, n = f"{stem} ({n}){ext}", n + 1

    def folder_for(self, name):
        folder = self.settings["folder"]
        return os.path.join(folder, category_of(name)) if self.settings["by_category"] else folder

    def reserve(self, d, name):
        with self.lock:
            name = d.name or name
            if not d.folder:
                d.folder = self.folder_for(name)
            d.name = self.free_name(d.folder, name, d)

    # ---------- perintah ----------
    def add(self, url, **kw):
        if not valid_url(url.strip()):
            raise ValueError("Alamat harus diawali http:// atau https://")
        kw.setdefault("connections", self.settings["connections"])
        return self._append(Download(self, url, **kw))

    def add_video(self, url, **kw):
        """Video atau lagu dari YouTube dan media sosial; pilihannya ada di video.Video."""
        if not valid_url(url.strip()):
            raise ValueError("Alamat harus diawali http:// atau https://")
        from video import Video
        kw.setdefault("connections", self.settings["connections"])
        return self._append(Video(self, url, **kw))

    def add_torrent(self, got, files=None, **kw):
        """got berasal dari torrent.inspect; files berisi nomor file yang dipilih, None = semua."""
        from torrent import Torrent
        return self._append(Torrent(self, got["magnet"], got, files, **kw))

    def _append(self, d):
        with self.lock:
            self.items.append(d)
        self.dirty = True
        return d

    def resume(self, d):
        if d.status in (PAUSED, FAILED, SCHEDULED):
            d.scheduled = False
            d.status, d.error = QUEUED, ""
            self.dirty = True

    def pause(self, d):
        if d.status in (ACTIVE, QUEUED, SCHEDULED):
            d.halt(PAUSED)
            self.dirty = True

    def schedule(self, d):
        if d.status != DONE:
            d.halt(SCHEDULED)
            d.scheduled = True
            self.dirty = True

    def restart(self, d):
        old = d.run
        d.halt(PAUSED)

        def work():
            _finish(old)
            d.cleanup()
            d.reset()
            d.status, d.error = QUEUED, ""
            self.dirty = True
        threading.Thread(target=work, daemon=True).start()

    def remove(self, d, delete_file=False):
        done = d.status == DONE
        d.halt(PAUSED)
        with self.lock:
            if d in self.items:
                self.items.remove(d)
        self.dirty = True

        def work():
            _finish(d.run)
            if not done:
                d.cleanup()
            elif delete_file and d.name and d.folder:
                d.delete()
            d.forget()
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t

    def set_url(self, d, url):
        """Ganti link kedaluwarsa tanpa kehilangan bagian yang sudah terunduh."""
        if not valid_url(url.strip()):
            raise ValueError("Alamat harus diawali http:// atau https://")
        self.pause(d)
        with d.lock:
            d.url, d.etag = clean_url(url), ""
        d.status = PAUSED
        self.resume(d)

    # ---------- detak ----------
    def on_done(self, d):
        self.dirty = True
        if d.scan == keamanan.SCANNING:
            self.scans.put(d)
        if self.done_callback:
            self.done_callback(d)

    # ---------- pindai ----------
    def scan_state(self):
        """Status pindai untuk file yang baru selesai."""
        return keamanan.SCANNING if self.settings["scan"] and keamanan.scanner() else ""

    def rescan(self, d):
        if d.status == DONE and d.scan != keamanan.SCANNING:
            d.scan, d.threat = keamanan.SCANNING, ""
            self.dirty = True
            self.scans.put(d)

    def _scan_loop(self):
        """Pindai satu per satu supaya komputer tidak terbebani."""
        while True:
            d = self.scans.get()
            if d is None or self._closing.is_set():
                return
            with d.lock:
                job = (d.path, d.finished)
                if d not in self.items or d.status != DONE or d.scan != keamanan.SCANNING:
                    continue
            try:
                got = keamanan.scan(d.path, self._closing)
            except Exception:                           # satu file bermasalah tidak boleh menghentikan yang lain
                got = keamanan.UNKNOWN, ""
            if got is None:
                return                                  # aplikasi ditutup; dipindai lagi saat dibuka
            with d.lock:
                if d not in self.items or d.status != DONE or (d.path, d.finished) != job:
                    continue                            # sementara itu dihapus atau diunduh ulang
                d.scan, d.threat = got
            self.dirty = True
            if got[0] == keamanan.THREAT and self.threat_callback:
                self.threat_callback(d)

    def _tick_loop(self):
        saved = time.monotonic()
        while not self._closing.wait(0.25):
            try:
                self._tick()
                if (self.dirty or any(x.status == ACTIVE for x in self.items)) \
                        and time.monotonic() - saved > 2:
                    self.save()
                    saved = time.monotonic()
            except OSError:
                pass                                    # mis. disk penuh; coba lagi nanti

    def _tick(self):
        s = self.settings
        window = in_window(s["schedule_start"], s["schedule_stop"])
        with self.lock:
            items = list(self.items)
        for d in items:
            if d.status == SCHEDULED and window:
                d.status = QUEUED
            elif d.scheduled and not window and d.status in (ACTIVE, QUEUED):
                d.halt(SCHEDULED)
        active = [d for d in items if d.status == ACTIVE]
        now = time.monotonic()
        for d in active:
            if d.own_limit:
                continue                                # kecepatannya dilaporkan proses torrent
            d.samples.append((now, d.got))
            t0, b0 = d.samples[0]
            d.speed = max(0.0, (d.samples[-1][1] - b0) / (now - t0)) if now > t0 else 0.0
        free = s["max_active"] - len(active)
        for d in items:
            if free <= 0:
                break
            if d.status == QUEUED:
                d.start()
                active.append(d)
                free -= 1
        # Torrent berjalan di proses lain, jadi batas kecepatan dibagi menurut jumlah unduhan.
        rate, own = s["speed_limit_kb"] * 1024, sum(d.own_limit for d in active)
        self.torrent_rate = rate * own // len(active) if own else 0
        self.limiter.rate = rate - self.torrent_rate or rate

    def close(self, resume=False):
        """resume=True: unduhan yang sedang berjalan dilanjutkan sendiri saat aplikasi dibuka lagi."""
        self._closing.set()
        self.scans.put(None)
        self._ticker.join(3)
        self._scanner.join(3)
        if resume:
            ids = [d.id for d in self.items if d.status in (ACTIVE, QUEUED)]
            with open(os.path.join(self.dir, "lanjut.json"), "w", encoding="utf-8") as f:
                json.dump(ids, f)
        for d in list(self.items):
            if d.status in (ACTIVE, QUEUED):
                d.halt(SCHEDULED if d.scheduled else PAUSED)
        if any(d.own_limit for d in self.items):
            import torrent
            torrent.CLIENT.shutdown()
        self.save()


def _finish(run):
    if run and run.thread:
        run.thread.join(TIMEOUT * 2)


def _unlink(p):
    try:
        os.unlink(p)
    except OSError:
        pass
