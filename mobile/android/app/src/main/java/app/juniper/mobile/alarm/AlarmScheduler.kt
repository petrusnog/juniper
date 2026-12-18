package app.juniper.mobile.alarm

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent

/**
 * Keeps one system alarm: the soonest one of the schedule. `setAlarmClock` is what clock apps use:
 * it wakes the phone on time even in Doze and needs no special permission.
 */
object AlarmScheduler {
  const val ACTION_FIRE = "app.juniper.mobile.ALARM_FIRE"
  const val EXTRA_ALARM_ID = "juniper_alarm_id"
  private const val REQUEST_CODE = 7001

  private fun fireIntent(context: Context, alarmId: String?, flags: Int): PendingIntent? {
    val intent =
        Intent(context, AlarmReceiver::class.java).setAction(ACTION_FIRE).apply {
          if (alarmId != null) putExtra(EXTRA_ALARM_ID, alarmId)
        }
    return PendingIntent.getBroadcast(context, REQUEST_CODE, intent, flags or PendingIntent.FLAG_IMMUTABLE)
  }

  /** Reads the stored schedule and sets (or cancels) the system alarm. Safe to call any time. */
  fun reschedule(context: Context) {
    try {
      rescheduleUnsafe(context)
    } catch (e: Exception) {
      // a bad schedule must not crash a receiver (the next sync from the brain fixes it)
    }
  }

  private fun rescheduleUnsafe(context: Context) {
    val manager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    val next = AlarmStore.schedule(context)?.let { NextFire.next(it) }
    if (next == null) {
      fireIntent(context, null, PendingIntent.FLAG_NO_CREATE)?.let {
        manager.cancel(it)
        it.cancel()
      }
      return
    }
    val operation = fireIntent(context, next.alarmId, PendingIntent.FLAG_UPDATE_CURRENT) ?: return
    val show =
        PendingIntent.getActivity(
            context,
            REQUEST_CODE,
            Intent(context, app.juniper.mobile.MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    manager.setAlarmClock(AlarmManager.AlarmClockInfo(next.epochMillis, show), operation)
  }
}
