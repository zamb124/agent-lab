package io.linnex.app;

import android.net.Uri;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name = "LinnexShell")
public final class ShellPlugin extends Plugin {
    @PluginMethod public void frame(PluginCall call) {
        MainActivity host = (MainActivity) getActivity();
        host.runOnUiThread(() -> host.rendered(call.getString("id")));
        call.resolve();
    }

    @PluginMethod public void modal(PluginCall call) {
        MainActivity host = (MainActivity) getActivity();
        host.runOnUiThread(() -> host.updateBack(Boolean.TRUE.equals(call.getBoolean("open"))));
        call.resolve();
    }

    @PluginMethod public void authenticate(PluginCall call) {
        String url = call.getString("url");
        if (url == null || !url.startsWith("https://")) { call.reject("Expected HTTPS"); return; }
        MainActivity host = (MainActivity) getActivity();
        host.runOnUiThread(() -> host.openLogin(Uri.parse(url), call));
    }
}
