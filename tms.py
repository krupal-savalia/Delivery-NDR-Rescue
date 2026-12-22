"""Dellivery TMS client: per-key rate limit, retries, pagination, idempotent writes."""
import json, random, threading, time, urllib.error, urllib.request
from collections import deque

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"


class TMSRejected(Exception):
    """The TMS said no (4xx). Retrying will not help."""
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


class TMSUnavailable(Exception):
    """Gave up. For a write, the outcome is UNKNOWN: retry later with the same key."""


class RateLimiter:
    def __init__(self, limit=24, window=60.0, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.window, self.clock, self.sleep = limit, window, clock, sleep
        self.calls, self.lock = deque(), threading.Lock()

    def wait(self):
        while True:
            with self.lock:
                now = self.clock()
                while self.calls and now - self.calls[0] >= self.window:
                    self.calls.popleft()
                if len(self.calls) < self.limit:
                    self.calls.append(now)
                    return
                delay = self.window - (now - self.calls[0])
            self.sleep(delay)


def http_send(method, url, headers, data):
    """Return (status, headers, body). status is None on timeout or dropped connection."""
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, res.headers, res.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read().decode(errors="replace")
    except Exception:
        return None, {}, ""


_limiters, _limiters_lock = {}, threading.Lock()


class TMS:
    def __init__(self, key, send=http_send, sleep=time.sleep, attempts=5):
        self.key, self.send, self.sleep, self.attempts = key, send, sleep, attempts
        with _limiters_lock:  # one limiter per key, shared by all requests
            self.limiter = _limiters.setdefault(key, RateLimiter())

    def request(self, method, path, body=None, idem=None):
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                   "User-Agent": "ndr-rescue"}
        if idem:
            headers["Idempotency-Key"] = idem
        data = None if body is None else json.dumps(body).encode()
        for attempt in range(self.attempts):
            self.limiter.wait()
            status, res_headers, raw = self.send(method, BASE + path, headers, data)
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = None
            if status and 200 <= status < 300 and payload is not None:
                return payload
            if status and 400 <= status < 500 and status != 429:
                error = (payload or {}).get("error", {})
                raise TMSRejected(status, error.get("code"), error.get("message"))
            if attempt + 1 < self.attempts:
                retry_after = res_headers.get("Retry-After") if status == 429 else None
                self.sleep(float(retry_after) if retry_after
                           else min(2 ** attempt, 8) * random.uniform(0.5, 1))
        raise TMSUnavailable(f"{method} {path.split('?')[0]}")

    def all_ndrs(self, status="open"):
        page = 1
        while page:
            res = self.request("GET", f"/v1/ndr?status={status}&page={page}&per_page=50")
            yield from res["data"]
            page = res["next_page"]

    def ndr(self, awb):
        data = self.request("GET", f"/v1/ndr?awb={awb}")["data"]
        return data[0] if data else None

    def shipment(self, awb):
        return self.request("GET", f"/v1/shipments/{awb}")

    def serviceable(self, pincode):
        res = self.request("GET", f"/v1/pincodes/{pincode}")
        return res["valid"] and res["serviceable"]

    def write(self, awb, action, payload, idem):
        """action: reattempt | address | payment-mode | rto | opt-out. idem comes from tms_writes."""
        return self.request("POST", f"/v1/shipments/{awb}/{action}", payload, idem)
