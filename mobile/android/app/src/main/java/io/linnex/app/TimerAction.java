package io.linnex.app;

import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.service.notification.StatusBarNotification;

import androidx.core.app.NotificationCompat;

import java.util.Map;
import java.util.UUID;

/** Make the existing countdown persistent. No network, session, or second banner. */
public final class TimerAction extends BroadcastReceiver {
    private static final String TRACKING = "linnex.tracking";
    private static final String OPEN_TRACK = "linnex.openTrack";
    private static final String THREAD = "linnex.thread";
    private static final String VERSION = "linnex.version";

    static PendingIntent intent(Context context, String event, long end, boolean stop) {
        Intent intent = new Intent(context, TimerAction.class)
            .setAction(context.getPackageName() + (stop ? ".stop." : ".track.") + event + "." + end)
            .putExtra("event_id", event).putExtra("deadline", end).putExtra("stop", stop);
        return PendingIntent.getBroadcast(context, 0, intent,
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private static Notification find(NotificationManager manager, String event) {
        for (StatusBarNotification item : manager.getActiveNotifications()) {
            if (event.equals(item.getTag()) && item.getId() == 0) return item.getNotification();
        }
        return null;
    }

    static PendingIntent openAndTrack(Context context, Intent open, NotificationCompat.Builder notice) {
        // MainActivity is exported. Only the currently displayed invitation can start its timer.
        String action = context.getPackageName() + ".openTrack." + UUID.randomUUID();
        notice.getExtras().putString(OPEN_TRACK, action);
        return PendingIntent.getActivity(context, 0, new Intent(open).setAction(action), PendingIntent.FLAG_IMMUTABLE);
    }

    static void onOpened(Context context, String event, String action, boolean ordinary) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        Notification current = find(manager, event);
        if (current == null || current.extras.getBoolean(TRACKING)) return;
        if (ordinary) {
            manager.cancel(event, 0);
        } else if (action.equals(current.extras.getString(OPEN_TRACK))) {
            pin(context, manager, event, current, current.when);
        }
    }

    static boolean apply(Context context, NotificationManager manager, Map<String, String> data,
                         NotificationCompat.Builder notice, long end) {
        String thread = data.get("timer_thread");
        String raw = data.get("timer_version");
        if (thread == null && raw == null && !data.containsKey("timer_end")) {
            String event = data.get("event_id");
            Notification current = event != null && end > 0 ? find(manager, event) : null;
            return current != null && current.when == end && current.extras.getBoolean(TRACKING);
        }
        if (thread == null || !thread.matches("[0-9a-f]{64}") ||
            raw == null || !raw.matches("0|[1-9][0-9]{0,17}")) return true;
        long version = Long.parseLong(raw);
        boolean ending = "1".equals(data.get("timer_end"));
        if (ending != data.containsKey("timer_end") || ending != ((version & 1) != 0) ||
            ending != (end == 0) || ending == data.containsKey("countdown")) return true;
        if (!TimerVersions.accept(context, thread, version)) return true;
        notice.getExtras().putString(THREAD, thread);
        notice.getExtras().putLong(VERSION, version);
        for (StatusBarNotification item : manager.getActiveNotifications()) {
            Notification current = item.getNotification();
            if (item.getId() != 0 || !thread.equals(current.extras.getString(THREAD))) continue;
            if (current.extras.getLong(VERSION) >= version) return true;
            if (!current.extras.getBoolean(TRACKING)) {
                // Replace the obsolete invitation, including its old action and deadline.
                manager.cancel(item.getTag(), 0);
                return false;
            }
            if (ending) {
                manager.cancel(item.getTag(), 0);
            } else if (end > System.currentTimeMillis() && end - System.currentTimeMillis() <= 8 * 3600_000L) {
                // Keep the system tag and tracking state, but use the current text and destination.
                notice.setUsesChronometer(true).setChronometerCountDown(true);
                pin(context, manager, item.getTag(), notice.build(), end);
            } else {
                return false;
            }
            return true;
        }
        return false;
    }

    @Override public void onReceive(Context context, Intent intent) {
        String event = intent.getStringExtra("event_id");
        long end = intent.getLongExtra("deadline", 0);
        long left = end - System.currentTimeMillis();
        if (event == null || left <= 0) return;
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        Notification current = find(manager, event);
        if (current == null || current.when != end) return;
        boolean stop = intent.getBooleanExtra("stop", false);
        if (current.extras.getBoolean(TRACKING) != stop) return;
        if (stop) {
            manager.cancel(event, 0);
            return;
        }
        pin(context, manager, event, current, end);
    }

    private static void pin(Context context, NotificationManager manager, String event, Notification current,
                            long end) {
        long left = end - System.currentTimeMillis();
        if (left <= 0) return;
        Notification.Action finish = new Notification.Action.Builder(null, context.getString(R.string.push_stop),
            intent(context, event, end, true)).build();
        Notification.Builder pinned = Notification.Builder.recoverBuilder(context, current)
            .setOnlyAlertOnce(true).setOngoing(true).setAutoCancel(false).setWhen(end)
            .setActions(finish);
        pinned.getExtras().remove(OPEN_TRACK);
        pinned.getExtras().putBoolean(TRACKING, true);
        if (android.os.Build.VERSION.SDK_INT >= 26) pinned.setTimeoutAfter(left);
        manager.notify(event, 0, pinned.build());
    }
}
