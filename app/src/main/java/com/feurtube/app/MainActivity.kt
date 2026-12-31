package com.feurtube.app

import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.ActivityInfo
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.feurtube.app.core.FeurConfig
import com.feurtube.app.core.NavTab
import com.feurtube.app.core.NavigationDecision
import com.feurtube.app.core.PlaybackWakeController
import com.feurtube.app.core.RequestFilter
import com.feurtube.app.core.SharedPreferencesStore
import com.feurtube.app.core.Surface
import com.feurtube.app.core.UnlockTimerManager
import com.feurtube.app.core.YouTubeScriptBuilder
import com.feurtube.app.ui.FloatingTimerPill
import com.feurtube.app.ui.MonochromeTokens
import com.feurtube.app.ui.SettingsDialog
import com.feurtube.app.update.UpdateChecker
import com.feurtube.app.web.FeurTubeJsBridge
import com.feurtube.app.service.BackgroundPlaybackService
import com.feurtube.app.web.FeurWebView
import java.io.ByteArrayInputStream

class MainActivity : AppCompatActivity() {

    private lateinit var config: FeurConfig
    private lateinit var timerManager: UnlockTimerManager
    private lateinit var playbackWakeController: PlaybackWakeController

    private lateinit var rootContainer: FrameLayout
    private lateinit var chromeContainer: LinearLayout
    private lateinit var topBar: LinearLayout
    private lateinit var settingsButton: TextView
    private lateinit var contentFrame: FrameLayout
    private lateinit var webView: FeurWebView
    private lateinit var blockedOverlay: LinearLayout
    private lateinit var blockedTitle: TextView
    private lateinit var blockedMessage: TextView
    private lateinit var bottomNavBar: LinearLayout
    private lateinit var fullscreenContainer: FrameLayout
    private lateinit var floatingTimerPill: FloatingTimerPill

    private var customView: View? = null
    private var customViewCallback: WebChromeClient.CustomViewCallback? = null
    private var activeTab: NavTab = NavTab.SUBSCRIPTIONS
    private var hasUpdateAvailable: Boolean = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val prefs = getSharedPreferences(FeurConfig.PREFS_NAME, MODE_PRIVATE)
        val store = SharedPreferencesStore(prefs)
        config = FeurConfig(store)
        timerManager = UnlockTimerManager(store)
        playbackWakeController = PlaybackWakeController(
            onKeepScreenOnChanged = { keepOn -> applyKeepScreenOn(keepOn) },
            onBackgroundServiceChanged = { shouldRun -> toggleBackgroundPlaybackService(shouldRun) },
        )
        playbackWakeController.onBackgroundPlaybackEnabledChanged(config.snapshot().backgroundPlayback)

        setupWindow()
        buildUi()
        configureWebView()
        BackgroundPlaybackService.onMediaAction = { action ->
            runOnUiThread {
                when (action) {
                    "play" -> webView.evaluateJavascript("window.__feurtubeMediaAction('play');", null)
                    "pause" -> webView.evaluateJavascript("window.__feurtubeMediaAction('pause');", null)
                }
            }
        }
        registerBackNavigation()

        applyDisplayAndNavConfig()
        floatingTimerPill.refresh()

        val initialUrl = extractInitialUrl(intent) ?: config.snapshot().effectiveLandingTab().url
        navigateToUrl(initialUrl)

