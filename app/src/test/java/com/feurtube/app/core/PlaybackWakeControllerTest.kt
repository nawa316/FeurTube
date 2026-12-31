package com.feurtube.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlaybackWakeControllerTest {

    @Test
    fun ac01_activeVideoPlaybackKeepsScreenOnWhenResumed() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        assertFalse(controller.shouldKeepScreenOn)
        assertFalse(controller.onActivityResumed())
        assertTrue(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldKeepScreenOn)
        assertEquals(listOf(true), emissions)
    }

    @Test
    fun ac02_ec01_ec02_pauseEndedAndPageNavigationReleaseKeepScreenOn() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        controller.onActivityResumed()
        assertTrue(controller.onPlaybackStateChanged(true))

        // Pause / ended / emptied / error -> false
        assertFalse(controller.onPlaybackStateChanged(false))
        assertFalse(controller.shouldKeepScreenOn)

        // Start playing again, then hard navigation starts -> resets stale playback flag
        assertTrue(controller.onPlaybackStateChanged(true))
        assertFalse(controller.onPageNavigationStarted())
        assertFalse(controller.state.isVideoPlaying)
        assertFalse(controller.shouldKeepScreenOn)

        assertEquals(listOf(true, false, true, false), emissions)
    }

    @Test
    fun ac03_ec03_manualPowerOffWithBackgroundPlaybackPreservesStateAndReconcilesOnResume() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        controller.onActivityResumed()
        assertTrue(controller.onPlaybackStateChanged(true))

        // User presses Power button while backgroundPlayback = true:
        // FLAG_KEEP_SCREEN_ON is cleared while paused, but isVideoPlaying is preserved.
        assertFalse(controller.onActivityPaused(backgroundPlayback = true))
        assertFalse(controller.shouldKeepScreenOn)
        assertTrue(controller.state.isVideoPlaying)

        // Screen turned back on: keep-screen-on restores immediately while video is still playing.
        assertTrue(controller.onActivityResumed())
        assertTrue(controller.shouldKeepScreenOn)

        // If JS force-sync reports video ended while screen was off, flag is released.
        assertFalse(controller.onPlaybackStateChanged(false))
        assertFalse(controller.shouldKeepScreenOn)

        assertEquals(listOf(true, false, true, false), emissions)
    }

    @Test
    fun ec04_pauseWithoutBackgroundPlaybackResetsPlaybackAndClearsFlag() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        controller.onActivityResumed()
        assertTrue(controller.onPlaybackStateChanged(true))

        assertFalse(controller.onActivityPaused(backgroundPlayback = false))
        assertFalse(controller.state.isVideoPlaying)
        assertFalse(controller.shouldKeepScreenOn)

        // Returning to foreground does not re-enable keep-screen-on until playback resumes.
        assertFalse(controller.onActivityResumed())
        assertFalse(controller.shouldKeepScreenOn)
        assertEquals(listOf(true, false), emissions)
    }

    @Test
    fun ec05_fullscreenTransitionsPreservePlaybackWakeState() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        controller.onActivityResumed()
        assertTrue(controller.onPlaybackStateChanged(true))

        // Entering fullscreen while playing keeps screen on without spurious re-emission.
        assertTrue(controller.onFullscreenChanged(true))
        assertTrue(controller.state.isFullscreen)
        assertTrue(controller.shouldKeepScreenOn)

        // Exiting fullscreen while playing keeps screen on.
        assertTrue(controller.onFullscreenChanged(false))
        assertFalse(controller.state.isFullscreen)
        assertTrue(controller.shouldKeepScreenOn)

        // Pausing inside fullscreen releases keep-screen-on immediately.
        assertTrue(controller.onFullscreenChanged(true))
        assertFalse(controller.onPlaybackStateChanged(false))
        assertFalse(controller.shouldKeepScreenOn)
        assertFalse(controller.onFullscreenChanged(false))

        assertEquals(listOf(true, false), emissions)
    }

    @Test
    fun ec06_blockedOverlayAndDestroyResetStateAndIgnoreSubsequentEvents() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        controller.onActivityResumed()
        assertTrue(controller.onPlaybackStateChanged(true))

        // Blocked overlay clears flag and resets isVideoPlaying.
        assertFalse(controller.onBlockedOverlayVisibilityChanged(true))
        assertFalse(controller.state.isVideoPlaying)
        assertFalse(controller.shouldKeepScreenOn)

        // Hiding blocked overlay stays false until a new playback starts.
        assertFalse(controller.onBlockedOverlayVisibilityChanged(false))
        assertFalse(controller.shouldKeepScreenOn)

        // Start playback again, then destroy Activity.
        assertTrue(controller.onPlaybackStateChanged(true))
        assertFalse(controller.onDestroy())
        assertTrue(controller.state.isDestroyed)
        assertFalse(controller.shouldKeepScreenOn)

        // All subsequent events after onDestroy() are no-ops.
        assertFalse(controller.onActivityResumed())
        assertFalse(controller.onPlaybackStateChanged(true))
        assertFalse(controller.onFullscreenChanged(true))
        assertFalse(controller.onBlockedOverlayVisibilityChanged(false))
        assertFalse(controller.onActivityPaused(backgroundPlayback = true))
        assertFalse(controller.onPageNavigationStarted())
        assertFalse(controller.shouldKeepScreenOn)

        assertEquals(listOf(true, false, true, false), emissions)
    }

    @Test
    fun deduplicatesRepeatedEmissionsAndDefersUntilResumed() {
        val emissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onKeepScreenOnChanged = { emissions.add(it) })

        // Playback event before onResume does not emit true.
        assertFalse(controller.onPlaybackStateChanged(true))
        assertTrue(emissions.isEmpty())

        // Resuming emits true once.
        assertTrue(controller.onActivityResumed())
        assertTrue(controller.onPlaybackStateChanged(true))
        assertTrue(controller.onPlaybackStateChanged(true))
        assertEquals(listOf(true), emissions)

        // Repeated false events emit false only once.
        assertFalse(controller.onPlaybackStateChanged(false))
        assertFalse(controller.onPlaybackStateChanged(false))
        assertEquals(listOf(true, false), emissions)
    }

    @Test
    fun backgroundServiceStartsWhenEnabledAndPlayingAndStopsOnPauseOrDisable() {
        val serviceEmissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onBackgroundServiceChanged = { serviceEmissions.add(it) })

        // Initially disabled, service should not run.
        assertFalse(controller.shouldRunBackgroundService)

        // Enable background playback while not playing -> no service.
        assertFalse(controller.onBackgroundPlaybackEnabledChanged(true))
        assertFalse(controller.shouldRunBackgroundService)
        assertTrue(serviceEmissions.isEmpty())

        // Start playing -> service starts.
        assertFalse(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldRunBackgroundService)
        assertEquals(listOf(true), serviceEmissions)

        // Pause playback -> service stops.
        assertFalse(controller.onPlaybackStateChanged(false))
        assertFalse(controller.shouldRunBackgroundService)
        assertEquals(listOf(true, false), serviceEmissions)

        // Disable background playback while playing -> service remains off.
        assertFalse(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldRunBackgroundService)
        assertFalse(controller.onBackgroundPlaybackEnabledChanged(false))
        assertFalse(controller.shouldRunBackgroundService)
        assertEquals(listOf(true, false, true, false), serviceEmissions)
    }

    @Test
    fun backgroundServiceStopsOnDestroyAndIgnoresEventsAfter() {
        val serviceEmissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onBackgroundServiceChanged = { serviceEmissions.add(it) })

        controller.onBackgroundPlaybackEnabledChanged(true)
        assertFalse(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldRunBackgroundService)

        // Destroy stops service.
        assertFalse(controller.onDestroy())
        assertFalse(controller.shouldRunBackgroundService)
        assertTrue(controller.state.isDestroyed)

        // Post-destroy events are ignored.
        assertFalse(controller.onBackgroundPlaybackEnabledChanged(true))
        assertFalse(controller.onPlaybackStateChanged(true))
        assertFalse(controller.shouldRunBackgroundService)

        assertEquals(listOf(true, false), serviceEmissions)
    }

    @Test
    fun ec07_backgroundServiceStopsWhenBlockedOverlayVisible() {
        val serviceEmissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onBackgroundServiceChanged = { serviceEmissions.add(it) })

        controller.onBackgroundPlaybackEnabledChanged(true)
        assertFalse(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldRunBackgroundService)

        assertFalse(controller.onBlockedOverlayVisibilityChanged(true))
        assertFalse(controller.shouldRunBackgroundService)
        assertEquals(listOf(true, false), serviceEmissions)
    }

    @Test
    fun ec04_backgroundServiceStopsWhenPauseWithoutBackgroundPlayback() {
        val serviceEmissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onBackgroundServiceChanged = { serviceEmissions.add(it) })

        controller.onBackgroundPlaybackEnabledChanged(true)
        assertFalse(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldRunBackgroundService)

        assertFalse(controller.onActivityPaused(backgroundPlayback = false))
        assertFalse(controller.state.isVideoPlaying)
        assertFalse(controller.shouldRunBackgroundService)
        assertEquals(listOf(true, false), serviceEmissions)
    }

    @Test
    fun ec05_backgroundServiceStopsWhenVideoEndedWhileScreenOff() {
        val serviceEmissions = mutableListOf<Boolean>()
        val controller = PlaybackWakeController(onBackgroundServiceChanged = { serviceEmissions.add(it) })

        controller.onBackgroundPlaybackEnabledChanged(true)
        controller.onActivityResumed()
        assertTrue(controller.onPlaybackStateChanged(true))
        assertTrue(controller.shouldRunBackgroundService)

        // Simulate screen off with background playback preserved.
        assertFalse(controller.onActivityPaused(backgroundPlayback = true))
        assertTrue(controller.state.isVideoPlaying)
        assertTrue(controller.shouldRunBackgroundService)

        // Video ended while screen off.
        assertFalse(controller.onPlaybackStateChanged(false))
        assertFalse(controller.shouldRunBackgroundService)
        assertEquals(listOf(true, false), serviceEmissions)
    }
}
