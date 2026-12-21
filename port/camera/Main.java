package dev.corvette.camtest;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.ImageFormat;
import android.graphics.drawable.GradientDrawable;
import android.hardware.camera2.*;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.params.SessionConfiguration;
import android.media.Image;
import android.media.ImageReader;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.provider.MediaStore;
import android.util.Log;
import android.util.Range;
import android.util.Rational;
import android.util.Size;
import android.view.*;
import android.widget.*;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.util.*;

public class Main extends Activity implements SurfaceHolder.Callback {
    static final String TAG = "CorvetteCam";
    static final int MINT = 0xff8ce6cb, DARK = 0xff101416, PANEL = 0xff242b2e;
    static final String[] LABEL = {"Основная", "Широкая", "Макро", "Фронт", "Авто 0,6×", "Зум 2×"};
    static final String[] ID = {"2","3","4","1","0","0"};
    enum Style { Auto, HQ, HDR, Night, RAW, Pro }
    Style style = Style.Auto;
    final Button[] styles = new Button[Style.values().length];
    CameraCharacteristics meta;
    int iso = 400, denominator = 60;
    float focus = -1;
    float ev = 0f;
    boolean aeSupported;
    int aeMinSteps = 0, aeMaxSteps = 0;
    float aeStep = 0.5f;
    SeekBar evBar;
    TextView evLabel;
    int shot;
    Image pending;
    TotalCaptureResult result;
    final Handler main = new Handler(android.os.Looper.getMainLooper());
    CameraManager manager;
    CameraDevice device;
    CameraCaptureSession session;
    ImageReader reader;
    CameraCaptureSession.CaptureCallback previewCallback;
    SurfaceView view;
    TextView info, detail;
    Button shutter;
    final Button[] buttons = new Button[LABEL.length];
    List<String> ids = Collections.emptyList();
    int mode, generation, orientation;
    boolean resumed, ready, busy, asked, saving;
    float zoom;
    String physical;
    ArrayList<byte[]> multiJpegs;
    ArrayList<TotalCaptureResult> multiResults;
    byte[] frameBytes;
    int multiIndex, multiCount;
    boolean autoCapture, autoTriggered;

    boolean raw() { return style == Style.RAW; }
    boolean multi() { return style == Style.HDR || style == Style.Night; }

    int dp(int x) { return Math.round(x * getResources().getDisplayMetrics().density); }

