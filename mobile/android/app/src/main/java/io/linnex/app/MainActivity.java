package io.linnex.app;

import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.browser.auth.AuthTabIntent;
import androidx.core.splashscreen.SplashScreen;
import androidx.webkit.WebViewCompat;

import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebViewClient;
import com.getcapacitor.JSExport;
import com.getcapacitor.PluginCall;
import com.getcapacitor.JSObject;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

public final class MainActivity extends BridgeActivity {
    private final long start = SystemClock.elapsedRealtime();
    private LaunchPanel panel;
    private PluginCall login;
    private boolean modal;
    private final OnBackPressedCallback back = new OnBackPressedCallback(false) {
        @Override public void handleOnBackPressed() {
            if (modal) bridge.triggerWindowJSEvent("linnex-back");
            else bridge.getWebView().goBack();
        }
    };
    private final ActivityResultLauncher<Intent> auth = AuthTabIntent.registerActivityResultLauncher(this, result -> {
        PluginCall call = login;
        login = null;
        if (call == null) return;
        if (result.resultCode == AuthTabIntent.RESULT_OK && result.resultUri != null
            && getPackageName().equals(result.resultUri.getScheme()) && "login".equals(result.resultUri.getHost())) {
            call.resolve(new JSObject().put("url", result.resultUri.toString()));
        } else if (result.resultCode == AuthTabIntent.RESULT_CANCELED) {
            call.resolve(new JSObject().put("cancelled", true));
        } else call.reject("Authentication failed");
    });

    @Override public void onCreate(Bundle state) {
        SplashScreen.installSplashScreen(this);
        registerPlugin(ShellPlugin.class);
        super.onCreate(state);
        WebView web = bridge.getWebView();
        panel = new LaunchPanel(this, bridge.getConfig().getPluginConfiguration("LinnexShell"), start);
        panel.begin();
        getOnBackPressedDispatcher().addCallback(this, back);
        web.getSettings().setSupportMultipleWindows(true);
        web.setWebChromeClient(new LinnexBridgeWebChromeClient(bridge));
        bridge.setWebViewClient(new Navigation());
        // Capacitor installs its bridge only for the bundled origin. Use the same plugin
        // exports on the product origins configured for this build.
        Set<String> origins = new HashSet<>(bridge.getAllowedOriginRules());
        origins.remove(bridge.getLocalUrl());
        try {
            String script = JSExport.getGlobalJS(this, false, false) + "\n" + JSExport.getBridgeJS(this)
                + "\n" + JSExport.getPluginJS(Arrays.asList(bridge.getPlugin("App"),
                    bridge.getPlugin("PushNotifications"), bridge.getPlugin("LinnexShell")));
            WebViewCompat.addDocumentStartJavaScript(web, script, origins);
        } catch (Exception error) {
            panel.unsupported(error);
        }
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent != null) PushService.onOpened(this, intent);
    }

    void openLogin(Uri uri, PluginCall call) {
        if (login != null) { call.reject("Login in progress"); return; }
        login = call;
        try {
            new AuthTabIntent.Builder().build().launch(auth, uri, getPackageName());
        } catch (android.content.ActivityNotFoundException error) {
            login = null;
            call.reject("No browser for authentication", error);
        }
    }

    void updateBack(boolean hasModal) {
        modal = hasModal;
        back.setEnabled(modal || bridge.getWebView().canGoBack());
    }

    void rendered(String documentId) {
        long navigation = panel.navigation;
        bridge.getWebView().evaluateJavascript("window.__PLATFORM_BRAND__ && document.documentElement.dataset.linnexFrame", value -> {
            if (navigation == panel.navigation && org.json.JSONObject.quote(documentId).equals(value)) {
                panel.ready();
                updateBack(modal);
                // Persist the session even if Android reclaims the process after login.
                bridge.execute(CookieManager.getInstance()::flush);
            }
        });
    }

    @Override public void onDestroy() {
        if (panel != null) panel.destroy();
        super.onDestroy();
    }

    private final class Navigation extends BridgeWebViewClient {
        Navigation() { super(MainActivity.this.bridge); }

        @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            if (request.isForMainFrame() && "https".equals(request.getUrl().getScheme())) panel.entryRequested();
            // In an installed product the platform home means its session-aware entry.
            var shell = MainActivity.this.bridge.getConfig().getPluginConfiguration("LinnexShell");
            if (request.isForMainFrame() && "GET".equals(request.getMethod())
                    && request.getUrl().toString().equals(shell.getString("origin") + "/")) {
                view.loadUrl(shell.getString("entry"));
                return true;
            }
            return super.shouldOverrideUrlLoading(view, request);
        }

        @Override public void onPageStarted(WebView view, String url, Bitmap icon) {
            super.onPageStarted(view, url, icon);
            if (url.startsWith("https://") && !url.startsWith(bridge.getLocalUrl() + "/")) {
                panel.remoteNavigation();
                updateBack(false);
            }
        }

        @Override public void doUpdateVisitedHistory(WebView view, String url, boolean reload) {
            super.doUpdateVisitedHistory(view, url, reload);
            updateBack(modal);
        }

        @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            super.onReceivedError(view, request, error);
            if (request.isForMainFrame()) panel.failed();
        }

        @Override public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
            super.onReceivedHttpError(view, request, response);
            if (request.isForMainFrame()) panel.failed();
        }

        @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            ((android.view.ViewGroup) view.getParent()).removeView(view);
            view.destroy();
            panel.failed();
            return true;
        }
    }
}
