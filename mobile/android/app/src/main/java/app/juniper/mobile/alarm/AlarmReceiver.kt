package app.juniper.mobile.alarm

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.content.ContextCompat

/** The system alarm went off: ring (a foreground service) and set the next one. */
class AlarmReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    if (intent.action != AlarmScheduler.ACTION_FIRE) return
    val id = intent.getStringExtra(AlarmScheduler.EXTRA_ALARM_ID) ?: return
    AlarmStore.setActive(context, id)
    AlarmStore.markFiredOnce(context, id)
    ContextCompat.startForegroundService(
        context,
        Intent(context, AlarmService::class.java).putExtra(AlarmScheduler.EXTRA_ALARM_ID, id),
    )
    AlarmScheduler.reschedule(context)
  }
}

/** After a reboot, an app update or a clock/zone change the system alarm is gone: set it again. */
class BootReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    if (intent.action == null || intent.action == AlarmScheduler.ACTION_FIRE) return
    AlarmScheduler.reschedule(context)
  }
}
