package io.linnex.app;

import android.content.res.ColorStateList;
import android.graphics.Color;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import com.getcapacitor.PluginConfig;

final class LaunchPanel extends LinearLayout {
    private final MainActivity host;
    private final PluginConfig config;
    private final Handler timer = new Handler(Looper.getMainLooper());
    private final TextView message;
    private final ProgressBar progress;
    private final Button retry;
    private final long start = SystemClock.elapsedRealtime();
    private final ConnectivityManager connectivity;
    private boolean offline;
    private boolean restored;
    private final ConnectivityManager.NetworkCallback network = new ConnectivityManager.NetworkCallback() {
        @Override public void onLost(Network disconnected) { post(() -> offline = true); }

        @Override public void onAvailable(Network connected) {
            post(() -> {
                if (offline && !restored && !unsupported && isShown() && retry.isShown()) {
                    restored = true;
                    restart();
                }
                offline = false;
            });
        }
    };
    private boolean first = true;
    private boolean unsupported;
    long navigation;

    LaunchPanel(MainActivity host, PluginConfig config) {
        super(host);
        this.host = host;
        this.config = config;
        float density = getResources().getDisplayMetrics().density;
        int gap = Math.round(16 * density);
        setOrientation(VERTICAL);
        setGravity(Gravity.CENTER);
        setBackgroundColor(Color.rgb(20, 21, 25));
        setClickable(true);
        progress = new ProgressBar(host);
        progress.setIndeterminateTintList(ColorStateList.valueOf(0xffa5afff));
        addView(progress);
        message = new TextView(host);
        message.setTextColor(Color.WHITE);
        message.setTextSize(17);
        message.setGravity(Gravity.CENTER);
        message.setPadding(gap, gap, gap, gap);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        addView(message);
        retry = new Button(host);
        retry.setText("Повторить");
        retry.setAllCaps(false);
        retry.setTextColor(Color.rgb(20, 21, 25));
        retry.setBackgroundTintList(ColorStateList.valueOf(0xffa5afff));
        retry.setTextSize(16);
        retry.setMinHeight(Math.round(52 * density));
        retry.setPadding(gap * 2, 0, gap * 2, 0);
        retry.setOnClickListener(v -> restart());
        addView(retry, LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT);
        connectivity = host.getSystemService(ConnectivityManager.class);
        offline = connectivity.getActiveNetwork() == null;
        connectivity.registerDefaultNetworkCallback(network);
        host.addContentView(this, new ViewGroup.LayoutParams(-1, -1));
    }

    private void restart() {
        // The renderer may have exited. Recreate the bridge together with its WebView.
        if (!retry.isEnabled() || host.isFinishing() || host.isDestroyed()) return;
        retry.setEnabled(false);
        host.recreate();
    }

    void begin() {
        if (unsupported) return;
        navigation++;
        dispose();
        message.setText("");
        progress.setVisibility(VISIBLE);
        retry.setVisibility(GONE);
        if (first) setVisibility(VISIBLE);
        else timer.postDelayed(() -> setVisibility(VISIBLE), 250);
        timer.postDelayed(() -> message.setText("Подключаемся…"), config.getInt("progressMs", 0));
        timer.postDelayed(() -> {
            message.setText("Загрузка занимает больше времени, чем обычно");
            retry.setVisibility(VISIBLE);
        }, config.getInt("retryMs", 0));
        // A slow first load may still be fetching the UI or translations.
        // Main-frame errors and renderer failures are reported by Navigation.
        timer.postDelayed(() -> {
            if (offline) {
                failed();
                return;
            }
            progress.setVisibility(GONE);
            message.setText("Приложение пока не открылось. Проверьте подключение к интернету и повторите попытку.");
        }, config.getInt("timeoutMs", 0));
    }

    void ready() {
        dispose();
        setVisibility(GONE);
        restored = false;
        if (first) {
            host.reportFullyDrawn();
            Log.i("Linnex", "first_route_ms=" + (SystemClock.elapsedRealtime() - start));
            first = false;
        }
    }

    void failed() {
        if (unsupported) return;
        dispose();
        setVisibility(VISIBLE);
        progress.setVisibility(GONE);
        message.setText("Не удалось открыть приложение");
        retry.setVisibility(VISIBLE);
    }

    void unsupported(Exception error) {
        Log.e("Linnex", "WebView startup failed", error);
        failed();
        unsupported = true;
        message.setText("Обновите Android System WebView");
    }

    void destroy() { dispose(); connectivity.unregisterNetworkCallback(network); }

    void dispose() { timer.removeCallbacksAndMessages(null); }
}
