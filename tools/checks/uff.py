"""PJX110 ColorOS 16 UFF HAL after the v3 sensor properties shim is added."""
import hashlib


UFF = "bin/hw/vendor.oplus.hardware.biometrics.fingerprint@2.1-service_uff"
ORIGINAL_SHA256 = "267a9440a67fab797839552add1acf17e29df8cf55b521b06fe04ce9e8ca5e87"
FIXED_SHA256 = "f151f0ebd807a9c013f839e95e307b01647dc4495e7e4a90bb49ab9ce3668278"


def fix_uff_iov(data):
    digest = hashlib.sha256(data).hexdigest()
    if digest == FIXED_SHA256:
        return data
    if digest != ORIGINAL_SHA256:
        raise ValueError("Unexpected UFF HAL: review the Netlink buffer length")

    # w9 already holds nlmsg_len = NLMSG_SPACE(272) = 288, the allocation
    # shared by sendmsg and recvmsg. Drop the two instructions multiplying
    # it by 14 before the iovec store. Preserve the rest of the signed input.
    offset = 0x852bc
    if data[offset:offset + 8] != bytes.fromhex("2a6d1c53 4905094b"):
        raise ValueError("Unexpected UFF iov_len instructions")
    fixed = data[:offset] + bytes.fromhex("1f2003d5") * 2 + data[offset + 8:]
    if hashlib.sha256(fixed).hexdigest() != FIXED_SHA256:
        raise ValueError("Incorrect UFF HAL output")
    return fixed
