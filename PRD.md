# PRD: Perbaikan Menyeluruh Background Playback (Layar Mati) & Keep-Screen-On Saat Video Aktif (FeurTube)

## 1. Ringkasan Eksekutif & Diagnosis Akar Masalah (v0.1.2)
Pengguna melaporkan bahwa pada **FeurTube v0.1.2** (`com.feurtube.app`), dua fitur inti pemutaran video **belum berjalan di perangkat Android nyata**:
1. **Background Playback saat layar dimatikan:** Ketika pengguna menekan tombol Power untuk mematikan layar saat video sedang diputar, pemutaran berhenti/mati alih-alih terus berjalan.
2. **Keep Screen On (Stay Awake) saat video aktif:** Ketika video sedang diputar di layar (inline maupun fullscreen), layar tetap terkena *idle screen timeout* dan mati/sleep sendiri — padahal layar **tidak boleh sleep** selama video aktif berjalan, dan **hanya boleh sleep** jika pengguna menekan tombol Power sendiri (dengan kondisi video tetap berjalan di background) atau ketika video dijeda/berhenti.

### Akar Masalah Teknis pada v0.1.2
1. **Desinkronisasi JS–Native pada `Keep-Screen-On`:**
   - `MainActivity.onPageStarted()` memanggil `playbackWakeController.onPageNavigationStarted()` (mereset state native `isVideoPlaying = false`), tetapi `YouTubeScriptBuilder.kt` masih menyimpan `lastReportedPlaying = true` dan `onPageFinished` memanggil `syncPlaybackState(false)` (bukan force-sync). Akibatnya, setelah navigasi/redirect SPA atau reload parsial, bridge tidak pernah mengirim ulang `onPlaybackStateChanged(true)` sehingga `FLAG_KEEP_SCREEN_ON` tetap `false`.
   - Penerapan hanya di `window.addFlags(FLAG_KEEP_SCREEN_ON)` tanpa sinkronisasi `keepScreenOn` pada view aktif (`rootContainer`/`webView`/`fullscreenContainer`), serta `chromeContainer.visibility = View.GONE` saat fullscreen yang berpotensi men-throttle JS timer di Chromium WebView.
   - R8/ProGuard di `app/proguard-rules.pro` hanya menggunakan `-keepclassmembers` tanpa `-keep class com.feurtube.app.web.FeurTubeJsBridge` eksplisit untuk menjamin stabilitas bridge di Release APK.
2. **Background Playback Dihentikan OS & Chromium WebView saat Screen Off:**
   - Tidak ada **Android Foreground Service** (`foregroundServiceType="mediaPlayback"`) sehingga Android 8–15 (`minSdk=26`, `targetSdk=35`) langsung membekukan proses WebView / men-throttle audio setelah `Activity.onStop()` saat layar mati.
   - Tidak ada **`PowerManager.PARTIAL_WAKE_LOCK`** (CPU-only) yang terikat ke sesi background playback aktif sehingga CPU masuk deep-sleep setelah layar mati dan audio decoding terhenti.
   - `FeurWebView` hanya meng-override `onWindowVisibilityChanged`, belum melindungi `dispatchWindowVisibilityChanged` / `onVisibilityChanged` serta tidak ada mekanisme *auto-resume guard* di JS ketika Chromium/YouTube otomatis mem-pause `<video>` karena hilangnya Surface saat screen off (termasuk saat video sedang fullscreen) atau event `webkitvisibilitychange`/`pagehide`/`blur`.

---

## 2. Scope & Non-Goals

