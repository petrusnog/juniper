package app.juniper.mobile.alarm

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.tts.TextToSpeech
import androidx.core.app.NotificationCompat
import app.juniper.mobile.MainActivity
import java.util.Locale

/**
 * The ringing alarm (ADR-040, item 4). It starts the system alarm ringtone and the vibration at
 * once (an alarm never waits for the network or for the music app), and says the phrases of the
 * pack, one every few seconds, with the device voice. The screen opens through the notification's
 * full-screen intent; the app may replace the ringtone by the song and stops all of this when the
 * person presses the button.
 */
class AlarmService : Service() {

  private var player: MediaPlayer? = null
  private var tts: TextToSpeech? = null
  private var ttsReady = false
  private val handler = Handler(Looper.getMainLooper())
  private var phrases: List<String> = DEFAULT_PHRASES
  private var next = 0
  private var speaking = false
  private var ringingId: String? = null

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    when (intent?.action) {
      ACTION_STOP -> {
        stopEverything()
        return START_NOT_STICKY
      }
      ACTION_SILENCE -> {
        stopRingtone()
        return START_NOT_STICKY
      }
    }
    val id = intent?.getStringExtra(AlarmScheduler.EXTRA_ALARM_ID) ?: AlarmStore.active(this)
    if (id == null) {
      // started as a foreground service, so it must say so before it stops
      startForegroundWith("")
      stopEverything()
      return START_NOT_STICKY
    }
    startForegroundWith(id)
    if (ringingId == id) return START_NOT_STICKY // already ringing for this alarm
    ringingId = id
    handler.removeCallbacksAndMessages(null)
    phrases = packPhrases(id)
    startRingtone()
    startPhrases()
    handler.postDelayed({ stopEverything(keepActive = true) }, MAX_RING_MS)
    return START_NOT_STICKY
  }

  private fun packPhrases(id: String): List<String> {
    val array = AlarmStore.pack(this, id)?.optJSONArray("phrases") ?: return DEFAULT_PHRASES
    val found = (0 until array.length()).map { array.optString(it) }.filter { it.isNotBlank() }
    return if (found.size >= 3) found else DEFAULT_PHRASES
  }

  private fun startForegroundWith(id: String) {
    val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    manager.createNotificationChannel(
        NotificationChannel(CHANNEL_ID, "Despertador", NotificationManager.IMPORTANCE_HIGH).apply {
          setSound(null, null)
          enableVibration(false)
        })
    val open =
        PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java)
                .putExtra(AlarmScheduler.EXTRA_ALARM_ID, id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    val notification: Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle("Juniper")
            .setContentText("Hora de acordar")
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setContentIntent(open)
            .setFullScreenIntent(open, true)
            .build()
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      startForeground(
          NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
    } else {
      startForeground(NOTIFICATION_ID, notification)
    }
  }

  private fun startRingtone() {
    if (player != null) return
    try {
      val uri =
          RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
              ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
      player =
          MediaPlayer().apply {
            setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ALARM)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build())
            setDataSource(this@AlarmService, uri)
            isLooping = true
            setVolume(0.6f, 0.6f)
            prepare()
            start()
          }
    } catch (e: Exception) {
      player = null // the phrases and the vibration still wake the person
    }
    vibrate()
  }

  @Suppress("DEPRECATION")
  private fun vibrate() {
    val vibrator = getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator ?: return
    vibrator.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 600, 600), 0))
  }

  private fun stopRingtone() {
    player?.let {
      try {
        it.stop()
      } catch (e: IllegalStateException) {
        // already stopped
      }
      it.release()
    }
    player = null
    (getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator)?.cancel()
  }

  private fun startPhrases() {
    if (tts != null) return
    tts =
        TextToSpeech(this) { status ->
          ttsReady =
              status == TextToSpeech.SUCCESS &&
                  tts?.setLanguage(Locale("pt", "BR")).let {
                    it != TextToSpeech.LANG_MISSING_DATA && it != TextToSpeech.LANG_NOT_SUPPORTED
                  }
          if (ttsReady) {
            tts?.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ALARM)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build())
            speaking = true
            speakNext()
          }
        }
  }

  private fun speakNext() {
    if (!speaking || !ttsReady) return
    tts?.speak(phrases[next % phrases.size], TextToSpeech.QUEUE_ADD, null, "alarm-$next")
    next++
    handler.postDelayed({ speakNext() }, PHRASE_EVERY_MS)
  }

  private fun stopEverything(keepActive: Boolean = false) {
    speaking = false
    ringingId = null
    handler.removeCallbacksAndMessages(null)
    stopRingtone()
    tts?.stop()
    tts?.shutdown()
    tts = null
    if (!keepActive) AlarmStore.setActive(this, null)
    stopForeground(STOP_FOREGROUND_REMOVE)
    stopSelf()
  }

  override fun onDestroy() {
    speaking = false
    handler.removeCallbacksAndMessages(null)
    stopRingtone()
    tts?.shutdown()
    tts = null
    super.onDestroy()
  }

  companion object {
    const val CHANNEL_ID = "juniper_alarm"
    const val NOTIFICATION_ID = 4203
    const val ACTION_STOP = "app.juniper.mobile.ALARM_STOP"
    const val ACTION_SILENCE = "app.juniper.mobile.ALARM_SILENCE"
    const val PHRASE_EVERY_MS = 9000L
    const val MAX_RING_MS = 15 * 60 * 1000L

    /** The same fixed phrases the brain uses when its model is down. */
    val DEFAULT_PHRASES =
        listOf(
            "Bom dia! Hora de acordar.",
            "Acorda, o dia começou.",
            "Vamos, levanta daí!",
            "Ei, acorda! Vamos!",
            "Já é hora, vamos levantar!",
            "Chega de cama, vamos!",
        )

    fun command(context: Context, action: String) {
      context.startService(Intent(context, AlarmService::class.java).setAction(action))
    }
  }
}
