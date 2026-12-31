# PRD: Keep Screen On During Active Video Playback (FeurTube)

## 1. Ringkasan Eksekutif & Konteks Produk
**FeurTube** adalah klien Android mandiri untuk YouTube (`m.youtube.com` dalam WebView) yang dirancang minimalis, monokrom, dan bebas distraksi (*anti-doomscrolling*). Saat ini FeurTube telah mendukung pemutaran latar belakang (*background playback*, aktif secara default), namun belum mencegah layar mati otomatis (*auto screen-off* / *idle screen timeout*) ketika pengguna menonton video secara aktif.

**Tujuan Fitur:**
Memastikan layar perangkat tetap menyala (*keep screen on*) selama video YouTube sedang diputar secara aktif di FeurTube, **kecuali** pengguna menekan tombol Power secara manual untuk mematikan layar — di mana layar tetap dapat mati seperti biasa dan pemutaran video/audio tetap berjalan di latar belakang.

---

## 2. Scope & Non-Goals

### In-Scope
1. **Deteksi Status Playback Real-Time di WebView (`YouTubeScriptBuilder.kt` & `FeurWebView.kt`)**: Memantau status pemutaran elemen HTML5 `<video>` di `m.youtube.com` (termasuk saat transisi SPA YouTube) dan mengirim pembaruan status ke lapisan native melalui `FeurTubeJsBridge`.
2. **Pengelolaan Dynamic Keep-Screen-On di Native (`MainActivity.kt` + Pure-Kotlin State Controller)**: Mengaktifkan `WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON` (atau mekanisme setara di level Window/View yang tidak memblokir tombol Power) secara otomatis saat video sedang diputar, dan melepaskannya saat video dijeda, selesai, atau tidak ada video aktif.
3. **Kompatibilitas Manual Power-Off & Background Playback**: Menjaga agar menekan tombol Power tetap mematikan layar seketika, dan selama `backgroundPlayback` aktif (default `true`), pemutaran video/audio tetap berlanjut tanpa terjeda.
4. **Pengujian Terukur**: JVM unit test untuk logika state controller murni Kotlin (`app/src/test/...`), Static Contract Test Suite berbasis Python 3 stdlib `unittest` (`tests/`), serta verifikasi kesiapan CI/CD (`.github/workflows/build.yml` & `.github/workflows/release.yml`).

### Non-Goals
- Tidak mengubah desain visual UI monokrom (`MonochromeTokens.kt`, `SettingsDialog.kt`) atau menambah layar/menu pengaturan baru (perilaku keep-screen-on saat video diputar aktif otomatis secara default).
- Tidak menggunakan `WakeLock` agresif yang menghalangi tombol Power fisik atau meminta izin sistem tambahan yang tidak diperlukan di `AndroidManifest.xml`.
- Tidak mengubah logika *Surface Blocking*, *Unlock Timer*, *Permanent Lock*, *RequestFilter*, maupun alur autentikasi Google Sign-In.

---

## 3. User Stories
- **US-01 (Menonton Tanpa Auto Screen-Off):** Sebagai pengguna FeurTube, ketika saya menonton video YouTube (baik mode inline maupun fullscreen), saya ingin layar perangkat tetap menyala tanpa meredup/mati otomatis meski melewati durasi *screen timeout* sistem, sehingga saya tidak perlu menyentuh layar berulang kali.
- **US-02 (Matikan Layar Manual dengan Tombol Power):** Sebagai pengguna FeurTube, ketika saya menekan tombol Power saat video sedang diputar, saya ingin layar tetap mati secara instan dan video/audio tetap berjalan di latar belakang, sehingga saya bisa mendengarkan konten dengan layar mati.
- **US-03 (Hemat Baterai Saat Tidak Memutar Video):** Sebagai pengguna FeurTube, ketika saya menjeda (*pause*) video, video selesai diputar (*ended*), atau saya hanya menelusuri Subscriptions/Search/Library, saya ingin layar kembali mengikuti *screen timeout* normal sistem agar baterai tidak boros.

