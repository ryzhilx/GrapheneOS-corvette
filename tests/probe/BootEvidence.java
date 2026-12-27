import com.android.org.bouncycastle.asn1.ASN1Boolean;
import com.android.org.bouncycastle.asn1.ASN1Enumerated;
import com.android.org.bouncycastle.asn1.ASN1Integer;
import com.android.org.bouncycastle.asn1.ASN1OctetString;
import com.android.org.bouncycastle.asn1.ASN1Sequence;
import com.android.org.bouncycastle.asn1.ASN1TaggedObject;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.HashSet;

// Local consistency check, not an independent assertion of OEM trust.
final class BootEvidence {
    private static int enumeration(ASN1Sequence seq, int index) {
        return ASN1Enumerated.getInstance(seq.getObjectAt(index)).getValue().intValueExact();
    }

    static void inspect(X509Certificate certificate, byte[] challenge, int level) throws Exception {
        byte[] extension = certificate.getExtensionValue("1.3.6.1.4.1.11129.2.1.17");
        var desc = ASN1Sequence.getInstance(ASN1OctetString.getInstance(extension).getOctets());
        if (desc.size() != 8 || enumeration(desc, 1) != level || enumeration(desc, 3) != level
                || !Arrays.equals(challenge, ASN1OctetString.getInstance(desc.getObjectAt(4)).getOctets()))
            throw new IllegalStateException("Attestation challenge or security level mismatch");
        var hardware = ASN1Sequence.getInstance(desc.getObjectAt(7));
        var seen = new HashSet<Integer>();
        boolean matchingHash = false;
        StringBuilder report = new StringBuilder("Local boot level=").append(level);
        for (int i = 0; i < hardware.size(); i++) {
            var tag = ASN1TaggedObject.getInstance(hardware.getObjectAt(i));
            int id = tag.getTagNo();
            if (!seen.add(id)) throw new IllegalStateException("Repeated hardware tag");
            if (id == 704) {
                var root = ASN1Sequence.getInstance(tag, true);
                boolean locked = ASN1Boolean.getInstance(root.getObjectAt(1)).isTrue();
                int state = enumeration(root, 2);
                String[] states = {"verified", "selfSigned", "unverified", "failed"};
                report.append(" locked=").append(locked).append(" bootState=")
                        .append(states[state]);
                byte[] hash = ASN1OctetString.getInstance(root.getObjectAt(3)).getOctets();
                String expected = (String) Class.forName("android.os.SystemProperties")
                        .getMethod("get", String.class).invoke(null, "ro.boot.vbmeta.digest");
                StringBuilder hex = new StringBuilder();
                for (byte b : hash) hex.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
                matchingHash = hash.length == 32 && expected.equalsIgnoreCase(hex.toString());
                report.append(" bootHashBytes=").append(hash.length).append(" matchesVbmeta=")
                        .append(matchingHash);
            } else if (id == 705 || id == 706 || id == 718 || id == 719) {
                String name = id == 705 ? "osVersion" : id == 706 ? "osPatch"
                        : id == 718 ? "vendorPatch" : "bootPatch";
                report.append(' ').append(name).append('=')
                        .append(ASN1Integer.getInstance(tag, true).getValue().intValueExact());
            }
        }
        System.out.println(report);
        if (!matchingHash || !seen.containsAll(java.util.Set.of(704, 705, 706, 718, 719)))
            throw new IllegalStateException("Incomplete or inconsistent boot evidence");
    }
}
