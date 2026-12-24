package org.surface.advancedcontrol;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure Java 8 catalog parser and update resolver for online OTA (no external/Android JSON deps
 * so both Android runtime and host JVM unit tests execute identical logic).
 */
public final class OnlineOtaCatalog {
    public static final String DEFAULT_INDEX_URL =
            "https://raw.githubusercontent.com/lhf1a/googlebookos_surface_pro_x/main/ota-delta/ota-index.json";
    public static final String DEFAULT_MIRROR_PREFIX = "https://gh-proxy.com/";

    public static final class VersionEntry {
        public String version = "";
        public String commit = "";
        public String releaseDate = "";
        public String micaBase = "";
        public long superBytes;
        public String superSha256 = "";
        public long espArchiveBytes;
        public String changelogZh = "";
        public String changelogEn = "";
    }

    public static final class DeltaPackage {
        public String kind = ""; // "hpatch-delta" | "super-delta" | "esp" | "full"
        public String fromVersion = "";
        public List<String> fromVersions = new ArrayList<>();
        public String toVersion = "";
        public String fromSuperSha256 = "";
        public String toSuperSha256 = "";
        public String superMode = "";
        public long espPayloadBytes;
        public long superPayloadBytes;
        public String archiveName = "";
        public long archiveBytes;
        public String archiveSha256 = "";
        public String downloadUrl = "";
        public String releasePage = "";
        public int minBridgeVersion = 1;
        public String requiredCapability = "";
    }

    public static final class Catalog {
        public int schema;
        public String repo = "";
        public String latestVersion = "";
        public String latestChangelogZh = "";
        public String latestChangelogEn = "";
        public List<String> mirrors = new ArrayList<>();
        public List<VersionEntry> versions = new ArrayList<>();
        public List<DeltaPackage> hpatchDeltas = new ArrayList<>();
        public List<DeltaPackage> legacyBootstrap = new ArrayList<>();
        public List<DeltaPackage> fullReleases = new ArrayList<>();
    }

    public static final class Resolution {
        public static final String STATUS_UP_TO_DATE = "UP_TO_DATE";
        public static final String STATUS_UPDATE_AVAILABLE = "UPDATE_AVAILABLE";
        public static final String STATUS_FULL_MANUAL = "FULL_MANUAL";
        public static final String STATUS_NO_MATCH = "NO_MATCH";

        public String status = STATUS_NO_MATCH;
        public String targetVersion = "";
        public String changelogZh = "";
        public String changelogEn = "";
        public boolean legacyFallback;
        public DeltaPackage pkg;
        public long referenceFullBytes;
    }

    private OnlineOtaCatalog() {}

