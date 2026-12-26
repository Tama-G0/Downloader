# Artia Downloader

**[Unduh Artia Downloader untuk Windows](https://github.com/Tama-G0/Downloader/releases/latest/download/Artia-Downloader-Setup.exe)**

Pengelola unduhan untuk Windows dengan ekstensi Chrome. Satu file diambil lewat beberapa koneksi sekaligus, bisa dijeda, dan dilanjutkan setelah aplikasi ditutup.

![Tampilan Artia Downloader](docs/tampilan.png)

## Fitur

- 1 sampai 32 koneksi per file, dengan percobaan ulang otomatis saat koneksi putus
- Unduhan Chrome ditangani otomatis, dan aplikasi terbuka sendiri kalau sedang tertutup
- Antrean, jadwal, dan batas kecepatan
- File dipisah otomatis ke folder Video, Musik, Dokumen, dan lainnya
- Link kedaluwarsa bisa diganti tanpa mengulang dari nol
- Video dari YouTube, TikTok, Instagram, Facebook, X, dan situs lain: MP4 dengan pilihan resolusi, atau MP3
- Torrent lewat modul tambahan yang bisa dipasang dan dihapus kapan saja: link magnet, file `.torrent`, dan pilihan file
- File yang selesai dipindai dengan Microsoft Defender, dan ada peringatan sebelum membuka file program
- Pembaruan otomatis tanpa memasang ulang
- Mode terang dan gelap

## Memasang

1. Unduh dan jalankan [`Artia-Downloader-Setup.exe`](https://github.com/Tama-G0/Downloader/releases/latest/download/Artia-Downloader-Setup.exe). Python tidak diperlukan. Kalau muncul "Windows protected your PC", klik **More info**, lalu **Run anyway**. Peringatan ini muncul karena aplikasinya belum punya sertifikat penerbit.
2. Di aplikasi, klik **Pasang di Chrome** dan ikuti langkahnya: buka `chrome://extensions`, nyalakan **Developer mode**, klik **Load unpacked**, lalu pilih folder ekstensi yang ditunjukkan.

## Yang perlu diketahui

- Kecepatan hanya naik jika server membatasi kecepatan per koneksi. Batas paket internet tetap berlaku.
- Sebagian server tidak mendukung lanjut. Kartu unduhannya akan memberi tahu; jika dijeda, unduhan mulai dari awal.
- Cookie login dari browser hanya disimpan di memori, tidak ditulis ke disk.
- Pemindaian memakai Microsoft Defender di Windows. Kalau antivirus lain yang aktif, kartunya bisa bertuliskan "Tidak bisa dipindai Defender". Hasil "tidak menemukan ancaman" bukan jaminan file pasti aman.
- File ditandai "berasal dari internet" seperti di Chrome, jadi SmartScreen dan Protected View di Office bisa muncul saat file dibuka. Hanya nama situsnya yang dicatat.
- Jadwal hanya berjalan selama aplikasi terbuka dan komputer tidak tidur.
- Playlist sekaligus, siaran langsung, dan video ber-DRM seperti Netflix tidak didukung.
- Kalau video tiba-tiba gagal, buka **Pengaturan**, lalu klik **Perbarui modul video**.
- Modul torrent (sekitar 5 MB) tidak ikut terpasang. Klik **Torrent** di kiri untuk memasang atau menghapusnya. Mesinnya, libtorrent, diambil dari PyPI dengan versi dan checksum yang dikunci di `torrent.py`, dan berjalan di proses terpisah yang mati sendiri saat tidak ada torrent.
- Selama torrent berjalan, alamat IP Anda terlihat oleh pengguna torrent lain dan Artia ikut mengunggah potongan file, paling cepat 256 KB per detik. Unggahan berhenti begitu unduhan selesai.
- Unduh hanya video milik sendiri atau yang diizinkan pemiliknya.
- File dari formulir (POST) tetap diunduh oleh Chrome.

## Menjalankan dari kode

Perlu Python 3.11 atau lebih baru. Pustaka lain sudah ada di `vendor/`. Untuk fitur video, pasang juga FFmpeg dan `pip install yt-dlp yt-dlp-ejs`.

```
python artia.pyw
python test_engine.py
python test_keamanan.py
python test_pembaruan.py
python test_torrent.py
```

Di Windows, bisa juga klik dua kali `Jalankan Artia Downloader.bat`. Di Ubuntu/Debian, pasang dulu `python3-tk`.

## Pembaruan otomatis

Aplikasi memeriksa [Releases](https://github.com/Tama-G0/Downloader/releases) 15 detik setelah dibuka, lalu setiap enam jam. Versi baru diunduh di latar belakang, dicocokkan dengan checksum SHA-256 dari GitHub, lalu dipasang saat aplikasi ditutup. Tombol **Perbarui** di aplikasi memasangnya saat itu juga. Fitur ini bisa dimatikan di **Pengaturan > Tentang dan pembaruan**.

## Merilis versi baru

1. Naikkan nomor di `versi.py`. Kalau folder `extension/` berubah, naikkan juga `version` di `extension/manifest.json`.
2. Unggah ke `main`.

GitHub Actions membuat pemasangnya, mengujinya di Windows, lalu menerbitkannya ke Releases. Untuk membuatnya sendiri di Windows, pasang PyInstaller, MinGW-w64, dan NSIS, lalu jalankan `python windows/buat.py`.

## Isi repository

| Lokasi | Isi |
|---|---|
| `artia.pyw` | Tampilan aplikasi |
| `engine.py` | Mesin unduhan |
| `video.py` | Unduhan video dan MP3, memakai yt-dlp dan FFmpeg |
| `torrent.py`, `torrent_proses.py` | Modul torrent: pasang, hapus, dan proses terpisah yang menjalankan libtorrent |
| `keamanan.py` | Pindai Defender, penanda dari internet, dan daftar jenis file program |
| `pembaruan.py`, `versi.py` | Pembaruan otomatis dan nomor versi |
| `bridge.py` | Penghubung ke ekstensi, hanya bisa diakses dari komputer yang sama |
| `extension/` | Ekstensi Chrome |
| `windows/` | Pemasang dan program kecil yang membuka aplikasi dari Chrome |
| `test_engine.py`, `test_keamanan.py`, `test_pembaruan.py`, `test_torrent.py`, `windows/uji.py` | Uji otomatis |
| `vendor/`, `fonts/` | Pustaka dan huruf pihak ketiga, beserta lisensinya |
| `.github/workflows/rilis.yml` | Pembuatan, pengujian, dan penerbitan rilis |

## Lisensi

© 2026 Artia Corp. Semua hak dilindungi. Aplikasi ini gratis dipakai, tetapi tidak boleh dijual atau disebarkan dalam bentuk yang diubah tanpa izin tertulis. Ketentuan lengkapnya ada di [LICENSE.txt](LICENSE.txt), dan komponen pihak ketiga tercantum di [PIHAK-KETIGA.txt](PIHAK-KETIGA.txt).
