# QA Verification Report: Background Playback (Screen-Off) & Keep-Screen-On (FeurTube v0.1.3+)

**Project:** FeurTube (`com.feurtube.app`)  
**Scope:** `PRD.md` (`AC-01`..`AC-07`, `EC-01`..`EC-07`) & `docs/ARCHITECTURE.md §8` (`ADR-008`..`ADR-012`)  
**QA Engineer:** QA Tester / Quality Engineer  
**Test Suite:** [tests/test_qa_contracts.py](../../tests/test_qa_contracts.py) & [tests/workflow_dag_utils.py](../../tests/workflow_dag_utils.py) (Python 3 stdlib `unittest`)

---

## 1. Executive Summary & Release Readiness

- **Static Contract & Behavioral Verification (`tests/test_qa_contracts.py`):** **31 test cases** covering:
  - `AC-01`..`AC-07` (7 tests): dual-layer keep-screen-on (`FLAG_KEEP_SCREEN_ON` + view-level sync), JS–Native force-sync (`onPageFinished`/`onResume`/re-inject), `BackgroundPlaybackService` (`mediaPlayback` FGS + `MediaSession` + CPU-only `PARTIAL_WAKE_LOCK` with bounded timeout & `isHeld` guard), triple visibility guard in `FeurWebView`, Android 8–15 Manifest & R8 ProGuard hardening, pure-Kotlin `PlaybackWakeController` + JVM unit tests (`>= 12` tests), and Dual-Mode YAML/DAG parser parity.
  - `EC-01`..`EC-07` (7 tests): navigation desync recovery, screen-off auto-resume guard vs manual user/MediaSession pause, fullscreen screen-off resilience (`chromeContainer = INVISIBLE`), `backgroundPlayback = false` teardown, video ended while screen off, defensive `POST_NOTIFICATIONS` / Android 12–15 FGS exception handling, and strict ban on screen wake locks + blocked overlay / `onDestroy` teardown.
  - **Guardrails & Zero-Regression (17 tests):** WCAG 2.1 AA contrast ratios from `MonochromeTokens.kt`, performance anti-pattern ban scan, host-only allowlist spoofing tests, workflow YAML/DAG validation (+ negative DAG tests), and full Release Workflow `AC-01`..`AC-06` & `EC-01`..`EC-06` suite.
- **Bugs Found:** `0 Critical`, `0 Major`, `0 Minor`.
- **Handoff Notes:**
  1. **T5 (DevOps):** `tests/workflow_dag_utils.py` is ready for `tests/test_devops_contracts.py` to import (ADR-012). Note that `tests/test_devops_contracts.py` still contains the legacy v0.1.1 assertion `assertNotIn("android.permission.WAKE_LOCK", manifest_text)` which T5 must update to match ADR-009 (allow `WAKE_LOCK` strictly for CPU-only `PARTIAL_WAKE_LOCK` + enforce `FOREGROUND_SERVICE_MEDIA_PLAYBACK` + ban screen wake locks) before running the full `python3 -m unittest discover -s tests -v` gate.
  2. **Gate #2 (Physical Device Smoke Testing — Mandatory):** Because the execution sandbox has no Android SDK/Gradle runtime or physical Android device with live `m.youtube.com`, static contract tests cannot verify real Chromium surface detachment, Android 13–15 `WindowManagerService` screen timeout, or physical Power button interrupts. Complete the **Live-Staging Smoke Matrix** in Section 4 on a physical Android device (including Release APK) before final sign-off.

---

## 2. Acceptance Criteria & Edge Case Traceability Matrix

