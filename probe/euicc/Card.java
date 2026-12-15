package org.surface.advancedcontrol;

import android.content.Context;
import android.service.euicc.EuiccProfileInfo;
import android.telephony.*;
import android.telephony.euicc.*;
import java.io.IOException;
import java.util.Base64;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

/** One modem, Android physical slot 0 and port 0. Only the selector knows the QMI slot numbers. */
final class Card {
    static final Object IO = new Object();
    private final TelephonyManager phone;
    final EuiccCardManager api;
    private final SubscriptionManager subs;
    final Context app;

    Card(Context context) {
        app = context.getApplicationContext();
        phone = app.getSystemService(TelephonyManager.class);
        api = app.getSystemService(EuiccCardManager.class);
        subs = app.getSystemService(SubscriptionManager.class);
    }

    static final class Inactive extends IOException {}
    interface Call<T> { void start(EuiccCardManager.ResultCallback<T> callback); }

    static <T> T waitFor(Call<T> call) throws Exception { return waitFor(call, 30); }

    static <T> T waitFor(Call<T> call, int seconds) throws Exception {
        CompletableFuture<T> result = new CompletableFuture<>();
        call.start((code, value) -> {
            if (code == EuiccCardManager.RESULT_OK) result.complete(value);
            else result.completeExceptionally(new IOException("eUICC result " + code));
        });
        return result.get(seconds, TimeUnit.SECONDS);
    }

    private UiccCardInfo embedded() throws IOException {
        if (phone.getActiveModemCount() != 1) throw new IOException("Unexpected modem topology");
        for (UiccCardInfo c : phone.getUiccCardsInfo()) {
            if (c.getPhysicalSlotIndex() != 0 || !c.isEuicc() || c.getCardId() < 0) continue;
            if (c.getEid() == null || !c.getEid().matches("[0-9]{32}")) continue;
            for (UiccPortInfo p : c.getPorts()) {
                if (p.isActive() && p.getPortIndex() == 0 && p.getLogicalSlotIndex() == 0) return c;
            }
        }
        throw new Inactive();
    }

    String eid() throws IOException { return embedded().getEid(); }
    int id() throws IOException { return embedded().getCardId(); }

    EuiccManager manager() throws IOException {
        EuiccManager e = app.getSystemService(EuiccManager.class).createForCardId(id());
        if (!e.isEnabled()) throw new IOException("eSIM unavailable");
        return e;
    }

    EuiccProfileInfo[] profiles() throws Exception {
        String eid = eid();
        EuiccProfileInfo[] profiles = waitFor(cb -> api.requestAllProfiles(eid, Runnable::run, cb));
        if (profiles == null) throw new IOException("Profile list unavailable");
        return profiles;
    }

    void switchProfile(String iccid) throws Exception {
        String eid = eid();
        if (iccid == null) {
            for (EuiccProfileInfo p : profiles()) {
                if (p.getState() != EuiccProfileInfo.PROFILE_STATE_ENABLED) continue;
                Card.<Void>waitFor(cb -> api.disableProfile(eid, p.getIccid(), true, Runnable::run, cb));
                return;
            }
            return;
        }
        if (!EsimPolicy.isValidIccid(iccid)) throw new IOException("Invalid ICCID");
        Card.<EuiccProfileInfo>waitFor(cb -> api.switchToProfile(eid, iccid, 0, true, Runnable::run, cb));
    }

    void refresh() {
        try { subs.requestEmbeddedSubscriptionInfoListRefresh(id()); }
        catch (Exception unavailable) { /* Android also refreshes after profile operations. */ }
    }

    int subscription(String iccid) throws Exception {
        int card = id();
        for (int i = 0; i < 8; ++i) {
            List<SubscriptionInfo> list = subs.getAvailableSubscriptionInfoList();
            if (list != null) for (SubscriptionInfo s : list) {
                if (s.isEmbedded() && s.getCardId() == card && iccid.equals(s.getIccId()))
                    return s.getSubscriptionId();
            }
            if (i == 0) refresh();
            Thread.sleep(400);
        }
        throw new IOException("Subscription synchronization pending");
    }

    EuiccNotification[] notifications() throws Exception {
        String eid = eid();
        int events = EuiccNotification.EVENT_INSTALL | EuiccNotification.EVENT_DELETE
                | EuiccNotification.EVENT_ENABLE | EuiccNotification.EVENT_DISABLE;
        return waitFor(cb -> api.listNotifications(eid, events, Runnable::run, cb));
    }

    void remove(int seq) throws Exception {
        String eid = eid();
        Card.<Void>waitFor(cb -> api.removeNotificationFromList(eid, seq, Runnable::run, cb));
    }

    void send(int seq) throws Exception {
        String eid = eid();
        EuiccNotification n = waitFor(cb -> api.retrieveNotification(eid, seq, Runnable::run, cb));
        if (n == null || n.getSeq() != seq || n.getData() == null)
            throw new IOException("Missing notification");
        EsimTransport.post(n.getTargetAddr(), "/gsma/rsp2/es9plus/handleNotification",
                new org.json.JSONObject().put("pendingNotification", Base64.getEncoder().encodeToString(n.getData())), true);
        remove(seq);
    }
}
