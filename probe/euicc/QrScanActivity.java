package org.surface.advancedcontrol;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.Insets;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.SurfaceTexture;
import android.graphics.Typeface;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.util.Size;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Self-contained Camera2 + Gallery QR scanner for GSMA SGP.22 eSIM activation
 * codes (LPA:1$...). Uses QrCodec directly on YUV_420_888 Y-plane frames with
 * zero external libraries.
 */
public final class QrScanActivity extends Activity {
    static final String EXTRA_QR_TEXT = "qr_text";
    private static final int REQ_CAMERA = 3101;
    private static final int REQ_PICK_IMAGE = 3102;

    private SettingsTheme theme;
    private EsimStrings str;
    private TextureView previewView;
    private TextView statusLabel;
    private View fallbackPane;
    private TextView fallbackMsg;

    private HandlerThread bgThread;
    private Handler bgHandler;
    private CameraDevice cameraDevice;
    private CameraCaptureSession captureSession;
    private ImageReader imageReader;
    private Size previewSize = new Size(1280, 720);
    private int sensorOrientation = 0;
    private boolean preferFrontCamera = false;
    private boolean hasMultipleCameras = false;
    private final AtomicBoolean decoding = new AtomicBoolean(false);
    private final AtomicBoolean finishedWithResult = new AtomicBoolean(false);
    private byte[] yPlaneBuf;
    private long lastDecodeMs = 0L;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        theme = new SettingsTheme(this);
        str = new EsimStrings(getResources().getConfiguration().getLocales().get(0));
        theme.styleSystemBars(this);
        detectCameraCount();

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        previewView = new TextureView(this);
        root.addView(previewView, new FrameLayout.LayoutParams(-1, -1));

        ViewfinderOverlay overlay = new ViewfinderOverlay(this, theme);
        root.addView(overlay, new FrameLayout.LayoutParams(-1, -1));

        // Fallback pane when camera permission is denied or camera unavailable
        LinearLayout fb = new LinearLayout(this);
        fb.setOrientation(LinearLayout.VERTICAL);
        fb.setGravity(Gravity.CENTER);
        fb.setBackgroundColor(0xEE121316);
        fb.setPadding(theme.dp(32), theme.dp(32), theme.dp(32), theme.dp(32));
        fallbackMsg = new TextView(this);
        fallbackMsg.setTextColor(Color.WHITE);
        fallbackMsg.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        fallbackMsg.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams fmlp = new LinearLayout.LayoutParams(-2, -2);
        fmlp.bottomMargin = theme.dp(18);
        fb.addView(fallbackMsg, fmlp);
        fb.addView(buildOverlayButton(str.importQrImageBtn(), true, this::openImagePicker));
        fb.setVisibility(View.GONE);
        fallbackPane = fb;
        root.addView(fb, new FrameLayout.LayoutParams(-1, -1));

        // Top controls bar (Back, title, Flip camera, Pick image)
        LinearLayout topBar = new LinearLayout(this);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setPadding(theme.dp(16), theme.dp(14), theme.dp(16), theme.dp(14));
        topBar.addView(buildCircleAction(SettingsTheme.ICON_BACK, this::finish));

        TextView title = new TextView(this);
        title.setText(str.scanQrTitle());
        title.setTextColor(Color.WHITE);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(0, -2, 1f);
        tlp.leftMargin = theme.dp(14);
        topBar.addView(title, tlp);

