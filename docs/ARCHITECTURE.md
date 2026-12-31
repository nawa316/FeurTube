# FeurTube Architecture Specification: Dynamic Keep-Screen-On During Active Video Playback

**Project:** FeurTube (`com.feurtube.app`)  
**Status:** Approved for Implementation (`T2`)  
**Author:** System Architect / Tech Lead  
**References:** [PRD.md](../PRD.md) (`AC-01`..`AC-06`, `EC-01`..`EC-06`)

---

## 1. Architectural Overview

FeurTube wraps `m.youtube.com` inside a custom `WebView` (`FeurWebView`) hosted by `MainActivity`. To prevent idle screen timeout during active video playback **without** blocking the hardware Power button and **without** disrupting background audio/video playback, this architecture introduces a unidirectional, event-driven pipeline:

```text
m.youtube.com HTML5 <video>
  │  (capture-phase media events + SPA hooks + MutationObserver + 800ms safety sweep)
  ▼
YouTubeScriptBuilder.kt (Idempotent, deduplicated JS observer)
  │  window.FeurTubeBridge.onPlaybackStateChanged(boolean)
  ▼
FeurTubeJsBridge (FeurWebView.kt, @JavascriptInterface → Main Looper)
  │  onPlaybackStateChangedCallback(playing)
  ▼
PlaybackWakeController (Pure-Kotlin state machine in com.feurtube.app.core)
  │  onKeepScreenOnChanged(shouldKeepScreenOn)
  ▼
MainActivity.kt (UI Thread: window.addFlags / window.clearFlags FLAG_KEEP_SCREEN_ON)
```

---

## 2. Architecture Decision Records (ADRs)

### ADR-001: Window `FLAG_KEEP_SCREEN_ON` over `PowerManager.WakeLock` or `View.keepScreenOn`
- **Context:** The screen must stay awake during active video playback (both inline and fullscreen), must turn off immediately when the user presses the physical Power button, and must allow background playback to continue when `backgroundPlayback == true`.
- **Decision:** Manage `WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON` dynamically on `MainActivity.window` (`window.addFlags` / `window.clearFlags`) exclusively on the UI thread, governed by `PlaybackWakeController`.
- **Trade-offs & Rationale:**
  - **vs. `PowerManager.WakeLock`:** `WakeLock` requires `android.permission.WAKE_LOCK` (violates PRD Non-Goals), risks permanent battery drain if leaked, and does not align with window visibility lifecycle. `FLAG_KEEP_SCREEN_ON` requires **zero manifest permissions** and is automatically bounded to the foreground window by Android's `WindowManagerService`.
  - **vs. `webView.keepScreenOn`:** When entering fullscreen video (`WebChromeClient.onShowCustomView`), `MainActivity` sets `chromeContainer.visibility = View.GONE` (which hides `webView`) and displays `fullscreenContainer`. Setting `keepScreenOn` solely on `webView` would drop keep-screen-on in fullscreen mode (violating `AC-01` and `EC-05`). Applying `FLAG_KEEP_SCREEN_ON` on `MainActivity.window` covers **both inline and fullscreen** playback uniformly.
  - **Hardware Power Button Compatibility (`AC-03`):** `FLAG_KEEP_SCREEN_ON` only suppresses idle screen-off timeout; Android always honors physical Power button presses to turn off the display immediately.
  - **Background Playback Compatibility (`AC-03`, `EC-03`, `EC-04`):** Existing contracts in `MainActivity.onPause()`, `FeurWebView.onWindowVisibilityChanged()`, and JS `document.hidden`/`visibilityState`/`visibilitychange` overrides remain completely intact so playback continues uninterrupted when `backgroundPlayback == true`.

