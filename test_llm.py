import asyncio
from datetime import date

import engine
import llm

NDR = {"awb": "A", "reason_code": "COD_NOT_READY", "address": {"city": "Mumbai"},
       "customer": {"name": "Asha Verma", "preferred_language": "en"}}


class Tms:
    def __init__(self):
        self.writes = []

    async def write(self, awb, action, body, key):
        self.writes.append(action)
        return {}


def test_mask_hides_name_phone_pincode():
    out = llm.mask("Asha here, call 98765 43210, pin 400013, a@b.com", "Asha Verma")
    assert not any(x in out for x in ("Asha", "43210", "400013", "a@b.com"))


def run(monkeypatch, text, labels):
    async def fake(masked):
        assert labels is not None, "this text must not reach the LLM"
        return labels, 0.01

    monkeypatch.setattr(llm, "classify", fake)
    tms, (conv, _) = Tms(), engine.start(NDR)
    asyncio.run(engine.reply(conv, text, tms, date(2026, 12, 23)))
    return conv, tms


def test_llm_can_propose_but_not_book(monkeypatch):
    conv, tms = run(monkeypatch, "come once I am back from office", {"intent": "reschedule", "day": 1, "slot": "evening"})
    assert conv["draft"]["action"] == "reattempt" and tms.writes == []


def test_polite_opt_out_is_honoured(monkeypatch):
    _, tms = run(monkeypatch, "please leave me alone from now", {"intent": "opt_out"})
    assert tms.writes == ["opt-out"]


def test_address_without_pincode_stays_local(monkeypatch):
    conv, _ = run(monkeypatch, "Flat 2, MG Road, near the temple", None)
    assert conv["asking"] == "pincode"


def test_llm_cost_reaches_metrics(monkeypatch):
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/t.db")
    import api
    import store

    async def fake(masked):
        return {"intent": "unclear"}, 0.05

    monkeypatch.setattr(llm, "classify", fake)
    api.open_conv("cost", {**NDR, "brand": "B"}, False)
    asyncio.run(api.customer_says("cost", "hmm what"))
    assert any(e["type"] == "LLM_USED" for e in store.timeline("cost"))
    assert "llm_rupees_per_rescue" in store.metrics()