---

## 4. Acceptance Criteria (AC)

| ID | Kriteria Penerimaan (Terukur & Dapat Diuji QA) |
|---|---|
| **AC-01** | **Active Video Keeps Screen Awake:** Ketika elemen `<video>` di `m.youtube.com` berstatus sedang diputar (`playing`: `!video.paused && !video.ended`), `MainActivity` mengaktifkan `WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON` (pada UI thread) baik dalam mode inline maupun fullscreen sehingga layar tidak mati otomatis karena idle timeout. |
| **AC-02** | **Release Keep-Screen-On When Idle/Paused/Ended:** Ketika video dijeda (`pause`), selesai (`ended`), mengalami error/emptied, atau pengguna berpindah ke halaman non-video (SPA navigation ke Subscriptions/Search/Library), `FLAG_KEEP_SCREEN_ON` segera dilepas (`clearFlags`) agar timeout layar sistem kembali normal. |
| **AC-03** | **Manual Power-Off Allowed & Playback Continues:** Mekanisme keep-screen-on hanya menggunakan window/view flag standar Android (`FLAG_KEEP_SCREEN_ON` / `keepScreenOn`) yang tidak memblokir tombol Power fisik. Saat layar dimatikan dengan tombol Power dan `backgroundPlayback == true`, `MainActivity.onPause()`, `FeurWebView.onWindowVisibilityChanged()`, dan injeksi JS (`document.hidden`/`visibilityState`/`visibilitychange`) memastikan pemutaran video/audio tetap berlanjut tanpa terjeda. |
| **AC-04** | **Idempotent & Deduplicated JS-to-Native Bridge:** Skrip injeksi di `YouTubeScriptBuilder.kt` memantau event playback video secara idempoten (aman jika `injectFeurTubeScript()` dipanggil berulang kali), melakukan deduplikasi panggilan ke `FeurTubeJsBridge` (hanya mengirim jika status berubah), dan terlindungi `try/catch`. Method baru pada `FeurTubeJsBridge` beranotasi `@JavascriptInterface` dan tercakup oleh rule ProGuard existing (`app/proguard-rules.pro`). |
| **AC-05** | **Pure-Kotlin Unit Testable State Logic:** Logika penentuan apakah layar harus tetap menyala (kombinasi status playback video, visibilitas blocked overlay, status `backgroundPlayback`, dan lifecycle Activity) dipisahkan dalam unit Kotlin murni yang teruji via JUnit di `app/src/test/java/com/feurtube/app/...` tanpa dependensi mock Android framework. |
| **AC-06** | **Static Contract Tests & CI/CD Integration:** Seluruh kontrak `AC-01`..`AC-05` dan `EC-01`..`EC-06` terverifikasi oleh Static Contract Test Suite berbasis Python 3 stdlib (`tests/test_qa_contracts.py` & `tests/test_devops_contracts.py`) yang terintegrasi sebagai langkah verifikasi awal di `.github/workflows/build.yml` dan `.github/workflows/release.yml` tanpa merusak pipeline Gradle/APK existing. |

---

## 5. Skenario Negatif & Edge Cases Terukur (EC)

