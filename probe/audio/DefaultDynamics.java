package org.surface.audio;

import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.media.audiofx.AudioEffect;
import android.media.audiofx.DynamicsProcessing;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/** Applies dynamics to playback sessions routed exclusively to the built-in speakers. */
public final class DefaultDynamics {
    private static final String TAG = "SurfaceDynamics";
    private static final UUID TYPE = UUID.fromString("7261676f-6d75-7369-6364-28e2fd3ac39e");
    private static final UUID ANY_IMPLEMENTATION = UUID.fromString("ec7178ec-e5e1-4432-a3f4-4657e6795210");

    private final Handler handler = new Handler(Looper.getMainLooper());
    // Platform-only APIs on the system image. Playback monitoring runs under the shell UID.
    private final AudioManager audio = AudioManager.class.getConstructor().newInstance();
    private final Method active = AudioPlaybackConfiguration.class.getMethod("isActive");
    private final Method sessionId = AudioPlaybackConfiguration.class.getMethod("getSessionId");
    private final Method devices = AudioPlaybackConfiguration.class.getMethod("getAudioDeviceInfos");
    private final Constructor<AudioEffect> attach = AudioEffect.class.getConstructor(
            UUID.class, UUID.class, int.class, int.class);

    private final Map<Integer, Session> sessions = new HashMap<>();
    private AudioEffect mixObserver;

    private DefaultDynamics() throws ReflectiveOperationException {}

    public static void main(String[] args) throws Exception {
        Looper.prepareMainLooper();
        DefaultDynamics owner = new DefaultDynamics();
        owner.audio.registerAudioPlaybackCallback(new AudioManager.AudioPlaybackCallback() {
            @Override
            public void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> players) {
                owner.refresh();
            }
        }, owner.handler);
        owner.refresh();
        Looper.loop();
    }

    private Set<Integer> speakerSessions() throws ReflectiveOperationException {
        Set<Integer> speaker = new HashSet<>();
        Set<Integer> other = new HashSet<>();
        for (AudioPlaybackConfiguration player : audio.getActivePlaybackConfigurations()) {
            if (!(boolean) active.invoke(player)) {
                continue;
            }
            int id = (int) sessionId.invoke(player);
            if (id <= 0) {
                continue;
            }
            List<?> outputs = (List<?>) devices.invoke(player);
            if (outputs.size() == 1
                    && ((AudioDeviceInfo) outputs.get(0)).getType() == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER) {
                speaker.add(id);
            } else {
                other.add(id);
            }
        }
        // Multiple tracks can share a session, including tracks with different routes.
        speaker.removeAll(other);
        return speaker;
    }

    private void refresh() {
        try {
            Set<Integer> wanted = speakerSessions();
            if (wanted.isEmpty()) {
                if (mixObserver != null) {
                    mixObserver.release();
                    mixObserver = null;
                }
            } else {
                if (mixObserver == null) {
                    // Observe explicit output-mix equalizers without enabling processing on session 0.
                    mixObserver = attach.newInstance(TYPE, ANY_IMPLEMENTATION, Integer.MIN_VALUE, 0);
                    mixObserver.setControlStatusListener((effect, control) -> {
                        if (effect == mixObserver) {
                            refresh();
                        }
                    });
                }
                if (!mixObserver.hasControl()) {
                    wanted.clear();
                } else if (mixObserver.getEnabled()) {
                    // An app can release a still-enabled shared engine.
                    mixObserver.setEnabled(false);
                }
            }
            for (int id : new HashSet<>(sessions.keySet())) {
                if (!wanted.contains(id)) {
                    sessions.remove(id).close();
                }
            }
            for (int id : wanted) {
                Session session = sessions.get(id);
                if (session == null) {
                    try {
                        session = new Session(id);
                        sessions.put(id, session);
                    } catch (ReflectiveOperationException | RuntimeException e) {
                        // A player may disappear between the route snapshot and attachment.
                        Log.w(TAG, "Could not attach speaker dynamics to session " + id, e);
                        continue;
                    }
                }
                session.applyIfOwner();
            }
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("Cannot observe Android playback routes", e);
        }
    }

    private final class Session {
        private final int id;
        private AudioEffect observer;
        private DynamicsProcessing controller;

        Session(int id) throws ReflectiveOperationException {
            this.id = id;
            // The typed constructor writes all bands. Wait for ownership before using it.
            observer = attach.newInstance(TYPE, ANY_IMPLEMENTATION, Integer.MIN_VALUE, id);
            observer.setControlStatusListener((effect, control) -> {
                if (effect == observer && control) {
                    applyIfOwner();
                }
            });
        }

        void applyIfOwner() {
            if (controller != null || observer == null || !observer.hasControl()) {
                return;
            }
            try {
                controller = new DynamicsProcessing(Integer.MIN_VALUE + 1, id, speakerProfile());
                controller.setControlStatusListener((effect, control) -> {
                    if (effect == controller && !control) {
                        releaseController();
                        applyIfOwner();
                    }
                });
                if (!controller.hasControl() || controller.setEnabled(true) != AudioEffect.SUCCESS) {
                    releaseController();
                }
            } catch (RuntimeException e) {
                releaseController();
                Log.w(TAG, "Could not configure speaker dynamics for session " + id, e);
            }
        }

        private void releaseController() {
            if (controller != null) {
                controller.release();
                controller = null;
            }
        }

        void close() {
            observer.release();
            observer = null;
            if (controller != null && controller.hasControl()) {
                controller.setEnabled(false);
            }
            releaseController();
        }
    }

    private static DynamicsProcessing.Config speakerProfile() {
        DynamicsProcessing.Config.Builder profile = new DynamicsProcessing.Config.Builder(
                DynamicsProcessing.VARIANT_FAVOR_FREQUENCY_RESOLUTION, 2,
                false, 0, true, 3, false, 0, true);
        profile.setInputGainAllChannelsTo(-1.0f);
        float[] cutoffs = {200, 700, 20000};
        DynamicsProcessing.Mbc mbc = new DynamicsProcessing.Mbc(true, true, cutoffs.length);
        for (int i = 0; i < cutoffs.length; i++) {
            mbc.setBand(i, new DynamicsProcessing.MbcBand(true, cutoffs[i], 1, 100,
                    2, 0, 8, -60, 1, 0, 0));
        }
        profile.setMbcAllChannelsTo(mbc);
        return profile.build();
    }
}
