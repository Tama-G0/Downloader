"""Proses terpisah yang menjalankan libtorrent, dipanggil oleh torrent.py.

Dipisah supaya modulnya bisa dihapus tanpa menutup aplikasi, dan supaya gangguan di sini tidak ikut
menjatuhkan aplikasi. Perintah dan kabar dikirim sebagai JSON, satu per baris, lewat stdin dan stdout.
Proses ini berhenti sendiri begitu stdin ditutup.
"""
import json
import os
import queue
import sys
import threading
import time

UPLOAD_KB = 256                        # batas unggah selama mengunduh, supaya internet tetap lancar
SAVE_EVERY = 30
DHT = "dht.libtorrent.org:25401,router.bittorrent.com:6881,router.utorrent.com:6881,dht.transmissionbt.com:6881"


class Job:
    def __init__(self, cmd, handle):
        self.id, self.cmd, self.handle = cmd["id"], cmd, handle
        self.reading = cmd["cmd"] == "baca"
        self.end = None                # kabar yang dikirim setelah data lanjutan tersimpan
        self.saved = time.monotonic()


class Core:
    def __init__(self, lt, send):
        self.lt, self.send, self.jobs = lt, send, {}
        c = lt.alert.category_t
        self.s = lt.session({
            "alert_mask": c.error_notification | c.status_notification | c.storage_notification,
            "listen_interfaces": "0.0.0.0:0,[::]:0",
            # Jangan mengubah pengaturan router dan jangan mengumumkan diri di jaringan lokal.
            "enable_upnp": False, "enable_natpmp": False, "enable_lsd": False,
            "enable_dht": True, "dht_bootstrap_nodes": DHT,
            "upload_rate_limit": UPLOAD_KB * 1024, "connections_limit": 200})
        same = lt.ip_filter()                              # batas kecepatan berlaku juga di jaringan lokal
        for first, last in (("0.0.0.0", "255.255.255.255"), ("::", "ffff:" * 7 + "ffff")):
            same.add_rule(first, last, 1 << lt.session.global_peer_class_id)
        self.s.set_peer_class_filter(same)

    # ---------- perintah ----------
    def run(self, cmd):
        name = cmd["cmd"]
        if name == "batas":
            return self.s.apply_settings({"download_rate_limit": int(cmd["rate"])})
        if name == "henti":
            job = self.jobs.get(cmd["id"])
            if not job:
                return self.send(id=cmd["id"], event="berhenti")
            return self.finish(job, "berhenti")
        try:
            self.read(cmd) if name == "baca" else self.start(cmd)
        except (RuntimeError, OSError, ValueError) as e:
            text = str(e)
            if "already exists" in text or "duplicate" in text:
                text = "Torrent ini sudah sedang diunduh."
            elif name == "baca":
                text = "Link magnet atau file .torrent ini tidak valid."
            self.send(id=cmd["id"], event="galat", text=text)

    def flags(self, extra=0):
        f = self.lt.torrent_flags
        return (f.default_flags | f.duplicate_is_error | extra) & ~(f.auto_managed | f.paused)

    def read(self, cmd):
        """Baca daftar isi. Link magnet harus menanyakannya dulu ke pengguna lain."""
        src = cmd["source"]
        p = self.lt.parse_magnet_uri(src) if src[:7].lower() == "magnet:" else self.lt.load_torrent_file(src)
        if p.ti:
            return self.describe(cmd, p)
        p.save_path = os.path.dirname(cmd["out"])
        p.flags = self.flags(self.lt.torrent_flags.default_dont_download)
        self.jobs[cmd["id"]] = Job(cmd, self.s.add_torrent(p))

    def describe(self, cmd, p):
        p.save_path = ""
        p.file_priorities = []
        fs, ff = p.ti.files(), self.lt.file_flags_t
        skip = ff.flag_pad_file | ff.flag_symlink          # pengisi kosong dan pintasan tidak pernah diunduh
        files = [[i, fs.file_path(i).replace("\\", "/"), fs.file_size(i)]
                 for i in range(fs.num_files()) if not fs.file_flags(i) & skip]
        write(cmd["out"], self.lt.write_resume_data_buf(p))
        self.send(id=cmd["id"], event="isi", name=p.ti.name(), files=files, magnet=self.lt.make_magnet_uri(p))

    def start(self, cmd):
        with open(cmd["resume"], "rb") as f:
            p = self.lt.read_resume_data(f.read())
        chosen = set(cmd["files"])
        p.file_priorities = [4 if i in chosen else 0 for i in range(p.ti.files().num_files())]
        p.piece_priorities = []                            # dari pembacaan magnet isinya nol semua
        p.save_path = cmd["save"]
        p.flags = self.flags()
        self.jobs[cmd["id"]] = Job(cmd, self.s.add_torrent(p))

    # ---------- detak ----------
    def finish(self, job, event):
        """Simpan data lanjutan dan tulis semua potongan ke disk, baru lepaskan torrentnya."""
        if job.end:
            return
        job.end = event
        if job.reading:
            return self.drop(job)
        f = self.lt.save_resume_flags_t
        job.handle.save_resume_data(f.flush_disk_cache | f.save_info_dict)

    def drop(self, job, **more):
        self.jobs.pop(job.id, None)
        self.s.remove_torrent(job.handle)                  # sejak ini tidak ada lagi yang diunggah
        self.send(id=job.id, event=job.end, **more)

    def alerts(self):
        lt = self.lt
        for a in self.s.pop_alerts():
            job = next((j for j in self.jobs.values() if j.handle == getattr(a, "handle", None)), None)
            if not job:
                continue
            if isinstance(a, lt.metadata_received_alert) and job.reading:
                job.handle.save_resume_data(lt.save_resume_flags_t.save_info_dict)
            elif isinstance(a, lt.save_resume_data_alert):
                if job.reading:
                    self.jobs.pop(job.id)
                    self.s.remove_torrent(job.handle)
                    self.describe(job.cmd, a.params)
                    continue
                write(job.cmd["out"], lt.write_resume_data_buf(a.params))
                if job.end:
                    self.drop(job)
            elif isinstance(a, lt.save_resume_data_failed_alert) and job.end:
                self.drop(job)
            elif isinstance(a, (lt.torrent_error_alert, lt.file_error_alert)) and not job.end:
                job.end = "galat"
                self.drop(job, text="Gagal menulis file: " + a.error.message())

    def tick(self):
        for job in list(self.jobs.values()):
            if job.reading or job.end:
                continue
            st = job.handle.status()
            states = self.lt.torrent_status
            checking = st.state in (states.checking_files, states.checking_resume_data)
            self.send(id=job.id, event="maju", done=st.total_wanted_done, total=st.total_wanted,
                      peers=st.num_peers, rate=st.download_payload_rate, checking=checking)
            if st.state in (states.finished, states.seeding):
                self.finish(job, "selesai")
            elif time.monotonic() - job.saved > SAVE_EVERY:
                job.saved = time.monotonic()
                f = self.lt.save_resume_flags_t
                job.handle.save_resume_data(f.only_if_modified | f.save_info_dict)


