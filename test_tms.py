import asyncio
from datetime import date

import httpx
import pytest

from tms import Tms, TmsError, allowed_dates


async def no_sleep(_):
    pass


def client(handler, key):
    return Tms(key, transport=httpx.MockTransport(handler), sleep=no_sleep)


def test_lost_response_does_not_double_book():
    booked, posts = {}, []

    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json={"status": "NDR"})
        key = req.headers["Idempotency-Key"]
        posts.append(key)
        booked[key] = req.content  # the write succeeds...
        if len(posts) == 1:
            raise httpx.ReadTimeout("lost")  # ...but the reply is lost
        return httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED"})

    asyncio.run(client(handler, "a").write("X", "reattempt", {}, "job-1"))
    assert posts == ["job-1", "job-1"] and len(booked) == 1


def test_retries_429_and_500():
    replies = [httpx.Response(429, headers={"Retry-After": "1"}),
               httpx.Response(500), httpx.Response(200, json={"status": "NDR"})]
    res = asyncio.run(client(lambda r: replies.pop(0), "b").get_shipment("X"))
    assert res == {"status": "NDR"}


def test_bad_date_is_not_retried():
    seen = []

    def handler(req):
        seen.append(1)
        return httpx.Response(422, json={"error": {"code": "BAD_DATE", "message": "no"}})

    with pytest.raises(TmsError) as err:
        asyncio.run(client(handler, "c").get_shipment("X"))
    assert err.value.code == "BAD_DATE" and len(seen) == 1


def test_no_reattempt_after_rto():
    def handler(req):
        assert req.method == "GET", "must not write"
        return httpx.Response(200, json={"status": "RTO_CONFIRMED"})

    with pytest.raises(TmsError):
        asyncio.run(client(handler, "d").write("X", "reattempt", {}, "job-2"))


def test_sunday_is_skipped():
    assert allowed_dates(date(2026, 12, 25)) == [
        date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 28)]


def test_same_booking_is_not_written_twice():
    def handler(req):
        assert req.method == "GET", "must not write again"
        return httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED",
                                         "next_attempt": {"date": "2026-12-24", "slot": "evening"}})

    body = {"date": "2026-12-24", "slot": "evening", "note": "again"}
    asyncio.run(client(handler, "e").write("X", "reattempt", body, "job-3"))
