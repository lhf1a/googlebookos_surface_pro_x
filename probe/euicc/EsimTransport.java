package org.surface.advancedcontrol;

import java.io.*;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

final class EsimTransport {
    static JSONObject post(String smdpHost, String path, JSONObject payload, boolean allowEmpty204) throws Exception {
        if (!EsimPolicy.isValidSmdpHost(smdpHost)) throw new IOException("invalid_smdp_address");
        HttpsURLConnection conn = (HttpsURLConnection) new URL("https://" + smdpHost + path).openConnection();
        try {
            // Keep platform TLS and hostname checks; never redirect an eSIM transaction.
            conn.setInstanceFollowRedirects(false);
            conn.setUseCaches(false);
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(25000);
            conn.setReadTimeout(60000);
            conn.setDoOutput(true);
            conn.setRequestProperty("User-Agent", "gsma-rsp-lpad");
            conn.setRequestProperty("X-Admin-Protocol", "gsma/rsp/v2.2.0");
            conn.setRequestProperty("Content-Type", "application/json");
            conn.setRequestProperty("Accept", "application/json");

            byte[] reqBytes = payload.toString().getBytes(StandardCharsets.UTF_8);
            conn.setFixedLengthStreamingMode(reqBytes.length);
            try (OutputStream os = conn.getOutputStream()) {
                os.write(reqBytes);
            }

            int code = conn.getResponseCode();
            if (allowEmpty204 && code == 204) {
                return new JSONObject();
            }
            InputStream is = (code >= 200 && code < 300) ? conn.getInputStream() : conn.getErrorStream();
            String respText = readStream(is);
            if (code < 200 || code >= 300) {
                throw new IOException("SM-DP+ HTTP " + code);
            }
            if (respText.isEmpty()) {
                if (!allowEmpty204) throw new IOException("empty_response");
                return new JSONObject();
            }
            JSONObject json = new JSONObject(respText);
            JSONObject header = json.optJSONObject("header");
            if (header != null) {
                JSONObject exec = header.optJSONObject("functionExecutionStatus");
                if (exec != null) {
                    String st = exec.optString("status", "");
                    if (!"Executed-Success".equals(st) && !"Executed-WithWarning".equals(st))
                        throw new IOException("SM-DP+ request rejected");
                }
            }
            return json;
        } finally {
            conn.disconnect();
        }
    }

    private static String readStream(InputStream is) throws IOException {
        if (is == null) return "";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = is.read(buf)) >= 0) {
            out.write(buf, 0, n);
            if (out.size() > 2 * 1024 * 1024) {
                throw new IOException("response_too_large");
            }
        }
        return new String(out.toByteArray(), StandardCharsets.UTF_8).trim();
    }
}