### In-Scope
1. **Reliable Active-Video Keep-Screen-On (`FLAG_KEEP_SCREEN_ON` + View-Level Guard):**
   - Menjaga layar tetap menyala selama ada `<video>` aktif yang benar-benar sedang diputar (inline maupun fullscreen) melalui `window.addFlags(FLAG_KEEP_SCREEN_ON)` **dan** sinkronisasi `keepScreenOn` pada container/view terkait di UI thread.
   - Memperbaiki desinkronisasi JS–Native: `onPageFinished` dan `onResume` wajib memicu force-sync (`__feurtubeSyncPlayback(true)`), dan deteksi playback JS diperkuat (termasuk `timeupdate`/`playing` fallback + reset `lastReportedPlaying` saat re-sync/navigasi).
   - Tetap melepaskan keep-screen-on seketika saat video di-pause, selesai (`ended`), error/emptied, berpindah ke halaman non-video, atau masuk `blockedOverlay`.
   - Memastikan tombol **Power fisik** selalu dapat mematikan layar secara langsung (dilarang keras menggunakan screen wake lock seperti `SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, atau `ACQUIRE_CAUSES_WAKEUP`).
2. **True Background Playback Saat Layar Dimatikan (Screen Off):**
   - Menambahkan **Foreground Service** khusus pemutaran media (`BackgroundPlaybackService`, `android:foregroundServiceType="mediaPlayback"`) lengkap dengan Notification Channel media & `MediaSession` bawaan Android SDK (`android.media.session.MediaSession`, tanpa dependensi eksternal baru) agar proses dan WebView renderer tetap hidup saat layar dimatikan.
   - Menggunakan **`PowerManager.PARTIAL_WAKE_LOCK`** (CPU-only, BUKAN screen wake lock) yang hanya dipegang saat background playback aktif dan selalu dilepas dengan aman saat playback berhenti/pause/service destroy (dilengkapi safety timeout).
   - Memperkuat `FeurWebView` (`onWindowVisibilityChanged`, `dispatchWindowVisibilityChanged`, `onVisibilityChanged`) agar WebView tidak menghentikan pipeline media saat window menjadi `GONE`/`INVISIBLE` ketika `backgroundPlaybackEnabled == true`.
   - Memperkuat `YouTubeScriptBuilder.kt`: menekan `visibilitychange`, `webkitvisibilitychange`, `pagehide`, `blur`, dan `freeze` saat `backgroundPlayback == true`, serta menambahkan **Screen-Off Auto-Resume Guard** (membedakan pause manual oleh interaksi pengguna vs pause otomatis oleh sistem/WebView saat layar mati, lalu otomatis memanggil `video.play()` jika pause dipicu oleh transisi screen-off).
   - Menangani transisi screen-off saat video dalam mode **Fullscreen** dengan aman agar hilangnya fullscreen Surface tidak memutus audio.
3. **Manifest, ProGuard & Pure-Kotlin Policy Layer:**
   - Memperbarui `app/src/main/AndroidManifest.xml` dengan izin minimal yang sah untuk Android 8–15 (`FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PLAYBACK`, `WAKE_LOCK` khusus `PARTIAL_WAKE_LOCK`, `POST_NOTIFICATIONS` opsional/graceful untuk API 33+).
   - Memperkuat `app/proguard-rules.pro` agar `FeurTubeJsBridge` dan seluruh `@JavascriptInterface` method aman di Release build (R8 minify).
   - Memperluas pure-Kotlin state controller (`PlaybackWakeController` dan/atau `BackgroundPlaybackPolicy`) sehingga seluruh keputusan keep-screen-on dan siklus hidup Foreground Service dapat diuji 100% di JVM tanpa mock Android framework.
4. **Verifikasi & Pengujian Menyeluruh:**
   - Memperbarui & menambah JVM unit tests di `app/src/test/java/com/feurtube/app/core/`.
   - Memperbarui & menambah Static Contract & Behavioral Test Suite di `tests/test_qa_contracts.py` dan `tests/test_devops_contracts.py` (memastikan 100% PASS tanpa regresi dan menjaga Dual-Mode YAML Parser Parity).
   - Menyusun Live-Staging Smoke Matrix perangkat fisik (Gate #2) di `docs/qa/QA_REPORT_KEEP_SCREEN_ON.md` dan pembaruan kesiapan rilis di `docs/devops/DEPLOYMENT_LOG.md`.

### Non-Goals
- Tidak mengubah desain visual monokrom (`MonochromeTokens.kt`, `SettingsDialog.kt` layout/tema, atau bottom navigation).
- Tidak menambahkan library pihak ketiga berat (seperti ExoPlayer/Media3) — tetap menggunakan `WebView` + Android Framework SDK bawaan agar ukuran APK tetap ramping.
- Tidak mengubah daftar filter ad-blocking, telemetry, atau alur Google Sign-In/cookie (`RequestFilter.kt`).
- Tidak mengotomatiskan `git push` atau pembuatan GitHub PR dari dalam sandbox (dikelola oleh gitflow / handoff manual).

---

## 3. User Stories
- **US-01 (Layar Tetap Menyala Saat Menonton):** Sebagai pengguna FeurTube, saat saya memutar video YouTube (baik inline maupun fullscreen), saya ingin layar ponsel tetap menyala terus-menerus tanpa mati/sleep otomatis mengikuti screen timeout sistem.
- **US-02 (Matikan Layar Manual + Audio Tetap Jalan):** Sebagai pengguna FeurTube, saat saya menekan tombol Power untuk mematikan layar secara manual, saya ingin layar segera mati/sleep namun video/audio tetap berjalan lancar tanpa terputus atau berhenti.
- **US-03 (Layar Kembali Sleep Saat Video Dijeda/Selesai):** Sebagai pengguna FeurTube, saat saya menekan pause, video selesai, atau saya berpindah ke halaman Search/Subscriptions, saya ingin layar kembali mengikuti timeout normal sistem agar baterai tidak boros.

---

## 4. Acceptance Criteria (AC)

| ID | Kriteria Penerimaan (Terukur & Dapat Diuji QA) |
|---|---|
| **AC-01** | **Active Video Keeps Screen Awake (Inline & Fullscreen, Zero Desync):** Selama video sedang aktif diputar (`isVideoPlaying == true`, `isActivityResumed == true`, `!isBlockedOverlayVisible`), `MainActivity` mengaktifkan `WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON` **dan** sinkronisasi `keepScreenOn` pada view host (mencakup mode inline maupun fullscreen). `onPageFinished` dan `onResume` selalu memicu force-sync JS (`__feurtubeSyncPlayback(true)`) serta mereset deduplikasi JS bila perlu agar tidak terjadi desinkronisasi setelah `onPageStarted`. |
| **AC-02** | **Immediate Release on Pause/Ended/Non-Video/Blocked Overlay:** Ketika video dijeda (`pause`), selesai (`ended`), error/emptied, pengguna berpindah ke halaman non-video (SPA atau hard navigation), atau `blockedOverlay` tampil, `PlaybackWakeController` langsung menghasilkan `shouldKeepScreenOn == false` dan membersihkan `FLAG_KEEP_SCREEN_ON` serta view `keepScreenOn`. |
| **AC-03** | **Manual Power-Off Allowed & Background Playback Continues (Screen-Off Resilience):** Menekan tombol Power selalu langsung mematikan layar (dilarang keras menggunakan `SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, atau `ACQUIRE_CAUSES_WAKEUP`). Ketika `backgroundPlayback == true` dan video sedang diputar, transisi `onPause`/`onStop`/screen-off mempertahankan pemutaran melalui: (1) `BackgroundPlaybackService` (`foregroundServiceType="mediaPlayback"`), (2) `PARTIAL_WAKE_LOCK` (CPU-only) yang terkelola aman, (3) proteksi visibilitas `FeurWebView` (`onWindowVisibilityChanged` & `dispatchWindowVisibilityChanged`), dan (4) JS visibility suppression + screen-off auto-resume guard. |
| **AC-04** | **Foreground Service & `PARTIAL_WAKE_LOCK` Lifecycle Hygiene:** `BackgroundPlaybackService` hanya aktif ketika `backgroundPlayback == true` dan playback sedang berjalan (atau saat transisi screen-off dengan video aktif), dan **wajib berhenti (`stopSelf` / `stopForeground`) serta melepas `PARTIAL_WAKE_LOCK`** seketika ketika video dijeda/selesai oleh pengguna, `backgroundPlayback` dimatikan, atau `MainActivity.onDestroy()` dipanggil. `PARTIAL_WAKE_LOCK` harus memiliki safety timeout (bukan acquire tanpa batas permanen) dan `isHeld` guard sebelum `release()`. |
| **AC-05** | **Android 8–15 Manifest, Notification & ProGuard Readiness:** `AndroidManifest.xml` mendeklarasikan `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PLAYBACK`, `WAKE_LOCK` (hanya untuk `PARTIAL_WAKE_LOCK`), `POST_NOTIFICATIONS`, serta mendaftarkan `BackgroundPlaybackService` dengan `android:exported="false"` dan `android:foregroundServiceType="mediaPlayback"`. `app/proguard-rules.pro` menjaga kelas `FeurTubeJsBridge` dan seluruh `@JavascriptInterface` method agar tidak rusak pada Release APK (`isMinifyEnabled = true`). |
| **AC-06** | **Pure-Kotlin Testable State Logic & JVM Unit Tests:** Seluruh transisi state `PlaybackWakeController` (termasuk keputusan `shouldKeepScreenOn` dan `shouldRunBackgroundService`) tetap berupa pure Kotlin tanpa dependensi `android.*`/`androidx.*`, dilengkapi JVM unit tests lengkap di `PlaybackWakeControllerTest.kt` dan `RequestFilterAndScriptTest.kt`. |
| **AC-07** | **Zero-Regression Static Contract, Behavioral & CI/CD Verification:** `python3 -m unittest discover -s tests -v` lulus 100% (exit code `0`) mencakup seluruh kontrak `AC-01`..`AC-06` dan `EC-01`..`EC-07`, validasi keamanan/ProGuard/Manifest, Dual-Mode YAML/DAG CI/CD (`build.yml` & `release.yml`), serta dokumen `QA_REPORT_KEEP_SCREEN_ON.md` dan `DEPLOYMENT_LOG.md` diperbarui lengkap dengan Live-Staging Smoke Matrix Gate #2. |

