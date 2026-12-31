package com.feurtube.app.core

/**
 * Immutable snapshot of playback and Activity lifecycle conditions that determine
 * whether the window should hold [android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON]
 * and whether the background playback foreground service should be running.
 */
data class PlaybackWakeState(
    val isVideoPlaying: Boolean = false,
    val isActivityResumed: Boolean = false,
    val isBlockedOverlayVisible: Boolean = false,
    val isFullscreen: Boolean = false,
    val isDestroyed: Boolean = false,
    val isBackgroundPlaybackEnabled: Boolean = false,
) {
    val shouldKeepScreenOn: Boolean
        get() = !isDestroyed && isActivityResumed && !isBlockedOverlayVisible && isVideoPlaying

    val shouldRunBackgroundService: Boolean
        get() = !isDestroyed && isBackgroundPlaybackEnabled && !isBlockedOverlayVisible && isVideoPlaying
}

/**
 * Pure-Kotlin state machine governing dynamic keep-screen-on behavior during active video playback
 * and the lifecycle of the background playback foreground service.
 *
 * Designed with zero Android framework dependencies so every lifecycle, fullscreen, overlay,
 * background-playback, service-run, and deduplication transition can be unit-tested cleanly on the JVM.
 */
class PlaybackWakeController(
    initialState: PlaybackWakeState = PlaybackWakeState(),
    private val onKeepScreenOnChanged: (Boolean) -> Unit = {},
    private val onBackgroundServiceChanged: (Boolean) -> Unit = {},
) {
    var state: PlaybackWakeState = initialState
        private set

    val shouldKeepScreenOn: Boolean
        get() = state.shouldKeepScreenOn

    val shouldRunBackgroundService: Boolean
        get() = state.shouldRunBackgroundService

    private var lastEmittedKeepScreenOn: Boolean = initialState.shouldKeepScreenOn
    private var lastEmittedRunBackgroundService: Boolean = initialState.shouldRunBackgroundService

    fun onPlaybackStateChanged(playing: Boolean): Boolean {
        if (state.isDestroyed) return false
        return update { it.copy(isVideoPlaying = playing) }
    }

    fun onActivityResumed(): Boolean {
        if (state.isDestroyed) return false
        return update { it.copy(isActivityResumed = true) }
    }

    fun onActivityPaused(backgroundPlayback: Boolean): Boolean {
        if (state.isDestroyed) return false
        return update {
            it.copy(
                isActivityResumed = false,
                isVideoPlaying = if (backgroundPlayback) it.isVideoPlaying else false,
            )
        }
    }

    fun onBlockedOverlayVisibilityChanged(visible: Boolean): Boolean {
        if (state.isDestroyed) return false
        return update {
            it.copy(
                isBlockedOverlayVisible = visible,
                isVideoPlaying = if (visible) false else it.isVideoPlaying,
            )
        }
    }

    fun onFullscreenChanged(fullscreen: Boolean): Boolean {
        if (state.isDestroyed) return false
        return update { it.copy(isFullscreen = fullscreen) }
    }

    fun onPageNavigationStarted(): Boolean {
        if (state.isDestroyed) return false
        return update { it.copy(isVideoPlaying = false) }
    }

    fun onBackgroundPlaybackEnabledChanged(enabled: Boolean): Boolean {
        if (state.isDestroyed) return false
        return update { it.copy(isBackgroundPlaybackEnabled = enabled) }
    }

    fun onDestroy(): Boolean {
        return update {
            it.copy(
                isDestroyed = true,
                isActivityResumed = false,
                isVideoPlaying = false,
                isFullscreen = false,
                isBlockedOverlayVisible = false,
                isBackgroundPlaybackEnabled = false,
            )
        }
    }

    private fun update(transform: (PlaybackWakeState) -> PlaybackWakeState): Boolean {
        state = transform(state)

        val nextKeep = state.shouldKeepScreenOn
        if (nextKeep != lastEmittedKeepScreenOn) {
            lastEmittedKeepScreenOn = nextKeep
            onKeepScreenOnChanged(nextKeep)
        }

        val nextRunService = state.shouldRunBackgroundService
        if (nextRunService != lastEmittedRunBackgroundService) {
            lastEmittedRunBackgroundService = nextRunService
            onBackgroundServiceChanged(nextRunService)
        }

        return nextKeep
    }
}