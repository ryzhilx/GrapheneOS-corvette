package dev.corvette.probe;

import android.app.Activity;
import android.hardware.*;
import android.media.*;
import android.os.*;
import android.util.Log;
import android.view.*;
import android.widget.TextView;
import java.util.*;

public class Probe extends Activity implements SensorEventListener {
    private static void report(String s) { Log.i("CorvetteProbe", s); }
    private final Map<Integer,Integer> counts = new TreeMap<>();
    private SensorManager sensors;
    private int frames;
    private long start;
    private boolean running;
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        TextView text = new TextView(this);
        text.setGravity(Gravity.CENTER);
        text.setText("PJX110 · Проверка дисплея и датчиков");
        setContentView(text);
        WindowManager.LayoutParams lp = getWindow().getAttributes();
        lp.preferredRefreshRate = 120f;
        getWindow().setAttributes(lp);
        sensors = getSystemService(SensorManager.class);
        for (int type : new int[]{1,2,4,5,8,9,10,11,15}) {
            Sensor s = sensors.getDefaultSensor(type);
            if (s == null) continue;
            try {
                if (sensors.registerListener(this, s, SensorManager.SENSOR_DELAY_NORMAL))
                    counts.put(type,0);
            } catch (SecurityException e) { report("sensor permission " + type); }
        }
        report("vibrators=" + getSystemService(VibratorManager.class).getVibratorIds().length);
        report("audio outputs=" + getSystemService(AudioManager.class).getDevices(AudioManager.GET_DEVICES_OUTPUTS).length);
        report("suspended since boot ms=" + (SystemClock.elapsedRealtime()-SystemClock.uptimeMillis()));
        running = true;
        Choreographer.getInstance().postFrameCallback(new Choreographer.FrameCallback() {
            public void doFrame(long t) {
                if (!running) return;
                if (start == 0) start=t;
                frames++;
                text.setTranslationY((float)(16*Math.sin(frames/20.0)));
                if (t-start < 3500000000L) Choreographer.getInstance().postFrameCallback(this);
                else report("display=" + getDisplay().getMode().getRefreshRate() +
                    " callbacks/s=" + ((frames-1)*1e9/(t-start)));
            }
        });
        text.postDelayed(() -> {
            report("sensor counts=" + counts);
            sensors.unregisterListener(this);
        }, 4100);
        if (getIntent().getBooleanExtra("drm", false)) new Thread(() -> {
            report("DRM starting");
            try (MediaDrm drm = new MediaDrm(UUID.fromString("edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"))) {
                report("Widevine=" + drm.getPropertyString("securityLevel"));
                byte[] id = drm.openSession();
                try { report("DRM session=" + drm.getSecurityLevel(id)); }
                finally { drm.closeSession(id); }
            } catch (Exception e) { report("DRM " + e.getClass().getName()); }
        }).start();
        new Thread(() -> {
            for (String mime : new String[]{"video/avc","video/hevc"}) {
                try { codec(mime); }
                catch (Exception e) { report(mime + " " + e); }
            }
            report("media done");
        }).start();
        text.postDelayed(this::finish, 12000);
    }
    @Override protected void onDestroy() {
        running=false;
        sensors.unregisterListener(this);
        super.onDestroy();
    }
    public void onAccuracyChanged(Sensor s,int value) {}
    public void onSensorChanged(SensorEvent event) {
        counts.computeIfPresent(event.sensor.getType(), (k,v) -> v+1);
    }
    private static void codec(String mime) throws Exception {
        int width=1280, height=720;
        MediaFormat f=MediaFormat.createVideoFormat(mime,width,height);
        f.setInteger(MediaFormat.KEY_COLOR_FORMAT,MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible);
        f.setInteger(MediaFormat.KEY_BIT_RATE,3000000);
        f.setInteger(MediaFormat.KEY_FRAME_RATE,30);
        f.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL,1);
        MediaCodec enc=MediaCodec.createEncoderByType(mime);
        MediaCodec dec=null;
        try {
            enc.configure(f,null,null,MediaCodec.CONFIGURE_FLAG_ENCODE);
            enc.start();
            int i=enc.dequeueInputBuffer(500000);
            if (i<0) throw new Exception("encoder input timeout");
            byte[] pattern=new byte[width*height*3/2];
            Arrays.fill(pattern,(byte)128);
            enc.getInputBuffer(i).put(pattern);
            enc.queueInputBuffer(i,0,pattern.length,0,MediaCodec.BUFFER_FLAG_END_OF_STREAM);
            MediaCodec.BufferInfo b=new MediaCodec.BufferInfo();
            for (int n=0;n<12;n++) {
                int j=enc.dequeueOutputBuffer(b,100000);
                if (j<0) continue;
                if (b.size>0 && (b.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG)==0) {
                    dec=MediaCodec.createDecoderByType(mime);
                    dec.configure(enc.getOutputFormat(),null,null,0);
                    dec.start();
                    int k=dec.dequeueInputBuffer(500000);
                    if (k<0) throw new Exception("decoder input timeout");
                    dec.getInputBuffer(k).put(enc.getOutputBuffer(j));
                    dec.queueInputBuffer(k,0,b.size,0,MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                    enc.releaseOutputBuffer(j,false);
                    for (int m=0;m<12;m++) {
                        int l=dec.dequeueOutputBuffer(b,100000);
                        if(l<0) continue;
                        dec.releaseOutputBuffer(l,false);
                        if (b.size>0) {
                            report(mime+" "+enc.getName()+" -> "+dec.getName()+" bytes="+b.size);
                            return;
                        }
                    }
                    throw new Exception("no decoded frame");
                }
                enc.releaseOutputBuffer(j,false);
            }
            throw new Exception("no encoded frame");
        } finally {
            if(dec!=null) dec.release();
            enc.release();
        }
    }
}
