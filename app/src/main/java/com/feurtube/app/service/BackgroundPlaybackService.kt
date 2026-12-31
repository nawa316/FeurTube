package com.feurtube.app.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * Foreground service that keeps FeurTube's WebView process alive during
 * background playback when the screen is turned off.
 *
 * Uses the mediaPlayback foreground service type and a CPU-only PARTIAL_WAKE_LOCK
 * to continue audio while the screen is off. Media controls are exposed via
 * framework MediaSession/Notification actions.
 */
class BackgroundPlaybackService : Service() {

    companion object {
        private const val CHANNEL_ID = "feurtube_playback"
        private const val NOTIFICATION_ID = 1
        private const val WAKE_LOCK_TIMEOUT_MS = 4 * 60 * 60 * 1000L // 4 hours
        private const val ACTION_PLAY = "com.feurtube.app.action.PLAY"
        private const val ACTION_PAUSE = "com.feurtube.app.action.PAUSE"
        private const val ACTION_STOP = "com.feurtube.app.action.STOP"

        @Volatile
        var onMediaAction: ((String) -> Unit)? = null

        fun start(context: Context) {
            val intent = Intent(context, BackgroundPlaybackService::class.java)
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(intent)
                } else {
                    context.startService(intent)
                }
            } catch (_: SecurityException) {
                // Ignore: POST_NOTIFICATIONS denied or background restrictions
            } catch (_: IllegalStateException) {
                // ForegroundServiceStartNotAllowedException etc.
            }
        }

        fun stop(context: Context) {
            try {
                context.stopService(Intent(context, BackgroundPlaybackService::class.java))
            } catch (_: Exception) {
                // Ignore
            }
        }
    }

    private var wakeLock: PowerManager.WakeLock? = null
    private var mediaSession: MediaSession? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        setupMediaSession()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_PLAY -> {
                onMediaAction?.invoke("play")
                return START_NOT_STICKY
            }
            ACTION_PAUSE -> {
                onMediaAction?.invoke("pause")
                return START_NOT_STICKY
            }
            ACTION_STOP -> {
                stopSelf()
                return START_NOT_STICKY
            }
        }

        val notification = buildNotification()
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (_: SecurityException) {
            // Notification permission denied; service may still run in background
        } catch (_: IllegalStateException) {
            // ForegroundServiceStartNotAllowedException
        }

        acquireWakeLock()
        return START_NOT_STICKY
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        stopSelf()
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        releaseWakeLock()
        mediaSession?.setActive(false)
        mediaSession?.release()
        mediaSession = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    private fun setupMediaSession() {
        mediaSession = MediaSession(this, "FeurTubePlayback").apply {
            setCallback(object : MediaSession.Callback() {
                override fun onPlay() {
                    onMediaAction?.invoke("play")
                }
                override fun onPause() {
                    onMediaAction?.invoke("pause")
                }
                override fun onStop() {
                    stopSelf()
                }
            })
            isActive = true
        }
    }

    private fun buildNotification(): Notification {
        val contentIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, com.feurtube.app.MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val playIntent = PendingIntent.getService(
            this,
            1,
            Intent(this, BackgroundPlaybackService::class.java).setAction(ACTION_PLAY),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val pauseIntent = PendingIntent.getService(
            this,
            2,
            Intent(this, BackgroundPlaybackService::class.java).setAction(ACTION_PAUSE),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val stopIntent = PendingIntent.getService(
            this,
            3,
            Intent(this, BackgroundPlaybackService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val builder = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setContentTitle("FeurTube")
            .setContentText("Memutar video di latar belakang")
            .setContentIntent(contentIntent)
            .setOngoing(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .addAction(Notification.Action.Builder(android.R.drawable.ic_media_play, "Play", playIntent).build())
            .addAction(Notification.Action.Builder(android.R.drawable.ic_media_pause, "Pause", pauseIntent).build())
            .addAction(Notification.Action.Builder(android.R.drawable.ic_menu_close_clear_cancel, "Stop", stopIntent).build())

        mediaSession?.let { session ->
            builder.setStyle(
                Notification.MediaStyle()
                    .setMediaSession(session.sessionToken)
                    .setShowActionsInCompactView(0, 1, 2)
            )
        }

        return builder.build()
    }

    private fun acquireWakeLock() {
        releaseWakeLock()
        val powerManager = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = powerManager.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "FeurTube::BackgroundPlaybackWakeLock"
        ).apply {
            setReferenceCounted(false)
            acquire(WAKE_LOCK_TIMEOUT_MS)
        }
    }

    private fun releaseWakeLock() {
        wakeLock?.let { lock ->
            if (lock.isHeld) {
                lock.release()
            }
        }
        wakeLock = null
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "Background playback",
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = "Menjaga pemutaran video tetap berjalan saat layar mati"
            }
            val manager = getSystemService(NotificationManager::class.java)
            manager?.createNotificationChannel(channel)
        }
    }
}
