package org.surface.advancedcontrol;

import java.util.Locale;

/** Bilingual Chinese / English UI strings for SIM & eSIM management. */
final class EsimStrings {
    final boolean zh;

    EsimStrings(Locale locale) {
        this.zh = locale != null && "zh".equalsIgnoreCase(locale.getLanguage());
    }

    private String t(String cn, String en) {
        return zh ? cn : en;
    }

    String title() {
        return t("SIM 与 eSIM", "SIM & eSIM");
    }

    String subtitle() {
        return t("切换实体 Nano-SIM / 内置 eSIM，并管理 eSIM 配置文件",
                "Switch between physical Nano-SIM and built-in eSIM, and manage eSIM profiles");
    }

    String homeSubtitle(boolean available, int activeSlot, int euiccSlot, boolean physPresent, String savedSlot) {
        if (!available) {
            return t("当前设备未检测到可用 eSIM 硬件或未启用 LTE",
                    "No active eSIM hardware detected on this unit");
        }
        boolean onEsim = euiccSlot > 0 && activeSlot == euiccSlot;
        String slotLabel = onEsim ? t("内置 eSIM", "Built-in eSIM") : t("实体 Nano-SIM", "Physical Nano-SIM");
        String physTag = physPresent ? t("实体卡已插入", "SIM inserted") : t("未插实体卡", "No physical SIM");
        if (onEsim) {
            return t("当前激活：" + slotLabel + " · 开机默认：" + ("esim".equals(savedSlot) ? "eSIM" : "实体 SIM"),
                    "Active: " + slotLabel + " · Boot default: " + ("esim".equals(savedSlot) ? "eSIM" : "Physical SIM"));
        }
        return t("当前激活：" + slotLabel + "（" + physTag + "）· 支持内置 eSIM",
                "Active: " + slotLabel + " (" + physTag + ") · eSIM ready");
    }

    String sectionSlot() {
        return t("活动 SIM 卡槽", "Active SIM slot");
    }

    String physicalSlotTitle() {
        return t("实体 Nano-SIM（卡槽 1）", "Physical Nano-SIM (Slot 1)");
    }

    String physicalSlotDesc(boolean present, String iccid) {
        if (present) {
            return iccid != null && !iccid.isEmpty()
                    ? t("已检测到实体 SIM 卡 · ICCID " + iccid, "Physical SIM present · ICCID " + iccid)
                    : t("已检测到实体 SIM 卡", "Physical SIM card inserted");
        }
        return t("未插入实体 SIM 卡", "No physical SIM card inserted");
    }

    String esimSlotTitle() {
        return t("内置 eSIM（卡槽 2）", "Built-in eSIM (Slot 2)");
    }

    String esimSlotDesc(boolean present, String eid) {
        if (!present) {
            return t("未检测到板载 eUICC 芯片", "Embedded eUICC chip not detected");
        }
        return eid != null && !eid.isEmpty()
                ? t("板载 eUICC 就绪 · 开机自动保持所选卡槽", "Embedded eUICC ready · Persists across reboots")
                : t("板载 eUICC 就绪", "Embedded eUICC ready");
    }

    String sectionChip() {
        return t("eSIM 芯片信息", "eSIM chip information");
    }

    String eidLabel() {
        return "EID";
    }

    String copyEid() {
        return t("复制 EID", "Copy EID");
    }

    String eidCopied() {
        return t("已复制 EID 到剪贴板", "EID copied to clipboard");
    }

    String chipMetaLine(String svn, String profileVer, String fwVer, String rootDs) {
        StringBuilder sb = new StringBuilder();
        if (profileVer != null && !profileVer.isEmpty()) {
            sb.append("SGP.22 ").append(profileVer);
        }
        if (svn != null && !svn.isEmpty()) {
            if (sb.length() > 0) sb.append(" · ");
            sb.append("SVN ").append(svn);
        }
        if (fwVer != null && !fwVer.isEmpty()) {
            if (sb.length() > 0) sb.append(" · ");
            sb.append("FW ").append(fwVer);
        }
        if (rootDs != null && !rootDs.isEmpty()) {
            if (sb.length() > 0) sb.append("\n");
            sb.append("SM-DS: ").append(rootDs);
        }
        return sb.toString();
    }

    String switchToEsimHint() {
        return t("切换到内置 eSIM 卡槽后，可查看、下载、启用或删除 eSIM 配置文件。",
                "Switch to the built-in eSIM slot to view, download, enable, or delete eSIM profiles.");
    }

