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

To satisfy least-privilege security and prevent concurrency collisions across **all** workflows in `.github/workflows/`:

| Workflow File | Trigger | `concurrency` Policy | Top-Level Permissions | Job | Job-Scoped Permissions | `needs` | Verification Gate Order |
|---|---|---|---|---|---|---|---|
| `.github/workflows/build.yml` | `push` (`main`, `master`), `pull_request` (`main`, `master`), `workflow_dispatch` | `group: build-${{ github.workflow }}-${{ github.ref }}`<br>`cancel-in-progress: true` | `contents: read` | `build` | *(inherits `contents: read`)* | — | 1. Python 3 Static Contract Tests (`python3 -m unittest discover -s tests -v`)<br>2. Gradle Unit Tests (`./gradlew testDebugUnitTest --stacktrace`)<br>3. Assemble Debug APK & Upload Artifact |
| `.github/workflows/release.yml` | `pull_request` (`types: [closed]`, `branches: [main, master]`), `push` (`tags: v*`), `workflow_dispatch` | `group: release-${{ github.workflow }}-${{ github.ref }}`<br>`cancel-in-progress: false` | `contents: read` | `prepare` | *(inherits `contents: read`)* | — | 1. Safe base/ref checkout (`fetch-depth: 0`)<br>2. Deterministic SemVer & eligibility resolution via `.github/scripts/resolve_release.py` |
| `.github/workflows/release.yml` | *(triggered via `needs: prepare` when `needs.prepare.outputs.should_release == 'true'`)* | *(workflow-scoped above)* | `contents: read` | `release` | `contents: write` *(required by `softprops/action-gh-release@v2`)* | `prepare` | 1. Checkout `needs.prepare.outputs.target_ref` (`fetch-depth: 0`)<br>2. Python 3 Static Contract Tests (`python3 -m unittest discover -s tests -v`)<br>3. JDK 21 & Gradle setup + Optional keystore decode<br>4. Gradle Unit Tests (`./gradlew testDebugUnitTest --stacktrace`)<br>5. Assemble Release APK (`./gradlew assembleRelease -Pfeurtube.repo=${{ github.repository }}`)<br>6. Prepare `FeurTube-<tag>.apk`, `.sha256`, & `release-notes.md` via `.github/scripts/generate_changelog.py`<br>7. Publish GitHub Release via `softprops/action-gh-release@v2` |

> **Note:** Python 3 static contract tests (`tests/test_qa_contracts.py` and `tests/test_devops_contracts.py`) and CI helper scripts (`.github/scripts/resolve_release.py` and `.github/scripts/generate_changelog.py`) use only Python 3 standard library with zero external `pip` dependencies, so they run natively on `ubuntu-latest` in `< 1s` before JDK/Gradle setup.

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


---

## 7. Automated Post-PR Build & Release APK Architecture (`proj-f55f268c`)

**Status:** Approved for Implementation (`T2`)  
**References:** [PRD.md](../PRD.md) (`AC-01`..`AC-06`, `EC-01`..`EC-06`), [UpdateChecker.kt](../app/src/main/java/com/feurtube/app/update/UpdateChecker.kt), [app/build.gradle.kts](../app/build.gradle.kts)

### 7.1 End-to-End 2-Job Release Pipeline

```text
Triggers:
  ├─ pull_request (types: [closed], branches: [main, master])
  ├─ push (tags: ['v*'])
  └─ workflow_dispatch (inputs: version?, prerelease?)
        │
        ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Job 1: prepare   [permissions: contents: read (inherited)]              │
│  1. Safe checkout (base.ref on pull_request; github.ref otherwise)      │
│     with fetch-depth: 0 (full tag history, never untrusted fork head)   │
│  2. python3 .github/scripts/resolve_release.py                          │
│     -> Outputs: should_release, version, tag, is_prerelease,            │
│                 target_ref, skip_reason                                 │
└─────────────────────────────────────────────────────────────────────────┘
        │  needs: prepare
        │  if: needs.prepare.outputs.should_release == 'true'
        ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Job 2: release   [permissions: contents: write (job-scoped only)]       │
│  1. Checkout target_ref (fetch-depth: 0)                                │
│  2. Gate #1: python3 -m unittest discover -s tests -v                   │
│  3. Set up JDK 21 (temurin) & Gradle (gradle/actions/setup-gradle@v4)   │
│  4. Decode release keystore (optional; no-op if secret empty, no echo)  │
│  5. Gate #2: ./gradlew testDebugUnitTest --stacktrace                   │
│  6. Build: ./gradlew assembleRelease -Pfeurtube.repo=${{ repository }}  │
│  7. Artifacts & Changelog:                                              │
│     - FeurTube-<tag>.apk + FeurTube-<tag>.apk.sha256                    │
│     - python3 .github/scripts/generate_changelog.py -> release-notes.md │
│       (PR metadata passed strictly via env:, never inline shell interp) │
│  8. Publish: softprops/action-gh-release@v2                             │
│     (tag_name, name, body_path, prerelease, target_commitish, files)    │
└─────────────────────────────────────────────────────────────────────────┘
```

### 7.2 Architecture Decision Records (ADR-004 .. ADR-007)

