# QA Verification Report: Automated Post-PR Build & Release APK Workflow (FeurTube)

**Project:** FeurTube (`com.feurtube.app`, `proj-f55f268c`)  
**Scope:** `PRD.md` (`AC-01`..`AC-06`, `EC-01`..`EC-06`) & `docs/ARCHITECTURE.md §7` (`ADR-004`..`ADR-007`)  
**QA Engineer:** QA Tester / Quality Engineer  
**Test Suite:** [tests/test_qa_contracts.py](../../tests/test_qa_contracts.py) (Python 3 stdlib `unittest`)  
**Release Sign-Off Status:** **REJECTED / BLOCKED** (`2 Critical`, `1 Major`, `0 Minor`)

---

## 1. Executive Summary

Independent QA verification of the **Automated Post-PR Build & Release APK Workflow** (`AC-01`..`AC-06` and `EC-01`..`EC-06`) was performed by extending [tests/test_qa_contracts.py](../../tests/test_qa_contracts.py) with **12 new independent QA contract & unit test cases** (`TestReleaseWorkflowAcceptanceCriteria` + `TestReleaseWorkflowEdgeCases`), bringing the total static contract suite to **35 test cases** (29 QA tests in `tests/test_qa_contracts.py` + 6 DevOps tests in `tests/test_devops_contracts.py`).

### Key Findings
- **Zero Regression on Existing Suite:** All **23 existing static contract tests** (17 Keep-Screen-On QA tests + 6 DevOps tests) remain intact with zero modifications to production Kotlin/XML/Gradle files.
- **T2 DevOps Implementation Missing (Blocker):** None of the T2 DevOps deliverables defined in `PRD.md §7` and `docs/ARCHITECTURE.md §7` exist in the workspace yet:
  1. `.github/scripts/resolve_release.py` and `.github/scripts/generate_changelog.py` do not exist.
  2. `.github/workflows/release.yml` is still the legacy 1-job workflow (`push: tags: ['v*']` + `workflow_dispatch` only; missing `pull_request: types: [closed]`, missing `prepare` -> `release` 2-job DAG, missing `merged == true` guard, and missing script integrations).
  3. `tests/test_devops_contracts.py` and `docs/devops/DEPLOYMENT_LOG.md` have not yet been updated for `proj-f55f268c`.
- **Release Sign-Off Decision:** **NOT APPROVED (`approved: false`)**. Release sign-off is blocked until DevOps (`T2`) resolves `BUG-001`, `BUG-002`, and `BUG-003` and all 35+ automated tests pass 100%.

---

## 2. Bug Reports (Structured)

### BUG-001 — Missing Pure-Function CI/CD Helper Scripts (`.github/scripts/resolve_release.py` & `.github/scripts/generate_changelog.py`)
- **Severity:** Critical (Blocker)
- **Affected Scope:** `AC-03`, `AC-04`, `AC-06`, `EC-01`, `EC-02`, `EC-04`, `EC-05`
- **Owner:** DevOps (`T2`)
- **Description:** The pure-Python stdlib helper scripts specified in `docs/ARCHITECTURE.md` (`ADR-005` & `ADR-006`) do not exist in `.github/scripts/`.
- **Steps to Reproduce:**
  1. Inspect `.github/scripts/` in the workspace.
  2. Run `python3 -m unittest discover -s tests -v`.
- **Expected Result:** Both `.github/scripts/resolve_release.py` and `.github/scripts/generate_changelog.py` exist, use Python 3 stdlib only, and pass all unit tests for `AC-03`, `AC-04`, `AC-06`, `EC-01`, `EC-02`, `EC-04`, and `EC-05`.
- **Actual Result:** `File does not exist` for both scripts; QA unit tests fail with `AssertionError: Required CI/CD helper script not found`.

### BUG-002 — `.github/workflows/release.yml` Not Upgraded to Post-PR 2-Job Architecture (`prepare` -> `release`)
- **Severity:** Critical (Blocker)
- **Affected Scope:** `AC-01`, `AC-02`, `AC-04`, `AC-05`, `EC-01`
- **Owner:** DevOps (`T2`)
- **Description:** [.github/workflows/release.yml](../../.github/workflows/release.yml) still contains only a single `release` job triggered on `push: tags: ['v*']` and `workflow_dispatch`.
- **Steps to Reproduce:**
  1. Inspect [.github/workflows/release.yml](../../.github/workflows/release.yml).
  2. Run `python3 -m unittest discover -s tests -v`.
- **Expected Result:**
  - `pull_request` trigger with `types: [closed]` and `branches: [main, master]`, plus `push: tags: ['v*']` and `workflow_dispatch` (with `version` & `prerelease` inputs).
  - 2-job DAG (`prepare` inheriting `contents: read` -> `release` with `needs: prepare`, `if: needs.prepare.outputs.should_release == 'true'`, and job-scoped `contents: write`).
  - Safe base/merge-commit checkout (`github.event.pull_request.base.ref` / `needs.prepare.outputs.target_ref`), `env:`-only PR metadata passing, and `generate_changelog.py` integration.
- **Actual Result:** Single-job legacy workflow fails `test_release_ac01_post_pr_merge_trigger_and_guard`, `test_release_ac02_two_job_dag_and_least_privilege_permissions`, `test_release_ac04_verification_gate_order_and_artifact_integrity`, and `test_release_ac05_keystore_optionality_trusted_checkout_and_secret_hygiene`.