    @SuppressWarnings("unchecked")
    public static Catalog parse(String jsonText) {
        Object rootObj = new JsonParser(jsonText).parseValue();
        if (!(rootObj instanceof Map)) {
            throw new IllegalArgumentException("ota-index.json root must be an object");
        }
        Map<String, Object> root = (Map<String, Object>) rootObj;
        Catalog cat = new Catalog();
        cat.schema = asInt(root.get("schema"));
        cat.repo = asStr(root.get("repo"));
        cat.latestVersion = asStr(root.get("latest_version"));
        cat.latestChangelogZh = asStr(root.get("latest_changelog_zh"));
        cat.latestChangelogEn = asStr(root.get("latest_changelog_en"));
        for (Object m : asList(root.get("mirrors"))) {
            String s = asStr(m);
            if (!s.isEmpty()) {
                cat.mirrors.add(s);
            }
        }
        for (Object o : asList(root.get("versions"))) {
            if (!(o instanceof Map)) continue;
            Map<String, Object> m = (Map<String, Object>) o;
            VersionEntry ve = new VersionEntry();
            ve.version = asStr(m.get("version"));
            ve.commit = asStr(m.get("commit"));
            ve.releaseDate = asStr(m.get("release_date"));
            ve.micaBase = asStr(m.get("mica_base"));
            ve.superBytes = asLong(m.get("super_bytes"));
            ve.superSha256 = asStr(m.get("super_sha256")).toLowerCase(Locale.US);
            ve.espArchiveBytes = asLong(m.get("esp_archive_bytes"));
            ve.changelogZh = asStr(m.get("changelog_zh"));
            ve.changelogEn = asStr(m.get("changelog_en"));
            cat.versions.add(ve);
        }
        for (Object o : asList(root.get("hpatch_deltas"))) {
            if (!(o instanceof Map)) continue;
            Map<String, Object> m = (Map<String, Object>) o;
            DeltaPackage dp = new DeltaPackage();
            dp.kind = "hpatch-delta";
            dp.fromVersion = asStr(m.get("from_version"));
            if (!dp.fromVersion.isEmpty()) {
                dp.fromVersions.add(dp.fromVersion);
            }
            dp.toVersion = asStr(m.get("to_version"));
            dp.fromSuperSha256 = asStr(m.get("from_super_sha256")).toLowerCase(Locale.US);
            dp.toSuperSha256 = asStr(m.get("to_super_sha256")).toLowerCase(Locale.US);
            dp.superMode = asStr(m.get("super_mode"));
            dp.espPayloadBytes = asLong(m.get("esp_payload_bytes"));
            dp.superPayloadBytes = asLong(m.get("super_payload_bytes"));
            dp.archiveName = asStr(m.get("archive_name"));
            dp.archiveBytes = asLong(m.get("archive_bytes"));
            dp.archiveSha256 = asStr(m.get("archive_sha256")).toLowerCase(Locale.US);
            dp.downloadUrl = asStr(m.get("download_url"));
            dp.minBridgeVersion = Math.max(2, asInt(m.get("min_bridge_version")));
            dp.requiredCapability = asStr(m.get("required_capability"));
            cat.hpatchDeltas.add(dp);
        }
        for (Object o : asList(root.get("legacy_bootstrap_packages"))) {
            if (!(o instanceof Map)) continue;
            Map<String, Object> m = (Map<String, Object>) o;
            DeltaPackage dp = new DeltaPackage();
            dp.kind = asStr(m.get("package_type"));
            for (Object fv : asList(m.get("from_versions"))) {
                String s = asStr(fv);
                if (!s.isEmpty()) {
                    dp.fromVersions.add(s);
                }
            }
            dp.toVersion = asStr(m.get("to_version"));
            dp.fromSuperSha256 = asStr(m.get("from_super_sha256")).toLowerCase(Locale.US);
            dp.toSuperSha256 = asStr(m.get("to_super_sha256")).toLowerCase(Locale.US);
            dp.archiveName = asStr(m.get("archive_name"));
            dp.archiveBytes = asLong(m.get("archive_bytes"));
            dp.archiveSha256 = asStr(m.get("archive_sha256")).toLowerCase(Locale.US);
            dp.downloadUrl = asStr(m.get("download_url"));
            dp.minBridgeVersion = Math.max(1, asInt(m.get("min_bridge_version")));
            cat.legacyBootstrap.add(dp);
        }
        for (Object o : asList(root.get("full_releases"))) {
            if (!(o instanceof Map)) continue;
            Map<String, Object> m = (Map<String, Object>) o;
            DeltaPackage dp = new DeltaPackage();
            dp.kind = "full";
            dp.toVersion = asStr(m.get("version"));
            dp.archiveName = asStr(m.get("archive_name"));
            dp.releasePage = asStr(m.get("release_page"));
            dp.toSuperSha256 = asStr(m.get("super_sha256")).toLowerCase(Locale.US);
            cat.fullReleases.add(dp);
        }
        return cat;
    }

    public static int compareVersions(String a, String b) {
        int[] pa = parseSemver(a);
        int[] pb = parseSemver(b);
        if (pa == null || pb == null) {
            return (a == null ? "" : a).compareTo(b == null ? "" : b);
        }
        for (int i = 0; i < 3; i++) {
            if (pa[i] != pb[i]) {
                return Integer.compare(pa[i], pb[i]);
            }
        }
        return 0;
    }

    private static int[] parseSemver(String v) {
        if (v == null) return null;
        String s = v.trim();
        if (s.startsWith("v") || s.startsWith("V")) {
            s = s.substring(1);
        }
        int dash = s.indexOf('-');
        if (dash >= 0) {
            s = s.substring(0, dash);
        }
        String[] parts = s.split("\\.");
        if (parts.length < 2) return null;
        int[] out = new int[] {0, 0, 0};
        try {
            for (int i = 0; i < Math.min(3, parts.length); i++) {
                out[i] = Integer.parseInt(parts[i].trim());
            }
            return out;
        } catch (NumberFormatException ignored) {
            return null;
        }
    }