#### ADR-004: 2-Job `release.yml` Architecture (`prepare` -> `release`), Trigger Matrix & Least-Privilege Security
- **Context:** Automating Release APK publication immediately after a Pull Request is merged into `main`/`master` introduces two risks: (1) unmerged closed PRs (`merged == false`) or untrusted fork heads triggering release steps, and (2) over-privileged `contents: write` tokens during eligibility evaluation.
- **Decision:**
  1. **Trigger Matrix (`AC-01`):**
     - `pull_request`: `types: [closed]`, `branches: [main, master]`.
     - `push`: `tags: ['v*']` (manual/hotfix tag release preserved).
     - `workflow_dispatch`: optional inputs:
       - `version` (`type: string`, `required: false`, `default: ''`): explicit SemVer override (`vX.Y.Z` or `X.Y.Z`, optional `-prerelease`).
       - `prerelease` (`type: boolean`, `required: false`, `default: false`): marks the published GitHub Release as prerelease.
  2. **2-Job Separation & Least-Privilege (`AC-02`):**
     - Top-level `permissions: contents: read` on both `build.yml` and `release.yml`.
     - `prepare` inherits `contents: read` (never requests write) and computes all release metadata via `.github/scripts/resolve_release.py`.
     - `release` declares `needs: prepare`, `if: ${{ needs.prepare.outputs.should_release == 'true' }}`, and scopes `permissions: contents: write` **strictly** to the `release` job.
  3. **Trusted Checkout & Secret Hygiene (`AC-05`, `EC-01`, `EC-03`):**
     - On `pull_request` events, `prepare` checks out `github.event.pull_request.base.ref` (trusted base branch, never the PR head from a fork) with `fetch-depth: 0` so all existing tags and `app/build.gradle.kts` are readable safely.
     - `prepare` explicitly evaluates `github.event.pull_request.merged == true`; when `false` (`EC-01`), `should_release` is emitted as `false` and the `release` job is cleanly skipped with exit code 0.
     - When `merged == true`, `target_ref` resolves to `github.event.pull_request.merge_commit_sha` (fallback `github.event.pull_request.base.ref`), ensuring `release` builds strictly from the merged commit on the base repository.
     - Keystore decoding checks `[ -n "$FEURTUBE_KEYSTORE_BASE64" ]`; when empty (`EC-03`), no empty file is written and `app/build.gradle.kts` falls back to debug signing cleanly. No secret is ever printed to stdout/stderr.
     - Untrusted/user-controlled metadata (`github.event.pull_request.title`, `github.event.pull_request.user.login`, `github.event.inputs.version`) MUST be passed to Python scripts via `env:` blocks, NEVER interpolated directly inside `run:` shell commands (`EC-05`).
  4. **Anti-Loop & Concurrency (`AC-02`, PRD §6):**
     - `release.yml` uses `concurrency: group: release-${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: false` so an in-flight release publication is never cancelled mid-upload.
     - Creating the tag/release via `GITHUB_TOKEN` in `softprops/action-gh-release@v2` does not trigger a recursive `on: push` workflow run in GitHub Actions; `resolve_release.py` tag-collision handling provides additional idempotency.

#### ADR-005: Pure-Function Contract for `.github/scripts/resolve_release.py`
- **Context:** Sandbox environments lack live GitHub Actions runners and Gradle/Android SDKs. Encoding SemVer parsing, collision auto-bump, and trigger gating in inline bash makes edge cases (`EC-01`, `EC-02`, `EC-04`) fragile and untestable.
- **Decision:** Implement `.github/scripts/resolve_release.py` using **Python 3 standard library only** (zero external dependencies) with pure, directly importable functions and a thin CLI wrapper.
- **Pure-Function & Data Contract (`AC-03`, `EC-01`, `EC-02`, `EC-04`):**

```python
SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z.-]+))?$"
)

@dataclass(frozen=True)
class ReleaseDecision:
    should_release: bool
    version: str          # e.g. "0.1.2" (no leading 'v') or "" when skipped
    tag: str              # e.g. "v0.1.2" (leading 'v') or "" when skipped
    is_prerelease: bool
    target_ref: str       # merge_commit_sha / base.ref / github.sha
    skip_reason: str = ""

def parse_version_name(gradle_text: str) -> str: ...
def parse_semver(raw: str) -> tuple[int, int, int, str]: ...
def next_available_patch_tag(base_version: str, existing_tags: Iterable[str]) -> tuple[str, str]: ...
def resolve_release(
    event_name: str,
    *,
    pr_merged: bool = False,
    ref_name: str = "",
    base_version: str = "",
    existing_tags: Iterable[str] = (),
    input_version: str = "",
    input_prerelease: bool = False,
    merge_commit_sha: str = "",
    base_ref: str = "",
    github_sha: str = "",
) -> ReleaseDecision: ...
def write_github_outputs(decision: ReleaseDecision, output_path: pathlib.Path | None) -> str: ...
```

- **Resolution Decision Table:**

| `event_name` | Condition | `should_release` | `version` / `tag` | `is_prerelease` | `target_ref` | Edge Case |
|---|---|---|---|---|---|---|
| `pull_request` | `pr_merged == False` | `false` | `""` / `""` | `false` | `""` | `EC-01` (clean skip, exit 0) |
| `pull_request` | `pr_merged == True` | `true` | `next_available_patch_tag(base_version, existing_tags)` -> `vX.Y.Z` | `false` | `merge_commit_sha or base_ref or github_sha` | `EC-02` (auto-bump `Z+1` if `vX.Y.Z` exists) |
| `push` | `ref_name` matches `SEMVER_RE` | `true` | Normalized `X.Y.Z[-pre]` / `vX.Y.Z[-pre]` | `bool(pre)` | `github_sha` | Invalid tag fails fast (`ValueError`, exit != 0) |
| `workflow_dispatch` | `input_version` empty | `true` | `next_available_patch_tag(base_version, existing_tags)` | `bool(input_prerelease)` | `github_sha` | `EC-04` auto-resolution |
| `workflow_dispatch` | `input_version` valid & unused | `true` | Normalized `X.Y.Z[-pre]` / `vX.Y.Z[-pre]` | `bool(input_prerelease or pre)` | `github_sha` | `EC-04` manual override |
| `workflow_dispatch` | `input_version` invalid or tag already exists | *(fail-fast)* | Raises `ValueError` (exit non-zero) | — | — | `EC-04` fail-fast before Gradle build |
| Other | Any | `false` | `""` / `""` | `false` | `""` | Safe no-op (`skip_reason`) |

