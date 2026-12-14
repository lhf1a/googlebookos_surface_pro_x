package org.surface.advancedcontrol;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

/** Pure, host-testable GSMA SGP.22 activation code, validation, and bridge request policy. */
final class EsimPolicy {
    static final class ActivationCode {
        final String smdpAddress;
        final String matchingId;
        final String oid;
        final boolean confirmationCodeRequired;

        ActivationCode(String smdpAddress, String matchingId, String oid, boolean confirmationCodeRequired) {
            this.smdpAddress = smdpAddress;
            this.matchingId = matchingId;
            this.oid = oid;
            this.confirmationCodeRequired = confirmationCodeRequired;
        }
    }

    private EsimPolicy() {}

    static boolean isValidIccid(String iccid) {
        if (iccid == null) {
            return false;
        }
        int len = iccid.length();
        if (len < 10 || len > 20) {
            return false;
        }
        for (int i = 0; i < len; i++) {
            char c = iccid.charAt(i);
            if (c < '0' || c > '9') {
                return false;
            }
        }
        return true;
    }

    static boolean isValidSlotMode(String mode) {
        return "physical".equals(mode) || "esim".equals(mode);
    }

    static boolean isValidNickname(String nick) {
        if (nick == null) {
            return false;
        }
        if (nick.getBytes(StandardCharsets.UTF_8).length > 64) {
            return false;
        }
        for (int i = 0; i < nick.length(); i++) {
            char c = nick.charAt(i);
            if (c < 0x20 || c == 0x7f) {
                return false;
            }
        }
        return true;
    }

    static boolean isValidSmdpHost(String host) {
        if (host == null) {
            return false;
        }
        String trimmed = host.trim();
        if (trimmed.isEmpty() || trimmed.length() > 253) {
            return false;
        }
        if (trimmed.contains("://") || trimmed.contains("/") || trimmed.contains("?")
                || trimmed.contains("#") || trimmed.contains("@") || trimmed.contains("\\")) {
            return false;
        }
        // Allow hostname[:port]
        String hostPart = trimmed;
        int colon = trimmed.lastIndexOf(':');
        if (colon > 0) {
            String portStr = trimmed.substring(colon + 1);
            if (portStr.isEmpty() || portStr.length() > 5) {
                return false;
            }
            for (int i = 0; i < portStr.length(); i++) {
                char c = portStr.charAt(i);
                if (c < '0' || c > '9') {
                    return false;
                }
            }
            int port = Integer.parseInt(portStr);
            if (port < 1 || port > 65535) {
                return false;
            }
            hostPart = trimmed.substring(0, colon);
        }
        if (hostPart.isEmpty() || hostPart.startsWith(".") || hostPart.endsWith(".")
                || hostPart.startsWith("-") || hostPart.endsWith("-")) {
            return false;
        }
        for (int i = 0; i < hostPart.length(); i++) {
            char c = hostPart.charAt(i);
            boolean ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
                    || (c >= '0' && c <= '9') || c == '.' || c == '-';
            if (!ok) {
                return false;
            }
        }
        return hostPart.contains(".");
    }

