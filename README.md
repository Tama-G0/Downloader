# Artia Downloader

Pengelola unduhan untuk Windows dengan ekstensi Chrome. Satu file diambil lewat beberapa koneksi sekaligus, bisa dijeda, dan dilanjutkan setelah aplikasi ditutup.

![Tampilan Artia Downloader](docs/tampilan.png)

## Fitur

- 1 sampai 32 koneksi per file, dengan percobaan ulang otomatis saat koneksi putus
- Unduhan Chrome ditangani otomatis, dan aplikasi terbuka sendiri kalau sedang tertutup
- Antrean, jadwal, dan batas kecepatan
- File dipisah otomatis ke folder Video, Musik, Dokumen, dan lainnya
- Link kedaluwarsa bisa diganti tanpa mengulang dari nol
- Mode terang dan gelap

## Memasang

1. Unduh dan jalankan [`rilis/Artia-Downloader-Setup.exe`](rilis/Artia-Downloader-Setup.exe). Python tidak diperlukan. Kalau muncul "Windows protected your PC", klik **More info**, lalu **Run anyway**. Peringatan ini muncul karena aplikasinya belum punya sertifikat penerbit.
2. Di aplikasi, klik **Pasang di Chrome** dan ikuti langkahnya: buka `chrome://extensions`, nyalakan **Developer mode**, klik **Load unpacked**, lalu pilih folder ekstensi yang ditunjukkan.

## Yang perlu diketahui

- Kecepatan hanya naik jika server membatasi kecepatan per koneksi. Batas paket internet tetap berlaku.
- Sebagian server tidak mendukung lanjut. Kartu unduhannya akan memberi tahu; jika dijeda, unduhan mulai dari awal.
- Cookie login dari browser hanya disimpan di memori, tidak ditulis ke disk.
- Jadwal hanya berjalan selama aplikasi terbuka dan komputer tidak tidur.
- Video streaming seperti YouTube atau Netflix tidak didukung, hanya file dengan link langsung.
- File dari formulir (POST) tetap diunduh oleh Chrome.

## Menjalankan dari kode

Perlu Python 3.10 atau lebih baru. Pustaka lain sudah ada di `vendor/`.

```
python artia.pyw
python test_engine.py
```

Di Windows, bisa juga klik dua kali `Jalankan Artia Downloader.bat`. Di Ubuntu/Debian, pasang dulu `python3-tk`.

## Membuat pemasang

Perlu PyInstaller, MinGW-w64 (`gcc`), dan NSIS (`makensis`). Jalankan dari folder utama di Windows:

```
set PYTHONPATH=vendor
gcc -O2 -s windows/artia-host.c -o windows/build/artia-host.exe
python -m PyInstaller --noconfirm --onedir --windowed --name "Artia Downloader" --icon artia.ico --paths vendor --collect-all customtkinter --collect-data certifi --hidden-import certifi --add-data "extension/icon128.png;extension" --add-data "fonts;fonts" --distpath windows/build artia.pyw
makensis windows/setup.nsi
```

Buat folder `windows/build` lebih dulu. Hasilnya `windows/Artia-Downloader-Setup.exe`.

## Isi repository

| Lokasi | Isi |
|---|---|
| `artia.pyw` | Tampilan aplikasi |
| `engine.py` | Mesin unduhan |
| `bridge.py` | Penghubung ke ekstensi, hanya bisa diakses dari komputer yang sama |
| `extension/` | Ekstensi Chrome |
| `windows/` | Pemasang dan program kecil yang membuka aplikasi dari Chrome |
| `test_engine.py` | Uji otomatis |
| `vendor/`, `fonts/` | Pustaka dan huruf pihak ketiga, beserta lisensinya |
| `rilis/` | Pemasang siap pakai |