    TextView text(LinearLayout parent, String value, int sp, int color) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setGravity(Gravity.CENTER);
        t.setPadding(0, dp(4), 0, dp(4));
        parent.addView(t, -1, -2);
        return t;
    }

    void paint(Button b, boolean active) {
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(18));
        bg.setColor(active ? MINT : PANEL);
        b.setBackground(bg);
        b.setTextColor(active ? DARK : 0xffeeeeee);
    }

    Button button(LinearLayout row, String value) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setText(value);
        b.setTextSize(14);
        b.setPadding(0, 0, 0, 0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(48), 1);
        lp.setMargins(dp(3), dp(3), dp(3), dp(3));
        row.addView(b, lp);
        return b;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        manager = getSystemService(CameraManager.class);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(DARK);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            android.graphics.Insets a = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            v.setPadding(dp(10) + a.left, dp(6) + a.top, dp(10) + a.right, dp(6) + a.bottom);
            return insets;
        });
        text(root, "CORVETTE    /    CAMERA TEST  3", 13, MINT);
        info = text(root, "Доступ к камере", 17, 0xffffffff);
        FrameLayout box = new FrameLayout(this);
        root.addView(box, new LinearLayout.LayoutParams(-1, 0, 1));
        view = new SurfaceView(this);
        box.addView(view, new FrameLayout.LayoutParams(1, 1, Gravity.CENTER));
        box.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            int w = Math.min(r - l, (b - t) * 3 / 4);
            if (w > 0 && w != view.getLayoutParams().width)
                view.setLayoutParams(new FrameLayout.LayoutParams(w, w * 4 / 3, Gravity.CENTER));
        });
        view.getHolder().setFixedSize(1280, 960);
        view.getHolder().addCallback(this);
        detail = text(root, "", 13, 0xffbecbca);
        detail.setMinLines(2);

        LinearLayout modes = new LinearLayout(this);
        root.addView(modes, -1, -2);
        for (Style s : Style.values()) {
            Button choice = button(modes, s.name());
            choice.setTextSize(13);
            styles[s.ordinal()] = choice;
            choice.setOnClickListener(v -> {
                if (busy) return;
                if (s == Style.Pro && meta != null) manual();
                else select(s);
            });
        }

        LinearLayout evRow = new LinearLayout(this);
        evRow.setGravity(Gravity.CENTER_VERTICAL);
        root.addView(evRow, -1, -2);
        evLabel = new TextView(this);
        evLabel.setTextSize(13);
        evLabel.setTextColor(0xffeeeeee);
        evLabel.setGravity(Gravity.CENTER);
        evRow.addView(evLabel, new LinearLayout.LayoutParams(dp(72), dp(44)));
        evBar = new SeekBar(this);
        evBar.setMax(8);
        evBar.setProgress(4);
        evRow.addView(evBar, new LinearLayout.LayoutParams(0, dp(44), 1));
        evBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
                ev = (progress - 4) * 0.5f;
                updateEvLabel();
                if (fromUser && !busy) restartPreview();
            }
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
        });

        for (int j = 0; j < 2; j++) {
            LinearLayout row = new LinearLayout(this);
            root.addView(row, -1, -2);
            for (int k = 0; k < 3; k++) {
                final int i = j * 3 + k;
                buttons[i] = button(row, LABEL[i]);
                buttons[i].setOnClickListener(v -> {
                    if (busy) return;
                    mode = i;
                    if (style == Style.Pro || (mode >= 4 && raw())) {
                        style = Style.Auto;
                    }
                    asked = false;
                    autoTriggered = false;
                    open(false);
                });
            }
        }
        LinearLayout bottom = new LinearLayout(this);
        root.addView(bottom, -1, -2);
        shutter = button(bottom, "Снять фото");
        paint(shutter, true);
        shutter.setEnabled(false);
        shutter.setOnClickListener(v -> capture());
        setContentView(root);
        refreshIds();

        Intent intent = getIntent();
        String requested = intent.getStringExtra("corvette_style");
        if (requested != null) {
            try { style = Style.valueOf(requested); } catch (Exception ignored) {}
        }
        autoCapture = intent.getBooleanExtra("corvette_capture", false);
    }

    void updateEvLabel() {
        evLabel.setText(String.format(Locale.US, "EV %+.1f", ev));
        boolean enabled = aeSupported && !raw() && style != Style.Pro;
        evBar.setEnabled(enabled);
        evBar.setAlpha(enabled ? 1f : 0.35f);
        evLabel.setAlpha(enabled ? 1f : 0.45f);
    }

    void select(Style s) {
        if (mode >= 4 && (s == Style.RAW || s == Style.Pro)) {
            toast("Выбери отдельную камеру без зума");
            return;
        }
        style = s;
        autoTriggered = false;
        open(false);
    }

    Spinner options(LinearLayout panel, String label, List<String> items, int idx) {
        text(panel, label, 14, MINT);
        Spinner spinner = new Spinner(this);
        spinner.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, items));
        spinner.setSelection(Math.max(0, idx));
        panel.addView(spinner, -1, dp(52));
        return spinner;
    }

    void manual() {
        if (mode >= 4) { toast("Выбери отдельную камеру без зума"); return; }
        if (session == null) { toast("Дождись предпросмотра"); return; }
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(24), dp(10), dp(24), 0);
        List<String> gains = new ArrayList<>(), times = new ArrayList<>(), distances = new ArrayList<>();
        Range<Integer> gain = meta.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);
        Range<Long> exposure = meta.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);
        if (gain == null || exposure == null) { toast("Ручная экспозиция недоступна"); return; }
        for (int i : new int[]{100, 200, 400, 800, 1200, 1600, 3200, 6400})
            if (gain.contains(i)) gains.add("" + i);
        for (int x : new int[]{4000, 2000, 1000, 500, 250, 125, 60, 30, 15, 8, 4, 2, 1})
            if (exposure.contains(1000000000L / x)) times.add("1/" + x);
        if (gains.isEmpty() || times.isEmpty()) { toast("Нет подходящих значений"); return; }
        Spinner g = options(panel, "ISO", gains, gains.indexOf("" + gain.clamp(iso)));
        Spinner t = options(panel, "Выдержка, с", times, times.indexOf("1/" + denominator));
        distances.add("Авто");
        Float near = meta.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        if (near != null && near > 0) {
            distances.add("∞");
            for (int cm : new int[]{100, 50, 25, 15, 10}) if (100f / cm <= near) distances.add(cm + " см");
        }
        Spinner f = options(panel, distances.size() > 1 ? "Фокус" : "Фокус фиксированный", distances,
                distances.indexOf(focus <= 0 ? (focus == 0 ? "∞" : "Авто") : Math.round(100 / focus) + " см"));
        f.setEnabled(distances.size() > 1);
        new AlertDialog.Builder(this).setTitle("Pro · " + LABEL[mode]).setView(panel)
            .setNegativeButton("Отмена", null).setPositiveButton("Применить", (d, w) -> {
                iso = Integer.parseInt(g.getSelectedItem().toString());
                denominator = Integer.parseInt(t.getSelectedItem().toString().substring(2));
                focus = f.getSelectedItemPosition() == 0 ? -1 : f.getSelectedItemPosition() == 1 ? 0 :
                        100f / Integer.parseInt(f.getSelectedItem().toString().split(" ")[0]);
                select(Style.Pro);
            }).show();
    }

    void setEV(CaptureRequest.Builder b, float target) {
        if (!aeSupported) return;
        int steps = Math.round(target / aeStep);
        steps = Math.max(aeMinSteps, Math.min(aeMaxSteps, steps));
        b.set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION, steps);
    }

    void apply(CaptureRequest.Builder b) {
        b.set(CaptureRequest.CONTROL_ZOOM_RATIO, zoom);
        if (style == Style.Pro) {
            b.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_OFF);
            b.set(CaptureRequest.SENSOR_SENSITIVITY, iso);
            long ns = 1000000000L / denominator;
            b.set(CaptureRequest.SENSOR_EXPOSURE_TIME, ns);
            b.set(CaptureRequest.SENSOR_FRAME_DURATION, Math.max(33333333L, ns + 1000000L));
            if (focus >= 0) {
                b.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF);
                b.set(CaptureRequest.LENS_FOCUS_DISTANCE, focus);
            }
        } else {
            if (style == Style.HQ) {
                b.set(CaptureRequest.NOISE_REDUCTION_MODE, CaptureRequest.NOISE_REDUCTION_MODE_HIGH_QUALITY);
                b.set(CaptureRequest.EDGE_MODE, CaptureRequest.EDGE_MODE_HIGH_QUALITY);
                b.set(CaptureRequest.TONEMAP_MODE, CaptureRequest.TONEMAP_MODE_HIGH_QUALITY);
                b.set(CaptureRequest.COLOR_CORRECTION_ABERRATION_MODE,
                        CaptureRequest.COLOR_CORRECTION_ABERRATION_MODE_HIGH_QUALITY);
            }
            if (!raw()) {
                if (style == Style.Night) setEV(b, ev + 0.7f);
                else setEV(b, ev);
            }
        }
    }

    String report(TotalCaptureResult r) {
        Long ns = r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        String s = "ISO " + r.get(CaptureResult.SENSOR_SENSITIVITY) + " · " +
                (ns == null ? "—" : String.format(Locale.US, "%.2f мс", ns / 1e6));
        Integer comp = r.get(CaptureResult.CONTROL_AE_EXPOSURE_COMPENSATION);
        if (aeSupported && comp != null && style != Style.Pro) {
            s += String.format(Locale.US, " · EV %+.2f", comp * aeStep);
        }
        if (style == Style.HQ) {
            s += " · NR/Edge/Tone: " + r.get(CaptureResult.NOISE_REDUCTION_MODE) + "/" +
                    r.get(CaptureResult.EDGE_MODE) + "/" + r.get(CaptureResult.TONEMAP_MODE);
        }
        return s;
    }

    void refreshIds() {
        try {
            ids = Arrays.asList(manager.getCameraIdList());
            Log.i(TAG, "Camera2 IDs: " + ids + " physical 0: " + manager.getCameraCharacteristics("0").getPhysicalCameraIds());
        } catch (Exception e) { Log.w(TAG, "Camera2: " + e); }
    }

    @Override public void surfaceCreated(SurfaceHolder h) {}
    @Override public void surfaceChanged(SurfaceHolder h, int format, int w, int height) {
        ready = true;
        open(false);
    }
    @Override public void surfaceDestroyed(SurfaceHolder h) { ready = false; close(); }
    @Override public void onResume() { super.onResume(); resumed = true; open(false); }
    @Override public void onPause() { resumed = false; close(); super.onPause(); }
    @Override public void onRequestPermissionsResult(int code, String[] p, int[] results) {
        super.onRequestPermissionsResult(code, p, results);
        if (resumed) open(false);
    }

    void close() {
        generation++;
        shot++;
        if (pending != null) pending.close();
        pending = null;
        result = null;
        frameBytes = null;
        multiJpegs = null;
        multiResults = null;
        previewCallback = null;
        if (session != null) session.close();
        if (device != null) device.close();
        if (reader != null) reader.close();
        session = null;
        device = null;
        reader = null;
        busy = false;
        saving = false;
        shutter.setEnabled(false);
    }

    void error(int gen, String message) {
        if (gen != generation) return;
        Log.w(TAG, LABEL[mode] + " " + message);
        if (mode < 2 && physical != null) { open(true); return; }
        close();
        info.setText(LABEL[mode] + " · недоступно");
        detail.setText(message + "\nCamera2: " + ids);
    }

    void open(boolean fallback) {
        close();
        final int gen = generation;
        for (Style s : Style.values()) paint(styles[s.ordinal()], s == style);
        shutter.setText(raw() ? "Снять DNG" : style == Style.HDR ? "HDR ×3" :
                style == Style.Night ? "Night ×5" : "Снять фото · " + style);
        for (int i = 0; i < buttons.length; i++) paint(buttons[i], mode == i);
        if (!ready || !resumed) { updateEvLabel(); return; }
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            detail.setText("Разреши доступ к камере и выбери модуль");
            updateEvLabel();
            if (!asked) {
                asked = true;
                requestPermissions(new String[]{Manifest.permission.CAMERA}, 1);
            }
            return;
        }
        refreshIds();
        physical = null;
        aeSupported = false;
        aeMinSteps = aeMaxSteps = 0;
        aeStep = 0.5f;
        info.setText(LABEL[mode] + " · подключение…");
        detail.setText("Camera2: " + ids);
        try {
            String id = ID[mode];
            zoom = mode == 4 ? 0.6f : mode == 5 ? 2f : 1f;
            if (mode < 2 && !ids.contains(id) && !fallback &&
                    manager.getCameraCharacteristics("0").getPhysicalCameraIds().contains(id)) {
                physical = id;
                id = "0";
            } else if (mode < 2 && (fallback || !ids.contains(id))) {
                id = "0";
                zoom = mode == 1 ? 0.6f : 1f;
            }
            if (!ids.contains(id)) { error(gen, "ID " + id + " скрыт от приложения"); return; }
            meta = manager.getCameraCharacteristics(id);
            if (raw() && !id.equals(ID[mode])) throw new IllegalArgumentException("Для RAW нужен прямой доступ");
            orientation = meta.get(CameraCharacteristics.SENSOR_ORIENTATION);
            Range<Integer> compRange = meta.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE);
            Rational compStep = meta.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP);
            if (compRange != null && compRange.getUpper() > compRange.getLower()) {
                aeSupported = true;
                aeMinSteps = compRange.getLower();
                aeMaxSteps = compRange.getUpper();
            }
            if (compStep != null && compStep.floatValue() > 0) aeStep = compStep.floatValue();
            Range<Float> range = meta.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE);
            if (range != null && !range.contains(zoom)) { error(gen, "Зум вне диапазона " + range); return; }
            CameraCharacteristics sensor = physical == null ? meta : manager.getCameraCharacteristics(physical);
            int format = raw() ? ImageFormat.RAW_SENSOR : ImageFormat.JPEG;
            Size jpeg = Arrays.stream(sensor.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                    .getOutputSizes(format)).filter(s -> s.getWidth() * 3 == s.getHeight() * 4)
                    .max(Comparator.comparingInt(Size::getWidth)).orElseThrow();
            reader = ImageReader.newInstance(jpeg.getWidth(), jpeg.getHeight(), format, 2);
            reader.setOnImageAvailableListener(r -> {
                if (gen != generation) return;
                Image image = r.acquireNextImage();
                if (image == null) return;
                if (multi()) {
                    if (!busy || frameBytes != null) { image.close(); return; }
                    try (Image frame = image) {
                        Image.Plane plane = frame.getPlanes()[0];
                        ByteBuffer b = plane.getBuffer();
                        byte[] data = new byte[b.remaining()];
                        b.get(data);
                        frameBytes = data;
                    } catch (Throwable t) {
                        Log.w(TAG, "Frame read failed", t);
                    }
                    multiFrameReady(gen, shot);
                    return;
                }
                if (!busy || pending != null) { image.close(); return; }
                pending = image;
                pair(gen);
            }, main);
            manager.openCamera(id, getMainExecutor(), new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice d) {
                    if (gen != generation) { d.close(); return; }
                    device = d;
                    configure(gen, jpeg);
                }
                @Override public void onDisconnected(CameraDevice d) { d.close(); error(gen, "Камера отключена"); }
                @Override public void onError(CameraDevice d, int code) { d.close(); error(gen, "CameraDevice: " + code); }
            });
        } catch (Exception e) {
            error(gen, e.getClass().getSimpleName() + ": " + e.getMessage());
        }
        updateEvLabel();
    }

    void restartPreview() {
        if (session == null || device == null || previewCallback == null || !ready) return;
        try {
            CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            b.addTarget(view.getHolder().getSurface());
            apply(b);
            session.setRepeatingRequest(b.build(), previewCallback, main);
        } catch (Exception e) { Log.w(TAG, "Preview update: " + e); }
    }

    void configure(int gen, Size jpeg) {
        try {
            OutputConfiguration display = new OutputConfiguration(view.getHolder().getSurface());
            OutputConfiguration photo = new OutputConfiguration(reader.getSurface());
            if (physical != null) {
                display.setPhysicalCameraId(physical);
                photo.setPhysicalCameraId(physical);
            }
            device.createCaptureSession(new SessionConfiguration(SessionConfiguration.SESSION_REGULAR,
                    Arrays.asList(display, photo), getMainExecutor(), new CameraCaptureSession.StateCallback() {
                @Override public void onConfigureFailed(CameraCaptureSession s) {
                    error(gen, "Ошибка конфигурации потока");
                }
                @Override public void onConfigured(CameraCaptureSession s) {
                    if (gen != generation) { s.close(); return; }
                    session = s;
                    try {
                        CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                        b.addTarget(view.getHolder().getSurface());
                        apply(b);
                        previewCallback = new CameraCaptureSession.CaptureCallback() {
                            String previous = "";
                            @Override public void onCaptureCompleted(CameraCaptureSession cs, CaptureRequest req, TotalCaptureResult r) {
                                if (gen != generation) return;
                                String active = r.get(CaptureResult.LOGICAL_MULTI_CAMERA_ACTIVE_PHYSICAL_ID);
                                String actual = physical != null ? (r.getPhysicalCameraTotalResults().containsKey(physical)
                                        ? "физ. " + physical : "запрошен " + physical)
                                        : active != null ? "активен " + active : "камера " + device.getId();
                                boolean first = previous.isEmpty();
                                if (first || !previous.equals(actual)) {
                                    previous = actual;
                                    String status = LABEL[mode] + " · ID " + device.getId() + " · " + actual;
                                    info.setText(status);
                                    String format = (raw() ? "DNG " : "JPEG ") + jpeg + " · " + style;
                                    Log.i(TAG, status + " " + format + " " + report(r));
                                    detail.setText(format + " · " + String.format(Locale.US, "%.1f", zoom) +
                                            "×\n" + report(r));
                                    shutter.setEnabled(!busy);
                                }
                                if (autoCapture && !autoTriggered && !busy) {
                                    autoTriggered = true;
                                    main.postDelayed(() -> {
                                        if (gen == generation && !busy && session != null) capture();
                                    }, 900);
                                }
                            }
                            @Override public void onCaptureFailed(CameraCaptureSession cs, CaptureRequest req, CaptureFailure f) {
                                error(gen, "Ошибка предпросмотра: " + f.getReason());
                            }
                        };
                        s.setRepeatingRequest(b.build(), previewCallback, main);
                    } catch (Exception e) { error(gen, e.toString()); }
                }
            }));
        } catch (Exception e) { error(gen, e.toString()); }
    }

    void finishShot(int gen) {
        if (gen != generation) return;
        shot++;
        if (pending != null) pending.close();
        pending = null;
        result = null;
        frameBytes = null;
        multiJpegs = null;
        multiResults = null;
        busy = false;
        saving = false;
        shutter.setEnabled(true);
    }

    interface Writer { void write(OutputStream out) throws Exception; }

    void pair(int gen) {
        if (pending == null || result == null || gen != generation) return;
        final int token = shot;
        Writer writer;
        String name = "Corvette_" + style + "_" + ID[mode] + "_" + System.currentTimeMillis() +
                (raw() ? ".dng" : ".jpg");
        try (Image frame = pending) {
            pending = null;
            if (!Objects.equals(result.get(CaptureResult.SENSOR_TIMESTAMP), frame.getTimestamp()))
                throw new IllegalStateException("Время кадра не совпадает");
            Image.Plane plane = frame.getPlanes()[0];
            ByteBuffer src = plane.getBuffer();
            if (raw()) {
                int width = frame.getWidth(), height = frame.getHeight(), stride = plane.getRowStride();
                if (plane.getPixelStride() != 2) throw new IllegalStateException("Неизвестный формат RAW");
                ByteBuffer data = ByteBuffer.allocateDirect(width * height * 2);
                for (int y = 0; y < height; y++) {
                    src.limit(y * stride + width * 2).position(y * stride);
                    data.put(src);
                }
                data.flip();
                CameraCharacteristics camera = meta;
                TotalCaptureResult settings = result;
                int rotation = orientation;
                writer = out -> {
                    try (DngCreator dng = new DngCreator(camera, settings)) {
                        dng.setOrientation(rotation == 90 ? 6 : rotation == 270 ? 8 : rotation == 180 ? 3 : 1);
                        dng.writeByteBuffer(out, new Size(width, height), data, 0);
                    }
                };
            } else {
                byte[] data = new byte[src.remaining()];
                src.get(data);
                writer = out -> out.write(data);
            }
        } catch (Exception e) {
            finishShot(gen);
            toast("Ошибка кадра: " + e.getMessage());
            return;
        }
        saving = true;
        final Writer w = writer;
        new Thread(() -> {
            try { save(w, name); }
            finally { main.post(() -> { if (token == shot) finishShot(gen); }); }
        }).start();
    }

    void requestMultiFrame(int gen, int token) {
        if (gen != generation || token != shot) return;
        try {
            int frameIndex = multiIndex;
            CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
            b.addTarget(reader.getSurface());
            b.set(CaptureRequest.JPEG_ORIENTATION, orientation);
            b.set(CaptureRequest.JPEG_QUALITY, (byte) 98);
            b.set(CaptureRequest.CONTROL_ZOOM_RATIO, zoom);
            float targetEv = ev;
            if (style == Style.HDR) {
                if (!aeSupported) throw new IllegalStateException("HDR требует экспокоррекцию");
                int mid = multiCount / 2;
                targetEv = ev + (frameIndex - mid) * 2.0f;
            } else if (style == Style.Night) {
                targetEv = ev + 0.7f;
                b.set(CaptureRequest.NOISE_REDUCTION_MODE, CaptureRequest.NOISE_REDUCTION_MODE_HIGH_QUALITY);
                b.set(CaptureRequest.EDGE_MODE, CaptureRequest.EDGE_MODE_HIGH_QUALITY);
            }
            setEV(b, targetEv);
            detail.setText(style + " · кадр " + (frameIndex + 1) + "/" + multiCount + "…");
            session.capture(b.build(), new CameraCaptureSession.CaptureCallback() {
                @Override public void onCaptureCompleted(CameraCaptureSession cs, CaptureRequest req, TotalCaptureResult r) {
                    if (gen != generation || token != shot || frameIndex != multiIndex) return;
                    result = r;
                    Log.i(TAG, "Frame " + style + " " + (frameIndex + 1) + "/" + multiCount + " " + report(r));
                    multiFrameReady(gen, token);
                }
                @Override public void onCaptureFailed(CameraCaptureSession cs, CaptureRequest req, CaptureFailure f) {
                    if (gen == generation && token == shot) {
                        finishShot(gen);
                        toast("Ошибка кадра");
                    }
                }
            }, main);
        } catch (Exception e) {
            finishShot(gen);
            toast("Ошибка: " + e.getMessage());
        }
    }

    void multiFrameReady(int gen, int token) {
        if (gen != generation || token != shot) return;
        if (result == null || frameBytes == null) return;
        multiResults.add(result);
        multiJpegs.add(frameBytes);
        result = null;
        frameBytes = null;
        multiIndex++;
        if (multiIndex < multiCount) {
            requestMultiFrame(gen, token);
            return;
        }
        final List<byte[]> frames = new ArrayList<>(multiJpegs);
        final List<TotalCaptureResult> results = new ArrayList<>(multiResults);
        final boolean night = style == Style.Night;
        final String styleName = style.name();
        final int orient = orientation;
        final int camMode = mode;
        final int count = multiCount;
        busy = true;
        saving = true;
        shutter.setEnabled(false);
        detail.setText(styleName + " · обработка " + count + " кадров…");
        new Thread(() -> {
            byte[] out = null;
            Throwable err = null;
            try {
                out = Enhance.process(frames, night, orient);
            } catch (Throwable t) {
                err = t;
            }
            final byte[] processed = out;
            final Throwable failure = err;
            if (gen != generation || token != shot) return;
            if (failure != null || processed == null) {
                Log.e(TAG, "Enhance failed", failure);
                main.post(() -> {
                    if (gen == generation && token == shot) {
                        toast("Ошибка обработки кадра");
                        finishShot(gen);
                    }
                });
                return;
            }
            String name = "Corvette_" + styleName + "_" + ID[camMode] + "_" + System.currentTimeMillis() + ".jpg";
            save(os -> os.write(processed), name);
            main.post(() -> {
                if (gen == generation && token == shot) {
                    detail.setText(styleName + " · сохранено · " + processed.length / 1024 + " КБ");
                    finishShot(gen);
                }
            });
        }, "CorvetteEnhance").start();
    }

    void capture() {
        if (session == null || busy) return;
        final int gen = generation;
        final int token = ++shot;
        saving = false;
        busy = true;
        shutter.setEnabled(false);
        if (multi()) {
            multiJpegs = new ArrayList<>();
            multiResults = new ArrayList<>();
            multiIndex = 0;
            multiCount = style == Style.HDR ? 3 : 5;
            frameBytes = null;
            result = null;
            saving = true;
            requestMultiFrame(gen, token);
            return;
        }
        main.postDelayed(() -> {
            if (token == shot && busy && !saving) {
                toast("Камера не вернула кадр");
                open(false);
            }
        }, 20000);
        try {
            CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
            b.addTarget(reader.getSurface());
            if (!raw()) {
                b.set(CaptureRequest.JPEG_ORIENTATION, orientation);
                if (style == Style.HQ) b.set(CaptureRequest.JPEG_QUALITY, (byte) 98);
            }
            apply(b);
            session.capture(b.build(), new CameraCaptureSession.CaptureCallback() {
                @Override public void onCaptureCompleted(CameraCaptureSession cs, CaptureRequest req, TotalCaptureResult r) {
                    if (token != shot || gen != generation) return;
                    result = r;
                    String stats = "Кадр · " + style + " · ID " + device.getId() + "\n" + report(r);
                    detail.setText(stats);
                    Log.i(TAG, stats.replace('\n', ' '));
                    pair(gen);
                }
                @Override public void onCaptureFailed(CameraCaptureSession cs, CaptureRequest req, CaptureFailure f) {
                    if (gen == generation && token == shot) {
                        finishShot(gen);
                        toast("Ошибка снимка");
                    }
                }
            }, main);
        } catch (Exception e) {
            finishShot(gen);
            toast("Ошибка: " + e.getMessage());
        }
    }

    void toast(String msg) { runOnUiThread(() -> Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()); }

    void save(Writer writer, String name) {
        Uri uri = null;
        try {
            ContentValues values = new ContentValues();
            values.put(MediaStore.Images.Media.DISPLAY_NAME, name);
            values.put(MediaStore.Images.Media.MIME_TYPE, name.endsWith(".dng") ? "image/x-adobe-dng" : "image/jpeg");
            values.put(MediaStore.Images.Media.RELATIVE_PATH, "DCIM/CorvetteTest");
            values.put(MediaStore.Images.Media.IS_PENDING, 1);
            uri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
            try (OutputStream out = getContentResolver().openOutputStream(uri)) { writer.write(out); }
            values.clear();
            values.put(MediaStore.Images.Media.IS_PENDING, 0);
            if (getContentResolver().update(uri, values, null, null) != 1) throw new IllegalStateException();
            toast("Фото сохранено");
        } catch (Exception e) {
            Log.w(TAG, "Save: " + e.getClass().getSimpleName());
            if (uri != null) try { getContentResolver().delete(uri, null, null); } catch (Exception ignored) {}
            toast("Не удалось сохранить фото");
        }
    }
}
