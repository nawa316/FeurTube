# PRD: Automated Post-PR Build & Release APK Workflow (FeurTube)

## 1. Ringkasan Eksekutif & Konteks Produk
**FeurTube** (`com.feurtube.app`) adalah klien Android mandiri untuk YouTube (`m.youtube.com`) yang saat ini memiliki dua workflow GitHub Actions:
- `.github/workflows/build.yml`: menjalankan static contract tests, JVM unit tests (`./gradlew testDebugUnitTest`), dan membangun Debug APK pada `push`/`pull_request` ke `main`/`master`.
- `.github/workflows/release.yml`: saat ini **hanya** mempublikasikan GitHub Release saat ada `push` tag `v*` secara manual.

**Tujuan Fitur:**
Memperbarui/meningkatkan workflow CI/CD FeurTube agar **secara otomatis membangun dan mempublikasikan Release APK beserta checksum SHA-256 ke GitHub Releases segera setelah Pull Request di-merge ke `main`/`master`**, dengan tetap menjaga kompatibilitas penuh terhadap `UpdateChecker.kt` (format SemVer `vX.Y.Z`), mempertahankan trigger manual (`push` tag `v*` & `workflow_dispatch`), menerapkan prinsip *least-privilege*, dan lolos seluruh gerbang verifikasi otomatis.

---

## 2. Scope & Non-Goals

### In-Scope
1. **Trigger Otomatis Pasca-Merge Pull Request (`.github/workflows/release.yml`):**
   - Menambahkan trigger `pull_request` dengan `types: [closed]` pada branch `main` dan `master` yang hanya memicu release ketika `github.event.pull_request.merged == true`.
   - Mempertahankan trigger `push: tags: ['v*']` dan `workflow_dispatch` (dengan opsi input versi/prerelease opsional) agar rilis manual/hotfix tetap berfungsi.
2. **Arsitektur 2-Job Terpisah & Least-Privilege (`prepare` -> `release`):**
   - Job `prepare` (`permissions: contents: read`): mengevaluasi kelayakan rilis, menghitung versi/tag SemVer (`vX.Y.Z`) secara deterministik, dan menghasilkan metadata rilis sebagai job outputs.
   - Job `release` (`needs: prepare`, `permissions: contents: write` hanya di level job): menjalankan static contract tests -> JVM unit tests -> build Release APK (signed jika secret keystore tersedia, fallback debug signing sesuai `app/build.gradle.kts` jika tidak) -> menghitung `SHA-256` -> membuat tag/mempublikasikan GitHub Release beserta release notes terstruktur dan artefak APK + `.sha256`.
3. **Pure-Function Helper Scripts (Python 3 stdlib, Zero External Dependencies):**
   - `.github/scripts/resolve_release.py`: resolusi versi/tag SemVer kompatibel dengan `UpdateChecker.kt`, deteksi tabrakan tag (idempotensi / auto-bump patch saat PR merge jika tag dasar `versionName` sudah terpakai), dan validasi kondisi skip.
   - `.github/scripts/generate_changelog.py`: pembuatan catatan rilis Markdown terstruktur (metadata PR nomor/judul/author saat dipicu PR merge, ringkasan commit, dan checksum SHA-256).
4. **Sinergi `build.yml` & Validasi Kontrak Statis:**
   - Memastikan `.github/workflows/build.yml` tetap menjadi gerbang verifikasi PR sebelum merge tanpa regresi.
   - Memperbarui `tests/test_devops_contracts.py` dan menambahkan pengujian kontrak/unit untuk `release.yml`, `build.yml`, `resolve_release.py`, `generate_changelog.py`, validasi `needs` DAG + negative tests, serta memastikan 23 static contract tests existing tetap lulus 100%.

### Non-Goals
- Tidak mengubah kode aplikasi Android Kotlin (`MainActivity.kt`, `UpdateChecker.kt`, `PlaybackWakeController.kt`, UI monokrom, atau `AndroidManifest.xml`).
- Tidak mempublikasikan aplikasi ke Google Play Store atau F-Droid (distribusi tetap melalui GitHub Releases).
- Tidak mengubah proses commit/push/PR yang dikelola oleh `gitflow` / handoff manual di luar sandbox.