---

## 5. Skenario Negatif & Edge Cases Terukur (EC)

| ID | Skenario Negatif / Edge Case | Perilaku yang Diharapkan |
|---|---|---|
| **EC-01** | **Navigasi/Redirect `onPageStarted` -> `onPageFinished` Saat Video Mulai Diputar (Desync Bug v0.1.2)** | Meskipun `onPageStarted` mereset native `isVideoPlaying = false`, saat `onPageFinished` selesai atau `timeupdate`/`playing` terpicu, JS melakukan force-sync (`__feurtubeSyncPlayback(true)`) sehingga native langsung kembali menerima `true` dan mengaktifkan `FLAG_KEEP_SCREEN_ON` (tidak pernah stuck di `false`). |
| **EC-02** | **Pause Sistem Saat Screen-Off vs Pause Manual Oleh Pengguna** | Jika pengguna menekan tombol Power saat video sedang play (`backgroundPlayback == true`) dan Chromium/YouTube men-trigger `pause` otomatis akibat hilangnya Surface/window focus dalam jendela transisi screen-off, auto-resume guard memanggil `video.play()` secara otomatis. Sebaliknya, jika pengguna sendiri menekan tombol Pause di player atau di notifikasi MediaSession, auto-resume guard **tidak** memaksa play kembali. |
| **EC-03** | **Screen-Off Saat Video Sedang dalam Mode Fullscreen (`customView != null`)** | Ketika pengguna menekan tombol Power saat menonton dalam mode fullscreen dengan `backgroundPlayback == true`, layar mati segera, audio tetap berjalan mulus tanpa terputus oleh hilangnya fullscreen SurfaceView, dan saat layar dinyalakan kembali, state keep-screen-on langsung tersinkronisasi ulang via force-sync. |
| **EC-04** | **`backgroundPlayback == false` Saat Layar Dimatikan / Pindah Aplikasi** | Ketika pengguna menonaktifkan `Background playback` di Settings lalu menekan Power atau berpindah aplikasi: `BackgroundPlaybackService` tidak dijalankan (atau segera dihentikan), `PARTIAL_WAKE_LOCK` tidak dipegang, `webView.onPause()` dipanggil, `FLAG_KEEP_SCREEN_ON` dibersihkan, dan audio berhenti. |
| **EC-05** | **Video Berakhir (`ended`) Saat Layar Mati (Background Playback)** | Ketika video habis durasinya saat layar mati, JS mendeteksi `ended` -> mengirim `onPlaybackStateChanged(false)` -> `BackgroundPlaybackService` segera berhenti & melepas `PARTIAL_WAKE_LOCK`; saat layar dinyalakan lagi, force-sync memastikan `FLAG_KEEP_SCREEN_ON` tetap `false` sehingga layar dapat sleep normal. |
| **EC-06** | **Izin `POST_NOTIFICATIONS` Ditolak Pengguna (Android 13+ / API 33–35)** | `BackgroundPlaybackService` tetap berhasil berjalan sebagai Foreground Service (`startForeground` dengan `FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK` tanpa crash `SecurityException` atau `ForegroundServiceStartNotAllowedException`), dan aplikasi tetap stabil tanpa crash meskipun notifikasi tidak tampil di status bar. |
| **EC-07** | **Larangan Screen WakeLock & Teardown Aman (`blockedOverlay` / `onDestroy`)** | Kode produksi dilarang keras mengandung `SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, atau `ACQUIRE_CAUSES_WAKEUP`. Saat `blockedOverlay` muncul atau `MainActivity.onDestroy()` dipanggil, `FLAG_KEEP_SCREEN_ON` dibersihkan, `BackgroundPlaybackService` dihentikan, `PARTIAL_WAKE_LOCK` dilepas, JS interface dicabut, dan event susulan menjadi no-op. |

---

## 6. Risiko & Mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| **Keterbatasan Sandbox (Tanpa Android SDK/Gradle Lokal, Tanpa Perangkat Fisik, & Tanpa Remote `git push`/`gh`)** | Tidak dapat mengeksekusi `./gradlew testDebugUnitTest`, `./gradlew assembleRelease`, atau menguji tombol Power/WebView live `m.youtube.com` secara langsung di dalam sandbox. | Wajibkan pure-Kotlin state controller + JVM unit test lengkap + Python 3 stdlib Static Contract & Behavioral Test Suite (`python3 -m unittest discover -s tests -v`), serta catat eksplisit status `EXECUTED`, `AUTOMATED_BY_GITFLOW`, dan **Mandatory Live-Staging Smoke Matrix (Gate #2)** pada perangkat Android fisik (termasuk Release APK) di `QA_REPORT_KEEP_SCREEN_ON.md` dan `DEPLOYMENT_LOG.md`. |
| **Perbedaan Perilaku OEM & Android 14/15 (`ForegroundServiceStartNotAllowedException`)** | Memanggil `startForegroundService()` saat app sudah masuk background penuh pada Android 12–15 dapat melempar exception dan membuat aplikasi crash. | Mulai `BackgroundPlaybackService` secara proaktif saat video aktif diputar di foreground (sebelum/saat `onPause` masih memiliki foreground privilege) dan bungkus pemanggilan start/foreground dengan `try/catch` defensif (`ForegroundServiceStartNotAllowedException` / `SecurityException`). |
| **Risiko Kebocoran `PARTIAL_WAKE_LOCK` (Battery Drain)** | Jika `PARTIAL_WAKE_LOCK` lupa dilepas, CPU tidak akan pernah sleep. | Wajib gunakan `acquire(timeoutMs)` dengan batas waktu aman (refresh berkala hanya selama playback aktif), selalu cek `if (wakeLock.isHeld) wakeLock.release()` di `stopPlayback`/`onDestroy`, dan matikan service otomatis begitu `isVideoPlaying == false`. |
| **Perubahan DOM / Event `m.youtube.com` Pihak Ketiga** | Selector atau perilaku pause otomatis YouTube mobile dapat berubah sewaktu-waktu. | Gunakan capture-phase HTML5 standard `<video>` events (`play`, `playing`, `pause`, `ended`, `timeupdate`, `emptied`, `error`), `MutationObserver`, dan fallback sweep interval, serta dokumentasikan verifikasi live `m.youtube.com` di Smoke Matrix Gate #2. |

---

## 7. Backlog Teknis Terurut (Bebas Dependensi Sirkular)

1. **T1 — Architecture & Root-Cause Fix Design (`architect`)** *(Dependensi: Gate #1 Approved)*
   - Menyusun ADR pembaruan di `docs/ARCHITECTURE.md` yang menetapkan:
     - Desain `BackgroundPlaybackService` (`mediaPlayback` Foreground Service + `MediaSession` + `PARTIAL_WAKE_LOCK` CPU-only dengan timeout & lifecycle guard).
     - Pembaruan kontrak `PlaybackWakeController` (mengelola `shouldKeepScreenOn` + `shouldRunBackgroundService` secara pure-Kotlin).
     - Kontrak perbaikan desync JS–Native (`YouTubeScriptBuilder.kt` force-sync, visibility/pagehide/blur suppression, screen-off auto-resume guard), proteksi `FeurWebView`, dan handling fullscreen saat screen-off di `MainActivity.kt`.
     - Kontrak `AndroidManifest.xml`, `app/proguard-rules.pro`, serta Surface Compatibility Impact Matrix.
2. **T2 — Android Kotlin & JS Implementation + JVM Unit Tests (`mobile`)** *(Dependensi: T1)*
   - Mengimplementasikan `BackgroundPlaybackService.kt`, memperbarui `PlaybackWakeController.kt`, `MainActivity.kt`, `FeurWebView.kt`, `YouTubeScriptBuilder.kt`, `AndroidManifest.xml`, dan `app/proguard-rules.pro`.
   - Memperbarui dan menambah JVM unit tests di `PlaybackWakeControllerTest.kt` dan `RequestFilterAndScriptTest.kt` mencakup seluruh `AC-01`..`AC-06` dan `EC-01`..`EC-07`.
3. **T3 — Architecture Code Review (`architect`)** *(Dependensi: T2)*
   - Mereview seluruh perubahan Kotlin, JS, Manifest, ProGuard, dan JVM unit test menggunakan `code-review-checklist.md` (memastikan zero screen wake lock, zero leak, main-thread safety, dan Android 14/15 FGS compliance).
4. **T4 — QA Verification & Static Contract Suite (`qa-tester`)** *(Dependensi: T3)*
   - Memperbarui `tests/test_qa_contracts.py` untuk memverifikasi seluruh `AC-01`..`AC-07` dan `EC-01`..`EC-07` (termasuk behavioral model `PlaybackWakeController`, kontrak `BackgroundPlaybackService`, larangan screen wake lock, JS auto-resume guard, dan zero regresi pada suite existing).
   - Memperbarui `docs/qa/QA_REPORT_KEEP_SCREEN_ON.md` lengkap dengan Live-Staging Smoke Matrix perangkat fisik (Gate #2) termasuk verifikasi Release APK & Android 13–15.
5. **T5 — DevOps Release & CI/CD Readiness Verification (`devops`)** *(Dependensi: T4)*
   - Memperbarui `tests/test_devops_contracts.py` agar selaras dengan kontrak Manifest/ProGuard baru (izin `FOREGROUND_SERVICE_MEDIA_PLAYBACK` + larangan screen wake lock) tanpa melemahkan validasi CI/CD DAG (`build.yml` & `release.yml`).
   - Menjalankan full suite `python3 -m unittest discover -s tests -v` hingga exit `0` dan memperbarui `docs/devops/DEPLOYMENT_LOG.md` dengan handoff manual Gate #2 dan prosedur rollback.

---

## 8. Komposisi Tim (`team_plan`)
Scope proyek ini berfokus pada perbaikan native Android Kotlin/WebView/Foreground Service, kontrak arsitektur, pengujian QA menyeluruh, dan kesiapan release CI/CD (tanpa perubahan UI monokrom, backend server, frontend web, atau data pipeline). Oleh karena itu komposisi tim di-right-size menjadi **4 role aktif**:
- **Architect (1):** ADR & desain teknis perbaikan Background Playback + Keep-Screen-On, serta Code Review (`T1`, `T3`).
- **Mobile (1):** Implementasi Kotlin Android (`BackgroundPlaybackService`, `PlaybackWakeController`, `MainActivity`, `FeurWebView`, `YouTubeScriptBuilder`, Manifest, ProGuard) dan JVM unit tests (`T2`).
- **QA-Tester (1):** Static contract & behavioral verification suite (`tests/test_qa_contracts.py`), negative/edge-case tests, dan QA Report + Live-Staging Smoke Matrix (`T4`).
- **DevOps (1):** Penyelarasan kontrak CI/CD & Manifest/ProGuard release readiness (`tests/test_devops_contracts.py`), full-suite gate check, dan `docs/devops/DEPLOYMENT_LOG.md` (`T5`).
- **UI/UX (0), Backend (0), Frontend (0), Data-Engineer (0):** Tidak diperlukan untuk scope ini.
