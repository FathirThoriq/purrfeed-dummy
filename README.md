# PURR-FEED — Website + Sistem Cerdas Pet Feeder

Purwarupa lokal smart pet feeder untuk kucing dan anjing. **ESP32-CAM memotret otomatis tiap ±9 detik**
(`INTERVAL_MS` di sketch; polling dashboard tiap 2 detik) dan mengirim ke `POST /api/predict`; server
mengklasifikasikan dengan **rembg (segmentasi) + MobileNetV2 (ekstraksi fitur) + SVM RBF**, memutuskan **BERI PAKAN** atau **TAHAN**,
lalu mengurangi stok tabung. Tab upload di dashboard memakai endpoint dan model yang sama (hanya `source`-nya
berbeda). Alat asli cukup memanggil endpoint yang sama.

Dashboard mulai **kosong**: tidak ada data contoh. Riwayat, statistik, dan grafik terisi hanya dari klasifikasi
sungguhan (ESP32-CAM atau Upload). Stok tabung tetap simulasi (porsi ±30 g dengan derau, bukan load cell).
Model dilatih terpisah di Google Colab; repo ini hanya memuat hasilnya (`models/`).

## Arsitektur

```text
 Browser / ESP32-CAM / Postman
              │ HTTP
              ▼
 ┌────────────────────── Flask (app.py) ──────────────────────┐
 │ routes.py   halaman web + endpoint /api/*                  │
 │ models.py   memuat model sekali saat start                 │
 │   └ features.py  rembg + MobileNetV2 → vektor 1280 fitur   │
 │   └ SVM RBF (scikit-learn) → probabilitas kelas           │
 │ decision.py keputusan BERI PAKAN / TAHAN (ambang τ)        │
 │ feeder.py   simulasi tabung, prakiraan habis, notifikasi,  │
 │             statistik, riwayat, export                    │
 │ assistant.py Purr Assistant (jawaban dari data DB)        │
 │ db.py       SQLite: alat & log kejadian                    │
 └─────────────────────────────────────────────────────────────┘
```

Alur satu foto:

```text
foto (esp32cam/upload/webcam) → rembg (potong objek, latar abu-abu) → MobileNetV2 (1280 fitur)
     → StandardScaler → SVM RBF (kalibrasi sigmoid) → p(kucing / anjing / other)
     → label = target & p ≥ τ (0,9) ? BERI PAKAN : TAHAN
     → stok berkurang ±30 g, kejadian dicatat → dashboard
```

## Struktur folder

```
purrfeed-dummy/
├── app.py                    titik masuk: python app.py
├── requirements.txt
├── purrfeed/                 paket aplikasi
│   ├── __init__.py           create_app(): konfigurasi, database, model, blueprint
│   ├── config.py             path, kapasitas tabung, porsi, ID alat terdaftar, API pribadi
│   ├── features.py           FeatureExtractor (rembg + MobileNetV2) + load_rgb (orientasi EXIF)
│   ├── models.py             ModelRegistry: satu model per mode (kucing / anjing)
│   ├── decision.py           aturan keputusan dan format persen
│   ├── feeder.py             tabung, stok, statistik, grafik, riwayat, saran, export
│   ├── assistant.py          Purr Assistant: jawaban berbasis data (tanpa LLM, tanpa angka karangan)
│   ├── db.py                 skema SQLite, query
│   ├── routes.py             halaman dan endpoint API
│   └── static/               index.html (masuk), dashboard.html/.js, style.css, theme.js,
│                             vendor/lucide.min.js, fonts/ (self-host), mascot-sprite.svg, favicon.svg
├── models/                   hasil training: kucing.joblib, anjing.joblib (lihat models/README.md)
├── persona.md                gaya bicara Purr Assistant
├── .env.example              contoh konfigurasi API pribadi
└── instance/feeder.db        dibuat otomatis saat server pertama jalan
```

## Persiapan

Python 3.12 (TensorFlow belum mendukung 3.14). Dari folder proyek:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Ekstraksi fitur memakai TensorFlow (MobileNetV2) dan rembg (segmentasi), sama dengan notebook training. Semuanya CPU,
tidak perlu GPU. Bobot MobileNetV2 dan model segmentasi (`~/.u2net/isnet-general-use.onnx`) diunduh otomatis saat
pertama dijalankan.

## Menjalankan