---

## 3. User Stories
- **US-01 (Rilis APK Otomatis Setelah PR Merge):** Sebagai maintainer FeurTube, setelah saya me-merge Pull Request ke `main`/`master`, saya ingin GitHub Actions otomatis memverifikasi kode, membangun Release APK + file `.sha256`, dan mempublikasikannya ke GitHub Releases tanpa perlu membuat tag `v*` secara manual setiap kali merge.
- **US-02 (Kompatibilitas In-App Update Checker):** Sebagai pengguna FeurTube, saya ingin setiap rilis otomatis pasca-PR memiliki tag SemVer valid (`vX.Y.Z`) sehingga fitur *Check for updates* (`UpdateChecker.kt`) dapat mendeteksi versi terbaru dengan akurat.
- **US-03 (Keamanan & Kontrol Rilis):** Sebagai maintainer, saya ingin PR yang ditutup tanpa di-merge tidak pernah memicu build/release, secret keystore tidak pernah bocor ke log, dan rilis manual via tag `v*` atau `workflow_dispatch` tetap tersedia sebagai jalur darurat/hotfix.

---

## 4. Acceptance Criteria (AC)

| ID | Kriteria Penerimaan (Terukur & Dapat Diuji QA) |
|---|---|
| **AC-01** | **Post-PR Merge Trigger & Guard:** `.github/workflows/release.yml` mengonfigurasi trigger `pull_request` (`types: [closed]`, `branches: [main, master]`), tetap mempertahankan `push: tags: ['v*']` dan `workflow_dispatch`, serta secara eksplisit memverifikasi `github.event.pull_request.merged == true` agar PR yang ditutup tanpa merge tidak pernah mempublikasikan release. |
| **AC-02** | **2-Job DAG Architecture & Least-Privilege Permissions:** `release.yml` menerapkan arsitektur 2 job berurutan (`prepare` -> `release` via `needs: prepare`), top-level `permissions: contents: read`, dan eskalasi `permissions: contents: write` **hanya** pada job `release` (serta `build.yml` tetap `contents: read` tanpa eskalasi write). Concurrency group terstandarisasi: `build.yml` menggunakan `cancel-in-progress: true`, sedangkan `release.yml` menggunakan `cancel-in-progress: false`. |
| **AC-03** | **Deterministic SemVer Resolution Compatible with `UpdateChecker.kt`:** `.github/scripts/resolve_release.py` (Python 3 stdlib murni) menentukan tag rilis berformat `vX.Y.Z` (membaca `versionName` dari `app/build.gradle.kts` dan daftar tag git existing), otomatis menaikkan angka patch (`Z+1`) jika tag `vX.Y.Z` sudah terpakai saat PR merge, dan menghasilkan output terstruktur (`should_release`, `version`, `tag`, `is_prerelease`). |
| **AC-04** | **Verification Gate Order & Release Artifact Integrity:** Job `release` menjalankan gerbang secara berurutan tanpa duplikasi step: (1) `python3 -m unittest discover -s tests -v`, (2) `./gradlew testDebugUnitTest`, (3) `./gradlew assembleRelease -Pfeurtube.repo=${{ github.repository }}`, (4) penyiapan artefak `FeurTube-<tag>.apk` & `FeurTube-<tag>.apk.sha256` + catatan rilis dari `.github/scripts/generate_changelog.py`, dan (5) publikasi via `softprops/action-gh-release@v2` menggunakan tag hasil `needs.prepare.outputs.tag`. |
| **AC-05** | **Keystore Optionality & Secret Hygiene:** Decode keystore (`FEURTUBE_KEYSTORE_BASE64`) tetap opsional (tidak gagal bila secret kosong, memanfaatkan fallback signing di `app/build.gradle.kts`), tidak ada pencetakan secret ke stdout/log, dan checkout pada trigger `pull_request` selalu mengambil ref/commit yang sudah ter-merge di base repo (bukan untrusted PR head dari fork). |
| **AC-06** | **Comprehensive Static Contract & Unit Test Suite (Zero Regression):** Seluruh kontrak `AC-01`..`AC-05` dan `EC-01`..`EC-06`, unit test pure functions `resolve_release.py` & `generate_changelog.py`, serta validasi YAML/DAG (`needs` anti-dangling, anti-self-loop, anti-cycle, `needs.<job>.*`) lulus 100% melalui `python3 -m unittest discover -s tests -v` tanpa merusak 23 test existing. |