### BUG-003 — DevOps Contract Tests & Deployment Log Not Updated for Post-PR Release Workflow
- **Severity:** Major
- **Affected Scope:** `AC-06`
- **Owner:** DevOps (`T2`)
- **Description:** [tests/test_devops_contracts.py](../../tests/test_devops_contracts.py) and [docs/devops/DEPLOYMENT_LOG.md](../devops/DEPLOYMENT_LOG.md) still document only the previous Keep-Screen-On milestone and do not cover `resolve_release.py`, `generate_changelog.py`, or the Gate #2 post-PR live release handoff.
- **Expected Result:** Updated `tests/test_devops_contracts.py` and `docs/devops/DEPLOYMENT_LOG.md` referencing `resolve_release.py`, `generate_changelog.py`, and post-PR live verification + rollback procedures.
- **Actual Result:** `test_release_ac06_pure_stdlib_scripts_and_deployment_log_contract` fails on missing script and deployment log markers.

---

## 3. Acceptance Criteria & Edge Case Traceability Matrix

| ID | Requirement / Scenario | Automated QA Test in `tests/test_qa_contracts.py` | Current Status |
|---|---|---|---|
| **AC-01** | Post-PR `closed` trigger (`main`/`master`), `push` `v*`, `workflow_dispatch`, & `merged` guard | `test_release_ac01_post_pr_merge_trigger_and_guard` | FAIL (`BUG-002`) |
| **AC-02** | 2-job DAG (`prepare` -> `release`), least-privilege permissions, & concurrency matrix | `test_release_ac02_two_job_dag_and_least_privilege_permissions` | FAIL (`BUG-002`) |
| **AC-03** | Deterministic SemVer `vX.Y.Z` via `resolve_release.py` & `UpdateChecker.kt` compatibility | `test_release_ac03_deterministic_semver_resolution_and_update_checker_compat` | FAIL (`BUG-001`) |
| **AC-04** | Gate order (`unittest` -> `testDebugUnitTest` -> `assembleRelease` -> artifacts/changelog -> publish) & 400-char preview | `test_release_ac04_verification_gate_order_and_artifact_integrity` | FAIL (`BUG-001`, `BUG-002`) |
| **AC-05** | Optional keystore decode, trusted base/merge checkout, & zero secret/shell-injection risk | `test_release_ac05_keystore_optionality_trusted_checkout_and_secret_hygiene` | FAIL (`BUG-002`) |
| **AC-06** | Pure Python 3 stdlib scripts, deployment log contract, & zero regression on 23 existing tests | `test_release_ac06_pure_stdlib_scripts_and_deployment_log_contract` | FAIL (`BUG-001`, `BUG-003`) |
| **EC-01** | Closed unmerged PR (`merged == false`) skips cleanly (`should_release=false`) | `test_release_ec01_unmerged_pr_closed_skips_cleanly` | FAIL (`BUG-001`, `BUG-002`) |
| **EC-02** | Existing tag collision auto-bumps patch (`Z+1`) & stays newer for `UpdateChecker.kt` | `test_release_ec02_existing_tag_collision_auto_bumps_patch` | FAIL (`BUG-001`) |
| **EC-03** | Empty `FEURTUBE_KEYSTORE_BASE64` fallback to debug signing with no empty keystore file | `test_release_ec03_empty_keystore_fallback_contract` | PASS (Existing guard) |
| **EC-04** | `workflow_dispatch` empty (auto), valid, prerelease, invalid (fail-fast), & duplicate (fail-fast) | `test_release_ec04_workflow_dispatch_empty_valid_invalid_and_duplicate_version` | FAIL (`BUG-001`) |
| **EC-05** | Hostile PR title characters (backticks, `$()`, HTML, newlines) & empty commit fallback | `test_release_ec05_changelog_special_chars_and_empty_commits` | FAIL (`BUG-001`) |
| **EC-06** | Negative DAG tests (3-node cycle, dangling `needs.<job>.*`) & zero duplicate steps | `test_release_ec06_negative_dag_and_zero_duplicate_steps` | PASS |
| **REG-01** | Zero regression on all 23 existing Keep-Screen-On & DevOps static contract tests | Existing 17 QA tests + 6 DevOps tests | PASS |

---

## 4. Mandatory Live-Staging Verification Checklist (Gate #2 — Post-Fix)

Once `BUG-001`..`BUG-003` are fixed and 100% of static contract & unit tests pass, execute these live GitHub Actions checks at **Human Approval Gate #2**:

| # | Scenario | Expected Live GitHub Actions Outcome | Status |
|---|---|---|---|
| **LV-01** | Open a test PR and **close without merging** | `prepare` sets `should_release=false`; `release` job is skipped cleanly (green run, no tag/release created). | [ ] |
| **LV-02** | Merge a PR to `main` (with existing `v0.1.1` tag) | `prepare` resolves `v0.1.2`; `release` passes `unittest` -> `testDebugUnitTest` -> `assembleRelease`, publishes `FeurTube-v0.1.2.apk` + `.sha256` + PR-highlighted release notes. | [ ] |
| **LV-03** | Verify in-app `UpdateChecker.kt` against published release | App on `v0.1.1` detects `v0.1.2` via `/releases/latest` and displays the Merged PR highlight within the 400-character preview card. | [ ] |
| **LV-04** | Trigger `workflow_dispatch` with invalid version (`bad-ver`) | `prepare` fails fast before Gradle setup; no release published. | [ ] |
| **LV-05** | Verify no duplicate workflow run after `action-gh-release@v2` creates tag | `GITHUB_TOKEN` tag creation does not trigger a recursive `push: tags: ['v*']` run. | [ ] |
