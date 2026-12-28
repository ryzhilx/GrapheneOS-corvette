"""Summarize NICM -> netd Binder method numbers, without arguments or trace files."""
import base64
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from donor import fields


METHODS = {
    1: "addInterface", 2: "addRoute", 3: "createNetwork", 4: "destroyNetwork",
    5: "removeInterface", 6: "removeRoute", 7: "setForwardingBetweenInterfaces",
    8: "setIpForwardEnable",
}


def summarize(data, tids, netd, nicm=None, netd_tids=()):
    seen = calls = lost = packets = 0
    errors = set()
    complete = False
    matches = []
    requests = []
    replies = {}
    window = []
    for packet in fields(data, 1):
        packets += 1
        for stats in fields(packet, 34):
            complete |= next(fields(stats, 1), 0) == 2
            for number, name in ((6, "unknown event"), (7, "failed event"),
                                 (9, "parse error"), (13, "exclusive feature error")):
                if any(fields(stats, number)):
                    errors.add(name)
        for bundle in fields(packet, 1):
            lost += next(fields(bundle, 3), 0)
            for event in fields(bundle, 2):
                sender = next(fields(event, 2), 0)
                for tx in fields(event, 50):
                    ts = next(fields(event, 1))
                    window.append(ts)
                    target = next(fields(tx, 3), 0)
                    reply = next(fields(tx, 5), 0)
                    seen += sender in tids
                    if reply and sender in netd_tids and target == nicm:
                        tid = next(fields(tx, 4), 0)
                        if tid:
                            replies.setdefault(tid, []).append(ts)
                    if target == netd and not reply:
                        requests.append((ts, sender, next(fields(tx, 6), 0)))
    # A worker created after ps may disappear before the trace ends. Binder
    # replies name both the destination process and its waiting caller thread.
    inferred = 0
    for ts, sender, code in requests:
        if sender not in tids:
            if not any(ts < end <= ts + 100_000_000 for end in replies.get(sender, ())):
                continue
            inferred += 1
        if code in METHODS:
            calls += 1
            matches.append((ts, code))
    # Perfetto writes per-CPU bundles; packet order is not chronological.
    for ts, code in sorted(matches):
        print(f"{ts/1e9:.6f}", code, METHODS[code])
    if window:
        print(f"Binder window: {min(window)/1e9:.6f}..{max(window)/1e9:.6f}",
              "netd replies to NICM:", sum(map(len, replies.values())), "inferred requests:", inferred)
    print("Trace packets:", packets, "NICM initial thread transactions:", seen,
          "netd candidates:", calls, "bundles with loss:", lost)
    if not complete or errors or lost:
        print("Incomplete or unreliable trace; end stats:", complete, "errors:", sorted(errors))
    if not calls:
        print("No matching events; cannot establish whether forwarding was requested.")


def main(adb, serial, seconds, *, iwlan=False):
    if not 1 <= seconds <= 960:
        raise ValueError("Duration must be 1..960 seconds")

    def shell(cmd, data=None, timeout=10):
        return subprocess.run([adb, "-s", serial, "shell", "-T", cmd], input=data,
                              capture_output=True, timeout=timeout, check=True).stdout

    if shell("getprop ro.product.device").strip() != b"corvette":
        raise ValueError("Expected corvette")
    if iwlan:
        # Production builds may reject the tracefs TID filter. Limit the
        # system-wide Binder metadata window to three seconds after ANM.
        print("Waiting for IMS IWLAN; 3s of Binder metadata, filtered in memory", flush=True)
        trigger = shell(
            r"timeout 960 logcat -b radio -T 1 -m 1 -e 'apnTypes = \[ims\], networks = \[IWLAN\]' "
            r"-v epoch -s 'ANM-0:D' | awk '/apnTypes/ {print $1}'", timeout=970)
        if not trigger.strip().replace(b".", b"", 1).isdigit():
            raise RuntimeError("No IWLAN trigger")
        print("IWLAN epoch:", float(trigger))
    if b"Tracing sessions: 0 " not in shell("perfetto --query"):
        raise RuntimeError("Tracing is active or unavailable")
    nicm = int(shell("pidof nicmd"))
    netd = int(shell("pidof netd"))
    threads = [(int(p), int(t)) for p, t in
               (l.split() for l in shell("ps -AT -o PID,TID").splitlines()[1:])]
    tids = {t for p, t in threads if p == nicm}
    netd_tids = {t for p, t in threads if p == netd}
    if nicm not in tids:
        raise RuntimeError("No NICM threads")
    config = ('buffers { size_kb: 1024 } duration_ms: ' + str(seconds * 1000)
              + ' data_sources { config {name: "linux.ftrace" ftrace_config {'
              + ' ftrace_events: "binder/binder_transaction" '
              + ('' if iwlan else ' '.join(f'tids_to_trace: {t}' for t in sorted(tids))) + ' }}}')
    epoch, uptime, _ = shell("echo $EPOCHREALTIME; cat /proc/uptime").split()
    print("NICM threads:", len(tids), "epoch:", float(epoch), "uptime:", float(uptime), flush=True)
    raw = shell("perfetto --txt -c - -o - | base64", config.encode(), seconds + 25)
    if not raw or int(shell("pidof nicmd")) != nicm or int(shell("pidof netd")) != netd:
        raise RuntimeError("Missing trace or service restart")
    summarize(base64.b64decode(b"".join(raw.split()), validate=True), tids, netd, nicm, netd_tids)


if __name__ == "__main__":
    mode = sys.argv[3]
    main(sys.argv[1], sys.argv[2], 3 if mode == "--iwlan" else int(mode), iwlan=mode == "--iwlan")