| ID | Skenario Negatif / Edge Case | Perilaku yang Diharapkan |
|---|---|---|
| **EC-01** | **Dynamic `<video>` Replacement & SPA Navigation** | YouTube mobile web sering membuat ulang/mengganti elemen `<video>` saat berpindah video via SPA (`pushState`/`replaceState`/`yt-navigate-finish`) atau saat transisi iklan. Observer JS wajib melacak elemen `<video>` baru melalui `MutationObserver`/event capture dan melaporkan `playing = false` jika tidak ada satupun `<video>` yang sedang diputar. |
| **EC-02** | **Video Paused, Ended, atau Emptied/Error** | Ketika video dijeda manual, selesai diputar hingga akhir (`ended`), atau gagal muat (`emptied`/`error`), status playback harus segera berubah menjadi `false` dan `FLAG_KEEP_SCREEN_ON` langsung dilepas agar layar tidak menyala permanen. |
| **EC-03** | **Manual Power-Off lalu Menyalakan Layar Kembali (`onPause` -> `onResume`)** | Saat pengguna menekan tombol Power ketika video diputar (`backgroundPlayback = true`), layar mati dan audio/video tetap jalan. Ketika layar dinyalakan kembali (`onResume`), status `FLAG_KEEP_SCREEN_ON` harus sinkron dengan kondisi playback aktual (aktif jika video masih jalan, lepas jika video sudah selesai/dijeda saat layar mati). |
| **EC-04** | **Background Playback Dimatikan (`backgroundPlayback = false`)** | Jika pengguna menonaktifkan opsi *Background playback* di Settings lalu menekan tombol Power atau berpindah aplikasi (`onPause`), `webView.onPause()` tetap dipanggil seperti perilaku existing dan `FLAG_KEEP_SCREEN_ON` wajib dilepas sehingga tidak tertinggal aktif. |
| **EC-05** | **Transisi Fullscreen Video (`onShowCustomView` & `exitFullscreenVideo`)** | Saat pengguna masuk dan keluar dari mode fullscreen video, status `FLAG_KEEP_SCREEN_ON` tetap konsisten mengikuti status playback video aktual — tidak ter-reset paksa menjadi mati saat video masih playing, dan tetap dilepas bila video dijeda/selesai di dalam fullscreen. |
| **EC-06** | **Blocked Surface Overlay & Activity Destroy** | Ketika pengguna menavigasi ke permukaan yang diblokir (`showBlockedOverlay` tampil) atau `MainActivity.onDestroy()` dipanggil, state keep-screen-on wajib di-reset ke `false` dan flag dibersihkan dengan aman tanpa kebocoran referensi/Handler atau crash. |

---

## 6. Risiko & Mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| **Keterbatasan Sandbox (Tanpa Android SDK/Gradle Lokal & Tanpa Remote `git push`/`gh`)** | Tidak dapat menjalankan `./gradlew testDebugUnitTest`, membangun APK lokal, atau membuat PR otomatis dari sandbox. | Terapkan **Static Contract Test Suite** (Python 3 stdlib `unittest`) untuk verifikasi deterministik di sandbox, integrasikan ke `.github/workflows/build.yml` & `release.yml`, dan sertakan panduan handoff manual (push/PR & uji perangkat fisik) pada dokumen DevOps/QA. |
| **Perubahan DOM / Event Pihak Ketiga (`m.youtube.com`)** | Uji statis tidak dapat mendeteksi perubahan perilaku runtime dari server YouTube atau browser WebView di perangkat fisik. | Wajib sertakan **Surface Compatibility Impact Matrix** pada ADR Architect dan **Live-Staging Smoke Matrix** perangkat fisik untuk Gate #2 (uji idle timeout > screen timeout, tombol Power, pause/ended, fullscreen, SPA nav). |
| **Kebocoran `FLAG_KEEP_SCREEN_ON` (Battery Drain)** | Layar perangkat bisa terus menyala jika event `pause`/`ended`/SPA nav terlewat. | Gunakan pure-Kotlin state controller dengan reset eksplisit pada `pause`, `ended`, `emptied`, navigasi halaman non-video, `showBlockedOverlay`, `onPause` (saat `!backgroundPlayback`), dan `onDestroy`, ditambah sinkronisasi periodik ringan di sweep existing. |
| **Interferensi dengan Background Playback saat Layar Mati** | Jika flag atau lifecycle handling tidak tepat, menekan Power bisa menjeda video atau gagal menyinkronkan state saat `onResume`. | Pertahankan kontrak `FeurWebView.onWindowVisibilityChanged` + `MainActivity.onPause` + JS `visibilitychange`, dan uji eksplisit pada EC-03 dan EC-04. |

