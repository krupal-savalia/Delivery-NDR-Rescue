import json, unittest
import tms


def client(*replies):
    queue, seen, slept = list(replies), [], []
    def send(method, url, headers, data):
        seen.append((url, headers))
        status, body, extra = (queue.pop(0) + ({},))[:3]
        return status, extra, json.dumps(body)
    tms._limiters.clear()
    return tms.TMS("k", send=send, sleep=slept.append), seen, slept


class ClientTest(unittest.TestCase):
    def test_lost_response_retries_with_same_key(self):
        c, seen, _ = client((None, None), (500, None), (200, {"ok": 1}))
        self.assertEqual(c.write("A", "rto", {}, "idem-1"), {"ok": 1})
        self.assertEqual([h["Idempotency-Key"] for _, h in seen], ["idem-1"] * 3)

    def test_429_honours_retry_after(self):
        c, _, slept = client((429, None, {"Retry-After": "7"}), (200, {}))
        c.shipment("A")
        self.assertEqual(slept, [7.0])

    def test_422_is_not_retried(self):
        c, seen, _ = client((422, {"error": {"code": "BAD_DATE", "message": "x"}}))
        with self.assertRaises(tms.TMSRejected) as ctx:
            c.write("A", "reattempt", {}, "i")
        self.assertEqual((ctx.exception.code, len(seen)), ("BAD_DATE", 1))

    def test_gives_up_as_unknown(self):
        c, seen, _ = client(*[(None, None)] * 5)
        with self.assertRaises(tms.TMSUnavailable):
            c.shipment("A")
        self.assertEqual(len(seen), 5)

    def test_pagination(self):
        c, _, _ = client((200, {"data": [1], "next_page": 2}), (200, {"data": [2], "next_page": None}))
        self.assertEqual(list(c.all_ndrs()), [1, 2])

    def test_rate_limit(self):
        now = [0.0]
        def sleep(s): now[0] += s
        limiter = tms.RateLimiter(clock=lambda: now[0], sleep=sleep)
        for _ in range(25):
            limiter.wait()
        self.assertEqual(now[0], 60.0)


if __name__ == "__main__":
    unittest.main()