```bash
python app.py
```

Buka http://127.0.0.1:5000, masukkan ID alat, pilih **Kucing** atau **Anjing**, lalu:

- **ESP32-CAM** (tab bawaan): hasil kamera tampil otomatis tiap ada frame baru (`POST /api/predict`
  dengan `source=esp32cam`, polling `/api/latest` tiap 2 detik);
- **Upload Gambar**: pilih file lalu **Klasifikasi Gambar** (endpoint sama, `source=upload`).

| ID alat | Hewan awal |
|---|---|
| `FEED-0001` | kucing |
| `FEED-0002` | anjing |
| `FEED-0003` | kucing |

Semua ID mulai dengan tabung penuh (2.000 g) dan tanpa riwayat. Hewan dipilih ulang tiap masuk.

Saat **Masuk Dashboard**:

- ID yang belum ada di database langsung didaftarkan dan boleh masuk tanpa password;
- ID yang sudah ada memunculkan jendela password. Password dicek ke database sebelum masuk;
- ID lama yang belum punya password (mis. data seed) meminta password dibuat saat login pertama.
  Password disimpan sebagai hash (Werkzeug), bukan teks biasa.

Kode `PF-XXXXX` dari halaman setup ESP32-CAM (`~/Arduino/purrfeed_provisioning`) juga bisa dipakai login:
server mendaftarkannya otomatis bila belum ada. Format: `PF-` + 5 karakter dari
`23456789ABCDEFGHJKLMNPQRSTUVWXYZ`.

Variabel lingkungan opsional: `PORT` (default 5000), `HOST` (default 127.0.0.1; pakai `0.0.0.0` agar bisa
diakses perangkat lain di Wi-Fi yang sama), `PURRFEED_DB`, `PURRFEED_MODEL_DIR`.

Reset semua data: matikan server, hapus `instance/feeder.db`, nyalakan lagi (ID alat dibuat ulang, riwayat kosong).

## Model hasil training

Training dilakukan di Google Colab. Repo web ini hanya **memuat** hasilnya dari `models/`:

| File | Untuk |
|---|---|
| `models/kucing.joblib` | alat mode Kucing |
| `models/anjing.joblib` | alat mode Anjing |

Model yang terpasang: MobileNetV2 (ImageNet, beku) + SVM RBF (C=10, gamma=1e-4), 3 kelas (`anjing`, `kucing`, `other`),
dikalibrasi sigmoid, τ = 0,9. Kedua file berisi classifier yang sama; yang beda hanya `target`.

Cara memasang model baru:

1. Latih di Colab dengan fitur yang sama (segmentasi rembg `isnet-general-use`, crop persegi di latar abu-abu 127,
   224x224, JPEG, `preprocess_input` MobileNetV2).
2. Simpan sebagai `models/<hewan>.joblib` (format di `models/README.md`) dengan scikit-learn versi sama dengan `.venv`.
3. Restart server, lalu buka `/api/health`. Hewan harus ada di `model_siap`. Bila ditolak, alasannya ada di
   `model_ditolak` dan tampil sebagai notifikasi di dashboard.

Server memeriksa isi file saat dimuat: kunci wajib (`classifier`, `target`, `tau`, `algorithm`), `feature_version`
harus sama dengan `purrfeed/features.py`, jumlah fitur 1280, `target` sama dengan nama file. Model yang tidak
cocok ditolak, bukan dipakai dengan prediksi yang diam-diam salah.

Ubah backbone atau preprocessing di `purrfeed/features.py` berarti naikkan `FEATURE_VERSION`, lalu latih ulang model.

## Aturan keputusan

| Kondisi | Keputusan | Alasan (`alasan`) |
|---|---|---|
| label ≠ target mode (mis. `other`) | TAHAN | `terdeteksi other, bukan target (kucing)` |
| label = target, keyakinan < τ | TAHAN | `keyakinan 54,2% < τ 0,90` |
| label = target, keyakinan ≥ τ, stok cukup | BERI PAKAN | `keyakinan 99,9% ≥ τ 0,90` |
| BERI PAKAN tetapi stok < satu porsi | TAHAN | `stok pakan habis` |

τ = 0,9 disimpan di dalam model (kunci `tau` pada file `.joblib`). Keyakinan ≥ 99,95% ditampilkan sebagai "> 99,9%".

## Simulasi alat

