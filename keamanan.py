"""Perlindungan dari file berbahaya: penanda "berasal dari internet", pindai dengan Microsoft Defender,
dan daftar jenis file yang bisa menjalankan program."""
import glob
import os
import re
import subprocess
import threading
import urllib.parse

SCANNING, SAFE, THREAT, UNKNOWN, GONE = "memindai", "aman", "berbahaya", "gagal", "hilang"
LIMIT = 30 * 60                        # detik; file sangat besar bisa butuh beberapa menit

# Jenis file yang langsung menjalankan sesuatu saat dibuka di Windows.
RUNS = set("exe msi msp mst msix msixbundle appx appxbundle appinstaller com scr pif bat cmd ps1 psm1 vb vbs vbe js "
           "jse ws wsf wsh hta lnk url reg jar cpl msc inf gadget application appref-ms chm scf settingcontent-ms "
           "xll dll sys".split())


def can_run(name):
    return "." in name and name.rsplit(".", 1)[-1].strip().lower() in RUNS


def mark(path, url):
    """Tandai file sebagai berasal dari internet, seperti yang dilakukan browser.

    Tanpa penanda ini SmartScreen dan Protected View di Office tidak aktif. Hanya nama situs yang dicatat,
    karena alamat lengkap bisa memuat token login. Penanda ikut terbawa saat file diganti namanya.
    """
    if os.name != "nt":
        return False
    p = urllib.parse.urlsplit(url)
    host = p.netloc.rsplit("@", 1)[-1]
    try:
        with open(path + ":Zone.Identifier", "w", encoding="utf-8", newline="\r\n") as f:
            f.write(f"[ZoneTransfer]\nZoneId=3\nHostUrl={p.scheme}://{host}/\n")
        return True
    except OSError:
        return False                   # flashdisk FAT32 dan exFAT tidak bisa menyimpan penanda


def scanner():
    """Lokasi MpCmdRun.exe terbaru, atau None jika tidak ada (misalnya bukan Windows)."""
    if os.name != "nt":
        return None
    data = os.environ.get("ProgramData") or r"C:\ProgramData"
    found = glob.glob(os.path.join(glob.escape(data), "Microsoft", "Windows Defender", "Platform", "*", "MpCmdRun.exe"))
    found.sort(key=lambda p: [int(x) for x in re.findall(r"\d+", os.path.basename(os.path.dirname(p)))])
    old = os.path.join(os.environ.get("ProgramFiles") or r"C:\Program Files", "Windows Defender", "MpCmdRun.exe")
    return found[-1] if found else old if os.path.exists(old) else None


def verdict(code, out):
    """(hasil, nama ancaman). Kode 2 berarti ada ancaman ATAU pemindaian gagal, jadi keluarannya ikut dibaca."""
    m = re.search(r"^\s*Threat\s*:\s*(\S.*?)\s*$", out, re.M)
    if m:
        return THREAT, m[1]
    if "LIST OF DETECTED THREATS" in out:
        return THREAT, ""
    return (SAFE, "") if code == 0 else (UNKNOWN, "")


def scan(path, stop=None):
    """Pindai satu file. Defender hanya melapor; menghapus file adalah keputusan pengguna.

    Hasil None berarti dihentikan lewat stop dan perlu diulang.
    """
    stop = stop or threading.Event()
    if not os.path.exists(path):
        return GONE, ""
    tool = scanner()
    if not tool:
        return UNKNOWN, ""
    try:
        p = subprocess.Popen(
            [tool, "-Scan", "-ScanType", "3", "-File", os.path.abspath(path), "-DisableRemediation"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=os.path.dirname(tool),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    except OSError:
        return UNKNOWN, ""
    waited, out = 0.0, b""
    while True:
        try:
            out = p.communicate(timeout=.5)[0]
            break
        except subprocess.TimeoutExpired:
            waited += .5
            if stop.is_set() or waited >= LIMIT:
                p.kill()
                p.communicate()
                return None if stop.is_set() else (UNKNOWN, "")
    got = verdict(p.returncode, out.decode("utf-8", "replace").replace("\0", ""))
    if got[0] != THREAT and not os.path.exists(path):
        return GONE, ""                # antivirus lain atau perlindungan real-time lebih dulu mengambilnya
    return got
