# FeurTube Deployment & Release Readiness Log

**Project:** FeurTube (`com.feurtube.app`, `proj-f55f268c`)  
**Feature:** Automated Post-PR Build & Release APK Workflow (`AC-01`..`AC-06`, `EC-01`..`EC-06`)  
**References:** [PRD.md](../../PRD.md), [docs/ARCHITECTURE.md](../ARCHITECTURE.md), [docs/qa/QA_REPORT_RELEASE_WORKFLOW.md](../qa/QA_REPORT_RELEASE_WORKFLOW.md)

---

## 1. Execution Status Breakdown

### A. `EXECUTED` (Implemented & Verified in Sandbox)
1. **2-Job Release Pipeline (`.github/workflows/release.yml`):**
   - Added `pull_request` (`types: [closed]`, `branches: [main, master]`) trigger alongside preserved `push: tags: ['v*']` and `workflow_dispatch` (with optional `version` and `prerelease` inputs).
   - Implemented least-privilege 2-job DAG (`prepare` inheriting `contents: read` -> `release` via `needs: prepare`, `if: needs.prepare.outputs.should_release == 'true'`, job-scoped `contents: write`).
   - Enforced trusted base/merge-commit checkout (`github.event.pull_request.base.ref` / `needs.prepare.outputs.target_ref`), optional keystore decode, and `env:`-only PR metadata passing.
   - Preserved standard concurrency policies (`build.yml`: `cancel-in-progress: true`; `release.yml`: `cancel-in-progress: false`).
2. **Pure-Function CI/CD Helper Scripts (Python 3 stdlib, zero external dependencies):**
   - `.github/scripts/resolve_release.py`: deterministic SemVer `vX.Y.Z` resolution compatible with `UpdateChecker.kt`, clean skip for unmerged PRs (`EC-01`), automatic patch increment on tag collision (`EC-02`), and fail-fast validation for invalid/duplicate manual `workflow_dispatch` versions (`EC-04`).
   - `.github/scripts/generate_changelog.py`: safe inline sanitization of PR metadata (`EC-05`), conventional commit categorization, empty-commit fallback, SHA-256 verification block, and top-of-file Merged PR highlight within `UpdateChecker.kt`'s 400-character preview window.
3. **Static Contract & Unit Test Verification:**
   - Verified via `python3 -m unittest discover -s tests -v` covering `tests/test_devops_contracts.py` (7 tests) and `tests/test_qa_contracts.py` (29 tests) — total **36 automated static contract & unit tests** (23 existing Keep-Screen-On/DevOps tests + 13 new Post-PR Release workflow & pure-function tests) with zero regressions and zero modifications to `app/` production files.
4. **Production Readiness (`DEPLOY_PROD` Pre-Flight):**
   - Confirmed least-privilege permissions (`contents: read` top-level; `contents: write` scoped strictly to `release` job), concurrency policies (`build.yml`: `cancel-in-progress: true`; `release.yml`: `cancel-in-progress: false`), valid workflow `needs` DAG, secret hygiene, and `UpdateChecker.kt` SemVer compatibility. Production live release execution remains gated on **Human Approval Gate #2** and post-sign-off GitFlow PR merge.

### B. `AUTOMATED_BY_GITFLOW` (Handled Automatically Post-Sign-Off)
- Branch creation, commit (`nawa316-bot`), push to remote, and Pull Request creation are automated by `orchestrator/gitflow.py` after Final PM Sign-off. No manual `git commit`, `git push`, or `gh pr create` commands were run in the sandbox.

### C. `MANUAL_HANDOFF_REQUIRED` (Human Approval Gate #2 & Live GitHub Actions Verification)
Because the sandbox has no Android SDK/Gradle runtime or live GitHub Actions runner, the following steps require human execution and explicit **Human Approval Gate #2** after PR creation/merge:

1. **Pre-Merge PR CI Verification:**
   - Confirm `Build & Test FeurTube` passes all gates (`Run static contract tests` -> `./gradlew testDebugUnitTest` -> `./gradlew assembleDebug`) on the PR.
2. **Live Post-PR Release Verification Checklist (Gate #2):**
   - `LV-01` (Unmerged PR): Open a test PR and close without merging -> confirm `prepare` outputs `should_release=false` and `release` job is skipped cleanly with no tag/release published.
   - `LV-02` (Merged PR): Merge the PR to `main` -> confirm `prepare` resolves the next available SemVer tag (e.g., `v0.1.2`), `release` passes `unittest` -> `testDebugUnitTest` -> `assembleRelease`, and publishes `FeurTube-<tag>.apk`, `FeurTube-<tag>.apk.sha256`, and `release-notes.md`.
   - `LV-03` (In-App `UpdateChecker.kt`): Verify an installed FeurTube APK (`v0.1.1`) detects the newly published release via `/releases/latest` and displays the Merged PR highlight within the 400-character preview card.
   - `LV-04` (`workflow_dispatch` fail-fast): Trigger `workflow_dispatch` with an invalid version string (e.g., `bad-ver`) -> confirm `prepare` fails fast before JDK/Gradle setup.
   - `LV-05` (Anti-Loop): Confirm tag creation by `softprops/action-gh-release@v2` via `GITHUB_TOKEN` does not trigger a duplicate `push: tags: ['v*']` workflow run.
3. **Optional Release Keystore Secrets (Repository Settings -> Secrets -> Actions):**
   - Configure `FEURTUBE_KEYSTORE_BASE64`, `FEURTUBE_KEYSTORE_PASS`, `FEURTUBE_KEY_ALIAS`, and `FEURTUBE_KEY_PASS` for production-signed Release APKs (otherwise `app/build.gradle.kts` falls back to debug signing cleanly).

---

## 2. Rollback Procedure

If a post-PR automated release introduces a regression or faulty APK:

1. **Mitigate In-App Update Distribution:** Mark the affected GitHub Release as `Pre-release` or delete the faulty release/tag on GitHub Releases so `UpdateChecker.kt` (`/releases/latest`) stops serving it immediately.
2. **Revert the Merge Commit:**
   ```bash
   git checkout main && git pull --ff-only
   git revert -m 1 <merge-commit-sha>
   git push origin main
   ```
3. **Publish Clean Hotfix Release:** Either merge a hotfix PR (triggering the next patch tag automatically) or run `workflow_dispatch` / push a clean hotfix tag `vX.Y.Z`, then verify the published APK `SHA-256` checksum.