### ADR-002: Pure-Kotlin State Controller (`PlaybackWakeController`)
- **Context:** Lifecycle transitions (`onResume`, `onPause`, `onDestroy`), fullscreen transitions (`onShowCustomView`, `exitFullscreenVideo`), blocked surface overlays (`showBlockedOverlay`), hard page navigations (`onPageStarted`), and JS playback events interact concurrently. Testing this logic directly inside `MainActivity` requires Android instrumentation mocks.
- **Decision:** Extract all keep-screen-on decision logic into a pure-Kotlin class `PlaybackWakeController` + immutable `PlaybackWakeState` data class in `app/src/main/java/com/feurtube/app/core/PlaybackWakeController.kt` with **zero Android framework imports**.
- **Contract Specification:**

```kotlin
package com.feurtube.app.core

data class PlaybackWakeState(
    val isVideoPlaying: Boolean = false,
    val isActivityResumed: Boolean = false,
    val isBlockedOverlayVisible: Boolean = false,
    val isFullscreen: Boolean = false,
    val isDestroyed: Boolean = false,
) {
    val shouldKeepScreenOn: Boolean
        get() = !isDestroyed && isActivityResumed && !isBlockedOverlayVisible && isVideoPlaying
}

class PlaybackWakeController(
    initialState: PlaybackWakeState = PlaybackWakeState(),
    private val onKeepScreenOnChanged: (Boolean) -> Unit = {},
) {
    var state: PlaybackWakeState = initialState
        private set

    val shouldKeepScreenOn: Boolean
        get() = state.shouldKeepScreenOn

    private var lastEmittedKeepScreenOn: Boolean = initialState.shouldKeepScreenOn

    fun onPlaybackStateChanged(playing: Boolean): Boolean
    fun onActivityResumed(): Boolean
    fun onActivityPaused(backgroundPlayback: Boolean): Boolean
    fun onBlockedOverlayVisibilityChanged(visible: Boolean): Boolean
    fun onFullscreenChanged(fullscreen: Boolean): Boolean
    fun onPageNavigationStarted(): Boolean
    fun onDestroy(): Boolean
}
```

- **State Transition Rules (Verified Against `AC-01`..`AC-05`, `EC-01`..`EC-06`):**

| Event / Method | State Mutation | Resulting `shouldKeepScreenOn` | Covered AC/EC |
|---|---|---|---|
| `onPlaybackStateChanged(true)` | `isVideoPlaying = true` (no-op if `isDestroyed`) | `true` iff `isActivityResumed && !isBlockedOverlayVisible` | `AC-01`, `EC-01` |
| `onPlaybackStateChanged(false)` | `isVideoPlaying = false` | `false` | `AC-02`, `EC-02` |
| `onActivityPaused(backgroundPlayback = true)` | `isActivityResumed = false` (preserves `isVideoPlaying`) | `false` (clears flag cleanly while paused; audio/video continues) | `AC-03`, `EC-03` |
| `onActivityPaused(backgroundPlayback = false)` | `isActivityResumed = false`, `isVideoPlaying = false` | `false` (clears flag; `webView.onPause()` pauses playback) | `EC-04` |
| `onActivityResumed()` | `isActivityResumed = true` | Restores `true` immediately if `isVideoPlaying && !isBlockedOverlayVisible`; followed by JS ground-truth force-sync | `EC-03` |
| `onFullscreenChanged(fullscreen)` | `isFullscreen = fullscreen` (preserves `isVideoPlaying`) | Unchanged (`true` if playing, `false` if paused/ended) | `AC-01`, `EC-05` |
| `onBlockedOverlayVisibilityChanged(true)` | `isBlockedOverlayVisible = true`, `isVideoPlaying = false` | `false` | `EC-06` |
| `onBlockedOverlayVisibilityChanged(false)` | `isBlockedOverlayVisible = false` | `false` until new playback starts | `EC-06` |
| `onPageNavigationStarted()` | `isVideoPlaying = false` | `false` (prevents stale playback flag across hard loads) | `AC-02`, `EC-01` |
| `onDestroy()` | `isDestroyed = true`, `isActivityResumed = false`, `isVideoPlaying = false`, `isFullscreen = false`, `isBlockedOverlayVisible = false` | `false` (all subsequent events become no-ops) | `EC-06` |

