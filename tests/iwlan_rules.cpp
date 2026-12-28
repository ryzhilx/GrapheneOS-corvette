// Host-only harness. The actual three methods are inserted by check_iwlan_rules.py.
#include <arpa/inet.h>
#include <linux/fib_rules.h>
#include <linux/rtnetlink.h>
#include <sys/uio.h>
#include <cassert>
#include <cstring>
#include <deque>
#include <mutex>
#include <string>
#include <string_view>
#include <vector>

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define ALOGW(...) ((void)0)
#define ALOGE(...) ((void)0)
constexpr int RULE_PRIORITY_TETHERING = 21000;
constexpr int NETLINK_REQUEST_FLAGS = NLM_F_REQUEST | NLM_F_ACK;
constexpr int NETLINK_RULE_CREATE_FLAGS = NETLINK_REQUEST_FLAGS | NLM_F_CREATE;
constexpr uint16_t U16_RTA_LENGTH(uint16_t n) { return RTA_LENGTH(n); }
rtattr FRATTR_TABLE{RTA_LENGTH(4), FRA_TABLE}, FRATTR_PRIORITY{RTA_LENGTH(4), FRA_PRIORITY};
std::vector<int> operations;
std::deque<int> results;
unsigned table = 1011, wifi = 100, reverseId = 1;
std::string expectedOutput = "r_rmnet_data0";
constexpr unsigned AID_RADIO = 1001, MIN_NET_ID = 100, MAX_NET_ID = 65535;
unsigned caller = AID_RADIO;
const char* sid = "u:r:vendor_nicmd:s0";
const char* AIBinder_getCallingSid() { return sid; }
unsigned AIBinder_getCallingUid() { return caller; }

int sendNetlinkRequest(int op, int flags, iovec* iov, int count, void*) {
    assert(count == 10 && (op == RTM_NEWRULE || op == RTM_DELRULE));
    const bool add = op == RTM_NEWRULE;
    assert(flags == (add ? NETLINK_RULE_CREATE_FLAGS | NLM_F_EXCL : NETLINK_REQUEST_FLAGS));
    const auto& rule = *static_cast<fib_rule_hdr*>(iov[1].iov_base);
    const bool v4 = rule.family == AF_INET;
    assert(v4 || rule.family == AF_INET6);
    assert(rule.action == FR_ACT_TO_TBL && rule.dst_len == (v4 ? 32 : 128));
    auto attr = [&](int i, int type, unsigned size) {
        const auto& header = *static_cast<rtattr*>(iov[i].iov_base);
        assert(iov[i].iov_len == sizeof(header) && header.rta_type == type);
        assert(header.rta_len == RTA_LENGTH(size) && iov[i+1].iov_len == RTA_ALIGN(size));
        return iov[i+1].iov_base;
    };
    assert(*static_cast<unsigned*>(attr(2, FRA_PRIORITY, 4)) == 21000);
    assert(*static_cast<unsigned*>(attr(4, FRA_TABLE, 4)) == table);
    assert(!memcmp(attr(6, FRA_IIFNAME, 6), "wlan0\0\0", 8));
    unsigned char expected[16]{};
    assert(inet_pton(rule.family, v4 ? "255.0.1.0" : "fd95:d1e:12::", expected) == 1);
    assert(!memcmp(attr(8, FRA_DST, v4 ? 4 : 16), expected, v4 ? 4 : 16));
    operations.push_back((add ? 1 : -1) * (v4 ? 4 : 6));
    if (results.empty()) return 0;
    int ret = results.front();
    results.pop_front();
    return ret;
}

