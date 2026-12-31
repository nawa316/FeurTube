# FeurTube Deployment & Release Readiness Log

**Project:** FeurTube (`com.feurtube.app`, `proj-7eb071e7`)  
**Release Scope:** Background Playback (Screen-Off) & Keep-Screen-On Root-Cause Fix (v0.1.3+, `AC-01`..`AC-07`, `EC-01`..`EC-07`, `ADR-008`..`ADR-012`) + Automated Post-PR Release Pipeline  
**References:** [PRD.md](../../PRD.md), [docs/ARCHITECTURE.md](../ARCHITECTURE.md), [docs/qa/QA_REPORT_KEEP_SCREEN_ON.md](../qa/QA_REPORT_KEEP_SCREEN_ON.md), [docs/qa/QA_REPORT_RELEASE_WORKFLOW.md](../qa/QA_REPORT_RELEASE_WORKFLOW.md)

---

## 1. Execution Status Breakdown

### A. `EXECUTED` (Implemented & Verified in Sandbox)
1. **Shared Dual-Mode YAML/DAG & DevOps Contract Hardening (`tests/test_devops_contracts.py`, `tests/workflow_dag_utils.py`):**
   - Refactored `tests/test_devops_contracts.py` to import the shared `parse_workflow_jobs` and `validate_needs_dag` utilities from `tests/workflow_dag_utils.py` (ADR-012), eliminating parser duplication and validating both PyYAML and Python 3 stdlib modes.
   - Updated Android release security hardening contracts to enforce ADR-009: requires `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PLAYBACK`, `WAKE_LOCK`, and `POST_NOTIFICATIONS` in `AndroidManifest.xml`, enforces `BackgroundPlaybackService` (`android:exported="false"`, `android:foregroundServiceType="mediaPlayback"`), enforces CPU-only `PowerManager.PARTIAL_WAKE_LOCK` with bounded timeout (`acquire(WAKE_LOCK_TIMEOUT_MS)`) and `lock.isHeld` release guard, strictly bans screen wake locks (`SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, `ACQUIRE_CAUSES_WAKEUP`) across all Kotlin sources, and verifies R8/ProGuard retention of `FeurTubeJsBridge` and `BackgroundPlaybackService`.
2. **CI/CD Pipeline & Post-PR Release Readiness (`.github/workflows/build.yml`, `.github/workflows/release.yml`):**
   - Confirmed least-privilege top-level permissions (`contents: read` on both workflows; `contents: write` strictly scoped to the `release` job in `release.yml`).
   - Confirmed standard concurrency policies (`build.yml`: `cancel-in-progress: true`; `release.yml`: `cancel-in-progress: false`) and valid 2-job DAG (`prepare` -> `release`).
   - Confirmed deterministic verification gate order: `python3 -m unittest discover -s tests -v` -> `./gradlew testDebugUnitTest --stacktrace` -> `./gradlew assembleDebug` / `assembleRelease` -> `resolve_release.py` & `generate_changelog.py` -> `softprops/action-gh-release@v2`.
   - Confirmed zero plaintext secret logging and optional release keystore decoding via environment variables.
3. **Full-Suite Static Contract Gate (`python3 -m unittest discover -s tests -v`):**
   - **EXECUTED (exit=0):** `python3 -m unittest discover -s tests -v` returned `exit=0` with 0 failures in the WorkspaceSandbox, covering both `tests/test_devops_contracts.py` and `tests/test_qa_contracts.py` (38 static contract & unit tests). The same command is enforced as Gate #1 in `.github/workflows/build.yml` and `.github/workflows/release.yml` before `./gradlew testDebugUnitTest` and APK assembly.
4. **APK Release Metadata Alignment (`app/build.gradle.kts`):**
   - **EXECUTED (edit):** `versionCode` bumped `2 -> 3` and `versionName` bumped `"0.1.1" -> "0.1.3"`.
   - **Why (root cause of "v0.1.2 sudah dijalankan tapi fitur belum jalan"):** the previously published `v0.1.2` release tag was produced by `resolve_release.py` auto-bump while the compiled `BuildConfig.VERSION_NAME` remained `0.1.1` and `versionCode` remained `2`. On Android, an APK with an unchanged `versionCode` cannot cleanly replace an installed build (install blocked / stale artifact), and `UpdateChecker.isNewerVersion()` keeps comparing against the stale `0.1.1`, so the fixed screen-off background playback + keep-screen-on build was never actually delivered to the device.
   - With `versionName = "0.1.3"` and `versionCode = 3`, the fix ships as a genuinely installable update, and `resolve_release.py` (`base_version` read from `app/build.gradle.kts`) deterministically resolves the next post-merge tag to `v0.1.3` (EC-02).

### B. `AUTOMATED_BY_GITFLOW` (Handled Automatically Post-Sign-Off)
- Branch creation, commit (`nawa316-bot`), push to remote, and Pull Request creation are handled automatically by `orchestrator/gitflow.py` after Final PM Sign-off.
- No manual `git checkout -b`, `git commit`, `git push`, or `gh pr create` commands were executed in the sandbox.

### C. `MANUAL_HANDOFF_REQUIRED` (Human Approval Gate #2 & Live Physical-Device Verification)
Because the execution sandbox has no Android SDK/Gradle runtime, live GitHub Actions runner, or physical Android device with live `m.youtube.com`, production release remains gated on **Human Approval Gate #2** and completion of the following steps:

1. **Pre-Merge GitHub Actions CI Verification:**
   - Confirm `Build & Test FeurTube` (`.github/workflows/build.yml`) passes 100% on the Pull Request:
     1. `Run static contract tests` (`python3 -m unittest discover -s tests -v`)
     2. `Run unit tests` (`./gradlew testDebugUnitTest --stacktrace`, including `PlaybackWakeControllerTest` and `RequestFilterAndScriptTest`)
     3. `Assemble debug APK` (`./gradlew assembleDebug`)
2. **Mandatory Physical-Device Live-Staging Smoke Matrix (Gate #2 — `SM-01`..`SM-11`):**
   - Download the Debug APK from the PR workflow artifact (and the Release APK from the post-merge release), set Android System Screen Timeout to **15s** or **30s**, and verify all 11 scenarios documented in [docs/qa/QA_REPORT_KEEP_SCREEN_ON.md §4](../qa/QA_REPORT_KEEP_SCREEN_ON.md):
     - `SM-01`: Inline video keeps screen awake past timeout (including SPA/redirect navigation).
     - `SM-02`: Fullscreen video keeps screen awake; exiting fullscreen while playing keeps screen awake.
     - `SM-03`: Pressing physical Power button turns screen off immediately while `BackgroundPlaybackService` continues audio smoothly.
     - `SM-04`: Pressing physical Power button during fullscreen keeps audio running; unlocking re-syncs keep-screen-on.
     - `SM-05`: Manual pause (in-player or lockscreen MediaSession notification) stops playback without auto-resume and lets screen sleep.
     - `SM-06`: Video ending while screen off stops `BackgroundPlaybackService` and releases keep-screen-on on wake.
     - `SM-07`: SPA navigation to non-video surface (Subscriptions/Search) stops playback/FGS and lets screen sleep.
     - `SM-08`: `Settings -> Background playback = OFF` pauses audio on Power-off with no FGS running.
     - `SM-09`: Android 13–15 with `POST_NOTIFICATIONS` denied does not crash (`SecurityException` / `ForegroundServiceStartNotAllowedException`).
     - `SM-10`: Blocked surface overlay and swiping app from Recents stop FGS and release `PARTIAL_WAKE_LOCK`.
     - `SM-11`: Minified Release APK (`assembleRelease` with R8/ProGuard) passes `SM-01`, `SM-03`, and `SM-05` identically to Debug.
3. **Post-PR Automated Release Verification (`.github/workflows/release.yml`):**
   - Merge the approved PR to `main` -> verify `prepare` (`resolve_release.py`) resolves the next available SemVer tag (e.g., `v0.1.3`), `release` runs full static + JVM unit tests + `assembleRelease` + `generate_changelog.py`, and publishes `FeurTube-<tag>.apk`, `FeurTube-<tag>.apk.sha256`, and `release-notes.md`.
   - Verify in-app `UpdateChecker.kt` detects the new release cleanly.
4. **Optional Release Keystore Secrets (Repository Settings -> Secrets -> Actions):**
   - Configure `FEURTUBE_KEYSTORE_BASE64`, `FEURTUBE_KEYSTORE_PASS`, `FEURTUBE_KEY_ALIAS`, and `FEURTUBE_KEY_PASS` for production-signed Release APKs (otherwise `app/build.gradle.kts` falls back to debug signing cleanly).

---

## 2. Rollback Procedure

If the v0.1.3+ release introduces a regression, wake-lock leak, or Android 13–15 foreground service crash:

1. **Immediate Mitigation (Zero-Deploy):**
   - Mark the faulty GitHub Release as `Pre-release` (or delete the release/tag on GitHub Releases) so `UpdateChecker.kt` (`/releases/latest`) stops distributing it immediately.
   - Affected users can disable background playback via `Settings -> Background playback = OFF` to bypass `BackgroundPlaybackService` immediately.
2. **Revert the Merge Commit on `main`:**
   ```bash
   git checkout main && git pull --ff-only
   git revert -m 1 <merge-commit-sha>
   git push origin main
   ```
3. **Publish Clean Hotfix Release:**
   - Merge a hotfix PR (triggering the next patch tag via `resolve_release.py`) or trigger `workflow_dispatch` with a clean SemVer tag `vX.Y.Z`.
   - Verify CI passes `python3 -m unittest discover -s tests -v`, `./gradlew testDebugUnitTest`, and `./gradlew assembleRelease`, and verify the published APK `SHA-256` checksum.
