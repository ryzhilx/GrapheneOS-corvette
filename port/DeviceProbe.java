import android.media.MediaDrm;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyInfo;
import android.security.keystore.KeyProperties;
import java.security.KeyStore;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.SecretKeyFactory;

public class DeviceProbe {
    public static void main(String[] args) throws Exception {
        android.os.Looper.prepareMainLooper();
        Class<?> activityThread = Class.forName("android.app.ActivityThread");
        Object thread = activityThread.getMethod("systemMain").invoke(null);
        if (args.length > 0 && args[0].equals("ims")) {
            android.content.Context context = (android.content.Context)
                activityThread.getMethod("getSystemContext").invoke(thread);
            android.telephony.TelephonyManager tm =
                context.getSystemService(android.telephony.TelephonyManager.class);
            for (String method : new String[]{"isImsRegistered", "isVolteAvailable", "isWifiCallingAvailable"}) {
                System.out.println(method + "=" + tm.getClass().getMethod(method).invoke(tm));
            }
            return;
        }
        try (MediaDrm drm = new MediaDrm(UUID.fromString("edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"))) {
            System.out.println("Widevine property: " + drm.getPropertyString("securityLevel"));
            byte[] session = drm.openSession();
            try {
                System.out.println("Widevine session level: " + drm.getSecurityLevel(session));
            } finally {
                drm.closeSession(session);
            }
        } catch (Exception e) {
            System.out.println("Widevine: " + e);
        }
        if (args.length > 0 && args[0].equals("drm")) return;
        try {
            if (java.security.Security.getProvider("AndroidKeyStore") == null)
                Class.forName("android.security.keystore2.AndroidKeyStoreProvider").getMethod("install").invoke(null);
            KeyStore store = KeyStore.getInstance("AndroidKeyStore");
            store.load(null);
            for (boolean strong : new boolean[]{false, true}) {
                String alias = "corvette-probe-" + UUID.randomUUID();
                try {
                    KeyGenerator generator = KeyGenerator.getInstance("AES", "AndroidKeyStore");
                    generator.init(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT)
                        .setKeySize(128).setBlockModes("GCM").setEncryptionPaddings("NoPadding")
                        .setIsStrongBoxBacked(strong).build());
                    SecretKey key = generator.generateKey();
                    KeyInfo info = (KeyInfo)SecretKeyFactory.getInstance("AES", "AndroidKeyStore")
                        .getKeySpec(key, KeyInfo.class);
                    Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                    cipher.init(Cipher.ENCRYPT_MODE, key);
                    System.out.println("StrongBox requested=" + strong + " level=" +
                        info.getSecurityLevel() + " encrypted bytes=" + cipher.doFinal(new byte[16]).length);
                } catch (Exception e) {
                    System.out.println("StrongBox requested=" + strong + " error=" + e);
                } finally {
                    store.deleteEntry(alias);
                    System.out.println("Test key removed=" + !store.containsAlias(alias));
                }
            }
        } catch (Exception e) {
            System.out.println("Keystore probe: " + e);
        }
    }
}
