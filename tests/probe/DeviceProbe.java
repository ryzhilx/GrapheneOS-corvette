import android.media.MediaDrm;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyInfo;
import android.security.keystore.KeyProperties;
import java.security.KeyStore;
import java.security.KeyPairGenerator;
import java.security.SecureRandom;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.security.cert.X509Certificate;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.SecretKeyFactory;

public class DeviceProbe {
    // Local interoperability test only. The temporary issuer has no OEM trust.
    // No serial, modem identifiers, certificates or key material are exported.
    private static void localAttestation(boolean individual, boolean boot) throws Exception {
        if (java.security.Security.getProvider("AndroidKeyStore") == null)
            Class.forName("android.security.keystore2.AndroidKeyStoreProvider").getMethod("install").invoke(null);
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        var factory = java.security.KeyFactory.getInstance("EC", "AndroidKeyStore");
        boolean failed = false;
        for (boolean strong : new boolean[]{false, true}) {
            String issuer = "corvette-local-" + UUID.randomUUID();
            int level = strong ? KeyProperties.SECURITY_LEVEL_STRONGBOX
                               : KeyProperties.SECURITY_LEVEL_TRUSTED_ENVIRONMENT;
            try {
                var generator = KeyPairGenerator.getInstance("EC", "AndroidKeyStore");
                generator.initialize(new KeyGenParameterSpec.Builder(issuer, KeyProperties.PURPOSE_ATTEST_KEY)
                        .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                        .setDigests(KeyProperties.DIGEST_SHA256).setIsStrongBoxBacked(strong).build());
                var signer = generator.generateKeyPair();
                if (factory.getKeySpec(signer.getPrivate(), KeyInfo.class).getSecurityLevel() != level)
                    throw new IllegalStateException("Issuer level mismatch");
                String[] cases = boot ? new String[]{"none"} : individual
                        ? new String[]{"BRAND", "DEVICE", "PRODUCT", "MANUFACTURER", "MODEL"}
                        : new String[]{"none", "all"};
                for (String field : cases) {
                    String leaf = issuer + "-leaf-" + field;
                    String label = "Local issuer level=" + level + " properties=" + field;
                    try {
                        byte[] challenge = new byte[32];
                        new SecureRandom().nextBytes(challenge);
                        var spec = new KeyGenParameterSpec.Builder(leaf, KeyProperties.PURPOSE_SIGN)
                                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                                .setDigests(KeyProperties.DIGEST_SHA256).setIsStrongBoxBacked(strong)
                                .setAttestKeyAlias(issuer).setAttestationChallenge(challenge)
                                .setDevicePropertiesAttestationIncluded(!field.equals("none")).build();
                        java.security.PublicKey publicKey;
                        if (individual) {
                            singleProperty(spec, level, field);
                            publicKey = store.getCertificate(leaf).getPublicKey();
                        } else {
                            generator.initialize(spec);
                            publicKey = generator.generateKeyPair().getPublic();
                        }
                        var cert = (X509Certificate) store.getCertificate(leaf);
                        cert.verify(signer.getPublic());
                        var privateKey = (java.security.PrivateKey) store.getKey(leaf, null);
                        if (!java.util.Arrays.equals(cert.getPublicKey().getEncoded(), publicKey.getEncoded())
                                || cert.getExtensionValue("1.3.6.1.4.1.11129.2.1.17") == null
                                || factory.getKeySpec(privateKey, KeyInfo.class).getSecurityLevel() != level)
                            throw new IllegalStateException("Unexpected local attestation");
                        Signature proof = Signature.getInstance("SHA256withECDSA");
                        proof.initSign(privateKey);
                        proof.update(challenge);
                        byte[] signed = proof.sign();
                        proof.initVerify(cert);
                        proof.update(challenge);
                        if (!proof.verify(signed)) throw new IllegalStateException("Leaf signature mismatch");
                        if (boot) BootEvidence.inspect(cert, challenge, level);
                        System.out.println(label + " signature verified");
                    } catch (Exception e) {
                        reportError(label, e);
                        failed = true;
                    } finally {
                        store.deleteEntry(leaf);
                        if (store.containsAlias(leaf)) throw new IllegalStateException("Leaf not removed");
                    }
                }
            } catch (java.security.ProviderException | java.security.InvalidAlgorithmParameterException e) {
                reportError("Issuer generation level=" + level, e);
                failed = true;
            } finally {
                store.deleteEntry(issuer);
                if (store.containsAlias(issuer)) throw new IllegalStateException("Issuer not removed");
            }
        }
        if (failed && boot) throw new IllegalStateException("Boot evidence incomplete");
    }

