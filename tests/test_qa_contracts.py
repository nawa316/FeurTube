"""Static Contract Test Suite for FeurTube (Keep Screen On During Active Video Playback).

Uses Python 3 standard library only (zero external pip dependencies) so it can run
deterministically in sandboxes without Android SDK/Gradle and as Gate #1 in CI/CD.

Covers:
- AC-01..AC-06 and EC-01..EC-06 from PRD.md & docs/ARCHITECTURE.md
- Programmatic WCAG 2.1 AA contrast verification from MonochromeTokens.kt
- Performance anti-pattern ban scan (backdrop-filter, FLAG_BLUR_BEHIND, LayerDrawable)
- Host-only allowlist negative security tests against path/query/subdomain spoofing
- Workflow YAML per-job structure & `needs` DAG validation (+ negative DAG tests)
"""

from __future__ import annotations

import pathlib
import re
import unittest
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - stdlib fallback
    yaml = None


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_MAIN_DIR = REPO_ROOT / "app" / "src" / "main"
APP_TEST_DIR = REPO_ROOT / "app" / "src" / "test"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

MAIN_ACTIVITY = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "MainActivity.kt"
WAKE_CONTROLLER = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "core" / "PlaybackWakeController.kt"
SCRIPT_BUILDER = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "core" / "YouTubeScriptBuilder.kt"
REQUEST_FILTER = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "core" / "RequestFilter.kt"
FEUR_WEBVIEW = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "web" / "FeurWebView.kt"
MONOCHROME_TOKENS = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "ui" / "MonochromeTokens.kt"
MANIFEST = APP_MAIN_DIR / "AndroidManifest.xml"
PROGUARD = REPO_ROOT / "app" / "proguard-rules.pro"
WAKE_CONTROLLER_TEST = APP_TEST_DIR / "java" / "com" / "feurtube" / "app" / "core" / "PlaybackWakeControllerTest.kt"
SCRIPT_TEST = APP_TEST_DIR / "java" / "com" / "feurtube" / "app" / "core" / "RequestFilterAndScriptTest.kt"
ARCHITECTURE_DOC = REPO_ROOT / "docs" / "ARCHITECTURE.md"


# ---------------------------------------------------------------------------
# Pure-Python Reference Mirror of PlaybackWakeController (ADR-002)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaybackWakeStateModel:
    is_video_playing: bool = False
    is_activity_resumed: bool = False
    is_blocked_overlay_visible: bool = False
    is_fullscreen: bool = False
    is_destroyed: bool = False

    @property
    def should_keep_screen_on(self) -> bool:
        return (
            not self.is_destroyed
            and self.is_activity_resumed
            and not self.is_blocked_overlay_visible
            and self.is_video_playing
        )


