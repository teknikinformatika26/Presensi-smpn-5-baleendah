# Sistem Presensi Mata Pelajaran SMP Negeri 5 Baleendah

Aplikasi web berbasis Flask dan MongoDB untuk membantu SMP Negeri 5 Baleendah mengelola jadwal Kegiatan Belajar Mengajar (KBM), presensi siswa per mata pelajaran, data siswa, serta laporan kehadiran. Aplikasi menyediakan akses terpisah untuk guru, wali kelas, dan admin dengan pembatasan berdasarkan peran, jadwal mengajar, kelas binaan, hari sekolah, dan shift.

## Identitas pengembang

- **Nama:** Intan Telaumbanua
- **NIP:** 301230016
- **Program studi:** Teknik Informatika

## Gambaran aplikasi

Guru menggunakan aplikasi untuk melihat jadwal mengajar dan mencatat kehadiran siswa pada sesi yang menjadi penugasannya. Wali kelas dapat memantau roster, jadwal, dan rekap kelas binaan. Admin mengelola akun dan data sekolah serta memantau laporan. Data kehadiran dapat direkap dan diekspor untuk mendukung administrasi sekolah. Aturan akses dan waktu presensi dijelaskan lebih lanjut pada bagian berikut.

## Fitur dan akses

- **Guru:** melihat jadwal mengajar pribadi; mengisi Hadir, Sakit, Izin, atau Alpa hanya untuk kelas, mata pelajaran, dan shift yang ditugaskan. Presensi dan koreksi tersedia sepanjang hari sekolah pada jam shift: PAGI 06.30–12.30 dan SIANG 12.30–17.00. Di luar jendela tersebut, halaman menjadi mode lihat saja.
- **Wali kelas:** melihat roster kelas binaan, jadwal kelas, dan rekap harian; presensi semua sesi kelas binaannya juga mengikuti jendela shift PAGI 06.30–12.30 atau SIANG 12.30–17.00 pada hari sekolah. File XLSX dan akses laporan dibatasi ke kelas binaannya.
- **Admin (Asep Kosasih):** melihat jadwal, data semua siswa, rekap semua kelas, mengelola akun/reset sandi, serta mendaftarkan guru baru dan daftar kelas yang boleh diakses. Guru baru hanya dapat mengisi presensi jika memiliki jadwal KBM aktif yang cocok; pendaftaran kelas tidak membuat atau mengubah jadwal. Admin tidak dapat mengisi presensi seolah-olah guru lain.
- Statistik dashboard membaca presensi aktual hari ini dan grafik dari minggu berjalan. Hari kerja mendatang tidak ditampilkan sebagai 0%.
- Waktu sekolah menggunakan `Asia/Jakarta`; akses jadwal dicek ulang di server untuk setiap penyimpanan, bukan hanya disembunyikan oleh tampilan. Tanggal sesi dan waktu submit/update presensi disimpan sebagai datetime tanpa timezone pada waktu lokal sekolah; timestamp audit/login disimpan sebagai datetime tanpa timezone UTC.

## Data resmi 2026/2027

Seeder memuat 31 akun guru, 19 kelas, 19 wali kelas, 726 entri roster dari file siswa, serta 599 slot jadwal dari PDF shift pagi/siang. Roster tiap kelas memiliki NIS dan nama siswa; NIS yang sama pada dua tab kelas tetap dicatat sebagai dua entri kelas dan tidak menyebabkan bentrok.

File data hasil normalisasi:

- `data/students_2026_2027.json`
- `data/kbm_schedule_2026_2027.json`

Jadwal memakai nama alias di PDF yang dihubungkan dengan nomor identitas guru resmi, termasuk `LIA` → Sri Mulyawati (kode 22), `AGNIA` → Agnia Sabila Kurniawan, `ISNA` → Isnaini Tri Fauziyah, `FAADZ` → Faadz Haqqi Al Mazhar, dan `FAHMI` → Ahmad Fahmi. Data akun login memakai nama dan nomor identitas pada `data/official_master.py`; alias jadwal bukan akun baru. Seeder memvalidasi pembagian shift/kelas, hari, slot waktu, mapel, dan identitas alias terhadap grid resmi sebelum menyimpan jadwal.