    String sectionProfiles() {
        return t("eSIM 配置文件", "eSIM profiles");
    }

    String downloadProfileBtn() {
        return t("添加 / 下载 eSIM", "Add / Download eSIM");
    }

    String showSystemProfiles(boolean showing, int hiddenCount) {
        if (showing) {
            return t("隐藏出厂/测试配置", "Hide factory / test profiles");
        }
        return t("显示出厂/测试配置（已隐藏 " + hiddenCount + " 个）",
                "Show factory / test profiles (" + hiddenCount + " hidden)");
    }

    String noProfilesHint() {
        return t("当前没有可显示的 eSIM 配置文件。点击上方“添加 / 下载 eSIM”导入运营商激活码。",
                "No user eSIM profiles installed yet. Tap Add / Download eSIM to install one from a carrier activation code.");
    }

    String stateEnabled() {
        return t("已启用", "Enabled");
    }

    String stateDisabled() {
        return t("已停用", "Disabled");
    }

    String classLabel(String pclass) {
        if ("test".equals(pclass)) return t("测试", "Test");
        if ("provisioning".equals(pclass)) return t("预置", "Provisioning");
        return t("正式", "Operational");
    }

    String actionEnable() {
        return t("启用", "Enable");
    }

    String actionDisable() {
        return t("停用", "Disable");
    }

    String actionRename() {
        return t("备注名", "Rename");
    }

    String actionDelete() {
        return t("删除", "Delete");
    }

    String sectionNotifications() {
        return t("待发送通知", "Pending notifications");
    }

    String sendNotification() {
        return t("发送并清除", "Send & Clear");
    }

    String removeNotification() {
        return t("仅移除", "Remove");
    }

    String downloadDialogTitle() {
        return t("下载 eSIM 配置文件", "Download eSIM profile");
    }

    String downloadDialogDesc() {
        return t("粘贴运营商提供的 LPA 激活码（例如 LPA:1$smdp.example$MATCHING-ID），或分别填写 SM-DP+ 地址与匹配码。",
                "Paste your carrier LPA activation code (e.g. LPA:1$smdp.example$MATCHING-ID), or enter SM-DP+ address and Matching ID manually.");
    }

    String activationCodeHint() {
        return t("LPA:1$SM-DP+地址$匹配码（可选）", "LPA:1$smdp.address$matching-id (optional)");
    }

    String smdpHint() {
        return t("SM-DP+ 服务器地址（例如 rsp.truphone.com）", "SM-DP+ server address (e.g. rsp.truphone.com)");
    }

    String matchingIdHint() {
        return t("匹配码 / Matching ID", "Matching ID");
    }

    String confirmCodeHint() {
        return t("确认码 / Confirmation Code（如有）", "Confirmation code (if required)");
    }

    String startDownload() {
        return t("开始下载安装", "Download & Install");
    }

    String cancel() {
        return t("取消", "Cancel");
    }

    String save() {
        return t("保存", "Save");
    }

    String renameDialogTitle() {
        return t("修改配置文件备注名", "Edit profile nickname");
    }

    String nicknameHint() {
        return t("自定义名称（最多 64 字节）", "Custom nickname (max 64 bytes)");
    }

    String deleteConfirmTitle() {
        return t("删除 eSIM 配置文件？", "Delete eSIM profile?");
    }

    String deleteConfirmBody(String label, String iccid) {
        return t("确定要永久删除 “" + label + "”（ICCID: " + iccid + "）吗？多数运营商激活码只能下载一次，删除后可能无法重新下载。",
                "Permanently delete \"" + label + "\" (ICCID: " + iccid + ")? Most carrier activation codes are single-use and cannot be re-downloaded.");
    }

    String stepInit() {
        return t("1/5 正在初始化 eUICC 挑战...", "1/5 Initializing eUICC challenge...");
    }

    String stepInitAuth() {
        return t("2/5 正在连接 SM-DP+ 服务器...", "2/5 Contacting SM-DP+ server...");
    }

    String stepAuthCard() {
        return t("3/5 正在进行 eUICC 双向鉴权...", "3/5 Authenticating eUICC & server...");
    }

    String stepPrepare() {
        return t("4/5 正在下载加密配置文件包 (BPP)...", "4/5 Downloading Bound Profile Package...");
    }

    String stepInstall() {
        return t("5/5 正在写入 eSIM 芯片（请勿断电）...", "5/5 Installing profile onto eSIM chip...");
    }

    String stepNotify() {
        return t("正在向运营商回传安装确认通知...", "Sending installation confirmation to carrier...");
    }