- **Collision Auto-Bump Rule (`EC-02`):** Given `base_version = (M, m, p)` and `existing_tags`:
  - If `v{M}.{m}.{p}` is not in `existing_tags`, return `("{M}.{m}.{p}", "v{M}.{m}.{p}")`.
  - Otherwise, compute `max_patch = max({p} | {tp for (tM, tm, tp, tpre) in parsed(existing_tags) if tM == M and tm == m and not tpre})`, then select `next_patch = max_patch + 1` (looping while `v{M}.{m}.{next_patch}` is present in `existing_tags`), returning `("{M}.{m}.{next_patch}", "v{M}.{m}.{next_patch}")`. This guarantees the new tag is strictly newer than all prior stable tags on the same `(major, minor)` line so `UpdateChecker.kt` always detects it.

#### ADR-006: Pure-Function Contract for `.github/scripts/generate_changelog.py`
- **Context:** Release notes are displayed both on GitHub Releases and inside the Android app via `UpdateChecker.showUpdateCard()`, which truncates the body to the first **400 characters** (`release.notes.trim().take(400)`). Additionally, PR titles may contain shell metacharacters (`` ` ``, `$()`, quotes, newlines).
- **Decision:** Implement `.github/scripts/generate_changelog.py` using **Python 3 standard library only** with pure functions:
  - `sanitize_inline(text: str) -> str`: removes ASCII control characters, collapses newlines/tabs to single spaces, strips leading/trailing whitespace, and escapes backticks/angle brackets safely so PR metadata never breaks Markdown or enables injection (`EC-05`).
  - `categorize_commits(commits: Iterable[str]) -> dict[str, list[str]]`: groups conventional-commit subjects into `Features` (`feat`), `Fixes` (`fix`), `CI & Maintenance` (`ci`, `build`, `chore`, `refactor`, `docs`, `test`, `perf`), and `Other`.
  - `build_changelog(*, tag: str, pr_number: str = "", pr_title: str = "", pr_author: str = "", commits: Iterable[str] = (), apk_filename: str = "", sha256: str = "", is_prerelease: bool = False) -> str`:
    1. **Top-of-file PR Highlight (Guaranteed within first 400 chars for `UpdateChecker.kt`):**
       When `pr_number` or `pr_title` is provided, line 1 renders:
       `**Merged PR #<num>:** <sanitized_title> (@<sanitized_author>)`
       (truncated gracefully if extraordinarily long so the full PR highlight + tag fits well within 400 characters).
    2. **Categorized Changes Section:** Lists deduplicated, sanitized commit subjects under category headings, or falls back cleanly to `- Maintenance release` when `commits` is empty (`EC-05`).
    3. **Verification Section:** Appends `### Checksum (SHA-256)` with `<sha256>  <apk_filename>` when provided.

#### ADR-007: Downstream Consumer Audit (`UpdateChecker.kt`) & `app/build.gradle.kts` Trade-Off
- **Audit of [UpdateChecker.kt](../app/src/main/java/com/feurtube/app/update/UpdateChecker.kt):**
  1. **Endpoint:** Calls `GET https://api.github.com/repos/$repo/releases/latest`. GitHub's `/releases/latest` endpoint automatically ignores `draft: true` and `prerelease: true` releases. Therefore, any tag containing a `-prerelease` suffix MUST set `is_prerelease=true` in `release.yml` so `UpdateChecker.kt` never offers a prerelease as stable.
  2. **SemVer Parser (`parseSemver`):**
     `raw.trim().removePrefix("v").removePrefix("V").substringBefore('-').split('.').map { it.toIntOrNull() ?: 0 }`.
     Strict `vX.Y.Z` tags produced by `resolve_release.py` parse deterministically into `[X, Y, Z]`, and auto-incremented patch numbers (`Z+1`) strictly satisfy `isNewerVersion(remoteTag, localVersion) == true`.
  3. **Preview Window (`showUpdateCard`):** `release.notes.trim().take(400)` shows only the first 400 characters. Placing the Merged PR highlight at line 1 of `release-notes.md` ensures meaningful context is visible without opening the browser.
- **Explicit Trade-Off on `app/build.gradle.kts` (PRD Non-Goal):**
  - `app/build.gradle.kts` currently defines static `versionName = "0.1.1"` and `versionCode = 2` and is out-of-scope for modification in this project.
  - Consequently, when a PR is merged without manually bumping `versionName` in `app/build.gradle.kts`, `resolve_release.py` auto-bumps the GitHub Release tag (e.g., `v0.1.2`, `v0.1.3`), while `BuildConfig.VERSION_NAME` compiled inside the APK remains `"0.1.1"`.
  - **Impact:** Users installing an auto-bumped APK whose internal `BuildConfig.VERSION_NAME` is still `0.1.1` will see `isNewerVersion("v0.1.2", "0.1.1") == true` until `versionName` is bumped in a PR.
  - **Future Recommendation:** In a subsequent iteration where `app/build.gradle.kts` is in-scope, support optional Gradle property overrides (`-Pfeurtube.versionName=<version>` and `-Pfeurtube.versionCode=<code >`) passed from `needs.prepare.outputs.version` so internal APK metadata stays 1:1 synchronized with the auto-bumped release tag without requiring CI auto-commits.

### 7.3 Parallel File Ownership Matrix (`proj-f55f268c`)

| Role | Owned / Modified Files | Boundaries |
|---|---|---|
| **Architect (`T1`, `T3`)** | `docs/ARCHITECTURE.md` | Specification, ADR-004..ADR-007, pure-function I/O contracts, and `code-review-checklist.md` review. No production scripts or workflow edits. |
| **DevOps (`T2`)** | `.github/scripts/resolve_release.py` (new)<br>`.github/scripts/generate_changelog.py` (new)<br>`.github/workflows/release.yml`<br>`tests/test_devops_contracts.py`<br>`docs/devops/DEPLOYMENT_LOG.md` | Must NOT modify `app/` Kotlin/Gradle/XML files or weaken existing `build.yml` / `test_qa_contracts.py` gates. |
| **QA-Tester (`T4`)** | `tests/test_qa_contracts.py` (extend with release workflow & pure-function tests)<br>`docs/qa/QA_REPORT_RELEASE_WORKFLOW.md` (new) | Independently validates `AC-01`..`AC-06` & `EC-01`..`EC-06`, negative DAG tests, 400-char preview window, and zero regression on all 23 existing tests. |

### 7.4 Code Review (`T3`) Verification Checklist
1. **Trigger & Merge Guard (`AC-01`, `EC-01`):** `pull_request: types: [closed]` on `[main, master]`, `push: tags: ['v*']`, `workflow_dispatch` present; unmerged PRs never run `release`.
2. **2-Job DAG & Permissions (`AC-02`, `EC-06`):** `prepare` -> `release` via `needs: prepare`; top-level `contents: read`; `contents: write` ONLY on `release`; zero duplicate step names; valid DAG.
3. **SemVer & `UpdateChecker.kt` Alignment (`AC-03`, `EC-02`, `EC-04`):** `resolve_release.py` is stdlib-only, enforces `vX.Y.Z`, auto-bumps patch on collision, fails fast on invalid `workflow_dispatch` input.
4. **Gate Order & Artifact Integrity (`AC-04`):** `unittest` -> `testDebugUnitTest` -> `assembleRelease` -> `FeurTube-<tag>.apk` + `.sha256` + `release-notes.md` (PR highlight within first 400 chars) -> `softprops/action-gh-release@v2`.
5. **Security & Secret Hygiene (`AC-05`, `EC-03`, `EC-05`):** Safe base/merge-commit checkout (never untrusted fork head), optional keystore decode with zero secret logging, all PR/input strings passed via `env:` (zero shell injection).

---

## 8. Background Playback & Keep-Screen-On Root-Cause Fix Architecture (`proj-7eb071e7`)

**Status:** Approved for Implementation (`T2`)  
**Supersedes / Extends:** Section 1–3 (`ADR-001`..`ADR-003`) for v0.1.3+  
**References:** [PRD.md](../PRD.md) (`AC-01`..`AC-07`, `EC-01`..`EC-07`), [MainActivity.kt](../app/src/main/java/com/feurtube/app/MainActivity.kt), [PlaybackWakeController.kt](../app/src/main/java/com/feurtube/app/core/PlaybackWakeController.kt), [YouTubeScriptBuilder.kt](../app/src/main/java/com/feurtube/app/core/YouTubeScriptBuilder.kt), [FeurWebView.kt](../app/src/main/java/com/feurtube/app/web/FeurWebView.kt)

### 8.1 End-to-End Runtime Pipeline (v0.1.3+)

```text
m.youtube.com HTML5 <video>
  │  (capture-phase media events incl. timeupdate + SPA hooks + MutationObserver
  │   + visibility/webkitvisibilitychange/pagehide/blur/freeze suppression
  │   + Screen-Off Auto-Resume Guard distinguishing system pause vs user pause)
  ▼
YouTubeScriptBuilder.kt (Idempotent observer + force-sync on re-inject/pageFinished/onResume)
  │  window.FeurTubeBridge.onPlaybackStateChanged(boolean)
  ▼
FeurTubeJsBridge (FeurWebView.kt, @JavascriptInterface -> Main Looper, R8 -keep hardened)
  │  onPlaybackStateChangedCallback(playing)
  ▼
PlaybackWakeController (Pure-Kotlin state machine in com.feurtube.app.core — ZERO android.* imports)
  ├──► onKeepScreenOnChanged(shouldKeepScreenOn)
  │      └─► MainActivity (UI Thread):
  │            window.addFlags/clearFlags(FLAG_KEEP_SCREEN_ON)
  │            + rootContainer.keepScreenOn
  │            + webView.keepScreenOn
  │            + fullscreenContainer.keepScreenOn
  │
  └──► onBackgroundServiceStateChanged(shouldRunBackgroundService)
         └─► BackgroundPlaybackService (foregroundServiceType="mediaPlayback")
               ├─► Notification Channel + MediaStyle Notification (API 26–35 graceful)
               ├─► android.media.session.MediaSession (Play/Pause -> JS user-pause flag)
               └─► PowerManager.PARTIAL_WAKE_LOCK (CPU-only, bounded timeout, isHeld guard)
```

### 8.2 Architecture Decision Records (ADR-008 .. ADR-012)

#### ADR-008: Dual-Layer Keep-Screen-On (`FLAG_KEEP_SCREEN_ON` + View-Level Sync) & JS–Native Desync Fix
- **Context:** On real Android devices running v0.1.2, two defects caused the screen to sleep during active video playback:
  1. `MainActivity.onPageStarted()` called `playbackWakeController.onPageNavigationStarted()` (resetting native `isVideoPlaying = false`), while JS retained `lastReportedPlaying = true` and `onPageFinished()` only called `syncPlaybackState(false)`. Consequently, JS never re-sent `onPlaybackStateChanged(true)` after SPA/redirect navigation.
  2. Relying solely on `window.addFlags(FLAG_KEEP_SCREEN_ON)` without synchronizing `View.keepScreenOn` on the active view hierarchy can be dropped by OEM ROMs when `WebView` switches hardware surfaces (inline <-> fullscreen).
- **Decision:**
  1. **Dual-Layer Keep-Screen-On (`MainActivity.applyKeepScreenOn`, `AC-01`, `AC-02`):**
     Synchronize `WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON` **and** `keepScreenOn` on `rootContainer`, `webView`, and `fullscreenContainer` on the UI thread:
     ```kotlin
     private fun applyKeepScreenOn(keepOn: Boolean) {
         if (keepOn) {
             window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
         } else {
             window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
         }
         rootContainer.keepScreenOn = keepOn
         webView.keepScreenOn = keepOn
         fullscreenContainer.keepScreenOn = keepOn
     }
     ```
     - **Strict Ban on Screen Wake Locks (`AC-03`, `EC-07`):** `SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, and `ACQUIRE_CAUSES_WAKEUP` remain **strictly forbidden** anywhere in production code so the physical Power button always turns off the screen immediately.
     - **Supersedes ADR-001 note on `webView.keepScreenOn`:** Previous ADR-001 avoided `webView.keepScreenOn` *alone* because fullscreen hid `webView`. Synchronizing `FLAG_KEEP_SCREEN_ON` alongside `rootContainer`, `webView`, and `fullscreenContainer` guarantees both inline and fullscreen surfaces stay awake and release atomically.
  2. **Deterministic JS–Native Force-Sync (`AC-01`, `EC-01`):**
     - `YouTubeScriptBuilder.kt`: When `window.__feurtubeInstalled` is already `true` (re-injection on `onPageFinished` or settings change), execute `window.__feurtubeSweep()` **and** `window.__feurtubeSyncPlayback(true)` (force-sync).
     - `YouTubeScriptBuilder.kt`: Include `'timeupdate'` in the capture-phase `<video>` event set (alongside `'play'`, `'playing'`, `'pause'`, `'ended'`, `'emptied'`, `'error'`, `'abort'`) so any `<video>` that began playing before listener attachment immediately reports `true`.
     - `MainActivity.onPageFinished()`: After `injectFeurTubeScript()`, invoke `webView.evaluateJavascript("if (window.__feurtubeSyncPlayback) window.__feurtubeSyncPlayback(true);", null)`.
     - `MainActivity.onResume()`: Continue invoking `window.__feurtubeSyncPlayback(true)` after `playbackWakeController.onActivityResumed()`.

#### ADR-009: `BackgroundPlaybackService` (`mediaPlayback` FGS + `MediaSession` + CPU-Only `PARTIAL_WAKE_LOCK`)
- **Context:** Without a `mediaPlayback` Foreground Service and CPU-only `PARTIAL_WAKE_LOCK`, Android 8–15 throttles WebView's renderer process and puts the CPU into deep-sleep shortly after `Activity.onStop()` when the user presses the Power button, killing background audio playback (`AC-03`).
- **Decision:** Introduce `app/src/main/java/com/feurtube/app/service/BackgroundPlaybackService.kt` using **Android Framework SDK classes only** (zero new Gradle dependencies):
  1. **Manifest Contract (`AC-05`, `app/src/main/AndroidManifest.xml`):**
     - Declare minimal required permissions:
       - `android.permission.FOREGROUND_SERVICE`
       - `android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK`
       - `android.permission.WAKE_LOCK` *(strictly for `PowerManager.PARTIAL_WAKE_LOCK` CPU-only)*
       - `android.permission.POST_NOTIFICATIONS` *(graceful on API 33–35; denial must not crash per `EC-06`)*
     - Register `<service android:name=".service.BackgroundPlaybackService" android:exported="false" android:foregroundServiceType="mediaPlayback" />`.
     - Preserve `android:usesCleartextTraffic="false"` and `android:allowBackup="false"`.
  2. **Proactive Foreground Start & Android 12–15 Safety (`AC-04`, `EC-06`):**
     - Start `BackgroundPlaybackService` proactively while `MainActivity` is in the foreground as soon as `shouldRunBackgroundService` transitions to `true` (`isVideoPlaying && isBackgroundPlaybackEnabled && !isBlockedOverlayVisible && !isDestroyed`). This prevents `ForegroundServiceStartNotAllowedException` on Android 12–15 when the user subsequently presses the Power button.
     - Wrap `ContextCompat.startForegroundService(...)` and `startForeground(...)` in defensive `try/catch` (`SecurityException`, `IllegalStateException`) so denied `POST_NOTIFICATIONS` (`EC-06`) or OEM background restrictions never crash the app.
     - On API 29+, promote with `ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK` (via `ServiceCompat.startForeground` or SDK-gated `startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)`).
  3. **Framework `MediaSession` & Notification Controls (`EC-02`):**
     - Host `android.media.session.MediaSession(this, "FeurTubePlayback")` with `PlaybackState` (`ACTION_PLAY`, `ACTION_PAUSE`, `ACTION_PLAY_PAUSE`, `ACTION_STOP`) and `Notification.MediaStyle().setMediaSession(mediaSession.sessionToken)`.
     - Notification channel `feurtube_media_playback` uses `NotificationManager.IMPORTANCE_LOW` (silent, non-intrusive).
     - Clicking Play/Pause in the notification/MediaSession dispatches to `MainActivity` via a registered callback (`BackgroundPlaybackService.onMediaAction`), invoking JS `window.__feurtubeMediaAction('play' | 'pause')` so a user-triggered Pause marks `userPaused = true` and is never overridden by the screen-off auto-resume guard (`EC-02`).
  4. **CPU-Only `PARTIAL_WAKE_LOCK` Hygiene (`AC-04`, `EC-07`):**
     - Acquire ONLY `PowerManager.PARTIAL_WAKE_LOCK` (`setReferenceCounted(false)`) with a bounded safety timeout (`WAKE_LOCK_TIMEOUT_MS = 4 * 60 * 60 * 1000L`, refreshed on start/update while playing — never unbounded `acquire()`).
     - Always guard release with `if (lock.isHeld) lock.release()` inside `releaseWakeLock()`.
     - Immediately release `PARTIAL_WAKE_LOCK`, deactivate/release `MediaSession`, call `stopForeground(STOP_FOREGROUND_REMOVE)`, and `stopSelf()` on `ACTION_STOP`, `onTaskRemoved()`, and `onDestroy()`.

#### ADR-010: Extended Pure-Kotlin `PlaybackWakeController` Contract (`AC-06`)
- **Context:** Both `FLAG_KEEP_SCREEN_ON` and `BackgroundPlaybackService` lifecycle decisions depend on the same playback, Activity lifecycle, overlay, preference, and destroy states. Keeping both decisions in one pure-Kotlin state machine guarantees zero drift and 100% JVM testability.
- **Decision:** Extend `PlaybackWakeState` and `PlaybackWakeController` in `app/src/main/java/com/feurtube/app/core/PlaybackWakeController.kt` with **zero `android.*` / `androidx.*` imports** and backward-compatible defaults:

```kotlin
data class PlaybackWakeState(
    val isVideoPlaying: Boolean = false,
    val isActivityResumed: Boolean = false,
    val isBlockedOverlayVisible: Boolean = false,
    val isFullscreen: Boolean = false,
    val isBackgroundPlaybackEnabled: Boolean = true,
    val isDestroyed: Boolean = false,
) {
    val shouldKeepScreenOn: Boolean
        get() = !isDestroyed && isActivityResumed && !isBlockedOverlayVisible && isVideoPlaying

    val shouldRunBackgroundService: Boolean
        get() = !isDestroyed && isBackgroundPlaybackEnabled && !isBlockedOverlayVisible && isVideoPlaying
}

