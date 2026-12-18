package app.juniper.mobile.alarm

import android.content.Context
import java.time.DayOfWeek
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import org.json.JSONArray
import org.json.JSONObject

/**
 * What the phone keeps for the alarm (ADR-040): the schedule the brain sent, the packs (music and
 * phrases) and which alarm is ringing. The brain is the source of truth; this is only the copy the
 * phone needs to ring with no network.
 */
object AlarmStore {
  private const val PREFS = "juniper_alarm"
  private const val SCHEDULE = "schedule"
  private const val ACTIVE = "active"
  private const val ACTIVE_AT = "active_at"
  private const val ACTIVE_MAX_MS = 30 * 60 * 1000L
  private const val PACK_PREFIX = "pack_"

  private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

  fun saveSchedule(context: Context, json: String) {
    prefs(context).edit().putString(SCHEDULE, json).apply()
  }

  fun schedule(context: Context): JSONObject? =
      try {
        prefs(context).getString(SCHEDULE, null)?.let { JSONObject(it) }
      } catch (e: Exception) {
        null
      }

  fun savePack(context: Context, json: String) {
    val id = JSONObject(json).optString("alarm_id")
    if (id.isNotEmpty()) prefs(context).edit().putString(PACK_PREFIX + id, json).apply()
  }

  /** The pack of that alarm, unless it is gone or past its `expires_at`. */
  fun pack(context: Context, alarmId: String): JSONObject? {
    val raw = prefs(context).getString(PACK_PREFIX + alarmId, null) ?: return null
    return try {
      val pack = JSONObject(raw)
      val expires = pack.optString("expires_at")
      if (expires.isNotEmpty() && OffsetDateTime.parse(expires).isBefore(OffsetDateTime.now())) {
        null
      } else {
        pack
      }
    } catch (e: Exception) {
      null
    }
  }

  fun setActive(context: Context, alarmId: String?) {
    val editor = prefs(context).edit()
    if (alarmId == null) {
      editor.remove(ACTIVE).remove(ACTIVE_AT)
    } else {
      editor.putString(ACTIVE, alarmId).putLong(ACTIVE_AT, System.currentTimeMillis())
    }
    editor.apply()
  }

  /** The alarm that is ringing. A mark older than [ACTIVE_MAX_MS] is a leftover and is dropped. */
  fun active(context: Context): String? {
    val id = prefs(context).getString(ACTIVE, null) ?: return null
    val since = prefs(context).getLong(ACTIVE_AT, 0L)
    if (System.currentTimeMillis() - since > ACTIVE_MAX_MS) {
      setActive(context, null)
      return null
    }
    return id
  }

  /** A one-time alarm that rang is off here too, so it does not ring again tomorrow if offline. */
  fun markFiredOnce(context: Context, alarmId: String) {
    val schedule = schedule(context) ?: return
    val alarms = schedule.optJSONArray("alarms") ?: return
    for (i in 0 until alarms.length()) {
      val alarm = alarms.getJSONObject(i)
      if (alarm.optString("id") == alarmId && (alarm.optJSONArray("days")?.length() ?: 0) == 0) {
        alarm.put("enabled", false)
      }
    }
    saveSchedule(context, schedule.toString())
  }
}

/** When the soonest enabled alarm rings next: the same rule the brain uses (Monday is 0). */
object NextFire {
  data class Next(val alarmId: String, val epochMillis: Long)

  fun next(schedule: JSONObject, now: ZonedDateTimeProvider = ZonedDateTimeProvider()): Next? {
    val zone =
        try {
          ZoneId.of(schedule.optString("timezone", ZoneId.systemDefault().id))
        } catch (e: Exception) {
          ZoneId.systemDefault() // a bad zone from the brain must not stop the alarm
        }
    val current = now.now(zone)
    val alarms = schedule.optJSONArray("alarms") ?: return null
    var best: Next? = null
    for (i in 0 until alarms.length()) {
      val alarm = alarms.optJSONObject(i) ?: continue
      val id = alarm.optString("id")
      if (id.isEmpty() || !alarm.optBoolean("enabled", true)) continue
      val moment = firstAfter(alarm, current) ?: continue
      val millis = moment.toInstant().toEpochMilli()
      if (best == null || millis < best.epochMillis) best = Next(id, millis)
    }
    return best
  }

  private fun firstAfter(alarm: JSONObject, now: ZonedDateTime): ZonedDateTime? {
    val parts = alarm.optString("time").split(":")
    if (parts.size != 2) return null
    val hour = parts[0].toIntOrNull() ?: return null
    val minute = parts[1].toIntOrNull() ?: return null
    val days = alarm.optJSONArray("days") ?: JSONArray()
    val wanted = HashSet<Int>()
    for (i in 0 until days.length()) wanted.add(days.optInt(i, -1))
    for (offset in 0..7) {
      val candidate =
          now.toLocalDate().plusDays(offset.toLong()).atTime(hour, minute).atZone(now.zone)
      val weekday = candidate.dayOfWeek.value - DayOfWeek.MONDAY.value
      if (candidate.isAfter(now) && (wanted.isEmpty() || wanted.contains(weekday))) return candidate
    }
    return null
  }
}

/** The clock, replaceable in a test. */
class ZonedDateTimeProvider {
  fun now(zone: ZoneId): ZonedDateTime = ZonedDateTime.now(zone)
}