    // Platform-only app_process test modeled on AOSP AttestKeyTest.cpp.
    // Keep one of the five OS-supplied tags unchanged. Never supply ID values.
    private static void singleProperty(KeyGenParameterSpec spec, int level, String field) throws Exception {
        Class<?> spi = Class.forName("android.security.keystore2.AndroidKeyStoreKeyPairGeneratorSpi");
        var ec = (java.security.KeyPairGeneratorSpi) Class.forName(spi.getName() + "$EC")
                .getConstructor().newInstance();
        ec.initialize(spec, new SecureRandom());
        var construct = spi.getDeclaredMethod("constructKeyGenerationArguments");
        construct.setAccessible(true);
        var params = new java.util.ArrayList<>((java.util.Collection<?>) construct.invoke(ec));
        Class<?> tags = Class.forName("android.hardware.security.keymint.Tag");
        var propertyTags = new java.util.HashSet<Integer>();
        for (String name : new String[]{"BRAND", "DEVICE", "PRODUCT", "MANUFACTURER", "MODEL"})
            propertyTags.add(tags.getField("ATTESTATION_ID_" + name).getInt(null));
        int keep = tags.getField("ATTESTATION_ID_" + field).getInt(null);
        int count = 0;
        var it = params.iterator();
        while (it.hasNext()) {
            Object p = it.next();
            int tag = p.getClass().getField("tag").getInt(p);
            if (propertyTags.contains(tag)) {
                if (tag == keep) count++;
                else it.remove();
            }
        }
        if (count != 1) throw new IllegalStateException("Expected one property tag");
        Class<?> kd = Class.forName("android.system.keystore2.KeyDescriptor");
        Object key = kd.getConstructor().newInstance();
        kd.getField("alias").set(key, spec.getKeystoreAlias());
        kd.getField("domain").setInt(key, Class.forName("android.system.keystore2.Domain").getField("APP").getInt(null));
        kd.getField("nspace").setLong(key, -1L);
        var issuer = spi.getDeclaredField("mAttestKeyDescriptor");
        issuer.setAccessible(true);
        var ks = Class.forName("android.security.KeyStore2").getMethod("getInstance").invoke(null);
        var sl = ks.getClass().getMethod("getSecurityLevel", int.class).invoke(ks, level);
        byte[] entropy = new byte[32];
        new SecureRandom().nextBytes(entropy);
        sl.getClass().getMethod("generateKey", kd, kd, java.util.Collection.class, int.class, byte[].class)
                .invoke(sl, key, java.util.Objects.requireNonNull(issuer.get(ec)), params, 0, entropy);
    }

    private static void reportError(String label, Throwable cause) {
        while (!(cause instanceof android.security.KeyStoreException) && cause.getCause() != null)
            cause = cause.getCause();
        String code = cause instanceof android.security.KeyStoreException
                ? " code=" + ((android.security.KeyStoreException) cause).getNumericErrorCode() : "";
        System.out.println(label + " error=" + cause.getClass().getName() + code);
    }

    // Checks key issuance and chain consistency, not trust in a device or root.
    private static void checkEc(boolean attest) throws Exception {
        if (java.security.Security.getProvider("AndroidKeyStore") == null)
            Class.forName("android.security.keystore2.AndroidKeyStoreProvider").getMethod("install").invoke(null);
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        for (boolean strong : new boolean[]{false, true}) {
            String alias = "corvette-ec-" + UUID.randomUUID();
            try {
                byte[] challenge = new byte[32];
                new SecureRandom().nextBytes(challenge);
                KeyPairGenerator generator = KeyPairGenerator.getInstance("EC", "AndroidKeyStore");
                var spec = new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256).setIsStrongBoxBacked(strong);
                if (attest) spec.setAttestationChallenge(challenge);
                generator.initialize(spec.build());
                var pair = generator.generateKeyPair();
                if (!attest) {
                    var factory = java.security.KeyFactory.getInstance("EC", "AndroidKeyStore");
                    var info = factory.getKeySpec(pair.getPrivate(), KeyInfo.class);
                    int expected = strong ? KeyProperties.SECURITY_LEVEL_STRONGBOX
                                          : KeyProperties.SECURITY_LEVEL_TRUSTED_ENVIRONMENT;
                    if (info.getSecurityLevel() != expected)
                        throw new IllegalStateException("Unexpected security level");
                    Signature signer = Signature.getInstance("SHA256withECDSA");
                    signer.initSign(pair.getPrivate());
                    signer.update(challenge);
                    byte[] signature = signer.sign();
                    Signature verifier = Signature.getInstance("SHA256withECDSA");
                    verifier.initVerify(pair.getPublic());
                    verifier.update(challenge);
                    if (!verifier.verify(signature)) throw new IllegalStateException("EC verify failed");
                    System.out.println("StrongBox requested=" + strong + " EC signature verified, level=" +
                        info.getSecurityLevel());
                    continue;
                }
                var chain = store.getCertificateChain(alias);
                if (chain == null || chain.length < 2 ||
                        !java.util.Arrays.equals(chain[0].getPublicKey().getEncoded(), pair.getPublic().getEncoded()) ||
                        ((X509Certificate) chain[0]).getExtensionValue("1.3.6.1.4.1.11129.2.1.17") == null)
                    throw new IllegalStateException("Missing key attestation");
                for (int i = 0; i + 1 < chain.length; i++)
                    chain[i].verify(chain[i + 1].getPublicKey());
                System.out.println("StrongBox requested=" + strong + " certificates=" + chain.length);
            } catch (Exception e) {
                Throwable cause = e.getCause() != null ? e.getCause() : e;
                // Keystore messages can contain the challenge and application identity.
                String code = cause instanceof android.security.KeyStoreException
                    ? " code=" + ((android.security.KeyStoreException) cause).getNumericErrorCode() : "";
                System.out.println("StrongBox requested=" + strong + " error=" + cause.getClass().getName() + code);
            } finally {
                store.deleteEntry(alias);
                if (store.containsAlias(alias)) throw new IllegalStateException("Test key not removed");
            }
        }
    }

    public static void main(String[] args) throws Exception {
        android.os.Looper.prepareMainLooper();
        Class<?> activityThread = Class.forName("android.app.ActivityThread");
        Object thread = activityThread.getMethod("systemMain").invoke(null);
        if (args.length > 0 && (args[0].equals("local-attest") || args[0].equals("local-fields")
                || args[0].equals("local-boot"))) {
            localAttestation(args[0].equals("local-fields"), args[0].equals("local-boot"));
            return;
        }
        if (args.length > 0 && (args[0].equals("attest") || args[0].equals("ec"))) {
            checkEc(args[0].equals("attest"));
            return;
        }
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
        if (args.length == 0 || !args[0].equals("keystore")) {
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
