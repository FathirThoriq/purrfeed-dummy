# models/

Model aktif: `svm.joblib`. File ini dimuat sekali saat startup dan classifier yang sama dipakai untuk mode alat Kucing maupun Anjing.

Classifier mengenali tiga kelas: `anjing`, `kucing`, `other` (Bukan Keduanya). Target pemberian pakan berasal dari mode alat, bukan nama file atau metadata `target`. Aturan tetap: label harus sesuai mode dan confidence minimal `tau` (saat ini 0.9).

## Isi file (joblib, dictionary)

| Kunci | Isi |
|---|---|
| `classifier` | classifier dengan `predict_proba` dan `classes_`, masukan 1280 fitur |
| `tau` | ambang confidence, saat ini 0.9 |
| `algorithm` | catatan algoritma |
| `feature_version` | `mobilenetv2-tf-imagenet-seg127-1280` |
| `classes` | `anjing`, `kucing`, `other` |
| `source` | lokasi pipeline sumber saat pemasangan |
| `source_sha256` | SHA-256 file sumber sebelum pengemasan |
| `trained_at` | metadata waktu dari bundle sebelumnya, bukan tanggal training ulang |
| `calibration_note` | keterangan penggunaan kalibrasi |

Sumber pemasangan ini: `/home/lain/Downloads/svm_rbf.joblib`. Sumber berisi pipeline StandardScaler + SVM RBF, label angka, tanpa `predict_proba`. Identitas seluruh pipeline setelah pemetaan label sudah dibandingkan dengan estimator lama; pipeline identik sehingga kalibrasi sigmoid lama dipertahankan, tanpa training atau kalibrasi ulang. File aktif merupakan bundle untuk web, bukan salinan byte-identik file sumber.

Pemanggilan: `purrfeed/models.py`, `ModelRegistry.load()` membuka `MODEL_DIR / "svm.joblib"` dengan `joblib.load()`. `predict()` menggunakan mode alat sebagai target. `purrfeed/__init__.py` memuat registry saat startup; endpoint prediksi di `purrfeed/routes.py` memakai registry tersebut tanpa membuka model lagi.

Model lama berada di `arsip/sebelum-satu-model-20261129-224636/` dan tidak dimuat aplikasi.

Setelah mengganti model, restart server. `/api/health` tetap menampilkan kesiapan per mode (`kucing`, `anjing`), meskipun keduanya memakai satu model. File sumber lain tidak boleh langsung ditimpa ke `svm.joblib` tanpa pemeriksaan struktur, pemetaan kelas, probabilitas, dan kecocokan fitur.
