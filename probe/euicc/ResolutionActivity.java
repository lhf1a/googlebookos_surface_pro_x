package org.surface.advancedcontrol;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.telephony.euicc.EuiccManager;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.EditText;
import static android.service.euicc.EuiccService.*;

/** Only the system dispatcher may request consent. Never approve silently. */
public final class ResolutionActivity extends Activity {
    private boolean sent;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        String action = getIntent().getAction();
        boolean zh = "zh".equals(getResources().getConfiguration().getLocales().get(0).getLanguage());
        boolean cc = ACTION_RESOLVE_CONFIRMATION_CODE.equals(action) ||
                (ACTION_RESOLVE_RESOLVABLE_ERRORS.equals(action) &&
                 getIntent().getIntExtra(EXTRA_RESOLVABLE_ERRORS, 0) == RESOLVABLE_ERROR_CONFIRMATION_CODE);
        if (!cc && !ACTION_RESOLVE_DEACTIVATE_SIM.equals(action) &&
                !ACTION_RESOLVE_NO_PRIVILEGES.equals(action)) { reply(false, null); return; }
        String pkg = getIntent().getStringExtra(EXTRA_RESOLUTION_CALLING_PACKAGE);
        if (pkg == null || !pkg.matches("[A-Za-z0-9_.]+")) { reply(false, null); return; }
        AlertDialog.Builder box = new AlertDialog.Builder(this).setTitle("Surface eSIM");
        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setSaveEnabled(false);
        if (cc) {
            box.setMessage(pkg + (zh ? "\n输入运营商提供的确认码" : "\nEnter the carrier confirmation code"));
            box.setView(input);
        } else {
            box.setMessage(pkg + (zh ? "\n允许此次 eSIM 操作？本机只能启用一张卡，当前 SIM 的移动数据可能中断。" :
                    "\nAllow this eSIM operation? Only one SIM can be active. Mobile data may disconnect."));
        }
        AlertDialog dialog = box.setNegativeButton(android.R.string.cancel, (d,w) -> reply(false, null))
                .setPositiveButton(android.R.string.ok, (d,w) -> {
                    String code = cc ? input.getText().toString().trim() : null;
                    reply(!cc || !code.isEmpty(), code);
                }).setOnCancelListener(d -> reply(false, null)).create();
        dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setFilterTouchesWhenObscured(true);
    }

    private void reply(boolean consent, String cc) {
        if (sent) return;
        sent = true;
        Bundle b = new Bundle();
        b.putBoolean(EXTRA_RESOLUTION_CONSENT, consent);
        if (consent && cc != null) b.putString(EXTRA_RESOLUTION_CONFIRMATION_CODE, cc);
        try {
            EuiccManager e = getSystemService(EuiccManager.class);
            int card = getIntent().getIntExtra(EXTRA_RESOLUTION_CARD_ID, -1);
            if (card >= 0) e = e.createForCardId(card);
            e.continueOperation(getIntent(), b);
            setResult(consent ? RESULT_OK : RESULT_CANCELED);
        } catch (RuntimeException invalid) { setResult(RESULT_CANCELED); }
        finish();
    }
}