class PlaybackWakeControllerModel:
    """Reference behavioral model mirroring PlaybackWakeController.kt."""

    def __init__(self, initial: PlaybackWakeStateModel | None = None) -> None:
        self.state = initial or PlaybackWakeStateModel()
        self._last_emitted = self.state.should_keep_screen_on
        self.emissions: List[bool] = []

    @property
    def should_keep_screen_on(self) -> bool:
        return self.state.should_keep_screen_on

    def _update(self, next_state: PlaybackWakeStateModel) -> bool:
        self.state = next_state
        nxt = self.state.should_keep_screen_on
        if nxt != self._last_emitted:
            self._last_emitted = nxt
            self.emissions.append(nxt)
        return nxt

    def on_playback_state_changed(self, playing: bool) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=playing,
                is_activity_resumed=self.state.is_activity_resumed,
                is_blocked_overlay_visible=self.state.is_blocked_overlay_visible,
                is_fullscreen=self.state.is_fullscreen,
                is_destroyed=self.state.is_destroyed,
            )
        )

    def on_activity_resumed(self) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=self.state.is_video_playing,
                is_activity_resumed=True,
                is_blocked_overlay_visible=self.state.is_blocked_overlay_visible,
                is_fullscreen=self.state.is_fullscreen,
                is_destroyed=self.state.is_destroyed,
            )
        )

    def on_activity_paused(self, background_playback: bool) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=self.state.is_video_playing if background_playback else False,
                is_activity_resumed=False,
                is_blocked_overlay_visible=self.state.is_blocked_overlay_visible,
                is_fullscreen=self.state.is_fullscreen,
                is_destroyed=self.state.is_destroyed,
            )
        )

    def on_blocked_overlay_visibility_changed(self, visible: bool) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=False if visible else self.state.is_video_playing,
                is_activity_resumed=self.state.is_activity_resumed,
                is_blocked_overlay_visible=visible,
                is_fullscreen=self.state.is_fullscreen,
                is_destroyed=self.state.is_destroyed,
            )
        )

    def on_fullscreen_changed(self, fullscreen: bool) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=self.state.is_video_playing,
                is_activity_resumed=self.state.is_activity_resumed,
                is_blocked_overlay_visible=self.state.is_blocked_overlay_visible,
                is_fullscreen=fullscreen,
                is_destroyed=self.state.is_destroyed,
            )
        )

    def on_page_navigation_started(self) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=False,
                is_activity_resumed=self.state.is_activity_resumed,
                is_blocked_overlay_visible=self.state.is_blocked_overlay_visible,
                is_fullscreen=self.state.is_fullscreen,
                is_destroyed=self.state.is_destroyed,
            )
        )

    def on_destroy(self) -> bool:
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=False,
                is_activity_resumed=False,
                is_blocked_overlay_visible=False,
                is_fullscreen=False,
                is_destroyed=True,
            )
        )


# ---------------------------------------------------------------------------
# Helpers: WCAG 2.1 Contrast & Workflow YAML / DAG Validation
# ---------------------------------------------------------------------------


def parse_kotlin_argb_tokens(source: str) -> Dict[str, Tuple[int, int, int]]:
    """Extracts `const val NAME = 0xAARRGGBB.toInt()` RGB tuples from Kotlin source."""
    tokens: Dict[str, Tuple[int, int, int]] = {}
    pattern = re.compile(r"const\s+val\s+([A-Z0-9_]+)\s*=\s*0x([0-9A-Fa-f]{8})")
    for match in pattern.finditer(source):
        name, hex_val = match.group(1), match.group(2)
        r = int(hex_val[2:4], 16)
        g = int(hex_val[4:6], 16)
        b = int(hex_val[6:8], 16)
        tokens[name] = (r, g, b)
    return tokens


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def wcag_contrast_ratio(fg: Tuple[int, int, int], bg: Tuple[int, int, int]) -> float:
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _normalize_needs(raw_needs: object) -> List[str]:
    if raw_needs is None:
        return []
    if isinstance(raw_needs, str):
        return [raw_needs]
    if isinstance(raw_needs, list):
        return [str(x) for x in raw_needs]
    return []


