"""Static Contract & Behavioral Verification Suite for FeurTube.

Uses Python 3 standard library only (zero external pip dependencies) so it can run
deterministically in sandboxes without Android SDK/Gradle and as Gate #1 in CI/CD.

Covers:
- AC-01..AC-07 and EC-01..EC-07 from PRD.md & docs/ARCHITECTURE.md §8 (v0.1.3+
  Background Playback + Keep-Screen-On root-cause fix)
- Strict ban on screen wake locks (SCREEN_BRIGHT_WAKE_LOCK, SCREEN_DIM_WAKE_LOCK,
  FULL_WAKE_LOCK, ACQUIRE_CAUSES_WAKEUP) & CPU-only PARTIAL_WAKE_LOCK hygiene
- Pure-Python behavioral mirrors for PlaybackWakeController & JS Auto-Resume Guard
- Programmatic WCAG 2.1 AA contrast verification from MonochromeTokens.kt
- Performance anti-pattern ban scan (backdrop-filter, FLAG_BLUR_BEHIND, LayerDrawable)
- Host-only allowlist negative security tests against path/query/subdomain spoofing
- Shared Dual-Mode (PyYAML + stdlib) Workflow YAML/DAG parity & Release Workflow AC/EC
"""

from __future__ import annotations

import ast
import importlib.util
import pathlib
import re
import sys
import unittest
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple
from urllib.parse import urlparse

TESTS_DIR = pathlib.Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from workflow_dag_utils import parse_workflow_jobs, validate_needs_dag  # noqa: E402


REPO_ROOT = TESTS_DIR.parent
APP_MAIN_DIR = REPO_ROOT / "app" / "src" / "main"
APP_TEST_DIR = REPO_ROOT / "app" / "src" / "test"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

MAIN_ACTIVITY = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "MainActivity.kt"
WAKE_CONTROLLER = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "core" / "PlaybackWakeController.kt"
SCRIPT_BUILDER = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "core" / "YouTubeScriptBuilder.kt"
REQUEST_FILTER = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "core" / "RequestFilter.kt"
FEUR_WEBVIEW = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "web" / "FeurWebView.kt"
BG_SERVICE = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "service" / "BackgroundPlaybackService.kt"
MONOCHROME_TOKENS = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "ui" / "MonochromeTokens.kt"
MANIFEST = APP_MAIN_DIR / "AndroidManifest.xml"
PROGUARD = REPO_ROOT / "app" / "proguard-rules.pro"
WAKE_CONTROLLER_TEST = APP_TEST_DIR / "java" / "com" / "feurtube" / "app" / "core" / "PlaybackWakeControllerTest.kt"
SCRIPT_TEST = APP_TEST_DIR / "java" / "com" / "feurtube" / "app" / "core" / "RequestFilterAndScriptTest.kt"
ARCHITECTURE_DOC = REPO_ROOT / "docs" / "ARCHITECTURE.md"

FORBIDDEN_SCREEN_WAKE_LOCKS = (
    "SCREEN_BRIGHT_WAKE_LOCK",
    "SCREEN_DIM_WAKE_LOCK",
    "FULL_WAKE_LOCK",
    "ACQUIRE_CAUSES_WAKEUP",
)


# ---------------------------------------------------------------------------
# Pure-Python Reference Mirror of PlaybackWakeController (ADR-010)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaybackWakeStateModel:
    is_video_playing: bool = False
    is_activity_resumed: bool = False
    is_blocked_overlay_visible: bool = False
    is_fullscreen: bool = False
    is_destroyed: bool = False
    is_background_playback_enabled: bool = False

    @property
    def should_keep_screen_on(self) -> bool:
        return (
            not self.is_destroyed
            and self.is_activity_resumed
            and not self.is_blocked_overlay_visible
            and self.is_video_playing
        )

    @property
    def should_run_background_service(self) -> bool:
        return (
            not self.is_destroyed
            and self.is_background_playback_enabled
            and not self.is_blocked_overlay_visible
            and self.is_video_playing
        )


class PlaybackWakeControllerModel:
    """Reference behavioral model mirroring PlaybackWakeController.kt (v0.1.3+)."""

    def __init__(self, initial: PlaybackWakeStateModel | None = None) -> None:
        self.state = initial or PlaybackWakeStateModel()
        self._last_emitted_keep = self.state.should_keep_screen_on
        self._last_emitted_service = self.state.should_run_background_service
        self.emissions: List[bool] = []
        self.service_emissions: List[bool] = []

    @property
    def should_keep_screen_on(self) -> bool:
        return self.state.should_keep_screen_on

    @property
    def should_run_background_service(self) -> bool:
        return self.state.should_run_background_service

    def _update(self, next_state: PlaybackWakeStateModel) -> bool:
        self.state = next_state
        nxt_keep = self.state.should_keep_screen_on
        if nxt_keep != self._last_emitted_keep:
            self._last_emitted_keep = nxt_keep
            self.emissions.append(nxt_keep)

        nxt_service = self.state.should_run_background_service
        if nxt_service != self._last_emitted_service:
            self._last_emitted_service = nxt_service
            self.service_emissions.append(nxt_service)

        return nxt_keep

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
                is_background_playback_enabled=self.state.is_background_playback_enabled,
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
                is_background_playback_enabled=self.state.is_background_playback_enabled,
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
                is_background_playback_enabled=self.state.is_background_playback_enabled,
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
                is_background_playback_enabled=self.state.is_background_playback_enabled,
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
                is_background_playback_enabled=self.state.is_background_playback_enabled,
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
                is_background_playback_enabled=self.state.is_background_playback_enabled,
            )
        )

    def on_background_playback_enabled_changed(self, enabled: bool) -> bool:
        if self.state.is_destroyed:
            return False
        return self._update(
            PlaybackWakeStateModel(
                is_video_playing=self.state.is_video_playing,
                is_activity_resumed=self.state.is_activity_resumed,
                is_blocked_overlay_visible=self.state.is_blocked_overlay_visible,
                is_fullscreen=self.state.is_fullscreen,
                is_destroyed=self.state.is_destroyed,
                is_background_playback_enabled=enabled,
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
                is_background_playback_enabled=False,
            )
        )


