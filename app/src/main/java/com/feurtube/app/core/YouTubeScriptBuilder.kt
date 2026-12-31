package com.feurtube.app.core

/**
 * Builds the runtime CSS + JavaScript payload injected into m.youtube.com.
 *
 * Designed to be idempotent so it can be re-applied cleanly whenever the user
 * toggles settings or starts/pauses an Unlock Timer session.
 */
object YouTubeScriptBuilder {

    fun buildInjectionScript(
        effectiveBlocked: Set<Surface>,
        forcePureDark: Boolean,
        backgroundPlayback: Boolean,
        shortsBehavior: ShortsBehavior,
    ): String {
        val css = buildCss(effectiveBlocked, forcePureDark)
        val escapedCss = css
            .replace("\\", "\\\\")
            .replace("`", "\\`")
            .replace("\$", "\\\$")

        val blockHome = Surface.HOME_FEED in effectiveBlocked
        val blockShorts = Surface.SHORTS in effectiveBlocked
        val blockRelated = Surface.RELATED_VIDEOS in effectiveBlocked
        val blockAds = Surface.ADS in effectiveBlocked
        val blockAutoplay = Surface.AUTOPLAY_ENDSCREEN in effectiveBlocked
        val redirectShortsToVideo = blockShorts && shortsBehavior == ShortsBehavior.OPEN_AS_VIDEO

        return """
            (function() {
              const STYLE_ID = 'feurtube-injected-style';
              let styleEl = document.getElementById(STYLE_ID);
              if (!styleEl) {
                styleEl = document.createElement('style');
                styleEl.id = STYLE_ID;
                (document.head || document.documentElement).appendChild(styleEl);
              }
              styleEl.textContent = `$escapedCss`;

              window.__feurtubeCfg = {
                blockHome: $blockHome,
                blockShorts: $blockShorts,
                redirectShortsToVideo: $redirectShortsToVideo,
                blockRelated: $blockRelated,
                blockAds: $blockAds,
                blockAutoplay: $blockAutoplay,
                backgroundPlayback: $backgroundPlayback,
                forcePureDark: $forcePureDark
              };

              if (window.__feurtubeInstalled) {
                if (typeof window.__feurtubeSweep === 'function') {
                  window.__feurtubeSweep();
                }
                if (typeof window.__feurtubeSyncPlayback === 'function') {
                  window.__feurtubeSyncPlayback(true);
                }
                return;
              }
              window.__feurtubeInstalled = true;

              // Keep audio playing in background when enabled.
              try {
                const origHiddenDesc = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden');
                const origVisDesc = Object.getOwnPropertyDescriptor(Document.prototype, 'visibilityState');
                Object.defineProperty(document, 'hidden', {
                  configurable: true,
                  get: function() {
                    if (window.__feurtubeCfg.backgroundPlayback) return false;
                    return origHiddenDesc && origHiddenDesc.get ? origHiddenDesc.get.call(document) : false;
                  }
                });
                Object.defineProperty(document, 'visibilityState', {
                  configurable: true,
                  get: function() {
                    if (window.__feurtubeCfg.backgroundPlayback) return 'visible';
                    return origVisDesc && origVisDesc.get ? origVisDesc.get.call(document) : 'visible';
                  }
                });
                document.addEventListener('visibilitychange', function(e) {
                  if (window.__feurtubeCfg.backgroundPlayback) {
                    e.stopImmediatePropagation();
                  }
                }, true);
                document.addEventListener('webkitvisibilitychange', function(e) {
                  if (window.__feurtubeCfg.backgroundPlayback) {
                    e.stopImmediatePropagation();
                  }
                }, true);
                document.addEventListener('pagehide', function(e) {
                  if (window.__feurtubeCfg.backgroundPlayback) {
                    e.stopImmediatePropagation();
                  }
                }, true);
                document.addEventListener('blur', function(e) {
                  if (window.__feurtubeCfg.backgroundPlayback) {
                    e.stopImmediatePropagation();
                  }
                }, true);
                document.addEventListener('freeze', function(e) {
                  if (window.__feurtubeCfg.backgroundPlayback) {
                    e.stopImmediatePropagation();
                  }
                }, true);
              } catch (_) {}

              function notifyBridge() {
                try {
                  if (window.FeurTubeBridge && typeof window.FeurTubeBridge.onUrlChanged === 'function') {
                    window.FeurTubeBridge.onUrlChanged(location.href);
                  }
                } catch (_) {}
              }

              let lastReportedPlaying = null;

              function isAnyVideoPlaying() {
                const videos = document.querySelectorAll('video');
                for (const v of videos) {
                  if (!v.paused && !v.ended && !v.error && v.readyState > 0) {
                    return true;
                  }
                }
                return false;
              }

              function syncPlaybackState(force) {
                try {
                  const playing = isAnyVideoPlaying();
                  if (force || playing !== lastReportedPlaying) {
                    lastReportedPlaying = playing;
                    if (window.FeurTubeBridge && typeof window.FeurTubeBridge.onPlaybackStateChanged === 'function') {
                      window.FeurTubeBridge.onPlaybackStateChanged(playing);
                    }
                  }
                } catch (_) {}
              }

              window.__feurtubeSyncPlayback = syncPlaybackState;

              let userPausedByMediaSession = false;
              let backgroundTransitioning = false;
              let autoResumeAttempts = 0;
              const MAX_AUTO_RESUME_ATTEMPTS = 3;
              let lastUserInteractionAt = 0;

              window.__feurtubeNotifyBackgroundTransition = function(enteringBackground) {
                backgroundTransitioning = enteringBackground;
                if (enteringBackground) {
                  autoResumeAttempts = 0;
                }
              };

              window.__feurtubeMediaAction = function(action) {
                if (action === 'pause') {
                  userPausedByMediaSession = true;
                  const videos = document.querySelectorAll('video');
                  for (const v of videos) {
                    if (!v.paused) v.pause();
                  }
                } else if (action === 'play') {
                  userPausedByMediaSession = false;
                  const videos = document.querySelectorAll('video');
                  for (const v of videos) {
                    v.play().catch(() => {});
                  }
                }
              };

              function markUserInteraction() {
                lastUserInteractionAt = Date.now();
                userPausedByMediaSession = false;
              }
              ['pointerdown', 'touchstart', 'click', 'keydown'].forEach(function(evt) {
                document.addEventListener(evt, markUserInteraction, true);
              });

              function attemptAutoResume(video) {
                if (!window.__feurtubeCfg.backgroundPlayback) return;
                if (userPausedByMediaSession) return;
                if (video.ended) return;
                if (!video.paused) return;
                if (autoResumeAttempts >= MAX_AUTO_RESUME_ATTEMPTS) return;
                autoResumeAttempts++;
                setTimeout(function() {
                  if (!userPausedByMediaSession && !video.ended && video.paused && window.__feurtubeCfg.backgroundPlayback) {
                    video.play().catch(function() {});
                  }
                }, 150);
              }

              document.addEventListener('pause', function(e) {
                if (e.target && String(e.target.tagName || '').toUpperCase() === 'VIDEO') {
                  const video = e.target;
                  if (video.ended) return;
                  if (userPausedByMediaSession) return;
                  if (!backgroundTransitioning && (Date.now() - lastUserInteractionAt < 1200)) return;
                  if (backgroundTransitioning) {
                    attemptAutoResume(video);
                  }
                }
              }, true);

              function handleAds() {
                if (!window.__feurtubeCfg.blockAds) return;
                const player = document.querySelector('.html5-video-player');
                const video = document.querySelector('video');
                if (player && player.classList.contains('ad-showing') && video) {
                  if (isFinite(video.duration) && video.duration > 0) {
                    video.currentTime = video.duration;
                  }
                  video.muted = true;
                }
                const skipSelectors = [
                  '.ytp-ad-skip-button',
                  '.ytp-ad-skip-button-modern',
                  '.ytp-skip-ad-button',
                  'button.ytp-ad-skip-button-modern'
                ];
                for (const sel of skipSelectors) {
                  const btn = document.querySelector(sel);
                  if (btn) btn.click();
                }
              }

              function handleAutoplay() {
                if (!window.__feurtubeCfg.blockAutoplay) return;
                const toggle = document.querySelector('button[aria-label*="Autoplay"][aria-pressed="true"], .ytm-autonav-toggle-button-container[aria-pressed="true"]');
                if (toggle) toggle.click();
              }

              function handleShortsLinks() {
                if (!window.__feurtubeCfg.blockShorts) return;
                if (location.pathname.startsWith('/shorts/')) {
                  const id = location.pathname.replace('/shorts/', '').split('/')[0];
                  if (window.__feurtubeCfg.redirectShortsToVideo && id) {
                    location.replace('https://m.youtube.com/watch?v=' + encodeURIComponent(id));
                  } else if (window.FeurTubeBridge && window.FeurTubeBridge.onSurfaceBlocked) {
                    window.FeurTubeBridge.onSurfaceBlocked('shorts');
                  }
                }
              }

              function handleHomeSurface() {
                if (!window.__feurtubeCfg.blockHome) return;
                if (location.pathname === '/' && !location.search.includes('v=') && !location.search.includes('search_query=')) {
                  if (window.FeurTubeBridge && window.FeurTubeBridge.onSurfaceBlocked) {
                    window.FeurTubeBridge.onSurfaceBlocked('home_feed');
                  }
                }
              }

              function hideOpenAppPrompts() {
                const openAppPhrases = [
                  'open app',
                  'open in app',
                  'open in youtube',
                  'use app',
                  'get app',
                  'get the app',
                  'get youtube app',
                  'switch to the youtube app',
                  'buka di apl',
                  'buka di aplikasi',
                  'buka apl',
                  'buka aplikasi',
                  'buka di youtube',
                  'gunakan aplikasi',
                  'gunakan apl',
                  'dapatkan aplikasi',
                  'ouvrir dans l\'appli',
                  'ouvrir l\'appli',
                  'abrir en la app',
                  'abrir app',
                  'app öffnen'
                ];
                const selector = 'a, button, ytm-button-renderer, button-view-model, yt-button-view-model, ytm-open-app-button';
                const nodes = document.querySelectorAll(selector);
                for (const el of nodes) {
                  if (el.getAttribute('data-feurtube-hidden') === '1') continue;
                  const href = (el.getAttribute('href') || '').toLowerCase();
                  const isAppHref = href.startsWith('intent://') ||
                    href.startsWith('market://') ||
                    href.startsWith('vnd.youtube:') ||
                    href.includes('play.google.com') ||
                    href.includes('app_install') ||
                    href.includes('open_app');

                  let isAppLabel = false;
                  if (!isAppHref) {
                    const text = (el.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase();
                    const aria = (el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().toLowerCase();
                    isAppLabel = (text.length > 0 && text.length <= 40 && openAppPhrases.some(p => text === p || text.includes(p))) ||
                      (aria.length > 0 && aria.length <= 48 && openAppPhrases.some(p => aria === p || aria.includes(p)));
                  }

                  if (isAppHref || isAppLabel) {
                    const target = el.closest('ytm-open-app-button, ytm-button-renderer, button-view-model, yt-button-view-model, .open-app-button, .mobile-topbar-header-endpoint') || el;
                    target.setAttribute('data-feurtube-hidden', '1');
                    target.style.setProperty('display', 'none', 'important');
                  }
                }
              }

              window.__feurtubeSweep = function() {
                notifyBridge();
                hideOpenAppPrompts();
                handleAds();
                handleAutoplay();
                handleShortsLinks();
                handleHomeSurface();
                syncPlaybackState(false);
              };

              const playbackEvents = ['play', 'playing', 'pause', 'ended', 'emptied', 'error', 'abort', 'timeupdate'];
              for (const evt of playbackEvents) {
                document.addEventListener(evt, function(e) {
                  if (e && e.target && String(e.target.tagName || '').toUpperCase() === 'VIDEO') {
                    syncPlaybackState(false);
                  }
                }, true);
              }

              // Intercept SPA history changes so blocking applies instantly on soft navigations.
              const origPushState = history.pushState;
              history.pushState = function() {
                const res = origPushState.apply(this, arguments);
                setTimeout(window.__feurtubeSweep, 0);
                return res;
              };
              const origReplaceState = history.replaceState;
              history.replaceState = function() {
                const res = origReplaceState.apply(this, arguments);
                setTimeout(window.__feurtubeSweep, 0);
                return res;
              };
              window.addEventListener('popstate', window.__feurtubeSweep);
              window.addEventListener('yt-navigate-finish', window.__feurtubeSweep);

              const observer = new MutationObserver(function() {
                hideOpenAppPrompts();
                handleAds();
                handleAutoplay();
                syncPlaybackState(false);
              });
              observer.observe(document.documentElement, { childList: true, subtree: true });
              setInterval(function() {
                hideOpenAppPrompts();
                handleAds();
                syncPlaybackState(false);
              }, 800);

              window.__feurtubeSweep();
            })();
        """.trimIndent()
    }

