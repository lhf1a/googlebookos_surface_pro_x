package org.surface.advancedcontrol;

import android.telephony.UiccAccessRule;
import android.telephony.euicc.*;
import android.service.euicc.EuiccProfileInfo;
import org.json.JSONObject;
import java.io.IOException;
import java.util.*;

/** One ES9+ transaction. Android's EuiccCardManager handles ES10 and BPP transport. */
final class Provision {
    static final class NeedConfirmation extends IOException {}
    final Card card;
    final String eid;
    final String encoded;
    private final EsimPolicy.ActivationCode ac;
    private String tx;
    private JSONObject server;
    private Ber metadata;
    private boolean consumed;
    private static final String ROOT = "/gsma/rsp2/es9plus/";

    Provision(Card c, DownloadableSubscription sub) throws Exception {
        card = c;
        eid = card.eid();
        encoded = sub.getEncodedActivationCode();
        if (encoded == null) throw new IllegalArgumentException("Activation code missing");
        ac = EsimPolicy.parseActivationCode(encoded.startsWith("1$") ? "LPA:" + encoded : encoded);
    }

    private byte[] field(JSONObject o, String key) throws Exception {
        byte[] decoded = Base64.getDecoder().decode(o.getString(key));
        if (decoded.length == 0) throw new IOException("Missing protocol field");
        return decoded;
    }

    private String b64(byte[] v) throws IOException {
        if (v == null || v.length == 0) throw new IOException("Empty card response");
        return Base64.getEncoder().encodeToString(v);
    }

    private JSONObject post(String op, JSONObject body) throws Exception {
        JSONObject reply = EsimTransport.post(ac.smdpAddress, ROOT + op, body, false);
        if (tx != null && !tx.equalsIgnoreCase(reply.getString("transactionId")))
            throw new IOException("Transaction mismatch");
        return reply;
    }

    void begin() throws Exception {
        byte[] challenge = Card.waitFor(cb -> card.api.requestEuiccChallenge(eid, Runnable::run, cb));
        byte[] info = Card.waitFor(cb -> card.api.requestEuiccInfo1(eid, Runnable::run, cb));
        JSONObject a = post("initiateAuthentication", new JSONObject()
                .put("euiccChallenge", b64(challenge)).put("euiccInfo1", b64(info))
                .put("smdpAddress", ac.smdpAddress));
        tx = a.getString("transactionId");
        if (!EsimPolicy.isValidHex(tx)) throw new IOException("Invalid transaction");
        byte[] signed = field(a, "serverSigned1"), signature = field(a, "serverSignature1");
        byte[] key = field(a, "euiccCiPKIdToBeUsed"), cert = field(a, "serverCertificate");
        byte[] auth = Card.waitFor(cb -> card.api.authenticateServer(eid, ac.matchingId, signed,
                signature, key, cert, Runnable::run, cb));
        server = post("authenticateClient", new JSONObject().put("transactionId", tx)
                .put("authenticateServerResponse", b64(auth)));
        metadata = Ber.parse(field(server, "profileMetadata"), 0xbf25);
        metadata.iccid();
        // Policy rules need a dedicated validation and consent flow. Never accept silently.
        Ber policy = metadata.one(0x99, false);
        if (policy != null) for (int i=1; i<policy.value.length; ++i)
            if (policy.value[i] != 0) throw new IOException("Profile policy not supported");
    }

    DownloadableSubscription describe(DownloadableSubscription request) throws Exception {
        // Only use rules from carrier metadata, not ones supplied by the calling app.
        List<UiccAccessRule> rules = new ArrayList<>();
        Ber group = metadata.one(0xbf76, false);
        if (group != null) for (Ber entry : group.children()) {
            if (entry.tag != 0xe2) throw new IOException("Invalid carrier rule");
            Ber ref = entry.one(0xe1, true);
            byte[] hash = ref.one(0xc1, true).value;
            if (hash.length != 20 && hash.length != 32) throw new IOException("Invalid signer");
            Ber pkg = ref.one(0xca, false);
            if (pkg != null && !pkg.text().matches("[a-zA-Z0-9_.]+")) throw new IOException("Invalid package");
            Ber access = entry.one(0xe3, true).one(0xdb, true);
            if (access.value.length != 8) throw new IOException("Invalid access type");
            rules.add(new UiccAccessRule(hash, pkg == null ? null : pkg.text(), access.number()));
        }
        Ber carrier = metadata.one(0x91, false);
        return new DownloadableSubscription.Builder(request)
                .setCarrierName(carrier == null ? "" : carrier.text()).setAccessRules(rules).build();
    }

    void install(String confirmation, boolean enable) throws Exception {
        if (!eid.equals(card.eid())) throw new IOException("Card changed");
        String iccid = metadata.iccid();
        for (EuiccProfileInfo profile : card.profiles())
            if (iccid.equals(profile.getIccid())) throw new IOException("Already installed");
        byte[] signed = field(server, "smdpSigned2"), signature = field(server, "smdpSignature2");
        byte[] cert = field(server, "smdpCertificate");
        Ber requires = Ber.parse(signed, 0x30).one(0x01, false);
        boolean cc = ac.confirmationCodeRequired || (requires != null && requires.number() != 0);
        if (cc && (confirmation == null || confirmation.isEmpty())) throw new NeedConfirmation();
        byte[] hash = confirmation == null || confirmation.isEmpty() ? null :
                Base64.getDecoder().decode(EsimPolicy.computeConfirmationCodeHashB64(confirmation, tx));
        byte[] prep = Card.waitFor(cb -> card.api.prepareDownload(eid, hash, signed,
                signature, cert, Runnable::run, cb), 60);
        JSONObject b = post("getBoundProfilePackage", new JSONObject().put("transactionId", tx)
                .put("prepareDownloadResponse", b64(prep)));
        byte[] bpp = field(b, "boundProfilePackage");
        // Never cancel or replay if the result of a one-shot install is uncertain.
        consumed = true;
        byte[] result = Card.waitFor(cb -> card.api.loadBoundProfilePackage(eid, bpp, Runnable::run, cb), 180);
        Ber data = Ber.parse(result, 0xbf37).one(0xbf27, true);
        Ber notification = data.one(0xbf2f, true);
        try { card.send(Math.toIntExact(notification.one(0x80, true).number())); }
        catch (Exception pending) { /* Keep the notification for manual retry. */ }
        boolean installed = false;
        for (EuiccProfileInfo p : card.profiles()) if (iccid.equals(p.getIccid())) installed = true;
        if (!installed) throw new IOException("Profile not present after installation");
        if (enable) card.switchProfile(iccid);
    }

    void cancel() {
        if (consumed || !EsimPolicy.isValidHex(tx)) return;
        consumed = true;
        try {
            if (!eid.equals(card.eid())) return;
            byte[] response = Card.waitFor(cb -> card.api.cancelSession(eid, EsimPolicy.hexToBytes(tx),
                    EuiccCardManager.CANCEL_REASON_POSTPONED, Runnable::run, cb));
            EsimTransport.post(ac.smdpAddress, ROOT + "cancelSession", new JSONObject()
                    .put("transactionId", tx).put("cancelSessionResponse", b64(response)), true);
        } catch (Exception ignored) { /* No session material in logs. */ }
    }
}