class ScreenOffAutoResumeModel:
    """Reference behavioral mirror of YouTubeScriptBuilder.kt auto-resume guard (EC-02)."""

    MAX_AUTO_RESUME_ATTEMPTS = 3

    def __init__(self, background_playback: bool = True) -> None:
        self.background_playback = background_playback
        self.user_paused_by_media_session = False
        self.background_transitioning = False
        self.auto_resume_attempts = 0
        self.last_user_interaction_at = 0

    def notify_background_transition(self, entering: bool) -> None:
        self.background_transitioning = entering
        if entering:
            self.auto_resume_attempts = 0

    def media_action(self, action: str) -> None:
        if action == "pause":
            self.user_paused_by_media_session = True
        elif action == "play":
            self.user_paused_by_media_session = False

    def mark_user_interaction(self, now_ms: int) -> None:
        self.last_user_interaction_at = now_ms
        self.user_paused_by_media_session = False

    def on_video_pause(self, *, now_ms: int, video_ended: bool = False, video_paused: bool = True) -> bool:
        """Returns True iff the guard schedules an automatic video.play() resume."""
        if video_ended or self.user_paused_by_media_session:
            return False
        if not self.background_transitioning and (now_ms - self.last_user_interaction_at < 1200):
            return False
        if not self.background_transitioning:
            return False
        if not self.background_playback or not video_paused:
            return False
        if self.auto_resume_attempts >= self.MAX_AUTO_RESUME_ATTEMPTS:
            return False
        self.auto_resume_attempts += 1
        return True


