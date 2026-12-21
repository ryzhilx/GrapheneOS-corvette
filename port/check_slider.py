from pathlib import Path
import subprocess
import sys
import tempfile


def verify(top):
    src = (top / "frameworks/base/services/core/java/com/android/server/policy/PhoneWindowManager.java").read_text()
    methods = src[src.index("    private void updateCorvetteSlider()"):src.index("    HdmiControl mHdmiControl;")]
    event = src[src.index("        if (!isInjected && event.getKeyCode() == KeyEvent.KEYCODE_F3"):]
    event = event[:event.index("        if (DEBUG_INPUT)")]
    jdk = top / "prebuilts/jdk/jdk21/linux-x86/bin"
    jar = top / "out/soong/.intermediates/frameworks/base/framework-minus-apex-headers/android_common/turbine/framework.jar"
    if not methods or not event or not jar.is_file():
        raise ValueError("Check slider integration and framework headers")
    probe = """import android.content.Context;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.media.AudioManager;
import android.util.Slog;
import java.io.*;
class SliderProbe {
    Context mContext;
    static final String TAG = "Probe";
""" + methods + "int route(KeyEvent event, boolean isInjected) {" + event + "return 1;}}"
    test = r"""import java.io.*;
class SliderTest {
    static String TAG = "test";
    static int mode = -1, updates = 0;
    static File stateFile;
    static class AudioManager {
        static final int RINGER_MODE_SILENT=0, RINGER_MODE_VIBRATE=1, RINGER_MODE_NORMAL=2;
        int getRingerModeInternal() { return mode; }
        void setRingerModeInternal(int m) { mode=m; updates++; }
    }
    static class Slog { static void w(String a,String b,Exception e) {} }
    AudioManager getSystemService(Class<?> c) { return new AudioManager(); }
    SliderTest mContext = this;
    static void check(boolean b) { if (!b) throw new AssertionError(); }
    public static void main(String[] args) throws Exception {
        SliderTest t = new SliderTest();
        stateFile = new File(args[0]);
        t.updateCorvetteSlider();
        check(updates == 0);
        for (int i=1; i<=3; i++) {
            java.nio.file.Files.writeString(stateFile.toPath(), i + "\n");
            t.updateCorvetteSlider();
            t.updateCorvetteSlider();
            check(mode == i-1 && updates == i);
        }
        for (String line : new String[]{"0\n","-1\n","4\n","","12\n","1"}) {
            java.nio.file.Files.writeString(stateFile.toPath(), line);
            t.updateCorvetteSlider();
            check(updates == 3);
        }
    }
""" + methods.split("    private void scheduleCorvetteSlider")[0].replace(
        '"/proc/tristatekey/tri_state"', "stateFile") + "}"
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        root = Path(tmp)
        (root / "SliderProbe.java").write_text(probe)
        (root / "SliderTest.java").write_text(test)
        subprocess.run([jdk / "javac", "-proc:none", "-classpath", jar, "SliderProbe.java"], cwd=root, check=True)
        subprocess.run([jdk / "java", "SliderTest.java", "state"], cwd=root, check=True)
    print("Slider: headers OK, 3 modes, repeated positions, missing file and 6 invalid inputs passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