| Parameter (`purrfeed/config.py`) | Nilai |
|---|---|
| Kapasitas tabung | 2.000 g |
| Porsi | 30 g ± 2 g (meniru ketidaktelitian load cell) |
| Prakiraan habis | sisa ÷ rata-rata pakan harian 7 hari terakhir (hari tanpa pakan diabaikan; minimal 3 hari data) |
| Notifikasi | ≤ 3 hari: `peringatan` · ≤ 1 hari: `mendesak` · stok < 10%: `mendesak` · < 3 hari data & stok < 20%: `peringatan` |

## Endpoint API

Semua balasan berupa JSON. Error selalu berbentuk `{"error": "pesan"}` dengan kode HTTP yang sesuai.

| Metode | Endpoint | Fungsi |
|---|---|---|
| GET | `/api/health` | status server dan model yang siap |
| POST | `/api/devices/claim` | daftarkan ID alat dan pilih hewan |
| POST | `/api/devices/settings` | ubah password dan mode hewan dari halaman pengaturan |
| GET | `/api/dashboard?code=…` | semua data dashboard satu alat |
| POST | `/api/predict` | klasifikasi foto + keputusan pakan (`source`: `esp32cam`/`upload`/`webcam`) |
| GET | `/api/latest`, `/api/latest.jpg` | frame + hasil terakhir ESP32-CAM (polling dashboard) |
| POST | `/api/refill` | isi ulang tabung sampai penuh |
| POST | `/api/chat` | Purr Assistant (jawaban dari data alat, hanya membaca) |
| GET | `/api/proaktif?code=…` | pesan yang Purr sampaikan sendiri (badge merah) |
| GET | `/api/export?code=…&format=csv\|xlsx` | unduh riwayat 7 hari terakhir |
| GET | `/`, `/dashboard` | halaman web |

### GET /api/health

```bash
curl http://127.0.0.1:5000/api/health
```

```json
{"status": "ok", "model_siap": ["kucing", "anjing"], "model": {"kucing": {"algoritma": "...", "tau": 0.9, "dilatih": "2026-11-01T22:34:43"}},
 "model_ditolak": {}}
```

### POST /api/devices/claim

Body JSON: `code` (wajib, tidak peka huruf besar/kecil), `mode` (`kucing` | `anjing`, default `kucing`),
`password` (wajib bila ID sudah terdaftar dan sudah punya password).

```bash
curl -X POST http://127.0.0.1:5000/api/devices/claim \
     -H "Content-Type: application/json" -d '{"code": "FEED-0001", "mode": "kucing", "password": "rahasia"}'
```

ID baru langsung dibuat tanpa password dan boleh masuk. ID yang sudah ada membalas HTTP 401 dengan
`password_required: true`; kirim ulang dengan `password`. ID lama tanpa password memakai password
yang dikirim sebagai password pertamanya.

```json
{"device": {"code": "FEED-0001", "mode": "kucing", "kapasitas_g": 2000.0, "sisa_g": 1306.4,
            "porsi_g": 30.0, "model_tersedia": true}}
```

| Kode | Kapan |
|---|---|
| 400 | `mode` bukan `kucing` / `anjing`, atau password lebih dari 128 karakter |
| 401 | password diperlukan atau password salah (`password_required: true`) |

### POST /api/devices/settings

Body JSON: `code`, `mode` (`kucing` | `anjing`), `old_password` (wajib bila mengganti password
pada alat yang sudah punya password), `new_password` (opsional; bila kosong password tidak diubah).

```bash
curl -X POST http://127.0.0.1:5000/api/devices/settings \
     -H "Content-Type: application/json" \
     -d '{"code": "FEED-0001", "mode": "anjing", "old_password": "rahasia", "new_password": "baru123"}'
```

| Kode | Kapan |
|---|---|
| 400 | mode tidak valid, password lama kosong, atau password baru lebih dari 128 karakter |
| 401 | password lama salah |
| 404 | kode alat tidak ditemukan |

### POST /api/predict

Body `multipart/form-data`:

| Field | Wajib | Keterangan |
|---|---|---|
| `file` | ya | gambar JPG/PNG/WebP, maks 8 MB |
| `code` | tidak | ID alat; bila ada, stok dikurangi dan kejadian dicatat |
| `mode` | tidak | `kucing` / `anjing`; default mode alat, atau `kucing` |
| `source` | tidak | `esp32cam` (default, mengisi `/api/latest`), `upload`, atau `webcam` |

