# QA Verification Report: Keep Screen On During Active Video Playback (FeurTube)

**Project:** FeurTube (`com.feurtube.app`)  
**Scope:** `PRD.md` (`AC-01`..`AC-06`, `EC-01`..`EC-06`) & `docs/ARCHITECTURE.md` (`ADR-001`..`ADR-003`)  
**QA Engineer:** QA Tester / Quality Engineer  
**Test Suite:** [tests/test_qa_contracts.py](../../tests/test_qa_contracts.py) (Python 3 stdlib `unittest`)

---

## 1. Executive Summary & Release Readiness

- **Static Contract & Behavioral Verification:** All `AC-01`..`AC-06` and `EC-01`..`EC-06` requirements are verified by automated static contract tests + deterministic behavioral models in `tests/test_qa_contracts.py` (18 test cases covering acceptance criteria, edge cases, WCAG 2.1 AA contrast ratios, performance anti-patterns, host-only allowlist security spoofing, and workflow YAML/DAG validation).
- **Bugs Found:** `0 Critical`, `0 Major`, `0 Minor`.
- **Handoff Notes:**
  1. **T5 (DevOps):** `.github/workflows/build.yml` and `.github/workflows/release.yml` currently pass YAML/DAG structural validation and run `./gradlew testDebugUnitTest`, and are ready for DevOps to wire `python3 -m unittest discover -s tests -v` as Gate #1 alongside the `concurrency` and per-job `permissions` matrix defined in `docs/ARCHITECTURE.md §4`.
  2. **Gate #2 (Physical Device Smoke Testing):** Because the execution sandbox has no Android SDK/Gradle runtime or live `m.youtube.com` browser session, static contract tests cannot observe real third-party DOM/media event behavior or hardware Power button interactions. Complete the **Live-Staging Smoke Matrix** in Section 4 on a physical Android device before final release sign-off.

---

## 2. Acceptance Criteria & Edge Case Traceability Matrix

| ID | Requirement / Scenario | Verification Method | Status |
|---|---|---|---|
| **AC-01** | Active video keeps screen awake (`FLAG_KEEP_SCREEN_ON` on `MainActivity.window` for inline & fullscreen) | `test_ac01_active_video_keeps_screen_awake_window_flag` + `PlaybackWakeControllerTest.ac01_*` | PASS (Static) |
| **AC-02** | Release `FLAG_KEEP_SCREEN_ON` on `pause`/`ended`/`emptied`/`error` & SPA/hard navigation | `test_ac02_release_keep_screen_on_on_pause_ended_and_spa_nav` + `PlaybackWakeControllerTest.ac02_*` | PASS (Static) |
| **AC-03** | Manual Power-off allowed (no `WAKE_LOCK`) & background playback continues when enabled | `test_ac03_manual_power_off_and_background_playback_contract` + `PlaybackWakeControllerTest.ac03_*` | PASS (Static) |
| **AC-04** | Idempotent & deduplicated JS observer + `@JavascriptInterface` + ProGuard + clean `onDestroy` teardown | `test_ac04_idempotent_deduplicated_js_bridge_and_proguard` | PASS (Static) |
| **AC-05** | Pure-Kotlin `PlaybackWakeController` (zero `android.*`/`androidx.*` imports) + JVM unit tests | `test_ac05_pure_kotlin_controller_and_jvm_unit_tests` | PASS (Static) |
| **AC-06** | Static contract test suite & CI/CD workflow structural/DAG readiness | `test_ac06_architecture_and_manifest_hardening_preserved` + `TestWorkflowStructuralAndDagContracts` | PASS (Static; CI step wiring in T5) |
| **EC-01** | Dynamic `<video>` replacement & SPA capture-phase event handling | `test_ec01_dynamic_video_replacement_and_capture_phase_guard` | PASS (Static) |
| **EC-02** | Paused, ended, emptied (`readyState == 0`), errored, or empty DOM predicate | `test_ec02_video_predicate_positive_and_negative_cases` | PASS (Static) |
| **EC-03** | Manual Power-off (`backgroundPlayback = true`) -> Screen-on ground-truth JS force-sync | `test_ec03_power_off_and_resume_ground_truth_resync` | PASS (Static) |
| **EC-04** | `backgroundPlayback = false` -> `onPause()` resets playback state & clears flag | `test_ec04_background_playback_disabled_resets_state` | PASS (Static) |
| **EC-05** | Fullscreen enter/exit preserves playback wake state without spurious resets | `test_ec05_fullscreen_transitions_preserve_playback_state` | PASS (Static) |
| **EC-06** | Blocked surface overlay & `onDestroy()` reset state and ignore subsequent events | `test_ec06_blocked_overlay_and_destroy_reset_and_noop` | PASS (Static) |

---

## 3. Additional Automated Quality Guardrails