    public static Resolution resolveBestUpdate(
            Catalog catalog,
            String currentVersion,
            String currentSuperSha256,
            int bridgeVersion,
            boolean hasHpatchz) {
        Resolution res = new Resolution();
        res.targetVersion = catalog.latestVersion;
        res.changelogZh = catalog.latestChangelogZh;
        res.changelogEn = catalog.latestChangelogEn;

        String curVer = currentVersion == null ? "" : currentVersion.trim();
        String curSha = currentSuperSha256 == null ? "" : currentSuperSha256.trim().toLowerCase(Locale.US);
        String latestSha = findVersionSuperSha(catalog, catalog.latestVersion);
        res.referenceFullBytes = findReferenceFullBytes(catalog, catalog.latestVersion, curSha, latestSha);

        if (!curVer.isEmpty() && !catalog.latestVersion.isEmpty()
                && compareVersions(curVer, catalog.latestVersion) >= 0
                && (latestSha.isEmpty() || curSha.isEmpty() || curSha.equals(latestSha))) {
            res.status = Resolution.STATUS_UP_TO_DATE;
            return res;
        }

        // 1. Prefer Scheme B HDiffPatch delta when device runtime supports hpatchz (bridge v2+).
        if (bridgeVersion >= 2 && hasHpatchz) {
            DeltaPackage best = null;
            for (DeltaPackage dp : catalog.hpatchDeltas) {
                if (!dp.toVersion.equals(catalog.latestVersion)) continue;
                if (dp.minBridgeVersion > bridgeVersion) continue;
                boolean verMatch = !curVer.isEmpty() && dp.fromVersion.equals(curVer);
                boolean shaMatch = dp.fromSuperSha256.isEmpty() || curSha.isEmpty()
                        || dp.fromSuperSha256.equals(curSha);
                if (verMatch && shaMatch) {
                    if (best == null || dp.archiveBytes < best.archiveBytes) {
                        best = dp;
                    }
                }
            }
            if (best != null) {
                res.status = Resolution.STATUS_UPDATE_AVAILABLE;
                res.pkg = best;
                res.legacyFallback = false;
                return res;
            }
        }

        // 2. Fallback to legacy bootstrap packages supported by bridge v1 (standalone APK on v1.0.0-v1.1.1).
        DeltaPackage bestLegacy = null;
        for (DeltaPackage dp : catalog.legacyBootstrap) {
            if (!dp.toVersion.equals(catalog.latestVersion)) continue;
            if (dp.minBridgeVersion > Math.max(1, bridgeVersion)) continue;
            boolean verMatch = !curVer.isEmpty() && dp.fromVersions.contains(curVer);
            boolean shaMatch = !curSha.isEmpty() && !dp.fromSuperSha256.isEmpty()
                    && dp.fromSuperSha256.equals(curSha);
            if (verMatch || shaMatch) {
                if (shaMatch || dp.fromSuperSha256.isEmpty() || curSha.isEmpty()) {
                    if (bestLegacy == null || dp.archiveBytes < bestLegacy.archiveBytes) {
                        bestLegacy = dp;
                    }
                }
            }
        }
        if (bestLegacy != null) {
            res.status = Resolution.STATUS_UPDATE_AVAILABLE;
            res.pkg = bestLegacy;
            res.legacyFallback = true;
            return res;
        }

        // 3. Final fallback: link to full release page.
        for (DeltaPackage fr : catalog.fullReleases) {
            if (fr.toVersion.equals(catalog.latestVersion)) {
                res.status = Resolution.STATUS_FULL_MANUAL;
                res.pkg = fr;
                return res;
            }
        }
        res.status = Resolution.STATUS_NO_MATCH;
        return res;
    }

    private static String findVersionSuperSha(Catalog cat, String version) {
        for (VersionEntry ve : cat.versions) {
            if (ve.version.equals(version)) {
                return ve.superSha256;
            }
        }
        return "";
    }

    private static long findReferenceFullBytes(Catalog cat, String latestVer, String curSha, String latestSha) {
        if (!curSha.isEmpty() && !latestSha.isEmpty() && !curSha.equals(latestSha)) {
            return 3428843520L; // ~3.2 GiB ota-full baseline for cross-super comparisons
        }
        for (VersionEntry ve : cat.versions) {
            if (ve.version.equals(latestVer) && ve.espArchiveBytes > 0) {
                return ve.espArchiveBytes;
            }
        }
        return 327926214L;
    }

    public static String applyMirror(String url, String mirrorPrefix) {
        if (url == null || url.isEmpty() || mirrorPrefix == null || mirrorPrefix.isEmpty()) {
            return url;
        }
        if (url.startsWith(mirrorPrefix)) {
            return url;
        }
        String p = mirrorPrefix.endsWith("/") ? mirrorPrefix : (mirrorPrefix + "/");
        return p + url;
    }

    private static String asStr(Object o) {
        return o == null ? "" : String.valueOf(o);
    }

    private static int asInt(Object o) {
        if (o instanceof Number) return ((Number) o).intValue();
        try {
            return o == null ? 0 : Integer.parseInt(String.valueOf(o).trim());
        } catch (NumberFormatException ignored) {
            return 0;
        }
    }