- **Deduplication Guarantee:** `PlaybackWakeController` tracks `lastEmittedKeepScreenOn` and only invokes `onKeepScreenOnChanged(next)` when `next != lastEmittedKeepScreenOn`.

### ADR-003: Idempotent, Capture-Phase JS Playback Observer & `FeurTubeJsBridge` Contract
- **Context:** `m.youtube.com` is an SPA that dynamically creates, recycles, and replaces `<video>` elements during video switches, ad skips, and route transitions. Additionally, `injectFeurTubeScript()` is called on both `onPageStarted` and `onPageFinished` as well as on settings changes.
- **Decision:**
  1. **Bridge Contract (`FeurWebView.kt`):**
     - Extend `FeurTubeJsBridge` constructor with `private val onPlaybackStateChangedCallback: (Boolean) -> Unit = {}` (default lambda preserves backward compatibility).
     - Add `@JavascriptInterface fun onPlaybackStateChanged(playing: Boolean)` which posts `onPlaybackStateChangedCallback(playing)` to `mainHandler` (`Looper.getMainLooper()`).
     - Existing `app/proguard-rules.pro` (`-keepclassmembers class com.feurtube.app.web.FeurTubeJsBridge { @android.webkit.JavascriptInterface <methods>; }`) automatically retains the new method in release builds.
     - In `MainActivity.onDestroy()`, call `playbackWakeController.onDestroy()`, `webView.removeJavascriptInterface("FeurTubeBridge")`, and `webView.destroy()` so late callbacks cannot touch a destroyed `Window`.
  2. **JS Playback Observer (`YouTubeScriptBuilder.kt`):**
     - **Active Playback Predicate:**
       ```javascript
       function isAnyVideoPlaying() {
         const videos = document.querySelectorAll('video');
         for (const v of videos) {
           if (!v.paused && !v.ended && !v.error && v.readyState > 0) {
             return true;
           }
         }
         return false;
       }
       ```
       Using `!v.paused && !v.ended && !v.error && v.readyState > 0` guarantees uninitialized/emptied/errored `<video>` elements report `false` (`EC-02`) while active playback and brief mid-stream buffering report `true`.
     - **Deduplicated Bridge Dispatcher:**
       Expose `window.__feurtubeSyncPlayback = function(force) { ... }` wrapped in `try/catch`, comparing `playing !== lastReportedPlaying` unless `force === true`.
     - **Zero-Leak Event Capture (`EC-01`, `EC-02`):**
       HTML5 media events (`play`, `playing`, `pause`, `ended`, `emptied`, `error`, `abort`) do not bubble, **but they do fire during the capture phase on `document`**. Installing a single capture-phase listener set on `document` (guarded by `window.__feurtubeInstalled`) catches every dynamically created/replaced `<video>` element with zero per-element listener leaks.
     - **Defense-in-Depth Triggers:** Call `syncPlaybackState(false)` from:
       - Capture-phase media event listeners (`play`, `playing`, `pause`, `ended`, `emptied`, `error`, `abort`),
       - `window.__feurtubeSweep()` (invoked on `pushState`, `replaceState`, `popstate`, `yt-navigate-finish`, and script re-injection),
       - Existing `MutationObserver` callback (detects `<video>` removal from DOM),
       - Existing `800ms` interval sweep (safety net against battery-draining stale flags).
     - **Screen-On Ground-Truth Re-Sync (`EC-03`):**
       In `MainActivity.onResume()`, after `playbackWakeController.onActivityResumed()` and `webView.onResume()`, execute:
       ```kotlin
       webView.evaluateJavascript("if (window.__feurtubeSyncPlayback) window.__feurtubeSyncPlayback(true);", null)
       ```
       If a video ended or paused while the screen was off during background playback, this immediately reconciles native state and releases `FLAG_KEEP_SCREEN_ON`.
  3. **WebView Browser Hygiene Compliance:**
     - Zero modifications to `User-Agent`, `CookieManager`, `RequestFilter` host allowlists/blocklists, or Google Sign-In/auth flows.
     - The JS playback observer is strictly read-only on `<video>` properties and never injects or mutates CSS/DOM on auth or verification modals.

