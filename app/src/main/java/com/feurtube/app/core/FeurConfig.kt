package com.feurtube.app.core

import android.content.SharedPreferences

/**
 * Simple key-value storage abstraction so configuration and timer logic
 * can be unit-tested cleanly on the JVM without Android framework mocks.
 */
interface KeyValueStore {
    fun getBoolean(key: String, defaultValue: Boolean): Boolean
    fun putBoolean(key: String, value: Boolean)
    fun getInt(key: String, defaultValue: Int): Int
    fun putInt(key: String, value: Int)
    fun getLong(key: String, defaultValue: Long): Long
    fun putLong(key: String, value: Long)
    fun getString(key: String, defaultValue: String?): String?
    fun putString(key: String, value: String?)
    fun getStringSet(key: String, defaultValue: Set<String>): Set<String>
    fun putStringSet(key: String, value: Set<String>)
}

class SharedPreferencesStore(private val prefs: SharedPreferences) : KeyValueStore {
    override fun getBoolean(key: String, defaultValue: Boolean): Boolean =
        prefs.getBoolean(key, defaultValue)

    override fun putBoolean(key: String, value: Boolean) {
        prefs.edit().putBoolean(key, value).apply()
    }

    override fun getInt(key: String, defaultValue: Int): Int =
        prefs.getInt(key, defaultValue)

    override fun putInt(key: String, value: Int) {
        prefs.edit().putInt(key, value).apply()
    }

    override fun getLong(key: String, defaultValue: Long): Long =
        prefs.getLong(key, defaultValue)

    override fun putLong(key: String, value: Long) {
        prefs.edit().putLong(key, value).apply()
    }

    override fun getString(key: String, defaultValue: String?): String? =
        prefs.getString(key, defaultValue)

    override fun putString(key: String, value: String?) {
        prefs.edit().putString(key, value).apply()
    }

    override fun getStringSet(key: String, defaultValue: Set<String>): Set<String> =
        prefs.getStringSet(key, defaultValue)?.toSet() ?: defaultValue

    override fun putStringSet(key: String, value: Set<String>) {
        prefs.edit().putStringSet(key, value.toSet()).apply()
    }
}

enum class Surface(
    val key: String,
    val title: String,
    val description: String,
    val defaultBlocked: Boolean,
    val lockable: Boolean = true,
) {
    HOME_FEED(
        key = "home_feed",
        title = "Home feed",
        description = "Block the algorithmic home recommendations feed",
        defaultBlocked = true,
    ),
    SHORTS(
        key = "shorts",
        title = "Shorts",
        description = "Hide Shorts shelves, tabs, and vertical short-form feeds",
        defaultBlocked = true,
    ),
    RELATED_VIDEOS(
        key = "related_videos",
        title = "Related videos",
        description = "Hide Up Next and recommended videos under the player",
        defaultBlocked = true,
    ),
    EXPLORE(
        key = "explore",
        title = "Explore and Trending",
        description = "Block Trending, Explore, Gaming, and Playables",
        defaultBlocked = true,
    ),
    ADS(
        key = "ads",
        title = "Ads and sponsored cards",
        description = "Block ad requests, promoted videos, and player ad overlays",
        defaultBlocked = true,
    ),
    AUTOPLAY_ENDSCREEN(
        key = "autoplay_endscreen",
        title = "Autoplay and end screens",
        description = "Disable autoplay next video and hide end-screen suggestion cards",
        defaultBlocked = true,
    ),
    COMMENTS(
        key = "comments",
        title = "Comments and live chat",
        description = "Hide comment threads, comment teasers, and live chat",
        defaultBlocked = false,
    );

    companion object {
        fun fromKey(key: String): Surface? = entries.firstOrNull { it.key == key }
        fun defaultBlockedSet(): Set<Surface> = entries.filter { it.defaultBlocked }.toSet()
    }
}

