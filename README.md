# FeurTube

**Distraction-free YouTube for Android — without Home feed, Shorts, recommendations, or ads.**

FeurTube is an open-source standalone Android client inspired by the minimalist, monochrome, distraction-free philosophy of FeurStagram, built specifically for YouTube. It requires no root, no MicroG/GmsCore, and no binary APK patching.

## What It Keeps vs. What It Blocks

| Keep intentional YouTube | Block distracting surfaces |
|---|---|
| Subscriptions feed | Algorithmic Home feed |
| Direct Search | Shorts shelves, tabs, and swipe feeds |
| Library, Playlists & Watch Later | Related videos / Up Next below the player |
| Channel pages & direct video links | Explore, Trending, Gaming & Playables |
| Background audio playback | Ads, promoted cards & autoplay end screens |
| Standard Google sign-in | Comments & live chat (optional toggle) |

## Key Features

- **Individual Runtime Toggles**: Toggle Home feed, Shorts, Related videos, Explore/Trending, Ads, Autoplay/End screens, and Comments from the monochrome Settings screen.
- **Shared Shorts Handling**: Choose between blocking `/shorts/` links completely or opening them inside the standard horizontal video player (without vertical swipe feeds).
- **Permanent Lock**: Freeze your currently blocked surfaces per settings session. You can still make restrictions stricter later, but frozen blocks cannot be turned back off without reinstalling.
- **Unlock Timer**: Set a daily (midnight refill) or weekly (Monday refill) time allowance for chosen blocked surfaces. While active, a draggable monochrome pill shows remaining time with **Pause** and **Skip** controls. Under Permanent Lock, the allowance can only be narrowed.
- **Custom Navigation Bar & Landing Page**: Choose which bottom tabs (`Home`, `Subscriptions`, `Search`, `Library`) are visible and pick where FeurTube opens on cold start (defaults to `Subscriptions`). Long-press the first visible tab or tap `Settings` in the top bar to open settings.
- **Display & Playback Controls**:
  - **Grayscale mode**: Zero-saturation hardware color filter across thumbnails, videos, and UI.
  - **Force pure dark**: AMOLED `#0E0E0E` background override.
  - **Background playback**: Keep audio playing when switching apps or locking the screen.
- **Privacy & Updates**: Blocks YouTube analytics/QoE telemetry by default (stays reversible under Permanent Lock) and supports automatic GitHub Releases update checks.

## Project Structure

```text
FeurTube/
├── .github/workflows/
│   ├── build.yml                       # Runs unit tests & builds debug APK artifact
│   └── release.yml                     # Builds release APK + SHA-256 on v* tags
├── app/
│   ├── build.gradle.kts
│   └── src/
│       ├── main/java/com/feurtube/app/
│       │   ├── MainActivity.kt         # Monochrome shell, WebView host, fullscreen player
│       │   ├── core/
│       │   │   ├── FeurConfig.kt       # Preferences, navigation config & Permanent Lock
│       │   │   ├── UnlockTimerManager.kt # Daily/weekly allowance & countdown logic
│       │   │   ├── RequestFilter.kt    # Network ad/telemetry blocker & URL router
│       │   │   └── YouTubeScriptBuilder.kt # Runtime CSS/JS surface filter & background audio
│       │   ├── ui/
│       │   │   ├── MonochromeTokens.kt # Material 3 Expressive monochrome design tokens
│       │   │   ├── ExpressiveSwitch.kt # Custom canvas-drawn monochrome switch
│       │   │   ├── SettingsDialog.kt   # Full-screen overview + subpage settings UI
│       │   │   └── FloatingTimerPill.kt # Draggable session countdown pill
│       │   ├── update/
│       │   │   └── UpdateChecker.kt    # GitHub Releases version check
│       │   └── web/
│       │       └── FeurWebView.kt      # Background-capable WebView & JS bridge
│       └── test/java/com/feurtube/app/core/
│           ├── FeurConfigTest.kt
│           ├── UnlockTimerManagerTest.kt
│           └── RequestFilterAndScriptTest.kt
└── docs/
    ├── DESIGN.md
    └── PRIVACY.md
```

## Building the APK

### Option 1: Automatic Build on GitHub Actions (Recommended from a phone)
1. Push this repository to GitHub.
2. Open the **Actions** tab -> **Build & Test FeurTube**.
3. Download the compiled `FeurTube-debug-apk` artifact directly to your phone and install it.
4. To publish a signed release APK, push a version tag such as `v0.1.0` (optionally configuring `FEURTUBE_KEYSTORE_BASE64`, `FEURTUBE_KEYSTORE_PASS`, `FEURTUBE_KEY_ALIAS`, and `FEURTUBE_KEY_PASS` in GitHub Repository Secrets).

### Option 2: Local Build (JDK 17/21 + Android SDK)
```bash
./gradlew testDebugUnitTest
./gradlew assembleDebug -Pfeurtube.repo=<your-username>/FeurTube
```

## Disclaimer

FeurTube is an independent, unofficial open-source project and is not affiliated with YouTube or Google.