---

## 7. Backlog Teknis Terurut (Bebas Dependensi Sirkular)

1. **T1 — Architecture & Design (`architect`)** *(Dependensi: Gate #1 Approved)*
   - Menyusun ADR desain mekanisme Keep Screen On & JS-to-Native playback observer.
   - Menentukan kontrak API pure-Kotlin state controller (mis. `ScreenWakeController` / `PlaybackKeepAwakeState`), method baru di `FeurTubeJsBridge`, dan skrip observer di `YouTubeScriptBuilder`.
   - Menyusun **Surface Compatibility Impact Matrix** untuk injeksi JS pada `m.youtube.com`.
2. **T2 — Mobile Implementation & JVM Unit Tests (`mobile`)** *(Dependensi: T1)*
   - Mengimplementasikan pure-Kotlin state controller di `app/src/main/java/com/feurtube/app/core/`.
   - Memperbarui `YouTubeScriptBuilder.kt`, `FeurWebView.kt`, dan `MainActivity.kt` sesuai ADR.
   - Menulis JVM unit tests baru di `app/src/test/java/com/feurtube/app/core/` untuk seluruh skenario transisi state (`AC-01`..`AC-05`, `EC-01`..`EC-06`).
3. **T3 — Architecture Code Review (`architect`)** *(Dependensi: T2)*
   - Review implementasi menggunakan `code-review-checklist.md` (kesesuaian kontrak, keamanan JS bridge, ProGuard, bebas memory leak, cakupan unit test).
4. **T4 — QA Static Contract Suite & Physical Smoke Matrix (`qa-tester`)** *(Dependensi: T3)*
   - Membuat & menjalankan `tests/test_qa_contracts.py` (Python 3 stdlib `unittest`) yang memverifikasi seluruh `AC-01`..`AC-06` dan `EC-01`..`EC-06`.
   - Menyusun **Live-Staging Smoke Matrix** perangkat fisik untuk Gate #2 dan menerbitkan laporan QA (`docs/qa/QA_REPORT_KEEP_SCREEN_ON.md`).
5. **T5 — CI/CD Verification & Release Readiness (`devops`)** *(Dependensi: T4)*
   - Mengintegrasikan eksekusi Python static contract test suite ke `.github/workflows/build.yml` dan `.github/workflows/release.yml`.
   - Membuat & menjalankan `tests/test_devops_contracts.py` (termasuk validasi struktur YAML, `permissions`, dan `needs` DAG).
   - Menyusun catatan kesiapan release & handoff manual (`docs/devops/DEPLOYMENT_LOG.md`).

---

## 8. Komposisi Tim (`team_plan`)
Proyek ini difokuskan pada aplikasi Android Kotlin existing tanpa perubahan desain visual baru dan tanpa backend/database, sehingga komposisi tim di-right-size menjadi **4 role aktif**:
- **Architect (1):** ADR, kontrak JS-to-Native bridge, Surface Compatibility Impact Matrix, dan Code Review.
- **Mobile (1):** Implementasi Android/Kotlin, injeksi JS playback observer, dan JVM unit tests.
- **QA-Tester (1):** Static Contract Test Suite (`tests/test_qa_contracts.py`), verifikasi `AC-01`..`AC-06` & `EC-01`..`EC-06`, serta Live-Staging Smoke Matrix perangkat fisik.
- **DevOps (1):** Integrasi static contract tests ke CI/CD (`build.yml` & `release.yml`), validasi DAG workflow (`tests/test_devops_contracts.py`), dan handoff release.
- **UI/UX (0), Backend (0), Frontend (0), Data-Engineer (0):** Tidak diperlukan untuk scope ini.