    internal fun buildCss(effectiveBlocked: Set<Surface>, forcePureDark: Boolean): String {
        val sb = StringBuilder()

        // Always hide YouTube's built-in mobile bottom pivot bar (replaced by FeurTube's native bar)
        // and "Open in YouTube app" / "Buka di apl" upsells.
        sb.appendLine(
            """
            [data-feurtube-hidden="1"],
            ytm-pivot-bar-renderer,
            .mobile-topbar-header-endpoint[href*="play.google.com"],
            .mobile-topbar-header-endpoint[href^="intent://"],
            a[href^="intent://"],
            a[href*="play.google.com"],
            a[href*="app_install"],
            ytm-mealbar-promo-renderer,
            ytm-statement-banner-renderer,
            ytm-upsell-dialog-renderer,
            ytm-app-promo-banner-renderer,
            ytm-banner-promo-renderer,
            ytm-interstitial-promo-renderer,
            .open-app-button,
            ytm-open-app-button {
              display: none !important;
            }
            """.trimIndent()
        )

        if (forcePureDark) {
            sb.appendLine(
                """
                html, body, ytm-app, ytm-mobile-topbar-renderer, .mobile-topbar-header {
                  background-color: #0E0E0E !important;
                  color: #F4F4F4 !important;
                  color-scheme: dark !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.HOME_FEED in effectiveBlocked) {
            sb.appendLine(
                """
                ytm-browse[page-subtype="home"] ytm-rich-grid-renderer,
                ytm-browse[page-subtype="home"] ytm-feed-filter-chip-bar-renderer,
                ytm-browse[page-subtype="home"] ytm-section-list-renderer {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.SHORTS in effectiveBlocked) {
            sb.appendLine(
                """
                ytm-reel-shelf-renderer,
                ytm-rich-section-renderer:has(ytm-reel-shelf-renderer),
                ytm-video-with-context-renderer:has(a[href^="/shorts/"]),
                ytm-compact-video-renderer:has(a[href^="/shorts/"]),
                a[href^="/shorts"],
                [tab-title="Shorts"] {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.RELATED_VIDEOS in effectiveBlocked) {
            sb.appendLine(
                """
                ytm-item-section-renderer[section-identifier="related-items"],
                ytm-watch-next-secondary-results-renderer,
                ytm-single-column-watch-next-results-renderer ytm-item-section-renderer[section-identifier="related-items"],
                #related {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.EXPLORE in effectiveBlocked) {
            sb.appendLine(
                """
                a[href^="/feed/explore"],
                a[href^="/feed/trending"],
                a[href^="/gaming"],
                a[href^="/playables"] {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.ADS in effectiveBlocked) {
            sb.appendLine(
                """
                ytm-promoted-sparkles-web-renderer,
                ytm-promoted-video-renderer,
                ytm-ad-slot-renderer,
                ytm-in-feed-ad-layout-renderer,
                ytm-companion-slot,
                .ad-container,
                .ytp-ad-overlay-container,
                .ytp-ad-text-overlay {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.AUTOPLAY_ENDSCREEN in effectiveBlocked) {
            sb.appendLine(
                """
                .ytp-endscreen-content,
                .ytp-ce-element,
                .ytp-autonav-endscreen-upnext-container,
                .ytm-autonav-toggle-button-container {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        if (Surface.COMMENTS in effectiveBlocked) {
            sb.appendLine(
                """
                ytm-comment-section-renderer,
                ytm-comments-entry-point-header-renderer,
                ytm-item-section-renderer[section-identifier="comment-item-section"],
                ytm-live-chat-frame,
                #comments {
                  display: none !important;
                }
                """.trimIndent()
            )
        }

        return sb.toString()
    }
}
