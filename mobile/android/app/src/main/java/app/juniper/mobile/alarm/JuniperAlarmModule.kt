package app.juniper.mobile.alarm

import android.Manifest
import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Geocoder
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.view.WindowManager
import androidx.core.content.ContextCompat
import app.juniper.mobile.MainActivity
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import java.util.Locale
import kotlin.math.round
import org.json.JSONObject

/**
 * The bridge of the alarm (ADR-040): the app hands over the brain's schedule and packs and asks
 * what is ringing; this module does the Android part (system alarm, service, location).
 */
class JuniperAlarmModule(private val reactContext: ReactApplicationContext) :
    ReactContextBaseJavaModule(reactContext) {

  override fun getName(): String = "JuniperAlarm"

  @ReactMethod
  fun setSchedule(json: String, promise: Promise) {
    try {
      AlarmStore.saveSchedule(reactContext, json)
      AlarmScheduler.reschedule(reactContext)
      promise.resolve(null)
    } catch (e: Exception) {
      promise.reject("alarm_schedule_failed", e.message ?: "alarm_schedule_failed")
    }
  }

  @ReactMethod
  fun storePack(json: String, promise: Promise) {
    try {
      AlarmStore.savePack(reactContext, json)
      promise.resolve(null)
    } catch (e: Exception) {
      promise.reject("alarm_pack_failed", e.message ?: "alarm_pack_failed")
    }
  }

  /** `{alarmId, trackUrl?, trackTitle?}` as JSON text, or null when nothing is ringing. */
  @ReactMethod
  fun active(promise: Promise) {
    val id = AlarmStore.active(reactContext)
    if (id == null) {
      promise.resolve(null)
      return
    }
    val result = JSONObject().put("alarmId", id)
    AlarmStore.pack(reactContext, id)?.optJSONObject("track")?.let {
      result.put("trackUrl", it.optString("url"))
      result.put("trackTitle", it.optString("title"))
    }
    promise.resolve(result.toString())
  }

  @ReactMethod
  fun silence(promise: Promise) {
    AlarmService.command(reactContext, AlarmService.ACTION_SILENCE)
    promise.resolve(null)
  }

  @ReactMethod
  fun dismiss(promise: Promise) {
    AlarmStore.setActive(reactContext, null)
    AlarmService.command(reactContext, AlarmService.ACTION_STOP)
    promise.resolve(null)
  }

  /** Puts the alarm screen back in front of the music app (best effort: it needs the overlay). */
  @ReactMethod
  fun bringToFront(promise: Promise) {
    try {
      reactContext.startActivity(
          Intent(reactContext, MainActivity::class.java)
              .addFlags(
                  Intent.FLAG_ACTIVITY_NEW_TASK or
                      Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or
                      Intent.FLAG_ACTIVITY_SINGLE_TOP))
    } catch (e: Exception) {
      // the screen stays behind; the person still hears the alarm
    }
    promise.resolve(null)
  }

  /**
   * The morning block was closed: the screen stops showing over the lock screen and staying on,
   * and, if the phone is locked, the rest of the app asks for the unlock first.
   */
  @ReactMethod
  fun release(promise: Promise) {
    val activity = reactContext.currentActivity
    activity?.runOnUiThread {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
        activity.setShowWhenLocked(false)
        activity.setTurnScreenOn(false)
      }
      @Suppress("DEPRECATION")
      activity.window.clearFlags(
          WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON or
              WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
              WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
      val keyguard = activity.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
      if (keyguard.isKeyguardLocked) keyguard.requestDismissKeyguard(activity, null)
    }
    promise.resolve(null)
  }

  /** The coarse position `{city?, latitude, longitude}` as JSON text, or null. */
  @ReactMethod
  fun location(promise: Promise) {
    try {
      if (ContextCompat.checkSelfPermission(reactContext, Manifest.permission.ACCESS_COARSE_LOCATION) !=
          PackageManager.PERMISSION_GRANTED) {
        promise.resolve(null)
        return
      }
      val manager = reactContext.getSystemService(Context.LOCATION_SERVICE) as LocationManager
      var best: Location? = null
      for (provider in listOf(LocationManager.NETWORK_PROVIDER, LocationManager.PASSIVE_PROVIDER)) {
        val found =
            try {
              manager.getLastKnownLocation(provider)
            } catch (e: SecurityException) {
              null
            }
        if (found != null && (best == null || found.time > best.time)) best = found
      }
      val where = best
      if (where == null) {
        promise.resolve(null)
        return
      }
      val latitude = round(where.latitude * 100) / 100
      val longitude = round(where.longitude * 100) / 100
      val result = JSONObject().put("latitude", latitude).put("longitude", longitude)
      cityOf(latitude, longitude)?.let { result.put("city", it) }
      promise.resolve(result.toString())
    } catch (e: Exception) {
      promise.resolve(null)
    }
  }

  @Suppress("DEPRECATION")
  private fun cityOf(latitude: Double, longitude: Double): String? =
      try {
        if (!Geocoder.isPresent()) {
          null
        } else {
          val found =
              Geocoder(reactContext, Locale("pt", "BR")).getFromLocation(latitude, longitude, 1)
          found?.firstOrNull()?.let { it.locality ?: it.subAdminArea }
        }
      } catch (e: Exception) {
        null // no network for the geocoder: the brain still gets the point
      }
}
