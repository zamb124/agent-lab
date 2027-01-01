package io.linnex.app;

import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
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
    private final TextView hint;
    private final ProgressBar progress;
    private final Button retry;
    private final long start;
    private long panelMs;
    private long entryMs;
    private long remoteMs;
    private long retryMs;
    private boolean waiting;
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

    LaunchPanel(MainActivity host, PluginConfig config, long start) {
        super(host);
        this.host = host;
        this.config = config;
        this.start = start;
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
        message.setVisibility(GONE);
        message.setTextColor(Color.WHITE);
        message.setTextSize(22);
        message.setTypeface(Typeface.DEFAULT_BOLD);
        message.setGravity(Gravity.CENTER);
        message.setPadding(gap, gap, gap, 0);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        addView(message);
        hint = new TextView(host);
        hint.setTextSize(16);
        hint.setTextColor(0xffbec0cf);
        hint.setMaxWidth(Math.round(316 * density));
        hint.setGravity(Gravity.CENTER);
        hint.setPadding(gap, gap / 2, gap, gap + gap / 2);
        addView(hint);
        retry = new Button(host);
        retry.setText(config.getString("retryTitle"));
        retry.setAllCaps(false);
        retry.setTextColor(0xff191934);
        retry.setTextSize(17);
        retry.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        retry.setMinHeight(Math.round(config.getInt("retryMinHeight", 0) * density));
        retry.setPaddingRelative(gap * 2, gap / 2, gap * 2, gap / 2);
        retry.setCompoundDrawablesRelativeWithIntrinsicBounds(R.drawable.ic_retry, 0, 0, 0);
        retry.setCompoundDrawablePadding(Math.round(config.getInt("retryIconGap", 0) * density));
        GradientDrawable pill = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
            new int[] { 0xffc8cfff, 0xffaaaaff });
        retry.addOnLayoutChangeListener((view, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) ->
            pill.setCornerRadius((bottom - top) / 2f));
        pill.setStroke(Math.max(1, Math.round(density)), 0x60ffffff);
        retry.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33191934), pill, null));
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

    private long elapsed() { return SystemClock.elapsedRealtime() - start; }

    void entryRequested() {
        if (entryMs == 0) entryMs = elapsed();
    }

    void remoteNavigation() {
        if (remoteMs == 0) remoteMs = elapsed();
        begin();
    }

    void begin() {
        if (unsupported) return;
        navigation++;
        // Each document invalidates the previous frame, but the user is still
        // waiting for the same launch. Never hide retry on a redirect.
        if (waiting) return;
        waiting = true;
        if (panelMs == 0) panelMs = elapsed();
        message.setVisibility(GONE);
        hint.setVisibility(GONE);
        progress.setVisibility(VISIBLE);
        retry.setVisibility(GONE);
        if (first) setVisibility(VISIBLE);
        else timer.postDelayed(() -> setVisibility(VISIBLE), 250);
        timer.postDelayed(() -> {
            message.setText(config.getString("loadingTitle"));
            message.setVisibility(VISIBLE);
        }, config.getInt("progressMs", 0));
        timer.postDelayed(() -> {
            showRetry("slowTitle", "slowHint");
            if (first && retryMs == 0) retryMs = elapsed();
        }, config.getInt("retryMs", 0));
        // A slow first load may still be fetching the UI or translations.
        // Main-frame errors and renderer failures are reported by Navigation.
        timer.postDelayed(() -> {
            if (offline) {
                failed();
                return;
            }
            hint.setText(config.getString("connectionHint"));
        }, config.getInt("timeoutMs", 0));
    }

    private void showRetry(String titleKey, String hintKey) {
        message.setText(config.getString(titleKey));
        message.setVisibility(VISIBLE);
        hint.setText(config.getString(hintKey));
        hint.setVisibility(VISIBLE);
        retry.setVisibility(VISIBLE);
    }

    void ready() {
        dispose();
        setVisibility(GONE);
        restored = false;
        if (first) {
            host.reportFullyDrawn();
            Log.i("Linnex", "first_route_ms=" + elapsed() + " panel_ms=" + panelMs
                + " remote_ms=" + remoteMs + " retry_ms=" + retryMs + " entry_ms=" + entryMs);
            first = false;
        }
    }

    void failed() {
        if (unsupported) return;
        dispose();
        setVisibility(VISIBLE);
        progress.setVisibility(GONE);
        showRetry("failedTitle", "connectionHint");
    }

    void unsupported(Exception error) {
        Log.e("Linnex", "WebView startup failed", error);
        failed();
        unsupported = true;
        message.setText("Обновите Android System WebView");
        hint.setVisibility(GONE);
    }

    void destroy() { dispose(); connectivity.unregisterNetworkCallback(network); }

    private void dispose() {
        waiting = false;
        timer.removeCallbacksAndMessages(null);
    }
}
