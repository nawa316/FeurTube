package com.feurtube.app.core

import java.net.URI

sealed class NavigationDecision {
    data object Allow : NavigationDecision()
    data class Redirect(val url: String) : NavigationDecision()
    data class BlockedPage(val surface: Surface, val title: String, val message: String) : NavigationDecision()
}

/**
 * Pure URL & network request classifier for YouTube mobile web.
 * Decides whether subresource requests should be dropped and whether top-level
 * navigations should be allowed, redirected, or replaced with a FeurTube blocked notice.
 */
object RequestFilter {

    private val AD_HOSTS = setOf(
        "doubleclick.net",
        "googlesyndication.com",
        "googleadservices.com",
        "adservice.google.com",
        "pagead2.googlesyndication.com",
        "ads.youtube.com",
        "s0.2mdn.net",
        "static.doubleclick.net",
    )

    private val AD_PATH_PATTERNS = listOf(
        "/pagead/",
        "/api/stats/ads",
        "/get_midroll_info",
        "/youtubei/v1/ad",
        "/pcs/activeview",
        "/ptracking",
    )

    private val TELEMETRY_HOSTS = setOf(
        "google-analytics.com",
        "www.google-analytics.com",
        "ssl.google-analytics.com",
        "firebaseinstallations.googleapis.com",
        "firebaselogging-pa.googleapis.com",
        "crashlyticsreports-pa.googleapis.com",
    )

    private val TELEMETRY_PATH_PATTERNS = listOf(
        "/youtubei/v1/log_event",
        "/api/stats/qoe",
        "/api/stats/atr",
        "/api/stats/playback",
        "/generate_204",
        "/log?format=json",
    )

    private val SHORTS_API_PATTERNS = listOf(
        "/youtubei/v1/reel/reel_item_watch",
        "/youtubei/v1/reel/reel_watch_sequence",
    )

    private val EXPLORE_PATHS = listOf(
        "/feed/explore",
        "/feed/trending",
        "/gaming",
        "/playables",
    )

    /**
     * Evaluates a subresource / XHR / fetch request made by the WebView.
     * Returns true if the request should be silently blocked.
     */
    fun shouldBlockSubresource(
        rawUrl: String,
        effectiveBlocked: Set<Surface>,
        blockTelemetry: Boolean,
    ): Boolean {
        val uri = parseSafe(rawUrl) ?: return false
        val host = uri.host?.lowercase() ?: return false
        val path = uri.path?.lowercase() ?: ""
        val pathAndQuery = if (uri.query.isNullOrEmpty()) path else "$path?${uri.query.lowercase()}"

        // Never interfere with authentication or actual video/media CDNs.
        if (isAuthOrMediaHost(host)) return false

        if (Surface.ADS in effectiveBlocked) {
            if (matchesAnyDomain(host, AD_HOSTS)) return true
            if (AD_PATH_PATTERNS.any { pathAndQuery.contains(it) }) return true
        }

        if (blockTelemetry) {
            if (matchesAnyDomain(host, TELEMETRY_HOSTS)) return true
            if (host == "play.google.com" && path.startsWith("/log")) return true
            if (isYouTubeHost(host) && TELEMETRY_PATH_PATTERNS.any { pathAndQuery.contains(it) }) return true
        }

        if (Surface.SHORTS in effectiveBlocked && isYouTubeHost(host)) {
            if (SHORTS_API_PATTERNS.any { path.contains(it) }) return true
        }

        return false
    }

