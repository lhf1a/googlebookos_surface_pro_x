package org.surface.advancedcontrol;

import android.os.SystemClock;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Lightweight HTTPS downloader for GitHub OTA catalog & delta archives.
 * Supports optional mirror prefix with automatic fallback, HTTP Range resume,
 * cancellation, live speed/progress callbacks, and SHA-256 verification.
 */
final class OnlineOtaClient {
    private static final int CONNECT_TIMEOUT_MS = 15000;
    private static final int READ_TIMEOUT_MS = 30000;
    private static final String PART_FILE_NAME = "ota-online.pkg.part";

    interface DownloadListener {
        void onProgress(String stage, int percent, String detail);
    }

    private OnlineOtaClient() {}

    static OnlineOtaCatalog.Catalog fetchCatalog(boolean preferMirror) throws Exception {
        String direct = OnlineOtaCatalog.DEFAULT_INDEX_URL;
        String mirrored = OnlineOtaCatalog.applyMirror(direct, OnlineOtaCatalog.DEFAULT_MIRROR_PREFIX);
        String[] candidates = preferMirror ? new String[] {mirrored, direct} : new String[] {direct, mirrored};
        Exception lastErr = null;
        for (String url : candidates) {
            try {
                String json = httpGetString(url);
                return OnlineOtaCatalog.parse(json);
            } catch (Exception e) {
                lastErr = e;
            }
        }
        throw lastErr != null ? lastErr : new IOException("catalog_fetch_failed");
    }

    static File downloadAndVerify(
            File bridgeDir,
            OnlineOtaCatalog.DeltaPackage pkg,
            boolean preferMirror,
            AtomicBoolean cancelled,
            DownloadListener listener) throws Exception {
        if (!bridgeDir.isDirectory() && !bridgeDir.mkdirs()) {
            throw new IOException("bridge_dir_unavailable");
        }
        if (pkg.downloadUrl == null || pkg.downloadUrl.isEmpty()) {
            throw new IOException("missing_download_url");
        }
        String direct = pkg.downloadUrl;
        String mirrored = OnlineOtaCatalog.applyMirror(direct, OnlineOtaCatalog.DEFAULT_MIRROR_PREFIX);
        String[] candidates = preferMirror ? new String[] {mirrored, direct} : new String[] {direct, mirrored};

        File partFile = new File(bridgeDir, PART_FILE_NAME);
        File targetFile = new File(bridgeDir, OtaPolicy.STAGED_UPLOAD_NAME);

        // Reuse existing completed part file if it already matches expected SHA-256.
        if (partFile.isFile() && pkg.archiveBytes > 0 && partFile.length() == pkg.archiveBytes) {
            if (verifySha256(partFile, pkg.archiveSha256, listener)) {
                moveIntoPlace(partFile, targetFile);
                return targetFile;
            }
            partFile.delete();
        }

        Exception lastErr = null;
        for (String urlStr : candidates) {
            if (cancelled != null && cancelled.get()) {
                throw new IOException("download_cancelled");
            }
            try {
                downloadWithResume(urlStr, partFile, pkg.archiveBytes, cancelled, listener);
                if (listener != null) {
                    listener.onProgress("hashing", 95, pkg.archiveName);
                }
                if (pkg.archiveSha256 != null && !pkg.archiveSha256.isEmpty()) {
                    if (!verifySha256(partFile, pkg.archiveSha256, listener)) {
                        partFile.delete();
                        throw new IOException("download_sha256_mismatch");
                    }
                }
                moveIntoPlace(partFile, targetFile);
                return targetFile;
            } catch (IOException e) {
                if ("download_cancelled".equals(e.getMessage()) || "download_sha256_mismatch".equals(e.getMessage())) {
                    throw e;
                }
                lastErr = e;
            }
        }
        throw lastErr != null ? lastErr : new IOException("download_failed");
    }

