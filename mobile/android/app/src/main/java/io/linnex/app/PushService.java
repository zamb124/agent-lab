package io.linnex.app;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Build;

import androidx.annotation.NonNull;
import androidx.core.app.NotificationCompat;

import com.capacitorjs.plugins.pushnotifications.MessagingService;
import com.google.firebase.messaging.RemoteMessage;

import java.util.Map;

/** Only data-only rich messages need a native renderer. Capacitor owns tokens and taps. */
public final class PushService extends MessagingService {
    private static final String CHANNEL = "updates";

    private static String openAction(Context context, String event) {
        return context.getPackageName() + ".open." + event;
    }

    static void onOpened(Context context, Intent intent) {
        // Android auto-cancels a content tap, but not the explicit action button.
        String event = intent.getStringExtra("event_id");
        String action = intent.getAction();
        if (event != null && action != null) {
            TimerAction.onOpened(context, event, action, openAction(context, event).equals(action));
        }
    }

    @Override public void onMessageReceived(@NonNull RemoteMessage message) {
        Map<String, String> data = message.getData();
        String event = data.get("event_id");
        if (message.getNotification() != null || event == null || !data.containsKey("title")) {
            super.onMessageReceived(message);
            return;
        }
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (!manager.areNotificationsEnabled()) return;
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(new NotificationChannel(
                CHANNEL, getString(R.string.push_channel), NotificationManager.IMPORTANCE_HIGH));
        }
        Intent intent = new Intent(this, MainActivity.class)
            .setAction(openAction(this, event))
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra("google.message_id", message.getMessageId());
        for (String key : new String[]{"event_id", "company_id", "recipient_id", "url"}) {
            intent.putExtra(key, data.get(key));
        }
        PendingIntent open = PendingIntent.getActivity(this, 0, intent,
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        NotificationCompat.Builder notice = new NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_push).setColor(0xff4964e8)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setAutoCancel(true)
            .setOnlyAlertOnce(true).setContentIntent(open)
            .setContentTitle(data.get("title")).setContentText(data.get("body"))
            .setStyle(new NotificationCompat.BigTextStyle().bigText(data.get("body")));
        boolean canOpen = data.containsKey("url") && !"/".equals(data.get("url"));
        if (canOpen) {
            notice.addAction(0, getString(R.string.push_open), open);
        }
        String seconds = data.get("countdown");
        long end = seconds != null && seconds.matches("[0-9]{1,11}") ? Long.parseLong(seconds) * 1000 : 0;
        if (TimerAction.apply(this, manager, data, notice, end)) return;
        Bitmap image = PushPreview.load(this, data.get("image"), data.get("preview_jpeg"));
        if (image != null) notice.setStyle(new NotificationCompat.BigPictureStyle()
            .bigPicture(image).setSummaryText(data.get("body")));
        if (end > 0) {
            long left = end - System.currentTimeMillis();
            if (left <= 0) return;
            if (Build.VERSION.SDK_INT >= 26 && left <= 8 * 3600_000L) {
                notice.addAction(0, getString(R.string.push_track), TimerAction.intent(this, event, end, false));
                if (canOpen) {
                    notice.addAction(0, getString(R.string.push_open_track), TimerAction.openAndTrack(this, intent, notice));
                }
            }
            notice.setWhen(end).setUsesChronometer(true).setChronometerCountDown(true).setTimeoutAfter(left);
        }
        manager.notify(event, 0, notice.build());
    }
}
