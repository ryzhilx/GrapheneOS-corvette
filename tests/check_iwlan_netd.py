"""Exercise the checkout's netd forwarding predicate with synthetic network IDs."""
from pathlib import Path
import subprocess
import sys
import tempfile


def check(root):
    server = root / "system/netd/server"
    network = (server / "NetworkController.h").read_text()
    constants = (server / "NetdConstants.h").read_text()
    utils = (server / "NetdHwUtils.h").read_text()
    # Compile the overloads with an injected lookup, without Android services.
    prefix = next(s for s in constants.splitlines() if s.startswith("#define IPSEC_IFACE_PREFIX "))
    limits = network[network.index("static constexpr int MIN_OEM_ID"):
                     network.index("}", network.index("static constexpr bool isOemNetId")) + 1]
    oem = utils[utils.index("inline bool isOemIface"):
                utils.index("inline bool isOemIface(const std::string& iface)")]
    pair = utils[utils.index("inline bool isValidOtherIface"):
                 utils.index("inline bool isValidForwardingPair(const std::string& inputIfName, "
                             "const std::string& outputIfName)")]
    code = f"""#include <functional>
#include <string>
#include <cassert>
{prefix}
struct NetworkController {{ {limits} }};
{oem}
{pair}
""" + r"""
int main() {
    for (unsigned id = NetworkController::MIN_OEM_ID; id <= NetworkController::MAX_OEM_ID; ++id) {
        const std::string reverse = "r_rmnet_data0";
        auto lookup = [&](const char* name) -> unsigned {
            if (reverse == name) return id;
            if (std::string(name) == "wlan0") return 100;
            return 0;
        };
        assert(!isValidForwardingPair("wlan0", reverse, lookup));
        assert(!isValidForwardingPair(reverse, "wlan0", lookup));
        assert(isValidForwardingPair("dummy0", reverse, lookup));
        assert(isValidForwardingPair("ipsec0", reverse, lookup));
        assert(!isValidForwardingPair("dummy0", "wlan0", lookup));
    }
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "check"
        subprocess.run(["c++", "-std=c++20", "-x", "c++", "-", "-o", exe],
                       text=True, input=code, check=True)
        subprocess.run([exe], check=True)
    print("netd predicate: non-OEM wlan0 rejected with OEM reverse RMNET; dummy/ipsec controls passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