    String downloadSuccess(String iccid) {
        return t("eSIM 配置文件安装成功！" + (iccid != null && !iccid.isEmpty() ? " ICCID: " + iccid : ""),
                "eSIM profile installed successfully!" + (iccid != null && !iccid.isEmpty() ? " ICCID: " + iccid : ""));
    }

    String switchedToSlot(boolean toEsim) {
        return toEsim
                ? t("已切换到内置 eSIM（重启后将自动保持）", "Switched to built-in eSIM (persisted across reboots)")
                : t("已切换到实体 Nano-SIM（重启后将自动保持）", "Switched to physical Nano-SIM (persisted across reboots)");
    }

    String profileEnabledMsg() {
        return t("已启用该 eSIM 配置文件，正在刷新移动网络状态",
                "eSIM profile enabled; refreshing Android cellular service");
    }

    String profileDisabledMsg() {
        return t("已停用该 eSIM 配置文件", "eSIM profile disabled");
    }

    String profileDeletedMsg() {
        return t("已删除该 eSIM 配置文件", "eSIM profile deleted");
    }

    String nicknameUpdatedMsg() {
        return t("备注名已更新", "Profile nickname updated");
    }

    String notificationSentMsg() {
        return t("通知已发送并清除", "Notification sent and removed");
    }

    String notificationRemovedMsg() {
        return t("通知已移除", "Notification removed");
    }

    String unavailableNotice() {
        return t("当前系统未检测到可用 eSIM 硬件（可能是 Wi-Fi 版机型或 LTE 基带未初始化）。",
                "No eSIM hardware is available on this device (Wi-Fi-only model or LTE modem not initialized).");
    }

    String busySwitching() {
        return t("正在切换 SIM 卡槽...", "Switching SIM slot...");
    }

    String busyWorking() {
        return t("正在与 eSIM 芯片通信...", "Communicating with eSIM chip...");
    }

    String scanQrBtn() {
        return t("扫码导入", "Scan QR");
    }

    String importQrImageBtn() {
        return t("从图片导入二维码", "Import QR image");
    }

    String pickImageShortBtn() {
        return t("选图", "Image");
    }

    String flipCameraBtn() {
        return t("切换镜头", "Flip");
    }

    String scanQrTitle() {
        return t("扫描 eSIM 二维码", "Scan eSIM QR code");
    }

    String scanQrHint() {
        return t("将运营商 eSIM 二维码对准取景框，或点击右上角“选图”从相册导入",
                "Align carrier eSIM QR code inside the frame, or tap Image to import a screenshot");
    }

    String cameraPermissionDenied() {
        return t("未授予相机权限。你可以直接从相册或文件选择 eSIM 二维码图片导入。",
                "Camera permission was not granted. You can still import an eSIM QR code from an image or screenshot.");
    }

    String cameraUnavailable() {
        return t("无法打开摄像头。你可以直接从相册或文件选择 eSIM 二维码图片导入。",
                "Unable to open camera. You can still import an eSIM QR code from an image or screenshot.");
    }

    String decodingQrImage() {
        return t("正在识别二维码图片...", "Decoding QR code image...");
    }

    String qrDecodeFailed() {
        return t("未能在图片中识别到有效二维码，请尝试更清晰或裁剪后的截图。",
                "No readable QR code found in the image. Try a clearer or cropped screenshot.");
    }

    String qrNotLpaCode() {
        return t("识别到的二维码不是有效的 eSIM 激活码（需以 LPA:1$ 开头）。",
                "Scanned QR code is not a valid eSIM activation code (must start with LPA:1$).");
    }

    String qrImportedHint(boolean ccRequired) {
        return ccRequired
                ? t("已从二维码导入激活信息，请补充运营商确认码后点击安装。",
                    "Activation code imported from QR. Enter your carrier confirmation code to install.")
                : t("已从二维码导入激活信息，确认无误后点击下方开始下载安装。",
                    "Activation code imported from QR. Review and tap Download & Install.");
    }

    String saveCodeForTransfer() {
        return t("在本地保存激活码，便于日后导出转移二维码（不保存确认码）",
                "Save activation code locally for future QR export/transfer (confirmation code is not saved)");
    }

    String eidQrBtn() {
        return t("EID 二维码", "EID QR");
    }

    String eidQrTitle() {
        return t("本机 eSIM EID 二维码", "Device eSIM EID QR code");
    }

    String eidQrDesc() {
        return t("运营商客服、门户或换机流程扫描此 EID 二维码后，可将 eSIM 定向推送至本设备。",
                "Carrier portals or support can scan this EID QR code to push or transfer an eSIM to this device.");
    }

