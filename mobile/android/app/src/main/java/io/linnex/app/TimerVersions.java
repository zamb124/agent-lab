package io.linnex.app;

import android.content.Context;
import android.content.SharedPreferences;

import java.util.Map;
import java.util.concurrent.TimeUnit;

/** A notification can disappear before an older FCM packet arrives. Keep only opaque thread versions. */
final class TimerVersions {
    private static final String UNTIL = "until.";
    // Cover the entire one-hour transport lifetime, including process death and clock skew.
    private static final long RETENTION = TimeUnit.DAYS.toMillis(1);

    private TimerVersions() {}

    static synchronized boolean accept(Context context, String thread, long version) {
        SharedPreferences store = context.getSharedPreferences("linnex.timer.versions", Context.MODE_PRIVATE);
        long now = System.currentTimeMillis();
        if (store.getLong(UNTIL + thread, 0) > now && version <= store.getLong(thread, -1)) return false;

        SharedPreferences.Editor edit = store.edit();
        for (Map.Entry<String, ?> entry : store.getAll().entrySet()) {
            String key = entry.getKey();
            if (key.startsWith(UNTIL) && store.getLong(key, 0) <= now) {
                edit.remove(key).remove(key.substring(UNTIL.length()));
            }
        }
        // FCM calls onMessageReceived on a worker. Persist before replacing or removing the banner.
        return edit.putLong(thread, version).putLong(UNTIL + thread, now + RETENTION).commit();
    }
}
