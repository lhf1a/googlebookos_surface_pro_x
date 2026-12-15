package org.surface.advancedcontrol;

import java.util.List;
import java.util.ArrayList;

abstract class EsimModels {
    static final class StatusSnapshot {
        String euiccEid = "";
        boolean isOnEsim() { return !euiccEid.isEmpty(); }
    }

    static final class ChipInfo {
        String eid = "";
        String svn = "";
        String profileVersion = "";
        String firmwareVersion = "";
        long freeNvm;
        long freeRam;
        String defaultDp = "";
        String rootDs = "";
        List<String> ciPkIds = new ArrayList<>();
    }

    static final class Profile {
        String iccid = "";
        String isdpAid = "";
        String state = "disabled";
        String nickname = "";
        String provider = "";
        String name = "";
        String pclass = "operational";

        boolean isEnabled() {
            return "enabled".equals(state);
        }

        boolean isFactoryOrTest() {
            return "test".equals(pclass) || "provisioning".equals(pclass);
        }

        String displayTitle() {
            if (nickname != null && !nickname.isEmpty()) return nickname;
            if (name != null && !name.isEmpty()) return name;
            if (provider != null && !provider.isEmpty()) return provider;
            return iccid;
        }
    }

    static final class Notification {
        long seq;
        String operation = "";
        String address = "";
        String iccid = "";
    }

    static final class DownloadResult {
        final String iccid;
        final long seq;
        final boolean notificationSent;

        DownloadResult(String iccid, long seq, boolean notificationSent) {
            this.iccid = iccid;
            this.seq = seq;
            this.notificationSent = notificationSent;
        }
    }

    interface ProgressListener {
        void onStep(String message);
    }
}
