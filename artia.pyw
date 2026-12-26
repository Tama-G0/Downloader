"""Artia Downloader - pengelola unduhan. Jalankan dengan: python artia.pyw"""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.parse

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, os.path.join(HERE, "vendor"))
if __name__ == "__main__" and "--modul-torrent" in sys.argv:   # proses torrent, tanpa jendela
    import torrent_proses
    sys.exit(torrent_proses.main(sys.argv[-1]))

import tkinter as tk
from tkinter import filedialog, font as tkfont, ttk

import customtkinter as ctk

import bridge
import engine
import keamanan
import pembaruan
import torrent
import video
from engine import ACTIVE, DONE, FAILED, PAUSED, QUEUED, SCHEDULED
from versi import VERSION

APP_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else HERE

# Warna: (terang, gelap). Temanya kolam renang: satu unduhan, satu lintasan.
BG = ("#E8F4F7", "#0B1E2B")
CARD = ("#FFFFFF", "#14303F")
FIELD = ("#F4FAFB", "#0F2735")
SOFT = ("#D3E9EF", "#1D4254")
SOFT_HOVER = ("#BFDFE8", "#275468")
INK = ("#12324A", "#E9F5F8")
MUTED = ("#4F6D7F", "#97B6C3")
POOL = ("#0E7596", "#0D5670")
WATER = ("#1C8DB0", "#146B89")
TRACK = ("#DCEBF0", "#0D2532")
MANGO, MANGO_HOVER, NAVY = "#FFB02E", "#FFC35E", "#12324A"
BAD = ("#C2382B", "#FF8A7C")
KIND = {"Video": "#E4553F", "Musik": "#7C5CE0", "Dokumen": "#2F7FE0", "Arsip": "#B46A00",
        "Program": "#12876F", "Gambar": "#D0437F", "Lainnya": "#58778A"}

LABEL = {QUEUED: "Menunggu giliran", PAUSED: "Dijeda", DONE: "Selesai", FAILED: "Gagal",
         SCHEDULED: "Terjadwal"}
SCAN = {keamanan.SCANNING: "Sedang dipindai Microsoft Defender…",
        keamanan.SAFE: "Defender tidak menemukan ancaman",
        keamanan.THREAT: "Berbahaya menurut Microsoft Defender",
        keamanan.UNKNOWN: "Tidak bisa dipindai Defender",
        keamanan.GONE: "File sudah tidak ada, mungkin diamankan antivirus"}
PAGE = 40
FAMILY = "Segoe UI"
_fonts = {}


def F(size=14, bold=False):
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = ctk.CTkFont(family=FAMILY, size=size, weight="bold" if bold else "normal")
    return _fonts[key]


def pick(color):
    return color if isinstance(color, str) else color[ctk.get_appearance_mode() == "Dark"]


def size(n):
    if n is None:
        return "?"
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}" if u in ("B", "KB") else f"{n:.1f} {u}".replace(".", ",")
        n /= 1024
    return f"{n:.2f} TB".replace(".", ",")


def duration(s):
    s = int(s)
    if s >= 3600:
        return f"{s // 3600} jam {s % 3600 // 60} menit"
    return f"{s // 60} menit {s % 60} detik" if s >= 60 else f"{s} detik"


def when(t):
    day = time.strftime("%Y%m%d", time.localtime(t))
    if day == time.strftime("%Y%m%d"):
        return "hari ini " + time.strftime("%H:%M", time.localtime(t))
    if day == time.strftime("%Y%m%d", time.localtime(time.time() - 86400)):
        return "kemarin " + time.strftime("%H:%M", time.localtime(t))
    return time.strftime("%d/%m/%Y", time.localtime(t))


def open_path(p):
    if os.name == "nt":
        os.startfile(p)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", p])


def show_in_folder(p):
    if os.name == "nt" and os.path.exists(p):
        subprocess.Popen(f'explorer /select,"{os.path.normpath(p)}"')
    elif os.path.isdir(os.path.dirname(p)):
        open_path(os.path.dirname(p))


# ---------- gambar ----------
class Canvas(ctk.CTkCanvas):
    def __init__(self, master, height, color, width=10):
        self.k = ctk.ScalingTracker.get_widget_scaling(master)
        self.color = color
        super().__init__(master, height=round(height * self.k), width=round(width * self.k),
                         highlightthickness=0, bd=0, bg=pick(color))

    def clear(self):
        self.delete("all")
        self.configure(bg=pick(self.color))
        return self.winfo_width(), self.winfo_height()

    def dot(self, x, y, r, color):
        if sys.platform == "darwin":
            self.create_oval(x - r, y - r, x + r, y + r, fill=color, width=0)
        else:
            self.create_aa_circle(round(x), round(y), round(r), fill=color)

    def capsule(self, x0, x1, y, h, color):
        """Batang berujung bulat dengan tepi halus."""
        r = max(1, round(h / 2))
        x1 = max(x1, x0 + 2 * r)
        self.dot(x0 + r, y, r, color)
        self.dot(x1 - r, y, r, color)
        if x1 - x0 > 2 * r:
            self.create_rectangle(round(x0 + r), round(y) - r, round(x1 - r), round(y) + r, fill=color, width=0)


class LaneBar(Canvas):
    """Satu file dibagi menjadi beberapa lintasan; tiap koneksi mengisi miliknya."""

    def __init__(self, master):
        super().__init__(master, 12, CARD)

    def draw(self, d, color):
        w, h = self.clear()
        if w < 20:
            return
        y, bar, gap = h / 2, 8 * self.k, 4 * self.k
        with d.lock:
            segs = sorted((s.start, s.end, s.pos, s.busy) for s in d.segments if s.end is not None)
        track, live = pick(TRACK), d.status == ACTIVE
        if not live:
            color = pick(BAD) if d.status == FAILED else pick(MUTED)
        if not d.total or not segs:
            self.capsule(0, w, y, bar, track)
            if live:                                       # ukuran belum diketahui: bolak-balik
                x = abs((time.time() * .5) % 2 - 1) * (w * .75)
                self.capsule(x, x + w * .25, y, bar, color)
            return
        merged = []
        for start, end, pos, busy in segs:                 # gabungkan bagian selesai yang bersebelahan
            if merged and pos > end and merged[-1][2] > merged[-1][1]:
                merged[-1][1:3] = [end, pos]
            else:
                merged.append([start, end, pos, busy])
        for start, end, pos, busy in merged:
            a, b, p = start / d.total * w, (end + 1) / d.total * w, pos / d.total * w
            if b < w - 1:
                b -= gap
            if b - a < bar:
                self.create_rectangle(a, y - bar / 2, max(b, a + 1), y + bar / 2,
                                      fill=color if p >= b else track, width=0)
                continue
            self.capsule(a, b, y, bar, track)
            if pos > start:
                self.capsule(a, min(p, b), y, bar, color)
            if live and busy and p < b:
                r = 5 * self.k
                self.dot(min(max(p, a + r), b - r), y, r, MANGO)


class Pool(Canvas):
    """Kolam: setiap unduhan yang berjalan berenang di lintasannya sendiri."""
    LANES = 4

    def __init__(self, master):
        super().__init__(master, 132, POOL)

    def draw(self, active):
        w, h = self.clear()
        n, k = self.LANES, self.k
        lane = h / n
        t = time.time()
        for i in range(n):
            y = lane * (i + .5)
            self.capsule(0, w, y, lane - 9 * k, pick(WATER))
        for i in range(1, n):                              # tali lintasan
            x, j = 8 * k, 0
            while x < w - 6 * k:
                self.dot(x, lane * i, 2 * k, "#FFFFFF" if j % 4 else MANGO)
                x, j = x + 13 * k, j + 1
        for i, d in enumerate(active[:n]):
            y, r = lane * (i + .5), 8 * k
            frac = d.got / d.total if d.total else abs((t * .2) % 2 - 1)
            x = r * 2 + frac * (w - r * 4)
            for j in range(5, 0, -1):                      # riak di belakang perenang
                rx = x - j * 11 * k + (t * 14 % 11) * k * .5
                if rx > r and d.speed > 0:
                    self.dot(rx, y + (2 * k if j % 2 else -2 * k), (5.5 - j * .8) * k, "#BFE6F0")
            self.dot(x, y, r, "#FFFFFF")
            self.dot(x, y, r - 2 * k, KIND[engine.category_of(d.title)])


