package io.linnex.app;

import static org.junit.Assert.*;

import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
import android.os.Bundle;
import android.os.SystemClock;
import android.service.notification.StatusBarNotification;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

import org.junit.Test;
import org.junit.runner.RunWith;

/** Real renderer, notification service, system PendingIntent and app-private storage. */
@RunWith(AndroidJUnit4.class)
public final class TimerActionTest {
    private final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
    private final NotificationManager manager = context.getSystemService(NotificationManager.class);
    private final Bundle args = InstrumentationRegistry.getArguments();
    private final String thread = args.getString("thread", nonce());
    private final long deadline = System.currentTimeMillis() / 1000 + 1800;

    private static String nonce() {
        return (UUID.randomUUID().toString() + UUID.randomUUID()).replace("-", "");
    }

    private void deliver(String scope, String name, String version, long end) {
        deliver(scope, name, version, end == 0 ? null : Long.toString(end));
    }

    private void deliver(String scope, String name, String version, String seconds) {
        Map<String, String> data = new HashMap<>();
        String event = thread + name;
        data.put("event_id", event);
        data.put("title", name);
        data.put("body", "Calendar");
        data.put("timer_thread", scope);
        if (version != null) data.put("timer_version", version);
        if (seconds == null) data.put("timer_end", "1");
        else data.put("countdown", seconds);
        PushService.render(context, event, data, event);
    }

    private Notification only(String tag, long end, boolean pinned) {
        long limit = SystemClock.uptimeMillis() + 8000;
        do {
            Notification found = null;
            for (StatusBarNotification item : manager.getActiveNotifications()) {
                if (item.getTag() == null || !item.getTag().startsWith(thread)) continue;
                assertEquals(thread + tag, item.getTag());
                assertNull("duplicate banner", found);
                found = item.getNotification();
            }
            if (found != null && found.when == end * 1000 &&
                ((found.flags & Notification.FLAG_ONGOING_EVENT) != 0) == pinned) return found;
            SystemClock.sleep(50);
        } while (SystemClock.uptimeMillis() < limit);
        throw new AssertionError("missing notification " + tag + " pinned=" + pinned);
    }

    private void assertGone() {
        long limit = SystemClock.uptimeMillis() + 8000;
        int clear = 0;
        do {
            SystemClock.sleep(100);
            clear++;
            for (StatusBarNotification item : manager.getActiveNotifications()) {
                if (item.getTag() != null && item.getTag().startsWith(thread)) clear = 0;
            }
            if (clear == 6) return;
        } while (SystemClock.uptimeMillis() < limit);
        fail("a cancelled or stale notification is visible");
    }

    @Test public void orderedTimer() throws Exception {
        assertTrue(manager.areNotificationsEnabled());
        assertTrue(thread.matches("[0-9a-f]{64}"));
        try {
            if (!"1".equals(args.getString("restart"))) {
                deliver(thread, "start", "100", deadline);
                Notification invitation = only("start", deadline, false);
                assertEquals(1, invitation.actions.length);
                invitation.actions[0].actionIntent.send();
                only("start", deadline, true);
                deliver(thread, "move", "102", deadline + 600);
                Notification moved = only("start", deadline + 600, true);
                assertEquals("move", moved.extras.getString(Notification.EXTRA_TITLE));
                assertEquals(1, moved.actions.length);
                deliver(thread, "cancel", "103", 0);
                assertGone();
            }
            deliver(thread, "old", "100", deadline);
            deliver(thread, "repeat", "102", deadline);
            deliver(thread, "duplicate", "103", 0);
            deliver(thread, "invalid", null, deadline);
            deliver(thread, "mismatch", "105", deadline);
            deliver(thread, "padded_version", "0106", deadline);
            deliver(thread, "padded_deadline", "108", "0" + deadline);
            assertGone();
            deliver(nonce(), "independent", "100", deadline);
            only("independent", deadline, false);
            manager.cancel(thread + "independent", 0);
            assertGone();
            if (!args.containsKey("thread") || "1".equals(args.getString("restart"))) {
                deliver(thread, "reopen", "104", deadline);
                only("reopen", deadline, false);
            }
        } finally {
            for (StatusBarNotification item : manager.getActiveNotifications()) {
                if (item.getTag() != null && item.getTag().startsWith(thread)) manager.cancel(item.getTag(), item.getId());
            }
        }
    }
}
