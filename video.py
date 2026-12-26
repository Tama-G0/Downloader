"""Unduhan video dan musik dari YouTube serta media sosial, memakai yt-dlp dan FFmpeg."""
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile

import engine
import keamanan
from engine import ACTIVE, DONE, FAILED, PAUSED, Download, Fatal, Run, Segment

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(HERE, "tools")
SITES = ("youtube.com youtu.be tiktok.com instagram.com facebook.com fb.watch twitter.com x.com reddit.com "
         "redd.it vimeo.com dailymotion.com dai.ly pinterest.com pin.it twitch.tv soundcloud.com bilibili.com "
         "bilibili.tv threads.net threads.com tumblr.com snapchat.com likee.video vidio.com").split()
# Alamat yang hampir pasti satu video; dipakai untuk menawarkan unduhan dari papan klip.
_VIDEO = re.compile(r"(youtube\.com/(watch\?|shorts/)|youtu\.be/\w|tiktok\.com/(.+/video/|t/)|v[mt]\.tiktok\.com/\w|"
                    r"instagram\.com/(.+/)?(reel|reels|tv)/|facebook\.com/(reel/|watch|share/[vr]/|.+/videos/)|"
                    r"fb\.watch/|vimeo\.com/\d|dailymotion\.com/video/)", re.I)