enum class NavTab(
    val key: String,
    val label: String,
    val url: String,
    val defaultHidden: Boolean,
) {
    HOME(
        key = "home",
        label = "Home",
        url = "https://m.youtube.com/",
        defaultHidden = true,
    ),
    SUBSCRIPTIONS(
        key = "subscriptions",
        label = "Subscriptions",
        url = "https://m.youtube.com/feed/subscriptions",
        defaultHidden = false,
    ),
    SEARCH(
        key = "search",
        label = "Search",
        url = "https://m.youtube.com/results?search_query=",
        defaultHidden = false,
    ),
    LIBRARY(
        key = "library",
        label = "Library",
        url = "https://m.youtube.com/feed/library",
        defaultHidden = false,
    );

    companion object {
        fun fromKey(key: String): NavTab? = entries.firstOrNull { it.key == key }
        fun defaultHiddenSet(): Set<NavTab> = entries.filter { it.defaultHidden }.toSet()
    }
}

enum class ShortsBehavior(val key: String, val label: String, val description: String) {
    BLOCK(
        key = "block",
        label = "Block completely",
        description = "Show a blocked notice whenever a Shorts link is opened",
    ),
    OPEN_AS_VIDEO(
        key = "open_as_video",
        label = "Open in normal player",
        description = "Redirect shared Shorts links to the regular video player with no swipe feed",
    );

    companion object {
        fun fromKey(key: String?): ShortsBehavior =
            entries.firstOrNull { it.key == key } ?: BLOCK
    }
}

data class ConfigSnapshot(
    val blockedSurfaces: Set<Surface>,
    val shortsBehavior: ShortsBehavior,
    val hiddenTabs: Set<NavTab>,
    val landingTab: NavTab,
    val blockTelemetry: Boolean,
    val grayscale: Boolean,
    val forcePureDark: Boolean,
    val backgroundPlayback: Boolean,
    val autoUpdateCheck: Boolean,
    val permanentLock: Boolean,
    val frozenBlockedSurfaces: Set<Surface>,
) {
    fun visibleTabs(): List<NavTab> {
        val visible = NavTab.entries.filter { it !in hiddenTabs }
        return if (visible.isEmpty()) listOf(NavTab.SUBSCRIPTIONS) else visible
    }

    fun effectiveLandingTab(): NavTab {
        val visible = visibleTabs()
        return if (landingTab in visible) landingTab else visible.first()
    }

    fun isSurfaceFrozen(surface: Surface): Boolean =
        permanentLock && surface.lockable && surface in frozenBlockedSurfaces
}

/**
 * Manages FeurTube user preferences and Permanent Lock semantics.
 *
 * Permanent Lock follows FeurStagram's session-snapshot model:
 * - Surfaces frozen in [frozenBlockedSurfaces] cannot be unblocked without reinstalling.
 * - New blocks toggled ON during an open settings session can still be toggled back OFF
 *   until [commitSettingsSession] is called (e.g., when tapping Done).
 * - Privacy/telemetry and display preferences stay reversible under Permanent Lock.
 */
class FeurConfig(private val store: KeyValueStore) {

    fun snapshot(): ConfigSnapshot {
        val blocked = Surface.entries.filter { isBlocked(it) }.toSet()
        val hidden = NavTab.entries.filter { isTabHidden(it) }.toSet()
        val landing = NavTab.fromKey(store.getString(KEY_LANDING_TAB, NavTab.SUBSCRIPTIONS.key) ?: "")
            ?: NavTab.SUBSCRIPTIONS
        val frozenKeys = store.getStringSet(KEY_FROZEN_SURFACES, emptySet())
        val frozen = frozenKeys.mapNotNull { Surface.fromKey(it) }.toSet()

        return ConfigSnapshot(
            blockedSurfaces = blocked,
            shortsBehavior = ShortsBehavior.fromKey(store.getString(KEY_SHORTS_BEHAVIOR, ShortsBehavior.BLOCK.key)),
            hiddenTabs = hidden,
            landingTab = landing,
            blockTelemetry = store.getBoolean(KEY_BLOCK_TELEMETRY, true),
            grayscale = store.getBoolean(KEY_GRAYSCALE, false),
            forcePureDark = store.getBoolean(KEY_FORCE_PURE_DARK, true),
            backgroundPlayback = store.getBoolean(KEY_BACKGROUND_PLAYBACK, true),
            autoUpdateCheck = store.getBoolean(KEY_AUTO_UPDATE_CHECK, true),
            permanentLock = store.getBoolean(KEY_PERMANENT_LOCK, false),
            frozenBlockedSurfaces = frozen,
        )
    }