# ---------------------------------------------------------------------------
# Helpers: WCAG 2.1 Contrast & Allowlist Mirrors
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
        host
        in {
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
# Test Suites: Background Playback & Keep-Screen-On (v0.1.3+ AC-01..AC-07)
# ---------------------------------------------------------------------------


class TestKeepScreenOnAcceptanceCriteria(unittest.TestCase):
    """Verifies AC-01..AC-07 against production Kotlin/XML/ProGuard sources."""

    def test_ac01_active_video_keeps_screen_awake_dual_layer_and_force_sync(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        wake_src = WAKE_CONTROLLER.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        # Dual-layer keep-screen-on: window flag + view-level sync (inline & fullscreen)
        self.assertIn("WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON", main_src)
        self.assertIn("window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)", main_src)
        self.assertIn("window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)", main_src)
        self.assertIn("rootContainer.keepScreenOn = keepOn", main_src)
        self.assertIn("webView.keepScreenOn = keepOn", main_src)
        self.assertIn("fullscreenContainer.keepScreenOn = keepOn", main_src)

        # Force-sync on both onResume and onPageFinished (zero desync after onPageStarted)
        force_sync_calls = main_src.count("window.__feurtubeSyncPlayback(true)")
        self.assertGreaterEqual(
            force_sync_calls,
            2,
            "MainActivity must invoke window.__feurtubeSyncPlayback(true) in both onResume and onPageFinished",
        )
        # Re-injection path in YouTubeScriptBuilder must also force-sync
        self.assertRegex(
            script_src,
            r"if\s*\(window\.__feurtubeInstalled\)\s*\{[\s\S]*?window\.__feurtubeSyncPlayback\(true\)",
        )

        # Pure-Kotlin state formula & JS predicate + timeupdate fallback
        self.assertIn(
            "!isDestroyed && isActivityResumed && !isBlockedOverlayVisible && isVideoPlaying",
            wake_src,
        )
        self.assertIn("function isAnyVideoPlaying()", script_src)
        self.assertIn("!v.paused && !v.ended && !v.error && v.readyState > 0", script_src)
        self.assertIn("'timeupdate'", script_src)

    def test_ac02_release_keep_screen_on_on_pause_ended_and_spa_nav(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        for evt in ("'play'", "'playing'", "'pause'", "'ended'", "'emptied'", "'error'", "'abort'", "'timeupdate'"):
            self.assertIn(evt, script_src, f"Missing media event listener for {evt}")

        for token in (
            "history.pushState",
            "history.replaceState",
            "popstate",
            "yt-navigate-finish",
            "MutationObserver",
            "syncPlaybackState(false)",
        ):
            self.assertIn(token, script_src, f"Missing SPA/DOM playback sync hook: {token}")

        self.assertIn("playbackWakeController.onPageNavigationStarted()", main_src)
        self.assertIn("playbackWakeController.onBlockedOverlayVisibilityChanged(true)", main_src)

    def test_ac03_manual_power_off_and_background_playback_resilience(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        webview_src = FEUR_WEBVIEW.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")
        service_src = BG_SERVICE.read_text(encoding="utf-8")

        # Strict ban on any screen wake lock across all production Kotlin files
        for kt_file in APP_MAIN_DIR.rglob("*.kt"):
            kt_src = kt_file.read_text(encoding="utf-8")
            for forbidden in FORBIDDEN_SCREEN_WAKE_LOCKS:
                self.assertNotIn(
                    forbidden,
                    kt_src,
                    f"Forbidden screen wake lock '{forbidden}' found in {kt_file.name}",
                )

        # BackgroundPlaybackService uses mediaPlayback FGS + CPU-only PARTIAL_WAKE_LOCK + MediaSession
        self.assertIn("FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK", service_src)
        self.assertIn("PowerManager.PARTIAL_WAKE_LOCK", service_src)
        self.assertIn("MediaSession", service_src)
        self.assertIn("Notification.MediaStyle()", service_src)

        # MainActivity preserves background playback & notifies JS background transition
        self.assertIn("playbackWakeController.onActivityPaused(backgroundPlayback = backgroundPlayback)", main_src)
        self.assertIn("window.__feurtubeNotifyBackgroundTransition(true)", main_src)
        self.assertIn("window.__feurtubeNotifyBackgroundTransition(false)", main_src)
        self.assertIn("BackgroundPlaybackService.start(this)", main_src)
        self.assertIn("BackgroundPlaybackService.stop(this)", main_src)
        self.assertRegex(
            main_src,
            r"if\s*\(\s*!backgroundPlayback\s*\)\s*\{\s*webView\.onPause\(\)\s*\}",
        )

        # FeurWebView triple visibility guard (ADR-011)
        for callback in (
            "override fun onWindowVisibilityChanged(visibility: Int)",
            "override fun dispatchWindowVisibilityChanged(visibility: Int)",
            "override fun onVisibilityChanged(changedView: View, visibility: Int)",
        ):
            self.assertIn(callback, webview_src, f"FeurWebView missing visibility guard: {callback}")
        self.assertIn("super.onWindowVisibilityChanged(View.VISIBLE)", webview_src)
        self.assertIn("super.dispatchWindowVisibilityChanged(View.VISIBLE)", webview_src)
        self.assertIn("super.onVisibilityChanged(changedView, View.VISIBLE)", webview_src)

        # JS visibility & background freeze suppression
        self.assertIn("Object.defineProperty(document, 'hidden'", script_src)
        self.assertIn("Object.defineProperty(document, 'visibilityState'", script_src)
        for suppressed_evt in ("'visibilitychange'", "'webkitvisibilitychange'", "'pagehide'", "'blur'", "'freeze'"):
            self.assertIn(suppressed_evt, script_src, f"Missing JS background suppression for {suppressed_evt}")
        self.assertIn("e.stopImmediatePropagation()", script_src)

    def test_ac04_foreground_service_and_partial_wake_lock_lifecycle_hygiene(self) -> None:
        service_src = BG_SERVICE.read_text(encoding="utf-8")
        wake_src = WAKE_CONTROLLER.read_text(encoding="utf-8")
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")

        # Pure-Kotlin service decision formula
        self.assertIn(
            "!isDestroyed && isBackgroundPlaybackEnabled && !isBlockedOverlayVisible && isVideoPlaying",
            wake_src,
        )

        # PARTIAL_WAKE_LOCK must use bounded safety timeout (never unbounded acquire()) and isHeld release guard
        self.assertIn("PowerManager.PARTIAL_WAKE_LOCK", service_src)
        self.assertIn("setReferenceCounted(false)", service_src)
        self.assertIn("acquire(WAKE_LOCK_TIMEOUT_MS)", service_src)
        self.assertNotRegex(service_src, r"\.acquire\s*\(\s*\)", "Unbounded acquire() without timeout is forbidden")
        self.assertRegex(service_src, r"if\s*\(\s*lock\.isHeld\s*\)\s*\{\s*lock\.release\(\)\s*\}")

        # Clean teardown on stop, task removal, and destroy
        self.assertIn("stopSelf()", service_src)
        self.assertIn("override fun onTaskRemoved", service_src)
        self.assertIn("releaseWakeLock()", service_src)
        self.assertIn("mediaSession?.setActive(false)", service_src)
        self.assertIn("mediaSession?.release()", service_src)
        self.assertIn("stopForeground(STOP_FOREGROUND_REMOVE)", service_src)

        # MainActivity.onDestroy cleans up callback, controller, JS bridge, WebView, and Service
        self.assertIn("BackgroundPlaybackService.onMediaAction = null", main_src)
        self.assertIn("playbackWakeController.onDestroy()", main_src)
        self.assertIn('webView.removeJavascriptInterface("FeurTubeBridge")', main_src)
        self.assertIn("webView.destroy()", main_src)
        self.assertIn("BackgroundPlaybackService.stop(this)", main_src)

    def test_ac05_android_manifest_notification_and_proguard_readiness(self) -> None:
        manifest_src = MANIFEST.read_text(encoding="utf-8")
        proguard_src = PROGUARD.read_text(encoding="utf-8")
        webview_src = FEUR_WEBVIEW.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        # Android 8-15 Manifest permissions & service declaration
        for perm in (
            "android.permission.FOREGROUND_SERVICE",
            "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK",
            "android.permission.WAKE_LOCK",
            "android.permission.POST_NOTIFICATIONS",
        ):
            self.assertIn(perm, manifest_src, f"AndroidManifest.xml missing required permission: {perm}")

        self.assertIn('android:name=".service.BackgroundPlaybackService"', manifest_src)
        self.assertIn('android:exported="false"', manifest_src)
        self.assertIn('android:foregroundServiceType="mediaPlayback"', manifest_src)
        self.assertIn('android:usesCleartextTraffic="false"', manifest_src)
        self.assertIn('android:allowBackup="false"', manifest_src)

        # ProGuard / R8 hardening for FeurTubeJsBridge & BackgroundPlaybackService
        self.assertIn("-keepattributes JavascriptInterface,AnnotationDefault", proguard_src)
        self.assertIn("-keep class com.feurtube.app.web.FeurTubeJsBridge", proguard_src)
        self.assertIn("-keepclassmembers class com.feurtube.app.web.FeurTubeJsBridge", proguard_src)
        self.assertIn("@android.webkit.JavascriptInterface <methods>;", proguard_src)
        self.assertIn("-keep class com.feurtube.app.service.BackgroundPlaybackService", proguard_src)

        # Idempotent JS bridge & main-thread dispatch
        self.assertIn("if (window.__feurtubeInstalled)", script_src)
        self.assertIn("let lastReportedPlaying = null;", script_src)
        self.assertIn("if (force || playing !== lastReportedPlaying)", script_src)
        self.assertIn("window.__feurtubeSyncPlayback = syncPlaybackState;", script_src)
        self.assertIn("window.FeurTubeBridge.onPlaybackStateChanged(playing)", script_src)
        self.assertRegex(
            webview_src,
            r"@JavascriptInterface\s+fun\s+onPlaybackStateChanged\s*\(\s*playing:\s*Boolean\s*\)",
        )
        self.assertIn("mainHandler.post { onPlaybackStateChangedCallback(playing) }", webview_src)

    def test_ac06_pure_kotlin_controller_and_jvm_unit_tests(self) -> None:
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

        for method in (
            "fun onPlaybackStateChanged(playing: Boolean): Boolean",
            "fun onActivityResumed(): Boolean",
            "fun onActivityPaused(backgroundPlayback: Boolean): Boolean",
            "fun onBlockedOverlayVisibilityChanged(visible: Boolean): Boolean",
            "fun onFullscreenChanged(fullscreen: Boolean): Boolean",
            "fun onPageNavigationStarted(): Boolean",
            "fun onBackgroundPlaybackEnabledChanged(enabled: Boolean): Boolean",
            "fun onDestroy(): Boolean",
        ):
            self.assertIn(method, wake_src)

        test_count = len(re.findall(r"@Test\b", wake_test_src))
        self.assertGreaterEqual(test_count, 12, "Expected >= 12 JUnit tests in PlaybackWakeControllerTest.kt")
        for marker in ("ac01", "ac02", "ac03", "ec03", "ec04", "ec05", "ec06", "ec07", "shouldrunbackgroundservice"):
            self.assertIn(marker, wake_test_src.lower())

        for token in (
            "scriptBuilderIncludesIdempotentPlaybackObserverAndBackgroundHooks",
            "'timeupdate'",
            "'webkitvisibilitychange'",
            "'pagehide'",
            "'blur'",
            "'freeze'",
            "__feurtubeNotifyBackgroundTransition",
            "__feurtubeMediaAction",
        ):
            self.assertIn(token, script_test_src)

    def test_ac07_architecture_docs_and_dual_mode_yaml_parser_parity(self) -> None:
        arch_src = ARCHITECTURE_DOC.read_text(encoding="utf-8")
        for section in ("ADR-008", "ADR-009", "ADR-010", "ADR-011", "ADR-012", "Surface Compatibility Impact Matrix"):
            self.assertIn(section, arch_src)

        # Dual-mode YAML parser parity: PyYAML mode vs stdlib fallback must match structurally
        workflow_files = sorted(WORKFLOWS_DIR.glob("*.yml"))
        self.assertGreaterEqual(len(workflow_files), 2)
        for wf_path in workflow_files:
            content = wf_path.read_text(encoding="utf-8")
            parsed_default = parse_workflow_jobs(content, force_stdlib=False)
            parsed_stdlib = parse_workflow_jobs(content, force_stdlib=True)
            self.assertEqual(set(parsed_default.keys()), set(parsed_stdlib.keys()), f"Job keys mismatch in {wf_path.name}")
            for job_id in parsed_default:
                for field in ("needs", "permissions", "step_names", "needs_refs"):
                    self.assertEqual(
                        parsed_default[job_id][field],
                        parsed_stdlib[job_id][field],
                        f"Dual-mode parity mismatch for {wf_path.name}:{job_id}.{field}",
                    )


# ---------------------------------------------------------------------------
# Test Suites: Negative & Edge Cases (EC-01..EC-07)
# ---------------------------------------------------------------------------


class TestKeepScreenOnEdgeCases(unittest.TestCase):
    """Verifies EC-01..EC-07 via source assertions and deterministic behavioral models."""

    def test_ec01_navigation_desync_fix_and_capture_phase_guard(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        # Capture-phase listener on document for VIDEO events (including timeupdate)
        self.assertRegex(
            script_src,
            r"document\.addEventListener\s*\(\s*evt\s*,\s*function\s*\(\s*e\s*\)\s*\{[\s\S]*?=== 'VIDEO'[\s\S]*?\}\s*,\s*true\s*\)",
        )
        # onPageStarted resets native state, onPageFinished force-syncs JS -> native
        self.assertRegex(
            main_src,
            r"override fun onPageStarted[\s\S]*?playbackWakeController\.onPageNavigationStarted\(\)",
        )
        self.assertRegex(
            main_src,
            r"override fun onPageFinished[\s\S]*?window\.__feurtubeSyncPlayback\(true\)",
        )

        # Behavioral verification: hard navigation reset followed by force-sync restores keep-screen-on
        ctrl = PlaybackWakeControllerModel()
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertFalse(ctrl.on_page_navigation_started())
        self.assertFalse(ctrl.state.is_video_playing)
        # Force-sync from onPageFinished re-reports True -> immediately re-enables FLAG_KEEP_SCREEN_ON
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertEqual(ctrl.emissions, [True, False, True])

    def test_ec02_screen_off_auto_resume_vs_manual_user_pause_and_predicate(self) -> None:
        script_src = SCRIPT_BUILDER.read_text(encoding="utf-8")

        # Verify auto-resume guard & user pause distinction in production JS
        for token in (
            "window.__feurtubeNotifyBackgroundTransition",
            "window.__feurtubeMediaAction",
            "userPausedByMediaSession",
            "lastUserInteractionAt",
            "MAX_AUTO_RESUME_ATTEMPTS",
            "function attemptAutoResume(video)",
        ):
            self.assertIn(token, script_src, f"Missing JS auto-resume guard token: {token}")

        # 1. JS isAnyVideoPlaying() predicate positive & negative cases
        self.assertTrue(
            is_any_video_playing_js_predicate([{"paused": False, "ended": False, "error": None, "readyState": 4}])
        )
        self.assertFalse(
            is_any_video_playing_js_predicate([{"paused": True, "ended": False, "error": None, "readyState": 4}])
        )
        self.assertFalse(
            is_any_video_playing_js_predicate([{"paused": False, "ended": True, "error": None, "readyState": 4}])
        )
        self.assertFalse(
            is_any_video_playing_js_predicate([{"paused": False, "ended": False, "error": {"code": 2}, "readyState": 2}])
        )
        self.assertFalse(
            is_any_video_playing_js_predicate([{"paused": False, "ended": False, "error": None, "readyState": 0}])
        )
        self.assertFalse(is_any_video_playing_js_predicate([]))

        # 2. Auto-resume guard behavioral model: system screen-off pause vs manual user pause
        guard = ScreenOffAutoResumeModel(background_playback=True)
        # Foreground user tap pause -> MUST NOT auto-resume
        guard.mark_user_interaction(now_ms=10_000)
        self.assertFalse(guard.on_video_pause(now_ms=10_200, video_ended=False))

        # Screen-off transition -> system pause auto-resumes up to MAX_AUTO_RESUME_ATTEMPTS (3)
        guard.notify_background_transition(True)
        self.assertTrue(guard.on_video_pause(now_ms=20_000, video_ended=False))
        self.assertTrue(guard.on_video_pause(now_ms=20_300, video_ended=False))
        self.assertTrue(guard.on_video_pause(now_ms=20_600, video_ended=False))
        # 4th consecutive attempt is bounded (no infinite retry loop)
        self.assertFalse(guard.on_video_pause(now_ms=20_900, video_ended=False))

        # New screen-off transition resets attempt budget, but MediaSession user pause MUST NOT auto-resume
        guard.notify_background_transition(True)
        guard.media_action("pause")
        self.assertFalse(guard.on_video_pause(now_ms=30_000, video_ended=False))

        # Video ended while screen off MUST NOT auto-resume
        guard.media_action("play")
        self.assertFalse(guard.on_video_pause(now_ms=31_000, video_ended=True))

        # Disabled background playback MUST NOT auto-resume
        guard_off = ScreenOffAutoResumeModel(background_playback=False)
        guard_off.notify_background_transition(True)
        self.assertFalse(guard_off.on_video_pause(now_ms=40_000, video_ended=False))

    def test_ec03_fullscreen_screen_off_resilience_and_resume_resync(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        # Fullscreen hides chromeContainer with INVISIBLE (not GONE) to avoid aggressive WebView timer throttling
        self.assertIn("chromeContainer.visibility = View.INVISIBLE", main_src)
        self.assertIn("playbackWakeController.onFullscreenChanged(true)", main_src)
        self.assertIn("playbackWakeController.onFullscreenChanged(false)", main_src)

        ctrl = PlaybackWakeControllerModel()
        ctrl.on_background_playback_enabled_changed(True)
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertTrue(ctrl.should_run_background_service)

        # Enter fullscreen -> stays awake, no spurious re-emission
        self.assertTrue(ctrl.on_fullscreen_changed(True))
        self.assertEqual(ctrl.emissions, [True])

        # Press Power in fullscreen -> screen-on cleared, FGS stays running, playback preserved
        self.assertFalse(ctrl.on_activity_paused(background_playback=True))
        self.assertTrue(ctrl.state.is_video_playing)
        self.assertTrue(ctrl.should_run_background_service)

        # Wake screen back up -> keep-screen-on immediately restored
        self.assertTrue(ctrl.on_activity_resumed())
        self.assertEqual(ctrl.emissions, [True, False, True])
        self.assertEqual(ctrl.service_emissions, [True])

    def test_ec04_background_playback_disabled_stops_service_and_clears_flag(self) -> None:
        ctrl = PlaybackWakeControllerModel()
        ctrl.on_background_playback_enabled_changed(True)
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertTrue(ctrl.should_run_background_service)

        # Disabling preference while playing stops FGS immediately while foreground stays awake
        self.assertTrue(ctrl.on_background_playback_enabled_changed(False))
        self.assertFalse(ctrl.should_run_background_service)
        self.assertTrue(ctrl.should_keep_screen_on)

        # Power off / background with backgroundPlayback = false resets playback & clears keep-screen-on
        self.assertFalse(ctrl.on_activity_paused(background_playback=False))
        self.assertFalse(ctrl.state.is_video_playing)
        self.assertFalse(ctrl.should_keep_screen_on)
        self.assertFalse(ctrl.should_run_background_service)
        self.assertFalse(ctrl.on_activity_resumed())
        self.assertEqual(ctrl.emissions, [True, False])
        self.assertEqual(ctrl.service_emissions, [True, False])

    def test_ec05_video_ended_while_screen_off_stops_service_and_keeps_flag_off(self) -> None:
        ctrl = PlaybackWakeControllerModel()
        ctrl.on_background_playback_enabled_changed(True)
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertTrue(ctrl.should_run_background_service)

        # Screen off with background playback active
        self.assertFalse(ctrl.on_activity_paused(background_playback=True))
        self.assertTrue(ctrl.should_run_background_service)

        # Video finishes while screen is off -> FGS stops & wake lock released
        self.assertFalse(ctrl.on_playback_state_changed(False))
        self.assertFalse(ctrl.should_run_background_service)

        # Screen turned back on -> keep-screen-on remains False so screen sleeps normally
        self.assertFalse(ctrl.on_activity_resumed())
        self.assertFalse(ctrl.should_keep_screen_on)
        self.assertEqual(ctrl.emissions, [True, False])
        self.assertEqual(ctrl.service_emissions, [True, False])

    def test_ec06_post_notifications_denied_defensive_fgs_handling(self) -> None:
        service_src = BG_SERVICE.read_text(encoding="utf-8")

        # Both startForegroundService and startForeground must be guarded against SecurityException & IllegalStateException
        self.assertGreaterEqual(service_src.count("catch (_: SecurityException)"), 2)
        self.assertGreaterEqual(service_src.count("catch (_: IllegalStateException)"), 2)
        self.assertIn("Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q", service_src)
        self.assertIn("ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK", service_src)

    def test_ec07_screen_wake_lock_ban_and_blocked_overlay_destroy_teardown(self) -> None:
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        self.assertIn("playbackWakeController.onBlockedOverlayVisibilityChanged(true)", main_src)
        self.assertIn("playbackWakeController.onBlockedOverlayVisibilityChanged(false)", main_src)
        self.assertIn("playbackWakeController.onDestroy()", main_src)

        # Zero forbidden screen wake locks across all production Kotlin & XML files
        for path in list(APP_MAIN_DIR.rglob("*.kt")) + list(APP_MAIN_DIR.rglob("*.xml")):
            src = path.read_text(encoding="utf-8")
            for forbidden in FORBIDDEN_SCREEN_WAKE_LOCKS:
                self.assertNotIn(forbidden, src, f"Forbidden screen wake lock '{forbidden}' in {path}")

        ctrl = PlaybackWakeControllerModel()
        ctrl.on_background_playback_enabled_changed(True)
        ctrl.on_activity_resumed()
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertTrue(ctrl.should_run_background_service)

        # Blocked overlay immediately clears both keep-screen-on and background service
        self.assertFalse(ctrl.on_blocked_overlay_visibility_changed(True))
        self.assertFalse(ctrl.state.is_video_playing)
        self.assertFalse(ctrl.should_keep_screen_on)
        self.assertFalse(ctrl.should_run_background_service)
        self.assertFalse(ctrl.on_blocked_overlay_visibility_changed(False))

        # Resume playback, then destroy -> clears both and ignores all subsequent events
        self.assertTrue(ctrl.on_playback_state_changed(True))
        self.assertTrue(ctrl.should_run_background_service)
        self.assertFalse(ctrl.on_destroy())
        self.assertFalse(ctrl.should_keep_screen_on)
        self.assertFalse(ctrl.should_run_background_service)

        # Strict post-destroy no-ops
        self.assertFalse(ctrl.on_activity_resumed())
        self.assertFalse(ctrl.on_background_playback_enabled_changed(True))
        self.assertFalse(ctrl.on_playback_state_changed(True))
        self.assertFalse(ctrl.on_fullscreen_changed(True))
        self.assertFalse(ctrl.should_keep_screen_on)
        self.assertFalse(ctrl.should_run_background_service)
        self.assertEqual(ctrl.emissions, [True, False, True, False])
        self.assertEqual(ctrl.service_emissions, [True, False, True, False])


# ---------------------------------------------------------------------------
# Mandatory Mobile / WebView Guardrails (WCAG AA, Anti-Patterns, Security)
# ---------------------------------------------------------------------------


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
        rf_src = REQUEST_FILTER.read_text(encoding="utf-8")
        main_src = MAIN_ACTIVITY.read_text(encoding="utf-8")
        self.assertIn('h == "youtube.com" || h.endsWith(".youtube.com") || h == "youtu.be"', rf_src)
        self.assertIn('host == "accounts.google.com"', main_src)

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


# ---------------------------------------------------------------------------
# Workflow YAML & DAG Integrity (Shared Dual-Mode Helper)
# ---------------------------------------------------------------------------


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

            for job_id, meta in jobs.items():
                step_names = list(meta.get("step_names", []))
                self.assertEqual(
                    len(step_names),
                    len(set(step_names)),
                    f"Duplicate step names detected in {wf_path.name} job '{job_id}': {step_names}",
                )

            self.assertIn("./gradlew testDebugUnitTest", content, f"Missing Gradle unit test gate in {wf_path.name}")

    def test_negative_workflow_dag_validator_catches_broken_graphs(self) -> None:
        dangling_jobs = {"publish": {"needs": ["verify-and-build"], "raw_block": ""}}
        self.assertTrue(any("Dangling needs" in e for e in validate_needs_dag(dangling_jobs)))

        self_loop_jobs = {"build": {"needs": ["build"], "raw_block": ""}}
        self.assertTrue(any("Self-loop" in e for e in validate_needs_dag(self_loop_jobs)))

        cycle_jobs = {
            "a": {"needs": ["b"], "raw_block": ""},
            "b": {"needs": ["a"], "raw_block": ""},
        }
        self.assertTrue(any("Cycle detected" in e for e in validate_needs_dag(cycle_jobs)))

        expr_jobs = {
            "prepare": {"needs": [], "raw_block": ""},
            "release": {"needs": [], "raw_block": "if: needs.prepare.outputs.version != ''"},
        }
        self.assertTrue(any("without declaring needs: prepare" in e for e in validate_needs_dag(expr_jobs)))


# ---------------------------------------------------------------------------
# Automated Post-PR Build & Release APK Workflow (Zero-Regression Suite)
# ---------------------------------------------------------------------------

SCRIPTS_DIR = REPO_ROOT / ".github" / "scripts"
RESOLVE_RELEASE_SCRIPT = SCRIPTS_DIR / "resolve_release.py"
GENERATE_CHANGELOG_SCRIPT = SCRIPTS_DIR / "generate_changelog.py"
BUILD_WORKFLOW_FILE = WORKFLOWS_DIR / "build.yml"
RELEASE_WORKFLOW_FILE = WORKFLOWS_DIR / "release.yml"
APP_BUILD_GRADLE = REPO_ROOT / "app" / "build.gradle.kts"
UPDATE_CHECKER_KT = APP_MAIN_DIR / "java" / "com" / "feurtube" / "app" / "update" / "UpdateChecker.kt"
DEPLOYMENT_LOG_DOC = REPO_ROOT / "docs" / "devops" / "DEPLOYMENT_LOG.md"


def _load_python_script(script_path: pathlib.Path, module_name: str) -> Any:
    """Dynamically imports a pure-Python helper script from .github/scripts/."""
    if not script_path.is_file():
        raise AssertionError(f"Required CI/CD helper script not found: {script_path.relative_to(REPO_ROOT)}")
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"Unable to create module spec for {script_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _update_checker_parse_semver(raw: str) -> List[int]:
    """Exact Python mirror of UpdateChecker.kt `parseSemver(raw: String)`."""
    clean = raw.strip()
    if clean.startswith(("v", "V")):
        clean = clean[1:]
    clean = clean.split("-", 1)[0]
    parts: List[int] = []
    for part in clean.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return parts


def _update_checker_is_newer(remote_tag: str, local_version: str) -> bool:
    """Exact Python mirror of UpdateChecker.kt `isNewerVersion(remoteTag, localVersion)`."""
    remote_parts = _update_checker_parse_semver(remote_tag)
    local_parts = _update_checker_parse_semver(local_version)
    length = max(len(remote_parts), len(local_parts))
    for i in range(length):
        r = remote_parts[i] if i < len(remote_parts) else 0
        l = local_parts[i] if i < len(local_parts) else 0
        if r != l:
            return r > l
    return False


class TestReleaseWorkflowAcceptanceCriteria(unittest.TestCase):
    """Independent QA verification for Automated Post-PR Build & Release APK."""

    def test_release_ac01_post_pr_merge_trigger_and_guard(self) -> None:
        content = RELEASE_WORKFLOW_FILE.read_text(encoding="utf-8")

        self.assertRegex(
            content,
            r"(?ms)^on:\s*.*?^\s{2}pull_request:\s*.*?^\s{4}types:\s*\[?\s*closed\s*\]?",
            "release.yml must trigger on pull_request types: [closed]",
        )
        self.assertRegex(
            content,
            r"(?ms)^\s{2}pull_request:.*?branches:.*?main.*?master",
            "release.yml pull_request trigger must target main and master branches",
        )
        self.assertRegex(content, r"(?ms)^\s{2}push:\s*\n\s{4}tags:\s*.*?'v\*'", "release.yml must preserve push tag v*")
        self.assertRegex(content, r"(?m)^\s{2}workflow_dispatch:", "release.yml must preserve workflow_dispatch")
        self.assertIn("github.event.pull_request.merged", content)

    def test_release_ac02_two_job_dag_and_least_privilege_permissions(self) -> None:
        build_text = BUILD_WORKFLOW_FILE.read_text(encoding="utf-8")
        release_text = RELEASE_WORKFLOW_FILE.read_text(encoding="utf-8")

        jobs = parse_workflow_jobs(release_text)
        self.assertEqual(set(jobs.keys()), {"prepare", "release"})
        self.assertEqual(jobs["prepare"]["needs"], [])
        self.assertEqual(jobs["release"]["needs"], ["prepare"])
        self.assertEqual(validate_needs_dag(jobs), [])

        # Structured permissions check (dual-mode safe — never raw substring on str(dict))
        self.assertRegex(build_text, r"(?m)^permissions:\s*\n\s+contents:\s*read\b")
        build_jobs = parse_workflow_jobs(build_text)
        for jid, jmeta in build_jobs.items():
            self.assertNotEqual(
                jmeta["permissions"].get("contents"),
                "write",
                f"build.yml job '{jid}' must not escalate to contents: write",
            )
        self.assertRegex(release_text, r"(?m)^permissions:\s*\n\s+contents:\s*read\b")
        self.assertNotEqual(
            jobs["prepare"]["permissions"].get("contents"),
            "write",
            "prepare job must NOT escalate to contents: write",
        )
        self.assertEqual(
            jobs["release"]["permissions"].get("contents"),
            "write",
            "release job must scope contents: write at job level",
        )

        # Concurrency policies
        self.assertRegex(
            build_text,
            r"(?m)^concurrency:\s*\n\s+group:\s*build-\$\{\{\s*github\.workflow\s*\}\}-\$\{\{\s*github\.ref\s*\}\}\s*\n\s+cancel-in-progress:\s*true\b",
        )
        self.assertRegex(
            release_text,
            r"(?m)^concurrency:\s*\n\s+group:\s*release-\$\{\{\s*github\.workflow\s*\}\}-\$\{\{\s*github\.ref\s*\}\}\s*\n\s+cancel-in-progress:\s*false\b",
        )

    def test_release_ac03_deterministic_semver_resolution_and_update_checker_compat(self) -> None:
        mod = _load_python_script(RESOLVE_RELEASE_SCRIPT, "qa_resolve_release")

        gradle_text = APP_BUILD_GRADLE.read_text(encoding="utf-8")
        base_ver = mod.parse_version_name(gradle_text)
        self.assertRegex(base_ver, r"^\d+\.\d+\.\d+$")

        first = mod.resolve_release(
            "pull_request",
            pr_merged=True,
            base_version=base_ver,
            existing_tags=(),
            merge_commit_sha="1111111",
            base_ref="main",
        )
        self.assertTrue(first.should_release)
        self.assertEqual(first.version, base_ver)
        self.assertEqual(first.tag, f"v{base_ver}")
        self.assertFalse(first.is_prerelease)
        self.assertEqual(first.target_ref, "1111111")

        stable_push = mod.resolve_release("push", ref_name="v0.2.0", github_sha="2222222")
        self.assertTrue(stable_push.should_release)
        self.assertEqual(stable_push.tag, "v0.2.0")
        self.assertFalse(stable_push.is_prerelease)

        pre_push = mod.resolve_release("push", ref_name="v0.2.0-rc.1", github_sha="3333333")
        self.assertTrue(pre_push.should_release)
        self.assertEqual(pre_push.tag, "v0.2.0-rc.1")
        self.assertTrue(pre_push.is_prerelease)

        update_checker_src = UPDATE_CHECKER_KT.read_text(encoding="utf-8")
        self.assertIn("/releases/latest", update_checker_src)
        self.assertIn("fun isNewerVersion", update_checker_src)
        bumped = mod.resolve_release(
            "pull_request",
            pr_merged=True,
            base_version=base_ver,
            existing_tags=(f"v{base_ver}",),
            merge_commit_sha="4444444",
        )
        self.assertTrue(_update_checker_is_newer(bumped.tag, base_ver))

    def test_release_ac04_verification_gate_order_and_artifact_integrity(self) -> None:
        release_text = RELEASE_WORKFLOW_FILE.read_text(encoding="utf-8")
        jobs = parse_workflow_jobs(release_text)
        self.assertIn("release", jobs)
        release_block = str(jobs["release"].get("raw_block", ""))

        idx_static = release_block.find("python3 -m unittest discover -s tests -v")
        idx_unit = release_block.find("./gradlew testDebugUnitTest")
        idx_apk = release_block.find("./gradlew assembleRelease")
        idx_changelog = release_block.find("generate_changelog.py")
        idx_publish = release_block.find("softprops/action-gh-release@v2")

        self.assertGreater(idx_static, -1)
        self.assertGreater(idx_unit, idx_static)
        self.assertGreater(idx_apk, idx_unit)
        self.assertGreater(idx_changelog, idx_apk)
        self.assertGreater(idx_publish, idx_changelog)

        self.assertIn("-Pfeurtube.repo=${{ github.repository }}", release_block)
        self.assertIn("needs.prepare.outputs.tag", release_block)
        self.assertIn(".sha256", release_block)

        chg = _load_python_script(GENERATE_CHANGELOG_SCRIPT, "qa_generate_changelog")
        notes = chg.build_changelog(
            tag="v0.1.2",
            pr_number="42",
            pr_title="Automate post-PR APK release workflow",
            pr_author="nawa316",
            commits=["ci: add post-PR release pipeline", "test: add DAG negative tests"],
            apk_filename="FeurTube-v0.1.2.apk",
            sha256="a" * 64,
        )
        preview = notes.strip()[:400]
        self.assertIn("#42", preview)
        self.assertIn("Automate post-PR APK release workflow", preview)
        self.assertIn("a" * 64, notes)
        self.assertIn("FeurTube-v0.1.2.apk", notes)

    def test_release_ac05_keystore_optionality_trusted_checkout_and_secret_hygiene(self) -> None:
        release_text = RELEASE_WORKFLOW_FILE.read_text(encoding="utf-8")

        self.assertIn('if [ -n "$FEURTUBE_KEYSTORE_BASE64" ]', release_text)
        self.assertNotRegex(release_text, r"echo\s+.*\$\{\{\s*secrets\.")
        self.assertNotIn("github.event.pull_request.head.sha", release_text)
        self.assertNotIn("github.event.pull_request.head.ref", release_text)
        self.assertIn("github.event.pull_request.base.ref", release_text)

        for untrusted in ("github.event.pull_request.title", "github.event.pull_request.user.login"):
            for line in release_text.splitlines():
                if untrusted in line:
                    self.assertRegex(
                        line.strip(),
                        r"^[A-Z0-9_]+:\s*\$\{\{",
                        f"Untrusted expression '{untrusted}' must only be passed via env: ({line})",
                    )

    def test_release_ac06_pure_stdlib_scripts_and_deployment_log_contract(self) -> None:
        stdlib_names = set(sys.stdlib_module_names)
        for script_path in (RESOLVE_RELEASE_SCRIPT, GENERATE_CHANGELOG_SCRIPT):
            self.assertTrue(script_path.is_file())
            tree = ast.parse(script_path.read_text(encoding="utf-8"), filename=str(script_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(top, stdlib_names, f"Non-stdlib import '{top}' in {script_path.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertIn(top, stdlib_names, f"Non-stdlib import '{top}' in {script_path.name}")

        log_text = DEPLOYMENT_LOG_DOC.read_text(encoding="utf-8")
        for marker in (
            "resolve_release.py",
            "generate_changelog.py",
            "EXECUTED",
            "AUTOMATED_BY_GITFLOW",
            "MANUAL_HANDOFF_REQUIRED",
            "Human Approval Gate #2",
            "Rollback",
        ):
            self.assertIn(marker, log_text)


class TestReleaseWorkflowEdgeCases(unittest.TestCase):
    """Independent QA verification for Release Workflow negative & edge-case scenarios."""

    def test_release_ec01_unmerged_pr_closed_skips_cleanly(self) -> None:
        mod = _load_python_script(RESOLVE_RELEASE_SCRIPT, "qa_resolve_release")
        decision = mod.resolve_release(
            "pull_request",
            pr_merged=False,
            base_version="0.1.1",
            existing_tags=("v0.1.1",),
            merge_commit_sha="",
            base_ref="main",
        )
        self.assertFalse(decision.should_release)
        self.assertEqual(decision.version, "")
        self.assertEqual(decision.tag, "")
        self.assertEqual(decision.target_ref, "")
        self.assertTrue(decision.skip_reason)

        release_text = RELEASE_WORKFLOW_FILE.read_text(encoding="utf-8")
        self.assertIn("needs.prepare.outputs.should_release == 'true'", release_text)

    def test_release_ec02_existing_tag_collision_auto_bumps_patch(self) -> None:
        mod = _load_python_script(RESOLVE_RELEASE_SCRIPT, "qa_resolve_release")
        decision = mod.resolve_release(
            "pull_request",
            pr_merged=True,
            base_version="0.1.1",
            existing_tags=("v0.1.0", "v0.1.1", "v0.1.2", "v0.1.5-rc.1"),
            merge_commit_sha="deadbeef",
        )
        self.assertTrue(decision.should_release)
        self.assertEqual(decision.version, "0.1.3")
        self.assertEqual(decision.tag, "v0.1.3")
        self.assertFalse(decision.is_prerelease)
        self.assertTrue(_update_checker_is_newer(decision.tag, "0.1.2"))
        self.assertTrue(_update_checker_is_newer(decision.tag, "0.1.1"))

    def test_release_ec03_empty_keystore_fallback_contract(self) -> None:
        release_text = RELEASE_WORKFLOW_FILE.read_text(encoding="utf-8")
        gradle_text = APP_BUILD_GRADLE.read_text(encoding="utf-8")

        self.assertRegex(
            release_text,
            r'if\s+\[\s+-n\s+"\$FEURTUBE_KEYSTORE_BASE64"\s+\];\s+then[\s\S]*?base64\s+--decode\s+>\s+release\.keystore',
        )
        self.assertIn('signingConfigs.getByName("debug")', gradle_text)

    def test_release_ec04_workflow_dispatch_empty_valid_invalid_and_duplicate_version(self) -> None:
        mod = _load_python_script(RESOLVE_RELEASE_SCRIPT, "qa_resolve_release")

        auto_dec = mod.resolve_release(
            "workflow_dispatch",
            base_version="0.1.1",
            existing_tags=("v0.1.1",),
            input_version="",
            input_prerelease=False,
            github_sha="abc123",
        )
        self.assertTrue(auto_dec.should_release)
        self.assertEqual(auto_dec.tag, "v0.1.2")

        manual_dec = mod.resolve_release(
            "workflow_dispatch",
            base_version="0.1.1",
            existing_tags=("v0.1.1",),
            input_version="0.2.0",
            input_prerelease=False,
            github_sha="abc123",
        )
        self.assertTrue(manual_dec.should_release)
        self.assertEqual(manual_dec.tag, "v0.2.0")
        self.assertFalse(manual_dec.is_prerelease)

        pre_dec = mod.resolve_release(
            "workflow_dispatch",
            base_version="0.1.1",
            existing_tags=("v0.1.1",),
            input_version="v0.2.0-beta.1",
            input_prerelease=False,
            github_sha="abc123",
        )
        self.assertTrue(pre_dec.should_release)
        self.assertEqual(pre_dec.tag, "v0.2.0-beta.1")
        self.assertTrue(pre_dec.is_prerelease)

        for bad_ver in ("not-a-semver", "v1.2", "01.2.3", "1.2.3; echo pwned", "v1.2.3 "):
            with self.assertRaises(ValueError):
                mod.resolve_release(
                    "workflow_dispatch",
                    base_version="0.1.1",
                    existing_tags=(),
                    input_version=bad_ver,
                    github_sha="abc123",
                )

        with self.assertRaises(ValueError):
            mod.resolve_release(
                "workflow_dispatch",
                base_version="0.1.1",
                existing_tags=("v0.1.1",),
                input_version="v0.1.1",
                github_sha="abc123",
            )

    def test_release_ec05_changelog_special_chars_and_empty_commits(self) -> None:
        chg = _load_python_script(GENERATE_CHANGELOG_SCRIPT, "qa_generate_changelog")
        hostile_title = 'Fix `backtick` $(whoami) <script>"quote"</script>\nInjected line\r\n'
        notes = chg.build_changelog(
            tag="v0.1.4",
            pr_number="99",
            pr_title=hostile_title,
            pr_author="user`name",
            commits=[],
            apk_filename="FeurTube-v0.1.4.apk",
            sha256="b" * 64,
        )
        first_line = notes.splitlines()[0]
        self.assertIn("#99", first_line)
        self.assertNotIn("`", first_line)
        self.assertNotIn("<script>", first_line)
        self.assertIn("Maintenance release", notes)
        self.assertLessEqual(len(first_line), 400)

    def test_release_ec06_negative_dag_and_zero_duplicate_steps(self) -> None:
        cycle3 = {
            "prepare": {"needs": ["publish"], "raw_block": ""},
            "build": {"needs": ["prepare"], "raw_block": ""},
            "publish": {"needs": ["build"], "raw_block": ""},
        }
        self.assertTrue(any("Cycle detected" in e for e in validate_needs_dag(cycle3)))

        missing_ref = {
            "release": {"needs": [], "raw_block": "tag_name: ${{ needs.ghost.outputs.tag }}"},
        }
        self.assertTrue(any("Dangling expression reference" in e for e in validate_needs_dag(missing_ref)))

        for wf in sorted(WORKFLOWS_DIR.glob("*.yml")):
            jobs = parse_workflow_jobs(wf.read_text(encoding="utf-8"))
            self.assertEqual(validate_needs_dag(jobs), [], f"Invalid DAG in {wf.name}")
            for job_id, meta in jobs.items():
                names = list(meta.get("step_names", []))
                self.assertEqual(len(names), len(set(names)), f"Duplicate step names in {wf.name}:{job_id}")


if __name__ == "__main__":
    unittest.main()