        if (hasMultipleCameras) {
            topBar.addView(buildOverlayButton(str.flipCameraBtn(), false, () -> {
                preferFrontCamera = !preferFrontCamera;
                closeCamera();
                if (previewView.isAvailable()) openCameraIfPermitted();
            }));
            topBar.addView(new View(this), new LinearLayout.LayoutParams(theme.dp(8), 1));
        }
        topBar.addView(buildOverlayButton(str.pickImageShortBtn(), true, this::openImagePicker));
        root.addView(topBar, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));

        // Bottom hint / status pill
        LinearLayout bottomBar = new LinearLayout(this);
        bottomBar.setOrientation(LinearLayout.VERTICAL);
        bottomBar.setGravity(Gravity.CENTER_HORIZONTAL);
        bottomBar.setPadding(theme.dp(24), theme.dp(12), theme.dp(24), theme.dp(28));
        statusLabel = new TextView(this);
        statusLabel.setText(str.scanQrHint());
        statusLabel.setTextColor(Color.WHITE);
        statusLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        statusLabel.setGravity(Gravity.CENTER);
        statusLabel.setBackground(theme.roundedRect(0xAA16181D, 18));
        statusLabel.setPadding(theme.dp(18), theme.dp(10), theme.dp(18), theme.dp(10));
        bottomBar.addView(statusLabel, new LinearLayout.LayoutParams(-2, -2));
        root.addView(bottomBar, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));

        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                topBar.setPadding(theme.dp(16) + bars.left, theme.dp(14) + bars.top,
                        theme.dp(16) + bars.right, theme.dp(14));
                bottomBar.setPadding(theme.dp(24) + bars.left, theme.dp(12),
                        theme.dp(24) + bars.right, theme.dp(24) + bars.bottom);
            }
            return insets;
        });

        setContentView(root);
        previewView.setSurfaceTextureListener(surfaceListener);
    }

    @Override
    protected void onResume() {
        super.onResume();
        startBgThread();
        if (previewView.isAvailable()) {
            openCameraIfPermitted();
        }
    }

    @Override
    protected void onPause() {
        closeCamera();
        stopBgThread();
        super.onPause();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_CAMERA) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                fallbackPane.setVisibility(View.GONE);
                if (previewView.isAvailable()) openCamera();
            } else {
                showFallback(str.cameraPermissionDenied());
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_PICK_IMAGE && resultCode == RESULT_OK && data != null && data.getData() != null) {
            decodeUriAsync(data.getData());
        }
    }

    private void detectCameraCount() {
        try {
            CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
            if (cm != null && cm.getCameraIdList().length > 1) hasMultipleCameras = true;
        } catch (Exception ignored) {}
    }

    private void openImagePicker() {
        Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        pick.addCategory(Intent.CATEGORY_OPENABLE);
        pick.setType("image/*");
        try {
            startActivityForResult(pick, REQ_PICK_IMAGE);
        } catch (Exception e) {
            setStatus(str.qrDecodeFailed(), true);
        }
    }

    private void decodeUriAsync(Uri uri) {
        setStatus(str.decodingQrImage(), false);
        Handler h = bgHandler;
        Runnable task = () -> {
            String decoded = decodeQrFromUri(this, uri);
            runOnUiThread(() -> {
                if (decoded == null || decoded.isEmpty()) {
                    setStatus(str.qrDecodeFailed(), true);
                    return;
                }
                if (EsimPolicy.parseLpaCode(decoded) == null) {
                    setStatus(str.qrNotLpaCode(), true);
                    return;
                }
                deliverResult(decoded);
            });
        };
        if (h != null) h.post(task);
        else new Thread(task, "esim-qr-img").start();
    }

    static String decodeQrFromUri(Context ctx, Uri uri) {
        if (ctx == null || uri == null) return null;
        try {
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            try (InputStream is = ctx.getContentResolver().openInputStream(uri)) {
                if (is == null) return null;
                BitmapFactory.decodeStream(is, null, bounds);
            }
            if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null;
            int sample = 1;
            int maxDim = Math.max(bounds.outWidth, bounds.outHeight);
            while (maxDim / sample > 1600) sample *= 2;

            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inSampleSize = sample;
            opts.inPreferredConfig = Bitmap.Config.ARGB_8888;
            Bitmap bmp;
            try (InputStream is = ctx.getContentResolver().openInputStream(uri)) {
                if (is == null) return null;
                bmp = BitmapFactory.decodeStream(is, null, opts);
            }
            if (bmp == null) return null;
            try {
                int w = bmp.getWidth(), h = bmp.getHeight();
                int[] pixels = new int[w * h];
                bmp.getPixels(pixels, 0, w, 0, 0, w, h);
                return QrCodec.decodeArgb(pixels, w, h);
            } finally {
                bmp.recycle();
            }
        } catch (Exception e) {
            return null;
        }
    }

    private void deliverResult(String text) {
        if (!finishedWithResult.compareAndSet(false, true)) return;
        Intent out = new Intent();
        out.putExtra(EXTRA_QR_TEXT, text);
        setResult(RESULT_OK, out);
        finish();
    }

    private void setStatus(String text, boolean warn) {
        statusLabel.setText(text);
        statusLabel.setBackground(theme.roundedRect(warn ? 0xCC7F1D1D : 0xAA16181D, 18));
    }

    private void showFallback(String msg) {
        fallbackMsg.setText(msg);
        fallbackPane.setVisibility(View.VISIBLE);
    }

    private void startBgThread() {
        if (bgThread != null) return;
        bgThread = new HandlerThread("spx-qr-cam");
        bgThread.start();
        bgHandler = new Handler(bgThread.getLooper());
    }

    private void stopBgThread() {
        if (bgThread == null) return;
        bgThread.quitSafely();
        try {
            bgThread.join(1000);
        } catch (InterruptedException ignored) {}
        bgThread = null;
        bgHandler = null;
    }

    private void openCameraIfPermitted() {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] { Manifest.permission.CAMERA }, REQ_CAMERA);
            return;
        }
        fallbackPane.setVisibility(View.GONE);
        openCamera();
    }

    private String pickCameraId(CameraManager cm) throws CameraAccessException {
        String[] ids = cm.getCameraIdList();
        if (ids.length == 0) return null;
        int targetFacing = preferFrontCamera
                ? CameraCharacteristics.LENS_FACING_FRONT
                : CameraCharacteristics.LENS_FACING_BACK;
        for (String id : ids) {
            Integer facing = cm.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING);
            if (facing != null && facing == targetFacing) return id;
        }
        return ids[0];
    }

    private Size chooseSize(Size[] choices) {
        if (choices == null || choices.length == 0) return new Size(1280, 720);
        Size best = choices[0];
        int bestScore = Integer.MAX_VALUE;
        for (Size s : choices) {
            int w = s.getWidth(), h = s.getHeight();
            if (w < 480 || h < 360 || w > 1920 || h > 1440) continue;
            int score = Math.abs(w - 960) + Math.abs(h - 720);
            if (score < bestScore) {
                bestScore = score;
                best = s;
            }
        }
        return best;
    }

    private void openCamera() {
        if (cameraDevice != null) return;
        CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
        if (cm == null) {
            showFallback(str.cameraUnavailable());
            return;
        }
        try {
            String camId = pickCameraId(cm);
            if (camId == null) {
                showFallback(str.cameraUnavailable());
                return;
            }
            CameraCharacteristics chars = cm.getCameraCharacteristics(camId);
            Integer so = chars.get(CameraCharacteristics.SENSOR_ORIENTATION);
            sensorOrientation = so != null ? so : 0;
            StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            if (map != null) {
                previewSize = chooseSize(map.getOutputSizes(ImageFormat.YUV_420_888));
            }
            configureTransform(previewView.getWidth(), previewView.getHeight());
            imageReader = ImageReader.newInstance(
                    previewSize.getWidth(), previewSize.getHeight(), ImageFormat.YUV_420_888, 2);
            imageReader.setOnImageAvailableListener(onFrameAvailable, bgHandler);
            cm.openCamera(camId, stateCallback, bgHandler);
        } catch (SecurityException e) {
            showFallback(str.cameraPermissionDenied());
        } catch (Exception e) {
            showFallback(str.cameraUnavailable());
        }
    }

    private void closeCamera() {
        try {
            if (captureSession != null) { captureSession.close(); captureSession = null; }
        } catch (Exception ignored) {}
        try {
            if (cameraDevice != null) { cameraDevice.close(); cameraDevice = null; }
        } catch (Exception ignored) {}
        try {
            if (imageReader != null) { imageReader.close(); imageReader = null; }
        } catch (Exception ignored) {}
    }

    private void configureTransform(int viewW, int viewH) {
        if (viewW <= 0 || viewH <= 0 || previewView == null) return;
        int rotation = getWindowManager().getDefaultDisplay().getRotation();
        Matrix matrix = new Matrix();
        RectF viewRect = new RectF(0, 0, viewW, viewH);
        RectF bufRect = new RectF(0, 0, previewSize.getHeight(), previewSize.getWidth());
        float cx = viewRect.centerX(), cy = viewRect.centerY();
        if (rotation == Surface.ROTATION_90 || rotation == Surface.ROTATION_270) {
            bufRect.offset(cx - bufRect.centerX(), cy - bufRect.centerY());
            matrix.setRectToRect(viewRect, bufRect, Matrix.ScaleToFit.FILL);
            float scale = Math.max(
                    (float) viewH / previewSize.getHeight(),
                    (float) viewW / previewSize.getWidth());
            matrix.postScale(scale, scale, cx, cy);
            matrix.postRotate(90 * (rotation - 2), cx, cy);
        } else if (rotation == Surface.ROTATION_180) {
            matrix.postRotate(180, cx, cy);
        }
        runOnUiThread(() -> previewView.setTransform(matrix));
    }

    private final TextureView.SurfaceTextureListener surfaceListener = new TextureView.SurfaceTextureListener() {
        @Override
        public void onSurfaceTextureAvailable(SurfaceTexture st, int width, int height) {
            openCameraIfPermitted();
        }
        @Override
        public void onSurfaceTextureSizeChanged(SurfaceTexture st, int width, int height) {
            configureTransform(width, height);
        }
        @Override
        public boolean onSurfaceTextureDestroyed(SurfaceTexture st) {
            closeCamera();
            return true;
        }
        @Override
        public void onSurfaceTextureUpdated(SurfaceTexture st) {}
    };

    private final CameraDevice.StateCallback stateCallback = new CameraDevice.StateCallback() {
        @Override
        public void onOpened(CameraDevice camera) {
            cameraDevice = camera;
            startPreviewSession();
        }
        @Override
        public void onDisconnected(CameraDevice camera) {
            camera.close();
            cameraDevice = null;
        }
        @Override
        public void onError(CameraDevice camera, int error) {
            camera.close();
            cameraDevice = null;
            runOnUiThread(() -> showFallback(str.cameraUnavailable()));
        }
    };

    private void startPreviewSession() {
        if (cameraDevice == null || imageReader == null || !previewView.isAvailable()) return;
        try {
            SurfaceTexture st = previewView.getSurfaceTexture();
            st.setDefaultBufferSize(previewSize.getWidth(), previewSize.getHeight());
            Surface previewSurface = new Surface(st);
            Surface readerSurface = imageReader.getSurface();
            CaptureRequest.Builder req = cameraDevice.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            req.addTarget(previewSurface);
            req.addTarget(readerSurface);
            req.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
            req.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON);

            cameraDevice.createCaptureSession(
                    Arrays.asList(previewSurface, readerSurface),
                    new CameraCaptureSession.StateCallback() {
                        @Override
                        public void onConfigured(CameraCaptureSession session) {
                            if (cameraDevice == null) return;
                            captureSession = session;
                            try {
                                session.setRepeatingRequest(req.build(), null, bgHandler);
                            } catch (Exception e) {
                                runOnUiThread(() -> showFallback(str.cameraUnavailable()));
                            }
                        }
                        @Override
                        public void onConfigureFailed(CameraCaptureSession session) {
                            runOnUiThread(() -> showFallback(str.cameraUnavailable()));
                        }
                    }, bgHandler);
        } catch (Exception e) {
            runOnUiThread(() -> showFallback(str.cameraUnavailable()));
        }
    }

    private final ImageReader.OnImageAvailableListener onFrameAvailable = reader -> {
        Image img = reader.acquireLatestImage();
        if (img == null) return;
        try {
            if (finishedWithResult.get()) return;
            long now = android.os.SystemClock.uptimeMillis();
            if (now - lastDecodeMs < 140 || !decoding.compareAndSet(false, true)) return;
            lastDecodeMs = now;
            try {
                int w = img.getWidth();
                int h = img.getHeight();
                Image.Plane yPlane = img.getPlanes()[0];
                ByteBuffer buf = yPlane.getBuffer();
                int rowStride = yPlane.getRowStride();
                int pixelStride = yPlane.getPixelStride();
                if (yPlaneBuf == null || yPlaneBuf.length != w * h) yPlaneBuf = new byte[w * h];
                if (pixelStride == 1 && rowStride == w) {
                    buf.get(yPlaneBuf, 0, w * h);
                } else {
                    for (int row = 0; row < h; row++) {
                        int base = row * rowStride;
                        int dst = row * w;
                        if (pixelStride == 1) {
                            buf.position(base);
                            buf.get(yPlaneBuf, dst, w);
                        } else {
                            for (int col = 0; col < w; col++) {
                                yPlaneBuf[dst + col] = buf.get(base + col * pixelStride);
                            }
                        }
                    }
                }
                String decoded = QrCodec.decodeLuma(yPlaneBuf, w, h);
                if (decoded != null && !decoded.isEmpty()) {
                    if (EsimPolicy.parseLpaCode(decoded) != null) {
                        runOnUiThread(() -> deliverResult(decoded));
                    } else {
                        runOnUiThread(() -> setStatus(str.qrNotLpaCode(), true));
                    }
                }
            } finally {
                decoding.set(false);
            }
        } catch (Exception ignored) {
        } finally {
            img.close();
        }
    };

    private View buildCircleAction(int iconKind, Runnable onClick) {
        FrameLayout btn = new FrameLayout(this);
        btn.setBackground(theme.roundedRect(0x9916181D, 999));
        btn.setClickable(true);
        btn.setOnClickListener(v -> onClick.run());
        View glyph = theme.iconView(this, iconKind, Color.WHITE, 20);
        btn.addView(glyph, new FrameLayout.LayoutParams(theme.dp(20), theme.dp(20), Gravity.CENTER));
        btn.setLayoutParams(new LinearLayout.LayoutParams(theme.dp(40), theme.dp(40)));
        return btn;
    }

    private View buildOverlayButton(String text, boolean accent, Runnable onClick) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(accent ? theme.onPrimary : Color.WHITE);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        tv.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        tv.setBackground(theme.roundedRect(accent ? theme.primary : 0xAA16181D, 999));
        tv.setPadding(theme.dp(14), theme.dp(8), theme.dp(14), theme.dp(8));
        tv.setClickable(true);
        tv.setOnClickListener(v -> onClick.run());
        return tv;
    }

    private static final class ViewfinderOverlay extends View {
        private final SettingsTheme theme;
        private final Paint scrimPaint = new Paint();
        private final Paint cornerPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

        ViewfinderOverlay(Context ctx, SettingsTheme theme) {
            super(ctx);
            this.theme = theme;
            scrimPaint.setColor(0x88000000);
            cornerPaint.setColor(Color.WHITE);
            cornerPaint.setStyle(Paint.Style.STROKE);
            cornerPaint.setStrokeWidth(theme.dp(4));
            cornerPaint.setStrokeCap(Paint.Cap.ROUND);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            int w = getWidth(), h = getHeight();
            int box = Math.min(Math.min(w, h) * 62 / 100, theme.dp(320));
            float left = (w - box) / 2f;
            float top = (h - box) / 2f;
            float right = left + box;
            float bottom = top + box;

            canvas.drawRect(0, 0, w, top, scrimPaint);
            canvas.drawRect(0, bottom, w, h, scrimPaint);
            canvas.drawRect(0, top, left, bottom, scrimPaint);
            canvas.drawRect(right, top, w, bottom, scrimPaint);

            float len = theme.dp(28);
            // Four crisp corner brackets
            canvas.drawLine(left, top, left + len, top, cornerPaint);
            canvas.drawLine(left, top, left, top + len, cornerPaint);
            canvas.drawLine(right - len, top, right, top, cornerPaint);
            canvas.drawLine(right, top, right, top + len, cornerPaint);
            canvas.drawLine(left, bottom, left + len, bottom, cornerPaint);
            canvas.drawLine(left, bottom - len, left, bottom, cornerPaint);
            canvas.drawLine(right - len, bottom, right, bottom, cornerPaint);
            canvas.drawLine(right, bottom - len, right, bottom, cornerPaint);
        }
    }
}