```bash
curl -X POST http://127.0.0.1:5000/api/predict \
     -F "file=@foto_kucing.jpg" -F "code=FEED-0001"
```

```json
{
  "label": "kucing",
  "confidence": 0.9994,
  "probabilitas": {"anjing": 0.0004, "kucing": 0.9994, "other": 0.0002},
  "keputusan": "BERI PAKAN",
  "alasan": "keyakinan 99,9% ≥ τ 0,90",
  "pakan_keluar_g": 29.1,
  "stok": {"sisa_g": 1277.3, "kapasitas_g": 2000.0, "persen": 63.9, "rata_harian_g": 99.1,
           "perkiraan_habis_hari": 12.9, "perkiraan_habis_tanggal": "2026-11-13", "hari_data": 7},
  "waktu_ms": 88.3,
  "model": "SVM RBF",
  "mode": "kucing",
  "tau": 0.9,
  "kode": "FEED-0001",
  "simulasi": true
}
```

Tanpa `code`, hanya klasifikasi: `pakan_keluar_g` = 0 dan `stok` = `null`.

| Kode | Kapan |
|---|---|
| 400 | `file` tidak ada, file bukan gambar, atau `mode` tidak dikenal |
| 404 | `code` diisi tetapi tidak ditemukan |
| 409 | model untuk hewan tersebut belum ada atau ditolak |
| 413 | file lebih dari 8 MB |

Di Postman: *Body* → *form-data* → key `file` bertipe *File*, key `code` bertipe *Text*.

### GET /api/dashboard?code=FEED-0001

```json
{
  "device": {"code": "FEED-0001", "mode": "kucing", "kapasitas_g": 2000.0, "sisa_g": 1277.3,
             "porsi_g": 30.0, "model_tersedia": true},
  "stok": {"sisa_g": 1277.3, "kapasitas_g": 2000.0, "persen": 63.9, "rata_harian_g": 99.1,
           "perkiraan_habis_hari": 12.9, "perkiraan_habis_tanggal": "2026-11-13", "hari_data": 7},
  "hari_ini": {"pakan_g": 29.1, "beri": 1, "tahan": 1},
  "notifikasi": [],
  "grafik": [{"tanggal": "2026-10-26", "pakan_g": 91.2, "beri": 3, "tahan": 0}, "… 7 hari …"],
  "riwayat": [{"ts": "2026-11-01 22:21:39", "jenis": "tahan", "gram": 0.0, "label": "other",
               "confidence": 1.0, "thumb": "data:image/jpeg;base64,…"}, "… maks 20 …"],
  "simulasi": true
}
```

`jenis` riwayat: `beri`, `tahan`, `isi_ulang` (`buang` disiapkan untuk laporan sisa dari alat asli). `sumber`: `esp32cam`,
`upload`, `webcam`, `sistem`. `notifikasi[].level`: `peringatan`, `mendesak`.
Kode 404 bila alat tidak ditemukan.

### POST /api/refill

```bash
curl -X POST http://127.0.0.1:5000/api/refill \
     -H "Content-Type: application/json" -d '{"code": "FEED-0001"}'
```

```json
{"ditambahkan_g": 722.7, "stok": {"sisa_g": 2000.0, "persen": 100.0, "perkiraan_habis_hari": 20.2, "…": "…"}}
```

Kode 404 bila alat tidak ditemukan.

## Purr Assistant: DeepSeek Flash dan analisis data

Provider default adalah DeepSeek, model `deepseek-flash`, base URL `https://api.deepseek.com`.
Klien memakai Chat Completions dengan native tool calling dan thinking dimatikan sesuai contoh
non-thinking pada dokumentasi resmi DeepSeek (API Guides → Tool Calls). Tidak perlu SDK tambahan.
Tanpa `DEEPSEEK_API_KEY`, chat tetap memakai jawaban aturan, bukan mencoba key provider lama.

