package org.surface.advancedcontrol;

import android.os.Bundle;
import android.service.euicc.*;
import android.telephony.euicc.*;
import java.io.IOException;
import java.util.concurrent.*;

/** Framework-selected LPA. The QMI mux is below Android; never activate an input implicitly. */
public final class SurfaceEuiccService extends EuiccService {
    private Card card;
    private Provision pending;
    private final ScheduledExecutorService expiry = Executors.newSingleThreadScheduledExecutor();
    private static final int FAILED = (EuiccManager.OPERATION_EUICC_CARD << 24) | EuiccManager.ERROR_INVALID_RESPONSE;
    private static final int UNSUPPORTED = (EuiccManager.OPERATION_SIM_SLOT << 24) | EuiccManager.ERROR_INVALID_PORT;

    @Override public void onCreate() {
        super.onCreate();
        card = new Card(this);
    }

    @Override public void onDestroy() {
        expiry.shutdownNow();
        super.onDestroy();
    }

    private static void check(int slot, int port) throws IOException {
        if (slot != 0 || port != 0) throw new IOException("Unexpected physical slot or port");
    }

    private String ready(int slot) throws Exception {
        check(slot, 0);
        return card.eid();
    }

    private void drop() {
        Provision old = pending;
        pending = null;
        if (old != null) old.cancel();
    }

    private void remember(Provision p) {
        pending = p;
        expiry.schedule(() -> {
            synchronized (Card.IO) { if (pending == p) drop(); }
        }, 120, TimeUnit.SECONDS);
    }

    @Override public String onGetEid(int slot) {
        try { return ready(slot); } catch (Exception e) { return null; }
    }

    private Ber info(int slot) throws Exception {
        String eid = ready(slot);
        byte[] bytes = Card.waitFor(cb -> card.api.requestEuiccInfo2(eid, Runnable::run, cb));
        return Ber.parse(bytes, 0xbf22);
    }

    @Override public EuiccInfo onGetEuiccInfo(int slot) {
        synchronized (Card.IO) {
            try { return new EuiccInfo(info(slot).one(0x84, true).version()); }
            catch (Exception e) { return null; }
        }
    }

    @Override public long onGetAvailableMemoryInBytes(int slot) {
        synchronized (Card.IO) {
            try { return info(slot).one(0x85, true).one(0x82, true).number(); }
            catch (Exception e) { return -1; }
        }
    }

    @Override public GetEuiccProfileInfoListResult onGetEuiccProfileInfoList(int slot) {
        synchronized (Card.IO) {
            try {
                ready(slot);
                return new GetEuiccProfileInfoListResult(RESULT_OK, card.profiles(), false);
            } catch (Exception e) {
                // Inactive != empty. Do not purge embedded subscriptions on a pSIM switch.
                return new GetEuiccProfileInfoListResult(FAILED, null, false);
            }
        }
    }

    interface Change { void apply(String eid) throws Exception; }

    private int change(int slot, Change change) {
        synchronized (Card.IO) {
            try {
                String eid = ready(slot);
                if (pending != null) return (EuiccManager.OPERATION_EUICC_CARD << 24) | EuiccManager.ERROR_OPERATION_BUSY;
                change.apply(eid);
                return RESULT_OK;
            } catch (Card.Inactive e) { return UNSUPPORTED; }
            catch (Exception e) { return FAILED; }
        }
    }

    @Override public int onSwitchToSubscription(int slot, String iccid, boolean force) {
        return onSwitchToSubscriptionWithPort(slot, 0, iccid, force);
    }

    @Override public int onSwitchToSubscriptionWithPort(int slot, int port, String iccid, boolean force) {
        if (port != 0) return UNSUPPORTED;
        return change(slot, id -> card.switchProfile(iccid));
    }

    @Override public int onUpdateSubscriptionNickname(int slot, String iccid, String nickname) {
        String name = nickname == null ? "" : nickname;
        if (!EsimPolicy.isValidIccid(iccid) || !EsimPolicy.isValidNickname(name)) return FAILED;
        return change(slot, id -> Card.<Void>waitFor(cb ->
                card.api.setNickname(id, iccid, name, Runnable::run, cb)));
    }

