package org.surface.advancedcontrol;

import android.app.PendingIntent;
import android.content.*;
import android.service.euicc.EuiccProfileInfo;
import android.telephony.SubscriptionManager;
import android.telephony.euicc.*;
import java.util.*;
import java.util.concurrent.*;
import java.io.IOException;

/** System LUI. Profile changes always go through Android's subscription controller. */
final class EsimClient extends EsimModels {
    private final Card card;

    EsimClient(Context c) { card = new Card(c); }

    StatusSnapshot getStatus() throws Exception {
        StatusSnapshot status = new StatusSnapshot();
        try { status.euiccEid = card.eid(); }
        catch (Card.Inactive inactive) { /* Show the SIM selector, never switch here. */ }
        return status;
    }

    ChipInfo getChipInfo() throws Exception {
        ChipInfo info = new ChipInfo();
        info.eid = card.eid();
        EuiccInfo v = card.manager().getEuiccInfo();
        if (v != null) info.firmwareVersion = v.getOsVersion();
        return info;
    }

    List<Profile> listProfiles() throws Exception {
        synchronized (Card.IO) {
            List<Profile> out = new ArrayList<>();
            for (EuiccProfileInfo item : card.profiles()) {
                Profile p = new Profile();
                p.iccid = item.getIccid();
                p.name = item.getProfileName();
                p.nickname = item.getNickname();
                p.provider = item.getServiceProviderName();
                p.state = item.getState() == EuiccProfileInfo.PROFILE_STATE_ENABLED ? "enabled" : "disabled";
                if (item.getProfileClass() == EuiccProfileInfo.PROFILE_CLASS_TESTING) p.pclass = "test";
                if (item.getProfileClass() == EuiccProfileInfo.PROFILE_CLASS_PROVISIONING) p.pclass = "provisioning";
                out.add(p);
            }
            return out;
        }
    }

    interface Operation { void start(EuiccManager m, PendingIntent done) throws Exception; }

    // Do not hold Card.IO across a framework round trip: EuiccService needs it too.
    private void run(Operation operation, int seconds) throws Exception {
        Context app = card.app;
        String action = app.getPackageName() + ".result." + UUID.randomUUID();
        CompletableFuture<Integer> result = new CompletableFuture<>();
        BroadcastReceiver receiver = new BroadcastReceiver() {
            @Override public void onReceive(Context context, Intent intent) {
                if (action.equals(intent.getAction())) result.complete(getResultCode());
            }
        };
        PendingIntent done = PendingIntent.getBroadcast(app, 0, new Intent(action).setPackage(app.getPackageName()),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_ONE_SHOT);
        app.registerReceiver(receiver, new IntentFilter(action), Context.RECEIVER_NOT_EXPORTED);
        try {
            operation.start(card.manager(), done);
            int code = result.get(seconds, TimeUnit.SECONDS);
            if (code != EuiccManager.EMBEDDED_SUBSCRIPTION_RESULT_OK)
                throw new IOException(code == EuiccManager.EMBEDDED_SUBSCRIPTION_RESULT_RESOLVABLE_ERROR ?
                        "Carrier confirmation required" : "Android eSIM operation failed");
            card.refresh();
        } finally {
            done.cancel();
            app.unregisterReceiver(receiver);
        }
    }

    void enableProfile(String iccid) throws Exception {
        int sub = card.subscription(iccid);
        run((m, done) -> m.switchToSubscription(sub, 0, done), 90);
    }

    void disableProfile(String iccid) throws Exception {
        boolean active = false;
        for (Profile p : listProfiles()) if (iccid.equals(p.iccid) && p.isEnabled()) active = true;
        if (!active) throw new IOException("Active subscription changed");
        run((m, done) -> m.switchToSubscription(SubscriptionManager.INVALID_SUBSCRIPTION_ID, 0, done), 90);
    }

    void deleteProfile(String iccid) throws Exception {
        int sub = card.subscription(iccid);
        run((m, done) -> m.deleteSubscription(sub, done), 90);
    }

    void setNickname(String iccid, String nick) throws Exception {
        if (!EsimPolicy.isValidNickname(nick)) throw new IOException("Invalid nickname");
        int sub = card.subscription(iccid);
        run((m, done) -> m.updateSubscriptionNickname(sub, nick, done), 90);
    }

    List<Notification> listNotifications() throws Exception {
        synchronized (Card.IO) {
            List<Notification> list = new ArrayList<>();
            EuiccNotification[] ns = card.notifications();
            if (ns != null) for (EuiccNotification item : ns) {
                Notification n = new Notification();
                n.seq = item.getSeq();
                n.address = item.getTargetAddr();
                switch (item.getEvent()) {
                    case EuiccNotification.EVENT_INSTALL: n.operation = "install"; break;
                    case EuiccNotification.EVENT_DELETE: n.operation = "delete"; break;
                    case EuiccNotification.EVENT_ENABLE: n.operation = "enable"; break;
                    case EuiccNotification.EVENT_DISABLE: n.operation = "disable"; break;
                    default: continue;
                }
                list.add(n);
            }
            return list;
        }
    }

    void sendAndRemoveNotification(long seq) throws Exception {
        synchronized (Card.IO) { card.send(Math.toIntExact(seq)); }
    }

    void removeNotification(long seq) throws Exception {
        synchronized (Card.IO) { card.remove(Math.toIntExact(seq)); }
    }

    DownloadResult downloadAndInstall(String host, String match, String cc, EsimStrings text,
                                      ProgressListener progress) throws Exception {
        String lpa = EsimPolicy.buildActivationCode(host, match, "", !cc.isEmpty());
        DownloadableSubscription.Builder b = new DownloadableSubscription.Builder(lpa.substring(4));
        if (!cc.isEmpty()) b.setConfirmationCode(cc);
        Set<String> before = new HashSet<>();
        for (Profile p : listProfiles()) before.add(p.iccid);
        progress.onStep(text.stepInstall());
        run((m, done) -> m.downloadSubscription(b.build(), false, done), 420);
        String result = "";
        try {
            for (Profile p : listProfiles()) if (!before.contains(p.iccid)) {
                if (!result.isEmpty()) { result = ""; break; }
                result = p.iccid;
            }
        } catch (Exception pendingRefresh) { /* Never replay a completed download. */ }
        return new DownloadResult(result, 0, false);
    }
}