# ---------- potongan tampilan ----------
def button(master, text, command, main=False, **kw):
    kw.setdefault("height", 36)
    kw.setdefault("width", 60)
    return ctk.CTkButton(master, text=text, command=command, corner_radius=18, font=F(14, main),
                         fg_color=MANGO if main else SOFT, hover_color=MANGO_HOVER if main else SOFT_HOVER,
                         text_color=NAVY if main else INK, **kw)


class Card(ctk.CTkFrame):
    def __init__(self, app, master, d):
        super().__init__(master, fg_color=CARD, corner_radius=18)
        self.app, self.d, self.last, self.fitted = app, d, {}, None
        self.grid_columnconfigure(1, weight=1)
        self.badge = ctk.CTkFrame(self, width=50, height=50, corner_radius=15)
        self.ext = ctk.CTkLabel(self.badge, text="", height=18, text_color="#FFFFFF", font=F(12, True))
        self.ext.place(relx=.5, rely=.5, anchor="center")
        self.badge.grid(row=0, column=0, rowspan=2, padx=(14, 14), pady=12)
        self.name = ctk.CTkLabel(self, text="", font=F(15, True), text_color=INK, anchor="w", height=22)
        self.name.grid(row=0, column=1, sticky="sew", pady=(12, 0))
        self.info = ctk.CTkLabel(self, text="", font=F(13), text_color=MUTED, anchor="w", height=20)
        self.info.grid(row=1, column=1, sticky="new", pady=(0, 12))
        self.pct = ctk.CTkLabel(self, text="", font=F(20, True), text_color=INK, width=64, anchor="e")
        self.pct.grid(row=0, column=2, rowspan=2, padx=(10, 6))
        self.act = button(self, "", self.primary, width=92)
        self.act.grid(row=0, column=3, rowspan=2, padx=6)
        self.more = button(self, "•••", self.menu_from_button, width=44)
        self.more.grid(row=0, column=4, rowspan=2, padx=(0, 14))
        self.lanes = LaneBar(self)
        for w in (self, self.badge, self.ext, self.name, self.info, self.pct):
            w.bind("<Button-3>" if sys.platform != "darwin" else "<Button-2>", self.menu)
            w.bind("<Double-1>", lambda e: d.status == DONE and app.open_file(d))
        self.update_card()

    def put(self, widget, **kw):
        """Ubah widget hanya jika nilainya berganti, supaya tidak berkedip."""
        for key, v in kw.items():
            if self.last.get((widget, key)) != v:
                self.last[widget, key] = v
                widget.configure(**{key: v})

    def fit(self, text, width):
        f = F(15, True)
        if f.measure(text) <= width:
            return text
        lo, hi = 4, len(text)
        while lo < hi:                                     # potong di tengah agar ekstensi tetap terlihat
            mid = (lo + hi + 1) // 2
            if f.measure(text[:mid - mid // 3] + "…" + text[-(mid // 3):]) <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo - lo // 3] + "…" + text[-(lo // 3):]

    def update_card(self):
        d, st = self.d, self.d.status
        kind = engine.category_of(d.title)
        ext = d.title.rsplit(".", 1)[-1].upper() if "." in d.title else ""
        self.put(self.badge, fg_color=KIND[kind])
        self.put(self.ext, text=d.tag or ext if d.tag or 0 < len(ext) <= 4 else "FILE")
        k = ctk.ScalingTracker.get_widget_scaling(self)
        room = self.winfo_width() / k - 340 if self.winfo_width() > 50 else 380
        if self.fitted != (d.title, room):
            self.fitted = (d.title, room)
            self.put(self.name, text=self.fit(d.title, max(120, room)))
        got, total = d.got, d.total
        if st == DONE:
            info = f"{size(total)}, selesai {when(d.finished or d.added)}" + (f". {SCAN[d.scan]}" if d.scan else "")
        elif st == FAILED:
            info = d.error
        elif st == ACTIVE and getattr(d, "stage", ""):
            info = d.stage
        elif st == ACTIVE and not d.probed:
            info = "Membaca video…" if isinstance(d, video.Video) else "Menghubungi server…"
        elif st == ACTIVE:
            info = f"{size(got)} dari {size(total)}" if total else size(got)
            if d.speed > 0 and d.resumable:
                info += f" dengan {size(d.speed)}/detik"
                if isinstance(d, torrent.Torrent):
                    info += f" dari {d.peers} pengguna"
                if total:
                    info += f", {duration((total - got) / d.speed)} lagi"
        else:
            info = LABEL[st]
            if st == SCHEDULED:
                info += f" jam {self.app.m.settings['schedule_start']}"
            if got:
                info += f", {size(got)}" + (f" dari {size(total)}" if total else "") + " sudah terunduh"
        if st in (ACTIVE, PAUSED) and d.probed and not d.resumable:
            info += ". Jika dijeda, mulai lagi dari awal."
        bad = st == FAILED or st == DONE and d.scan == keamanan.THREAT
        self.put(self.info, text=info, text_color=BAD if bad else MUTED,
                 wraplength=int(max(200, room)) if st == FAILED else 0)
        self.put(self.info, justify="left")
        self.put(self.pct, text="" if st == DONE or not total else f"{int(got * 100 / total)}%")
        self.put(self.act, text={DONE: "Buka", ACTIVE: "Jeda", QUEUED: "Jeda", FAILED: "Coba lagi",
                                 SCHEDULED: "Mulai"}.get(st, "Lanjut"))
        bar = st == ACTIVE or st != DONE and got > 0
        if not bar:
            if self.lanes.winfo_manager():
                self.lanes.grid_remove()
        elif not self.lanes.winfo_manager():
            self.lanes.grid(row=2, column=0, columnspan=5, sticky="ew", padx=round(16 * k), pady=(0, round(14 * k)))
        if bar:
            self.lanes.draw(d, KIND[kind])

    def primary(self):
        d, m = self.d, self.app.m
        if d.status == DONE:
            self.app.open_file(d)
        elif d.status in (ACTIVE, QUEUED):
            m.pause(d)
        else:
            m.resume(d)
        self.app.refresh()

    def menu_from_button(self):
        self.popup(self.more.winfo_rootx(), self.more.winfo_rooty() + self.more.winfo_height() + 4)

    def menu(self, e):
        self.popup(e.x_root, e.y_root)

    def popup(self, x, y):
        app, d, m = self.app, self.d, self.app.m
        done = d.status == DONE
        entries = []
        if done:
            entries += [("Buka folder" if os.path.isdir(d.path) else "Buka file", lambda: app.open_file(d))]
            if d.scan != keamanan.SCANNING and keamanan.scanner():
                entries += [("Pindai dengan Defender", lambda: (m.rescan(d), app.refresh()))]
        if d.name:
            entries += [("Tampilkan di folder", lambda: show_in_folder(d.path))]
        if not done:
            entries += [("Unduh saat jadwal", lambda: m.schedule(d))]
            if not isinstance(d, torrent.Torrent):
                entries += [("Ganti link…", lambda: UrlDialog(app, d))]
        entries += [("Unduh ulang", lambda: m.restart(d)), ("Salin link", lambda: app.copy(d.url)), None,
                    ("Hapus dari daftar…", lambda: app.ask_remove(d))]
        app.popup(entries, x, y)


# ---------- dialog ----------
class Dialog(ctk.CTkToplevel):
    def __init__(self, app, title, width=560):
        super().__init__(app, fg_color=CARD)
        self.withdraw()
        self.app = app
        self.title(title)
        self.transient(app)
        self.resizable(False, False)
        self.bind("<Escape>", lambda e: self.destroy())
        self.body = ctk.CTkFrame(self, fg_color="transparent", width=width)
        self.body.pack(fill="both", expand=True, padx=28, pady=24)
        ctk.CTkFrame(self.body, width=width, height=1, fg_color="transparent").pack()
        ctk.CTkLabel(self.body, text=title, font=F(24, True), text_color=INK, anchor="w").pack(fill="x", pady=(0, 10))

    def label(self, text, master=None):
        ctk.CTkLabel(master or self.body, text=text, font=F(14, True), text_color=INK, anchor="w").pack(
            fill="x", pady=(12, 4))

    def note(self, text):
        ctk.CTkLabel(self.body, text=text, font=F(13), text_color=MUTED, anchor="w", justify="left",
                     wraplength=540).pack(fill="x", pady=(4, 0))

    def entry(self, value="", hint="", master=None, **kw):
        e = ctk.CTkEntry(master or self.body, height=40, corner_radius=12, font=F(14), fg_color=FIELD,
                         border_color=SOFT_HOVER, border_width=1, text_color=INK, placeholder_text_color=MUTED,
                         placeholder_text=hint, **kw)
        if value:
            e.insert(0, value)
        return e

    def folder_row(self, value, hint=""):
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x")
        e = self.entry(value, hint, f)
        e.pack(side="left", fill="x", expand=True)

        def choose():
            p = filedialog.askdirectory(parent=self, initialdir=e.get() or self.app.m.settings["folder"])
            if p:
                e.delete(0, "end")
                e.insert(0, os.path.normpath(p))
        button(f, "Pilih folder", choose, height=40).pack(side="left", padx=(8, 0))
        return e

    def slider(self, text, lo, hi, value):
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x", pady=(14, 0))
        ctk.CTkLabel(f, text=text, font=F(14, True), text_color=INK, width=180, anchor="w").pack(side="left")
        num = ctk.CTkLabel(f, text=str(value), font=F(18, True), text_color=INK, width=36, anchor="e")
        num.pack(side="right")
        var = tk.IntVar(self, value=value)
        s = ctk.CTkSlider(f, from_=lo, to=hi, number_of_steps=hi - lo, height=20, fg_color=SOFT,
                          progress_color=WATER, button_color=MANGO, button_hover_color=MANGO_HOVER,
                          command=lambda v: (var.set(round(v)), num.configure(text=str(round(v)))))
        s.set(value)
        s.pack(side="left", fill="x", expand=True, padx=12)
        return var

    def switch(self, text, value):
        s = ctk.CTkSwitch(self.body, text=text, font=F(14), text_color=INK, progress_color=WATER, fg_color=SOFT_HOVER,
                          button_color=MANGO, button_hover_color=MANGO_HOVER)
        if value:
            s.select()
        s.pack(anchor="w", pady=(14, 0))
        return s

    def choices(self, values, command=None, master=None):
        s = ctk.CTkSegmentedButton(
            master or self.body, values=values, command=command, font=F(14), height=36, corner_radius=12,
            fg_color=SOFT, unselected_color=SOFT, unselected_hover_color=SOFT_HOVER, selected_color=MANGO,
            selected_hover_color=MANGO_HOVER, text_color=INK)
        s.set(values[0])
        if master is None:
            s.pack(anchor="w")
        return s

    def finish(self, *buttons):
        self.problem = ctk.CTkLabel(self.body, text="", font=F(13), text_color=BAD, anchor="w", justify="left",
                                    wraplength=540, height=22)
        self.problem.pack(fill="x", pady=(12, 0))
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x", pady=(6, 0))
        for text, cmd, main in reversed(buttons):
            button(f, text, cmd, main, height=42, width=100).pack(side="right", padx=(8, 0))
        self.update_idletasks()
        a = self.app
        x = a.winfo_rootx() + (a.winfo_width() - self.winfo_reqwidth()) // 2
        y = a.winfo_rooty() + (a.winfo_height() - self.winfo_reqheight()) // 3
        y = min(y, self.winfo_screenheight() - self.winfo_reqheight() - 70)
        tk.Toplevel.geometry(self, f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        self.after(150, self.front)

    def front(self):
        self.lift()
        self.focus_force()

    def fail(self, text):
        self.problem.configure(text=text)


class AddDialog(Dialog):
    def __init__(self, app, items=None, text=""):
        super().__init__(app, "Tambah unduhan")
        self.headers = {x["url"]: x["headers"] for x in items or []}
        self.label("Link, satu per baris")
        self.text = ctk.CTkTextbox(self.body, height=92, corner_radius=12, font=F(14), fg_color=FIELD,
                                   border_color=SOFT_HOVER, border_width=1, text_color=INK, wrap="char")
        self.text.pack(fill="x")
        self.text.insert("1.0", "\n".join(self.headers) if items else text or app.clipboard_links())
        self.label("Nama file")
        self.name = self.entry(hint="Otomatis dari server")
        self.name.pack(fill="x")
        self.label("Simpan di")
        self.folder = self.folder_row("", "Otomatis sesuai jenis file")
        self.conns = self.slider("Jumlah koneksi", 1, 32, app.m.settings["connections"])
        self.finish(("Batal", self.destroy, False),
                    (f"Unduh jam {app.m.settings['schedule_start']}", lambda: self.go(True), False),
                    ("Unduh sekarang", self.go, True))

    def front(self):
        super().front()
        self.text.focus_set()

    def folder_value(self):
        return self.folder.get().strip() or None

    def go(self, scheduled=False):
        urls = list(dict.fromkeys(self.text.get("1.0", "end").split()))
        if len(urls) == 1 and torrent.is_magnet(urls[0]):
            self.destroy()
            return self.app.open_torrent(urls[0], self.folder_value())
        bad = [u for u in urls if not engine.valid_url(u)]
        if not urls or bad:
            return self.fail("Link harus diawali http:// atau https://" + (f"\n{bad[0][:70]}" if bad else ""))
        name = self.name.get().strip() if len(urls) == 1 else ""
        folder = self.folder_value()
        if len(urls) == 1 and video.is_site(urls[0]):
            self.destroy()
            return VideoDialog(self.app, urls[0], self.headers.get(urls[0]), folder)
        for u in urls:
            add = self.app.m.add_video if video.is_site(u) else self.app.m.add
            add(u, folder=folder, name="" if video.is_site(u) else name,
                connections=self.conns.get(), headers=self.headers.get(u), scheduled=scheduled)
        self.destroy()
        self.app.refresh()


class VideoDialog(Dialog):
    """Pilih format dan kualitas untuk satu video."""
    MP3 = {"320 kbps (terbaik)": 320, "192 kbps": 192, "128 kbps (kecil)": 128}

    def __init__(self, app, url, headers=None, folder=None):
        super().__init__(app, "Unduh video")
        self.url, self.headers, self.out, self.info = url, headers or {}, folder, None
        self.head = ctk.CTkLabel(self.body, text="Membaca video…", font=F(15, True), text_color=INK, anchor="w",
                                 justify="left", wraplength=540)
        self.head.pack(fill="x")
        self.sub = ctk.CTkLabel(self.body, text=url if len(url) < 75 else url[:74] + "…", font=F(13),
                                text_color=MUTED, anchor="w")
        self.sub.pack(fill="x")
        self.label("Format")
        self.kind = self.choices(["Video MP4", "Musik MP3"], lambda v: self.fill())
        self.label("Kualitas")
        self.quality = ctk.CTkOptionMenu(
            self.body, values=["Memuat pilihan…"], height=40, corner_radius=12, font=F(14), dropdown_font=F(14),
            fg_color=FIELD, button_color=SOFT, button_hover_color=SOFT_HOVER, text_color=INK,
            dropdown_fg_color=CARD, dropdown_text_color=INK, dropdown_hover_color=SOFT)
        self.quality.pack(fill="x")
        self.note("Unduh hanya video milik sendiri atau yang diizinkan pemiliknya.")
        self.finish(("Batal", self.destroy, False),
                    (f"Unduh jam {app.m.settings['schedule_start']}", lambda: self.go(True), False),
                    ("Unduh sekarang", self.go, True))
        self.result = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()
        self.poll()

    def read(self):
        try:
            self.result.put(video.inspect(self.url, self.headers))
        except engine.Fatal as e:
            self.result.put(str(e))
        except Exception:
            self.result.put("Gagal membaca video. Coba lagi.")

    def poll(self):
        try:
            got = self.result.get_nowait()
        except queue.Empty:
            return self.after(150, self.poll)
        if isinstance(got, str):
            self.head.configure(text="Video tidak bisa dibaca")
            return self.fail(got)
        self.info = got
        self.head.configure(text=got["title"][:160])
        self.sub.configure(text=", ".join(x for x in (
            got["by"][:60], duration(got["duration"]) if got["duration"] else "") if x))
        if not got["has_video"]:
            self.kind.set("Musik MP3")
            self.kind.configure(state="disabled")
        self.fill()

    def fill(self):
        if not self.info:
            return
        if self.kind.get() == "Musik MP3":
            self.options = dict(self.MP3)
        else:
            extra = {2160: " (4K)", 1440: " (2K)", 1080: " (Full HD)", 720: " (HD)"}
            self.options = {f"{r}p{extra.get(r, '')}" + (f", sekitar {size(n)}" if n else ""): r
                            for r, n in self.info["video"]} or {"Terbaik yang tersedia": 0}
        self.quality.configure(values=list(self.options))
        self.quality.set(next(iter(self.options)))

    def go(self, scheduled=False):
        if not self.info:
            return self.fail("Tunggu sampai video selesai dibaca.")
        audio = self.kind.get() == "Musik MP3"
        if audio and not self.info["has_audio"]:
            return self.fail("Video ini tidak punya suara.")
        self.app.m.add_video(self.url, audio=audio, quality=self.options[self.quality.get()],
                             label=self.info["title"], folder=self.out, headers=self.headers, scheduled=scheduled)
        self.destroy()
        self.app.set_filter("Semua")


class TorrentDialog(Dialog):
    """Pasang, pakai, dan hapus modul torrent."""

    def __init__(self, app, source=""):
        super().__init__(app, "Torrent")
        self.source = source
        if not torrent.installed():
            old = torrent.outdated()
            self.note("Modul torrent perlu diperbarui untuk versi Artia ini." if old else
                      "Unduh isi link magnet dan file .torrent langsung di Artia. Fitur ini memakai modul tambahan "
                      "sekitar 5 MB (libtorrent), dan bisa dihapus lagi kapan saja dari sini.")
            self.note("Selama torrent berjalan, alamat IP Anda terlihat oleh pengguna torrent lain, dan Artia ikut "
                      "mengunggah potongan file. Unggahan berhenti begitu unduhan selesai.\n\nWindows Firewall "
                      "mungkin meminta izin. Unduhan biasanya tetap jalan walaupun Anda menolaknya.")
            self.finish(("Tutup", self.destroy, False),
                        ("Perbarui modul" if old else "Pasang modul torrent", self.install, True))
            self.main = self.body.winfo_children()[-1].winfo_children()[0]
            return
        self.label("Link magnet")
        self.link = self.entry(source, "magnet:?xt=urn:btih:…")
        self.link.pack(fill="x")
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x", pady=(16, 0))
        button(f, "Buka file .torrent…", self.choose).pack(side="left")
        button(f, "Hapus modul torrent…", self.ask_uninstall).pack(side="right")
        self.finish(("Tutup", self.destroy, False), ("Lihat isinya", self.go, True))
        self.link.bind("<Return>", lambda e: self.go())

    def install(self):
        self.main.configure(state="disabled", text="Memasang…")
        self.problem.configure(text="Mengunduh dan memeriksa modul…", text_color=INK)
        self.app.background(torrent.install, self.installed)

    def installed(self, text):
        if torrent.installed():
            self.app.toast(text)
            if self.winfo_exists():
                self.destroy()
                self.app.open_torrent(self.source) if self.source else TorrentDialog(self.app)
        elif self.winfo_exists():
            self.main.configure(state="normal", text="Coba lagi")
            self.problem.configure(text=text, text_color=BAD)
        else:
            self.app.toast(text, 8)

    def choose(self):
        p = filedialog.askopenfilename(parent=self, filetypes=[("File torrent", "*.torrent")])
        if p:
            self.destroy()
            TorrentPickDialog(self.app, p)

    def go(self):
        link = self.link.get().strip()
        if not torrent.is_magnet(link):
            return self.fail("Tempel link yang diawali magnet:? atau buka file .torrent.")
        self.destroy()
        TorrentPickDialog(self.app, link)

    def ask_uninstall(self):
        app = self.app
        self.destroy()
        left = sum(isinstance(d, torrent.Torrent) and d.status != DONE for d in app.m.items)

        def go():
            app.toast("Menghapus modul torrent…", 60)
            app.background(lambda: torrent.remove(app.m), lambda text: (app.toast(text, 8), app.refresh()))
        Confirm(app, "Hapus modul torrent?",
                "File yang sudah selesai diunduh tetap ada. Modulnya bisa dipasang lagi kapan saja."
                + (f"\n\n{left} unduhan torrent yang belum selesai akan dijeda, dan bisa dilanjutkan setelah modul "
                   "dipasang lagi." if left else ""), "Hapus modul", go)


class TorrentPickDialog(Dialog):
    """Tampilkan isi torrent dan pilih file yang mau diunduh."""

    def __init__(self, app, source, folder=None):
        super().__init__(app, "Unduh torrent", 620)
        self.source, self.info, self.on, self.sent = source, None, set(), False
        self.head = ctk.CTkLabel(self.body, text="Membaca isi torrent…", font=F(15, True), text_color=INK,
                                 anchor="w", justify="left", wraplength=600)
        self.head.pack(fill="x")
        self.sub = ctk.CTkLabel(self.body, text="Link magnet bisa butuh beberapa menit kalau pembaginya sedikit."
                                if torrent.is_magnet(source) else "", font=F(13), text_color=MUTED, anchor="w")
        self.sub.pack(fill="x")
        k = ctk.ScalingTracker.get_widget_scaling(self)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Artia.Treeview", background=pick(FIELD), fieldbackground=pick(FIELD), foreground=pick(INK),
                        borderwidth=0, relief="flat", rowheight=round(28 * k), font=(FAMILY, -round(13 * k)))
        style.map("Artia.Treeview", background=[("selected", pick(SOFT))], foreground=[("selected", pick(INK))])
        style.layout("Artia.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        box = ctk.CTkFrame(self.body, fg_color=FIELD, corner_radius=12)
        box.pack(fill="x", pady=(8, 0))
        self.tree = ttk.Treeview(box, style="Artia.Treeview", show="tree", columns=("ukuran",), height=8,
                                 selectmode="browse")
        self.tree.column("#0", width=round(490 * k), stretch=True)
        self.tree.column("ukuran", width=round(90 * k), stretch=False, anchor="e")
        bar = ctk.CTkScrollbar(box, command=self.tree.yview, fg_color="transparent", button_color=SOFT_HOVER,
                               button_hover_color=WATER)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y", pady=8, padx=(0, 4))
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        self.tree.bind("<ButtonRelease-1>", lambda e: self.toggle(self.tree.identify_row(e.y)))
        self.tree.bind("<space>", lambda e: self.toggle(self.tree.focus()))
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x", pady=(8, 0))
        self.sum = ctk.CTkLabel(f, text="", font=F(13), text_color=MUTED, anchor="w")
        self.sum.pack(side="left")
        self.all = button(f, "Kosongkan pilihan", self.toggle_all)
        self.label("Simpan di")
        self.folder = self.folder_row(folder or "", "Otomatis, di folder Torrent"
                                      if app.m.settings["by_category"] else "Otomatis, di folder unduhan")
        self.note("Alamat IP Anda terlihat oleh pengguna torrent lain selama mengunduh. Unduh hanya yang boleh "
                  "dibagikan pemiliknya.")
        self.finish(("Batal", self.destroy, False),
                    (f"Unduh jam {app.m.settings['schedule_start']}", lambda: self.go(True), False),
                    ("Unduh sekarang", self.go, True))
        self.gone, self.result = threading.Event(), queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()
        self.poll()

    def destroy(self):
        self.gone.set()
        if self.info and not self.sent:
            torrent.discard(self.info)
        super().destroy()

    def read(self):
        try:
            got = torrent.inspect(self.source, self.gone, self.app.m.dir)
        except engine.Fatal as e:
            got = str(e)
        except Exception:
            got = "Gagal membaca torrent. Coba lagi."
        if self.gone.is_set() and isinstance(got, dict):
            return torrent.discard(got)
        self.result.put(got)

    def poll(self):
        try:
            got = self.result.get_nowait()
        except queue.Empty:
            return self.after(150, self.poll)
        if isinstance(got, str):
            self.head.configure(text="Torrent tidak bisa dibaca")
            self.sub.configure(text="")
            return self.fail(got)
        self.info = got
        files = got["files"]
        self.head.configure(text=got["name"][:160])
        risky = sum(keamanan.can_run(p) for _, p, _ in files)
        self.sub.configure(text=f"{len(files)} file" + (
            f", termasuk {risky} file program. Buka hanya kalau Anda percaya sumbernya." if risky else ""),
            text_color=BAD if risky else MUTED)
        self.on = {i for i, _, _ in files}
        for i, path, n in files:
            name = path.split("/", 1)[-1]
            self.tree.insert("", "end", iid=str(i), values=(size(n),), text="")
            self.show(i, name)
        if len(files) > 1:
            self.all.pack(side="right")
        self.names = {i: p.split("/", 1)[-1] for i, p, _ in files}
        self.count()

    def show(self, i, name):
        self.tree.item(str(i), text=("☑  " if i in self.on else "☐  ") + name)

    def toggle(self, row):
        if row:
            self.on ^= {int(row)}
            self.show(int(row), self.names[int(row)])
            self.count()

    def toggle_all(self):
        self.on = set() if self.on else set(self.names)
        for i, name in self.names.items():
            self.show(i, name)
        self.count()

    def count(self):
        total = sum(n for i, _, n in self.info["files"] if i in self.on)
        self.sum.configure(text=f"{len(self.on)} dipilih, {size(total)}")
        self.all.configure(text="Kosongkan pilihan" if self.on else "Pilih semua")

    def go(self, scheduled=False):
        if not self.info:
            return self.fail("Tunggu sampai isi torrent selesai dibaca.")
        if not self.on:
            return self.fail("Pilih minimal satu file.")
        folder = self.folder.get().strip() or None
        if folder and not os.path.isabs(folder):
            return self.fail("Pilih folder yang valid.")
        try:
            self.app.m.add_torrent(self.info, self.on, folder=folder, scheduled=scheduled)
        except (OSError, ValueError) as e:
            return self.fail(f"Torrent tidak bisa ditambahkan: {e}")
        self.sent = True
        self.destroy()
        self.app.set_filter("Semua")


class SettingsDialog(Dialog):
    THEMES = {"Ikuti sistem": "system", "Terang": "light", "Gelap": "dark"}

    def __init__(self, app):
        super().__init__(app, "Pengaturan")
        s = app.m.settings
        self.label("Folder unduhan")
        self.folder = self.folder_row(s["folder"])
        self.cat = self.switch("Pisahkan ke subfolder Video, Musik, Dokumen, dan lainnya", s["by_category"])
        self.clip = self.switch("Tawarkan unduhan saat saya menyalin link file", s["clipboard"])
        self.auto = self.switch("Langsung unduh dari browser tanpa bertanya", s["auto_browser"])
        self.scan = self.switch("Pindai file dengan Microsoft Defender setelah selesai", s["scan"])
        self.conns = self.slider("Koneksi per file", 1, 32, s["connections"])
        self.active = self.slider("Unduhan bersamaan", 1, 10, min(10, s["max_active"]))
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x", pady=(16, 0))
        text = lambda t, **k: ctk.CTkLabel(f, text=t, font=F(14, "width" in k), text_color=INK, anchor="w", **k)
        text("Batas kecepatan", width=180).grid(row=0, column=0, sticky="w", pady=4)
        self.limit = self.entry(str(s["speed_limit_kb"]), master=f, width=90)
        self.limit.grid(row=0, column=1)
        text("KB per detik, 0 tanpa batas").grid(row=0, column=2, columnspan=3, padx=10, sticky="w")
        text("Jam jadwal", width=180).grid(row=1, column=0, sticky="w", pady=4)
        self.start = self.entry(s["schedule_start"], master=f, width=90)
        self.start.grid(row=1, column=1)
        text("sampai").grid(row=1, column=2, padx=10)
        self.stop = self.entry(s["schedule_stop"], master=f, width=90)
        self.stop.grid(row=1, column=3)
        text("Tampilan", width=180).grid(row=2, column=0, sticky="w", pady=(8, 4))
        self.theme = self.choices(list(self.THEMES), master=f)
        self.theme.set(next(k for k, v in self.THEMES.items() if v == s["theme"]))
        self.theme.grid(row=2, column=1, columnspan=4, sticky="w", pady=(8, 4))
        g = ctk.CTkFrame(self.body, fg_color="transparent")
        g.pack(fill="x", pady=(14, 0))
        self.module = button(g, "Perbarui modul video", self.update_module)
        self.module.pack(side="left")
        button(g, "Tentang dan pembaruan", lambda: (self.destroy(), AboutDialog(app))).pack(side="left", padx=8)
        self.finish(("Batal", self.destroy, False), ("Simpan", self.save, True))

    def update_module(self):
        self.module.configure(state="disabled", text="Memperbarui…")
        self.app.background(video.update, self.module_done)

    def module_done(self, text):
        self.app.toast(text, 8)
        if self.winfo_exists():
            self.module.configure(state="normal", text="Perbarui modul video")

    def save(self):
        limit = self.limit.get().strip()
        if not re.fullmatch(r"[0-9]{1,8}", limit):
            return self.fail("Isi batas kecepatan dengan angka, misalnya 500.")
        times = []
        for v in (self.start.get(), self.stop.get()):
            m = re.fullmatch(r"([01]?[0-9]|2[0-3])[:.]([0-5][0-9])", v.strip())
            if not m:
                return self.fail("Tulis jam jadwal seperti 23:00.")
            times.append(f"{int(m[1]):02d}:{m[2]}")
        if times[0] == times[1]:
            return self.fail("Jam mulai dan jam selesai harus berbeda.")
        folder = self.folder.get().strip()
        if not os.path.isabs(folder):
            return self.fail("Pilih folder unduhan.")
        self.app.m.apply_settings({
            "folder": folder, "by_category": bool(self.cat.get()), "connections": self.conns.get(),
            "max_active": self.active.get(), "speed_limit_kb": int(limit), "clipboard": bool(self.clip.get()),
            "auto_browser": bool(self.auto.get()), "scan": bool(self.scan.get()),
            "schedule_start": times[0], "schedule_stop": times[1], "theme": self.THEMES[self.theme.get()]})
        self.app.m.save()
        self.destroy()
        ctk.set_appearance_mode(self.app.m.settings["theme"])


class AboutDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, "Artia Downloader")
        self.note(f"Versi {VERSION}\n© 2026 Artia Corp. Semua hak dilindungi.")
        self.auto = self.switch("Perbarui aplikasi secara otomatis", app.m.settings["auto_update"])
        self.auto.configure(command=lambda: app.m.apply_settings({"auto_update": bool(self.auto.get())}))
        self.note("Versi baru diunduh di latar belakang, lalu dipasang saat aplikasi ditutup.")
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.pack(fill="x", pady=(18, 0))
        self.check = button(f, "Periksa pembaruan", self.look)
        self.check.pack(side="left")
        button(f, "Lisensi", lambda: open_path(os.path.join(HERE, "LICENSE.txt"))).pack(side="left", padx=8)
        button(f, "Komponen pihak ketiga", lambda: open_path(os.path.join(HERE, "PIHAK-KETIGA.txt"))).pack(side="left")
        self.finish(("Tutup", self.destroy, True))

    def look(self):
        if not pembaruan.installed():
            return self.fail("Pembaruan otomatis hanya untuk aplikasi yang dipasang lewat pemasang Windows.")
        self.check.configure(state="disabled", text="Memeriksa…")
        self.app.background(lambda: pembaruan.fetch(self.app.m.limiter, self.app.stop) or "Sudah versi terbaru.",
                            self.found)

    def found(self, got):
        if isinstance(got, dict):
            self.app.update_ready(got)
            got = f"Versi {got['version']} siap dipasang."
        if self.winfo_exists():
            self.check.configure(state="normal", text="Periksa pembaruan")
            self.problem.configure(text=got, text_color=INK)


class UrlDialog(Dialog):
    def __init__(self, app, d):
        super().__init__(app, "Ganti link")
        self.note("Untuk link yang kedaluwarsa. Bagian yang sudah terunduh tetap dipakai selama filenya sama.")
        self.label("Link baru")
        self.url = self.entry(d.url)
        self.url.pack(fill="x")
        self.d = d
        self.finish(("Batal", self.destroy, False), ("Lanjutkan unduhan", self.go, True))

    def go(self):
        try:
            self.app.m.set_url(self.d, self.url.get())
        except ValueError as e:
            return self.fail(str(e))
        self.destroy()


class ExtensionDialog(Dialog):
    """Chrome tidak mengizinkan aplikasi memasang ekstensi sendiri, jadi pandu langkahnya."""

    def __init__(self, app):
        super().__init__(app, "Pasang ekstensi di Chrome")
        self.note("Cukup sekali. Setelah itu, setiap unduhan Chrome langsung ditangani Artia Downloader.")
        self.step("1.  Buka alamat ini di Chrome:", "chrome://extensions")
        self.step("2.  Nyalakan “Developer mode” di kanan atas.")
        self.step("3.  Klik “Load unpacked”, tempel alamat folder ini, lalu klik “Select Folder”:",
                  os.path.normpath(os.path.join(APP_DIR, "extension")))
        self.finish(("Selesai", self.destroy, True))

    def step(self, text, value=None):
        self.label(text)
        if value:
            f = ctk.CTkFrame(self.body, fg_color="transparent")
            f.pack(fill="x")
            e = self.entry(value, master=f)
            e.configure(state="readonly")
            e.pack(side="left", fill="x", expand=True)
            button(f, "Salin", lambda: self.app.copy(value, "Alamat disalin"), height=40).pack(
                side="left", padx=(8, 0))


class Confirm(Dialog):
    def __init__(self, app, title, text, action, command, safe=False):
        """safe=True: tombol utamanya Batal, untuk tindakan yang berisiko."""
        super().__init__(app, title, 440)
        self.note(text)

        def go():
            self.destroy()
            command()
        self.finish(("Batal", self.destroy, safe), (action, go, not safe))


# ---------- jendela utama ----------
class App(ctk.CTk):
    FILTERS = ["Semua", "Belum selesai", "Selesai"] + list(KIND)

    def __init__(self, background=False, inbox=None, connected=True):
        super().__init__(fg_color=BG, className="Artia")
        global FAMILY
        for f in ("PlusJakartaSans_400Regular.ttf", "PlusJakartaSans_700Bold.ttf"):
            ctk.FontManager.load_font(os.path.join(HERE, "fonts", f))
        have = tkfont.families(self)
        FAMILY = next((f for f in ("Plus Jakarta Sans", "Segoe UI", "Helvetica Neue", "DejaVu Sans") if f in have),
                      "TkDefaultFont")
        self.title("Artia Downloader")
        self.geometry("1080x720")
        self.minsize(820, 680)
        self.m = engine.Manager()
        ctk.set_appearance_mode(self.m.settings["theme"])
        self.inbox = inbox or queue.Queue()
        self.m.done_callback = lambda d: self.inbox.put(("done", d))
        self.m.threat_callback = lambda d: self.inbox.put(("threat", d))
        self.filter, self.limit, self.cards, self.order = "Semua", PAGE, {}, []
        self.last_clip, self.toast_job, self.ticks = self._read_clip(), None, 0
        self._build()
        icon = os.path.join(HERE, "extension", "icon128.png")
        if os.path.exists(icon):
            self.icon = tk.PhotoImage(file=icon)
            self.after(300, lambda: self.iconphoto(True, self.icon))
        if not connected:
            self.toast("Ekstensi browser tidak bisa terhubung karena port 17654 dipakai program lain.", 15)
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.bind("<Control-n>", lambda e: AddDialog(self))
        if background:
            self.withdraw()                                    # tampil di taskbar tanpa merebut layar
            self.after(200, lambda: self.state() == "withdrawn" and self.iconify())
        self.stop = threading.Event()
        bridge.extension_version = self._extension_version()
        pembaruan.clean()
        if pembaruan.ready() and pembaruan.installed():
            self.update_ready(pembaruan.ready())
        pembaruan.watch(self.m.settings, self.m.limiter, self.stop, lambda d: self.inbox.put(("update", d)))
        self.loop()

    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        side = ctk.CTkFrame(self, fg_color="transparent", width=200)
        side.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(18, 6), pady=18)
        ctk.CTkLabel(side, text="Artia", font=F(32, True), text_color=INK, anchor="w", height=36).pack(
            fill="x", padx=14, pady=(2, 0))
        ctk.CTkLabel(side, text="Downloader", font=F(15), text_color=MUTED, anchor="w", height=20).pack(
            fill="x", padx=15, pady=(0, 14))
        self.side = {}
        for f in self.FILTERS:
            if f == "Video":
                ctk.CTkFrame(side, height=14, width=1, fg_color="transparent").pack()
            row = ctk.CTkFrame(side, corner_radius=17, height=34, width=190, fg_color="transparent", cursor="hand2")
            row.pack_propagate(False)
            row.pack(pady=1)
            parts = [row]
            if f in KIND:
                parts.append(ctk.CTkFrame(row, width=12, height=12, corner_radius=6, fg_color=KIND[f]))
                parts[-1].pack(side="left", padx=(14, 0))
            name = ctk.CTkLabel(row, text=f, font=F(14), text_color=INK, anchor="w")
            name.pack(side="left", padx=(10 if f in KIND else 14, 0))
            count = ctk.CTkLabel(row, text="", font=F(13, True), text_color=MUTED)
            count.pack(side="right", padx=14)
            for w in parts + [name, count]:
                w.bind("<Button-1>", lambda e, f=f: self.set_filter(f))
            self.side[f] = (row, name, count)
        button(side, "Pengaturan", lambda: SettingsDialog(self), width=190).pack(side="bottom")
        button(side, "Torrent", lambda: TorrentDialog(self), width=190).pack(side="bottom", pady=(0, 8))
        self.update_btn = button(side, "Perbarui sekarang", self.update_now, True, width=190)
        self.ext_btn = button(side, "Pasang di Chrome", lambda: ExtensionDialog(self), True, width=190)
        if not self.m.settings["extension_seen"]:
            self.ext_btn.pack(side="bottom", pady=(0, 8))

        pool = ctk.CTkFrame(self, fg_color=POOL, corner_radius=26)
        pool.grid(row=0, column=1, sticky="ew", padx=(6, 18), pady=(18, 10))
        pool.grid_columnconfigure(1, weight=1)
        left = ctk.CTkFrame(pool, fg_color="transparent", width=236, height=132)
        left.pack_propagate(False)
        left.grid(row=0, column=0, padx=(24, 12), pady=(20, 12))
        self.speed = ctk.CTkLabel(left, text="", font=F(32, True), text_color="#FFFFFF", anchor="w", height=40)
        self.speed.pack(fill="x", pady=(6, 0))
        self.sub = ctk.CTkLabel(left, text="", font=F(14), text_color="#D8F0F6", anchor="w", justify="left")
        self.sub.pack(fill="x")
        self.all = ctk.CTkButton(left, text="", command=self.toggle_all, corner_radius=17, height=34, width=120,
                                 font=F(14), fg_color=WATER, hover_color=("#2A9DC0", "#1B7B9C"),
                                 text_color="#FFFFFF")
        self.all.pack(side="bottom", anchor="w", pady=(0, 4))
        self.pool = Pool(pool)
        self.pool.grid(row=0, column=1, sticky="ew", padx=(0, 24), pady=(20, 12))
        bar = ctk.CTkFrame(pool, fg_color="transparent")
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=20, pady=(0, 20))
        self.quick = ctk.CTkEntry(bar, height=46, corner_radius=23, font=F(15), border_width=0, fg_color=CARD,
                                  text_color=INK, placeholder_text_color=MUTED,
                                  placeholder_text="Tempel link file, YouTube, atau media sosial di sini")
        self.quick.pack(side="left", fill="x", expand=True)
        self.quick.bind("<Return>", lambda e: self.quick_add())
        ctk.CTkButton(bar, text="Unduh", command=self.quick_add, height=46, width=110, corner_radius=23,
                      font=F(15, True), fg_color=MANGO, hover_color=MANGO_HOVER, text_color=NAVY).pack(
            side="left", padx=(8, 0))
        ctk.CTkButton(bar, text="Atur dulu", command=self.open_add, height=46, width=100, corner_radius=23,
                      font=F(15), fg_color=WATER, hover_color=("#2A9DC0", "#1B7B9C"), text_color="#FFFFFF").pack(
            side="left", padx=(8, 0))

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0,
                                           scrollbar_button_color=SOFT_HOVER, scrollbar_button_hover_color=WATER)
        self.list.grid(row=1, column=1, sticky="nsew", padx=(0, 4), pady=(0, 10))
        self.blank = ctk.CTkLabel(self.list, text="", font=F(16), text_color=MUTED, justify="center")
        self.next = button(self.list, "Tampilkan lebih banyak", self.show_more)
        self.clean = button(self.list, "Bersihkan yang selesai", self.ask_clean)
        self.bubble = ctk.CTkFrame(self, fg_color=INK, corner_radius=14)
        self.bubble_text = ctk.CTkLabel(self.bubble, text="", font=F(14, True), text_color=("#FFFFFF", NAVY))
        self.bubble_text.pack(side="left", padx=22, pady=11)

    # ---------- perintah ----------
    def set_filter(self, f):
        self.filter, self.limit = f, PAGE
        self.refresh()
        self.list._parent_canvas.yview_moveto(0)

    def show_more(self):
        self.limit += PAGE
        self.refresh()

    def quick_add(self):
        urls = self.quick.get().split()
        if not urls:
            return self.open_add()
        if len(urls) == 1 and torrent.is_magnet(urls[0]):
            self.quick.delete(0, "end")
            self.focus_set()
            self.quick._activate_placeholder()
            return self.open_torrent(urls[0])
        if any(torrent.is_magnet(u) for u in urls):
            return self.toast("Tempel link magnet satu per satu.")
        if not all(engine.valid_url(u) for u in urls):
            return self.toast("Link harus diawali http:// atau https://")
        urls = list(dict.fromkeys(urls))
        if len(urls) == 1 and video.is_site(urls[0]):
            VideoDialog(self, urls[0])
        else:
            for u in urls:
                (self.m.add_video if video.is_site(u) else self.m.add)(u)
        self.quick.delete(0, "end")
        self.focus_set()
        self.quick._activate_placeholder()
        self.set_filter("Semua")

    def open_torrent(self, source, folder=None):
        if torrent.installed():
            TorrentPickDialog(self, source, folder)
        else:
            TorrentDialog(self, source)

    def open_add(self):
        text = "\n".join(self.quick.get().split())
        self.quick.delete(0, "end")
        AddDialog(self, text=text)

    def toggle_all(self):
        busy = [d for d in self.m.items if d.status in (ACTIVE, QUEUED)]
        for d in busy or [d for d in self.m.items if d.status in (PAUSED, FAILED)]:
            (self.m.pause if busy else self.m.resume)(d)
        self.refresh()

    def ask_remove(self, d):
        text = "File yang sudah selesai tetap ada di folder." if d.status == DONE \
            else "Bagian yang sudah terunduh juga akan dihapus."
        Confirm(self, "Hapus dari daftar?", f"{d.title[:120]}\n\n{text}", "Hapus",
                lambda: (self.m.remove(d), self.refresh()))

    def ask_clean(self):
        def go():
            for d in [d for d in self.m.items if d.status == DONE]:
                self.m.remove(d)
            self.refresh()
        Confirm(self, "Bersihkan yang selesai?", "Hanya daftarnya yang dibersihkan. File tetap ada di folder.",
                "Bersihkan", go)

    def open_file(self, d):
        if not os.path.exists(d.path):
            return self.toast("File ini sudah dipindahkan atau dihapus.")
        if d.scan == keamanan.THREAT:
            return self.warn_threat(d)
        if d.name.lower().endswith(".torrent") and torrent.installed() and os.path.isfile(d.path):
            return self.open_torrent(d.path)
        if os.path.isdir(d.path):
            return self.launch(d)
        if not keamanan.can_run(d.name):
            return self.launch(d)
        ext = d.name.rsplit(".", 1)[-1].lower()
        host = "torrent" if isinstance(d, torrent.Torrent) else \
            urllib.parse.urlsplit(d.url).hostname or "situs tidak dikenal"
        Confirm(self, "Buka file program?",
                f"{d.name[:120]}\n\nFile .{ext} bisa menjalankan program dan mengubah komputer Anda. Buka hanya kalau "
                f"Anda percaya sumbernya.\n\nDiunduh dari: {host[:80]}\n"
                f"Hasil pindai: {SCAN.get(d.scan, 'Belum dipindai')}",
                "Tetap buka", lambda: self.launch(d), safe=True)

    def launch(self, d):
        """Buka file. Hasil pindai diperiksa lagi karena bisa berubah selagi dialog terbuka."""
        if d.scan == keamanan.THREAT:
            return self.warn_threat(d)
        try:
            open_path(d.path)
        except OSError:                                    # dibatalkan di SmartScreen, atau tidak ada aplikasinya
            self.toast("File tidak jadi dibuka.")

    def warn_threat(self, d):
        def go():
            path = d.path
            self.m.remove(d, delete_file=True).join(5)
            self.toast("File tidak bisa dihapus. Tutup program yang memakainya, lalu hapus dari folder."
                       if os.path.exists(path) else "File berbahaya sudah dihapus.", 8)
            self.refresh()
        folder = os.path.isdir(d.path)
        Confirm(self, "Folder berisi file berbahaya" if folder else "File berbahaya",
                f"{d.name[:120]}\n\nMicrosoft Defender mendeteksi ancaman di {'folder' if folder else 'file'} ini"
                + (f": {d.threat[:100]}" if d.threat else "") + ".\n\nArtia tidak akan membukanya. Sebaiknya hapus "
                "sekarang." + (" Seluruh isi folder ini ikut terhapus." if folder else ""),
                "Hapus folder" if folder else "Hapus file", go)

    def popup(self, entries, x, y):
        menu = tk.Menu(self, tearoff=0, font=(FAMILY, 11), bg=pick(CARD), fg=pick(INK), relief="flat", bd=6,
                       activebackground=pick(SOFT), activeforeground=pick(INK), activeborderwidth=4)
        for e in entries:
            menu.add_separator() if e is None else menu.add_command(label="  " + e[0] + "  ", command=e[1])
        menu.tk_popup(x, y)

    def toast(self, text, seconds=5):
        if self.toast_job:
            self.after_cancel(self.toast_job)
        self.bubble_text.configure(text=text if len(text) < 90 else text[:88] + "…")
        self.bubble.place(relx=.58, rely=.97, anchor="s")
        self.bubble.lift()
        self.toast_job = self.after(int(seconds * 1000), self.bubble.place_forget)

    # ---------- papan klip ----------
    def _read_clip(self):
        try:
            return self.clipboard_get()[:20000]
        except (tk.TclError, UnicodeError):
            return ""

    def clipboard_links(self):
        return "\n".join(x for x in self._read_clip().split() if engine.valid_url(x))

    def copy(self, text, message="Link disalin"):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.last_clip = text
        self.toast(message)

    def _watch_clipboard(self):
        if not self.m.settings["clipboard"] or self.focus_displayof():
            return
        clip = self._read_clip()
        if clip == self.last_clip:
            return
        self.last_clip = clip
        if torrent.is_magnet(clip) and len(clip.split()) == 1 and torrent.installed() \
                and not any(isinstance(w, Dialog) for w in self.winfo_children()):
            return TorrentDialog(self, clip.strip())            # belum menghubungi siapa pun sampai diklik
        links = [x for x in clip.split() if engine.valid_url(x)
                 and (video.is_video_link(x)
                      or engine.category_of(x.split("?")[0].split("/")[-1]) not in ("Lainnya", "Gambar"))]
        if not links or any(isinstance(w, Dialog) for w in self.winfo_children()):
            return
        if len(links) == 1 and video.is_video_link(links[0]):
            VideoDialog(self, links[0])
        else:
            AddDialog(self, [{"url": u, "headers": {}} for u in links])

    # ---------- pembaruan berkala ----------
    def loop(self):
        try:
            while True:
                kind, x = self.inbox.get_nowait()
                if kind == "add":
                    self.from_browser(x)
                elif kind == "show":
                    self.to_front()
                elif kind == "threat":
                    self.refresh()
                    self.to_front()
                    self.warn_threat(x)
                elif kind == "call":
                    x()
                elif kind == "update":
                    self.update_ready(x)
                    self.toast(f"Versi {x['version']} siap. Dipasang otomatis saat aplikasi ditutup.", 8)
                else:
                    self.toast(f"Selesai: {x.name}")
                    self.bell()
                    self.flash()
        except queue.Empty:
            pass
        active = [d for d in self.m.items if d.status == ACTIVE]
        if self.ticks % 4 == 0:
            self._watch_clipboard()
            self.refresh()
        else:
            for d in active:
                if d.id in self.cards:
                    self.cards[d.id].lanes.draw(d, KIND[engine.category_of(d.title)])
        if active or self.ticks % 4 == 0:
            self.pool.draw(active)
        self.ticks += 1
        self.after(120, self.loop)

    def to_front(self):
        if self.state() in ("iconic", "withdrawn"):
            self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.after(500, lambda: self.attributes("-topmost", False))

    def from_browser(self, items):
        if not self.m.settings["extension_seen"]:
            self.m.apply_settings({"extension_seen": True})
            self.ext_btn.pack_forget()
        clips = [x for x in items if x.get("video")]
        if clips:
            self.to_front()
            return VideoDialog(self, clips[0]["url"], clips[0]["headers"])
        if not self.m.settings["auto_browser"]:
            self.to_front()
            return AddDialog(self, items)
        for x in items:
            self.m.add(x["url"], headers=x["headers"])
        self.toast("Unduhan dari browser dimulai")
        self.refresh()

    def flash(self):
        """Kedipkan ikon taskbar saat unduhan selesai dan jendela tidak sedang dilihat."""
        if os.name == "nt" and not self.focus_displayof():
            import ctypes
            ctypes.windll.user32.FlashWindow(ctypes.c_void_p(int(self.wm_frame(), 16)), True)

    def match(self, d, f):
        if f == "Semua":
            return True
        if f in ("Selesai", "Belum selesai"):
            return (d.status == DONE) == (f == "Selesai")
        return engine.category_of(d.title) == f

    def refresh(self):
        items = list(self.m.items)
        shown = [d for d in reversed(items) if self.match(d, self.filter)]
        shown.sort(key=lambda d: {ACTIVE: 0, QUEUED: 1, DONE: 3}.get(d.status, 2))   # yang berjalan di atas
        visible = shown[:self.limit]
        order = [d.id for d in visible] + [len(shown) > self.limit, any(d.status == DONE for d in shown)]
        if order != self.order:
            keep = {d.id for d in visible}
            for i in [i for i in self.cards if i not in keep]:
                self.cards.pop(i).destroy()
            for w in self.list.winfo_children():
                w.pack_forget()
            for d in visible:
                if d.id not in self.cards:
                    self.cards[d.id] = Card(self, self.list, d)
                self.cards[d.id].pack(fill="x", padx=(6, 8), pady=4)
            if order[-2]:
                self.next.pack(pady=8)
            if order[-1]:
                self.clean.pack(pady=8)
            self.order = order
        for d in visible:
            self.cards[d.id].update_card()
        if not shown:
            self.blank.configure(text="Belum ada unduhan.\nTempel link di atas untuk mulai mengunduh."
                                 if not items else f"Tidak ada unduhan di “{self.filter}”.")
            self.blank.pack(pady=60)
        else:
            self.blank.pack_forget()

        for f, (row, name, count) in self.side.items():
            on = f == self.filter
            state = (on, sum(self.match(d, f) for d in items) or "")
            if getattr(row, "state", None) != state:
                row.state = state
                row.configure(fg_color=CARD if on else "transparent")
                name.configure(font=F(14, on))
                count.configure(text=str(state[1]))

        active = [d for d in items if d.status == ACTIVE]
        waiting = sum(d.status == QUEUED for d in items)
        stopped = any(d.status in (PAUSED, FAILED) for d in items)
        limit = self.m.settings["speed_limit_kb"]
        if active:
            self._set(self.speed, size(sum(d.speed for d in active)) + "/detik")
            sub = f"{len(active)} berjalan" + (f", {waiting} menunggu" if waiting else "")
        else:
            self._set(self.speed, "Siap unduh")
            sub = f"{waiting} menunggu" if waiting else "Tidak ada yang berjalan"
        self._set(self.sub, sub + (f"\nDibatasi {size(limit * 1024)}/detik" if limit else ""))
        self._set(self.all, "Jeda semua" if active or waiting else "Lanjutkan semua")
        if active or waiting or stopped:
            if not self.all.winfo_manager():
                self.all.pack(side="bottom", anchor="w", pady=(0, 4))
        else:
            self.all.pack_forget()

    @staticmethod
    def _set(w, text):
        if w.cget("text") != text:
            w.configure(text=text)

    def quit_app(self):
        if any(d.status == ACTIVE and not d.resumable for d in self.m.items):
            return Confirm(self, "Tutup Artia Downloader?", "Ada unduhan yang tidak bisa dilanjutkan dan harus mulai dari "
                           "awal nanti.", "Tutup", self.shut)
        self.shut()

    def shut(self):
        """Tutup aplikasi. Pembaruan yang sudah siap dipasang diam-diam setelahnya."""
        self.stop.set()
        self.m.close()
        if self.m.settings["auto_update"]:
            pembaruan.install(relaunch=False)
        self.destroy()

    # ---------- pembaruan aplikasi ----------
    def background(self, work, then):
        """Jalankan work di thread lain, lalu then(hasil) di thread tampilan."""
        def run():
            try:
                got = work()
            except engine.Fatal as e:
                got = str(e)
            self.inbox.put(("call", lambda: then(got)))
        threading.Thread(target=run, daemon=True).start()

    def update_ready(self, d):
        self.update_btn.configure(text=f"Perbarui ke {d['version']}")
        if not self.update_btn.winfo_manager():
            self.update_btn.pack(side="bottom", pady=(0, 8))

    def update_now(self):
        if any(d.status == ACTIVE and not d.resumable for d in self.m.items):
            return Confirm(self, "Perbarui sekarang?", "Ada unduhan yang tidak bisa dilanjutkan dan harus mulai dari "
                           "awal lagi.", "Perbarui", self.do_update)
        self.do_update()

    def do_update(self):
        if not pembaruan.install(relaunch=True):
            return self.toast("Pembaruan gagal dibuka. Coba periksa pembaruan lagi.")
        self.stop.set()
        self.m.close(resume=True)
        self.destroy()

    @staticmethod
    def _extension_version():
        try:
            with open(os.path.join(APP_DIR, "extension", "manifest.json"), encoding="utf-8") as f:
                return json.load(f)["version"]
        except (OSError, ValueError, KeyError):
            return ""


def main():
    background = "--background" in sys.argv                    # dibuka oleh ekstensi browser
    inbox, connected = queue.Queue(), True
    # Pesan port dulu sebelum menyiapkan jendela, supaya Artia Downloader tidak pernah terbuka dua kali.
    try:
        bridge.start(lambda items: inbox.put(("add", items)), lambda: inbox.put(("show", None)))
    except OSError:
        if bridge.already_running(show=not background):
            return
        connected = False                                      # port dipakai program lain
    waiting = pembaruan.ready()
    if waiting and not background and connected and waiting.get("tries", 0) < 2 and engine.saved("auto_update") \
            and pembaruan.install(relaunch=True):              # belum sempat dipasang saat komputer dimatikan
        return
    App(background, inbox, connected).mainloop()


if __name__ == "__main__":
    main()
