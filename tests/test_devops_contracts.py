"""DevOps Static Contract Test Suite for FeurTube CI/CD & Release Readiness.

Uses Python 3 standard library only (zero external pip dependencies) so it runs
deterministically in sandboxes and as Gate #1 in GitHub Actions.

Validates:
- Standard GitHub Actions concurrency matrix (build cancel-in-progress: true, release: false)
- Least-privilege permissions (top-level contents: read; write escalated only on release job)
- Verification gate order (static contract tests -> unit tests -> build -> publish)
- Shared Dual-Mode (PyYAML + stdlib) workflow YAML `needs` DAG integrity (ADR-012)
- Secret hygiene (no plaintext secret logging)
- Android 8-15 Manifest, CPU-only PARTIAL_WAKE_LOCK hygiene, screen wake-lock ban,
  ProGuard/R8 rules, and DEPLOYMENT_LOG.md Gate #2 readiness (ADR-009)
"""

from __future__ import annotations

import pathlib
import sys
import unittest

TESTS_DIR = pathlib.Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from workflow_dag_utils import parse_workflow_jobs, validate_needs_dag  # noqa: E402


REPO_ROOT = TESTS_DIR.parent
APP_MAIN_DIR = REPO_ROOT / "app" / "src" / "main"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
BUILD_WORKFLOW = WORKFLOWS_DIR / "build.yml"
RELEASE_WORKFLOW = WORKFLOWS_DIR / "release.yml"
MANIFEST = APP_MAIN_DIR / "AndroidManifest.xml"
BG_SERVICE = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "service" / "BackgroundPlaybackService.kt"
PROGUARD = REPO_ROOT / "app" / "proguard-rules.pro"
DEPLOYMENT_LOG = REPO_ROOT / "docs" / "devops" / "DEPLOYMENT_LOG.md"

FORBIDDEN_SCREEN_WAKE_LOCKS = (
    "SCREEN_BRIGHT_WAKE_LOCK",
    "SCREEN_DIM_WAKE_LOCK",
    "FULL_WAKE_LOCK",
    "ACQUIRE_CAUSES_WAKEUP",
)


