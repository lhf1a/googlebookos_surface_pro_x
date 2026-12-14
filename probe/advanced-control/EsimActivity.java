package org.surface.advancedcontrol;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Material You SIM & eSIM management screen (dual-slot switch + GSMA SGP.22 LPA + QR import/export). */
public final class EsimActivity extends Activity {
    private static final int REQ_SCAN_QR_DOWNLOAD = 3201;
    private static final int REQ_PICK_IMG_DOWNLOAD = 3202;
    private static final int REQ_SCAN_QR_BIND = 3203;
    private static final int REQ_PICK_IMG_BIND = 3204;
    private static final int REQ_SAVE_QR_PNG = 3205;

    private SettingsTheme theme;
    private EsimStrings str;
    private EsimClient client;
    private final ExecutorService io = Executors.newSingleThreadExecutor();

    private FrameLayout rootSlot;
    private boolean busy;
    private String busyMessage = "";
    private String bannerText = "";
    private boolean bannerIsError;
    private boolean showSystemProfiles;

    private EsimClient.StatusSnapshot status;
    private EsimClient.ChipInfo chipInfo;
    private List<EsimClient.Profile> profiles = new ArrayList<>();
    private List<EsimClient.Notification> notifications = new ArrayList<>();
    private Map<String, String> transferVault = new LinkedHashMap<>();
    private String pendingBindIccid = "";
    private String pendingBindLabel = "";
    private String pendingSaveQrPayload = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        theme = new SettingsTheme(this);
        str = new EsimStrings(getResources().getConfiguration().getLocales().get(0));
        client = new EsimClient(this);
        theme.styleSystemBars(this);