    @Override public int onDeleteSubscription(int slot, String iccid) {
        if (!EsimPolicy.isValidIccid(iccid)) return FAILED;
        return change(slot, id -> {
            for (EuiccProfileInfo p : card.profiles()) if (iccid.equals(p.getIccid())) {
                if (p.getState() == EuiccProfileInfo.PROFILE_STATE_ENABLED)
                    throw new IOException("Disable profile first");
                Card.<Void>waitFor(cb -> card.api.deleteProfile(id, iccid, Runnable::run, cb));
                return;
            }
            throw new IOException("Profile missing");
        });
    }

    @Override public GetDownloadableSubscriptionMetadataResult onGetDownloadableSubscriptionMetadata(
            int slot, DownloadableSubscription sub, boolean force) {
        return onGetDownloadableSubscriptionMetadata(slot, 0, sub, force);
    }

    @Override public GetDownloadableSubscriptionMetadataResult onGetDownloadableSubscriptionMetadata(
            int slot, int port, DownloadableSubscription sub, boolean force) {
        synchronized (Card.IO) {
            Provision p = null;
            try {
                check(slot, port);
                ready(slot);
                drop();
                p = new Provision(card, sub);
                p.begin();
                DownloadableSubscription verified = p.describe(sub);
                remember(p);
                return new GetDownloadableSubscriptionMetadataResult(RESULT_OK, verified);
            } catch (Exception e) {
                if (p != null) p.cancel();
                return new GetDownloadableSubscriptionMetadataResult(
                        e instanceof Card.Inactive ? UNSUPPORTED : FAILED, null);
            }
        }
    }

    @Override public DownloadSubscriptionResult onDownloadSubscription(int slot, DownloadableSubscription sub,
            boolean enable, boolean force, Bundle bundle) {
        return onDownloadSubscription(slot, 0, sub, enable, force, bundle);
    }

    @Override public DownloadSubscriptionResult onDownloadSubscription(int slot, int port,
            DownloadableSubscription sub, boolean enable, boolean force, Bundle bundle) {
        synchronized (Card.IO) {
            int id = -1;
            Provision p = null;
            try {
                check(slot, port);
                String eid = ready(slot);
                id = card.id();
                if (pending != null && pending.eid.equals(eid)
                        && pending.encoded.equals(sub.getEncodedActivationCode())) {
                    p = pending;
                    pending = null;
                } else {
                    drop();
                    p = new Provision(card, sub);
                    p.begin();
                }
                String cc = sub.getConfirmationCode();
                if (bundle != null && bundle.containsKey(EXTRA_RESOLUTION_CONFIRMATION_CODE))
                    cc = bundle.getString(EXTRA_RESOLUTION_CONFIRMATION_CODE);
                p.install(cc, enable);
                card.refresh();
                return new DownloadSubscriptionResult(RESULT_OK, 0, id);
            } catch (Provision.NeedConfirmation e) {
                remember(p);
                return new DownloadSubscriptionResult(RESULT_RESOLVABLE_ERRORS, RESOLVABLE_ERROR_CONFIRMATION_CODE, id);
            } catch (Exception e) {
                if (p != null) p.cancel();
                int code = e instanceof Card.Inactive ? UNSUPPORTED :
                        (EuiccManager.OPERATION_DOWNLOAD << 24) | (e instanceof IllegalArgumentException ?
                        EuiccManager.ERROR_INVALID_ACTIVATION_CODE : EuiccManager.ERROR_INSTALL_PROFILE);
                return new DownloadSubscriptionResult(code, 0, id);
            }
        }
    }

    @Override public int onEraseSubscriptions(int slot) { return RESULT_FIRST_USER; }
    @Override public int onEraseSubscriptions(int slot, int options) { return RESULT_FIRST_USER; }
    @Override public int onRetainSubscriptionsForFactoryReset(int slot) { return RESULT_FIRST_USER; }
    @Override public int onGetOtaStatus(int slot) { return EuiccManager.EUICC_OTA_STATUS_UNAVAILABLE; }
    @Override public void onStartOtaIfNecessary(int slot, OtaStatusChangedCallback cb) {
        cb.onOtaStatusChanged(EuiccManager.EUICC_OTA_STATUS_UNAVAILABLE);
    }
    @Override public GetDefaultDownloadableSubscriptionListResult onGetDefaultDownloadableSubscriptionList(
            int slot, boolean force) {
        return new GetDefaultDownloadableSubscriptionListResult(RESULT_FIRST_USER, null);
    }
}