    private static void downloadWithResume(
            String urlStr,
            File partFile,
            long expectedBytes,
            AtomicBoolean cancelled,
            DownloadListener listener) throws IOException {
        long existing = partFile.isFile() ? partFile.length() : 0L;
        if (expectedBytes > 0 && existing > expectedBytes) {
            partFile.delete();
            existing = 0L;
        }
        HttpURLConnection conn = openConnection(urlStr);
        if (existing > 0) {
            conn.setRequestProperty("Range", "bytes=" + existing + "-");
        }
        int code = conn.getResponseCode();
        boolean append = false;
        long total = expectedBytes;
        if (code == HttpURLConnection.HTTP_PARTIAL && existing > 0) {
            append = true;
        } else if (code == HttpURLConnection.HTTP_OK) {
            existing = 0L;
            long cl = conn.getContentLengthLong();
            if (cl > 0) total = cl;
        } else {
            conn.disconnect();
            throw new IOException("http_" + code);
        }

        long downloaded = existing;
        long startMs = SystemClock.elapsedRealtime();
        long startBytes = existing;
        long lastReportMs = 0L;
        byte[] buf = new byte[128 * 1024];

        try (InputStream in = conn.getInputStream();
             FileOutputStream out = new FileOutputStream(partFile, append)) {
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (cancelled != null && cancelled.get()) {
                    throw new IOException("download_cancelled");
                }
                if (n == 0) continue;
                out.write(buf, 0, n);
                downloaded += n;
                long now = SystemClock.elapsedRealtime();
                if (listener != null && (now - lastReportMs >= 250L || (total > 0 && downloaded >= total))) {
                    lastReportMs = now;
                    int pct = total > 0 ? (int) Math.min(94L, (downloaded * 94L) / total) : -1;
                    double elapsedSec = Math.max(0.1, (now - startMs) / 1000.0);
                    double speedBps = (downloaded - startBytes) / elapsedSec;
                    String detail = OtaPolicy.formatBytes(downloaded)
                            + (total > 0 ? (" / " + OtaPolicy.formatBytes(total)) : "")
                            + " · " + OtaPolicy.formatBytes((long) speedBps) + "/s";
                    listener.onProgress("downloading", pct, detail);
                }
            }
            out.getFD().sync();
        } finally {
            conn.disconnect();
        }
        if (expectedBytes > 0 && downloaded != expectedBytes) {
            throw new IOException("download_incomplete");
        }
    }

    private static boolean verifySha256(File file, String expectedHex, DownloadListener listener) throws Exception {
        if (expectedHex == null || expectedHex.isEmpty()) {
            return true;
        }
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        byte[] buf = new byte[512 * 1024];
        try (FileInputStream in = new FileInputStream(file)) {
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) md.update(buf, 0, n);
            }
        }
        byte[] digest = md.digest();
        StringBuilder sb = new StringBuilder(64);
        for (byte b : digest) {
            sb.append(String.format(Locale.US, "%02x", b & 0xff));
        }
        return sb.toString().equals(expectedHex.trim().toLowerCase(Locale.US));
    }

    private static void moveIntoPlace(File part, File target) throws IOException {
        if (target.exists()) {
            target.delete();
        }
        if (!part.renameTo(target)) {
            throw new IOException("download_rename_failed");
        }
    }

    private static String httpGetString(String urlStr) throws IOException {
        HttpURLConnection conn = openConnection(urlStr);
        try {
            int code = conn.getResponseCode();
            if (code != HttpURLConnection.HTTP_OK) {
                throw new IOException("http_" + code);
            }
            try (InputStream in = conn.getInputStream();
                 ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buf = new byte[16 * 1024];
                int n;
                while ((n = in.read(buf)) >= 0) {
                    if (n > 0) out.write(buf, 0, n);
                    if (out.size() > 4 * 1024 * 1024) {
                        throw new IOException("catalog_too_large");
                    }
                }
                return out.toString(StandardCharsets.UTF_8.name());
            }
        } finally {
            conn.disconnect();
        }
    }

    private static HttpURLConnection openConnection(String urlStr) throws IOException {
        URL url = new URL(urlStr);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
        conn.setReadTimeout(READ_TIMEOUT_MS);
        conn.setInstanceFollowRedirects(true);
        conn.setRequestProperty("User-Agent", "SurfaceAdvancedControl/2.9");
        conn.setRequestProperty("Accept", "*/*");
        return conn;
    }
}