def write(path, data):
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def main(folder):
    inp, out = os.fdopen(0, "rb"), os.fdopen(1, "wb")

    def send(**msg):
        try:
            out.write(json.dumps(msg).encode() + b"\n")
            out.flush()
        except OSError:
            pass                                           # aplikasi sudah tertutup; stdin juga akan habis

    if os.name == "nt":
        import ctypes
        dll = os.path.join(getattr(sys, "_MEIPASS", ""), "msvcp140.dll")
        if os.path.exists(dll):                            # tidak semua Windows punya pustaka ini
            ctypes.WinDLL(dll)
    sys.path.insert(0, folder)
    try:
        import libtorrent
        core = Core(libtorrent, send)
    except Exception as e:
        send(event="rusak", text=f"{type(e).__name__}: {e}"[:300])
        return 1
    send(event="siap", version=libtorrent.version)

    cmds = queue.Queue()

    def listen():
        for line in inp:
            cmds.put(json.loads(line))
        cmds.put(None)
    threading.Thread(target=listen, daemon=True).start()

    beat = 0
    while True:
        try:
            cmd = cmds.get(timeout=.1)
            if cmd is None:
                break
            core.run(cmd)
        except queue.Empty:
            pass
        core.alerts()
        if time.monotonic() - beat >= .4:
            beat = time.monotonic()
            core.tick()
    for job in list(core.jobs.values()):
        core.finish(job, "berhenti")
    end = time.monotonic() + 5
    while core.jobs and time.monotonic() < end:
        core.alerts()
        time.sleep(.02)
    os._exit(0)                                            # jangan menunggu server pelacak yang lambat


if __name__ == "__main__":
    sys.exit(main(sys.argv[-1]))