    String saveQrPngBtn() {
        return t("保存二维码 PNG", "Save QR PNG");
    }

    String qrPngSaved() {
        return t("二维码图片已保存", "QR code PNG saved");
    }

    String qrPngSaveFailed() {
        return t("保存二维码图片失败", "Failed to save QR code PNG");
    }

    String copiedToClipboard(String what) {
        return t("已复制 " + what + " 到剪贴板", what + " copied to clipboard");
    }

    String actionExportTransfer() {
        return t("导出 / 转移", "Export / Transfer");
    }

    String transferDialogTitle(String label) {
        return t("导出 / 转移：" + label, "Export / Transfer: " + label);
    }

    String transferSecurityNote() {
        return t("受 GSMA SGP.22 硬件安全规范限制，任何系统都无法从 eUICC 芯片直接读出运营商私钥。迁移到新设备需使用支持复用的原激活码（并在删除本机配置后向运营商回传删除通知），或向运营商申请新换机码。",
                "By GSMA SGP.22 hardware security design, carrier keys cannot be extracted directly from an eUICC chip. Transfer requires a reusable activation code (releasing this device via delete + carrier notification) or a carrier reissue.");
    }

    String transferNoSavedCode() {
        return t("此配置尚未在本机记录原 LPA 激活码（例如出厂预置或先前导入）。你可以补充绑定原激活码以生成转移二维码，或出示本机 EID 二维码给运营商协助换机。",
                "No LPA activation code is stored locally for this profile yet. You can record/import its activation code to generate a transfer QR, or show your EID QR for carrier-assisted transfer.");
    }

    String copyLpaCode() {
        return t("复制激活码", "Copy LPA code");
    }

    String bindLpaCodeBtn() {
        return t("绑定 / 修改激活码", "Record / Edit code");
    }

    String bindLpaDialogTitle() {
        return t("绑定该配置的 LPA 激活码", "Record LPA code for this profile");
    }

    String bindLpaSavedMsg() {
        return t("已为该配置保存激活码，可用于导出转移二维码",
                "Activation code saved for QR export/transfer");
    }

    String clearSavedCodeBtn() {
        return t("清除本地激活码", "Clear saved code");
    }

    String savedCodeClearedMsg() {
        return t("已从本地清除该配置的激活码", "Saved activation code removed");
    }

    String releaseAndTransferBtn() {
        return t("释放本机并显示转移二维码", "Release device & transfer");
    }

    String releaseConfirmTitle() {
        return t("释放本机 eSIM 以转移到新设备？", "Release this eSIM for transfer?");
    }

    String releaseConfirmBody(String label, String iccid) {
        return t("将依次执行：\n1. 停用并从本机 eUICC 删除 “" + label + "”（ICCID: " + iccid + "）\n2. 自动向运营商 SM-DP+ 回传删除通知以释放名额\n3. 保留转移二维码供新设备扫描\n\n注意：仅适用于运营商支持复用激活码的 eSIM；若运营商不支持复用，删除后需联系运营商重新发码。",
                "This will:\n1. Disable and delete \"" + label + "\" (ICCID: " + iccid + ") from this eUICC\n2. Send the GSMA delete notification to your carrier SM-DP+ to release the slot\n3. Keep the transfer QR code on screen for your new device\n\nNote: Only reusable carrier activation codes can be scanned on another device; single-use codes require a carrier reissue.");
    }

    String releaseTransferBusy() {
        return t("正在停用、删除并向运营商回传释放通知...",
                "Disabling, deleting, and notifying carrier to release profile...");
    }

    String releaseTransferDone(int sentCount) {
        return sentCount > 0
                ? t("已删除本机配置并成功向运营商回传 " + sentCount + " 条释放通知，现在可用新设备扫描下方二维码。",
                    "Profile removed and " + sentCount + " release notification(s) sent to carrier. Scan the QR code below on your new device.")
                : t("已删除本机配置（未产生待回传通知），现在可用新设备扫描下方二维码。",
                    "Profile removed (no carrier notification pending). Scan the QR code below on your new device.");
    }

    String releaseTransferPartialNotify(String err) {
        return t("已删除本机配置，但回传释放通知失败（" + err + "），请联网后在下方“待发送通知”中重试发送。",
                "Profile removed, but sending the release notification failed (" + err + "). Retry from Pending Notifications when online.");
    }

    String closeBtn() {
        return t("关闭", "Close");
    }
}
