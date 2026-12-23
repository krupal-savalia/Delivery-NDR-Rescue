import asyncio
import os

os.environ.update(ENABLE_EVAL_API="true", OPS_PASSWORD="pw", TMS_API_KEY="k", DATABASE_URL=os.getenv("TEST_DATABASE_URL", "sqlite:////tmp/t.db"))
if os.path.exists("/tmp/t.db"):
    os.remove("/tmp/t.db")

from fastapi.testclient import TestClient

import api
import store

WRITES = []
NDR = {"ndr_id": "N1", "awb": "A1", "brand": "B", "reason_code": "CUSTOMER_NOT_REACHABLE", "attempted_at": "2026-12-23T05:00:00Z",
       "address": {"city": "Mumbai"}, "customer": {"preferred_language": "en", "phone": "9999999999"}}


class FakeTms:
    def __init__(self, key):
        pass

    async def get_ndr(self, awb):
        return NDR

    async def list_ndr(self, page):
        return {"data": [NDR], "next_page": None}

    async def write(self, awb, action, body, key):
        WRITES.append(action)
        return {}


api.Tms = FakeTms
web, auth = TestClient(api.app), ("ops", "pw")


def test_eval_flow_writes_once_and_logs_it():
    cid = web.post("/api/eval/conversations", json={"awb": "A1", "tms_api_key": "k"}).json()["conversation_id"]
    for text in ("tomorrow evening please", "Yes, correct", "yes"):
        web.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert WRITES == ["reattempt"]
    assert "TMS_WRITTEN" in [e["type"] for e in store.timeline(cid)]


def test_takeover_silences_ai_but_stop_still_works():
    assert web.get("/api/ops/list", auth=("ops", "bad")).status_code == 401
    assert web.post("/api/ops/sync", auth=auth).json() == {"started": 1}
    assert web.post("/api/ops/sync", auth=auth).json() == {"started": 0}
    cid = next(r["id"] for r in web.get("/api/ops/list", auth=auth).json()["rows"] if not r["eval"])
    web.post(f"/api/ops/conv/{cid}/takeover", auth=auth)
    web.post(f"/api/chat/{cid}", json={"text": "tomorrow evening"})
    assert store.load(cid)["messages"][-1]["from"] == "CUSTOMER"
    web.post(f"/api/chat/{cid}", json={"text": "STOP"})
    assert WRITES[-1] == "opt-out"
    assert web.post(f"/api/ops/conv/{cid}/send", auth=auth, json={"text": "hi"}).status_code == 409


def test_one_reminder_then_ops(monkeypatch):
    monkeypatch.setattr(api, "REMIND", 0)
    api.open_conv("quiet", NDR, False)
    for _ in range(3):
        asyncio.run(api.remind())
    types = [e["type"] for e in store.timeline("quiet")]
    assert types.count("REMINDER_SENT") == 1 and types[-1] == "HANDED_TO_OPS"


def test_ai_answers_waiting_message_after_handback():
    api.open_conv("back", NDR, False)
    web.post("/api/ops/conv/back/takeover", auth=auth)
    web.post("/api/chat/back", json={"text": "tomorrow evening"})
    before = len(WRITES)
    web.post("/api/ops/conv/back/takeover", auth=auth)  # give back to AI
    assert store.load("back")["messages"][-1]["from"] == "AI"
    assert len(WRITES) == before  # it asks to confirm, it does not book
    web.post("/api/chat/back", json={"text": "yes"})
    assert WRITES[-1] == "reattempt"


def test_health_and_eval_key_is_encrypted():
    assert web.get("/health").json() == {"ok": True}
    cid = web.post("/api/eval/conversations", json={"awb": "A1", "tms_api_key": "secret-key-123"}).json()["conversation_id"]
    saved = store.load(cid)
    assert "secret-key-123" not in str(saved)
    assert api.BOX.decrypt(saved["key_enc"].encode()) == b"secret-key-123"


def test_home_page_goes_to_ops():
    res = web.get("/", follow_redirects=False)
    assert res.status_code in (302, 307) and res.headers["location"] == "/ops"


def test_webhook_needs_the_token():
    assert web.post("/api/webhooks/ndr/wrong").status_code == 404
    assert web.post(f"/api/webhooks/ndr/{api.digest('webhook')}").status_code == 200
    api.WAKE.clear()