## Struktur template (semua HTML dalam satu folder)

Seluruh halaman HTML/Jinja2 berada langsung di `templates/` tanpa subfolder.
Dashboard dipisahkan menjadi `dashboard_admin.html`, `dashboard_guru.html`, dan
`dashboard_wali_kelas.html`. Halaman operasional menggunakan nama yang mudah
dikenali seperti `presensi.html`, `isi_presensi.html`, `rekap_presensi.html`,
`jadwal_pelajaran.html`, dan `data_siswa.html`.

- `templates/`: HTML dan Jinja2.
- `static/css/`: stylesheet.
- `static/js/`: JavaScript browser (jika digunakan).
- `blueprints/`: route dan form Flask.
- `services/`: aturan bisnis aplikasi.
- `data/`: data master dan seeder.

File `.env` tidak disertakan dalam ZIP distribusi. Buat salinannya dari
`.env.example` dan isi konfigurasi lokal sebelum menjalankan aplikasi.

## Persiapan dan menjalankan

Gunakan Python 3.10+ dan MongoDB.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Isi `.env` dengan `SECRET_KEY` acak unik dan URI/database MongoDB yang benar. Buat nilai baru dengan `python -c "import secrets; print(secrets.token_hex(32))"`; jangan memakai nilai contoh. Jika `SECRET_KEY` pernah dibagikan atau diduga terekspos, ganti dengan nilai acak baru lalu mulai ulang aplikasi. Rotasi ini akan mengakhiri sesi login yang sudah ada. `SCHOOL_TIMEZONE` default `Asia/Jakarta`. Jangan membagikan `.env`.

Siapkan data dan jalankan aplikasi:

```powershell
flask --app app:create_app seed-official-data
flask --app app:create_app run
```

Buka `http://127.0.0.1:5000`. Username guru adalah nama pada daftar resmi (spasi berlebih dan kapital tidak berpengaruh); password awal adalah NIP/NUPTK/NUPT tanpa labelnya. Setelah login pertama, pengguna wajib mengganti password sebelum membuka fitur lain. Password baru minimal 12 karakter, tidak boleh sama dengan NIP/NUPTK atau username, dan konfirmasi harus cocok. Reset oleh ADMIN juga mewajibkan pengguna mengganti password saat login berikutnya. Setelah password awal diganti, pengguna dapat memperbaruinya lagi dari halaman Profil. Jika lupa, hubungi ADMIN untuk reset. Asep Kosasih memiliki role `GURU` dan `ADMIN`, tetapi tidak mempunyai jadwal mengajar; pilih role `ADMIN` untuk menu administrasi dan monitoring. Role wali kelas hanya tersedia untuk 19 guru yang ditugaskan.

Perintah `flask run` hanya untuk pengembangan lokal. Untuk produksi Windows, gunakan Waitress melalui reverse proxy HTTPS:

```powershell
waitress-serve --listen=127.0.0.1:8080 --call app:create_app
```

Set `COOKIE_SECURE=true` dan aktifkan `PROXY_FIX_ENABLED=true` hanya jika deployment berada di belakang reverse proxy tepercaya; sesuaikan jumlah hop `PROXY_FIX_X_*` dengan topologi server. Jalankan satu proses Waitress; penulisan workbook diserialkan antar-thread di dalam proses tersebut.

Seeder aman dijalankan ulang: password dan role akun yang telah ada tidak ditimpa, serta guru dan penugasan kelas yang dibuat admin tetap dipertahankan. Roster dan jadwal resmi diperbarui berdasarkan identitas kelas/slot; entri resmi yang tidak lagi ada pada sumber ditandai nonaktif setelah proses pembaruan, bukan dihapus. Seeder juga mengganti index NIS tunggal lama dengan index roster per tahun ajaran/kelas/NIS agar data sumber yang memiliki NIS sama lintas kelas tetap dapat dipertahankan.