class PlaybackWakeController(
    initialState: PlaybackWakeState = PlaybackWakeState(),
    private val onKeepScreenOnChanged: (Boolean) -> Unit = {},
    private val onBackgroundServiceStateChanged: (Boolean) -> Unit = {},
) {
    val shouldKeepScreenOn: Boolean
    val shouldRunBackgroundService: Boolean

    fun onPlaybackStateChanged(playing: Boolean): Boolean
    fun onActivityResumed(): Boolean
    fun onActivityPaused(backgroundPlayback: Boolean): Boolean
    fun onBackgroundPlaybackPreferenceChanged(enabled: Boolean): Boolean
    fun onBlockedOverlayVisibilityChanged(visible: Boolean): Boolean
    fun onFullscreenChanged(fullscreen: Boolean): Boolean
    fun onPageNavigationStarted(): Boolean
    fun onDestroy(): Boolean
}
```

- **State Transition Guarantees:**

| Event | `shouldKeepScreenOn` | `shouldRunBackgroundService` | Covered AC/EC |
|---|---|---|---|
| `onPlaybackStateChanged(true)` (resumed, `bg=true`) | `true` | `true` (proactive FGS start) | `AC-01`, `AC-03` |
| `onPlaybackStateChanged(false)` (pause/ended) | `false` | `false` (FGS stop + wake lock release) | `AC-02`, `AC-04`, `EC-05` |
| `onActivityPaused(backgroundPlayback = true)` | `false` (clears screen-on flag) | `true` (preserved while playing) | `AC-03`, `EC-02`, `EC-03` |
| `onActivityPaused(backgroundPlayback = false)` | `false` | `false` (`isVideoPlaying` reset to `false`) | `EC-04` |
| `onBackgroundPlaybackPreferenceChanged(false)` | Unchanged | `false` (immediate FGS stop) | `AC-04`, `EC-04` |
| `onBlockedOverlayVisibilityChanged(true)` | `false` | `false` (`isVideoPlaying = false`) | `AC-02`, `EC-07` |
| `onDestroy()` | `false` | `false` (all subsequent calls no-op) | `AC-04`, `EC-07` |

- Both `onKeepScreenOnChanged` and `onBackgroundServiceStateChanged` are independently deduplicated (`lastEmittedKeepScreenOn`, `lastEmittedBackgroundService`).

#### ADR-011: `FeurWebView` Visibility Protection, JS Screen-Off Auto-Resume Guard, Fullscreen Screen-Off & R8 ProGuard Hardening
- **Context:** Even with a `mediaPlayback` Foreground Service, Chromium WebView and `m.youtube.com` can pause `<video>` on screen-off due to window/view visibility transitions, `webkitvisibilitychange`/`pagehide`/`blur`/`freeze` events, or fullscreen `SurfaceView` detachment (`EC-02`, `EC-03`). Additionally, `app/proguard-rules.pro` needs explicit class-level retention for `FeurTubeJsBridge` under R8 minify (`AC-05`).
- **Decision:**
  1. **`FeurWebView` Triple-Callback Visibility Guard (`app/src/main/java/com/feurtube/app/web/FeurWebView.kt`, `AC-03`):**
     Override all three visibility hooks when `backgroundPlaybackEnabled == true`:
     - `onWindowVisibilityChanged(visibility: Int)` -> forward `View.VISIBLE` when `visibility != View.VISIBLE`
     - `dispatchWindowVisibilityChanged(visibility: Int)` -> forward `View.VISIBLE` when `visibility != View.VISIBLE`
     - `onVisibilityChanged(changedView: View, visibility: Int)` -> forward `View.VISIBLE` when `visibility != View.VISIBLE`
  2. **JS Visibility Suppression & Screen-Off Auto-Resume Guard (`YouTubeScriptBuilder.kt`, `AC-03`, `EC-02`, `EC-03`):**
     - Suppress `visibilitychange`, `webkitvisibilitychange`, `pagehide`, `blur`, and `freeze` in capture phase (`e.stopImmediatePropagation()`) when `window.__feurtubeCfg.backgroundPlayback === true`.
     - Track user interaction timestamp (`lastUserInteractionAt` on `pointerdown`, `touchstart`, `click`, `keydown`) and explicit MediaSession pause (`userPausedByMediaSession`).
     - Expose `window.__feurtubeNotifyBackgroundTransition = function(enteringBackground)` (called by `MainActivity.onPause` when `backgroundPlayback && isVideoPlaying`, and cleared on `MainActivity.onResume`) and `window.__feurtubeMediaAction = function(action)` (for MediaSession Play/Pause).
     - When a `<video>` `pause` event fires while `window.__feurtubeCfg.backgroundPlayback === true`:
       - If the pause was **user-initiated** (`userPausedByMediaSession` OR recent user interaction within `1200ms` while in foreground) OR `v.ended`, treat it as an intentional pause and sync `false` (do **not** auto-resume — satisfies `EC-02`).
       - Otherwise, if within the screen-off / background transition window (`inBackgroundTransition` or `Date.now() < backgroundTransitionUntil`, capped at max 3 retries per transition), schedule a short `setTimeout` (`150ms`) to invoke `v.play().catch(() => {})` so Chromium's synthetic surface-loss pause (including fullscreen screen-off per `EC-03`) recovers seamlessly.
  3. **Fullscreen Screen-Off Resilience (`MainActivity.kt`, `EC-03`):**
     - In `onShowCustomView`, use `chromeContainer.visibility = View.INVISIBLE` (instead of `View.GONE`) so WebView's layout/JS timers are not aggressively throttled while fullscreen is active, while `fullscreenContainer` covers the full screen cleanly.
     - In `onPause()`, when `backgroundPlayback == true` and `playbackWakeController.state.isVideoPlaying`, call `webView.evaluateJavascript("if (window.__feurtubeNotifyBackgroundTransition) window.__feurtubeNotifyBackgroundTransition(true);", null)` and do NOT call `webView.onPause()`.
     - In `onResume()`, call `webView.evaluateJavascript("if (window.__feurtubeNotifyBackgroundTransition) window.__feurtubeNotifyBackgroundTransition(false); if (window.__feurtubeSyncPlayback) window.__feurtubeSyncPlayback(true);", null)`.
  4. **ProGuard / R8 Hardening (`app/proguard-rules.pro`, `AC-05`):**
     Add `-keepattributes JavascriptInterface,AnnotationDefault` and `-keep class com.feurtube.app.web.FeurTubeJsBridge { @android.webkit.JavascriptInterface <methods>; }` alongside the existing `-keepclassmembers` rule so R8 never renames or strips `FeurTubeJsBridge` in Release builds.
  5. **WebView Browser Hygiene Preserved:**
     Zero changes to `User-Agent`, `CookieManager`, `RequestFilter` host allowlists/blocklists, or Google Sign-In/auth flows.

#### ADR-012: Shared Workflow YAML/DAG Helper (`tests/workflow_dag_utils.py`) & `build.gradle.kts` Follow-Up
- **Context:** Prior iterations duplicated GitHub Actions YAML/DAG parsing between `tests/test_qa_contracts.py` and `tests/test_devops_contracts.py`, risking test divergence.
- **Decision:**
  1. Extract a single shared Dual-Mode (PyYAML + Python 3 stdlib fallback) helper module `tests/workflow_dag_utils.py` exporting `parse_workflow_jobs(text)` and `validate_needs_dag(jobs)`.
  2. `qa-tester` (`T4`) creates `tests/workflow_dag_utils.py` and updates `tests/test_qa_contracts.py` to import from it; `devops` (`T5`) updates `tests/test_devops_contracts.py` to import from `tests/workflow_dag_utils.py`, eliminating parser duplication.
  3. **Follow-Up Note (`app/build.gradle.kts`):** `app/build.gradle.kts` remains out-of-scope in `proj-7eb071e7` (no new Gradle dependencies are added). When `app/build.gradle.kts` enters scope in a future iteration, add `-Pfeurtube.versionName` / `-Pfeurtube.versionCode` Gradle property overrides per ADR-007.

---

### 8.3 Updated Surface Compatibility Impact Matrix (`m.youtube.com` — v0.1.3+)

| Surface / Route | Keep-Screen-On (Foreground) | Power Button / Screen-Off (`bg=true`) | Power Button / Screen-Off (`bg=false`) | Regression Risk & Guardrail |
|---|---|---|---|---|
| **Watch (Inline)** (`/watch?v=...`) | `FLAG_KEEP_SCREEN_ON` + view `keepScreenOn` active while playing; force-sync on `onPageFinished`/`onResume` (`EC-01`) | Screen turns off immediately; `BackgroundPlaybackService` (`mediaPlayback` FGS + `MediaSession` + `PARTIAL_WAKE_LOCK`) + JS auto-resume guard keep audio playing (`AC-03`, `EC-02`) | FGS not running / stopped, `webView.onPause()`, audio stops (`EC-04`) | Zero screen wake locks; manual pause never overridden by auto-resume guard. |
| **Watch (Fullscreen)** (`onShowCustomView`) | `FLAG_KEEP_SCREEN_ON` + `fullscreenContainer.keepScreenOn` active; `chromeContainer = INVISIBLE` avoids timer throttling | Screen turns off immediately; `FeurWebView` triple visibility guard + FGS + JS auto-resume guard recover from fullscreen Surface loss (`EC-03`) | FGS stopped, `webView.onPause()`, audio stops (`EC-04`) | Re-syncs keep-screen-on immediately on `onResume()`. |
| **Subscriptions / Search / Library** | Cleared (`false`) | FGS stopped (`shouldRunBackgroundService == false`), `PARTIAL_WAKE_LOCK` released | FGS stopped, `PARTIAL_WAKE_LOCK` released | SPA hooks + `onPageNavigationStarted()` prevent stale playback flag. |
| **Home Feed / Blocked Surface** (`blockedOverlay`) | Cleared (`false`) immediately | FGS stopped & `PARTIAL_WAKE_LOCK` released immediately (`EC-07`) | FGS stopped | `onBlockedOverlayVisibilityChanged(true)` resets `isVideoPlaying = false`. |
| **Google Auth / Sign-In** (`accounts.google.com`, `consent.google.com`) | Cleared (`false`) | No impact on auth flow or cookies | No impact | Zero modifications to UA, cookies, `RequestFilter`, or auth DOM. |

---

### 8.4 Parallel File Ownership Matrix (`proj-7eb071e7`)

| Role | Owned / Modified Files | Boundaries |
|---|---|---|
| **Architect (`T1`, `T3`)** | `docs/ARCHITECTURE.md` | ADR-008..ADR-012, contracts, Surface Compatibility Impact Matrix, and `code-review-checklist.md` review. No production feature code. |
| **Mobile (`T2`)** | `app/src/main/java/com/feurtube/app/service/BackgroundPlaybackService.kt` (new)<br>`app/src/main/java/com/feurtube/app/core/PlaybackWakeController.kt`<br>`app/src/main/java/com/feurtube/app/core/YouTubeScriptBuilder.kt`<br>`app/src/main/java/com/feurtube/app/web/FeurWebView.kt`<br>`app/src/main/java/com/feurtube/app/MainActivity.kt`<br>`app/src/main/AndroidManifest.xml`<br>`app/proguard-rules.pro`<br>`app/src/test/java/com/feurtube/app/core/PlaybackWakeControllerTest.kt`<br>`app/src/test/java/com/feurtube/app/core/RequestFilterAndScriptTest.kt` | Must NOT modify `MonochromeTokens.kt`, `SettingsDialog.kt`, `RequestFilter.kt`, `app/build.gradle.kts`, or `.github/workflows/*`. Must NOT add any screen wake lock (`SCREEN_*_WAKE_LOCK`, `FULL_WAKE_LOCK`, `ACQUIRE_CAUSES_WAKEUP`). |
| **QA-Tester (`T4`)** | `tests/workflow_dag_utils.py` (new shared helper)<br>`tests/test_qa_contracts.py`<br>`docs/qa/QA_REPORT_KEEP_SCREEN_ON.md` | Updates static contract & behavioral suite for `AC-01`..`AC-07` & `EC-01`..`EC-07` (updating v0.1.1 assertions on `WAKE_LOCK` and `webView.keepScreenOn` to enforce CPU-only `PARTIAL_WAKE_LOCK` + dual-layer sync), and updates Live-Staging Smoke Matrix Gate #2. |
| **DevOps (`T5`)** | `tests/test_devops_contracts.py`<br>`docs/devops/DEPLOYMENT_LOG.md` | Imports `tests/workflow_dag_utils.py`, aligns Manifest/ProGuard release checks with `FOREGROUND_SERVICE_MEDIA_PLAYBACK` + `PARTIAL_WAKE_LOCK`-only rule, verifies full `python3 -m unittest discover -s tests -v` exit `0`, and updates Gate #2 handoff & rollback log. |

---

### 8.5 Code Review (`T3`) Verification Checklist
1. **Zero Screen Wake Locks (`AC-03`, `EC-07`):** Confirm zero occurrences of `SCREEN_BRIGHT_WAKE_LOCK`, `SCREEN_DIM_WAKE_LOCK`, `FULL_WAKE_LOCK`, or `ACQUIRE_CAUSES_WAKEUP` across all production `.kt` files.
2. **Dual-Layer Keep-Screen-On & Force-Sync (`AC-01`, `EC-01`):** `applyKeepScreenOn` updates `FLAG_KEEP_SCREEN_ON` + `rootContainer`/`webView`/`fullscreenContainer`; `onPageFinished`, `onResume`, and script re-injection trigger `__feurtubeSyncPlayback(true)`; `'timeupdate'` listener present.
3. **`BackgroundPlaybackService` Lifecycle & Leak Hygiene (`AC-04`, `EC-06`):** `foregroundServiceType="mediaPlayback"`, `android:exported="false"`, `MediaSession` integrated, `PARTIAL_WAKE_LOCK` uses bounded timeout + `isHeld` release guard, defensive `try/catch` around `startForegroundService`/`startForeground` for API 31–35 & denied `POST_NOTIFICATIONS`, clean teardown on `ACTION_STOP`/`onTaskRemoved`/`onDestroy`.
4. **Screen-Off Auto-Resume Guard & Fullscreen Safety (`EC-02`, `EC-03`):** `FeurWebView` overrides `onWindowVisibilityChanged`, `dispatchWindowVisibilityChanged`, and `onVisibilityChanged`; JS suppresses `visibilitychange`, `webkitvisibilitychange`, `pagehide`, `blur`, `freeze`; auto-resume distinguishes manual user pause from system screen-off pause and bounds retries.
5. **Pure-Kotlin Controller & JVM Unit Tests (`AC-06`):** `PlaybackWakeController.kt` has zero `android.*`/`androidx.*` imports; `PlaybackWakeControllerTest.kt` and `RequestFilterAndScriptTest.kt` cover `AC-01`..`AC-06` and `EC-01`..`EC-07`.
6. **ProGuard & Security Hardening (`AC-05`):** `app/proguard-rules.pro` keeps `FeurTubeJsBridge` class + `@JavascriptInterface` methods; `AndroidManifest.xml` preserves `usesCleartextTraffic="false"` and `allowBackup="false"`.
