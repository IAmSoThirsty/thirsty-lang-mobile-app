package software.thirsty.pocket;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import androidx.webkit.WebViewAssetLoader;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Collections;

public final class PocketActivity extends Activity {
    private static final String HOME = "https://appassets.androidplatform.net/assets/index.html";
    private WebView web;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        WebViewAssetLoader assets = new WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this)).build();
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.addJavascriptInterface(new Bridge(getSharedPreferences("pocket_notes", MODE_PRIVATE)), "ThirstyBridge");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) { return true; }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                WebResourceResponse found = assets.shouldInterceptRequest(req.getUrl());
                if (found != null) {
                    String path = req.getUrl().getPath();
                    if (path != null && path.endsWith(".mjs")) {
                        found.setMimeType("text/javascript");
                        found.setEncoding("UTF-8");
                    }
                    return found;
                }
                return new WebResourceResponse("text/plain","UTF-8",403,"Blocked",Collections.emptyMap(),
                                               new ByteArrayInputStream(new byte[0]));
            }
        });
        setContentView(web);
        web.loadUrl(HOME);
    }

    @Override protected void onDestroy() {
        if (web != null) {
            web.removeJavascriptInterface("ThirstyBridge");
            web.destroy();
        }
        super.onDestroy();
    }

    public static final class Bridge {
        private final SharedPreferences prefs;
        Bridge(SharedPreferences preferences) { prefs = preferences; }

        @JavascriptInterface public String perform(String raw) {
            try {
                if (raw.getBytes(StandardCharsets.UTF_8).length > 40000) return failure();
                JSONObject args = new JSONObject(raw);
                switch (args.getString("op")) {
                    case "load":
                        String stored = prefs.getString("note_state", null);
                        return ok(stored == null ? JSONObject.NULL : stored);
                    case "save":
                        String value = args.getString("value");
                        if (value.getBytes(StandardCharsets.UTF_8).length > 32768) return failure();
                        if (!prefs.edit().putString("note_state", value).commit()) return failure();
                        return ok(JSONObject.NULL);
                    case "sync":
                        return ok(exchange(args.getJSONObject("value")));
                    default:
                        return failure();
                }
            } catch (Exception ignored) { return failure(); }
        }

        private JSONObject exchange(JSONObject args) throws Exception {
            String actor = args.getString("identity");
            String token = args.getString("token");
            if (!actor.matches("editor-[ab]|reader") || !token.matches("[A-Za-z0-9_-]{0,96}")) throw new IllegalArgumentException();
            byte[] body = args.getJSONObject("payload").toString().getBytes(StandardCharsets.UTF_8);
            if (body.length > 12288) throw new IllegalArgumentException();
            HttpURLConnection c = (HttpURLConnection)new URL("http://127.0.0.1:8765/v1/sync").openConnection(Proxy.NO_PROXY);
            try {
                c.setInstanceFollowRedirects(false);
                c.setConnectTimeout(3000);
                c.setReadTimeout(30000);
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("X-Fixture-Identity", actor);
                c.setRequestProperty("Authorization", "Bearer " + token);
                c.setFixedLengthStreamingMode(body.length);
                try (java.io.OutputStream out = c.getOutputStream()) { out.write(body); }
                int status = c.getResponseCode();
                if (status >= 300 && status < 400) throw new IllegalArgumentException();
                try (InputStream in = status >= 400 ? c.getErrorStream() : c.getInputStream()) {
                    if (in == null) throw new IllegalArgumentException();
                    ByteArrayOutputStream buffer = new ByteArrayOutputStream();
                    byte[] block = new byte[1024];
                    int n;
                    while ((n = in.read(block)) != -1) {
                        if (buffer.size() + n > 16384) throw new IllegalArgumentException();
                        buffer.write(block,0,n);
                    }
                    return new JSONObject(new String(buffer.toByteArray(), StandardCharsets.UTF_8)).put("status",status);
                }
            } finally {
                c.disconnect();
            }
        }

        private static String ok(Object value) throws Exception {
            return new JSONObject().put("ok",true).put("value",value).toString();
        }
        private static String failure() { return "{\"ok\":false}"; }
    }
}
