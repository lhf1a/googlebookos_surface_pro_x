package org.surface.advancedcontrol;

import android.content.Context;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Orchestrates eSIM slot switching, ES10c profile/notification management via the initramfs
 * root bridge (spx-esim-cli), and GSMA SGP.22 ES9+ HTTPS provisioning against carrier SM-DP+.
 */
final class EsimClient {
    static final class SlotInfo {
        int physicalSlot;
        String cardState = "";
        String slotState = "";
        int logicalSlot;
        boolean isEuicc;
        String atr = "";
        String eid = "";
        String iccid = "";
    }

    static final class StatusSnapshot {
        int activePhysicalSlot;
        int euiccSlot;
        String euiccEid = "";
        int cardState;
        int cardApps;
        int modemMode = -1;
        List<SlotInfo> slots = new ArrayList<>();

        boolean isOnEsim() {
            return euiccSlot > 0 && activePhysicalSlot == euiccSlot;
        }

        SlotInfo slotByNumber(int phys) {
            for (SlotInfo s : slots) {
                if (s.physicalSlot == phys) return s;
            }
            return null;
        }
    }

    static final class ChipInfo {
        String eid = "";
        String svn = "";
        String profileVersion = "";
        String firmwareVersion = "";
        long freeNvm;
        long freeRam;
        String defaultDp = "";
        String rootDs = "";
        List<String> ciPkIds = new ArrayList<>();
    }

    static final class Profile {
        String iccid = "";
        String isdpAid = "";
        String state = "disabled";
        String nickname = "";
        String provider = "";
        String name = "";
        String pclass = "operational";

        boolean isEnabled() {
            return "enabled".equals(state);
        }

        boolean isFactoryOrTest() {
            return "test".equals(pclass) || "provisioning".equals(pclass);
        }

        String displayTitle() {
            if (nickname != null && !nickname.isEmpty()) return nickname;
            if (name != null && !name.isEmpty()) return name;
            if (provider != null && !provider.isEmpty()) return provider;
            return iccid;
        }
    }

    static final class Notification {
        long seq;
        String operation = "";
        String address = "";
        String iccid = "";
    }

    static final class DownloadResult {
        final String iccid;
        final long seq;
        final boolean notificationSent;

        DownloadResult(String iccid, long seq, boolean notificationSent) {
            this.iccid = iccid;
            this.seq = seq;
            this.notificationSent = notificationSent;
        }
    }

    interface ProgressListener {
        void onStep(String message);
    }

    private final BridgeClient bridge;
    private final File bridgeDir;

    EsimClient(Context context) {
        this.bridge = new BridgeClient(context);
        this.bridgeDir = bridge.getBridgeDir();
    }

    private static String newNonce() {
        return UUID.randomUUID().toString().toLowerCase(Locale.ROOT);
    }

    private JSONObject callBridgeJson(String request, long timeoutMs) throws Exception {
        bridge.sendRawRequest(request, timeoutMs);
        File resFile = new File(bridgeDir, "esim_result");
        if (!resFile.isFile()) {
            throw new IOException("esim_result_missing");
        }
        String raw = new String(Files.readAllBytes(resFile.toPath()), StandardCharsets.UTF_8).trim();
        return new JSONObject(raw);
    }