---

## 5. Skenario Negatif & Edge Cases Terukur (EC)

| ID | Skenario Negatif / Edge Case | Perilaku yang Diharapkan |
|---|---|---|
| **EC-01** | **PR Ditutup Tanpa Merge (`closed` dengan `merged == false`)** | `prepare` mengevaluasi `should_release=false` (dan/atau kondisi `if` melewati job `release`), workflow berakhir bersih tanpa error dan tidak membuat tag atau GitHub Release. |
| **EC-02** | **Tag Versi Sudah Ada di Repository (Tabrakan Versi Pasca-PR Merge)** | Ketika PR di-merge tetapi `versionName` di `app/build.gradle.kts` (mis. `0.1.1`) sudah memiliki tag `v0.1.1` (atau `v0.1.2`), `resolve_release.py` secara deterministik menaikkan patch ke tag berikutnya yang belum dipakai (mis. `v0.1.3`) agar publikasi tidak menimpa rilis lama dan tetap terbaca lebih baru oleh `UpdateChecker.kt`. |
| **EC-03** | **Secret Keystore Tidak Dikonfigurasi (`FEURTUBE_KEYSTORE_BASE64` kosong)** | Step decode keystore tidak gagal, tidak menulis file `release.keystore` kosong, dan `./gradlew assembleRelease` tetap menghasilkan APK valid (fallback debug signing) beserta checksum `.sha256`. |
| **EC-04** | **Trigger Manual (`workflow_dispatch`) dengan Input Versi Kosong atau Tidak Valid** | Jika input versi kosong, `resolve_release.py` memakai resolusi SemVer otomatis; jika input versi tidak sesuai pola SemVer (`vX.Y.Z` atau `X.Y.Z` opsional suffix prerelease), skrip gagal cepat (*fail-fast*) dengan pesan error jelas sebelum build Gradle berjalan. |
| **EC-05** | **Commit/PR Metadata Kosong atau Karakter Khusus pada Changelog** | Jika judul PR mengandung karakter spesial Markdown/shell (seperti backtick, `$()`, quote, newline) atau rentang commit kosong, `generate_changelog.py` tetap menghasilkan Markdown bersih yang aman tanpa command injection atau crash. |
| **EC-06** | **Regresi Struktur YAML / DAG Workflow (`dangling needs`, `self-loop`, `cycle`, `needs.<job>.*` mismatch, duplikasi step)** | Validator DAG pada suite test (`tests/test_devops_contracts.py` & `tests/test_qa_contracts.py`) menangkap seluruh kondisi DAG rusak (negative tests) dan memverifikasi tidak ada duplikasi nama step maupun permission berlebih di seluruh `.github/workflows/*.yml`. |

---

## 6. Risiko & Mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| **Keterbatasan Sandbox (Tanpa Android SDK/Gradle Lokal, Tanpa Live GitHub Actions Runner, & Tanpa Remote `git push`/`gh`)** | Tidak dapat mengeksekusi `./gradlew assembleRelease`, live `pull_request: closed` GitHub Actions, atau membuat push/PR langsung dari sandbox. | Terapkan pure-function Python 3 stdlib scripts + Static Contract Test Suite (`python3 -m unittest discover -s tests -v`), serta dokumentasikan status `EXECUTED`, `AUTOMATED_BY_GITFLOW`, dan `MANUAL_HANDOFF_REQUIRED` (verifikasi live PR merge & Gate #2) secara eksplisit di `docs/devops/DEPLOYMENT_LOG.md`. |
| **Keamanan Event `pull_request` / Forked PR & Token Permissions** | Penyalahgunaan secret atau checkout kode untrusted bila trigger/checkout tidak tepat. | Pada `pull_request: types: [closed]`, hanya jalankan saat `merged == true`, checkout `github.event.pull_request.base.ref` / `merge_commit_sha` yang sudah ter-merge, isolasi `contents: write` hanya pada job `release`, dan pastikan tidak ada secret yang di-echo ke log. |
| **Ketidakcocokan Tag Release dengan `UpdateChecker.kt`** | Pengguna tidak menerima notifikasi pembaruan di aplikasi jika tag bukan SemVer (`vX.Y.Z`) atau lebih rendah dari `BuildConfig.VERSION_NAME`. | Paksa format tag `vX.Y.Z` di `resolve_release.py` dengan auto-increment patch terhadap tag existing dan uji lintas-kontrak terhadap logika `parseSemver` di `UpdateChecker.kt`. |
| **Loop Trigger Ganda (`pull_request` merged + `push` tag `v*`)** | Jika job `release` membuat tag `v*` menggunakan `GITHUB_TOKEN`, pastikan tidak memicu run ganda atau race condition. | `GITHUB_TOKEN` secara default tidak memicu workflow `on: push` baru di GitHub Actions; selain itu `concurrency` dengan `cancel-in-progress: false` dan pengecekan idempotensi tag mencegah konflik paralel. |