    /**
     * Evaluates a top-level page navigation or deep link.
     */
    fun evaluateNavigation(
        rawUrl: String,
        effectiveBlocked: Set<Surface>,
        shortsBehavior: ShortsBehavior,
        landingTab: NavTab,
    ): NavigationDecision {
        val uri = parseSafe(rawUrl) ?: return NavigationDecision.Allow
        val host = uri.host?.lowercase() ?: return NavigationDecision.Allow
        val rawPath = uri.path ?: "/"
        val path = rawPath.lowercase()

        // Convert desktop / youtu.be links into mobile YouTube links cleanly (preserving video ID case).
        if (host == "youtu.be") {
            val videoId = rawPath.trim('/').substringBefore('/')
            if (videoId.isNotEmpty()) {
                val query = uri.rawQuery?.let { "&$it" } ?: ""
                return NavigationDecision.Redirect("https://m.youtube.com/watch?v=$videoId$query")
            }
        }

        if (!isYouTubeHost(host)) {
            return NavigationDecision.Allow
        }

        // Normalize www.youtube.com -> m.youtube.com for consistent mobile filtering.
        if (host == "www.youtube.com" || host == "youtube.com") {
            val queryPart = uri.rawQuery?.let { "?$it" } ?: ""
            val normalized = "https://m.youtube.com${uri.rawPath ?: "/"}$queryPart"
            return evaluateNavigation(normalized, effectiveBlocked, shortsBehavior, landingTab)
        }

        // Shorts URL handling (preserve original case of the video ID).
        if (path == "/shorts" || path.startsWith("/shorts/")) {
            if (Surface.SHORTS in effectiveBlocked) {
                val videoId = extractShortsId(rawPath)
                if (shortsBehavior == ShortsBehavior.OPEN_AS_VIDEO && videoId != null) {
                    return NavigationDecision.Redirect("https://m.youtube.com/watch?v=$videoId")
                }
                return NavigationDecision.BlockedPage(
                    surface = Surface.SHORTS,
                    title = "Shorts blocked",
                    message = "Short-form feeds are blocked by FeurTube. Open Settings to change this or start an Unlock timer session.",
                )
            }
        }

        // Explore / Trending / Playables handling
        if (Surface.EXPLORE in effectiveBlocked && EXPLORE_PATHS.any { path == it || path.startsWith("$it/") }) {
            return NavigationDecision.BlockedPage(
                surface = Surface.EXPLORE,
                title = "Explore blocked",
                message = "Explore and Trending feeds are blocked by FeurTube.",
            )
        }

        // Home feed root handling
        if (Surface.HOME_FEED in effectiveBlocked && isHomePath(path, uri.query)) {
            return if (landingTab != NavTab.HOME) {
                NavigationDecision.Redirect(landingTab.url)
            } else {
                NavigationDecision.BlockedPage(
                    surface = Surface.HOME_FEED,
                    title = "Home feed blocked",
                    message = "Use Search or Subscriptions to watch intentionally.",
                )
            }
        }

        return NavigationDecision.Allow
    }

    fun extractShortsId(path: String): String? {
        val afterPrefix = if (path.lowercase().startsWith("/shorts/")) {
            path.substring("/shorts/".length)
        } else {
            return null
        }
        val cleaned = afterPrefix.substringBefore('/').trim()
        return cleaned.takeIf { it.length >= 6 && it.all { c -> c.isLetterOrDigit() || c == '_' || c == '-' } }
    }

    fun detectActiveTab(rawUrl: String): NavTab? {
        val uri = parseSafe(rawUrl) ?: return null
        val host = uri.host?.lowercase() ?: return null
        if (!isYouTubeHost(host)) return null
        val path = uri.path?.lowercase() ?: "/"
        return when {
            path.startsWith("/feed/subscriptions") -> NavTab.SUBSCRIPTIONS
            path.startsWith("/results") -> NavTab.SEARCH
            path.startsWith("/feed/library") || path.startsWith("/feed/history") || path.startsWith("/playlist") -> NavTab.LIBRARY
            isHomePath(path, uri.query) -> NavTab.HOME
            else -> null
        }
    }

    fun isYouTubeHost(host: String): Boolean {
        val h = host.lowercase()
        return h == "youtube.com" || h.endsWith(".youtube.com") || h == "youtu.be"
    }

    private fun isHomePath(path: String, query: String?): Boolean {
        if (path == "/" || path.isEmpty() || path == "/index") {
            val q = query?.lowercase() ?: ""
            // Keep explicit watch or search query redirects untouched.
            return !q.contains("v=") && !q.contains("search_query=")
        }
        return false
    }

    private fun isAuthOrMediaHost(host: String): Boolean {
        return host == "accounts.google.com" ||
            host.endsWith(".googlevideo.com") ||
            host == "i.ytimg.com" ||
            host.endsWith(".ggpht.com")
    }

    private fun matchesAnyDomain(host: String, domains: Set<String>): Boolean =
        domains.any { domain -> host == domain || host.endsWith(".$domain") }

    private fun parseSafe(rawUrl: String): URI? = try {
        URI(rawUrl)
    } catch (_: Exception) {
        null
    }
}
