import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

APK_KEYS = {
    "platform": "Platform",
    "shared": "Shared",
    "media": "Media",
    "networkstack": "NetworkStack",
    "nfc": "NFC",
    "bluetooth": "Bluetooth",
    "sdk_sandbox": "SDK Sandbox",
    "gmscompat_lib": "GMS Compat",
    "cts_uicc_2021": "CTS UICC 2021",
    "releasekey": "OTA Release",
}
AVB_KEYS = ["avb_boot", "avb_dtbo", "avb_recovery",
            "avb_vbmeta", "avb_vbmeta_system", "avb_vbmeta_vendor"]


def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def sha256(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def make_pair(out, name, subject, openssl, need_cert=True):
    pem = out / (name + ".pem")
    run([openssl, "genrsa", "-out", str(pem), "4096"])
    pem.chmod(0o600)
    if need_cert:
        cert = out / (name + ".x509.pem")
        run([openssl, "req", "-new", "-x509", "-key", str(pem), "-out", str(cert),
             "-days", "10000", "-sha256", "-subj", subject])
        cert.chmod(0o644)
        pk8 = out / (name + ".pk8")
        run([openssl, "pkcs8", "-topk8", "-inform", "PEM", "-outform", "DER",
             "-in", str(pem), "-out", str(pk8), "-nocrypt"])
        pk8.chmod(0o600)
    return pem


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--apex-list", required=True)
    ap.add_argument("--avbtool", required=True)
    ap.add_argument("--openssl", default="openssl")
    ap.add_argument("--keytool", default="/usr/lib/jvm/java-17-openjdk-amd64/bin/keytool")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"Refusing to overwrite non-empty {out}")
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)
    manifest = {"apk": {}, "avb": {}, "apex": {}, "camera": {}}

    for name, display in APK_KEYS.items():
        subject = f"/C=RU/O=PJX110/OU=Android/CN=PJX110 {display}"
        make_pair(out, name, subject, args.openssl)
        manifest["apk"][name] = {
            "x509_sha256": sha256(out / (name + ".x509.pem")),
            "subject": subject,
        }
        print("APK key:", name, flush=True)

    for name in AVB_KEYS:
        pem = make_pair(out, name, "", args.openssl, need_cert=False)
        pub = out / (name + ".avbpubkey")
        run(["python3", args.avbtool, "extract_public_key", "--key", str(pem), "--output", str(pub)])
        pub.chmod(0o644)
        manifest["avb"][name] = {"avbpubkey_sha256": sha256(pub)}

    apex_names = []
    for line in Path(args.apex_list).read_text().splitlines():
        m = re.search(r'name="([^"]+\.apex)"', line)
        if m:
            apex_names.append(m.group(1))
    if not apex_names:
        raise SystemExit("No APEX names found")
    apex_dir = out / "apex"
    apex_dir.mkdir(mode=0o700)
    for i, apex in enumerate(apex_names, 1):
        safe = apex.removesuffix(".apex").replace(".", "_")
        payload = make_pair(apex_dir, safe + "_payload", "", args.openssl, need_cert=False)
        pub = apex_dir / (safe + "_payload.avbpubkey")
        run(["python3", args.avbtool, "extract_public_key", "--key", str(payload), "--output", str(pub)])
        pub.chmod(0o644)
        container = safe + "_container"
        make_pair(apex_dir, container,
                  f"/C=RU/O=PJX110/OU=APEX/CN=PJX110 APEX {i:02d}", args.openssl)
        manifest["apex"][apex] = {
            "payload_key": f"apex/{safe}_payload.pem",
            "payload_pubkey": f"apex/{safe}_payload.avbpubkey",
            "container_key_prefix": f"apex/{container}",
            "container_x509_sha256": sha256(apex_dir / (container + ".x509.pem")),
        }
        print("APEX key:", apex, flush=True)

    kernel_pem = out / "kernel_modules.pem"
    kernel_cert = out / "kernel_modules.crt"
    run([args.openssl, "req", "-new", "-x509", "-newkey", "rsa:4096", "-nodes",
         "-keyout", str(kernel_pem), "-out", str(kernel_cert),
         "-days", "10000", "-sha256", "-subj", "/CN=PJX110-Kernel-Modules"])
    kernel_pem.chmod(0o600)
    kernel_pem.write_bytes(kernel_pem.read_bytes() + kernel_cert.read_bytes())
    manifest["kernel_modules"] = {
        "pem_sha256": sha256(kernel_pem),
        "x509_sha256": sha256(kernel_cert),
    }
    kernel_cert.unlink()
    print("Kernel module key: kernel_modules.pem", flush=True)

    password = secrets.token_urlsafe(24)
    camera_ks = out / "camera-release.p12"
    run([args.keytool, "-genkeypair", "-keystore", str(camera_ks), "-storetype", "PKCS12",
         "-alias", "corvette-camera", "-storepass", password, "-keypass", password,
         "-keyalg", "RSA", "-keysize", "4096", "-sigalg", "SHA256withRSA",
         "-validity", "10000", "-dname", "CN=PJX110 Camera, O=PJX110"])
    camera_ks.chmod(0o600)
    (out / "camera-release.pass").write_text(password + "\n")
    (out / "camera-release.pass").chmod(0o600)
    manifest["camera"] = {
        "keystore": "camera-release.p12",
        "password_file": "camera-release.pass",
        "alias": "corvette-camera",
        "keystore_sha256": sha256(camera_ks),
    }

    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (out / "manifest.json").chmod(0o600)
    print("Keys written to", out, "APEX:", len(apex_names), flush=True)


if __name__ == "__main__":
    main()
