# Post-Mortem & Retrospective: FeurTube Dynamic Keep-Screen-On

**Project:** FeurTube (`proj-95644965` / `com.feurtube.app`)  
**Scope:** Dynamic Keep-Screen-On During Active Video Playback (`AC-01`..`AC-06`, `EC-01`..`EC-06`)  
**Curator:** Knowledge Curator (Meta-Learner)  
**Evidence:** Commit `2aae577` | Branch `feat/feurtube-95644965` | PR `https://github.com/nawa316/FeurTube/pull/1`

---

## 1. Metrik Proyek

| Metrik | Nilai | Bukti / Sumber |
|---|---|---|
| Total Task Backlog | 5 task (`T1`–`T5`), 4 role aktif (`architect`, `mobile`, `qa-tester`, `devops`) | `PRD.md §7–§8` |
| Bug Report | `0 Critical`, `0 Major`, `0 Minor` | `docs/qa/QA_REPORT_KEEP_SCREEN_ON.md` |
| QA Reject Rate | `0%` (`retry_count = 0`) | Status pipeline & `QA_REPORT_KEEP_SCREEN_ON.md` |
| Static Contract Tests | **23/23 PASS** dalam `0.025s` (`exit=0`) — 17 QA + 6 DevOps | `python3 -m unittest discover -s tests -v` |
| JVM Unit Tests Ditambahkan | 7 test di `PlaybackWakeControllerTest.kt` + 1 test di `RequestFilterAndScriptTest.kt` | `app/src/test/java/com/feurtube/app/core/` |
| CI/CD Workflows Tervalidasi | 2/2 (`build.yml`, `release.yml`) — DAG valid, least-privilege, Gate #1 aktif | `tests/test_devops_contracts.py` |
| Gate #2 Manual Smoke Matrix | 9 skenario fisik (`SM-01`..`SM-09`) siap dieksekusi sebelum release tag | `docs/qa/QA_REPORT_KEEP_SCREEN_ON.md §4` & `docs/devops/DEPLOYMENT_LOG.md` |

---

## 2. Apa yang Berjalan Baik (Strengths)

1. **Desain Native Android Minimalis & Aman (`ADR-001`):** Penggunaan `WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON` pada `MainActivity.window` (bukan `PowerManager.WakeLock` dan bukan `webView.keepScreenOn`) memastikan kompatibilitas penuh dengan mode fullscreen (`chromeContainer` berstatus `GONE`), tombol Power fisik, dan `backgroundPlayback` tanpa menambah izin apa pun di `AndroidManifest.xml`.
2. **Pemisahan Pure-Kotlin State Machine (`ADR-002`):** `PlaybackWakeController.kt` memiliki 0 import `android.*`/`androidx.*`, sehingga seluruh transisi lifecycle, fullscreen, overlay, deduplikasi, dan `onDestroy` dapat diuji deterministik pada JVM (`PlaybackWakeControllerTest.kt`) dan diverifikasi oleh mirror model di `tests/test_qa_contracts.py`.
3. **Capture-Phase JS Observer Anti-Leak (`ADR-003`):** Memasang listener media (`play`, `playing`, `pause`, `ended`, `emptied`, `error`, `abort`) pada fase capture di `document` (dilindungi `window.__feurtubeInstalled`) menangani penggantian elemen `<video>` dinamis pada SPA `m.youtube.com` tanpa kebocoran listener per-elemen, serta dilengkapi force-sync ground-truth (`__feurtubeSyncPlayback(true)`) pada `onResume()`.
4. **Disiplin Batas Objektif Uji Statis (Proyek ke-7 Berturut-Turut):** Static Contract Test Suite (Python 3 stdlib) dikombinasikan dengan **Surface Compatibility Impact Matrix** (`docs/ARCHITECTURE.md §3`) dan **Mandatory Live-Staging Smoke Matrix** (`SM-01`..`SM-09`) sehingga risiko keterbatasan sandbox (tanpa Android SDK/perangkat fisik) terdokumentasi eksplisit pada handoff Gate #2.

---

## 3. Analisis Akar Masalah (5 Whys Ringkas)

Meskipun proyek selesai dengan `0` bug fungsional dan `0%` QA reject rate, ditemukan **2 temuan kualitas struktural/dokumentasi**:

