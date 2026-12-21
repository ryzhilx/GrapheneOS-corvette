import base64
import ctypes as c
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shlex
import struct
import subprocess
import sys

ADB = shlex.split(os.environ.get("ADB", "adb"))
if os.environ.get("ANDROID_SERIAL"):
    ADB += ["-s", os.environ["ANDROID_SERIAL"]]
ADB += ["shell", "-T"]
SIZES = {"modemst1": 4194304, "modemst2": 4194304, "fsg": 4194304, "fsc": 131072,
         "persist": 33554432, "mdm1oemnvbktmp": 2097152, "oplusdycnvbk": 20971520,
         "oplusstanvbk_a": 20971520, "oplusstanvbk_b": 20971520}
CHUNK = 4 << 20


class Blob(c.Structure):
    _fields_ = [("length", c.c_uint32), ("data", c.c_void_p)]


def dpapi(data, decrypt=False):
    buf = c.create_string_buffer(data)
    src, dst = Blob(len(data), c.addressof(buf)), Blob()
    crypt = c.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(c.byref(src), None, None, None, None, 1, c.byref(dst)):
        raise c.WinError()
    try:
        return c.string_at(dst.data, dst.length)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(dst.data))


def shell(*args):
    return subprocess.run(ADB + list(args), capture_output=True, check=True, timeout=90).stdout


def check_file(folder, name, expected):
    digest = hashlib.sha256()
    with (folder / (name + ".dpapi")).open("rb") as f:
        for offset in range(0, SIZES[name], CHUNK):
            length, = struct.unpack("<I", f.read(4))
            if not 0 < length < CHUNK + 65536:
                raise ValueError(name)
            raw = dpapi(f.read(length), True)
            if len(raw) != min(CHUNK, SIZES[name] - offset):
                raise ValueError(name)
            digest.update(raw)
        if f.read(1) or digest.hexdigest() != expected:
            raise ValueError(name)


def verify(folder):
    hashes = json.loads(dpapi((folder / "manifest.dpapi").read_bytes(), True))
    if set(hashes) != set(SIZES):
        raise ValueError("Incomplete partition set")
    for name in SIZES:
        check_file(folder, name, hashes[name])
    print("Offline decryption and SHA-256 verified:", len(hashes), "partitions,", sum(SIZES.values()), "bytes")


def backup(base):
    for prop, value in [("ro.bootmode", "recovery"), ("ro.boot.slot_suffix", "_b"),
                        ("ro.product.model", "PJX110"), ("ro.product.device", "corvette")]:
        if shell("getprop", prop).strip().decode() != value:
            raise ValueError(prop)
    if shell("id", "-u").strip() != b"0":
        raise PermissionError("Requires authorized recovery root")
    folder = base / datetime.now().strftime("PJX110-NV-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=False)
    print(folder, flush=True)
    hashes = {}
    for name, size in SIZES.items():
        path = "/dev/block/by-name/" + name
        if int(shell("blockdev", "--getsize64", path)) != size:
            raise ValueError(name)
        data = base64.b64decode(b"".join(shell("base64", path).split()), validate=True)
        if len(data) != size:
            raise ValueError("Read length: " + name)
        expected = shell("sha256sum", path).split()[0].decode()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Source changed: " + name)
        with (folder / (name + ".dpapi")).open("xb") as f:
            for offset in range(0, size, CHUNK):
                blob = dpapi(data[offset:offset + CHUNK])
                f.write(struct.pack("<I", len(blob)))
                f.write(blob)
        del data
        check_file(folder, name, expected)
        hashes[name] = expected
        print(name, "verified", flush=True)
    (folder / "manifest.dpapi").write_bytes(dpapi(json.dumps(hashes).encode()))
    verify(folder)


if __name__ == "__main__":
    {"backup": backup, "verify": verify}[sys.argv[1]](Path(sys.argv[2]))