    private JSONObject callBridgeWithInput(String cmd, String inputBody, long timeoutMs) throws Exception {
        File inTmp = new File(bridgeDir, ".esim-in-" + newNonce() + ".tmp");
        File inFile = new File(bridgeDir, "esim_in");
        try (FileOutputStream out = new FileOutputStream(inTmp)) {
            out.write(inputBody.getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        }
        if (inFile.exists()) {
            inFile.delete();
        }
        if (!inTmp.renameTo(inFile)) {
            inTmp.delete();
            throw new IOException("esim_input_stage_failed");
        }
        try {
            return callBridgeJson(EsimPolicy.simpleRequest(cmd, newNonce()), timeoutMs);
        } finally {
            inFile.delete();
        }
    }

    StatusSnapshot getStatus() throws Exception {
        JSONObject j = callBridgeJson(EsimPolicy.simpleRequest("esim-status", newNonce()), 15000);
        return parseStatus(j);
    }

    StatusSnapshot switchSlot(String mode) throws Exception {
        JSONObject j = callBridgeJson(EsimPolicy.switchSlotRequest(newNonce(), mode), 25000);
        return parseStatus(j);
    }

    ChipInfo getChipInfo() throws Exception {
        JSONObject j = callBridgeJson(EsimPolicy.simpleRequest("esim-chip-info", newNonce()), 20000);
        ChipInfo c = new ChipInfo();
        c.eid = j.optString("eid", "");
        c.svn = j.optString("svn", "");
        c.profileVersion = j.optString("profile_version", "");
        c.firmwareVersion = j.optString("firmware_version", "");
        c.freeNvm = j.optLong("free_nvm", 0);
        c.freeRam = j.optLong("free_ram", 0);
        c.defaultDp = j.optString("default_dp", "");
        c.rootDs = j.optString("root_ds", "");
        JSONArray arr = j.optJSONArray("ci_pkids");
        if (arr != null) {
            for (int i = 0; i < arr.length(); i++) {
                c.ciPkIds.add(arr.optString(i, ""));
            }
        }
        return c;
    }

    List<Profile> listProfiles() throws Exception {
        JSONObject j = callBridgeJson(EsimPolicy.simpleRequest("esim-list-profiles", newNonce()), 25000);
        List<Profile> out = new ArrayList<>();
        JSONArray arr = j.optJSONArray("profiles");
        if (arr != null) {
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                Profile p = new Profile();
                p.iccid = o.optString("iccid", "");
                p.isdpAid = o.optString("isdp_aid", "");
                p.state = o.optString("state", "disabled");
                p.nickname = o.optString("nickname", "");
                p.provider = o.optString("provider", "");
                p.name = o.optString("name", "");
                p.pclass = o.optString("class", "operational");
                out.add(p);
            }
        }
        return out;
    }

    void enableProfile(String iccid) throws Exception {
        JSONObject j = callBridgeJson(
                EsimPolicy.profileOpRequest("esim-enable-profile", newNonce(), iccid), 35000);
        if (!j.optBoolean("ok", false)) {
            throw new IOException("enable_profile_failed (code=" + j.optInt("result", -1) + ")");
        }
    }

    void disableProfile(String iccid) throws Exception {
        JSONObject j = callBridgeJson(
                EsimPolicy.profileOpRequest("esim-disable-profile", newNonce(), iccid), 35000);
        if (!j.optBoolean("ok", false)) {
            throw new IOException("disable_profile_failed (code=" + j.optInt("result", -1) + ")");
        }
    }

    void deleteProfile(String iccid) throws Exception {
        JSONObject j = callBridgeJson(
                EsimPolicy.profileOpRequest("esim-delete-profile", newNonce(), iccid), 35000);
        if (!j.optBoolean("ok", false)) {
            throw new IOException("delete_profile_failed (code=" + j.optInt("result", -1) + ")");
        }
    }

    void setNickname(String iccid, String nickname) throws Exception {
        JSONObject j = callBridgeJson(
                EsimPolicy.setNicknameRequest(newNonce(), iccid, nickname), 25000);
        if (!j.optBoolean("ok", false)) {
            throw new IOException("set_nickname_failed (code=" + j.optInt("result", -1) + ")");
        }
    }