### Temuan A — Drift Ringan pada Dokumentasi vs Implementasi Aktual
- **Gejala:**
  1. `docs/ARCHITECTURE.md §4` mendokumentasikan `concurrency.group` sebagai `build-${{ github.ref }}` dan `release-${{ github.ref }}`, sedangkan implementasi aktual di `.github/workflows/build.yml`, `release.yml`, dan `tests/test_devops_contracts.py` menggunakan `build-${{ github.workflow }}-${{ github.ref }}` dan `release-${{ github.workflow }}-${{ github.ref }}`.
  2. `docs/qa/QA_REPORT_KEEP_SCREEN_ON.md §1` menyebut `(18 test cases...)`, sedangkan jumlah test aktual di `tests/test_qa_contracts.py` adalah **17 test cases** (`17 + 6 = 23` pada output `unittest`).
- **Akar Masalah:** Angka jumlah test dan detail konfigurasi ditulis manual di dokumen markdown tanpa disinkronkan ulang setelah finalisasi file kode/test.
- **Tahap Pencegahan:** Tahap **Design (`T1`)** (standarkan pola `${{ github.workflow }}-${{ github.ref }}` sejak ADR) dan tahap **QA/DevOps (`T4`/`T5`)** (salin jumlah test langsung dari stdout/stderr `unittest`).

### Temuan B — Duplikasi Parser YAML & Validator DAG `needs` di Dua Suite Test
- **Gejala:** `tests/test_qa_contracts.py` (`parse_workflow_jobs`, `validate_needs_dag`) dan `tests/test_devops_contracts.py` (`_parse_workflow_jobs_and_needs`, `_validate_needs_dag`) masing-masing mengimplementasikan ulang parser YAML dan deteksi siklus DFS.
- **Akar Masalah:** QA (`T4`) dan DevOps (`T5`) menulis suite secara independen tanpa utilitas helper bersama di `tests/`, sehingga berpotensi menimbulkan divergensi aturan validasi DAG di masa depan.
- **Tahap Pencegahan:** Tahap **Architecture (`T1`)** atau **QA/DevOps (`T4`–`T5`)** dengan menyediakan satu modul helper stdlib bersama (mis. `tests/workflow_dag_utils.py`) yang diimpor kedua suite.

---

## 4. Klasifikasi Pelajaran & Usulan Pembaruan (`team-brain/`)

> **Status Persetujuan:** Seluruh usulan pembaruan SOP/Template di bawah ini bersifat **PROPOSAL** dan **belum di-merge** ke `team-brain/` (menunggu persetujuan Architect atau User sesuai batasan Knowledge Curator).

1. **Episodic Only (`episodic_memories`):**
   - Pola implementasi Dynamic Keep-Screen-On pada Android WebView SPA (`FLAG_KEEP_SCREEN_ON` pada `MainActivity.window` + pure-Kotlin `PlaybackWakeController` + capture-phase JS media listener + force-sync `onResume()`).
2. **Playbook / Role Update Proposal (Pola >= 7x — Menunggu Approval Architect/User):**
   - **Promosi `team-brain/playbooks/static-contract-testing.md`:** Pola Static Contract Test Suite (Python 3 stdlib `unittest`) + Surface Compatibility Impact Matrix + Mandatory Live-Staging Smoke Matrix kini tervalidasi efektif pada **7 proyek berturut-turut** (`ep-7a939c2e`, `ep-926a2295`, `ep-b787fd32`, `ep-fb0deadc`, `ep-9f722753`, dan `proj-95644965` dengan 23/23 PASS dalam 0.025s, 0% QA reject rate).
   - Tambahkan klausul **Single-Source Shared DAG Helper** agar QA & DevOps tidak menduplikasi parser YAML/DAG di dua file test, serta **Standard Concurrency Group Format** (`<prefix>-${{ github.workflow }}-${{ github.ref }}`) sejak tahap ADR.
3. **Template Update Proposal (Menunggu Approval Architect/User):**
   - Tambahkan contoh pola **Pure-Kotlin / Framework-Free State Controller** pada template Android/Mobile agar logika lifecycle kompleks selalu teruji di JVM tanpa Android mock.
