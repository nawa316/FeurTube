package com.feurtube.app.core

import com.feurtube.app.update.UpdateChecker
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RequestFilterAndScriptTest {

    @Test
    fun blocksAdsAndTelemetryWithoutBreakingVideoOrAuth() {
        val blocked = Surface.defaultBlockedSet()

        assertTrue(RequestFilter.shouldBlockSubresource("https://googleads.g.doubleclick.net/pagead/id", blocked, true))
        assertTrue(RequestFilter.shouldBlockSubresource("https://m.youtube.com/youtubei/v1/log_event?key=1", blocked, true))
        assertTrue(RequestFilter.shouldBlockSubresource("https://m.youtube.com/youtubei/v1/reel/reel_item_watch", blocked, true))

        // Authentication and media delivery must never be blocked.
        assertFalse(RequestFilter.shouldBlockSubresource("https://accounts.google.com/ServiceLogin", blocked, true))
        assertFalse(RequestFilter.shouldBlockSubresource("https://rr1---sn.googlevideo.com/videoplayback", blocked, true))
        assertFalse(RequestFilter.shouldBlockSubresource("https://i.ytimg.com/vi/abc123/hqdefault.jpg", blocked, true))
    }

    @Test
    fun redirectsHomeAndHandlesShortsModes() {
        val blocked = Surface.defaultBlockedSet()

        val homeDecision = RequestFilter.evaluateNavigation(
            rawUrl = "https://m.youtube.com/",
            effectiveBlocked = blocked,
            shortsBehavior = ShortsBehavior.BLOCK,
            landingTab = NavTab.SUBSCRIPTIONS,
        )
        assertEquals(NavigationDecision.Redirect(NavTab.SUBSCRIPTIONS.url), homeDecision)

        val shortsBlocked = RequestFilter.evaluateNavigation(
            rawUrl = "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            effectiveBlocked = blocked,
            shortsBehavior = ShortsBehavior.BLOCK,
            landingTab = NavTab.SUBSCRIPTIONS,
        )
        assertTrue(shortsBlocked is NavigationDecision.BlockedPage)

        val shortsAsVideo = RequestFilter.evaluateNavigation(
            rawUrl = "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            effectiveBlocked = blocked,
            shortsBehavior = ShortsBehavior.OPEN_AS_VIDEO,
            landingTab = NavTab.SUBSCRIPTIONS,
        )
        assertEquals(NavigationDecision.Redirect("https://m.youtube.com/watch?v=dQw4w9WgXcQ"), shortsAsVideo)

        val shortLink = RequestFilter.evaluateNavigation(
            rawUrl = "https://youtu.be/dQw4w9WgXcQ?t=42",
            effectiveBlocked = blocked,
            shortsBehavior = ShortsBehavior.BLOCK,
            landingTab = NavTab.SUBSCRIPTIONS,
        )
        assertEquals(NavigationDecision.Redirect("https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=42"), shortLink)
    }

    @Test
    fun scriptBuilderReflectsActiveBlocks() {
        val cssAll = YouTubeScriptBuilder.buildCss(Surface.defaultBlockedSet(), forcePureDark = true)
        assertTrue(cssAll.contains("ytm-reel-shelf-renderer"))
        assertTrue(cssAll.contains("#0E0E0E"))
        assertFalse(cssAll.contains("ytm-comment-section-renderer"))

        val cssWithComments = YouTubeScriptBuilder.buildCss(setOf(Surface.COMMENTS), forcePureDark = false)
        assertTrue(cssWithComments.contains("ytm-comment-section-renderer"))
        assertFalse(cssWithComments.contains("ytm-reel-shelf-renderer"))

        val script = YouTubeScriptBuilder.buildInjectionScript(
            effectiveBlocked = Surface.defaultBlockedSet(),
            forcePureDark = true,
            backgroundPlayback = true,
            shortsBehavior = ShortsBehavior.BLOCK,
        )
        assertTrue(script.contains("hideOpenAppPrompts"))
        assertTrue(script.contains("buka di apl"))
        assertTrue(script.contains("open app"))
    }

    @Test
    fun scriptBuilderIncludesIdempotentPlaybackObserverAndBackgroundHooks() {
        val script = YouTubeScriptBuilder.buildInjectionScript(
            effectiveBlocked = Surface.defaultBlockedSet(),
            forcePureDark = true,
            backgroundPlayback = true,
            shortsBehavior = ShortsBehavior.BLOCK,
        )
        assertTrue(script.contains("isAnyVideoPlaying"))
        assertTrue(script.contains("window.__feurtubeSyncPlayback"))
        assertTrue(script.contains("FeurTubeBridge.onPlaybackStateChanged"))
        assertTrue(script.contains("'play', 'playing', 'pause', 'ended', 'emptied', 'error', 'abort'"))
        assertTrue(script.contains("visibilitychange"))
        assertTrue(script.contains("visibilityState"))
        assertTrue(script.contains("'timeupdate'"))
        assertTrue(script.contains("'webkitvisibilitychange'"))
        assertTrue(script.contains("'pagehide'"))
        assertTrue(script.contains("'blur'"))
        assertTrue(script.contains("'freeze'"))
        assertTrue(script.contains("__feurtubeNotifyBackgroundTransition"))
        assertTrue(script.contains("__feurtubeMediaAction"))
    }

    @Test
    fun semverComparisonDetectsNewerReleases() {
        assertTrue(UpdateChecker.isNewerVersion("v0.2.0", "0.1.0"))
        assertTrue(UpdateChecker.isNewerVersion("1.0.0", "0.9.9"))
        assertFalse(UpdateChecker.isNewerVersion("v0.1.0", "0.1.0"))
        assertFalse(UpdateChecker.isNewerVersion("v0.0.9", "0.1.0"))
    }
}