class TestDevOpsWorkflowContracts(unittest.TestCase):
    def test_build_workflow_concurrency_and_least_privilege_permissions(self) -> None:
        content = BUILD_WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(
            content,
            r"(?m)^permissions:\s*\n\s+contents:\s*read\b",
            "build.yml must declare top-level least-privilege `contents: read`",
        )
        self.assertNotIn(
            "contents: write",
            content,
            "build.yml must not request write permissions",
        )
        self.assertRegex(
            content,
            r"(?m)^concurrency:\s*\n\s+group:\s*build-\$\{\{\s*github\.workflow\s*\}\}-\$\{\{\s*github\.ref\s*\}\}\s*\n\s+cancel-in-progress:\s*true\b",
            "build.yml must define standard concurrency group with cancel-in-progress: true",
        )

    def test_release_workflow_concurrency_and_job_scoped_permissions(self) -> None:
        content = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(
            content,
            r"(?m)^permissions:\s*\n\s+contents:\s*read\b",
            "release.yml must declare top-level least-privilege `contents: read`",
        )
        self.assertRegex(
            content,
            r"(?m)^concurrency:\s*\n\s+group:\s*release-\$\{\{\s*github\.workflow\s*\}\}-\$\{\{\s*github\.ref\s*\}\}\s*\n\s+cancel-in-progress:\s*false\b",
            "release.yml must define standard concurrency group with cancel-in-progress: false",
        )
        for force_stdlib in (False, True):
            jobs = parse_workflow_jobs(content, force_stdlib=force_stdlib)
            self.assertEqual(
                jobs["prepare"]["permissions"],
                {},
                "prepare job must inherit top-level read-only permissions",
            )
            self.assertEqual(
                jobs["release"]["permissions"].get("contents"),
                "write",
                "release job must escalate `contents: write` only at job scope",
            )

    def test_gate_order_in_build_and_release_workflows(self) -> None:
        build_text = BUILD_WORKFLOW.read_text(encoding="utf-8")
        static_idx = build_text.find("python3 -m unittest discover -s tests -v")
        unit_idx = build_text.find("./gradlew testDebugUnitTest")
        apk_idx = build_text.find("./gradlew assembleDebug")
        self.assertGreater(static_idx, 0, "build.yml must run static contract tests")
        self.assertGreater(unit_idx, static_idx, "Unit tests must run after static contract tests")
        self.assertGreater(apk_idx, unit_idx, "Debug APK assembly must run after unit tests")

        release_text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        r_static_idx = release_text.find("python3 -m unittest discover -s tests -v")
        r_unit_idx = release_text.find("./gradlew testDebugUnitTest")
        r_apk_idx = release_text.find("./gradlew assembleRelease")
        r_pub_idx = release_text.find("softprops/action-gh-release@v2")
        self.assertGreater(r_static_idx, 0, "release.yml must run static contract tests")
        self.assertGreater(r_unit_idx, r_static_idx, "Release unit tests must run after static tests")
        self.assertGreater(r_apk_idx, r_unit_idx, "Release APK build must run after unit tests")
        self.assertGreater(r_pub_idx, r_apk_idx, "GitHub Release publish must run after APK build")

    def test_workflow_needs_graph_valid_dag_for_all_workflows(self) -> None:
        workflow_files = sorted(WORKFLOWS_DIR.glob("*.yml"))
        self.assertGreaterEqual(len(workflow_files), 2, "Expected build.yml and release.yml")
        for wf in workflow_files:
            text = wf.read_text(encoding="utf-8")
            for force_stdlib in (False, True):
                jobs = parse_workflow_jobs(text, force_stdlib=force_stdlib)
                self.assertTrue(jobs, f"Workflow {wf.name} must define at least one job")
                errors = validate_needs_dag(jobs)
                self.assertEqual(errors, [], f"Invalid DAG in {wf.name}: {errors}")

    def test_no_plaintext_secret_logging_in_workflows(self) -> None:
        for wf in sorted(WORKFLOWS_DIR.glob("*.yml")):
            text = wf.read_text(encoding="utf-8")
            self.assertNotRegex(
                text,
                r"echo\s+.*\$\{\{\s*secrets\.",
                f"Workflow {wf.name} must never echo secrets directly",
            )

    def test_release_security_hardening_and_deployment_log_contract(self) -> None:
        manifest_text = MANIFEST.read_text(encoding="utf-8")
        self.assertIn('android:usesCleartextTraffic="false"', manifest_text)
        self.assertIn('android:allowBackup="false"', manifest_text)

        # ADR-009: Android 8-15 mediaPlayback Foreground Service & CPU-only PARTIAL_WAKE_LOCK permissions
        for required_perm in (
            "android.permission.FOREGROUND_SERVICE",
            "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK",
            "android.permission.WAKE_LOCK",
            "android.permission.POST_NOTIFICATIONS",
        ):
            self.assertIn(
                required_perm,
                manifest_text,
                f"AndroidManifest.xml must declare '{required_perm}' per ADR-009",
            )

        self.assertRegex(
            manifest_text,
            r"<service[^>]*android:name=\"\.service\.BackgroundPlaybackService\"[^>]*>",
            "BackgroundPlaybackService must be registered in AndroidManifest.xml",
        )
        self.assertIn('android:exported="false"', manifest_text)
        self.assertIn('android:foregroundServiceType="mediaPlayback"', manifest_text)

        # ADR-009: CPU-only PARTIAL_WAKE_LOCK hygiene & strict ban on screen wake locks
        service_text = BG_SERVICE.read_text(encoding="utf-8")
        self.assertIn("PowerManager.PARTIAL_WAKE_LOCK", service_text)
        self.assertIn("setReferenceCounted(false)", service_text)
        self.assertIn("acquire(WAKE_LOCK_TIMEOUT_MS)", service_text)
        self.assertIn("lock.isHeld", service_text)

        for kt_file in sorted((APP_MAIN_DIR / "java").rglob("*.kt")):
            src = kt_file.read_text(encoding="utf-8")
            for forbidden in FORBIDDEN_SCREEN_WAKE_LOCKS:
                self.assertNotIn(
                    forbidden,
                    src,
                    f"Forbidden screen wake lock '{forbidden}' found in {kt_file.name}",
                )

        # ProGuard/R8 rules must retain JS bridge and Foreground Service
        proguard_text = PROGUARD.read_text(encoding="utf-8")
        self.assertIn("com.feurtube.app.web.FeurTubeJsBridge", proguard_text)
        self.assertIn("@android.webkit.JavascriptInterface", proguard_text)
        self.assertIn("com.feurtube.app.service.BackgroundPlaybackService", proguard_text)

        log_text = DEPLOYMENT_LOG.read_text(encoding="utf-8")
        for required_marker in (
            "resolve_release.py",
            "generate_changelog.py",
            "BackgroundPlaybackService",
            "EXECUTED",
            "AUTOMATED_BY_GITFLOW",
            "MANUAL_HANDOFF_REQUIRED",
            "Human Approval Gate #2",
            "SM-01",
            "SM-11",
            "Rollback",
        ):
            self.assertIn(
                required_marker,
                log_text,
                f"DEPLOYMENT_LOG.md must explicitly document '{required_marker}'",
            )

    def test_release_workflow_two_job_post_pr_architecture_and_helpers(self) -> None:
        release_text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        jobs = parse_workflow_jobs(release_text)
        self.assertEqual(set(jobs.keys()), {"prepare", "release"})
        self.assertEqual(jobs["prepare"]["needs"], [])
        self.assertEqual(jobs["release"]["needs"], ["prepare"])
        self.assertIn("pull_request:", release_text)
        self.assertIn("types: [closed]", release_text)
        self.assertIn("github.event.pull_request.merged", release_text)
        self.assertIn("needs.prepare.outputs.should_release == 'true'", release_text)
        self.assertTrue((REPO_ROOT / ".github" / "scripts" / "resolve_release.py").is_file())
        self.assertTrue((REPO_ROOT / ".github" / "scripts" / "generate_changelog.py").is_file())


if __name__ == "__main__":
    unittest.main()
