"""Uji pemasang di Windows asli: python windows/uji.py Setup-lama.exe versi-lama Setup-baru.exe versi-baru

Memasang versi lama, membiarkannya memperbarui diri dari server lokal, lalu memeriksa hasilnya.
Hanya untuk mesin uji: pemasangan Artia Downloader yang ada akan ditimpa dan dihapus.
"""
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
import urllib.request
import winreg

old, old_v, new, new_v = sys.argv[1:5]
APP = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Artia Downloader")
EXE = os.path.join(APP, "Artia Downloader.exe")
TMP = tempfile.mkdtemp()
DATA, WEB = os.path.join(TMP, "data"), os.path.join(TMP, "web")
os.makedirs(DATA)
os.makedirs(WEB)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=WEB))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine
import test_torrent
import torrent

os.environ.update(ARTIA_DATA=DATA, ARTIA_FEED=BASE + "/latest")


def ping():
    try:
        with urllib.request.urlopen("http://127.0.0.1:17654/ping", timeout=2) as r:
            return json.load(r)["version"]
    except OSError:
        return None


def registry():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Artia Downloader") as k:
            return winreg.QueryValueEx(k, "DisplayVersion")[0]
    except OSError:
        return None


def setup_running():
    out = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace").stdout
    return "Setup-" in out or "Artia-Downloader-Set" in out


def until(what, test, seconds=90):
    end = time.time() + seconds
    while not test():
        if time.time() > end:
            shot("gagal")
            for n in ("data.json", os.path.join("pembaruan", "siap.json")):
                p = os.path.join(DATA, n)
                print(n, open(p, encoding="utf-8").read()[:3000] if os.path.exists(p) else "tidak ada")
            sys.exit(f"GAGAL: {what} (ping {ping()}, registry {registry()})")
        time.sleep(.5)
    print("OK:", what, flush=True)


def shot(name):
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(f"layar-{name}.png")
    except Exception as e:
        print("tanpa cuplikan layar:", e)


def close():
    subprocess.run(["taskkill", "/IM", "Artia Downloader.exe"], capture_output=True)
    until("aplikasi tertutup", lambda: ping() is None)


def data():
    try:
        with open(os.path.join(DATA, "data.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"items": []}


# 1. Video HLS dan unduhan yang "terpotong pembaruan" harus berlanjut sendiri di aplikasi yang sudah dikemas.
ff = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "tools", "ffmpeg.exe")
subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=4", "-f", "lavfi", "-i", "sine=d=4",
                "-c:v", "mpeg2video", "-c:a", "aac", "-shortest", "-hls_time", "1", "-hls_list_size", "0",
                os.path.join(WEB, "v.m3u8")], check=True)
with open(os.path.join(WEB, "film.m3u8"), "w") as f:
    f.write('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=400000,RESOLUTION=640x360,CODECS="mp4v.20.9,mp4a.40.2"\nv.m3u8\n')
# Satu torrent yang belum selesai, untuk menguji modul torrent dari dalam aplikasi yang sudah dikemas.
print(torrent.install())
share = os.path.join(TMP, "bagi")
os.makedirs(share)
with open(os.path.join(share, "film.mkv"), "wb") as f:
    f.write(os.urandom(5_000_000))
shutil.copytree(torrent._folder(), os.path.join(TMP, "lib"))
seed = test_torrent.share(share, os.path.join(TMP, "torrent"), os.path.join(TMP, "lib"))
m = engine.Manager(DATA)
item = torrent.Torrent(m, "", torrent.inspect(os.path.join(TMP, "torrent", "film.mkv.torrent"))).to_dict()
m.close()
torrent.CLIENT.shutdown()
item["status"] = "dijeda"
with open(os.path.join(DATA, "data.json"), "w") as f:
    json.dump({"settings": {"folder": os.path.join(TMP, "unduhan"), "clipboard": False}, "items": [
        {"url": BASE + "/film.m3u8", "video": True, "id": "v1", "quality": 360, "label": "Uji", "status": "dijeda"},
        {"url": BASE + "/film.m3u8", "video": True, "id": "m1", "audio": True, "quality": 128, "label": "Uji",
         "status": "dijeda"}, item]}, f)