---

## 7. Backlog Teknis Terurut (Bebas Dependensi Sirkular)

1. **T1 — Architecture & CI/CD Contract Design (`architect`)** *(Dependensi: Gate #1 Approved)*
   - Menyusun ADR desain workflow 2-job `release.yml` (`prepare` -> `release`), trigger matrix (`pull_request` closed/merged, `push` tags `v*`, `workflow_dispatch`), kontrak I/O `.github/scripts/resolve_release.py` dan `.github/scripts/generate_changelog.py`, serta matriks keamanan & kompatibilitas `UpdateChecker.kt`.
2. **T2 — CI/CD Workflow & Pure-Function Scripts Implementation (`devops`)** *(Dependensi: T1)*
   - Mengimplementasikan `.github/scripts/resolve_release.py` dan `.github/scripts/generate_changelog.py` (Python 3 stdlib murni).
   - Memperbarui `.github/workflows/release.yml` (dan memastikan sinergi dengan `.github/workflows/build.yml`).
   - Memperbarui `tests/test_devops_contracts.py` untuk menguji kontrak workflow baru, DAG `needs`, dan helper scripts, serta memperbarui `docs/devops/DEPLOYMENT_LOG.md` dengan handoff manual Gate #2 dan prosedur rollback.
3. **T3 — Architecture Code Review (`architect`)** *(Dependensi: T2)*
   - Mereview seluruh perubahan workflow, skrip helper, dan kontrak keamanan/permissions menggunakan `code-review-checklist.md`.
4. **T4 — QA Verification & Static Contract Suite (`qa-tester`)** *(Dependensi: T3)*
   - Menambahkan/memperbarui suite verifikasi QA (`tests/test_qa_contracts.py` atau modul test terkait) untuk memverifikasi seluruh `AC-01`..`AC-06` dan `EC-01`..`EC-06` termasuk unit test skrip Python, negative DAG tests, serta memastikan 0 regresi pada 23 test existing.
   - Menerbitkan laporan QA (`docs/qa/QA_REPORT_RELEASE_WORKFLOW.md`) lengkap dengan checklist verifikasi live PR-merge untuk Gate #2.

---

## 8. Komposisi Tim (`team_plan`)
Karena proyek ini murni peningkatan CI/CD workflow, pure-function helper scripts Python, dan static contract testing (tanpa perubahan UI, Kotlin Android production code, backend, frontend, atau data pipeline), komposisi tim di-right-size menjadi **3 role aktif**:
- **Architect (1):** ADR workflow 2-job & kontrak skrip helper, kompatibilitas `UpdateChecker.kt`, keamanan CI/CD, dan Code Review.
- **DevOps (1):** Implementasi `.github/workflows/release.yml`, `.github/scripts/resolve_release.py`, `.github/scripts/generate_changelog.py`, `tests/test_devops_contracts.py`, dan `docs/devops/DEPLOYMENT_LOG.md`.
- **QA-Tester (1):** Verifikasi independen seluruh `AC-01`..`AC-06` & `EC-01`..`EC-06`, negative DAG & edge case tests, zero-regression check, dan QA Report.
- **UI/UX (0), Backend (0), Frontend (0), Data-Engineer (0), Mobile (0):** Tidak diperlukan untuk scope ini.