1. **WCAG 2.1 AA Contrast Verification (`test_wcag_aa_contrast_ratios_from_monochrome_tokens`):** Programmatically parses ARGB tokens from `MonochromeTokens.kt` and verifies `>= 4.5:1` contrast ratio across all 7 foreground/background pairs (`ON_SURFACE` & `ON_SURFACE_VARIANT` on `SURFACE`/`SURFACE_CONTAINER`/`SURFACE_CONTAINER_HIGH`, plus `ON_PRIMARY` on `PRIMARY`).
2. **Performance Anti-Pattern Ban Scan (`test_performance_anti_pattern_ban_scan`):** Confirms zero occurrences of `backdrop-filter`, `FLAG_BLUR_BEHIND`, or `LayerDrawable` across all production `.kt` and `.xml` files.
3. **Host-Only Allowlist Security (`test_host_only_allowlist_negative_security_spoofing`):** Verifies `RequestFilter.isYouTubeHost` and `MainActivity.isGoogleAuthHost` resist path, query, suffix, userinfo (`@`), and malformed URL spoofing.
4. **GitHub Actions YAML & DAG Integrity (`TestWorkflowStructuralAndDagContracts`):** Parses all `.github/workflows/*.yml`, validates `needs` DAG (anti-dangling, anti-self-loop, anti-cycle, `needs.<job>.*` refs), verifies no duplicate step names, and runs negative unit tests against malformed workflow graphs.

---

## 4. Mandatory Live-Staging Smoke Matrix (Physical Device — Gate #2)

> **Objective Boundary:** Static contract tests cannot verify live `m.youtube.com` DOM/event behavior, Android `WindowManagerService` idle screen timeout, or physical Power button hardware interrupts. Execute this checklist on a physical Android device (set System Screen Timeout to **15 seconds** or **30 seconds** before testing).

| # | Scenario | Preconditions | Steps | Expected Result | Pass/Fail |
|---|---|---|---|---|---|
| **SM-01** | **Inline Video Keeps Screen Awake (`AC-01`)** | System screen timeout = 15s; `Background playback = ON` | Open a YouTube video in inline mode, play it, and do not touch the screen for **60 seconds**. | Screen stays bright and awake past the 15s timeout without dimming/locking. | [ ] |
| **SM-02** | **Fullscreen Video Keeps Screen Awake (`AC-01`, `EC-05`)** | System screen timeout = 15s | Tap fullscreen on an active playing video; wait **60 seconds** without touching the screen. Then exit fullscreen while still playing and wait **30 seconds**. | Screen stays awake in fullscreen and remains awake after exiting fullscreen. | [ ] |
| **SM-03** | **Manual Power-Off & Background Playback (`AC-03`, `EC-03`)** | `Background playback = ON` | While video is playing, press the physical **Power** button. Wait **20 seconds**. | Screen turns off immediately; video audio continues playing smoothly with screen off. | [ ] |
| **SM-04** | **Screen-On Re-Sync After Video Ends in Background (`EC-03`)** | `Background playback = ON`; short video (< 30s) | Play a short video, press **Power** to turn off screen, wait until the video finishes, then wake/unlock the device and wait **20 seconds** without touching the screen. | JS force-sync (`__feurtubeSyncPlayback(true)`) reconciles `ended` state; screen turns off automatically after the 15s timeout. | [ ] |
| **SM-05** | **Pause / Ended Releases Keep-Screen-On (`AC-02`, `EC-02`)** | System screen timeout = 15s | Pause a playing video (both inline and fullscreen) and do not touch the screen for **20 seconds**. | Screen dims and turns off automatically at the 15s system timeout. | [ ] |
| **SM-06** | **SPA Navigation to Non-Video Surface (`AC-02`, `EC-01`)** | System screen timeout = 15s | While video is playing, tap **Subscriptions** or **Search** in the bottom bar; wait **20 seconds** without touching the screen. | Playback stops / no active `<video>`; screen turns off automatically at the 15s timeout. | [ ] |
| **SM-07** | **Background Playback Disabled (`EC-04`)** | Settings → `Background playback = OFF` | Play a video, press **Power** button (or switch apps), then return to FeurTube and wait **20 seconds** without tapping play. | Audio pauses immediately on Power-off; on return, screen turns off normally at 15s timeout until user resumes playback. | [ ] |
| **SM-08** | **Blocked Surface Overlay (`EC-06`)** | Home Feed / Shorts blocked | While a video is playing, navigate to a blocked surface (e.g., `/shorts/...` with `Block` mode) so `blockedOverlay` appears; wait **20 seconds**. | Blocked overlay appears; screen turns off normally at 15s timeout. | [ ] |
| **SM-09** | **Release Build ProGuard / JS Bridge Check (`AC-04`)** | Install **Release** APK (`assembleRelease`) | Repeat **SM-01** and **SM-05** on the minified/R8 Release APK. | `FeurTubeJsBridge.onPlaybackStateChanged` is retained by ProGuard; keep-screen-on activates on play and releases on pause. | [ ] |