        FrameLayout outer = new FrameLayout(this);
        outer.setBackgroundColor(theme.bg);
        rootSlot = new FrameLayout(this);
        int maxColWidth = Math.min(getResources().getDisplayMetrics().widthPixels, theme.dp(760));
        outer.addView(rootSlot, new FrameLayout.LayoutParams(
                maxColWidth, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.CENTER_HORIZONTAL));
        outer.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            }
            return insets;
        });
        setContentView(outer);
        loadTransferVault();
        render();
        reloadAll(false);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (resultCode != RESULT_OK || data == null) return;
        if (requestCode == REQ_SCAN_QR_DOWNLOAD) {
            String qr = data.getStringExtra(QrScanActivity.EXTRA_QR_TEXT);
            handleImportedQrText(qr, false);
        } else if (requestCode == REQ_PICK_IMG_DOWNLOAD && data.getData() != null) {
            decodePickedQrImage(data.getData(), false);
        } else if (requestCode == REQ_SCAN_QR_BIND) {
            String qr = data.getStringExtra(QrScanActivity.EXTRA_QR_TEXT);
            handleImportedQrText(qr, true);
        } else if (requestCode == REQ_PICK_IMG_BIND && data.getData() != null) {
            decodePickedQrImage(data.getData(), true);
        } else if (requestCode == REQ_SAVE_QR_PNG && data.getData() != null) {
            saveQrPngToUri(data.getData(), pendingSaveQrPayload);
        }
    }

    @Override
    protected void onDestroy() {
        io.shutdownNow();
        super.onDestroy();
    }

    private void reloadAll(boolean keepBanner) {
        if (busy) return;
        busy = true;
        busyMessage = str.busyWorking();
        if (!keepBanner) {
            bannerText = "";
            bannerIsError = false;
        }
        render();
        io.execute(() -> {
            EsimClient.StatusSnapshot nextStatus = null;
            EsimClient.ChipInfo nextChip = null;
            List<EsimClient.Profile> nextProfiles = new ArrayList<>();
            List<EsimClient.Notification> nextNotifs = new ArrayList<>();
            String err = null;
            try {
                nextStatus = client.getStatus();
                if (nextStatus.isOnEsim()) {
                    try { nextChip = client.getChipInfo(); } catch (Exception ignored) {}
                    try { nextProfiles = client.listProfiles(); } catch (Exception ignored) {}
                    try { nextNotifs = client.listNotifications(); } catch (Exception ignored) {}
                }
            } catch (Exception e) {
                err = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
            }
            final EsimClient.StatusSnapshot fStatus = nextStatus;
            final EsimClient.ChipInfo fChip = nextChip;
            final List<EsimClient.Profile> fProfiles = nextProfiles;
            final List<EsimClient.Notification> fNotifs = nextNotifs;
            final String fErr = err;
            runOnUiThread(() -> {
                busy = false;
                busyMessage = "";
                if (fStatus != null) {
                    status = fStatus;
                    chipInfo = fChip;
                    profiles = fProfiles;
                    notifications = fNotifs;
                }
                if (fErr != null) {
                    bannerText = fErr;
                    bannerIsError = true;
                }
                render();
            });
        });
    }

    private void switchSlot(String mode) {
        if (busy) return;
        busy = true;
        busyMessage = str.busySwitching();
        bannerText = "";
        bannerIsError = false;
        render();
        io.execute(() -> {
            try {
                client.switchSlot(mode);
                runOnUiThread(() -> {
                    busy = false;
                    bannerText = str.switchedToSlot("esim".equals(mode));
                    bannerIsError = false;
                    reloadAll(true);
                });
            } catch (Exception e) {
                String msg = e.getMessage() != null ? e.getMessage() : "switch_failed";
                runOnUiThread(() -> {
                    busy = false;
                    busyMessage = "";
                    bannerText = msg;
                    bannerIsError = true;
                    render();
                });
            }
        });
    }

    private void runProfileOp(Runnable op, String successMsg) {
        if (busy) return;
        busy = true;
        busyMessage = str.busyWorking();
        bannerText = "";
        bannerIsError = false;
        render();
        io.execute(() -> {
            try {
                op.run();
                runOnUiThread(() -> {
                    busy = false;
                    bannerText = successMsg;
                    bannerIsError = false;
                    reloadAll(true);
                });
            } catch (Exception e) {
                String msg = e.getMessage() != null ? e.getMessage() : "operation_failed";
                runOnUiThread(() -> {
                    busy = false;
                    busyMessage = "";
                    bannerText = msg;
                    bannerIsError = true;
                    render();
                });
            }
        });
    }

    private void openDownloadDialog() {
        openDownloadDialog(null);
    }

    private void openDownloadDialog(String prefillLpa) {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        int pad = theme.dp(20);
        form.setPadding(pad, theme.dp(10), pad, theme.dp(4));

        EsimPolicy.ActivationCode preAc = prefillLpa != null ? EsimPolicy.parseLpaCode(prefillLpa) : null;

        TextView desc = new TextView(this);
        desc.setText(preAc != null ? str.qrImportedHint(preAc.confirmationCodeRequired) : str.downloadDialogDesc());
        desc.setTextColor(preAc != null ? theme.primary : theme.textSecondary);
        desc.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        form.addView(desc, marginBottom(10));

        EditText lpaInput = buildEditText(str.activationCodeHint());
        EditText smdpInput = buildEditText(str.smdpHint());
        EditText matchInput = buildEditText(str.matchingIdHint());
        EditText ccInput = buildEditText(str.confirmCodeHint());

        lpaInput.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) {
                EsimPolicy.ActivationCode ac = EsimPolicy.parseLpaCode(s.toString());
                if (ac != null) {
                    smdpInput.setText(ac.smdpAddress);
                    matchInput.setText(ac.matchingId);
                }
            }
        });

        if (preAc != null) {
            lpaInput.setText(prefillLpa.trim());
            smdpInput.setText(preAc.smdpAddress);
            matchInput.setText(preAc.matchingId);
        }

        CheckBox saveCheck = new CheckBox(this);
        saveCheck.setText(str.saveCodeForTransfer());
        saveCheck.setTextColor(theme.textSecondary);
        saveCheck.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        saveCheck.setChecked(true);

        form.addView(lpaInput, marginBottom(10));
        form.addView(smdpInput, marginBottom(10));
        form.addView(matchInput, marginBottom(10));
        form.addView(ccInput, marginBottom(8));
        form.addView(saveCheck, marginBottom(4));

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(str.downloadDialogTitle())
                .setView(form)
                .setNegativeButton(str.cancel(), null)
                .setPositiveButton(str.startDownload(), (d, w) -> {
                    String lpaRaw = lpaInput.getText().toString().trim();
                    String smdp = smdpInput.getText().toString().trim();
                    String matchId = matchInput.getText().toString().trim();
                    String cc = ccInput.getText().toString().trim();
                    String oid = "";
                    boolean ccReq = !cc.isEmpty();
                    if (!lpaRaw.isEmpty()) {
                        EsimPolicy.ActivationCode parsed = EsimPolicy.parseLpaCode(lpaRaw);
                        if (parsed != null) {
                            if (smdp.isEmpty()) smdp = parsed.smdpAddress;
                            if (matchId.isEmpty()) matchId = parsed.matchingId;
                            oid = parsed.oid;
                            ccReq = parsed.confirmationCodeRequired || ccReq;
                        } else if (smdp.isEmpty()) {
                            bannerText = str.qrNotLpaCode();
                            bannerIsError = true;
                            render();
                            return;
                        }
                    }
                    String canonicalLpa = "";
                    if (saveCheck.isChecked()) {
                        try {
                            canonicalLpa = EsimPolicy.buildActivationCode(smdp, matchId, oid, ccReq);
                        } catch (Exception ignored) {}
                    }
                    startDownload(smdp, matchId, cc, canonicalLpa);
                })
                .create();

        // Quick QR import buttons inside dialog
        LinearLayout qrRow = new LinearLayout(this);
        qrRow.setOrientation(LinearLayout.HORIZONTAL);
        qrRow.addView(buildPillButton(str.scanQrBtn(), false, () -> {
            dialog.dismiss();
            launchQrScanner(REQ_SCAN_QR_DOWNLOAD);
        }));
        qrRow.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        qrRow.addView(buildPillButton(str.importQrImageBtn(), false, () -> {
            dialog.dismiss();
            launchQrImagePicker(REQ_PICK_IMG_DOWNLOAD);
        }));
        form.addView(qrRow, 1, marginBottom(12));

        dialog.show();
    }

    private void startDownload(String smdp, String matchId, String cc, String saveLpaIfOk) {
        if (busy) return;
        busy = true;
        busyMessage = str.stepInit();
        bannerText = "";
        bannerIsError = false;
        render();
        io.execute(() -> {
            try {
                EsimClient.DownloadResult res = client.downloadAndInstall(
                        smdp, matchId, cc, str,
                        step -> runOnUiThread(() -> {
                            busyMessage = step;
                            render();
                        }));
                if (saveLpaIfOk != null && !saveLpaIfOk.isEmpty() && EsimPolicy.isValidIccid(res.iccid)) {
                    putVaultEntry(res.iccid, saveLpaIfOk);
                }
                runOnUiThread(() -> {
                    busy = false;
                    busyMessage = "";
                    bannerText = str.downloadSuccess(res.iccid);
                    bannerIsError = false;
                    reloadAll(true);
                });
            } catch (Exception e) {
                String msg = e.getMessage() != null ? e.getMessage() : "download_failed";
                runOnUiThread(() -> {
                    busy = false;
                    busyMessage = "";
                    bannerText = msg;
                    bannerIsError = true;
                    render();
                });
            }
        });
    }

    private void launchQrScanner(int reqCode) {
        try {
            startActivityForResult(new Intent(this, QrScanActivity.class), reqCode);
        } catch (Exception e) {
            bannerText = str.cameraUnavailable();
            bannerIsError = true;
            render();
        }
    }

    private void launchQrImagePicker(int reqCode) {
        Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        pick.addCategory(Intent.CATEGORY_OPENABLE);
        pick.setType("image/*");
        try {
            startActivityForResult(pick, reqCode);
        } catch (Exception e) {
            bannerText = str.qrDecodeFailed();
            bannerIsError = true;
            render();
        }
    }

    private void decodePickedQrImage(Uri uri, boolean forBind) {
        if (busy) return;
        busy = true;
        busyMessage = str.decodingQrImage();
        bannerText = "";
        bannerIsError = false;
        render();
        io.execute(() -> {
            String decoded = QrScanActivity.decodeQrFromUri(this, uri);
            runOnUiThread(() -> {
                busy = false;
                busyMessage = "";
                handleImportedQrText(decoded, forBind);
            });
        });
    }

    private void handleImportedQrText(String decoded, boolean forBind) {
        if (decoded == null || decoded.trim().isEmpty()) {
            bannerText = str.qrDecodeFailed();
            bannerIsError = true;
            render();
            return;
        }
        EsimPolicy.ActivationCode ac = EsimPolicy.parseLpaCode(decoded);
        if (ac == null) {
            bannerText = str.qrNotLpaCode();
            bannerIsError = true;
            render();
            return;
        }
        String canonical = EsimPolicy.buildActivationCode(
                ac.smdpAddress, ac.matchingId, ac.oid, ac.confirmationCodeRequired);
        if (forBind && EsimPolicy.isValidIccid(pendingBindIccid)) {
            putVaultEntry(pendingBindIccid, canonical);
            bannerText = str.bindLpaSavedMsg();
            bannerIsError = false;
            render();
            showTransferQrForIccid(pendingBindLabel, pendingBindIccid, null, null);
        } else {
            render();
            openDownloadDialog(canonical);
        }
    }

    private File transferVaultFile() {
        return new File(getFilesDir(), "esim_transfer_codes.txt");
    }

    private void loadTransferVault() {
        File f = transferVaultFile();
        if (!f.isFile()) {
            transferVault = new LinkedHashMap<>();
            return;
        }
        try {
            String raw = new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8);
            transferVault = EsimPolicy.parseTransferVault(raw);
        } catch (Exception e) {
            transferVault = new LinkedHashMap<>();
        }
    }

    private synchronized void saveTransferVault() {
        File f = transferVaultFile();
        File tmp = new File(getFilesDir(), "esim_transfer_codes.tmp");
        try {
            byte[] data = EsimPolicy.serializeTransferVault(transferVault).getBytes(StandardCharsets.UTF_8);
            try (FileOutputStream fos = new FileOutputStream(tmp)) {
                fos.write(data);
                fos.getFD().sync();
            }
            tmp.setReadable(false, false);
            tmp.setReadable(true, true);
            tmp.setWritable(false, false);
            tmp.setWritable(true, true);
            if (!tmp.renameTo(f)) {
                try (FileOutputStream fos = new FileOutputStream(f)) {
                    fos.write(data);
                }
                tmp.delete();
            }
        } catch (Exception ignored) {
            tmp.delete();
        }
    }

    private synchronized void putVaultEntry(String iccid, String lpa) {
        if (!EsimPolicy.isValidIccid(iccid) || EsimPolicy.parseLpaCode(lpa) == null) return;
        transferVault.put(iccid, lpa.trim());
        saveTransferVault();
    }

    private synchronized void removeVaultEntry(String iccid) {
        if (iccid == null) return;
        transferVault.remove(iccid);
        saveTransferVault();
    }

    private synchronized String getVaultEntry(String iccid) {
        return iccid != null ? transferVault.get(iccid) : null;
    }

    private Bitmap renderQrBitmap(String payload, int targetPx) {
        QrCodec.Matrix m = QrCodec.encode(payload, QrCodec.EC_M);
        int quiet = 4;
        int totalMod = m.size + 2 * quiet;
        int scale = Math.max(4, targetPx / totalMod);
        int px = totalMod * scale;
        int[] argb = QrCodec.renderArgb(m, scale, quiet, Color.BLACK, Color.WHITE);
        return Bitmap.createBitmap(argb, px, px, Bitmap.Config.ARGB_8888);
    }

    private void requestSaveQrPng(String payload, String suggestedFilename) {
        pendingSaveQrPayload = payload;
        Intent save = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        save.addCategory(Intent.CATEGORY_OPENABLE);
        save.setType("image/png");
        save.putExtra(Intent.EXTRA_TITLE, suggestedFilename);
        try {
            startActivityForResult(save, REQ_SAVE_QR_PNG);
        } catch (Exception e) {
            Toast.makeText(this, str.qrPngSaveFailed(), Toast.LENGTH_SHORT).show();
        }
    }

    private void saveQrPngToUri(Uri uri, String payload) {
        if (uri == null || payload == null || payload.isEmpty()) return;
        io.execute(() -> {
            boolean ok = false;
            Bitmap bmp = null;
            try {
                bmp = renderQrBitmap(payload, 768);
                try (OutputStream os = getContentResolver().openOutputStream(uri)) {
                    if (os != null) {
                        ok = bmp.compress(Bitmap.CompressFormat.PNG, 100, os);
                        os.flush();
                    }
                }
            } catch (Exception ignored) {
                ok = false;
            } finally {
                if (bmp != null) bmp.recycle();
            }
            final boolean saved = ok;
            runOnUiThread(() -> Toast.makeText(
                    this, saved ? str.qrPngSaved() : str.qrPngSaveFailed(), Toast.LENGTH_SHORT).show());
        });
    }

    private void showEidQrDialog(String eid) {
        if (eid == null || eid.isEmpty()) return;
        ScrollView sv = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_HORIZONTAL);
        box.setPadding(theme.dp(20), theme.dp(14), theme.dp(20), theme.dp(10));

        TextView desc = new TextView(this);
        desc.setText(str.eidQrDesc());
        desc.setTextColor(theme.textSecondary);
        desc.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        box.addView(desc, marginBottom(14));

        Bitmap bmp = renderQrBitmap(eid, theme.dp(240));
        box.addView(buildQrPreviewCard(bmp), marginBottom(12));

        TextView eidTv = new TextView(this);
        eidTv.setText(EsimPolicy.formatEid(eid));
        eidTv.setTextColor(theme.textPrimary);
        eidTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        eidTv.setTypeface(Typeface.MONOSPACE);
        eidTv.setTextIsSelectable(true);
        eidTv.setGravity(Gravity.CENTER);
        box.addView(eidTv, marginBottom(14));

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER);
        row.addView(buildPillButton(str.copyEid(), false, () -> copyToClipboard("EID", eid)));
        row.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        row.addView(buildPillButton(str.saveQrPngBtn(), true,
                () -> requestSaveQrPng(eid, "surface-esim-eid.png")));
        box.addView(row);

        sv.addView(box);
        AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle(str.eidQrTitle())
                .setView(sv)
                .setPositiveButton(str.closeBtn(), null)
                .create();
        dlg.setOnDismissListener(d -> bmp.recycle());
        dlg.show();
    }

    private void openExportTransferDialog(EsimClient.Profile profile) {
        showTransferQrForIccid(profile.displayTitle(), profile.iccid, profile, null);
    }

    private void showTransferQrForIccid(String label, String iccid, EsimClient.Profile liveProfile, String statusNote) {
        String savedLpa = getVaultEntry(iccid);
        ScrollView sv = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(theme.dp(20), theme.dp(12), theme.dp(20), theme.dp(10));

        if (statusNote != null && !statusNote.isEmpty()) {
            box.addView(buildBanner(statusNote, false), marginBottom(12));
        }

        TextView secNote = new TextView(this);
        secNote.setText(str.transferSecurityNote());
        secNote.setTextColor(theme.textSecondary);
        secNote.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        secNote.setBackground(theme.roundedRect(theme.cardAlt, 14));
        secNote.setPadding(theme.dp(12), theme.dp(10), theme.dp(12), theme.dp(10));
        box.addView(secNote, marginBottom(14));

        final Bitmap[] qrHolder = new Bitmap[1];
        final AlertDialog[] dlgHolder = new AlertDialog[1];

        if (savedLpa != null && !savedLpa.isEmpty()) {
            qrHolder[0] = renderQrBitmap(savedLpa, theme.dp(240));
            LinearLayout center = new LinearLayout(this);
            center.setGravity(Gravity.CENTER_HORIZONTAL);
            center.addView(buildQrPreviewCard(qrHolder[0]));
            box.addView(center, marginBottom(10));

            TextView codeTv = new TextView(this);
            codeTv.setText(savedLpa);
            codeTv.setTextColor(theme.textPrimary);
            codeTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
            codeTv.setTypeface(Typeface.MONOSPACE);
            codeTv.setTextIsSelectable(true);
            box.addView(codeTv, marginBottom(12));

            LinearLayout row1 = new LinearLayout(this);
            row1.setOrientation(LinearLayout.HORIZONTAL);
            row1.addView(buildPillButton(str.copyLpaCode(), false, () -> copyToClipboard("eSIM LPA", savedLpa)));
            row1.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
            String safeId = iccid.length() > 6 ? iccid.substring(iccid.length() - 6) : iccid;
            row1.addView(buildPillButton(str.saveQrPngBtn(), true,
                    () -> requestSaveQrPng(savedLpa, "esim-transfer-" + safeId + ".png")));
            box.addView(row1, marginBottom(10));

            if (liveProfile != null) {
                LinearLayout rowRelease = new LinearLayout(this);
                rowRelease.setOrientation(LinearLayout.HORIZONTAL);
                rowRelease.addView(buildPillButton(str.releaseAndTransferBtn(), true, () -> {
                    if (dlgHolder[0] != null) dlgHolder[0].dismiss();
                    confirmReleaseAndTransfer(liveProfile, savedLpa);
                }));
                box.addView(rowRelease, marginBottom(10));
            }

            LinearLayout row2 = new LinearLayout(this);
            row2.setOrientation(LinearLayout.HORIZONTAL);
            row2.addView(buildPillButton(str.bindLpaCodeBtn(), false, () -> {
                if (dlgHolder[0] != null) dlgHolder[0].dismiss();
                openBindLpaDialog(label, iccid, savedLpa);
            }));
            row2.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
            row2.addView(buildPillButton(str.clearSavedCodeBtn(), false, () -> {
                removeVaultEntry(iccid);
                if (dlgHolder[0] != null) dlgHolder[0].dismiss();
                bannerText = str.savedCodeClearedMsg();
                bannerIsError = false;
                render();
            }));
            box.addView(row2);
        } else {
            TextView emptyTv = new TextView(this);
            emptyTv.setText(str.transferNoSavedCode());
            emptyTv.setTextColor(theme.textPrimary);
            emptyTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
            box.addView(emptyTv, marginBottom(14));

            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.addView(buildPillButton(str.bindLpaCodeBtn(), true, () -> {
                if (dlgHolder[0] != null) dlgHolder[0].dismiss();
                openBindLpaDialog(label, iccid, "");
            }));
            String eid = (chipInfo != null && !chipInfo.eid.isEmpty())
                    ? chipInfo.eid : (status != null ? status.euiccEid : "");
            if (!eid.isEmpty()) {
                row.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
                row.addView(buildPillButton(str.eidQrBtn(), false, () -> {
                    if (dlgHolder[0] != null) dlgHolder[0].dismiss();
                    showEidQrDialog(eid);
                }));
            }
            box.addView(row);
        }

        sv.addView(box);
        AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle(str.transferDialogTitle(label))
                .setView(sv)
                .setPositiveButton(str.closeBtn(), null)
                .create();
        dlgHolder[0] = dlg;
        dlg.setOnDismissListener(d -> {
            if (qrHolder[0] != null) qrHolder[0].recycle();
        });
        dlg.show();
    }

    private void openBindLpaDialog(String label, String iccid, String existingLpa) {
        pendingBindIccid = iccid;
        pendingBindLabel = label;
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(theme.dp(20), theme.dp(10), theme.dp(20), theme.dp(4));

        EditText input = buildEditText(str.activationCodeHint());
        input.setText(existingLpa != null ? existingLpa : "");
        box.addView(input, marginBottom(10));

        AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle(str.bindLpaDialogTitle())
                .setView(box)
                .setNegativeButton(str.cancel(), null)
                .setPositiveButton(str.save(), (d, w) -> {
                    String raw = input.getText().toString().trim();
                    EsimPolicy.ActivationCode ac = EsimPolicy.parseLpaCode(raw);
                    if (ac == null) {
                        bannerText = str.qrNotLpaCode();
                        bannerIsError = true;
                        render();
                        return;
                    }
                    String canonical = EsimPolicy.buildActivationCode(
                            ac.smdpAddress, ac.matchingId, ac.oid, ac.confirmationCodeRequired);
                    putVaultEntry(iccid, canonical);
                    bannerText = str.bindLpaSavedMsg();
                    bannerIsError = false;
                    render();
                    showTransferQrForIccid(label, iccid, null, null);
                })
                .create();

        LinearLayout qrRow = new LinearLayout(this);
        qrRow.setOrientation(LinearLayout.HORIZONTAL);
        qrRow.addView(buildPillButton(str.scanQrBtn(), false, () -> {
            dlg.dismiss();
            launchQrScanner(REQ_SCAN_QR_BIND);
        }));
        qrRow.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        qrRow.addView(buildPillButton(str.importQrImageBtn(), false, () -> {
            dlg.dismiss();
            launchQrImagePicker(REQ_PICK_IMG_BIND);
        }));
        box.addView(qrRow, 0, marginBottom(10));
        dlg.show();
    }

    private void confirmReleaseAndTransfer(EsimClient.Profile profile, String savedLpa) {
        new AlertDialog.Builder(this)
                .setTitle(str.releaseConfirmTitle())
                .setMessage(str.releaseConfirmBody(profile.displayTitle(), profile.iccid))
                .setNegativeButton(str.cancel(), null)
                .setPositiveButton(str.releaseAndTransferBtn(), (d, w) ->
                        executeReleaseAndTransfer(profile, savedLpa))
                .show();
    }

    private void executeReleaseAndTransfer(EsimClient.Profile profile, String savedLpa) {
        if (busy) return;
        busy = true;
        busyMessage = str.releaseTransferBusy();
        bannerText = "";
        bannerIsError = false;
        render();
        io.execute(() -> {
            try {
                if (profile.isEnabled()) {
                    client.disableProfile(profile.iccid);
                }
                client.deleteProfile(profile.iccid);
                int sent = 0;
                String notifyErr = null;
                try {
                    List<EsimClient.Notification> pending = client.listNotifications();
                    for (EsimClient.Notification n : pending) {
                        if (profile.iccid.equals(n.iccid) || "delete".equalsIgnoreCase(n.operation)) {
                            client.sendAndRemoveNotification(n.seq);
                            sent++;
                        }
                    }
                } catch (Exception ne) {
                    notifyErr = ne.getMessage() != null ? ne.getMessage() : "notify_failed";
                }
                final int sentFinal = sent;
                final String errFinal = notifyErr;
                runOnUiThread(() -> {
                    busy = false;
                    busyMessage = "";
                    String msg = (errFinal == null)
                            ? str.releaseTransferDone(sentFinal)
                            : str.releaseTransferPartialNotify(errFinal);
                    bannerText = msg;
                    bannerIsError = (errFinal != null);
                    reloadAll(true);
                    if (savedLpa != null && !savedLpa.isEmpty()) {
                        showTransferQrForIccid(profile.displayTitle(), profile.iccid, null, msg);
                    }
                });
            } catch (Exception e) {
                String msg = e.getMessage() != null ? e.getMessage() : "release_transfer_failed";
                runOnUiThread(() -> {
                    busy = false;
                    busyMessage = "";
                    bannerText = msg;
                    bannerIsError = true;
                    render();
                });
            }
        });
    }

    private View buildQrPreviewCard(Bitmap bmp) {
        FrameLayout frame = new FrameLayout(this);
        frame.setBackground(theme.roundedRect(Color.WHITE, 18));
        int pad = theme.dp(10);
        frame.setPadding(pad, pad, pad, pad);
        ImageView iv = new ImageView(this);
        iv.setImageBitmap(bmp);
        iv.setScaleType(ImageView.ScaleType.FIT_CENTER);
        int side = theme.dp(220);
        frame.addView(iv, new FrameLayout.LayoutParams(side, side, Gravity.CENTER));
        return frame;
    }

    private void openRenameDialog(EsimClient.Profile profile) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(theme.dp(20), theme.dp(10), theme.dp(20), theme.dp(4));
        EditText input = buildEditText(str.nicknameHint());
        input.setText(profile.nickname != null ? profile.nickname : "");
        box.addView(input);

        new AlertDialog.Builder(this)
                .setTitle(str.renameDialogTitle())
                .setView(box)
                .setNegativeButton(str.cancel(), null)
                .setPositiveButton(str.save(), (d, w) -> {
                    String nick = input.getText().toString().trim();
                    runProfileOp(() -> {
                        try {
                            client.setNickname(profile.iccid, nick);
                        } catch (Exception e) {
                            throw new RuntimeException(e.getMessage(), e);
                        }
                    }, str.nicknameUpdatedMsg());
                })
                .show();
    }

    private void confirmDelete(EsimClient.Profile profile) {
        new AlertDialog.Builder(this)
                .setTitle(str.deleteConfirmTitle())
                .setMessage(str.deleteConfirmBody(profile.displayTitle(), profile.iccid))
                .setNegativeButton(str.cancel(), null)
                .setPositiveButton(str.actionDelete(), (d, w) ->
                        runProfileOp(() -> {
                            try {
                                client.deleteProfile(profile.iccid);
                            } catch (Exception e) {
                                throw new RuntimeException(e.getMessage(), e);
                            }
                        }, str.profileDeletedMsg()))
                .show();
    }

    private void copyToClipboard(String label, String text) {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null && text != null && !text.isEmpty()) {
            cm.setPrimaryClip(ClipData.newPlainText(label, text));
            Toast.makeText(this, str.copiedToClipboard(label), Toast.LENGTH_SHORT).show();
        }
    }

    private void render() {
        rootSlot.removeAllViews();

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout container = new LinearLayout(this);
        container.setOrientation(LinearLayout.VERTICAL);
        int hPad = theme.dp(20);
        container.setPadding(hPad, theme.dp(16), hPad, theme.dp(28));

        // Top bar
        LinearLayout topRow = new LinearLayout(this);
        topRow.setOrientation(LinearLayout.HORIZONTAL);
        topRow.setGravity(Gravity.CENTER_VERTICAL);
        topRow.addView(buildIconButton(SettingsTheme.ICON_BACK, this::finish));
        View spacer = new View(this);
        topRow.addView(spacer, new LinearLayout.LayoutParams(0, 1, 1f));
        topRow.addView(buildIconButton(SettingsTheme.ICON_REFRESH, () -> reloadAll(false)));
        container.addView(topRow);

        // Title & subtitle
        TextView title = new TextView(this);
        title.setText(str.title());
        title.setTextColor(theme.textPrimary);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 28);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-1, -2);
        tlp.topMargin = theme.dp(4);
        container.addView(title, tlp);

        TextView sub = new TextView(this);
        sub.setText(str.subtitle());
        sub.setTextColor(theme.textSecondary);
        sub.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-1, -2);
        slp.topMargin = theme.dp(4);
        slp.bottomMargin = theme.dp(18);
        container.addView(sub, slp);

        if (busy && !busyMessage.isEmpty()) {
            container.addView(buildBanner(busyMessage, false), marginBottom(14));
        } else if (!bannerText.isEmpty()) {
            container.addView(buildBanner(bannerText, bannerIsError), marginBottom(14));
        }

        if (status == null && !busy) {
            container.addView(buildBanner(str.unavailableNotice(), true), marginBottom(14));
            scroll.addView(container);
            rootSlot.addView(scroll);
            return;
        }

        if (status != null) {
            // Section 1: Active SIM slot
            container.addView(buildSectionLabel(str.sectionSlot()), marginBottom(8));
            EsimClient.SlotInfo phys = status.slotByNumber(1);
            EsimClient.SlotInfo esim = status.euiccSlot > 0 ? status.slotByNumber(status.euiccSlot) : null;
            boolean physPresent = phys != null && "present".equals(phys.cardState);
            boolean esimPresent = esim != null && "present".equals(esim.cardState);
            boolean onEsim = status.isOnEsim();

            LinearLayout slotCard = new LinearLayout(this);
            slotCard.setOrientation(LinearLayout.VERTICAL);
            slotCard.addView(buildSlotRadioRow(
                    str.physicalSlotTitle(),
                    str.physicalSlotDesc(physPresent, phys != null ? phys.iccid : ""),
                    !onEsim, 22f, 4f,
                    () -> { if (onEsim) switchSlot("physical"); }));
            slotCard.addView(new View(this), new LinearLayout.LayoutParams(-1, theme.dp(2)));
            slotCard.addView(buildSlotRadioRow(
                    str.esimSlotTitle(),
                    str.esimSlotDesc(esimPresent, status.euiccEid),
                    onEsim, 4f, 22f,
                    () -> { if (!onEsim && esimPresent) switchSlot("esim"); }));
            container.addView(slotCard, marginBottom(18));

            // Section 2: eSIM Profiles
            container.addView(buildSectionLabel(str.sectionProfiles()), marginBottom(8));
            if (!onEsim) {
                container.addView(buildInfoCard(str.switchToEsimHint()), marginBottom(18));
            } else {
                // Action rows: Scan QR, Import QR Image, Manual Download, toggle factory/test profiles
                LinearLayout actions = new LinearLayout(this);
                actions.setOrientation(LinearLayout.HORIZONTAL);
                actions.setGravity(Gravity.CENTER_VERTICAL);
                actions.addView(buildPillButton(str.scanQrBtn(), true, () -> launchQrScanner(REQ_SCAN_QR_DOWNLOAD)));
                actions.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
                actions.addView(buildPillButton(str.importQrImageBtn(), false, () -> launchQrImagePicker(REQ_PICK_IMG_DOWNLOAD)));
                actions.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
                actions.addView(buildPillButton(str.downloadProfileBtn(), false, this::openDownloadDialog));
                container.addView(actions, marginBottom(10));

                int hiddenCount = 0;
                for (EsimClient.Profile p : profiles) {
                    if (p.isFactoryOrTest()) hiddenCount++;
                }
                if (hiddenCount > 0) {
                    LinearLayout sysRow = new LinearLayout(this);
                    sysRow.setOrientation(LinearLayout.HORIZONTAL);
                    sysRow.addView(buildPillButton(
                            str.showSystemProfiles(showSystemProfiles, hiddenCount),
                            false,
                            () -> { showSystemProfiles = !showSystemProfiles; render(); }));
                    container.addView(sysRow, marginBottom(12));
                }

                List<EsimClient.Profile> visible = new ArrayList<>();
                for (EsimClient.Profile p : profiles) {
                    if (showSystemProfiles || !p.isFactoryOrTest() || p.isEnabled()) {
                        visible.add(p);
                    }
                }
                if (visible.isEmpty()) {
                    container.addView(buildInfoCard(str.noProfilesHint()), marginBottom(18));
                } else {
                    for (int i = 0; i < visible.size(); i++) {
                        container.addView(buildProfileCard(visible.get(i)),
                                marginBottom(i == visible.size() - 1 ? 18 : 10));
                    }
                }

                // Section 3: Pending Notifications (only shown when non-empty)
                if (!notifications.isEmpty()) {
                    container.addView(buildSectionLabel(str.sectionNotifications()), marginBottom(8));
                    for (int i = 0; i < notifications.size(); i++) {
                        container.addView(buildNotificationCard(notifications.get(i)),
                                marginBottom(i == notifications.size() - 1 ? 18 : 10));
                    }
                }
            }

            // Section 4: eSIM Chip Info (placed at bottom for quick access to slots & profiles)
            String eid = (chipInfo != null && !chipInfo.eid.isEmpty()) ? chipInfo.eid : status.euiccEid;
            if (!eid.isEmpty()) {
                container.addView(buildSectionLabel(str.sectionChip()), marginBottom(8));
                LinearLayout chipCard = new LinearLayout(this);
                chipCard.setOrientation(LinearLayout.VERTICAL);
                chipCard.setBackground(theme.roundedRect(theme.card, 20));
                chipCard.setPadding(theme.dp(18), theme.dp(16), theme.dp(18), theme.dp(16));

                TextView eidHeader = new TextView(this);
                eidHeader.setText(str.eidLabel());
                eidHeader.setTextColor(theme.textSecondary);
                eidHeader.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
                chipCard.addView(eidHeader);

                TextView eidVal = new TextView(this);
                eidVal.setText(EsimPolicy.formatEid(eid));
                eidVal.setTextColor(theme.textPrimary);
                eidVal.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
                eidVal.setTypeface(Typeface.MONOSPACE);
                eidVal.setTextIsSelectable(true);
                LinearLayout.LayoutParams evLp = marginBottom(8);
                evLp.topMargin = theme.dp(3);
                chipCard.addView(eidVal, evLp);

                if (chipInfo != null) {
                    String meta = str.chipMetaLine(
                            chipInfo.svn, chipInfo.profileVersion, chipInfo.firmwareVersion, chipInfo.rootDs);
                    if (!meta.isEmpty()) {
                        TextView metaView = new TextView(this);
                        metaView.setText(meta);
                        metaView.setTextColor(theme.textSecondary);
                        metaView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
                        chipCard.addView(metaView, marginBottom(10));
                    }
                }

                LinearLayout btnRow = new LinearLayout(this);
                btnRow.setOrientation(LinearLayout.HORIZONTAL);
                btnRow.addView(buildPillButton(str.copyEid(), false, () -> copyToClipboard("EID", eid)));
                btnRow.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
                btnRow.addView(buildPillButton(str.eidQrBtn(), false, () -> showEidQrDialog(eid)));
                chipCard.addView(btnRow);

                container.addView(chipCard, marginBottom(18));
            }
        }

        scroll.addView(container);
        rootSlot.addView(scroll);
    }

    private View buildProfileCard(EsimClient.Profile p) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(theme.roundedRect(theme.card, 20));
        card.setPadding(theme.dp(16), theme.dp(14), theme.dp(16), theme.dp(14));

        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);

        TextView nameView = new TextView(this);
        nameView.setText(p.displayTitle());
        nameView.setTextColor(theme.textPrimary);
        nameView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        nameView.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        header.addView(nameView, new LinearLayout.LayoutParams(0, -2, 1f));

        header.addView(buildChip(
                p.isEnabled() ? str.stateEnabled() : str.stateDisabled(),
                p.isEnabled() ? theme.okBg : theme.neutralChipBg,
                p.isEnabled() ? theme.okFg : theme.neutralChipFg));
        card.addView(header, marginBottom(4));

        StringBuilder meta = new StringBuilder();
        if (p.provider != null && !p.provider.isEmpty()) meta.append(p.provider).append(" · ");
        meta.append(str.classLabel(p.pclass));
        meta.append("\nICCID: ").append(p.iccid);
        TextView metaView = new TextView(this);
        metaView.setText(meta.toString());
        metaView.setTextColor(theme.textSecondary);
        metaView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        card.addView(metaView, marginBottom(12));

        LinearLayout btns = new LinearLayout(this);
        btns.setOrientation(LinearLayout.HORIZONTAL);
        if (p.isEnabled()) {
            btns.addView(buildPillButton(str.actionDisable(), false, () ->
                    runProfileOp(() -> {
                        try { client.disableProfile(p.iccid); }
                        catch (Exception e) { throw new RuntimeException(e.getMessage(), e); }
                    }, str.profileDisabledMsg())));
        } else {
            btns.addView(buildPillButton(str.actionEnable(), true, () ->
                    runProfileOp(() -> {
                        try { client.enableProfile(p.iccid); }
                        catch (Exception e) { throw new RuntimeException(e.getMessage(), e); }
                    }, str.profileEnabledMsg())));
        }
        btns.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        btns.addView(buildPillButton(str.actionRename(), false, () -> openRenameDialog(p)));
        btns.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        btns.addView(buildPillButton(str.actionExportTransfer(), false, () -> openExportTransferDialog(p)));
        if (!p.isEnabled()) {
            btns.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
            btns.addView(buildPillButton(str.actionDelete(), false, () -> confirmDelete(p)));
        }
        card.addView(btns);
        return card;
    }

    private View buildNotificationCard(EsimClient.Notification n) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(theme.roundedRect(theme.card, 18));
        card.setPadding(theme.dp(16), theme.dp(12), theme.dp(16), theme.dp(12));

        TextView tv = new TextView(this);
        tv.setText("#" + n.seq + " · " + n.operation + " · " + n.address
                + (n.iccid.isEmpty() ? "" : "\nICCID: " + n.iccid));
        tv.setTextColor(theme.textPrimary);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        card.addView(tv, marginBottom(10));

        LinearLayout btns = new LinearLayout(this);
        btns.setOrientation(LinearLayout.HORIZONTAL);
        btns.addView(buildPillButton(str.sendNotification(), true, () ->
                runProfileOp(() -> {
                    try { client.sendAndRemoveNotification(n.seq); }
                    catch (Exception e) { throw new RuntimeException(e.getMessage(), e); }
                }, str.notificationSentMsg())));
        btns.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        btns.addView(buildPillButton(str.removeNotification(), false, () ->
                runProfileOp(() -> {
                    try { client.removeNotification(n.seq); }
                    catch (Exception e) { throw new RuntimeException(e.getMessage(), e); }
                }, str.notificationRemovedMsg())));
        card.addView(btns);
        return card;
    }

    private View buildSlotRadioRow(String titleText, String descText, boolean checked,
                                   float topR, float botR, Runnable onClick) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackground(theme.cardItemBackground(topR, botR, theme.card));
        row.setPadding(theme.dp(16), theme.dp(15), theme.dp(16), theme.dp(15));
        row.setEnabled(!busy);
        row.setClickable(!busy);
        row.setOnClickListener(v -> onClick.run());

        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        TextView t = new TextView(this);
        t.setText(titleText);
        t.setTextColor(theme.textPrimary);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        t.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        texts.addView(t);

        TextView d = new TextView(this);
        d.setText(descText);
        d.setTextColor(theme.textSecondary);
        d.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(-1, -2);
        dlp.topMargin = theme.dp(2);
        texts.addView(d, dlp);

        row.addView(texts, new LinearLayout.LayoutParams(0, -2, 1f));
        View radio = theme.radioView(this, checked);
        row.addView(radio, new LinearLayout.LayoutParams(theme.dp(24), theme.dp(24)));
        return row;
    }

    private View buildInfoCard(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(theme.textSecondary);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        tv.setBackground(theme.roundedRect(theme.card, 18));
        tv.setPadding(theme.dp(16), theme.dp(14), theme.dp(16), theme.dp(14));
        return tv;
    }

    private View buildBanner(String text, boolean isError) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(isError ? theme.warnFg : theme.okFg);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        tv.setBackground(theme.roundedRect(isError ? theme.warnBg : theme.okBg, 16));
        tv.setPadding(theme.dp(14), theme.dp(12), theme.dp(14), theme.dp(12));
        return tv;
    }

    private View buildSectionLabel(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(theme.primary);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        tv.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return tv;
    }

    private View buildChip(String text, int bg, int fg) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(fg);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        tv.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        tv.setBackground(theme.roundedRect(bg, 999));
        tv.setPadding(theme.dp(10), theme.dp(4), theme.dp(10), theme.dp(4));
        return tv;
    }

    private View buildPillButton(String text, boolean primary, Runnable onClick) {
        TextView btn = new TextView(this);
        btn.setText(text);
        btn.setTextColor(primary ? theme.onPrimary : theme.textPrimary);
        btn.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        btn.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        btn.setBackground(theme.pillRipple(primary ? theme.primary : theme.cardAlt, 0));
        btn.setPadding(theme.dp(16), theme.dp(9), theme.dp(16), theme.dp(9));
        btn.setEnabled(!busy);
        btn.setClickable(!busy);
        if (busy) btn.setAlpha(0.55f);
        btn.setOnClickListener(v -> onClick.run());
        return btn;
    }

    private View buildIconButton(int iconKind, Runnable onClick) {
        FrameLayout btn = new FrameLayout(this);
        btn.setBackground(theme.circleRipple(theme.cardAlt));
        btn.setClickable(true);
        btn.setFocusable(true);
        btn.setOnClickListener(v -> onClick.run());
        View glyph = theme.iconView(this, iconKind, theme.textPrimary, 20);
        btn.addView(glyph, new FrameLayout.LayoutParams(theme.dp(20), theme.dp(20), Gravity.CENTER));
        btn.setLayoutParams(new LinearLayout.LayoutParams(theme.dp(40), theme.dp(40)));
        return btn;
    }

    private EditText buildEditText(String hint) {
        EditText et = new EditText(this);
        et.setHint(hint);
        et.setSingleLine(true);
        et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        return et;
    }

    private LinearLayout.LayoutParams marginBottom(int dp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.bottomMargin = theme.dp(dp);
        return lp;
    }
}