struct RouteController {
    // NETD_OUTPUT
    static int setIwlanHostRules(const char*, bool);
    static unsigned getRouteTableForInterface(const char* iface, bool local) {
        assert(expectedOutput == iface && !local);
        return table;
    }
    static int enableTethering(const char*, const char*) { std::abort(); }
    static int disableTethering(const char*, const char*) { std::abort(); }
};
using ScopedRLock = std::lock_guard<std::mutex>;
struct NetworkController {
    mutable std::mutex mRWLock;
    int setIwlanHostRules(const char*, bool) const;
    bool isOemNetId(unsigned n) const { return n >= 1 && n <= 50; }
    unsigned getNetworkForInterfaceLocked(std::string name) const {
        assert(name == "wlan0" || name == expectedOutput);
        return name == "wlan0" ? wifi : reverseId;
    }
};
struct Controllers {
    NetworkController netCtrl;
    struct { std::mutex lock; } tetherCtrl;
} controllers;
auto* gCtls = &controllers;
struct ScopedAStatus {
    int value;
    static ScopedAStatus ok() { return {0}; }
    static ScopedAStatus fromServiceSpecificError(int e) { return {e}; }
};
constexpr int STATUS_PERMISSION_DENIED = 4, STATUS_INVALID_ARGUMENTS = 1;
int toHalStatus(int err) { return err; }
// Generic forwarding has its own test. It must not be used by the special case.
bool isValidForwardingPair(std::string, std::string) { return false; }
struct NetdHwAidlService {
    ScopedAStatus setForwardingBetweenInterfaces(const std::string&, const std::string&, bool);
};
// NETD_METHODS

int main() {
    NetdHwAidlService service;
    std::string in = "wlan0", out = "r_rmnet_data0";
    auto call = [&](bool enable = true) {
        operations.clear();
        return service.setForwardingBetweenInterfaces(in, out, enable).value;
    };
    auto denied = [&] { assert(call() != 0 && operations.empty()); };
    caller = 0; denied();
    caller = AID_RADIO; sid = nullptr; denied();
    sid = "u:r:radio:s0"; denied();
    sid = "u:r:vendor_nicmd:s0";
    std::swap(in, out); denied(); std::swap(in, out);
    in = "wlan1"; denied(); in = "wlan0";
    out = "r_rmnet_data"; denied();
    out = "r_rmnet_data4"; denied();
    out = "r_rmnet_data00"; denied();
    out = "rmnet_data2"; denied();
    out = "r_rmnet_data10"; denied();
    out = std::string("r_rmnet_data0\0x", 15); denied();
    out = "r_rmnet_data0";
    reverseId = 0; denied(); reverseId = 51; denied(); reverseId = 50;
    wifi = 1; denied(); wifi = 0; denied(); wifi = 100;
    table = 0; denied(); table = 1011;
    assert(call() == 0 && operations == std::vector<int>({4,6}));
    results = {-EEXIST, -EEXIST};
    assert(call() == 0 && operations == std::vector<int>({4,6}));
    results = {-EPERM};
    assert(call() == -EPERM && operations == std::vector<int>({4}));
    results = {0, -EINVAL};
    assert(call() == -EINVAL && operations == std::vector<int>({4,6,-4}));
    results = {-EEXIST, -EINVAL};
    assert(call() == -EINVAL && operations == std::vector<int>({4,6}));
    wifi = 0;
    results = {-ENOENT, -ENOENT};
    assert(call(false) == 0 && operations == std::vector<int>({-4,-6}));
    results = {-EPERM, 0};
    assert(call(false) == -EPERM && operations == std::vector<int>({-4,-6}));
    for (unsigned i = 0; i < 4; ++i) {
        expectedOutput = out = "r_rmnet_data" + std::to_string(i);
        table = 1011 + i; wifi = 100;
        caller = 0; denied(); caller = AID_RADIO;
        sid = "u:r:radio:s0"; denied();
        sid = "u:r:vendor_nicmd:s0";
        reverseId = 100; denied(); reverseId = 1;
        assert(call() == 0 && operations == std::vector<int>({4,6}));
        wifi = 0;
        assert(call(false) == 0 && operations == std::vector<int>({-4,-6}));
        denied(); wifi = 100;
        results = {0, -EINVAL};
        assert(call() == -EINVAL && operations == std::vector<int>({4,6,-4}));
    }
}
