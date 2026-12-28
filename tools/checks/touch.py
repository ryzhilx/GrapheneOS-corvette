"""PJX110 ODM touch init scripts: pinned donor and release SHA-256 pairs."""
import hashlib


TOUCH_RC = {
    "init.touchDaemon.rc": (
        "3310de4e656d9b2fc1b5bae2d2abd5bc4afea55665bfda4a39d2fa546c52c160",
        "d75072a249abef8a601f12cbc8c0edd8e123f6cfae50b8b40a0831de800e960d",
    ),
    "vendor-oplus-hardware-touch-V2-service.rc": (
        "963d6ca3b07b37e1b09944db15b9be643ca6e3cacf92f35f6f6c24d49c981841",
        "929f05e4a9cd4f733d2a590bd17e8a3f272fa3dd3e76694c5f1f086feaae457b",
    ),
}


def harden_touch(name, data):
    original, expected = TOUCH_RC[name]
    current = hashlib.sha256(data).hexdigest()
    if current == expected:
        return data
    if current != original:
        raise ValueError(f"Unexpected touch init script: {name}")
    if name == "init.touchDaemon.rc":
        # Down/Up events are logged at ERROR. Keep fatal diagnostics.
        data = b"on early-init\n    setprop log.tag.OplusTouchDaemon F\n\n" + data
        # The executable already has mode 0755 in the read-only ODM image.
        data = data.replace(b"    chmod 0777 odm/bin/touchDaemon\n", b"")
        data = data.replace(b"chmod 0777 dev/", b"chmod 0660 /dev/")
    data = data.replace(b"chmod 0777 /data/vendor/", b"chmod 0660 /data/vendor/")
    for mode in (b"0777", b"0771"):
        data = data.replace(mode + b" system system", b"0770 system system")
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected touch hardening result: {name}")
    return data


def verify_touch(init_dir):
    for name, (_, expected) in TOUCH_RC.items():
        if hashlib.sha256((init_dir / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Missing PJX110 touch protections: {name}")