    static boolean isValidHex(String hex) {
        if (hex == null || hex.isEmpty() || (hex.length() % 2) != 0 || hex.length() > 256) {
            return false;
        }
        for (int i = 0; i < hex.length(); i++) {
            char c = hex.charAt(i);
            boolean ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!ok) {
                return false;
            }
        }
        return true;
    }

    /**
     * Parses a GSMA SGP.22 Activation Code string:
     * LPA:1$<SM-DP+ Address>$<MatchingID>[$<OID>[$<ConfirmationCodeRequiredFlag>]]
     */
    static ActivationCode parseActivationCode(String raw) {
        if (raw == null) {
            throw new IllegalArgumentException("empty_activation_code");
        }
        String s = raw.trim();
        if (s.isEmpty()) {
            throw new IllegalArgumentException("empty_activation_code");
        }
        String upper = s.toUpperCase(Locale.ROOT);
        if (!upper.startsWith("LPA:1$")) {
            throw new IllegalArgumentException("activation_code_must_start_with_LPA:1$");
        }
        String rest = s.substring(6);
        String[] parts = rest.split("\\$", -1);
        if (parts.length < 2) {
            throw new IllegalArgumentException("activation_code_missing_fields");
        }
        String smdp = parts[0].trim();
        String matchingId = parts[1].trim();
        String oid = parts.length >= 3 ? parts[2].trim() : "";
        boolean ccReq = parts.length >= 4 && "1".equals(parts[3].trim());
        if (!isValidSmdpHost(smdp)) {
            throw new IllegalArgumentException("invalid_smdp_address");
        }
        if (matchingId.length() > 256 || matchingId.contains("\n") || matchingId.contains("\r")) {
            throw new IllegalArgumentException("invalid_matching_id");
        }
        return new ActivationCode(smdp, matchingId, oid, ccReq);
    }

    /** Null-safe activation code parser (returns null if raw is not a valid LPA:1$... string). */
    static ActivationCode parseLpaCode(String raw) {
        try {
            return parseActivationCode(raw);
        } catch (Exception e) {
            return null;
        }
    }

    /** Formats a validated canonical GSMA SGP.22 LPA:1$... activation code string. */
    static String buildActivationCode(String smdp, String matchingId, String oid, boolean ccReq) {
        String host = smdp != null ? smdp.trim() : "";
        String match = matchingId != null ? matchingId.trim() : "";
        String o = oid != null ? oid.trim() : "";
        if (!isValidSmdpHost(host)) {
            throw new IllegalArgumentException("invalid_smdp_address");
        }
        if (match.length() > 256 || match.contains("$") || match.contains("\n") || match.contains("\r")) {
            throw new IllegalArgumentException("invalid_matching_id");
        }
        if (o.length() > 128 || o.contains("$") || o.contains("\n") || o.contains("\r")) {
            throw new IllegalArgumentException("invalid_oid");
        }
        StringBuilder sb = new StringBuilder("LPA:1$").append(host).append('$').append(match);
        if (!o.isEmpty() || ccReq) {
            sb.append('$').append(o);
            if (ccReq) sb.append("$1");
        }
        return sb.toString();
    }

    /** Parses the local activation-code vault (strictly validated iccid=LPA:1$... lines). */
    static Map<String, String> parseTransferVault(String text) {
        Map<String, String> out = new LinkedHashMap<>();
        if (text == null || text.isEmpty()) return out;
        for (String line : text.split("\n")) {
            String trimmed = line.trim();
            if (trimmed.isEmpty() || trimmed.startsWith("#")) continue;
            int eq = trimmed.indexOf('=');
            if (eq <= 0 || eq >= trimmed.length() - 1) continue;
            String iccid = trimmed.substring(0, eq).trim();
            String lpa = trimmed.substring(eq + 1).trim();
            if (isValidIccid(iccid) && parseLpaCode(lpa) != null) {
                out.put(iccid, lpa);
            }
        }
        return out;
    }

    /** Serializes validated ICCID -> LPA:1$... mappings for private on-device storage. */
    static String serializeTransferVault(Map<String, String> map) {
        if (map == null || map.isEmpty()) return "";
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, String> e : map.entrySet()) {
            String iccid = e.getKey() != null ? e.getKey().trim() : "";
            String lpa = e.getValue() != null ? e.getValue().trim() : "";
            if (isValidIccid(iccid) && parseLpaCode(lpa) != null) {
                sb.append(iccid).append('=').append(lpa).append('\n');
            }
        }
        return sb.toString();
    }

    /**
     * GSMA SGP.22 §5.7.16 confirmation code hash:
     * hashCc = SHA-256(SHA-256(UTF8(confirmationCode)) || transactionIdBytes)
     */
    static String computeConfirmationCodeHashB64(String confirmationCode, String transactionIdHex) throws Exception {
        if (confirmationCode == null || confirmationCode.isEmpty()) {
            return "";
        }
        if (!isValidHex(transactionIdHex)) {
            throw new IllegalArgumentException("invalid_transaction_id");
        }
        byte[] txBytes = hexToBytes(transactionIdHex);
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        byte[] inner = sha.digest(confirmationCode.getBytes(StandardCharsets.UTF_8));
        sha.reset();
        sha.update(inner);
        sha.update(txBytes);
        byte[] outer = sha.digest();
        return Base64.getEncoder().encodeToString(outer);
    }

    static byte[] hexToBytes(String hex) {
        if (!isValidHex(hex)) {
            throw new IllegalArgumentException("invalid_hex");
        }
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = Character.digit(hex.charAt(i * 2), 16);
            int lo = Character.digit(hex.charAt(i * 2 + 1), 16);
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }

    static String formatEid(String eid) {
        if (eid == null || eid.isEmpty()) {
            return "";
        }
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < eid.length(); i++) {
            if (i > 0 && (i % 4) == 0) {
                sb.append(' ');
            }
            sb.append(eid.charAt(i));
        }
        return sb.toString();
    }

    static String simpleRequest(String cmd, String nonce) {
        return cmd + "\n" + nonce + "\n";
    }

    static String switchSlotRequest(String nonce, String mode) {
        if (!isValidSlotMode(mode)) {
            throw new IllegalArgumentException("invalid_slot_mode");
        }
        return "esim-switch-slot\n" + nonce + "\n" + mode + "\n";
    }

    static String profileOpRequest(String cmd, String nonce, String iccid) {
        if (!isValidIccid(iccid)) {
            throw new IllegalArgumentException("invalid_iccid");
        }
        return cmd + "\n" + nonce + "\n" + iccid + "\n";
    }

    static String setNicknameRequest(String nonce, String iccid, String nickname) {
        if (!isValidIccid(iccid) || !isValidNickname(nickname)) {
            throw new IllegalArgumentException("invalid_arguments");
        }
        return "esim-set-nickname\n" + nonce + "\n" + iccid + "\n" + nickname + "\n";
    }

    static String notificationOpRequest(String cmd, String nonce, long seq) {
        if (seq < 0) {
            throw new IllegalArgumentException("invalid_seq");
        }
        return cmd + "\n" + nonce + "\n" + seq + "\n";
    }

    static String cancelSessionRequest(String nonce, String txIdHex, int reason) {
        if (!isValidHex(txIdHex) || reason < 0 || reason > 255) {
            throw new IllegalArgumentException("invalid_arguments");
        }
        return "esim-cancel-session\n" + nonce + "\n" + txIdHex + "\n" + reason + "\n";
    }
}