---

## 3. Surface Compatibility Impact Matrix (`m.youtube.com`)

| Surface / Route | `<video>` Presence | Expected Playback Observer Behavior | `FLAG_KEEP_SCREEN_ON` State | Regression Risk & Guardrail |
|---|---|---|---|---|
| **Watch (Inline)** (`/watch?v=...`) | Active `<video>` inside `.html5-video-player` | `play`/`playing` → `true`; `pause`/`ended`/`error`/`emptied` → `false` | Active while playing; cleared immediately on pause/end | Zero DOM mutation; capture-phase listener handles ad-to-video `<video>` swaps (`EC-01`). |
| **Watch (Fullscreen)** (`onShowCustomView`) | Same `<video>` promoted to `fullscreenContainer` | Continuous event stream; `MainActivity` calls `onFullscreenChanged(true/false)` without resetting `isVideoPlaying` | Active while playing; cleared on pause/end inside fullscreen | Flag lives on `MainActivity.window`, not `webView` (`chromeContainer` is `GONE` in fullscreen) (`EC-05`). |
| **Subscriptions** (`/feed/subscriptions`) | No active `<video>` (or muted preview) | SPA nav triggers `__feurtubeSweep()` → `isAnyVideoPlaying()` returns `false` | Cleared (`false`) | `pushState`/`yt-navigate-finish` + `800ms` sweep prevents stale flag from prior watch page (`AC-02`). |
| **Search** (`/results?search_query=...`) | No active `<video>` | SPA nav → `false` | Cleared (`false`) | Read-only observer does not interfere with search input or results rendering. |
| **Library** (`/feed/library`) | No active `<video>` | SPA nav → `false` | Cleared (`false`) | No impact on history/playlists UI. |
| **Home Feed / Blocked Surface** (`showBlockedOverlay`) | Hidden behind native `blockedOverlay` | `showBlockedOverlay()` invokes `onBlockedOverlayVisibilityChanged(true)` | Cleared (`false`) immediately | Explicitly resets `isVideoPlaying = false` in `PlaybackWakeController` (`EC-06`). |
| **Shorts** (`/shorts/...`) | Redirected to `/watch?v=...` or blocked | If redirected to watch: behaves as Watch; if blocked: `blockedOverlay` clears flag | Active only if opened as normal video & playing | Preserves `ShortsBehavior.BLOCK` and `ShortsBehavior.OPEN_AS_VIDEO` unchanged. |
| **Google Auth / Sign-In** (`accounts.google.com`, `consent.google.com`) | No `<video>` | Script not injected or no `<video>` found → `false` | Cleared (`false`) | Zero impact on cookies, UA, or auth modal DOM. |

---

## 4. CI/CD Concurrency & Per-Job Permissions Matrix

To satisfy `AC-06` and maintain least-privilege security across **all** workflows in `.github/workflows/`:

| Workflow File | Trigger | `concurrency` Policy | Job | Permissions (Least-Privilege) | Verification Gate Order |
|---|---|---|---|---|---|
| `.github/workflows/build.yml` | `push` (`main`, `master`), `pull_request` (`main`, `master`), `workflow_dispatch` | `group: build-${{ github.ref }}`<br>`cancel-in-progress: true` | `build` | `contents: read` | 1. Python 3 Static Contract Tests (`python3 -m unittest discover -s tests -v`)<br>2. Gradle Unit Tests (`./gradlew testDebugUnitTest --stacktrace`)<br>3. Assemble Debug APK & Upload Artifact |
| `.github/workflows/release.yml` | `push` (`tags: v*`), `workflow_dispatch` | `group: release-${{ github.ref }}`<br>`cancel-in-progress: false` | `release` | `contents: write` (required by `softprops/action-gh-release@v2`) | 1. Python 3 Static Contract Tests (`python3 -m unittest discover -s tests -v`)<br>2. Gradle Unit Tests (`./gradlew testDebugUnitTest --stacktrace`)<br>3. Assemble Release APK, SHA256, & Publish GitHub Release |

