"""Membuat Artia-Downloader-Setup.exe. Jalankan di Windows dari folder utama: python windows/buat.py

Perlu PyInstaller, MinGW-w64 (gcc), dan NSIS (makensis). FFmpeg, Deno, dan yt-dlp diunduh otomatis.
"""
import fnmatch
import hashlib
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from versi import VERSION

BUILD = os.path.join(ROOT, "windows", "build")
TOOLS = os.path.join(BUILD, "tools")


def get(url):
    h = {"User-Agent": "Artia-Downloader"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    for wait in (5, 15, 45, 0):                            # server kadang menolak sesaat
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120) as r:
                return r.read()
        except (OSError, http.client.HTTPException) as e:
            if not wait or getattr(e, "code", 500) in (401, 404):
                raise
            print("coba lagi:", url, e)
            time.sleep(wait)


def checked(url, sha256):
    data = get(url)
    if hashlib.sha256(data).hexdigest() != sha256:
        sys.exit(f"Checksum tidak cocok: {url}")
    print("ok", url)
    return zipfile.ZipFile(io.BytesIO(data))


def github(repo, release, pattern):
    assets = json.loads(get(f"https://api.github.com/repos/{repo}/releases/{release}"))["assets"]
    found = sorted((a for a in assets if fnmatch.fnmatch(a["name"], pattern)),
                   key=lambda a: [int(x) if x.isdigit() else 0 for x in a["name"].replace("-", ".").split(".")])
    return checked(found[-1]["browser_download_url"], found[-1]["digest"].removeprefix("sha256:"))


def pypi(path):
    info = json.loads(get(f"https://pypi.org/pypi/{path}/json"))
    f = next(u for u in info["urls"] if u["filename"].endswith("-py3-none-any.whl"))
    checked(f["url"], f["digests"]["sha256"]).extractall(os.path.join(TOOLS, "lib"))
    return info["info"]


def save(name, data):
    path = os.path.join(TOOLS, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def tools():
    if os.path.exists(os.path.join(TOOLS, "versi.txt")):
        return
    shutil.rmtree(TOOLS, ignore_errors=True)
    # Varian "lgpl": lisensinya cocok untuk aplikasi yang tidak dirilis di bawah GPL.
    z = github("BtbN/FFmpeg-Builds", "latest", "ffmpeg-n*-latest-win64-lgpl-shared-*.zip")
    for n in z.namelist():
        base = n.rsplit("/", 1)[-1]
        if "/bin/" in n and (base.endswith(".dll") or base in ("ffmpeg.exe", "ffprobe.exe")):
            save(base, z.read(n))
        elif base == "LICENSE.txt":
            save("lisensi/FFmpeg.txt", z.read(n))
    save("deno.exe", github("denoland/deno", "latest", "deno-x86_64-pc-windows-msvc.zip").read("deno.exe"))
    save("lisensi/Deno.txt", get("https://raw.githubusercontent.com/denoland/deno/main/LICENSE.md"))
    with open(os.path.join(sys.base_prefix, "LICENSE.txt"), "rb") as f:
        save("lisensi/Python.txt", f.read())
    info = pypi("yt-dlp")
    ejs = next(r.split(";")[0].split("==")[1].strip() for r in info["requires_dist"] if r.startswith("yt-dlp-ejs=="))
    pypi(f"yt-dlp-ejs/{ejs}")
    save("versi.txt", info["version"].encode())


def run(*cmd):
    subprocess.run(cmd, check=True, cwd=ROOT)


def main():
    os.makedirs(BUILD, exist_ok=True)
    tools()
    run("gcc", "-O2", "-s", "windows/artia-host.c", "-o", "windows/build/artia-host.exe")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", "windows/build",
        "--workpath", "windows/build/kerja", "windows/artia.spec")
    nsis = shutil.which("makensis") or r"C:\Program Files (x86)\NSIS\makensis.exe"
    run(nsis, "/V2", "/INPUTCHARSET", "UTF8", f"/DVERSION={VERSION}", "windows/setup.nsi")
    print("Selesai: windows/Artia-Downloader-Setup.exe", VERSION)


if __name__ == "__main__":
    main()
