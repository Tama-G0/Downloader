# Dipakai oleh: python -m PyInstaller windows/artia.spec   (dari folder utama)
import ast
import os
import pkgutil
import sys

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.dirname(SPECPATH)
sys.path[:0] = [ROOT, os.path.join(ROOT, "vendor")]
from versi import VERSION

TOOLS = os.path.join(ROOT, "windows", "build", "tools")

# yt-dlp dibawa sebagai file biasa supaya bisa diganti versi baru tanpa memasang ulang aplikasi.
# Akibatnya PyInstaller tidak melihat impornya, jadi pustaka bawaan Python disertakan di sini.
SKIP = {"antigravity", "this", "idlelib", "turtledemo", "test", "lib2to3", "ensurepip", "venv", "turtle", "pydoc_data"}
std = {m for m in sys.stdlib_module_names if m not in SKIP}
for folder, _, files in os.walk(os.path.join(TOOLS, "lib")):
    for name in files:
        if name.endswith(".py"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                for n in ast.walk(ast.parse(f.read())):
                    mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                        [n.module] + [f"{n.module}.{a.name}" for a in n.names] \
                        if isinstance(n, ast.ImportFrom) and n.module and not n.level else []
                    std.update(m for m in mods if m.split(".")[0] in std)


def exists(m):
    try:
        return pkgutil.resolve_name(m) is not None and m in sys.modules
    except Exception:
        return False


datas, binaries, hidden = collect_all("customtkinter")
hidden += ["certifi"] + sorted(m for m in std if exists(m))
datas += [(os.path.join(ROOT, a), b) for a, b in (
    ("extension/icon128.png", "extension"), ("fonts", "fonts"), ("vendor/certifi/cacert.pem", "certifi"),
    ("LICENSE.txt", "."), ("PIHAK-KETIGA.txt", "."))]
# Dibutuhkan modul torrent, dan tidak ada di setiap Windows.
binaries += [(os.path.join(os.environ["SystemRoot"], "System32", "msvcp140.dll"), ".")]

numbers = tuple(int(x) for x in VERSION.split(".")) + (0,)
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("042104B0", [
        StringStruct("CompanyName", "Artia Corp"), StringStruct("FileDescription", "Artia Downloader"),
        StringStruct("FileVersion", VERSION), StringStruct("ProductVersion", VERSION),
        StringStruct("ProductName", "Artia Downloader"),
        StringStruct("LegalCopyright", "© 2026 Artia Corp. Semua hak dilindungi.")])]),
        VarFileInfo([VarStruct("Translation", [0x0421, 1200])])])

a = Analysis([os.path.join(ROOT, "artia.pyw")], pathex=[ROOT, os.path.join(ROOT, "vendor")], datas=datas,
             binaries=binaries, hiddenimports=hidden, excludes=["yt_dlp", "yt_dlp_ejs"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Artia Downloader", console=False, upx=False,
          icon=os.path.join(ROOT, "artia.ico"), version=info)
COLLECT(exe, a.binaries, a.datas, Tree(TOOLS, prefix="tools"), name="Artia Downloader", upx=False)