    fun isBlocked(surface: Surface): Boolean =
        store.getBoolean(surfacePrefKey(surface), surface.defaultBlocked)

    /**
     * Updates a surface block toggle. Returns false if blocked by Permanent Lock.
     */
    fun setBlocked(surface: Surface, blocked: Boolean): Boolean {
        val snap = snapshot()
        if (!blocked && snap.isSurfaceFrozen(surface)) {
            return false
        }
        store.putBoolean(surfacePrefKey(surface), blocked)
        return true
    }

    fun setShortsBehavior(behavior: ShortsBehavior) {
        store.putString(KEY_SHORTS_BEHAVIOR, behavior.key)
    }

    fun isTabHidden(tab: NavTab): Boolean =
        store.getBoolean(tabHiddenPrefKey(tab), tab.defaultHidden)

    /**
     * Hides or shows a bottom navigation tab. Ensures at least one tab stays visible
     * so navigation and settings remain reachable.
     */
    fun setTabHidden(tab: NavTab, hidden: Boolean): Boolean {
        if (hidden) {
            val visibleAfter = NavTab.entries.count { it != tab && !isTabHidden(it) }
            if (visibleAfter == 0) return false
        }
        store.putBoolean(tabHiddenPrefKey(tab), hidden)
        return true
    }

    fun setLandingTab(tab: NavTab): Boolean {
        if (isTabHidden(tab)) return false
        store.putString(KEY_LANDING_TAB, tab.key)
        return true
    }

    fun setBlockTelemetry(enabled: Boolean) {
        store.putBoolean(KEY_BLOCK_TELEMETRY, enabled)
    }

    fun setGrayscale(enabled: Boolean) {
        store.putBoolean(KEY_GRAYSCALE, enabled)
    }

    fun setForcePureDark(enabled: Boolean) {
        store.putBoolean(KEY_FORCE_PURE_DARK, enabled)
    }

    fun setBackgroundPlayback(enabled: Boolean) {
        store.putBoolean(KEY_BACKGROUND_PLAYBACK, enabled)
    }

    fun setAutoUpdateCheck(enabled: Boolean) {
        store.putBoolean(KEY_AUTO_UPDATE_CHECK, enabled)
    }

    fun enablePermanentLock() {
        store.putBoolean(KEY_PERMANENT_LOCK, true)
        commitSettingsSession()
    }

    /**
     * Captures all currently blocked lockable surfaces into the permanent frozen set
     * when Permanent Lock is active.
     */
    fun commitSettingsSession() {
        if (!store.getBoolean(KEY_PERMANENT_LOCK, false)) return
        val existingFrozen = store.getStringSet(KEY_FROZEN_SURFACES, emptySet())
        val currentlyBlocked = Surface.entries
            .filter { it.lockable && isBlocked(it) }
            .map { it.key }
            .toSet()
        store.putStringSet(KEY_FROZEN_SURFACES, existingFrozen + currentlyBlocked)
    }

    fun hasSeenOnboarding(): Boolean = store.getBoolean(KEY_SEEN_ONBOARDING, false)

    fun markOnboardingSeen() {
        store.putBoolean(KEY_SEEN_ONBOARDING, true)
    }

    private fun surfacePrefKey(surface: Surface): String = "block_${surface.key}"
    private fun tabHiddenPrefKey(tab: NavTab): String = "hide_tab_${tab.key}"

    companion object {
        const val PREFS_NAME = "feurtube_prefs"

        private const val KEY_SHORTS_BEHAVIOR = "shorts_behavior"
        private const val KEY_LANDING_TAB = "landing_tab"
        private const val KEY_BLOCK_TELEMETRY = "block_telemetry"
        private const val KEY_GRAYSCALE = "display_grayscale"
        private const val KEY_FORCE_PURE_DARK = "display_pure_dark"
        private const val KEY_BACKGROUND_PLAYBACK = "playback_background"
        private const val KEY_AUTO_UPDATE_CHECK = "auto_update_check"
        private const val KEY_PERMANENT_LOCK = "permanent_lock"
        private const val KEY_FROZEN_SURFACES = "frozen_blocked_surfaces"
        private const val KEY_SEEN_ONBOARDING = "seen_onboarding"
    }
}
