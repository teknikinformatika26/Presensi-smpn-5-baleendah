# Kalender Pendidikan 2026/2027

Isi `academic_calendar_2026_2027.json` berdasarkan kalender pendidikan resmi
sekolah. Daftar libur sengaja dikosongkan sampai pemilik aplikasi memasukkan
tanggal yang telah dikonfirmasi; jangan menambahkan tanggal perkiraan.

Tambahkan satu objek untuk setiap hari libur pada array `holidays` dengan format:

```json
{
  "date": "YYYY-MM-DD",
  "name": "Nama libur sesuai kalender resmi",
  "type": "nasional"
}
```

Nilai `type` yang diterima adalah `nasional`, `cuti_bersama`, atau `sekolah`.
Simpan tanggal dalam format ISO `YYYY-MM-DD` dan pertahankan nilai
`academic_year` sebagai `2026/2027`.