        if (!config.hasSeenOnboarding()) {
            showOnboardingCard()
        } else if (config.snapshot().autoUpdateCheck) {
            UpdateChecker.check(this, manual = false) {
                hasUpdateAvailable = true
                updateSettingsBadge()
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val url = extractInitialUrl(intent) ?: return
        navigateToUrl(url)
    }

    override fun onResume() {
        super.onResume()
        floatingTimerPill.refresh()
        playbackWakeController.onActivityResumed()
        webView.onResume()
        webView.evaluateJavascript("if (window.__feurtubeNotifyBackgroundTransition) window.__feurtubeNotifyBackgroundTransition(false);", null)
        webView.evaluateJavascript(
            "if (window.__feurtubeSyncPlayback) window.__feurtubeSyncPlayback(true);",
            null,
        )
    }

    override fun onPause() {
        super.onPause()
        val backgroundPlayback = config.snapshot().backgroundPlayback
        playbackWakeController.onActivityPaused(backgroundPlayback = backgroundPlayback)
        if (backgroundPlayback && playbackWakeController.state.isVideoPlaying) {
            webView.evaluateJavascript(
                "if (window.__feurtubeNotifyBackgroundTransition) window.__feurtubeNotifyBackgroundTransition(true);",
                null,
            )
        }
        if (!backgroundPlayback) {
            webView.onPause()
        }
    }

    override fun onDestroy() {
        BackgroundPlaybackService.onMediaAction = null
        playbackWakeController.onDestroy()
        floatingTimerPill.stop()
        webView.removeJavascriptInterface("FeurTubeBridge")
        webView.destroy()
        BackgroundPlaybackService.stop(this)
        super.onDestroy()
    }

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

    private fun toggleBackgroundPlaybackService(run: Boolean) {
        if (run) {
            BackgroundPlaybackService.start(this)
        } else {
            BackgroundPlaybackService.stop(this)
        }
    }

    private fun setupWindow() {
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val controller = WindowCompat.getInsetsController(window, window.decorView)
        controller.isAppearanceLightStatusBars = false
        controller.isAppearanceLightNavigationBars = false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            window.isNavigationBarContrastEnforced = false
        }
    }

    private fun buildUi() {
        rootContainer = FrameLayout(this).apply {
            setBackgroundColor(MonochromeTokens.SURFACE)
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        chromeContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        // Top bar (monochrome minimal chrome)
        topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(MonochromeTokens.SURFACE)
            setPadding(
                MonochromeTokens.dp(this@MainActivity, 16f),
                MonochromeTokens.dp(this@MainActivity, 8f),
                MonochromeTokens.dp(this@MainActivity, 12f),
                MonochromeTokens.dp(this@MainActivity, 8f),
            )
        }

        val brand = TextView(this).apply {
            text = "◇ FeurTube"
            setTextColor(MonochromeTokens.ON_SURFACE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            letterSpacing = -0.01f
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                val target = config.snapshot().effectiveLandingTab()
                navigateToTab(target)
            }
        }

        val searchBtn = TextView(this).apply {
            text = "Search"
            setTextColor(MonochromeTokens.ON_SURFACE_VARIANT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setPadding(
                MonochromeTokens.dp(this@MainActivity, 12f),
                MonochromeTokens.dp(this@MainActivity, 8f),
                MonochromeTokens.dp(this@MainActivity, 12f),
                MonochromeTokens.dp(this@MainActivity, 8f),
            )
            background = MonochromeTokens.roundedSurface(
                this@MainActivity,
                MonochromeTokens.SURFACE_CONTAINER,
                MonochromeTokens.CORNER_FULL_DP,
                MonochromeTokens.CORNER_FULL_DP,
            )
            setOnClickListener { navigateToTab(NavTab.SEARCH) }
        }

        settingsButton = TextView(this).apply {
            text = "Settings"
            setTextColor(MonochromeTokens.ON_SURFACE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setPadding(
                MonochromeTokens.dp(this@MainActivity, 14f),
                MonochromeTokens.dp(this@MainActivity, 8f),
                MonochromeTokens.dp(this@MainActivity, 14f),
                MonochromeTokens.dp(this@MainActivity, 8f),
            )
            background = MonochromeTokens.roundedSurface(
                this@MainActivity,
                MonochromeTokens.SURFACE_CONTAINER_HIGH,
                MonochromeTokens.CORNER_FULL_DP,
                MonochromeTokens.CORNER_FULL_DP,
            )
            setOnClickListener { openSettings() }
        }

        topBar.addView(brand)
        topBar.addView(searchBtn, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ).apply { marginEnd = MonochromeTokens.dp(this@MainActivity, 8f) })
        topBar.addView(settingsButton)

        // Content container (WebView + Blocked Surface overlay + Floating Timer Pill)
        contentFrame = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                0,
                1f,
            )
        }

