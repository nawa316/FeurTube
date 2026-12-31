# FeurTube Deployment & Release Readiness Log

**Project:** FeurTube (`com.feurtube.app`)  
**Feature:** Dynamic Keep-Screen-On During Active Video Playback (`AC-01`..`AC-06`, `EC-01`..`EC-06`)  
**Role:** DevOps / SRE Engineer  
**References:** [docs/ARCHITECTURE.md](../ARCHITECTURE.md), [docs/qa/QA_REPORT_KEEP_SCREEN_ON.md](../qa/QA_REPORT_KEEP_SCREEN_ON.md)

---

## 1. Execution Status Breakdown

### A. `EXECUTED` (Verified in Sandbox)
1. **CI/CD Hardening (`.github/workflows/build.yml` & `.github/workflows/release.yml`):**
   - Enforced standard concurrency matrix:
     - `build.yml`: `group: build-${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: true`.
     - `release.yml`: `group: release-${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: false`.
   - Enforced least-privilege `permissions`: top-level `contents: read` on both workflows; `contents: write` scoped strictly to the `release` job in `release.yml`.
   - Wired Gate #1 (`python3 -m unittest discover -s tests -v`) ahead of JDK/Gradle setup and unit tests in both workflows.
2. **DevOps Static Contract Test Suite (`tests/test_devops_contracts.py`):**
   - Validates workflow concurrency, least-privilege permissions, gate ordering, `needs` DAG integrity across all `.github/workflows/*.yml`, secret hygiene, Android manifest hardening, ProGuard JS bridge retention, and deployment log completeness.
3. **Combined Static Contract Verification (`exit=0`):**
   - Executed `python3 -m unittest discover -s tests -v` covering both `tests/test_qa_contracts.py` (17 tests) and `tests/test_devops_contracts.py` (6 tests): **23/23 PASS in 0.025s**.

### B. `AUTOMATED_BY_GITFLOW` (Handled Automatically Post-Sign-Off)
- Branch creation, commit (`nawa316-bot`), push to remote, and Pull Request creation are automated by `orchestrator/gitflow.py` after Final PM Sign-off. No manual `git commit`, `git push`, or `gh pr create` commands were run in the sandbox.

### C. `MANUAL_HANDOFF_REQUIRED` (Human Approval Gate #2 & Production Release)
Because the sandbox has no Android SDK/Gradle runtime or physical Android device, the following steps require human execution and explicit **Human Approval Gate #2** before tagging a production release:

1. **CI Verification on Pull Request:**
   - Confirm `Build & Test FeurTube` workflow passes all steps (`Run static contract tests` -> `./gradlew testDebugUnitTest` -> `./gradlew assembleDebug`) and download the `FeurTube-debug-apk` artifact.
2. **Mandatory Live-Staging Smoke Matrix (Physical Android Device — Gate #2):**
   - Install the CI-built APK on a physical Android device (system screen timeout set to 15s–30s) and complete all 9 checks (`SM-01`..`SM-09`) in [docs/qa/QA_REPORT_KEEP_SCREEN_ON.md §4](../qa/QA_REPORT_KEEP_SCREEN_ON.md):
     - `SM-01`: Inline video keeps screen awake past system timeout.
     - `SM-02`: Fullscreen video keeps screen awake and retains state on exit.
     - `SM-03`: Manual Power button turns screen off immediately while background playback continues.
     - `SM-04`: Screen-on re-sync releases keep-screen-on if video ended while screen was off.
     - `SM-05`: Pause / ended releases keep-screen-on cleanly.
     - `SM-06`: SPA navigation to Subscriptions / Search releases keep-screen-on.
     - `SM-07`: `Background playback = OFF` pauses audio on Power-off and releases flag.
     - `SM-08`: Blocked surface overlay releases keep-screen-on immediately.
     - `SM-09`: Minified Release APK retains `FeurTubeJsBridge.onPlaybackStateChanged` via ProGuard.
3. **Production Release Trigger (After Gate #2 Approval):**
   ```bash
   git checkout main && git pull --ff-only
   git tag -a v0.1.2 -m "Release v0.1.2: Dynamic keep-screen-on during active video playback"
   git push origin v0.1.2
   ```
   Verify `Release FeurTube APK` workflow publishes `FeurTube-v0.1.2.apk` and `FeurTube-v0.1.2.apk.sha256` on GitHub Releases.

---

## 2. Rollback Procedure

If post-release degradation is observed (e.g., stuck screen-on flag, WebView playback regression, or R8/ProGuard bridge failure):

1. **GitHub Release Mitigation:** Mark the affected release as a pre-release or remove the broken tag/release from GitHub Releases so `UpdateChecker.kt` stops offering it.
2. **Code Revert:**
   ```bash
   git revert <merge-commit-sha>
   git push origin main
   ```
3. **Hotfix Tag:** Tag and push the reverted commit (e.g., `v0.1.3`) to trigger `Release FeurTube APK` with the last known good state, and verify `SHA-256` checksums on the published artifact.