Foto profil disimpan sebagai Data URL Base64 pada dokumen pengguna di MongoDB. Gambar diproses agar ukuran Data URL tersimpan maksimal 300 KiB. Tidak diperlukan konfigurasi atau penyimpanan file foto di disk lokal. Saat membuat ZIP distribusi, jangan sertakan `.env`, `.venv/`, `venv/`, `__pycache__/`, `.pytest_cache/`, atau `instance/`. Folder `instance/` dapat berisi ekspor Excel. Sertakan `.env.example` sebagai templat, bukan konfigurasi rahasia.

## Alur presensi

1. Guru memilih **Presensi** untuk melihat jadwal pribadinya. Wali kelas melihat sesi pada kelas binaannya.
2. Daftar siswa dapat dilihat sebelum jendela shift dibuka. Pada hari sekolah, penyimpanan dan koreksi presensi hanya diizinkan pada jam shift PAGI 06.30–12.30 atau SIANG 12.30–17.00; setelah jendela berakhir, halaman beralih ke mode lihat saja. Server memvalidasi ulang waktu dan hak akses: guru hanya dapat mengisi mapel yang ditugaskan kepadanya, sedangkan wali kelas hanya dapat mengisi kelas binaannya.
3. Pengisi harus memberi tepat satu status kepada setiap siswa dalam roster aktif kelas tersebut; tombol **Hadir semua** mengisi H untuk seluruh siswa dan status tetap dapat diubah satu per satu. Mapel yang memiliki beberapa jam pelajaran pada kelas/hari/shift yang sama menggunakan satu sesi presensi, termasuk jam yang terpisah jeda. Koreksi dapat dilakukan selama jendela shift. Wali kelas dapat mengisi sesi apa pun di kelas binaannya selama jendela shift kelas tersebut.
4. Setiap penyimpanan atau koreksi memperbarui file XLSX per kelas di `instance/attendance_exports/`. Sheet rekap bulanan ditampilkan lebih dahulu dan mengikuti format lembar contoh: NO, NIS, NAMA SISWA, JK; judul bulan di atas tanggal kalender; serta H/S/I/A di bawah “Keterangan”. Tabel menyediakan minimal 40 baris siswa; baris cadangan yang tidak terisi disembunyikan, nilai status yang belum tercatat tetap kosong, dan jumlah laki-laki, perempuan, serta seluruh siswa dicantumkan di bagian bawah. Jika ada beberapa sesi pada satu tanggal, sel tanggal menampilkan semua kodenya (misalnya `H/S`); sheet detail per sesi tetap tersedia setelah sheet rekap dan mencatat waktu serta mata pelajarannya. XLSX rekap kelas menggunakan tata letak cetak mendatar. Tombol ekspor tersedia sebagai PDF untuk sesi, rekap tanggal, rekap bulanan kelas, dan rekap mata pelajaran.
5. Wali kelas dan admin melihat rekap serta dapat mengunduh CSV, PDF rekap tanggal/kelas, dan XLSX kelas; wali kelas tidak dapat membaca kelas lain.

Presensi akhir pekan, sesi di luar kelas binaan wali, sesi di luar jadwal mengajar guru, payload status tidak valid, dan perubahan di luar jendela koreksi akan ditolak.

## Pemeriksaan

```powershell
pytest -q
```

Tes berjalan dengan MongoDB tiruan dan mencakup login/data master, jumlah roster/jadwal, batas role/kelas/shift/waktu, penyimpanan status per siswa, serta jendela koreksi. Untuk penggunaan resmi, jalankan seeder dan verifikasi jadwal pada database sekolah sebelum hari KBM.