def parse_workflow_jobs(text: str) -> Dict[str, Dict[str, object]]:
    """Dual-mode GitHub Actions parser (PyYAML + Python 3 stdlib fallback)."""
    if yaml is not None:
        data = yaml.safe_load(text) or {}
        jobs_raw = data.get("jobs", {}) if isinstance(data, dict) else {}
        jobs: Dict[str, Dict[str, object]] = {}
        for job_id, job_body in jobs_raw.items():
            if not isinstance(job_body, dict):
                continue
            step_names = []
            step_runs = []
            for step in job_body.get("steps", []) or []:
                if isinstance(step, dict):
                    if "name" in step:
                        step_names.append(str(step["name"]))
                    if "run" in step:
                        step_runs.append(str(step["run"]))
            jobs[str(job_id)] = {
                "needs": _normalize_needs(job_body.get("needs")),
                "step_names": step_names,
                "step_runs": step_runs,
                "raw_block": str(job_body),
            }
        return jobs

    # Stdlib line-based fallback parser for GitHub Actions `jobs:` blocks.
    jobs = {}
    lines = text.splitlines()
    in_jobs = False
    current_job: Optional[str] = None
    in_needs_list = False
    job_indent: Optional[int] = None

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0 and stripped.startswith("jobs:"):
            in_jobs = True
            current_job = None
            continue
        if in_jobs and indent == 0 and not stripped.startswith("jobs:"):
            in_jobs = False
            current_job = None
            continue
        if not in_jobs:
            continue

        if job_indent is None and re.match(r"^[A-Za-z0-9_-]+:\s*$", stripped):
            job_indent = indent

        if job_indent is not None and indent == job_indent and re.match(r"^[A-Za-z0-9_-]+:\s*$", stripped):
            current_job = stripped[:-1].strip()
            in_needs_list = False
            jobs[current_job] = {"needs": [], "step_names": [], "step_runs": [], "raw_block": ""}
            continue

        if current_job is not None:
            jobs[current_job]["raw_block"] = f"{jobs[current_job]['raw_block']}\n{line}"
            if stripped.startswith("needs:"):
                val = stripped[len("needs:") :].strip()
                if val.startswith("[") and val.endswith("]"):
                    items = [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
                    jobs[current_job]["needs"].extend(items)  # type: ignore[union-attr]
                    in_needs_list = False
                elif val:
                    jobs[current_job]["needs"].append(val.strip("'\""))  # type: ignore[union-attr]
                    in_needs_list = False
                else:
                    in_needs_list = True
                continue
            if in_needs_list:
                if stripped.startswith("- "):
                    jobs[current_job]["needs"].append(stripped[2:].strip().strip("'\""))  # type: ignore[union-attr]
                    continue
                in_needs_list = False
            if stripped.startswith("- name:"):
                jobs[current_job]["step_names"].append(stripped[len("- name:") :].strip())  # type: ignore[union-attr]
            elif stripped.startswith("run:"):
                jobs[current_job]["step_runs"].append(stripped[len("run:") :].strip())  # type: ignore[union-attr]

    return jobs


def validate_needs_dag(jobs: Dict[str, Dict[str, object]]) -> List[str]:
    """Validates `needs` graph: anti-dangling, anti-self-loop, anti-cycle, and `needs.<job>.*` refs."""
    errors: List[str] = []
    job_ids = set(jobs.keys())

    # 1. Dangling & self-loop checks
    for job_id, meta in jobs.items():
        deps = list(meta.get("needs", []))  # type: ignore[arg-type]
        for dep in deps:
            if dep == job_id:
                errors.append(f"Self-loop detected in job '{job_id}'")
            elif dep not in job_ids:
                errors.append(f"Dangling needs dependency '{dep}' in job '{job_id}'")

        # Check needs.<job>.* expression references in job block
        raw_block = str(meta.get("raw_block", ""))
        for ref in re.findall(r"needs\.([A-Za-z0-9_-]+)\.", raw_block):
            if ref not in job_ids:
                errors.append(f"Dangling expression reference 'needs.{ref}.*' in job '{job_id}'")
            elif ref not in deps:
                errors.append(f"Expression 'needs.{ref}.*' used in job '{job_id}' without declaring needs: {ref}")

    # 2. Cycle detection via DFS 3-color marking
    state: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited

    def dfs(node: str, trail: List[str]) -> None:
        state[node] = 1
        for dep in jobs.get(node, {}).get("needs", []):  # type: ignore[union-attr]
            if dep not in job_ids:
                continue
            if state.get(dep, 0) == 1:
                errors.append(f"Cycle detected: {' -> '.join(trail + [dep])}")
            elif state.get(dep, 0) == 0:
                dfs(dep, trail + [dep])
        state[node] = 2

    for jid in sorted(job_ids):
        if state.get(jid, 0) == 0:
            dfs(jid, [jid])

    return errors


# ---------------------------------------------------------------------------
# Host-Only Allowlist Mirrors (RequestFilter.kt & MainActivity.kt)
# ---------------------------------------------------------------------------


def is_youtube_host(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return host == "youtube.com" or host.endswith(".youtube.com") or host == "youtu.be"


def is_google_auth_host(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return (
        host in {
            "accounts.google.com",
            "accounts.youtube.com",
            "myaccount.google.com",
            "consent.google.com",
            "consent.youtube.com",
        }
        or (host.endswith(".google.com") and host.startswith("accounts."))
    )


def is_any_video_playing_js_predicate(videos: List[Dict[str, object]]) -> bool:
    """Exact mirror of YouTubeScriptBuilder.kt `isAnyVideoPlaying()` predicate."""
    for v in videos:
        paused = bool(v.get("paused", True))
        ended = bool(v.get("ended", False))
        error = v.get("error")
        ready_state = int(v.get("readyState", 0))  # type: ignore[arg-type]
        if (not paused) and (not ended) and (not error) and (ready_state > 0):
            return True
    return False


# ---------------------------------------------------------------------------
# Test Suites
# ---------------------------------------------------------------------------


class TestKeepScreenOnAcceptanceCriteria(unittest.TestCase):
    """Verifies AC-01..AC-06 against production Kotlin/XML/ProGuard sources."""

    def test_ac01_active_video_keeps_screen_awake_window_flag(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        wake_src = WAKE_CONTROLLER.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        # MainActivity manages FLAG_KEEP_SCREEN_ON on window (covers inline & fullscreen).
        self.assertIn("WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON", main_src)
        self.assertIn("window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)", main_src)
        self.assertIn("window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)", main_src)
        self.assertNotIn("webView.keepScreenOn", main_src, "Must use window flag so fullscreen mode stays awake")

        # Pure-Kotlin state formula
        self.assertIn(
            "!isDestroyed && isActivityResumed && !isBlockedOverlayVisible && isVideoPlaying",
            wake_src,
        )

        # JS active video predicate
        self.assertIn("function isAnyVideoPlaying()", script_src)
        self.assertIn("!v.paused && !v.ended && !v.error && v.readyState > 0", script_src)

    def test_ac02_release_keep_screen_on_on_pause_ended_and_spa_nav(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        for evt in ("'play'", "'playing'", "'pause'", "'ended'", "'emptied'", "'error'", "'abort'"):
            self.assertIn(evt, script_src, f"Missing media event listener for {evt}")

        # SPA navigation hooks & safety sweep
        for token in (
            "history.pushState",
            "history.replaceState",
            "popstate",
            "yt-navigate-finish",
            "MutationObserver",
            "syncPlaybackState(false)",
        ):
            self.assertIn(token, script_src, f"Missing SPA/DOM playback sync hook: {token}")

        # Hard navigation reset in MainActivity.onPageStarted
        self.assertIn("playbackWakeController.onPageNavigationStarted()", main_src)

    def test_ac03_manual_power_off_and_background_playback_contract(self) -> None:
        manifest_src = MANIFEST.read_text(encoding="utf-8")
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        webview_src = FEUR_WEBVIEW.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        # No WAKE_LOCK permission or PowerManager.WakeLock anywhere in production code
        self.assertNotIn("WAKE_LOCK", manifest_src)
        for kt_file in APP_MAIN_DIR.rglob("*.kt"):
            kt_src = kt_file.read_text(encoding="utf-8")
            self.assertNotIn("PowerManager.WakeLock", kt_src, f"Forbidden WakeLock in {kt_file.name}")
            self.assertNotIn("newWakeLock", kt_src, f"Forbidden newWakeLock in {kt_file.name}")

        # MainActivity.onPause preserves background playback when enabled
        self.assertIn("playbackWakeController.onActivityPaused(backgroundPlayback = backgroundPlayback)", main_src)
        self.assertRegex(
            main_src,
            r"if\s*\(\s*!backgroundPlayback\s*\)\s*\{\s*webView\.onPause\(\)\s*\}",
        )

        # FeurWebView keeps visibility VISIBLE when backgroundPlaybackEnabled is true
        self.assertIn("backgroundPlaybackEnabled && visibility != View.VISIBLE", webview_src)
        self.assertIn("super.onWindowVisibilityChanged(View.VISIBLE)", webview_src)

        # JS visibility overrides remain intact
        self.assertIn("Object.defineProperty(document, 'hidden'", script_src)
        self.assertIn("Object.defineProperty(document, 'visibilityState'", script_src)
        self.assertIn("e.stopImmediatePropagation()", script_src)

    def test_ac04_idempotent_deduplicated_js_bridge_and_proguard(self) -> None:
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")
        webview_src = FEUR_WEBVIEW.read_text(encoding="utf-8")
        proguard_src = PROGUARD.read_text(encoding="utf-8")
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")

        # Idempotent guard & deduplication in JS
        self.assertIn("if (window.__feurtubeInstalled)", script_src)
        self.assertIn("let lastReportedPlaying = null;", script_src)
        self.assertIn("if (force || playing !== lastReportedPlaying)", script_src)
        self.assertIn("window.__feurtubeSyncPlayback = syncPlaybackState;", script_src)
        self.assertIn("window.FeurTubeBridge.onPlaybackStateChanged(playing)", script_src)

        # Bridge method annotated with @JavascriptInterface and dispatched to Main Looper
        self.assertRegex(
            webview_src,
            r"@JavascriptInterface\s+fun\s+onPlaybackStateChanged\s*\(\s*playing:\s*Boolean\s*\)",
        )
        self.assertIn("mainHandler.post { onPlaybackStateChangedCallback(playing) }", webview_src)

        # ProGuard retains all @JavascriptInterface methods on FeurTubeJsBridge
        self.assertIn("-keepclassmembers class com.feurtube.app.web.FeurTubeJsBridge", proguard_src)
        self.assertIn("@android.webkit.JavascriptInterface <methods>;", proguard_src)

        # Clean teardown prevents post-destroy callbacks
        self.assertIn('webView.removeJavascriptInterface("FeurTubeBridge")', main_src)

    def test_ac05_pure_kotlin_controller_and_jvm_unit_tests(self) -> None:
        wake_src = WAKE_CONTROLLER.read_text(encoding="utf-8")
        wake_test_src = WAKE_CONTROLLER_TEST.read_text(encoding="utf-8")
        script_test_src = SCRIPT_TEST.read_text(encoding="utf-8")

        # Zero Android framework imports in PlaybackWakeController.kt
        self.assertNotRegex(
            wake_src,
            re.compile(r"^\s*import\s+android\.", re.MULTILINE),
            "PlaybackWakeController must have zero android.* imports",
        )
        self.assertNotRegex(
            wake_src,
            re.compile(r"^\s*import\s+androidx\.", re.MULTILINE),
            "PlaybackWakeController must have zero androidx.* imports",
        )

        # All ADR-002 contract methods exist
        for method in (
            "fun onPlaybackStateChanged(playing: Boolean): Boolean",
            "fun onActivityResumed(): Boolean",
            "fun onActivityPaused(backgroundPlayback: Boolean): Boolean",
            "fun onBlockedOverlayVisibilityChanged(visible: Boolean): Boolean",
            "fun onFullscreenChanged(fullscreen: Boolean): Boolean",
            "fun onPageNavigationStarted(): Boolean",
            "fun onDestroy(): Boolean",
        ):
            self.assertIn(method, wake_src)

        # JVM unit tests exist and cover AC-01..AC-03 & EC-01..EC-06
        test_count = len(re.findall(r"@Test\b", wake_test_src))
        self.assertGreaterEqual(test_count, 7, "Expected >= 7 JUnit tests in PlaybackWakeControllerTest.kt")
        for marker in ("ac01", "ac02", "ac03", "ec03", "ec04", "ec05", "ec06"):
            self.assertIn(marker, wake_test_src.lower())

        self.assertIn("scriptBuilderIncludesIdempotentPlaybackObserverAndBackgroundHooks", script_test_src)

    def test_ac06_architecture_and_manifest_hardening_preserved(self) -> None:
        arch_src = ARCHITECTURE_DOC.read_text(encoding="utf-8")
        manifest_src = MANIFEST.read_text(encoding="utf-8")

        for section in ("ADR-001", "ADR-002", "ADR-003", "Surface Compatibility Impact Matrix"):
            self.assertIn(section, arch_src)

        self.assertIn('android:usesCleartextTraffic="false"', manifest_src)
        self.assertIn('android:allowBackup="false"', manifest_src)


class TestKeepScreenOnEdgeCases(unittest.TestCase):
    """Verifies EC-01..EC-06 via source assertions and deterministic behavioral models."""

    def test_ec01_dynamic_video_replacement_and_capture_phase_guard(self) -> None:
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")
        # Capture phase listener on document (third argument `true`) with VIDEO tag check
        self.assertRegex(
            script_src,
            r"document\.addEventListener\s*\(\s*evt\s*,\s*function\s*\(\s*e\s*\)\s*\{[\s\S]*?=== 'VIDEO'[\s\S]*?\}\s*,\s*true\s*\)",
        )

    def test_ec02_video_predicate_positive_and_negative_cases(self) -> None:
        # Active playing video -> True
        self.assertTrue(
            is_any_video_playing_js_predicate(
                [{"paused": False, "ended": False, "error": None, "readyState": 4}]
            )
        )
        # Paused video -> False
        self.assertFalse(
            is_any_video_playing_js_predicate(
                [{"paused": True, "ended": False, "error": None, "readyState": 4}]
            )
        )
        # Ended video -> False
        self.assertFalse(
            is_any_video_playing_js_predicate(
                [{"paused": False, "ended": True, "error": None, "readyState": 4}]
            )
        )
        # Errored video -> False
        self.assertFalse(
            is_any_video_playing_js_predicate(
                [{"paused": False, "ended": False, "error": {"code": 2}, "readyState": 2}]
            )
        )
        # Emptied / uninitialized (readyState == 0) -> False
        self.assertFalse(
            is_any_video_playing_js_predicate(
                [{"paused": False, "ended": False, "error": None, "readyState": 0}]
            )
        )
        # No videos (Subscriptions / Search / Library) -> False
        self.assertFalse(is_any_video_playing_js_predicate([]))
        # Multiple videos (one paused ad/preview, one playing) -> True
        self.assertTrue(
            is_any_video_playing_js_predicate(
                [
                    {"paused": True, "ended": False, "error": None, "readyState": 4},
                    {"paused": False, "ended": False, "error": None, "readyState": 3},
                ]
            )
        )

    def test_ec03_power_off_and_resume_ground_truth_resync(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        self.assertIn("window.__feurtubeSyncPlayback(true)", main_src)

        ctrl = PlaybackWakeControllerModel()
        self.assertFalse(ctrl.on_activity_resumed())
        self.assertTrue(ctrl.on_playback_state_changed(True))
        # Power off with background playback enabled: flag cleared, isVideoPlaying preserved
        self.assertFalse(ctrl.on_activity_paused(background_playback=True))
        self.assertTrue(ctrl.state.is_video_playing)
        # Screen back on: restores immediately
        self.assertTrue(ctrl.on_activity_resumed())
        # Ground-truth JS sync reports video ended while screen was off -> clears flag
        self.assertFalse(ctrl.on_playback_state_changed(False))
        self.assertEqual(ctrl.emissions, [True, False, True, False])

    def test_ec04_background_playback_disabled_resets_state(self) -> None:
        ctrl = PlaybackWakeControllerModel()
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertFalse(ctrl.on_activity_paused(background_playback=False))
        self.assertFalse(ctrl.state.is_video_playing)
        # Resuming does not falsely re-enable keep-screen-on
        self.assertFalse(ctrl.on_activity_resumed())
        self.assertEqual(ctrl.emissions, [True, False])

    def test_ec05_fullscreen_transitions_preserve_playback_state(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        self.assertIn("playbackWakeController.onFullscreenChanged(true)", main_src)
        self.assertIn("playbackWakeController.onFullscreenChanged(false)", main_src)

        ctrl = PlaybackWakeControllerModel()
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertTrue(ctrl.on_fullscreen_changed(True))
        self.assertTrue(ctrl.on_fullscreen_changed(False))
        self.assertEqual(ctrl.emissions, [True])  # Deduplicated: no spurious re-emissions

        # Pause inside fullscreen releases immediately
        self.assertTrue(ctrl.on_fullscreen_changed(True))
        self.assertFalse(ctrl.on_playback_state_changed(False))
        self.assertFalse(ctrl.on_fullscreen_changed(False))
        self.assertEqual(ctrl.emissions, [True, False])

    def test_ec06_blocked_overlay_and_destroy_reset_and_noop(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        self.assertIn("playbackWakeController.onBlockedOverlayVisibilityChanged(true)", main_src)
        self.assertIn("playbackWakeController.onBlockedOverlayVisibilityChanged(false)", main_src)
        self.assertIn("playbackWakeController.onDestroy()", main_src)

        ctrl = PlaybackWakeControllerModel()
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertFalse(ctrl.on_blocked_overlay_visibility_changed(True))
        self.assertFalse(ctrl.state.is_video_playing)
        self.assertFalse(ctrl.on_blocked_overlay_visibility_changed(False))

        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertFalse(ctrl.on_destroy())
        # Post-destroy events are strict no-ops
        self.assertFalse(ctrl.on_activity_resumed())
        self.assertFalse(ctrl.on_playback_state_changed(True))
        self.assertFalse(ctrl.on_fullscreen_changed(True))
        self.assertEqual(ctrl.emissions, [True, False, True, False])


class TestSecurityPerformanceAndAccessibilityGuardrails(unittest.TestCase):
    """Mandatory mobile/WebView guardrails: WCAG AA, anti-pattern bans, host-only allowlists."""

    def test_wcag_aa_contrast_ratios_from_monochrome_tokens(self) -> None:
        src = MONOCHROME_TOKENS.read_text(encoding="utf-8")
        tokens = parse_kotlin_argb_tokens(src)

        required_pairs = [
            ("ON_SURFACE", "SURFACE"),
            ("ON_SURFACE", "SURFACE_CONTAINER"),
            ("ON_SURFACE", "SURFACE_CONTAINER_HIGH"),
            ("ON_SURFACE_VARIANT", "SURFACE"),
            ("ON_SURFACE_VARIANT", "SURFACE_CONTAINER"),
            ("ON_SURFACE_VARIANT", "SURFACE_CONTAINER_HIGH"),
            ("ON_PRIMARY", "PRIMARY"),
        ]
        for fg_name, bg_name in required_pairs:
            self.assertIn(fg_name, tokens, f"Missing token {fg_name}")
            self.assertIn(bg_name, tokens, f"Missing token {bg_name}")
            ratio = wcag_contrast_ratio(tokens[fg_name], tokens[bg_name])
            self.assertGreaterEqual(
                ratio,
                4.5,
                f"WCAG 2.1 AA contrast failed for {fg_name} on {bg_name}: {ratio:.2f}:1 < 4.5:1",
            )

    def test_performance_anti_pattern_ban_scan(self) -> None:
        banned_tokens = ("backdrop-filter", "FLAG_BLUR_BEHIND", "LayerDrawable")
        for path in list(APP_MAIN_DIR.rglob("*.kt")) + list(APP_MAIN_DIR.rglob("*.xml")):
            content = path.read_text(encoding="utf-8")
            for token in banned_tokens:
                self.assertNotIn(token, content, f"Banned performance anti-pattern '{token}' found in {path}")

    def test_host_only_allowlist_negative_security_spoofing(self) -> None:
        # Verify production code uses host-only checks (not substring URL matching)
        rf_src = REQUEST_FILTER.read_text(encoding="utf-8")
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        self.assertIn('h == "youtube.com" || h.endsWith(".youtube.com") || h == "youtu.be"', rf_src)
        self.assertIn('host == "accounts.google.com"', main_src)

        # Positive cases
        for valid in (
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/",
            "https://youtube.com/feed/subscriptions",
            "https://youtu.be/dQw4w9WgXcQ",
        ):
            self.assertTrue(is_youtube_host(valid), f"Expected valid YouTube host: {valid}")

        for valid_auth in (
            "https://accounts.google.com/ServiceLogin",
            "https://accounts.youtube.com/accounts/SetSID",
            "https://consent.google.com/m",
        ):
            self.assertTrue(is_google_auth_host(valid_auth), f"Expected valid Google Auth host: {valid_auth}")

        # Negative spoofing cases (path, query, suffix, userinfo, malformed)
        spoofed_urls = [
            "https://evil.com/youtube.com/watch?v=1",
            "https://evil.com/?next=https://m.youtube.com",
            "https://notyoutube.com/watch?v=1",
            "https://youtube.com.evil.com/watch?v=1",
            "https://m.youtube.com@evil.com/watch?v=1",
            "https://youtu.be.evil.com/abc",
            "https://accounts.google.com.evil.com/ServiceLogin",
            "https://evil-accounts.google.com/ServiceLogin",
            "javascript:alert(1)//youtube.com",
            "not-a-valid-url",
            "",
        ]
        for spoof in spoofed_urls:
            self.assertFalse(is_youtube_host(spoof), f"YouTube allowlist spoofed by: {spoof}")
            self.assertFalse(is_google_auth_host(spoof), f"Google auth allowlist spoofed by: {spoof}")


class TestWorkflowStructuralAndDagContracts(unittest.TestCase):
    """Validates all .github/workflows/*.yml per-job structure and `needs` DAG."""

    def test_all_workflows_valid_structure_and_needs_dag(self) -> None:
        workflow_files = sorted(WORKFLOWS_DIR.glob("*.yml"))
        self.assertGreaterEqual(len(workflow_files), 2, "Expected build.yml and release.yml")

        for wf_path in workflow_files:
            content = wf_path.read_text(encoding="utf-8")
            jobs = parse_workflow_jobs(content)
            self.assertTrue(jobs, f"No jobs parsed from {wf_path.name}")

            dag_errors = validate_needs_dag(jobs)
            self.assertEqual(dag_errors, [], f"DAG errors in {wf_path.name}: {dag_errors}")

            # Verify no duplicate gate step names within the same job
            for job_id, meta in jobs.items():
                step_names = list(meta.get("step_names", []))  # type: ignore[arg-type]
                self.assertEqual(
                    len(step_names),
                    len(set(step_names)),
                    f"Duplicate step names detected in {wf_path.name} job '{job_id}': {step_names}",
                )

            # Both build.yml and release.yml must run Gradle unit tests
            self.assertIn("./gradlew testDebugUnitTest", content, f"Missing Gradle unit test gate in {wf_path.name}")

    def test_negative_workflow_dag_validator_catches_broken_graphs(self) -> None:
        # 1. Dangling needs
        dangling_jobs = {
            "publish": {"needs": ["verify-and-build"], "raw_block": ""},
        }
        self.assertTrue(any("Dangling needs" in e for e in validate_needs_dag(dangling_jobs)))

        # 2. Self-loop
        self_loop_jobs = {
            "build": {"needs": ["build"], "raw_block": ""},
        }
        self.assertTrue(any("Self-loop" in e for e in validate_needs_dag(self_loop_jobs)))

        # 3. 2-node cycle
        cycle_jobs = {
            "a": {"needs": ["b"], "raw_block": ""},
            "b": {"needs": ["a"], "raw_block": ""},
        }
        self.assertTrue(any("Cycle detected" in e for e in validate_needs_dag(cycle_jobs)))

        # 4. Dangling needs.<job>.* expression without declared needs
        expr_jobs = {
            "prepare": {"needs": [], "raw_block": ""},
            "release": {"needs": [], "raw_block": "if: needs.prepare.outputs.version != ''"},
        }
        self.assertTrue(any("without declaring needs: prepare" in e for e in validate_needs_dag(expr_jobs)))


if __name__ == "__main__":
    unittest.main()
