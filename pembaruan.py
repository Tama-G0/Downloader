"""Pembaruan aplikasi: ambil pemasang terbaru dari GitHub Releases, periksa, lalu pasang tanpa bertanya."""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request

import engine
from engine import Fatal
from versi import VERSION

FEED = os.environ.get("ARTIA_FEED") or "https://api.github.com/repos/Tama-G0/Downloader/releases/latest"
ASSET = "Artia-Downloader-Setup.exe"
FIRST, EVERY = 15, 6 * 3600            # detik: pemeriksaan pertama, lalu setiap enam jam
_busy = threading.Lock()


def number(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def installed():
    """Hanya versi yang dipasang lewat pemasang Windows yang bisa memperbarui diri."""
    return os.name == "nt" and bool(getattr(sys, "frozen", False)) and os.path.exists(
        os.path.join(os.path.dirname(sys.executable), "Hapus Artia Downloader.exe"))


def _dir():
    return os.path.join(engine.data_dir(), "pembaruan")


def _get(url):
    return engine._opener.open(urllib.request.Request(url, headers={
        "User-Agent": "Artia-Downloader", "Accept": "application/vnd.github+json, */*"}), timeout=30)


def _digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _note(d):
    path = os.path.join(_dir(), "siap.json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(path + ".tmp", path)


def ready():
    """Pembaruan yang sudah terunduh dan lebih baru dari versi ini, atau None."""
    try:
        with open(os.path.join(_dir(), "siap.json"), encoding="utf-8") as f:
            d = json.load(f)
        d["path"] = os.path.join(_dir(), f"Setup-{'.'.join(map(str, number(d['version'])))}.exe")
        return d if number(d["version"]) > number(VERSION) and os.path.exists(d["path"]) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clean():
    """Buang pemasang yang sudah tidak diperlukan."""
    keep = ready()
    try:
        for n in os.listdir(_dir()):
            p = os.path.join(_dir(), n)
            if n.startswith("Setup-") and not (keep and p == keep["path"]):
                engine._unlink(p)
    except OSError:
        pass


def fetch(limiter=None, stop=None):
    """Periksa rilis terbaru dan unduh bila perlu. Hasilnya sama dengan ready()."""
    stop = stop or threading.Event()
    with _busy:
        try:
            with _get(FEED) as r:
                rel = json.load(r)
            new = ".".join(map(str, number(rel["tag_name"])))
            if number(new) <= number(VERSION):
                return None
            have = ready()
            if have and number(have["version"]) >= number(new):
                return have
            a = next(x for x in rel["assets"] if x["name"] == ASSET)
            sha = re.fullmatch(r"sha256:([0-9a-f]{64})", a.get("digest") or "")
            home = urllib.parse.urlsplit(a["browser_download_url"])
            if not sha or not os.environ.get("ARTIA_FEED") and (home.scheme, home.hostname) != ("https", "github.com"):
                raise Fatal("Pembaruan di server tidak bisa diverifikasi.")
            os.makedirs(_dir(), exist_ok=True)
            path = os.path.join(_dir(), f"Setup-{new}.exe")
            with _get(a["browser_download_url"]) as r, open(path + ".part", "wb") as f:
                while data := r.read(engine.CHUNK):
                    if stop.is_set():
                        return None
                    f.write(data)
                    if limiter:
                        limiter.take(len(data), stop)
            if _digest(path + ".part") != sha[1]:
                raise Fatal("Berkas pembaruan rusak. Coba lagi.")
            os.replace(path + ".part", path)
            _note({"version": new, "sha256": sha[1], "tries": 0})
            clean()
            return ready()
        except Fatal:
            raise
        except StopIteration:
            return None                                # rilisnya baru dibuat, pemasangnya belum terunggah
        except (OSError, ValueError, KeyError, TypeError, engine.http.client.HTTPException) as e:
            raise Fatal("Gagal memeriksa pembaruan. Periksa koneksi internet.") from e


def install(relaunch):
    """Jalankan pemasang. True berarti aplikasi harus segera menutup diri."""
    d = ready()
    if not d or not installed():
        return False
    try:
        if _digest(d["path"]) != d["sha256"]:
            engine._unlink(d["path"])
            return False
        _note({"version": d["version"], "sha256": d["sha256"], "tries": d.get("tries", 0) + 1})
        # Dengan /RELAUNCH pemasang menampilkan kemajuan lalu membuka aplikasi lagi; tanpa itu sepenuhnya diam.
        subprocess.Popen([d["path"], "/UPDATE", "/RELAUNCH" if relaunch else "/S"], close_fds=True,
                         cwd=_dir(), env=_clean_env())
        return True
    except OSError:
        return False


def _clean_env():
    """Jangan wariskan variabel internal PyInstaller ke aplikasi yang dibuka pemasang."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI", "TCL_LIBRARY", "TK_LIBRARY"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def watch(settings, limiter, stop, on_ready):
    """Pantau rilis baru di latar belakang selama aplikasi terbuka."""
    def work():
        wait, told = FIRST, None
        while not stop.wait(wait):
            wait = EVERY
            if not settings["auto_update"]:
                continue
            try:
                d = fetch(limiter, stop)
            except Fatal:
                wait = 1800
                continue
            if d and d["version"] != told:
                told = d["version"]
                on_ready(d)
    if installed():
        threading.Thread(target=work, daemon=True).start()