def is_site(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(host == s or host.endswith("." + s) for s in SITES)


def is_video_link(url):
    return is_site(url) and bool(_VIDEO.search(url))


# ---------- modul yt-dlp ----------
_lock = threading.Lock()


def _modules():
    return os.path.join(engine.data_dir(), "modul")


def _version(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def _bundled():
    try:
        with open(os.path.join(TOOLS, "versi.txt")) as f:
            return f.read().strip()
    except OSError:
        return ""


def _updated():
    try:
        with open(os.path.join(_modules(), "aktif.txt")) as f:
            v = f.read().strip()
        return v if os.path.isdir(os.path.join(_modules(), v, "yt_dlp")) else ""
    except OSError:
        return ""


def version():
    return max(_bundled(), _updated(), key=_version)


def load():
    with _lock:
        if "yt_dlp" not in sys.modules:
            v = _updated()
            if _version(v) > _version(_bundled()):
                sys.path.insert(0, os.path.join(_modules(), v))
            lib = os.path.join(TOOLS, "lib")
            if os.path.isdir(lib):
                sys.path.append(lib)
        try:
            import yt_dlp
        except ImportError as e:
            raise Fatal("Modul video belum ada. Buka Pengaturan, lalu klik Perbarui modul video.") from e
        return yt_dlp


def update():
    """Ambil yt-dlp terbaru dari PyPI. Situs video sering berubah, jadi modul ini perlu diperbarui."""
    def get(url):
        with engine._opener.open(urllib.request.Request(url, headers={"User-Agent": "Artia"}), timeout=60) as r:
            return r.read()

    def wheel(path):
        info = json.loads(get(f"https://pypi.org/pypi/{path}/json"))
        f = next(u for u in info["urls"] if u["filename"].endswith("-py3-none-any.whl"))
        if urllib.parse.urlsplit(f["url"]).hostname != "files.pythonhosted.org":
            raise Fatal("Sumber pembaruan tidak dikenal.")
        return info["info"], f

    try:
        info, main = wheel("yt-dlp")
        new = info["version"]
        if _version(new) <= _version(version()):
            return f"Modul video sudah yang terbaru ({version()})."
        need = re.search(r">=\s*(\d+)\.(\d+)", info.get("requires_python") or "")
        if need and sys.version_info[:2] < (int(need[1]), int(need[2])):
            raise Fatal("Modul video terbaru membutuhkan Artia Downloader versi baru.")
        files = [main]
        ejs = next((m[1] for r in info["requires_dist"] or [] if (m := re.match(r"yt-dlp-ejs==([\w.]+)", r))), None)
        if ejs:
            files.append(wheel(f"yt-dlp-ejs/{ejs}")[1])
        target = os.path.join(_modules(), new)
        shutil.rmtree(target, ignore_errors=True)
        os.makedirs(target)
        for f in files:
            data = get(f["url"])
            if hashlib.sha256(data).hexdigest() != f["digests"]["sha256"]:
                raise Fatal("Berkas pembaruan rusak. Coba lagi.")
            path = os.path.join(target, "paket.whl")
            with open(path, "wb") as out:
                out.write(data)
            with zipfile.ZipFile(path) as z:
                z.extractall(target)
            os.unlink(path)
        with open(os.path.join(_modules(), "aktif.txt"), "w") as out:
            out.write(new)
    except (OSError, ValueError, KeyError, StopIteration, zipfile.BadZipFile) as e:
        raise Fatal("Gagal mengambil pembaruan. Periksa koneksi internet.") from e
    return f"Modul video diperbarui ke {new}." + (
        " Tutup dan buka lagi aplikasinya." if "yt_dlp" in sys.modules else "")


def _tool(name):
    path = os.path.join(TOOLS, name + (".exe" if os.name == "nt" else ""))
    return path if os.path.exists(path) else shutil.which(name)


class _Log:
    def debug(self, msg):
        pass

    info = warning = error = debug


def _options(headers, **extra):
    opts = {
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Log(), "color": "never",
        "noplaylist": True, "extract_flat": "in_playlist", "playlist_items": "1", "socket_timeout": 20,
        "retries": 10, "fragment_retries": 10, "windowsfilenames": True, "cachedir": False,
        "ffmpeg_location": _tool("ffmpeg"), "http_headers": {},
    }
    deno = _tool("deno")
    if deno:
        opts["js_runtimes"] = {"deno": {"path": deno}}
    if headers.get("Cookie"):
        opts["http_headers"]["Cookie"] = headers["Cookie"]
    opts.update(extra)
    return opts


def _single(info):
    if info and info.get("entries") is not None:
        info = next(iter(info["entries"]), None)
    if not info or not (info.get("formats") or info.get("requested_downloads")):
        raise Fatal("Tidak ada satu video di link ini. Kalau ini playlist atau profil, buka salah satu videonya.")
    if info.get("is_live") or info.get("live_status") == "is_upcoming":
        raise Fatal("Siaran langsung belum bisa diunduh. Coba lagi setelah siarannya selesai.")
    return info


def _res(f):
    """Resolusi seperti di YouTube: sisi terpendek, jadi video tegak pun tetap 1080p."""
    w, h = f.get("width"), f.get("height")
    return min(w, h) if w and h else h


def inspect(url, headers=None):
    """Baca judul dan pilihan kualitas tanpa mengunduh."""
    yt = load()
    try:
        with yt.YoutubeDL(_options(headers or {}, ignore_no_formats_error=False)) as y:
            info = _single(y.extract_info(url, download=False))
    except yt.utils.YoutubeDLError as e:
        raise Fatal(explain(e)) from e
    dur = info.get("duration") or 0

    def size(f):
        return f.get("filesize") or f.get("filesize_approx") or (f.get("tbr") or 0) * dur * 125

    formats = [f for f in info.get("formats") or [] if not f.get("has_drm")]
    sound = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    extra = max((size(f) for f in sound), default=0)
    options = {}
    for f in formats:
        if f.get("vcodec") == "none" or not _res(f):
            continue
        est = size(f)
        est = est + extra if est and f.get("acodec") == "none" else est
        h264 = str(f.get("vcodec")).startswith(("avc", "h264"))
        old = options.get(_res(f))
        if not old or (h264, est) > old:
            options[_res(f)] = (h264, est)
    return {
        "title": info.get("title") or "video", "duration": dur,
        "by": info.get("channel") or info.get("uploader") or "",
        "video": [(r, int(options[r][1])) for r in sorted(options, reverse=True)],
        "has_video": any(f.get("vcodec") != "none" for f in formats),
        "has_audio": any(f.get("acodec") != "none" for f in formats),
    }


def explain(e):
    msg = re.sub(r"^(ERROR:\s*)?(\[[^\]]+\]\s*)?([\w-]+:\s)?", "", str(e)).strip()
    low = str(e).lower()
    for keys, text in (
            (("not a bot", "confirm you"), "YouTube meminta verifikasi. Tunggu beberapa saat, lalu coba lagi."),
            (("confirm your age", "age-restricted", "inappropriate"), "Video ini dibatasi umur, jadi tidak bisa diambil."),
            (("drm",), "Video ini dilindungi DRM, jadi tidak bisa diunduh."),
            (("private", "login", "log in", "sign in", "cookies", "registered users"),
             "Video ini perlu login. Buka di Chrome, lalu pilih Unduh video di halaman ini dari ekstensi."),
            (("not available in your country", "geo"), "Video ini tidak tersedia di negara Anda."),
            (("unsupported url",), "Situs atau halaman ini tidak didukung."),
            (("unavailable", "removed", "404", "does not exist"), "Video tidak ditemukan atau sudah dihapus."),
            (("ffmpeg",), "FFmpeg gagal memproses file ini."),
            (("timed out", "getaddrinfo", "connection", "unable to connect", "name resolution"),
             "Koneksi ke situs gagal. Periksa internet, lalu coba lagi."),
            (("no space",), "Ruang disk tidak cukup."),
            (("requested format", "unable to extract", "http error 403", "nsig", "javascript"),
             "Situs ini baru berubah. Buka Pengaturan, klik Perbarui modul video, lalu coba lagi.")):
        if any(k in low for k in keys):
            return text
    return "Gagal mengambil video: " + (msg.splitlines() or ["tidak diketahui"])[0][:160]


class Video(Download):
    """Satu video atau lagu. Antrean, jeda, dan jadwal mengikuti Download biasa."""
    FIELDS = Download.FIELDS + ("audio", "quality", "label")

    def __init__(self, manager, url, audio=False, quality=0, label="", **kw):
        super().__init__(manager, url, **kw)
        self.audio, self.quality, self.label = audio, quality, label
        self.resumable, self.stage = True, ""

    def to_dict(self):
        return dict(super().to_dict(), video=True)

    @property
    def title(self):
        return self.name or (self.label or self.url) + (".mp3" if self.audio else ".mp4")

    @property
    def part(self):
        """Folder sementara di sebelah hasil akhirnya."""
        return os.path.join(self.folder or "", f".artia-{self.id}")

    def cleanup(self):
        if self.folder:
            shutil.rmtree(self.part, ignore_errors=True)

    def start(self):
        with self.lock:
            old = self.run
            self.status, self.error, self.stage = ACTIVE, "", ""
            self.samples.clear()
            self.run = run = Run()
        run.thread = threading.Thread(target=self._main, args=(run, old), daemon=True)
        run.thread.start()

    def _format(self):
        if self.audio:
            return {"format": "ba/b", "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(self.quality or 192)},
                {"key": "FFmpegMetadata"}]}
        # H.264 dan AAC didahulukan supaya bisa diputar di semua perangkat.
        sort = ([f"res:{self.quality}"] if self.quality else ["res"]) + ["vcodec:h264", "acodec:m4a"]
        return {"format": "bv*+ba/b", "format_sort": sort, "merge_output_format": "mp4", "postprocessors": [
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}, {"key": "FFmpegMetadata"}]}

    def _main(self, run, old):
        try:
            engine._finish(old)
            if run.stop.is_set():
                return
            yt = load()
            if not _tool("ffmpeg"):
                raise Fatal("FFmpeg tidak ditemukan. Pasang ulang Artia Downloader.")
            seen, sizes, counted = {}, {}, {}

            def cancelled():
                if run.stop.is_set() or run is not self.run:
                    raise yt.utils.DownloadCancelled("dijeda")

            def chosen(info, *, incomplete=False):
                cancelled()
                if incomplete or not info.get("format_id"):
                    return None
                if info.get("is_live"):
                    run.error = "Siaran langsung belum bisa diunduh. Coba lagi setelah siarannya selesai."
                    raise yt.utils.DownloadCancelled(run.error)
                dur = info.get("duration") or 0
                for f in info.get("requested_formats") or [info]:
                    sizes[f["format_id"]] = f.get("filesize") or f.get("filesize_approx") \
                        or (f.get("tbr") or 0) * dur * 125
                with self.lock:
                    if not self.probed:
                        self.label = self.label or info.get("title") or "video"
                        self.m.reserve(self, engine.clean_name(
                            self.label.replace(".", "․") + (".mp3" if self.audio else ".mp4")))
                        self.probed = True
                return None

            def progress(d):
                cancelled()
                fid = (d.get("info_dict") or {}).get("format_id") or "0"
                got = d.get("downloaded_bytes") or 0
                size = d.get("total_bytes") or d.get("total_bytes_estimate")
                if d["status"] == "finished":
                    got = size = got or size or 0
                with self.lock:
                    seen[fid] = max(got, seen.get(fid, 0))
                    if size:
                        sizes[fid] = size
                    total = int(max(sum(sizes.values()), sum(seen.values())))
                    self.total = total or None
                    self.segments = [Segment(0, max(total, 1) - 1, int(sum(seen.values())))]
                    self.segments[0].busy = True
                delta = got - counted.get(fid, got)
                counted[fid] = got
                if delta > 0:
                    self.m.limiter.take(delta, run.stop)

            def stage(d):
                cancelled()
                if d["status"] == "started":
                    self.stage = {"Merger": "Menggabungkan video dan suara…",
                                  "ExtractAudio": "Mengubah ke MP3…"}.get(d["postprocessor"], "Merapikan file…")

            # Folder sementara harus sudah pasti sebelum nama file diketahui.
            if not self.folder:
                self.folder = self.m.folder_for("a.mp3" if self.audio else "a.mp4")
            os.makedirs(self.part, exist_ok=True)
            opts = _options(self.headers, match_filter=chosen, progress_hooks=[progress],
                            postprocessor_hooks=[stage], paths={"home": self.part}, continuedl=True,
                            outtmpl={"default": "video.%(ext)s"}, overwrites=False,
                            concurrent_fragment_downloads=min(8, self.connections), **self._format())
            with yt.YoutubeDL(opts) as y:
                info = _single(y.extract_info(self.url, download=True))
            cancelled()
            made = info.get("requested_downloads") or []
            if not made or not os.path.exists(made[0].get("filepath") or ""):
                raise Fatal("Unduhan tidak lengkap. Coba lanjutkan lagi.")
            result = made[0]["filepath"]
            keamanan.mark(result, self.url)
            with self.lock:
                self.name = os.path.splitext(self.name)[0] + os.path.splitext(result)[1]
                if os.path.exists(self.path):
                    self.name = self.m.free_name(self.folder, self.name, self)
                os.replace(result, self.path)
                self.total = os.path.getsize(self.path)
                self.segments = [Segment(0, self.total - 1, self.total)]
                self.scan = self.m.scan_state()
                self.status, self.finished, self.speed = DONE, time.time(), 0.0
                self.headers = {}
            self.cleanup()
            self.m.on_done(self)
        except Exception as e:
            with self.lock:
                if run is self.run and self.status == ACTIVE:
                    self.status, self.speed = FAILED, 0.0
                    self.error = run.error or (str(e) if isinstance(e, Fatal) else explain(e))
        finally:
            run.stop.set()
            self.stage = ""
            self.m.dirty = True
