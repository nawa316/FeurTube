package com.feurtube.app.web

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.AttributeSet
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebView

/**
 * Custom WebView that optionally keeps media playback alive when the window
 * goes to the background or the screen turns off.
 */
class FeurWebView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : WebView(context, attrs) {

    @Volatile
    var backgroundPlaybackEnabled: Boolean = true

    override fun onWindowVisibilityChanged(visibility: Int) {
        if (backgroundPlaybackEnabled && visibility != View.VISIBLE) {
            super.onWindowVisibilityChanged(View.VISIBLE)
        } else {
            super.onWindowVisibilityChanged(visibility)
        }
    }

    override fun dispatchWindowVisibilityChanged(visibility: Int) {
        if (backgroundPlaybackEnabled && visibility != View.VISIBLE) {
            super.dispatchWindowVisibilityChanged(View.VISIBLE)
        } else {
            super.dispatchWindowVisibilityChanged(visibility)
        }
    }

    override fun onVisibilityChanged(changedView: View, visibility: Int) {
        if (backgroundPlaybackEnabled && visibility != View.VISIBLE) {
            super.onVisibilityChanged(changedView, View.VISIBLE)
        } else {
            super.onVisibilityChanged(changedView, visibility)
        }
    }
}

class FeurTubeJsBridge(
    private val onUrlChangedCallback: (String) -> Unit,
    private val onSurfaceBlockedCallback: (String) -> Unit,
    private val onPlaybackStateChangedCallback: (Boolean) -> Unit = {},
) {
    private val mainHandler = Handler(Looper.getMainLooper())

    @JavascriptInterface
    fun onUrlChanged(url: String?) {
        if (url.isNullOrBlank()) return
        mainHandler.post { onUrlChangedCallback(url) }
    }

    @JavascriptInterface
    fun onSurfaceBlocked(surfaceKey: String?) {
        if (surfaceKey.isNullOrBlank()) return
        mainHandler.post { onSurfaceBlockedCallback(surfaceKey) }
    }

    @JavascriptInterface
    fun onPlaybackStateChanged(playing: Boolean) {
        mainHandler.post { onPlaybackStateChangedCallback(playing) }
    }
}