| ID | Requirement / Scenario | Verification Method | Status |
|---|---|---|---|
| **AC-01** | Active video keeps screen awake (dual-layer `FLAG_KEEP_SCREEN_ON` + view `keepScreenOn` for inline & fullscreen; force-sync on `onPageFinished`, `onResume`, & re-inject; `'timeupdate'` fallback) | `test_ac01_active_video_keeps_screen_awake_dual_layer_and_force_sync` + `PlaybackWakeControllerTest.ac01_*` | PASS (Static) |
| **AC-02** | Immediate release on `pause`/`ended`/`emptied`/`error`, SPA/hard navigation, & `blockedOverlay` | `test_ac02_release_keep_screen_on_on_pause_ended_and_spa_nav` + `PlaybackWakeControllerTest.ac02_*` | PASS (Static) |
| **AC-03** | Manual Power-off allowed (zero screen wake locks) & background playback continues via `BackgroundPlaybackService` (`mediaPlayback` FGS + `MediaSession` + `PARTIAL_WAKE_LOCK`), `FeurWebView` triple visibility guard, & JS visibility suppression | `test_ac03_manual_power_off_and_background_playback_resilience` + `PlaybackWakeControllerTest.ac03_*` | PASS (Static) |
| **AC-04** | `BackgroundPlaybackService` & `PARTIAL_WAKE_LOCK` lifecycle hygiene (bounded timeout, `setReferenceCounted(false)`, `isHeld` guard, teardown on stop/`onTaskRemoved`/`onDestroy`) | `test_ac04_foreground_service_and_partial_wake_lock_lifecycle_hygiene` + `PlaybackWakeControllerTest.backgroundService*` | PASS (Static) |
| **AC-05** | Android 8–15 Manifest (`FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PLAYBACK`, `WAKE_LOCK`, `POST_NOTIFICATIONS`, `exported="false"`, `foregroundServiceType="mediaPlayback"`) & ProGuard (`FeurTubeJsBridge` + `BackgroundPlaybackService`) | `test_ac05_android_manifest_notification_and_proguard_readiness` | PASS (Static) |
| **AC-06** | Pure-Kotlin `PlaybackWakeController` (zero `android.*`/`androidx.*` imports) + JVM unit tests (`>= 12` tests in `PlaybackWakeControllerTest.kt` + `RequestFilterAndScriptTest.kt`) | `test_ac06_pure_kotlin_controller_and_jvm_unit_tests` | PASS (Static) |
| **AC-07** | Zero-regression Static Contract Suite, ADR-008..ADR-012 docs, & Dual-Mode YAML/DAG parser parity (`PyYAML` vs `stdlib`) | `test_ac07_architecture_docs_and_dual_mode_yaml_parser_parity` + Release Workflow & Guardrail suites | PASS (Static; full-suite gate completed in T5) |
| **EC-01** | `onPageStarted` -> `onPageFinished` navigation desync fix & capture-phase `VIDEO` guard | `test_ec01_navigation_desync_fix_and_capture_phase_guard` | PASS (Static + Behavioral Model) |
| **EC-02** | Screen-off system pause auto-resume (bounded 3 retries) vs manual user/MediaSession pause + `isAnyVideoPlaying()` predicate | `test_ec02_screen_off_auto_resume_vs_manual_user_pause_and_predicate` | PASS (Static + Behavioral Model) |
| **EC-03** | Screen-off during Fullscreen (`chromeContainer = INVISIBLE`) preserves audio & re-syncs keep-screen-on on resume | `test_ec03_fullscreen_screen_off_resilience_and_resume_resync` | PASS (Static + Behavioral Model) |
| **EC-04** | `backgroundPlayback = false` stops FGS immediately & `onPause()` resets playback state | `test_ec04_background_playback_disabled_stops_service_and_clears_flag` | PASS (Static + Behavioral Model) |
| **EC-05** | Video ended while screen off stops FGS/releases wake lock & keeps `FLAG_KEEP_SCREEN_ON` off on resume | `test_ec05_video_ended_while_screen_off_stops_service_and_keeps_flag_off` | PASS (Static + Behavioral Model) |
| **EC-06** | `POST_NOTIFICATIONS` denied / Android 12–15 FGS restrictions handled defensively without crash | `test_ec06_post_notifications_denied_defensive_fgs_handling` | PASS (Static) |
| **EC-07** | Strict ban on screen wake locks (`SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, `ACQUIRE_CAUSES_WAKEUP`) + `blockedOverlay` & `onDestroy` teardown no-ops | `test_ec07_screen_wake_lock_ban_and_blocked_overlay_destroy_teardown` | PASS (Static + Behavioral Model) |

---

## 3. Additional Automated Quality Guardrails (Zero Regression)

1. **WCAG 2.1 AA Contrast Verification (`test_wcag_aa_contrast_ratios_from_monochrome_tokens`):** Programmatically verifies `>= 4.5:1` contrast across all 7 foreground/background token pairs in `MonochromeTokens.kt`.
2. **Performance Anti-Pattern Ban Scan (`test_performance_anti_pattern_ban_scan`):** Confirms zero occurrences of `backdrop-filter`, `FLAG_BLUR_BEHIND`, or `LayerDrawable` across all production `.kt` and `.xml` files.
3. **Host-Only Allowlist Security (`test_host_only_allowlist_negative_security_spoofing`):** Verifies `RequestFilter.isYouTubeHost` and `MainActivity.isGoogleAuthHost` reject path, query, suffix, userinfo (`@`), and malformed URL spoofing.
4. **Dual-Mode Workflow YAML/DAG Integrity (`tests/workflow_dag_utils.py`, `TestWorkflowStructuralAndDagContracts`, `TestReleaseWorkflow*`):** Verifies structural parity between PyYAML and Python 3 stdlib fallback modes, structured job `permissions`, `needs` DAG integrity (+ negative DAG tests), and full post-PR release automation (`resolve_release.py` & `generate_changelog.py`).

---

## 4. Mandatory Live-Staging Smoke Matrix (Physical Device — Gate #2)

> **Objective Boundary:** Static contract tests cannot verify live `m.youtube.com` DOM/event behavior, Android `WindowManagerService` idle screen timeout, OEM WebView surface detachment on screen-off, or Android 13–15 notification/FGS runtime behavior. Execute this checklist on a physical Android device (set System Screen Timeout to **15 seconds** or **30 seconds** before testing).

| # | Scenario | Preconditions | Steps | Expected Result | Pass/Fail |
|---|---|---|---|---|---|
| **SM-01** | **Inline Video Keeps Screen Awake (`AC-01`, `EC-01`)** | System screen timeout = 15s; `Background playback = ON` | Open a YouTube video inline (including via redirect/SPA navigation from Search/Subscriptions), play it, and do not touch the screen for **60 seconds**. | Screen stays bright and awake past the 15s timeout without dimming or sleeping. | [ ] |
| **SM-02** | **Fullscreen Video Keeps Screen Awake (`AC-01`, `EC-03`)** | System screen timeout = 15s | Enter fullscreen on an active playing video; wait **60 seconds** untouched. Exit fullscreen while still playing and wait **30 seconds**. | Screen stays awake in fullscreen and remains awake after exiting fullscreen. | [ ] |
| **SM-03** | **Manual Power-Off & Background Audio Continuity (`AC-03`, `EC-02`)** | `Background playback = ON` | While video is playing inline, press the physical **Power** button to turn off the screen. Wait **60 seconds**. | Screen turns off immediately; `BackgroundPlaybackService` media notification appears; audio continues playing smoothly without stopping. | [ ] |
| **SM-04** | **Screen-Off While in Fullscreen (`EC-03`)** | `Background playback = ON` | While video is playing in **fullscreen**, press the physical **Power** button. Wait **30 seconds**, then wake/unlock the device and wait **30 seconds** untouched. | Screen turns off immediately; audio continues uninterrupted through fullscreen Surface loss; on unlock, screen stays awake while video continues playing. | [ ] |
| **SM-05** | **Manual Pause vs System Auto-Resume (`AC-02`, `EC-02`)** | `Background playback = ON`; timeout = 15s | (a) Tap Pause in the player in foreground and wait **20s**. (b) Play video, press Power (screen off), tap **Pause** on the lockscreen MediaSession notification. | (a) Video stays paused (no auto-resume) and screen sleeps at 15s. (b) Audio stops immediately, does NOT auto-resume, and notification/service clears. | [ ] |
| **SM-06** | **Video Ends While Screen Off (`AC-04`, `EC-05`)** | `Background playback = ON`; short video (< 30s) | Play a short video, press **Power** to turn off screen, wait until the video finishes, then wake/unlock and wait **20 seconds** untouched. | FGS stops & notification clears when video ends; on wake, force-sync reconciles `ended` state and screen sleeps automatically at 15s. | [ ] |
| **SM-07** | **SPA Navigation to Non-Video Surface (`AC-02`, `EC-01`)** | System screen timeout = 15s | While video is playing, tap **Subscriptions** or **Search** in the bottom bar; wait **20 seconds** untouched. | Playback stops; FGS stops; screen sleeps automatically at 15s. | [ ] |
| **SM-08** | **Background Playback Disabled (`EC-04`)** | Settings → `Background playback = OFF` | Play a video, press **Power** button (or switch apps), then return to FeurTube and wait **20 seconds** untouched. | Audio pauses immediately on Power-off; no background FGS runs; on return, screen sleeps normally at 15s until user taps play. | [ ] |
| **SM-09** | **Android 13–15 `POST_NOTIFICATIONS` Denied (`EC-06`)** | Android 13, 14, or 15; deny Notification permission for FeurTube | Play a video with `Background playback = ON`, press **Power** button, and wait **30 seconds**. | App does NOT crash (`SecurityException` / `ForegroundServiceStartNotAllowedException`); audio continues playing in background. | [ ] |
| **SM-10** | **Blocked Surface Overlay & App Teardown (`EC-07`)** | Home Feed / Shorts blocked | While playing, navigate to a blocked surface so `blockedOverlay` appears; wait **20s**. Also swipe FeurTube away from Recents during background playback. | Overlay immediately releases keep-screen-on & stops FGS; swiping app from Recents stops FGS & releases `PARTIAL_WAKE_LOCK`. | [ ] |
| **SM-11** | **Release APK (R8/ProGuard) Verification (`AC-05`)** | Install **Release** APK (`assembleRelease`) | Repeat **SM-01**, **SM-03**, and **SM-05** on the minified/R8 Release APK. | `FeurTubeJsBridge` and `BackgroundPlaybackService` work identically to Debug build; keep-screen-on and background playback both function cleanly. | [ ] |
