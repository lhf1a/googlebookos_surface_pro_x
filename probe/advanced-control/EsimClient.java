package org.surface.advancedcontrol;

import android.content.Context;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONObject;

/** Hardware selector only. No APDU, activation code or eSIM profile commands here. */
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

    StatusSnapshot getStatus() throws Exception {
        JSONObject j = callBridgeJson("esim-status\n" + newNonce() + "\n", 15000);
        return parseStatus(j);
    }

    StatusSnapshot switchSlot(String mode) throws Exception {
        if (!"esim".equals(mode) && !"physical".equals(mode)) throw new IllegalArgumentException("slot");
        JSONObject j = callBridgeJson("esim-switch-slot\n" + newNonce() + "\n" + mode + "\n", 40000);
        StatusSnapshot result = parseStatus(j);
        if (result.euiccSlot != 2 || result.activePhysicalSlot != ("esim".equals(mode) ? 2 : 1))
            throw new IOException("esim_switch_unconfirmed");
        return result;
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