with open(os.path.join(DATA, "lanjut.json"), "w") as f:
    json.dump(["v1", "m1", item["id"]], f)

subprocess.run([old, "/S"], check=True)
assert registry() == old_v, registry()
subprocess.Popen([EXE])
until(f"versi {old_v} berjalan", lambda: ping() == old_v)
until("MP4, MP3, dan torrent selesai di aplikasi terpasang",
      lambda: [x["status"] for x in data()["items"]] == ["selesai"] * 3)
until("hasilnya dipindai Defender dan dinyatakan aman",
      lambda: [x.get("scan") for x in data()["items"]] == ["aman"] * 3)
assert os.path.exists(os.path.join(APP, "_internal", "msvcp140.dll")), "pustaka untuk modul torrent tidak ikut"
seed.stdin.close()
for x in data()["items"]:
    with open(os.path.join(x["folder"], x["name"]) + ":Zone.Identifier") as f:
        assert "ZoneId=3" in f.read(), x["name"]
shot("berjalan")

# 2. Rilis baru muncul: diunduh sendiri, lalu dipasang diam-diam saat aplikasi ditutup.
shutil.copy(new, os.path.join(WEB, "Artia-Downloader-Setup.exe"))
with open(new, "rb") as f:
    sha = hashlib.file_digest(f, "sha256").hexdigest()
with open(os.path.join(WEB, "latest"), "w") as f:
    json.dump({"tag_name": "v" + new_v, "assets": [{
        "name": "Artia-Downloader-Setup.exe", "digest": "sha256:" + sha,
        "browser_download_url": BASE + "/Artia-Downloader-Setup.exe"}]}, f)
close()
subprocess.Popen([EXE])                                    # pemeriksaan pertama 15 detik setelah dibuka
until("pembaruan terunduh", lambda: os.path.exists(os.path.join(DATA, "pembaruan", "siap.json")))
time.sleep(1)
shot("siap")
close()
until("terpasang diam-diam setelah ditutup", lambda: registry() == new_v and not setup_running())
assert ping() is None, "aplikasi tidak boleh terbuka sendiri"
subprocess.Popen([EXE])
until(f"versi {new_v} berjalan", lambda: ping() == new_v)
assert len(data()["items"]) == 3, "daftar unduhan hilang"
until("pemasang lama dibersihkan", lambda: not [n for n in os.listdir(os.path.join(DATA, "pembaruan")) if n[:5] == "Setup"])

# 3. Memasang manual selagi aplikasi terbuka.
subprocess.run([old, "/S"], check=True)
assert registry() == old_v and ping() is None

# 4. Pembaruan yang belum sempat dipasang: dipasang saat dibuka, lalu aplikasi terbuka lagi sendiri.
os.makedirs(os.path.join(DATA, "pembaruan"), exist_ok=True)
shutil.copy(new, os.path.join(DATA, "pembaruan", f"Setup-{new_v}.exe"))
with open(os.path.join(DATA, "pembaruan", "siap.json"), "w") as f:
    json.dump({"version": new_v, "sha256": sha, "tries": 0}, f)
subprocess.Popen([EXE])
time.sleep(3)
shot("memasang")
until("diperbarui saat dibuka, lalu terbuka lagi", lambda: ping() == new_v and registry() == new_v)
until("pemasang selesai", lambda: not setup_running())
left = [n for n in os.listdir(APP) if n.startswith("_") and n != "_internal"]
assert not left, left

# 5. Hapus.
close()
module = os.path.expandvars(r"%APPDATA%\Artia Downloader\modul-torrent")
os.makedirs(module, exist_ok=True)
subprocess.run(f'"{APP}\\Hapus Artia Downloader.exe" /S _?={APP}', check=True)      # NSIS menolak _?= yang dikutip
assert registry() is None and not os.path.exists(EXE)
assert not os.path.exists(module), "modul torrent tertinggal"
print("Semua uji pemasang lolos")