> **Note:** Python 3 static contract tests (`tests/test_qa_contracts.py` and `tests/test_devops_contracts.py`) use only Python 3 standard library (`unittest`, `pathlib`, `re`) with zero external `pip` dependencies, so they run natively on `ubuntu-latest` in `< 1s` before JDK/Gradle setup.

---

## 5. Parallel File Ownership Matrix

| Role | Owned / Modified Files | Boundaries |
|---|---|---|
| **Architect (`T1`, `T3`)** | `docs/ARCHITECTURE.md` | Specification, contracts, and `code-review-checklist.md` review. No production feature code. |
| **Mobile (`T2`)** | `app/src/main/java/com/feurtube/app/core/PlaybackWakeController.kt` (new)<br>`app/src/main/java/com/feurtube/app/core/YouTubeScriptBuilder.kt`<br>`app/src/main/java/com/feurtube/app/web/FeurWebView.kt`<br>`app/src/main/java/com/feurtube/app/MainActivity.kt`<br>`app/src/test/java/com/feurtube/app/core/PlaybackWakeControllerTest.kt` (new)<br>`app/src/test/java/com/feurtube/app/core/RequestFilterAndScriptTest.kt` | Must NOT modify `AndroidManifest.xml`, `SettingsDialog.kt`, `MonochromeTokens.kt`, `RequestFilter.kt`, or `.github/workflows/*`. |
| **QA-Tester (`T4`)** | `tests/test_qa_contracts.py` (new)<br>`docs/qa/QA_REPORT_KEEP_SCREEN_ON.md` (new) | Validates `AC-01`..`AC-06` and `EC-01`..`EC-06` via Python 3 stdlib `unittest` + documents physical Live-Staging Smoke Matrix. |
| **DevOps (`T5`)** | `.github/workflows/build.yml`<br>`.github/workflows/release.yml`<br>`tests/test_devops_contracts.py` (new)<br>`docs/devops/DEPLOYMENT_LOG.md` (new) | Integrates Python static contract suite into CI/CD, enforces `concurrency` & `permissions` matrix, validates workflow YAML & DAG. |

---

## 6. Verification Checklist for Mobile (`T2`) & Code Review (`T3`)

1. **Zero Manifest Permissions Added:** `AndroidManifest.xml` remains untouched (no `WAKE_LOCK`).
2. **Main Thread Safety:** `MainActivity.applyKeepScreenOn(keepOn: Boolean)` runs on the UI thread (`FeurTubeJsBridge` dispatches via `mainHandler.post` and `MainActivity` lifecycle methods run on main thread).
3. **ProGuard Coverage:** `FeurTubeJsBridge.onPlaybackStateChanged(Boolean)` is annotated with `@JavascriptInterface` so existing `app/proguard-rules.pro` keeps it intact.
4. **No Memory / Handler Leaks:** `MainActivity.onDestroy()` calls `playbackWakeController.onDestroy()`, `webView.removeJavascriptInterface("FeurTubeBridge")`, and `webView.destroy()`.
5. **JVM Unit Tests:** `PlaybackWakeControllerTest.kt` covers all happy paths (`AC-01`, `AC-02`, `AC-03`, `AC-05`) and all edge cases (`EC-01`..`EC-06`), including deduplication of `onKeepScreenOnChanged` emissions; `RequestFilterAndScriptTest.kt` asserts presence of `onPlaybackStateChanged`, `__feurtubeSyncPlayback`, and capture-phase media events in the generated JS payload.