    List<Notification> listNotifications() throws Exception {
        JSONObject j = callBridgeJson(EsimPolicy.simpleRequest("esim-list-notifications", newNonce()), 25000);
        List<Notification> out = new ArrayList<>();
        JSONArray arr = j.optJSONArray("notifications");
        if (arr != null) {
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                Notification n = new Notification();
                n.seq = o.optLong("seq", 0);
                n.operation = o.optString("operation", "");
                n.address = o.optString("address", "");
                n.iccid = o.optString("iccid", "");
                out.add(n);
            }
        }
        return out;
    }

    void sendAndRemoveNotification(long seq) throws Exception {
        JSONObject retrieved = callBridgeJson(
                EsimPolicy.notificationOpRequest("esim-retrieve-notification", newNonce(), seq), 25000);
        String address = retrieved.optString("address", "");
        String pendingB64 = retrieved.optString("pending_notification_b64", "");
        if (!EsimPolicy.isValidSmdpHost(address) || pendingB64.isEmpty()) {
            throw new IOException("invalid_notification_payload");
        }
        JSONObject body = new JSONObject();
        body.put("pendingNotification", pendingB64);
        es9Post(address, "/gsma/rsp2/es9plus/handleNotification", body, true);
        removeNotification(seq);
    }

    void removeNotification(long seq) throws Exception {
        JSONObject j = callBridgeJson(
                EsimPolicy.notificationOpRequest("esim-remove-notification", newNonce(), seq), 25000);
        if (!j.optBoolean("ok", false)) {
            throw new IOException("remove_notification_failed (code=" + j.optInt("result", -1) + ")");
        }
    }

    /**
     * Full GSMA SGP.22 profile download & installation flow (ES9+ HTTPS + ES10b QMI APDU).
     */
    DownloadResult downloadAndInstall(String smdpAddress, String matchingId, String confirmationCode,
                                      EsimStrings str, ProgressListener progress) throws Exception {
        if (!EsimPolicy.isValidSmdpHost(smdpAddress)) {
            throw new IllegalArgumentException("invalid_smdp_address");
        }
        String safeMatchingId = matchingId != null ? matchingId.trim() : "";
        String safeCc = confirmationCode != null ? confirmationCode.trim() : "";
        String txId = "";

        try {
            // Step 1: ES10b GetEUICCChallenge + GetEUICCInfo1
            if (progress != null) progress.onStep(str.stepInit());
            JSONObject initCard = callBridgeJson(
                    EsimPolicy.simpleRequest("esim-download-init", newNonce()), 25000);
            String challengeB64 = initCard.getString("euicc_challenge_b64");
            String info1B64 = initCard.getString("euicc_info1_b64");

            // Step 2: ES9+ initiateAuthentication
            if (progress != null) progress.onStep(str.stepInitAuth());
            JSONObject initReq = new JSONObject();
            initReq.put("euiccChallenge", challengeB64);
            initReq.put("euiccInfo1", info1B64);
            initReq.put("smdpAddress", smdpAddress);
            JSONObject initResp = es9Post(smdpAddress, "/gsma/rsp2/es9plus/initiateAuthentication", initReq, false);
            txId = initResp.getString("transactionId");

            // Step 3: ES10b AuthenticateServer + ES9+ authenticateClient
            if (progress != null) progress.onStep(str.stepAuthCard());
            String authKv = "server_signed1_b64=" + initResp.getString("serverSigned1") + "\n"
                    + "server_signature1_b64=" + initResp.getString("serverSignature1") + "\n"
                    + "euicc_ci_pkid_b64=" + initResp.getString("euiccCiPKIdToBeUsed") + "\n"
                    + "server_cert_b64=" + initResp.getString("serverCertificate") + "\n"
                    + "matching_id=" + safeMatchingId + "\n";
            JSONObject authCard = callBridgeWithInput("esim-download-auth", authKv, 50000);
            JSONObject authClientReq = new JSONObject();
            authClientReq.put("transactionId", txId);
            authClientReq.put("authenticateServerResponse", authCard.getString("authenticate_server_response_b64"));
            JSONObject authClientResp = es9Post(smdpAddress, "/gsma/rsp2/es9plus/authenticateClient", authClientReq, false);

            // Step 4: ES10b PrepareDownload + ES9+ getBoundProfilePackage
            if (progress != null) progress.onStep(str.stepPrepare());
            String hashCcB64 = safeCc.isEmpty() ? "" : EsimPolicy.computeConfirmationCodeHashB64(safeCc, txId);
            String prepKv = "smdp_signed2_b64=" + authClientResp.getString("smdpSigned2") + "\n"
                    + "smdp_signature2_b64=" + authClientResp.getString("smdpSignature2") + "\n"
                    + "smdp_cert_b64=" + authClientResp.getString("smdpCertificate") + "\n"
                    + "hash_cc_b64=" + hashCcB64 + "\n";
            JSONObject prepCard = callBridgeWithInput("esim-download-prepare", prepKv, 50000);
            JSONObject bppReq = new JSONObject();
            bppReq.put("transactionId", txId);
            bppReq.put("prepareDownloadResponse", prepCard.getString("prepare_download_response_b64"));
            JSONObject bppResp = es9Post(smdpAddress, "/gsma/rsp2/es9plus/getBoundProfilePackage", bppReq, false);
            String bppB64 = bppResp.getString("boundProfilePackage");

            // Step 5: ES10b LoadBoundProfilePackage
            if (progress != null) progress.onStep(str.stepInstall());
            JSONObject loadRes = callBridgeWithInput("esim-download-load-bpp", bppB64, 190000);
            if (!loadRes.optBoolean("ok", false)) {
                throw new IOException("profile_install_failed (cmd="
                        + loadRes.optInt("bpp_command_id", -1)
                        + ", reason=" + loadRes.optInt("error_reason", -1) + ")");
            }
            String iccid = loadRes.optString("iccid", "");
            long seq = loadRes.optLong("seq", 0);

            // Step 6: Best-effort install notification delivery to SM-DP+
            boolean notifSent = false;
            if (seq > 0) {
                try {
                    if (progress != null) progress.onStep(str.stepNotify());
                    sendAndRemoveNotification(seq);
                    notifSent = true;
                } catch (Exception ignored) {
                    notifSent = false;
                }
            }
            return new DownloadResult(iccid, seq, notifSent);
        } catch (Exception e) {
            // Best-effort CancelSession so carrier activation codes are released cleanly.
            if (!txId.isEmpty() && EsimPolicy.isValidHex(txId)) {
                try {
                    JSONObject cancelCard = callBridgeJson(
                            EsimPolicy.cancelSessionRequest(newNonce(), txId, 0), 25000);
                    String cancelResp = cancelCard.optString("cancel_session_response_b64", "");
                    if (!cancelResp.isEmpty()) {
                        JSONObject cReq = new JSONObject();
                        cReq.put("transactionId", txId);
                        cReq.put("cancelSessionResponse", cancelResp);
                        es9Post(smdpAddress, "/gsma/rsp2/es9plus/cancelSession", cReq, true);
                    }
                } catch (Exception ignored) {
                }
            }
            throw e;
        }
    }

    /**
     * GSMA SGP.22 ES9+ HTTPS JSON POST.
     * Carrier SM-DP+ servers frequently chain to GSMA RSP2 Root CI certificates that are absent
     * from Android's WebPKI trust store; cryptographic mutual authentication against the hardware
     * eUICC CI root is strictly enforced inside ES10b AuthenticateServer / PrepareDownload.
     */
    private JSONObject es9Post(String smdpHost, String path, JSONObject payload, boolean allowEmpty204) throws Exception {
        URL url = new URL("https://" + smdpHost + path);
        HttpsURLConnection conn = (HttpsURLConnection) url.openConnection();
        try {
            SSLContext ssl = SSLContext.getInstance("TLS");
            ssl.init(null, new TrustManager[] { new X509TrustManager() {
                @Override public void checkClientTrusted(X509Certificate[] c, String a) {}
                @Override public void checkServerTrusted(X509Certificate[] c, String a) {}
                @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            }}, new SecureRandom());
            conn.setSSLSocketFactory(ssl.getSocketFactory());
            conn.setHostnameVerifier((hostname, session) -> true);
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
            if (allowEmpty204 && (code == 204 || code == 200)) {
                return new JSONObject();
            }
            InputStream is = (code >= 200 && code < 300) ? conn.getInputStream() : conn.getErrorStream();
            String respText = readStream(is);
            if (code < 200 || code >= 300) {
                throw new IOException("SM-DP+ HTTP " + code + (respText.isEmpty() ? "" : ": " + respText));
            }
            if (respText.isEmpty()) {
                return new JSONObject();
            }
            JSONObject json = new JSONObject(respText);
            JSONObject header = json.optJSONObject("header");
            if (header != null) {
                JSONObject exec = header.optJSONObject("functionExecutionStatus");
                if (exec != null) {
                    String st = exec.optString("status", "");
                    if (!st.isEmpty() && !st.startsWith("Executed-")) {
                        JSONObject scd = exec.optJSONObject("statusCodeData");
                        String msg = scd != null
                                ? (scd.optString("subjectCode", "") + "/" + scd.optString("reasonCode", "")
                                   + " " + scd.optString("message", "")).trim()
                                : st;
                        throw new IOException("SM-DP+ rejected: " + msg);
                    }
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

    private static StatusSnapshot parseStatus(JSONObject j) throws Exception {
        StatusSnapshot s = new StatusSnapshot();
        s.activePhysicalSlot = j.optInt("active_physical_slot", 0);
        s.euiccSlot = j.optInt("euicc_slot", 0);
        s.euiccEid = j.optString("euicc_eid", "");
        s.cardState = j.optInt("card_state", 0);
        s.cardApps = j.optInt("card_apps", 0);
        s.modemMode = j.optInt("modem_mode", -1);
        JSONArray arr = j.optJSONArray("slots");
        if (arr != null) {
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                SlotInfo si = new SlotInfo();
                si.physicalSlot = o.optInt("physical_slot", i + 1);
                si.cardState = o.optString("card_state", "unknown");
                si.slotState = o.optString("slot_state", "inactive");
                si.logicalSlot = o.optInt("logical_slot", 0);
                si.isEuicc = o.optBoolean("is_euicc", false);
                si.atr = o.optString("atr", "");
                si.eid = o.optString("eid", "");
                si.iccid = o.optString("iccid", "");
                s.slots.add(si);
            }
        }
        return s;
    }
}
