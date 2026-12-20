package io.linnex.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.AtomicFile;
import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Future;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import javax.net.ssl.HttpsURLConnection;

/** A slow DNS/TLS handshake or a trickling stream cannot hold the banner indefinitely. */
final class PushPreview {
    private static final int BUDGET_MS = 3000;
    private static final int LIMIT = 1_048_576;
    private static final byte[] PNG_END = {0, 0, 0, 0, 'I', 'E', 'N', 'D', (byte) 0xae, 0x42, 0x60, (byte) 0x82};
    private static final byte[] JPEG_END = {(byte) 0xff, (byte) 0xd9};
    // Never queue a preview behind another slow download.
    private static final ThreadPoolExecutor worker = new ThreadPoolExecutor(
        0, 1, 10, TimeUnit.SECONDS, new SynchronousQueue<>());

    static Bitmap load(Context context, String image, String preview) {
        if (image == null || image.length() > 256 ||
            !image.matches("https://linnex[.]io/static/([A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.](png|jpe?g)")) return null;
        Bitmap original = original(context, image);
        if (original != null || preview == null || preview.isEmpty() || preview.length() > 2048) return original;
        try {
            byte[] jpeg = Base64.decode(preview, Base64.NO_WRAP);
            if (!Base64.encodeToString(jpeg, Base64.NO_WRAP).equals(preview)) return null;
            return decode("image/jpeg", jpeg, 96);
        } catch (IllegalArgumentException invalid) {
            return null;
        }
    }

    private static Bitmap original(Context context, String image) {
        CompletableFuture<Bitmap> ready = new CompletableFuture<>();
        Future<?> download;
        try {
            download = worker.submit(() -> {
                try {
                    fetch(new AtomicFile(new File(context.getCacheDir(), "push-preview")), image, ready);
                } catch (IOException | RuntimeException failure) {
                    ready.completeExceptionally(failure);
                }
            });
        } catch (RejectedExecutionException busy) {
            return null;
        }
        try {
            return ready.get(BUDGET_MS, TimeUnit.MILLISECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            return null;
        } catch (ExecutionException | TimeoutException failed) {
            return null;
        } finally {
            if (ready.cancel(false)) download.cancel(true);
        }
    }

    private static byte[] checksum(byte[] bytes) throws IOException {
        try {
            return MessageDigest.getInstance("SHA-256").digest(bytes);
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IOException(unavailable);
        }
    }

    // One validated public asset per app. All I/O is serialized by the preview worker.
    private static Bitmap cached(AtomicFile cache, String image) {
        try (DataInputStream in = new DataInputStream(cache.openRead())) {
            long age = System.currentTimeMillis() - in.readLong();
            if (age < 0 || age >= TimeUnit.MINUTES.toMillis(5) || !image.equals(in.readUTF())) return null;
            int size = in.readInt();
            if (size <= 0 || size > LIMIT) return null;
            byte[] bytes = new byte[size];
            in.readFully(bytes);
            byte[] expected = new byte[32];
            in.readFully(expected);
            if (in.read() != -1 || !MessageDigest.isEqual(checksum(bytes), expected)) return null;
            return decode(mimeType(image), bytes, 2048);
        } catch (IOException missingOrCorrupt) {
            return null;
        }
    }

    private static boolean cacheable(HttpsURLConnection request) {
        for (var header : request.getHeaderFields().entrySet()) {
            String key = header.getKey();
            if (key == null) continue;
            if (key.equalsIgnoreCase("Vary")) {
                for (String value : header.getValue()) {
                    if (!"accept-encoding".equalsIgnoreCase(value.trim())) return false;
                }
            }
            if ("Cache-Control".equalsIgnoreCase(key) || "Expires".equalsIgnoreCase(key)
                    || "Pragma".equalsIgnoreCase(key) || "Age".equalsIgnoreCase(key)
                    || "Set-Cookie".equalsIgnoreCase(key)) return false;
        }
        return true;
    }

    private static void save(AtomicFile cache, String image, byte[] bytes) {
        FileOutputStream file = null;
        try {
            file = cache.startWrite();
            DataOutputStream out = new DataOutputStream(file);
            out.writeLong(System.currentTimeMillis());
            out.writeUTF(image);
            out.writeInt(bytes.length);
            out.write(bytes);
            out.write(checksum(bytes));
            if (Thread.currentThread().isInterrupted()) cache.failWrite(file);
            else cache.finishWrite(file);
        } catch (IOException unavailable) {
            if (file != null) cache.failWrite(file);
        }
    }

    private static void fetch(AtomicFile cache, String image, CompletableFuture<Bitmap> ready) throws IOException {
        Bitmap hit = cached(cache, image);
        if (hit != null || ready.isCancelled()) {
            ready.complete(hit);
            return;
        }
        HttpsURLConnection request = (HttpsURLConnection) new URL(image).openConnection();
        try {
            byte[] bytes = read(request, image);
            Bitmap bitmap = bytes == null ? null : decode(mimeType(image), bytes, 2048);
            // Release the banner before disk I/O, keeping cache access on the same worker.
            if (ready.complete(bitmap) && bitmap != null && cacheable(request)) save(cache, image, bytes);
        } finally {
            request.disconnect();
        }
    }

    private static byte[] read(HttpsURLConnection request, String image) throws IOException {
        request.setInstanceFollowRedirects(false);
        request.setUseCaches(false);
        request.setRequestProperty("Accept-Encoding", "identity");
        request.setConnectTimeout(BUDGET_MS);
        request.setReadTimeout(BUDGET_MS);
        if (request.getResponseCode() != 200 || Thread.currentThread().isInterrupted()) return null;
        int length = request.getContentLength();
        String type = mimeType(image);
        if (length > LIMIT || !type.equals(request.getContentType())) return null;
        try (InputStream stream = request.getInputStream()) {
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            byte[] chunk = new byte[8192];
            for (int count; (count = stream.read(chunk)) != -1;) {
                if (buffer.size() + count > LIMIT || Thread.currentThread().isInterrupted()) return null;
                buffer.write(chunk, 0, count);
            }
            if (length >= 0 && buffer.size() != length) return null;
            return buffer.toByteArray();
        }
    }

    private static String mimeType(String image) {
        return image.endsWith(".png") ? "image/png" : "image/jpeg";
    }

    private static Bitmap decode(String type, byte[] bytes, int maxDimension) {
        // BitmapFactory can decode an incomplete image when the response has no length.
        byte[] trailer = type.equals("image/png") ? PNG_END : JPEG_END;
        if (bytes.length < trailer.length) return null;
        for (int i = 0; i < trailer.length; i++) {
            if (bytes[bytes.length - trailer.length + i] != trailer[i]) return null;
        }
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(bytes, 0, bytes.length, bounds);
        if (!type.equals(bounds.outMimeType) || bounds.outWidth <= 0 || bounds.outHeight <= 0
            || bounds.outWidth > maxDimension || bounds.outHeight > maxDimension) return null;
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
    }
}