Untuk pemasangan baru, salin `.env.example` ke `.env` dan isi `DEEPSEEK_API_KEY` secara lokal.
Jika `.env` sudah ada, **jangan ditimpa**: tambahkan `PURRFEED_LLM_PROVIDER=deepseek`,
`DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL=deepseek-flash`, dan `DEEPSEEK_BASE_URL=https://api.deepseek.com`.
Restart server setelah perubahan konfigurasi; `.env` dibaca saat startup dan tidak ikut git.
URL, model, key, dan header `PURRFEED_LLM_*` lama diabaikan saat provider DeepSeek dipilih,
agar key lama tidak terkirim ke provider baru. Jangan kirim API key lewat chat.

Untuk provider kompatibel OpenAI lain, pilih `PURRFEED_LLM_PROVIDER=openai-compatible` lalu isi
`PURRFEED_LLM_URL`, `PURRFEED_LLM_MODEL`, dan `PURRFEED_LLM_KEY`. Provider tersebut harus mendukung
native tool calling; jika tidak, analisis akan beralih ke jawaban aturan. Header tambahan tetap
didukung melalui `PURRFEED_LLM_HEADERS`. `PURRFEED_LLM_SYSTEM_AS_USER=1` hanya untuk gateway lama;
DeepSeek selalu memakai role system asli.

Opsional: `PURRFEED_LLM_TEMPERATURE` (0,4), `PURRFEED_LLM_MAX_TOKENS` (1600),
`PURRFEED_LLM_TIMEOUT` (20 detik per request), `PURRFEED_LLM_TOTAL_TIMEOUT` (60 detik satu chat),
`PURRFEED_PERSONA` (path file persona).

Pertanyaan yang didukung antara lain:
- “Berapa kali pakan tercatat keluar kemarin malam?”
- “Bandingkan pakan minggu ini dengan minggu lalu.”
- “Tampilkan kejadian ditahan pada tanggal tertentu.”
- “Kenapa pakan tidak keluar? Apa yang perlu diperiksa?”

LLM memilih fungsi baca data, bukan menulis SQL. `query_history` menerima tanggal awal/akhir
inklusif, filter waktu (pagi/siang/sore/malam), jenis kejadian, dan batas rincian maksimal 30.
Agregat dihitung backend dari seluruh catatan yang cocok, bukan hanya rincian yang ditampilkan.
`compare_periods` membandingkan dua rentang dengan selisih yang dihitung backend. Maksimal 92 hari
per rentang; tanggal masa depan dan parameter tidak dikenal ditolak. Semua query dibatasi ke alat
dan mode hewan aktif. Waktu mengikuti jam lokal server, bukan asumsi zona waktu browser.
Filter malam mencakup 00:00–04:59 dan 19:00–23:59 pada tanggal yang dipilih, bukan otomatis malam
hingga pagi tanggal berikutnya. Periode ambigu perlu diperjelas dalam percakapan.

`diagnose_feeder` membaca stok tercatat, klasifikasi/kejadian ditahan terbaru, dan umur kiriman
ESP32-CAM yang diamati server. Kamera yang belum teramati setelah restart berstatus tidak diketahui,
bukan otomatis rusak. Confidence rendah tidak cukup membuktikan alasan keputusan historis karena
ambang/alasan historis belum disimpan. Berat keluar dan stok adalah pencatatan/simulasi aplikasi;
tidak ada konfirmasi fisik servo atau bukti pakan dimakan. Catatan kosong bukan bukti telemetri lengkap.

| File | Fungsi |
|---|---|
| `persona.md` | gaya bicara, cakupan, larangan. Dibaca ulang tiap pesan: edit, simpan, langsung berlaku |
| `purrfeed/insights.py` | "belajar dari data": menghitung pola dari riwayat 7 hari (terbuang per waktu makan, confidence per sumber, tren pakan, hewan sasaran ditahan) + saran otomatis, dikirim ke LLM sebagai blok `DATA ALAT` |
| `purrfeed/assistant_tools.py` | fungsi baca riwayat, perbandingan periode, diagnosis berbasis bukti; validasi argumen dan query terparameterisasi |
| `purrfeed/assistant.py` | orkestrasi percakapan, maksimal 3 putaran / 6 pemanggilan fungsi, bukti backend pada respons |
| `purrfeed/llm.py` | klien API dan native tool calls, parsing JSON `{"teks"}`, pembersih keluaran |

Purr hanya **membaca**: menjelaskan data dan memberi saran, tidak menggerakkan servo. Permintaan seperti
"buang sisa pakan" dijawab bahwa Purr hanya bisa memberi saran.

