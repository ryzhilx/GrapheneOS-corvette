import contextlib
import io
import unittest

from trace_nicm import summarize


def varint(n):
    return bytes([n]) if n < 128 else bytes([128 | (n & 127)]) + varint(n >> 7)


def field(key, value):
    if isinstance(value, int):
        return varint(8 * key) + varint(value)
    return varint(8 * key + 2) + varint(len(value)) + value


def transaction(ts, code, sender=4, target=9, reply=0, thread=0):
    tx = field(3, target) + field(4, thread) + field(5, reply) + field(6, code)
    event = field(1, ts) + field(2, sender) + field(50, tx)
    return field(1, field(1, field(2, event)))


class TraceTest(unittest.TestCase):
    def report(self, trace):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            summarize(trace, {4}, 9, 3, {10})
        return output.getvalue()

    def test_order_and_filters(self):
        trace = (transaction(3000, 6) + transaction(1000, 7) + transaction(2000, 5, sender=5)
                 + transaction(4000, 5, target=8) + transaction(5000, 5, reply=1)
                 + field(1, field(34, field(1, 2))))
        report = self.report(trace)
        self.assertEqual(report.splitlines()[:2],
                         ["0.000001 7 setForwardingBetweenInterfaces", "0.000003 6 removeRoute"])
        self.assertIn("netd candidates: 2", report)
        self.assertNotIn("Incomplete", report)

    def test_missing_and_failed_trace(self):
        self.assertIn("Incomplete", self.report(b""))
        report = self.report(field(1, field(34, field(1, 2) + field(7, b"event"))))
        self.assertIn("failed event", report)
        self.assertIn("No matching events", report)

    def test_short_lived_caller(self):
        trace = (transaction(2000, 0, sender=10, target=3, reply=1, thread=5)
                 + transaction(1000, 7, sender=5) + transaction(3000, 6, sender=5)
                 + transaction(1000, 8, sender=6))
        report = self.report(trace)
        self.assertIn("inferred requests: 1", report)
        self.assertIn("netd candidates: 1", report)
        self.assertIn("7 setForwardingBetweenInterfaces", report)


if __name__ == "__main__":
    unittest.main()