    private static long asLong(Object o) {
        if (o instanceof Number) return ((Number) o).longValue();
        try {
            return o == null ? 0L : Long.parseLong(String.valueOf(o).trim());
        } catch (NumberFormatException ignored) {
            return 0L;
        }
    }

    @SuppressWarnings("unchecked")
    private static List<Object> asList(Object o) {
        if (o instanceof List) return (List<Object>) o;
        return Collections.emptyList();
    }

    /** Minimal RFC 8259 JSON parser (pure Java 8). */
    private static final class JsonParser {
        private final String s;
        private int i;

        JsonParser(String s) {
            this.s = s == null ? "" : s;
            this.i = 0;
        }

        Object parseValue() {
            skipWs();
            if (i >= s.length()) throw new IllegalArgumentException("Unexpected end of JSON");
            char c = s.charAt(i);
            if (c == '{') return parseObject();
            if (c == '[') return parseArray();
            if (c == '"') return parseString();
            if (c == 't' && s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (c == 'f' && s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (c == 'n' && s.startsWith("null", i)) { i += 4; return null; }
            if (c == '-' || (c >= '0' && c <= '9')) return parseNumber();
            throw new IllegalArgumentException("Unexpected JSON char '" + c + "' at " + i);
        }

        private Map<String, Object> parseObject() {
            Map<String, Object> map = new LinkedHashMap<>();
            i++; // '{'
            skipWs();
            if (i < s.length() && s.charAt(i) == '}') { i++; return map; }
            while (true) {
                skipWs();
                if (i >= s.length() || s.charAt(i) != '"') {
                    throw new IllegalArgumentException("Expected object key string at " + i);
                }
                String k = parseString();
                skipWs();
                if (i >= s.length() || s.charAt(i) != ':') {
                    throw new IllegalArgumentException("Expected ':' at " + i);
                }
                i++;
                map.put(k, parseValue());
                skipWs();
                if (i >= s.length()) throw new IllegalArgumentException("Unterminated object");
                char ch = s.charAt(i++);
                if (ch == '}') return map;
                if (ch != ',') throw new IllegalArgumentException("Expected ',' or '}' at " + (i - 1));
            }
        }

        private List<Object> parseArray() {
            List<Object> list = new ArrayList<>();
            i++; // '['
            skipWs();
            if (i < s.length() && s.charAt(i) == ']') { i++; return list; }
            while (true) {
                list.add(parseValue());
                skipWs();
                if (i >= s.length()) throw new IllegalArgumentException("Unterminated array");
                char ch = s.charAt(i++);
                if (ch == ']') return list;
                if (ch != ',') throw new IllegalArgumentException("Expected ',' or ']' at " + (i - 1));
            }
        }

        private String parseString() {
            i++; // '"'
            StringBuilder sb = new StringBuilder();
            while (i < s.length()) {
                char c = s.charAt(i++);
                if (c == '"') return sb.toString();
                if (c == '\\') {
                    if (i >= s.length()) throw new IllegalArgumentException("Bad escape");
                    char e = s.charAt(i++);
                    switch (e) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u':
                            if (i + 4 > s.length()) throw new IllegalArgumentException("Bad unicode escape");
                            sb.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                            i += 4;
                            break;
                        default:
                            throw new IllegalArgumentException("Unknown escape \\" + e);
                    }
                } else {
                    sb.append(c);
                }
            }
            throw new IllegalArgumentException("Unterminated string");
        }

        private Number parseNumber() {
            int start = i;
            if (s.charAt(i) == '-') i++;
            while (i < s.length() && s.charAt(i) >= '0' && s.charAt(i) <= '9') i++;
            boolean isFloat = false;
            if (i < s.length() && s.charAt(i) == '.') {
                isFloat = true;
                i++;
                while (i < s.length() && s.charAt(i) >= '0' && s.charAt(i) <= '9') i++;
            }
            if (i < s.length() && (s.charAt(i) == 'e' || s.charAt(i) == 'E')) {
                isFloat = true;
                i++;
                if (i < s.length() && (s.charAt(i) == '+' || s.charAt(i) == '-')) i++;
                while (i < s.length() && s.charAt(i) >= '0' && s.charAt(i) <= '9') i++;
            }
            String num = s.substring(start, i);
            return isFloat ? Double.valueOf(num) : Long.valueOf(num);
        }

        private void skipWs() {
            while (i < s.length()) {
                char c = s.charAt(i);
                if (c == ' ' || c == '\t' || c == '\n' || c == '\r') i++;
                else break;
            }
        }
    }
}
