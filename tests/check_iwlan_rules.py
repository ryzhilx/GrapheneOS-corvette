"""Compile the patched netd methods with fake Binder identity and netlink transport."""
from pathlib import Path
import subprocess
import sys
import tempfile


def method(server, file, name, indent=""):
    source = (server / file).read_text()
    start = source.index(name)
    end = "\n" + indent + "}"
    return source[start:source.index(end, start) + len(end)]


def check(top):
    server = top / "system/netd/server"
    aidl = method(server, "NetdHwAidlService.cpp",
                  "ScopedAStatus NetdHwAidlService::setForwardingBetweenInterfaces")
    network = method(server, "NetworkController.cpp", "int NetworkController::setIwlanHostRules")
    route = method(server, "RouteController.cpp", "int RouteController::setIwlanHostRules")
    source = Path(__file__).with_name("iwlan_rules.cpp").read_text()
    source = source.replace("// NETD_OUTPUT", method(
        server, "RouteController.h", "static bool isIwlanOutput", "    "))
    source = source.replace("// NETD_METHODS", "\n".join([route, network, aidl]))
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "rules"
        subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-x", "c++",
                        "-", "-o", exe], input=source, text=True, check=True)
        subprocess.run([exe], check=True)
    print("IWLAN: caller, direction, ownership, host selectors, cleanup and rollback passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
