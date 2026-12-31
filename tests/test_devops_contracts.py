"""DevOps Static Contract Test Suite for FeurTube CI/CD & Release Readiness.

Uses Python 3 standard library only (zero external pip dependencies) so it runs
deterministically in sandboxes and as Gate #1 in GitHub Actions.

Validates:
- Standard GitHub Actions concurrency matrix (build cancel-in-progress: true, release: false)
- Least-privilege permissions (top-level contents: read; write escalated only on release job)
- Verification gate order (static contract tests -> unit tests -> build -> publish)
- Workflow YAML `needs` DAG integrity across all `.github/workflows/*.yml`
- Secret hygiene (no plaintext secret logging) & Android manifest/ProGuard release readiness
"""

from __future__ import annotations

import pathlib
import re
import unittest
from typing import Dict, List, Set


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
BUILD_WORKFLOW = WORKFLOWS_DIR / "build.yml"
RELEASE_WORKFLOW = WORKFLOWS_DIR / "release.yml"
MANIFEST = REPO_ROOT / "app" / "src" / "main" / "AndroidManifest.xml"
PROGUARD = REPO_ROOT / "app" / "proguard-rules.pro"
DEPLOYMENT_LOG = REPO_ROOT / "docs" / "devops" / "DEPLOYMENT_LOG.md"


def _parse_workflow_jobs_and_needs(text: str) -> Dict[str, List[str]]:
    """Minimal stdlib parser extracting top-level job IDs and their `needs` list."""
    jobs: Dict[str, List[str]] = {}
    lines = text.splitlines()
    in_jobs = False
    current_job: str | None = None
    in_needs_list = False

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            in_jobs = stripped == "jobs:"
            current_job = None
            in_needs_list = False
            continue

        if not in_jobs:
            continue

        if indent == 2 and stripped.endswith(":"):
            current_job = stripped[:-1].strip()
            jobs[current_job] = []
            in_needs_list = False
            continue

        if current_job is None:
            continue

        if indent == 4:
            in_needs_list = False
            if stripped.startswith("needs:"):
                rest = stripped[len("needs:") :].strip()
                if not rest:
                    in_needs_list = True
                elif rest.startswith("[") and rest.endswith("]"):
                    items = [
                        item.strip().strip("'\"")
                        for item in rest[1:-1].split(",")
                        if item.strip()
                    ]
                    jobs[current_job].extend(items)
                else:
                    jobs[current_job].append(rest.strip("'\""))
        elif in_needs_list and indent >= 6 and stripped.startswith("- "):
            jobs[current_job].append(stripped[2:].strip().strip("'\""))

    return jobs


def _validate_needs_dag(jobs: Dict[str, List[str]]) -> List[str]:
    """Return list of DAG errors (dangling refs, self-loops, or cycles)."""
    errors: List[str] = []
    for job, deps in jobs.items():
        for dep in deps:
            if dep == job:
                errors.append(f"Self-loop in job '{job}'")
            elif dep not in jobs:
                errors.append(f"Dangling dependency '{dep}' in job '{job}'")

    visited: Set[str] = set()
    stack: Set[str] = set()

    def dfs(node: str) -> None:
        visited.add(node)
        stack.add(node)
        for dep in jobs.get(node, []):
            if dep not in jobs:
                continue
            if dep in stack:
                errors.append(f"Cycle detected involving '{node}' -> '{dep}'")
            elif dep not in visited:
                dfs(dep)
        stack.remove(node)

    for job in jobs:
        if job not in visited:
            dfs(job)

    return errors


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
            r"(?m)^\s{4}permissions:\s*\n\s{6}contents:\s*write\b",
            "release.yml must escalate `contents: write` only at job scope",
        )
        self.assertRegex(
            content,
            r"(?m)^concurrency:\s*\n\s+group:\s*release-\$\{\{\s*github\.workflow\s*\}\}-\$\{\{\s*github\.ref\s*\}\}\s*\n\s+cancel-in-progress:\s*false\b",
            "release.yml must define standard concurrency group with cancel-in-progress: false",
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
            jobs = _parse_workflow_jobs_and_needs(wf.read_text(encoding="utf-8"))
            self.assertTrue(jobs, f"Workflow {wf.name} must define at least one job")
            errors = _validate_needs_dag(jobs)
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
        self.assertNotIn("android.permission.WAKE_LOCK", manifest_text)

        proguard_text = PROGUARD.read_text(encoding="utf-8")
        self.assertIn("com.feurtube.app.web.FeurTubeJsBridge", proguard_text)
        self.assertIn("@android.webkit.JavascriptInterface", proguard_text)

        log_text = DEPLOYMENT_LOG.read_text(encoding="utf-8")
        for required_marker in (
            "resolve_release.py",
            "generate_changelog.py",
            "EXECUTED",
            "AUTOMATED_BY_GITFLOW",
            "MANUAL_HANDOFF_REQUIRED",
            "Human Approval Gate #2",
            "Rollback",
        ):
            self.assertIn(
                required_marker,
                log_text,
                f"DEPLOYMENT_LOG.md must explicitly document '{required_marker}'",
            )

    def test_release_workflow_two_job_post_pr_architecture_and_helpers(self) -> None:
        release_text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        jobs = _parse_workflow_jobs_and_needs(release_text)
        self.assertEqual(set(jobs.keys()), {"prepare", "release"})
        self.assertEqual(jobs["prepare"], [])
        self.assertEqual(jobs["release"], ["prepare"])
        self.assertIn("pull_request:", release_text)
        self.assertIn("types: [closed]", release_text)
        self.assertIn("github.event.pull_request.merged", release_text)
        self.assertIn("needs.prepare.outputs.should_release == 'true'", release_text)
        self.assertTrue((REPO_ROOT / ".github" / "scripts" / "resolve_release.py").is_file())
        self.assertTrue((REPO_ROOT / ".github" / "scripts" / "generate_changelog.py").is_file())


if __name__ == "__main__":
    unittest.main()
