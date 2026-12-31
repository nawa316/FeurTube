package com.feurtube.app.core

/**
 * Immutable snapshot of playback and Activity lifecycle conditions that determine
 * whether the window should hold [android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON].
 */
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

/**
 * Pure-Kotlin state machine governing dynamic keep-screen-on behavior during active video playback.
 *
 * Designed with zero Android framework dependencies so every lifecycle, fullscreen, overlay,
 * background-playback, and deduplication transition can be unit-tested cleanly on the JVM.
 */
class PlaybackWakeController(
    initialState: PlaybackWakeState = PlaybackWakeState(),
    private val onKeepScreenOnChanged: (Boolean) -> Unit = {},
) {
    var state: PlaybackWakeState = initialState
        private set

    val shouldKeepScreenOn: Boolean
        get() = state.shouldKeepScreenOn

    private var lastEmittedKeepScreenOn: Boolean = initialState.shouldKeepScreenOn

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

    fun onDestroy(): Boolean {
        return update {
            it.copy(
                isDestroyed = true,
                isActivityResumed = false,
                isVideoPlaying = false,
                isFullscreen = false,
                isBlockedOverlayVisible = false,
            )
        }
    }

    private fun update(transform: (PlaybackWakeState) -> PlaybackWakeState): Boolean {
        state = transform(state)
        val next = state.shouldKeepScreenOn
        if (next != lastEmittedKeepScreenOn) {
            lastEmittedKeepScreenOn = next
            onKeepScreenOnChanged(next)
        }
        return next
    }
}
