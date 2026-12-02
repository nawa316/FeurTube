package com.feurtube.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class InMemoryStore : KeyValueStore {
    private val map = mutableMapOf<String, Any?>()

    override fun getBoolean(key: String, defaultValue: Boolean): Boolean =
        (map[key] as? Boolean) ?: defaultValue

    override fun putBoolean(key: String, value: Boolean) {
        map[key] = value
    }

    override fun getInt(key: String, defaultValue: Int): Int =
        (map[key] as? Int) ?: defaultValue

    override fun putInt(key: String, value: Int) {
        map[key] = value
    }

    override fun getLong(key: String, defaultValue: Long): Long =
        (map[key] as? Long) ?: defaultValue

    override fun putLong(key: String, value: Long) {
        map[key] = value
    }

    override fun getString(key: String, defaultValue: String?): String? =
        (map[key] as? String) ?: defaultValue

    override fun putString(key: String, value: String?) {
        map[key] = value
    }

    @Suppress("UNCHECKED_CAST")
    override fun getStringSet(key: String, defaultValue: Set<String>): Set<String> =
        (map[key] as? Set<String>)?.toSet() ?: defaultValue

    override fun putStringSet(key: String, value: Set<String>) {
        map[key] = value.toSet()
    }
}

class FeurConfigTest {

    @Test
    fun defaultsBlockDistractionsAndLandOnSubscriptions() {
        val config = FeurConfig(InMemoryStore())
        val snap = config.snapshot()

        assertTrue(Surface.HOME_FEED in snap.blockedSurfaces)
        assertTrue(Surface.SHORTS in snap.blockedSurfaces)
        assertTrue(Surface.RELATED_VIDEOS in snap.blockedSurfaces)
        assertTrue(Surface.EXPLORE in snap.blockedSurfaces)
        assertTrue(Surface.ADS in snap.blockedSurfaces)
        assertTrue(Surface.AUTOPLAY_ENDSCREEN in snap.blockedSurfaces)
        assertFalse(Surface.COMMENTS in snap.blockedSurfaces)
        assertEquals(NavTab.SUBSCRIPTIONS, snap.effectiveLandingTab())
        assertTrue(snap.blockTelemetry)
        assertTrue(snap.forcePureDark)
        assertFalse(snap.permanentLock)
    }

    @Test
    fun permanentLockFreezesBlockedSurfacesPerSessionSnapshot() {
        val config = FeurConfig(InMemoryStore())
        config.enablePermanentLock()

        // Already-blocked surface cannot be turned off.
        assertFalse(config.setBlocked(Surface.SHORTS, false))
        assertTrue(config.isBlocked(Surface.SHORTS))

        // Comments was NOT blocked when lock was enabled, so turning it on then off
        // within the same settings session (before commitSettingsSession) is allowed.
        assertTrue(config.setBlocked(Surface.COMMENTS, true))
        assertTrue(config.setBlocked(Surface.COMMENTS, false))

        // Turning it on and committing freezes it permanently.
        assertTrue(config.setBlocked(Surface.COMMENTS, true))
        config.commitSettingsSession()
        assertFalse(config.setBlocked(Surface.COMMENTS, false))

        // Telemetry stays reversible under Permanent Lock.
        config.setBlockTelemetry(false)
        assertFalse(config.snapshot().blockTelemetry)
    }

    @Test
    fun navigationBarAlwaysKeepsAtLeastOneVisibleTab() {
        val config = FeurConfig(InMemoryStore())
        assertTrue(config.setTabHidden(NavTab.LIBRARY, true))
        assertTrue(config.setTabHidden(NavTab.SEARCH, true))
        // SUBSCRIPTIONS is now the only visible tab (HOME is hidden by default).
        assertFalse(config.setTabHidden(NavTab.SUBSCRIPTIONS, true))
        assertEquals(listOf(NavTab.SUBSCRIPTIONS), config.snapshot().visibleTabs())
    }
}
