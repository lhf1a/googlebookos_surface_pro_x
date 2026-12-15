package org.surface.advancedcontrol;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Select the physical input and launch the native LPA. No profile management in this app. */
public final class EsimActivity extends Activity {
    private SettingsTheme theme;
    private EsimStrings str;
    private EsimClient client;
    private final ExecutorService io = Executors.newSingleThreadExecutor();

    private FrameLayout rootSlot;
    private boolean busy;
    private String busyMessage = "";
    private String bannerText = "";
    private boolean bannerIsError;
    private EsimClient.StatusSnapshot status;

    @Override protected void onResume() {
        super.onResume();
        reloadAll(false);
    }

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
        render();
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
            try {
                EsimClient.StatusSnapshot snapshot = client.getStatus();
                runOnUiThread(() -> {
                    status = snapshot;
                    busy = false;
                    render();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    busy = false;
                    status = null;
                    bannerIsError = true;
                    bannerText = str.zh ? "卡槽服务不可用，请确认系统镜像与高级设置版本匹配。" :
                            "SIM slot service unavailable. Check the system image and Advanced Settings versions.";
                    render();
                });
            }
        });
    }

    private void switchSlot(String mode) {
        if (busy || status == null) return;
        boolean embedded = "esim".equals(mode);
        EsimClient.SlotInfo target = status.slotByNumber(embedded ? status.euiccSlot : 1);
        if (target == null || !"present".equals(target.cardState)) {
            Toast.makeText(this, str.zh ? "目标卡槽没有可用的 SIM" : "No SIM in target slot", Toast.LENGTH_LONG).show();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle(embedded ? str.esimSlotTitle() : str.physicalSlotTitle())
                .setMessage(str.zh ? "只能使用一张卡。切换后当前卡的移动数据会断开，不会删除 eSIM 配置。" :
                        "Only one SIM can be active. Switching disconnects mobile data but keeps your profiles.")
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(android.R.string.ok, (dialog, which) -> commitSlot(mode)).show();
    }

    private void commitSlot(String mode) {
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
                    reloadAll(true);
                });
            }
        });
    }

    private void openNative() {
        String pkg = "org.surface.euicc";
        android.content.pm.PackageManager pm = getPackageManager();
        try {
            if (pm.checkSignatures(getPackageName(), pkg) != android.content.pm.PackageManager.SIGNATURE_MATCH ||
                    (pm.getApplicationInfo(pkg, 0).flags & android.content.pm.ApplicationInfo.FLAG_SYSTEM) == 0)
                throw new SecurityException();
            startActivity(new Intent().setClassName(pkg, pkg + ".NativeEntry"));
        } catch (android.content.pm.PackageManager.NameNotFoundException |
                 android.content.ActivityNotFoundException | SecurityException unavailable) {
            bannerText = str.zh ? "系统原生 eSIM 管理服务暂不可用" : "Native eSIM manager unavailable";
            bannerIsError = true;
            render();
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
            if (!bannerIsError) container.addView(buildBanner(str.unavailableNotice(), true), marginBottom(14));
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
                    status.activePhysicalSlot == 1, 22f, 4f,
                    () -> { if (onEsim) switchSlot("physical"); }));
            slotCard.addView(new View(this), new LinearLayout.LayoutParams(-1, theme.dp(2)));
            slotCard.addView(buildSlotRadioRow(
                    str.esimSlotTitle(),
                    str.esimSlotDesc(esimPresent, status.euiccEid),
                    onEsim, 4f, 22f,
                    () -> { if (!onEsim && esimPresent) switchSlot("esim"); }));
            container.addView(slotCard, marginBottom(18));

            Intent networks = new Intent("android.settings.MOBILE_NETWORK_LIST");
            if (networks.resolveActivity(getPackageManager()) != null) {
                container.addView(buildPillButton(str.zh ? "Android 的 SIM 和移动网络设置" : "Android SIM & mobile network settings",
                        false, () -> startActivity(networks)), marginBottom(16));
            }
            container.addView(buildSectionLabel(str.sectionProfiles()), marginBottom(8));
            if (onEsim) {
                container.addView(buildPillButton(str.zh ? "打开 Android eSIM 管理" : "Open Android eSIM manager",
                        true, this::openNative), marginBottom(18));
            } else {
                container.addView(buildInfoCard(str.switchToEsimHint()), marginBottom(18));
            }
        }
        scroll.addView(container);
        rootSlot.addView(scroll);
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

    private LinearLayout.LayoutParams marginBottom(int dp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.bottomMargin = theme.dp(dp);
        return lp;
    }
}
