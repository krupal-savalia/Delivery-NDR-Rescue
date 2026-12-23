"""TMS client: per-key rate limit, retries, idempotent writes, safety checks."""
import asyncio
import random
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone

import httpx

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
IST = timezone(timedelta(hours=5, minutes=30))
WRITES = {"reattempt", "address", "payment-mode", "rto", "opt-out"}


class TmsError(Exception):
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


class RateLimiter:
    """At most `limit` calls in any `window` seconds. Short bursts are allowed."""

    def __init__(self, limit=28, window=60):
        self.limit, self.window = limit, window
        self.calls = deque()

    async def wait(self, sleep):
        while True:
            now = time.monotonic()
            while self.calls and now - self.calls[0] >= self.window:
                self.calls.popleft()
            if len(self.calls) < self.limit:
                self.calls.append(now)
                return
            await sleep(self.window - (now - self.calls[0]))


LIMITERS = defaultdict(RateLimiter)  # one per API key; needs a single server process


def already_applied(shipment, action, body):
    """True if the TMS already shows exactly this change, so writing again would duplicate it."""
    if action == "reattempt":
        booked = shipment.get("next_attempt") or {}
        return (shipment.get("status") == "REATTEMPT_SCHEDULED"
                and (booked.get("date"), booked.get("slot")) == (body.get("date"), body.get("slot")))
    if action == "address":
        current = shipment.get("address") or {}
        return bool(body) and all(current.get(k) == v for k, v in body.items())
    return action == "payment-mode" and shipment.get("payment_mode") == "PREPAID_PENDING"


class Tms:
    def __init__(self, api_key, transport=None, sleep=asyncio.sleep, attempts=6):
        self.http = httpx.AsyncClient(
            base_url=BASE, timeout=8, transport=transport,
            headers={"Authorization": f"Bearer {api_key}"})
        self.limiter = LIMITERS[api_key]
        self.sleep, self.attempts = sleep, attempts

    async def request(self, method, path, json=None, idem_key=None, params=None):
        headers = {"Idempotency-Key": idem_key} if idem_key else {}
        last = "no response"
        for attempt in range(self.attempts):
            await self.limiter.wait(self.sleep)
            delay = random.uniform(0, min(8, 0.5 * 2 ** attempt))
            try:
                res = await self.http.request(
                    method, path, json=json, params=params, headers=headers)
            except httpx.TransportError as err:  # timeout or lost response
                last = type(err).__name__
            else:
                if res.status_code < 400:
                    return res.json()
                if res.status_code != 429 and res.status_code < 500:
                    try:
                        error = res.json()["error"]
                    except (ValueError, KeyError, TypeError):
                        error = {}
                    raise TmsError(res.status_code, error.get("code"), error.get("message"))
                last = res.status_code
                if res.status_code == 429:
                    delay = float(res.headers.get("Retry-After", delay))
            if attempt < self.attempts - 1:
                await self.sleep(delay)
        raise TmsError(None, "UNAVAILABLE", f"gave up, last result: {last}")

    async def get_ndr(self, awb):
        data = (await self.request("GET", "/v1/ndr", params={"awb": awb}))["data"]
        return data[0] if data else None

    async def list_ndr(self, page=1):
        return await self.request(
            "GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": 50})

    async def register_webhook(self, url):
        return await self.request("POST", "/v1/webhooks", json={"url": url})

    async def get_shipment(self, awb):
        return await self.request("GET", f"/v1/shipments/{awb}")

    async def pincode_ok(self, pincode):
        res = await self.request("GET", f"/v1/pincodes/{pincode}")
        return bool(res["valid"] and res["serviceable"])

    async def write(self, awb, action, body, idem_key):
        """idem_key must be saved in the database BEFORE the first call."""
        if action not in WRITES:
            raise ValueError(action)
        if action != "opt-out":
            # The sandbox accepts a reattempt after RTO, so we must block it.
            shipment = await self.get_shipment(awb)
            if shipment["status"] == "RTO_CONFIRMED":
                if action == "rto":
                    return shipment
                raise TmsError(409, "ALREADY_RTO", "no changes after RTO")
            if already_applied(shipment, action, body):
                return shipment
        return await self.request(
            "POST", f"/v1/shipments/{awb}/{action}", json=body, idem_key=idem_key)


def allowed_dates(today=None):
    """Today to 3 days ahead in IST, without Sundays."""
    today = today or datetime.now(IST).date()
    days = (today + timedelta(days=n) for n in range(4))
    return [d for d in days if d.weekday() != 6]