        webView = FeurWebView(this).apply {
            setBackgroundColor(MonochromeTokens.SURFACE)
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        blockedOverlay = buildBlockedOverlay()
        floatingTimerPill = FloatingTimerPill(this, timerManager) {
            applySettingsAndReload()
        }

        contentFrame.addView(webView)
        contentFrame.addView(blockedOverlay)
        contentFrame.addView(floatingTimerPill.createView())

        // Bottom navigation bar
        bottomNavBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setBackgroundColor(MonochromeTokens.SURFACE)
            setPadding(
                MonochromeTokens.dp(this@MainActivity, 12f),
                MonochromeTokens.dp(this@MainActivity, 8f),
                MonochromeTokens.dp(this@MainActivity, 12f),
                MonochromeTokens.dp(this@MainActivity, 8f),
            )
        }

        val topDivider = View(this).apply {
            setBackgroundColor(MonochromeTokens.OUTLINE_VARIANT)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1)
        }
        val bottomDivider = View(this).apply {
            setBackgroundColor(MonochromeTokens.OUTLINE_VARIANT)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1)
        }

        chromeContainer.addView(topBar)
        chromeContainer.addView(topDivider)
        chromeContainer.addView(contentFrame)
        chromeContainer.addView(bottomDivider)
        chromeContainer.addView(bottomNavBar)

        // Fullscreen video container
        fullscreenContainer = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            visibility = View.GONE
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        rootContainer.addView(chromeContainer)
        rootContainer.addView(fullscreenContainer)
        setContentView(rootContainer)

        // Apply edge-to-edge insets cleanly so top bar avoids cutout/status bar
        // and bottom nav bar stays above 3-button / gesture navigation bars.
        ViewCompat.setOnApplyWindowInsetsListener(chromeContainer) { _, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            topBar.setPadding(
                bars.left + MonochromeTokens.dp(this, 16f),
                bars.top + MonochromeTokens.dp(this, 8f),
                bars.right + MonochromeTokens.dp(this, 12f),
                MonochromeTokens.dp(this, 8f),
            )
            bottomNavBar.setPadding(
                bars.left + MonochromeTokens.dp(this, 12f),
                MonochromeTokens.dp(this, 8f),
                bars.right + MonochromeTokens.dp(this, 12f),
                bars.bottom + MonochromeTokens.dp(this, 8f),
            )
            insets
        }
        ViewCompat.requestApplyInsets(chromeContainer)
    }

    private fun buildBlockedOverlay(): LinearLayout {
        val overlay = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(MonochromeTokens.SURFACE)
            setPadding(
                MonochromeTokens.dp(this@MainActivity, 28f),
                MonochromeTokens.dp(this@MainActivity, 28f),
                MonochromeTokens.dp(this@MainActivity, 28f),
                MonochromeTokens.dp(this@MainActivity, 28f),
            )
            visibility = View.GONE
            isClickable = true
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = MonochromeTokens.cardBackground(
                this@MainActivity,
                MonochromeTokens.SURFACE_CONTAINER,
                MonochromeTokens.CORNER_XL_DP,
                MonochromeTokens.OUTLINE_VARIANT,
                1f,
            )
            setPadding(
                MonochromeTokens.dp(this@MainActivity, 24f),
                MonochromeTokens.dp(this@MainActivity, 24f),
                MonochromeTokens.dp(this@MainActivity, 24f),
                MonochromeTokens.dp(this@MainActivity, 20f),
            )
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        }

        blockedTitle = MonochromeTokens.makeTitleLarge(this, "Surface blocked")
        blockedMessage = MonochromeTokens.makeBody(this, "Blocked by FeurTube.").apply {
            setPadding(0, MonochromeTokens.dp(this@MainActivity, 10f), 0, MonochromeTokens.dp(this@MainActivity, 20f))
        }

        val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val gap = MonochromeTokens.dp(this, 8f)
        val goSubBtn = MonochromeTokens.makePillButton(
            this,
            "Go to safe tab",
            MonochromeTokens.ButtonStyle.FILLED,
        ) {
            hideBlockedOverlay()
            val landing = config.snapshot().effectiveLandingTab()
            val target = if (landing == NavTab.HOME) NavTab.SUBSCRIPTIONS else landing
            navigateToTab(target)
        }
        val openSettingsBtn = MonochromeTokens.makePillButton(
            this,
            "Settings",
            MonochromeTokens.ButtonStyle.OUTLINED,
        ) {
            openSettings()
        }
        actions.addView(goSubBtn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = gap
        })
        actions.addView(openSettingsBtn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

        card.addView(blockedTitle)
        card.addView(blockedMessage)
        card.addView(actions)
        overlay.addView(card)
        return overlay
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView() {
        val settings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.databaseEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        settings.useWideViewPort = true
        settings.loadWithOverviewMode = true
        settings.builtInZoomControls = false
        settings.displayZoomControls = false
        settings.setSupportMultipleWindows(false)

        val cookieManager = CookieManager.getInstance()
        cookieManager.setAcceptCookie(true)
        cookieManager.setAcceptThirdPartyCookies(webView, true)

        webView.addJavascriptInterface(
            FeurTubeJsBridge(
                onUrlChangedCallback = { url -> handleSoftUrlChange(url) },
                onSurfaceBlockedCallback = { key ->
                    val surface = Surface.fromKey(key) ?: return@FeurTubeJsBridge
                    handleBlockedSurface(surface)
                },
                onPlaybackStateChangedCallback = { playing ->
                    playbackWakeController.onPlaybackStateChanged(playing)
                },
            ),
            "FeurTubeBridge",
        )

        webView.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(
                view: WebView?,
                request: WebResourceRequest?,
            ): WebResourceResponse? {
                val url = request?.url?.toString() ?: return null
                val snap = config.snapshot()
                val effectiveBlocked = timerManager.effectiveBlockedSurfaces(snap)
                if (RequestFilter.shouldBlockSubresource(url, effectiveBlocked, snap.blockTelemetry)) {
                    return WebResourceResponse(
                        "text/plain",
                        "utf-8",
                        204,
                        "Blocked by FeurTube",
                        mapOf("X-FeurTube-Blocked" to "1"),
                        ByteArrayInputStream(ByteArray(0)),
                    )
                }
                return super.shouldInterceptRequest(view, request)
            }

            override fun shouldOverrideUrlLoading(
                view: WebView?,
                request: WebResourceRequest?,
            ): Boolean {
                val url = request?.url?.toString() ?: return false
                val uri = Uri.parse(url)
                val scheme = uri.scheme?.lowercase() ?: return false
                if (scheme != "http" && scheme != "https") {
                    return true
                }
                val host = uri.host?.lowercase() ?: return false
                // Allow Google sign-in flows inside WebView; send unrelated external sites to browser.
                if (!RequestFilter.isYouTubeHost(host) && !isGoogleAuthHost(host)) {
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                    return true
                }
                return evaluateAndApplyNavigation(url)
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                super.onPageStarted(view, url, favicon)
                playbackWakeController.onPageNavigationStarted()
                injectFeurTubeScript()
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                injectFeurTubeScript()
                webView.evaluateJavascript("if (window.__feurtubeSyncPlayback) window.__feurtubeSyncPlayback(true);", null)
                if (url != null) {
                    handleSoftUrlChange(url)
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowCustomView(view: View?, callback: CustomViewCallback?) {
                if (view == null) return
                if (customView != null) {
                    callback?.onCustomViewHidden()
                    return
                }
                customView = view
                customViewCallback = callback
                chromeContainer.visibility = View.INVISIBLE
                fullscreenContainer.addView(
                    view,
                    FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    ),
                )
                fullscreenContainer.visibility = View.VISIBLE
                requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                setImmersiveMode(true)
                playbackWakeController.onFullscreenChanged(true)
            }

            override fun onHideCustomView() {
                exitFullscreenVideo()
            }
        }
    }

    private fun registerBackNavigation() {
        onBackPressedDispatcher.addCallback(
            this,
            object : OnBackPressedCallback(true) {
                override fun handleOnBackPressed() {
                    if (customView != null) {
                        exitFullscreenVideo()
                        return
                    }
                    if (blockedOverlay.visibility == View.VISIBLE) {
                        hideBlockedOverlay()
                        navigateToTab(config.snapshot().effectiveLandingTab())
                        return
                    }
                    if (webView.canGoBack()) {
                        webView.goBack()
                    } else {
                        finish()
                    }
                }
            },
        )
    }

    private fun navigateToTab(tab: NavTab) {
        activeTab = tab
        hideBlockedOverlay()
        rebuildBottomNavBar()
        navigateToUrl(tab.url)
    }

    private fun navigateToUrl(url: String) {
        if (!evaluateAndApplyNavigation(url)) {
            hideBlockedOverlay()
            webView.loadUrl(url)
        }
    }

    /**
     * Returns true if navigation was intercepted (redirected or blocked), false if allowed normally.
     */
    private fun evaluateAndApplyNavigation(url: String): Boolean {
        val snap = config.snapshot()
        val effectiveBlocked = timerManager.effectiveBlockedSurfaces(snap)
        return when (
            val decision = RequestFilter.evaluateNavigation(
                rawUrl = url,
                effectiveBlocked = effectiveBlocked,
                shortsBehavior = snap.shortsBehavior,
                landingTab = snap.effectiveLandingTab(),
            )
        ) {
            is NavigationDecision.Allow -> {
                hideBlockedOverlay()
                false
            }
            is NavigationDecision.Redirect -> {
                hideBlockedOverlay()
                webView.loadUrl(decision.url)
                true
            }
            is NavigationDecision.BlockedPage -> {
                showBlockedOverlay(decision.title, decision.message)
                true
            }
        }
    }

    private fun handleSoftUrlChange(url: String) {
        val detected = RequestFilter.detectActiveTab(url)
        if (detected != null && detected != activeTab) {
            activeTab = detected
            rebuildBottomNavBar()
        }
        val snap = config.snapshot()
        val effectiveBlocked = timerManager.effectiveBlockedSurfaces(snap)
        when (
            val decision = RequestFilter.evaluateNavigation(
                rawUrl = url,
                effectiveBlocked = effectiveBlocked,
                shortsBehavior = snap.shortsBehavior,
                landingTab = snap.effectiveLandingTab(),
            )
        ) {
            is NavigationDecision.Redirect -> webView.loadUrl(decision.url)
            is NavigationDecision.BlockedPage -> showBlockedOverlay(decision.title, decision.message)
            is NavigationDecision.Allow -> Unit
        }
    }

    private fun handleBlockedSurface(surface: Surface) {
        val snap = config.snapshot()
        val effectiveBlocked = timerManager.effectiveBlockedSurfaces(snap)
        if (surface !in effectiveBlocked) return
        val landing = snap.effectiveLandingTab()
        if (surface == Surface.HOME_FEED && landing != NavTab.HOME) {
            navigateToTab(landing)
        } else {
            showBlockedOverlay(
                title = "${surface.title} blocked",
                message = "Blocked by FeurTube. Open Settings to adjust your filters or start an Unlock timer session.",
            )
        }
    }

    private fun injectFeurTubeScript() {
        val snap = config.snapshot()
        val effectiveBlocked = timerManager.effectiveBlockedSurfaces(snap)
        val js = YouTubeScriptBuilder.buildInjectionScript(
            effectiveBlocked = effectiveBlocked,
            forcePureDark = snap.forcePureDark,
            backgroundPlayback = snap.backgroundPlayback,
            shortsBehavior = snap.shortsBehavior,
        )
        webView.evaluateJavascript(js, null)
    }

    private fun openSettings() {
        SettingsDialog(
            context = this,
            config = config,
            timerManager = timerManager,
            onApplyChanges = { applySettingsAndReload() },
            onCheckUpdatesNow = {
                UpdateChecker.check(this, manual = true) {
                    hasUpdateAvailable = true
                    updateSettingsBadge()
                }
            },
        ).show()
    }

    private fun applySettingsAndReload() {
        applyDisplayAndNavConfig()
        floatingTimerPill.refresh()
        webView.clearCache(true)
        val current = webView.url ?: config.snapshot().effectiveLandingTab().url
        if (!evaluateAndApplyNavigation(current)) {
            injectFeurTubeScript()
            webView.reload()
        }
    }

    private fun applyDisplayAndNavConfig() {
        val snap = config.snapshot()
        webView.backgroundPlaybackEnabled = snap.backgroundPlayback
        playbackWakeController.onBackgroundPlaybackEnabledChanged(snap.backgroundPlayback)
        MonochromeTokens.applyGrayscale(rootContainer, snap.grayscale)
        rebuildBottomNavBar()
    }

    private fun rebuildBottomNavBar() {
        bottomNavBar.removeAllViews()
        val visibleTabs = config.snapshot().visibleTabs()
        visibleTabs.forEachIndexed { index, tab ->
            val isSelected = tab == activeTab
            val btn = TextView(this).apply {
                text = tab.label
                setTextColor(if (isSelected) MonochromeTokens.ON_PRIMARY else MonochromeTokens.ON_SURFACE_VARIANT)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                typeface = Typeface.create(if (isSelected) "sans-serif-medium" else "sans-serif", Typeface.NORMAL)
                gravity = Gravity.CENTER
                minHeight = MonochromeTokens.dp(this@MainActivity, 42f)
                setPadding(
                    MonochromeTokens.dp(this@MainActivity, 10f),
                    MonochromeTokens.dp(this@MainActivity, 8f),
                    MonochromeTokens.dp(this@MainActivity, 10f),
                    MonochromeTokens.dp(this@MainActivity, 8f),
                )
                background = MonochromeTokens.roundedSurface(
                    context = this@MainActivity,
                    fillColor = if (isSelected) MonochromeTokens.PRIMARY else Color.TRANSPARENT,
                    topRadiusDp = MonochromeTokens.CORNER_FULL_DP,
                    bottomRadiusDp = MonochromeTokens.CORNER_FULL_DP,
                )
                setOnClickListener { navigateToTab(tab) }
                if (index == 0) {
                    // Long-pressing the first visible tab opens Settings (FeurStagram gesture).
                    setOnLongClickListener {
                        openSettings()
                        true
                    }
                }
            }
            bottomNavBar.addView(
                btn,
                LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (index > 0) marginStart = MonochromeTokens.dp(this@MainActivity, 4f)
                },
            )
        }
    }

    private fun showBlockedOverlay(title: String, message: String) {
        blockedTitle.text = title
        blockedMessage.text = message
        blockedOverlay.visibility = View.VISIBLE
        playbackWakeController.onBlockedOverlayVisibilityChanged(true)
    }

    private fun hideBlockedOverlay() {
        blockedOverlay.visibility = View.GONE
        playbackWakeController.onBlockedOverlayVisibilityChanged(false)
    }

    private fun updateSettingsBadge() {
        settingsButton.text = if (hasUpdateAvailable) "Settings •" else "Settings"
    }

    private fun exitFullscreenVideo() {
        val view = customView ?: return
        fullscreenContainer.removeView(view)
        fullscreenContainer.visibility = View.GONE
        chromeContainer.visibility = View.VISIBLE
        customView = null
        customViewCallback?.onCustomViewHidden()
        customViewCallback = null
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        setImmersiveMode(false)
        playbackWakeController.onFullscreenChanged(false)
    }

    private fun setImmersiveMode(enabled: Boolean) {
        val controller = WindowCompat.getInsetsController(window, window.decorView)
        if (enabled) {
            controller.systemBarsBehavior =
                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            controller.hide(WindowInsetsCompat.Type.systemBars())
        } else {
            controller.show(WindowInsetsCompat.Type.systemBars())
        }
    }

    private fun showOnboardingCard() {
        config.markOnboardingSeen()
        MonochromeTokens.showMonochromeCard(
            context = this,
            title = "Welcome to FeurTube",
            body = "Home feed, Shorts, Related videos, Explore, Ads, and Autoplay are blocked by default so YouTube stays intentional.\n\nTap Settings in the top bar (or long-press the first bottom tab) to customize filters, set an Unlock timer, or enable Permanent lock.",
            primaryLabel = "Start watching",
            secondaryLabel = "Open settings",
            onPrimary = {},
            onSecondary = { openSettings() },
        )
    }

    private fun extractInitialUrl(intent: Intent?): String? {
        if (intent?.action != Intent.ACTION_VIEW) return null
        val data = intent.dataString ?: return null
        return data.takeIf { it.startsWith("http://") || it.startsWith("https://") }
    }

    private fun isGoogleAuthHost(host: String): Boolean =
        host == "accounts.google.com" ||
            host == "accounts.youtube.com" ||
            host == "myaccount.google.com" ||
            host == "consent.google.com" ||
            host == "consent.youtube.com" ||
            (host.endsWith(".google.com") && host.startsWith("accounts."))
}