Pengaman:
- Angka disediakan oleh `DATA ALAT` dan fungsi backend. Persona melarang mengarang; ini bukan
  jaminan matematis bahwa setiap kalimat LLM benar. Respons menyertakan `bukti` hasil fungsi untuk audit.
- Tidak ada fungsi kontrol perangkat yang tersedia untuk LLM. Permintaan aksi dikenali sebelum
  memanggil API; pemeriksaan klaim aksi juga diterapkan pada keluaran, bukan satu-satunya pengaman.
- API mati, timeout, HTTP error, atau balasan kosong/rusak: otomatis jawaban aturan. Respons `/api/chat`
  memuat `sumber` (`llm` / `aturan`).
- Konteks 6 pesan terakhir ikut dikirim (maksimal 6000 karakter per pesan); pesan pengguna maksimal
  2000 karakter. Jawaban boleh beberapa paragraf/daftar sederhana, maksimal 6000 karakter.
  Persona dan key API tidak dikirim ke browser. Data ringkasan, pertanyaan, riwayat chat, dan hasil
  fungsi dikirim ke provider AI yang dipilih; gambar kamera tidak dikirim pada jalur chat ini.

Pengujian (fixture database terpisah, tanpa memanggil DeepSeek atau menggerakkan perangkat):
` .venv/bin/python -m unittest discover -s tests -v `.

**Inisiatif Purr.** Dashboard memeriksa `/api/proaktif` tiap 30 detik; bila ada hal yang perlu disampaikan, badge
merah berisi angka muncul di tombol Purr dan pesannya masuk ke chat saat dibuka (stok < 20% / < 10%, perkiraan habis
≤ 3 hari, ESP32-CAM diam > 2 menit, pola dari data). Dihitung dengan aturan, tanpa memakai API. Status "sudah dibaca"
disimpan di browser. Tombol tempat sampah di header chat membersihkan percakapan.

## Database (SQLite, `instance/feeder.db`)

| Tabel | Kolom |
|---|---|
| `devices` | `code` (PK), `mode`, `claimed`, `capacity_g`, `stock_g`, `portion_g`, `password_hash` |
| `events` | `id`, `code`, `ts`, `kind` (`beri`/`tahan`/`isi_ulang`; `buang` untuk laporan sisa dari alat), `grams`, `label`, `confidence`, `thumbnail`, `mode`, `source` (`esp32cam`/`upload`/`webcam`/`servo`/`sistem`), `elapsed_ms`, `ref_id` |

Skema v5: database dengan skema lebih lama dimigrasi (v3 ke v4, v4 ke v5 tanpa kehilangan riwayat) atau dipindah ke
`instance/feeder.db.v<versi>-<waktu>.bak` dan dibuat ulang tanpa riwayat.

## Ke alat asli (ESP32-CAM + 2 servo)

Sketch: `~/Arduino/esp32cam_purrfeed/esp32cam_purrfeed.ino` (AI Thinker, `INTERVAL_MS` 5000, XGA q10).

1. Jalankan server dengan `HOST=0.0.0.0 PORT=5055 python app.py` (samakan `SERVER_HOST`/`SERVER_PORT`
   dengan IP laptop; interval di sketch: tiap 5 detik, prototipe web mensimulasikan tiap ±9 detik).
2. ESP32-CAM memotret otomatis dan mengirim `POST /api/predict` dengan `file` dan `code`
   (`source` default `esp32cam` → tampil di tab ESP32-CAM; dashboard polling `/api/latest` tiap 2 detik).
3. Bila `keputusan == "BERI PAKAN"`, sketch menggerakkan servo penyalur sendiri (server tidak punya kontrol
   servo manual). Berat dari load cell bisa menggantikan nilai `pakan_keluar_g` simulasi.

## Keterbatasan

- Foto cetak atau layar HP berisi kucing/anjing masih bisa lolos sebagai hewan asli (model belum dilatih dengan contoh itu).
- Kucing/anjing yang kepalanya tidak terlihat sering jatuh ke `other` (ditahan), kadang salah kelas.
- Orang di depan kamera dengan latar silau bisa salah terbaca bila segmentasi gagal (kotak "seluruh frame").
- Stok tabung dan berat porsi masih simulasi (belum ada load cell).
- Tidak ada autentikasi; jangan dibuka ke internet publik tanpa menambahkan API key.
