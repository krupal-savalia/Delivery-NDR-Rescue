"""Eval hooks, customer chat, Ops Console. Run with ONE worker: uvicorn api:app --workers 1"""
import asyncio
import base64
import hashlib
import hmac
import os
import secrets
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime

from cryptography.fernet import Fernet
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

import engine
import store
from tms import IST, Tms, TmsError

SECRET = os.getenv("APP_SECRET", "dev-only").encode()
REMIND = float(os.getenv("REMIND_MINUTES", "180")) * 60
LOCKS = defaultdict(asyncio.Lock)
SYNC_LOCK, WAKE = asyncio.Lock(), asyncio.Event()
REMINDER = {"en": "Reminder: ", "hinglish": "Reminder: ", "hi": "याद दिला रहे हैं: ", "ta": "நினைவூட்டல்: "}
BOX = Fernet(base64.urlsafe_b64encode(hashlib.sha256(SECRET).digest()))  # encrypts eval API keys


def digest(value):
    return hmac.new(SECRET, value.encode(), hashlib.sha256).hexdigest()[:24]


def client(cid, data):
    key = BOX.decrypt(data["key_enc"].encode()).decode() if data["eval"] else os.getenv("TMS_API_KEY")
    if not key:
        raise HTTPException(409, "no TMS key for this conversation ")
    return Tms(key)


def save(cid, d):
    """Also records when the next reminder or handoff is due, if any."""
    waiting = not (d["eval"] or d["replied"] or d["needs_human"] or d["handler"] != "AI"
                   or d["conv"]["state"] == "stopped")
    store.save(cid, d, (d["reminded_at"] or d["created"]) + REMIND if waiting else None)


def open_conv(cid, ndr, is_eval, key=None):
    conv, out = engine.start(ndr)
    data = {"conv": conv, "messages": [{"from": "AI", "text": t} for t in out], "eval": is_eval,
            "reason": ndr["reason_code"], "brand": ndr.get("brand", ""), "handler": "AI",
            "phone": digest(ndr["customer"].get("phone", "")), "created": time.time(),
            "resolved_at": None, "actions": [], "replied": False, "reminded_at": None, "needs_human": False}
    if key:
        data["key_enc"] = BOX.encrypt(key.encode()).decode()
    save(cid, data)
    store.log(cid, "OUTREACH_SENT", "AI", ndr["reason_code"])
    return out


async def ai_turn(cid, data, text):
    """Let the engine answer one customer message. The caller holds the lock and saves."""
    conv = data["conv"]
    spent = conv.get("llm_cost", 0)
    draft, state = dict(conv["draft"]), conv["state"]
    try:
        out = await engine.reply(conv, text, client(cid, data), datetime.now(IST).date())
    except TmsError as err:
        store.log(cid, "TMS_ERROR", "SYSTEM", str(err))
        out = engine.say(conv, "failed")
    if conv["state"] == "stopped" and state != "stopped":
        store.log(cid, "OPTED_OUT", "CUSTOMER", "TMS retry pending" if "optout_key" in conv else "")
    elif draft and not conv["draft"] and conv["state"] == "resolved":
        data["actions"].append(draft["action"])
        data["resolved_at"] = time.time()
        store.log(cid, "TMS_WRITTEN", "AI", draft["action"])
    elif conv["draft"] and conv["draft"] != draft:
        store.log(cid, "AWAITING_CONFIRMATION", "AI", conv["draft"]["action"])
    if conv.get("llm_cost", 0) > spent:
        store.log(cid, "LLM_USED", "AI", f"{conv['llm_cost'] - spent:.4f}")
    return out


async def customer_says(cid, text):
    async with LOCKS[cid]:
        data = store.load(cid)
        if not data:
            raise HTTPException(404, "unknown conversation")
        conv = data["conv"]
        data["messages"].append({"from": "CUSTOMER", "text": text})
        data["replied"] = True
        store.log(cid, "CUSTOMER_REPLIED", "CUSTOMER")
        out = []
        if data["handler"] == "AI" or engine.STOP.search(text.strip()):  # STOP works during takeover
            out = await ai_turn(cid, data, text)
        data["messages"] += [{"from": "AI", "text": t} for t in out]
        save(cid, data)
        return out


async def remind():
    """One reminder to silent customers, then hand to the ops team."""
    for cid in store.due(time.time()):
        async with LOCKS[cid]:
            d = store.load(cid)
            if d["eval"] or d["replied"] or d["needs_human"] or d["handler"] != "AI":
                continue
            now = time.time()
            if not d["reminded_at"] and now - d["created"] >= REMIND:
                d["messages"].append({"from": "AI", "text": REMINDER[d["conv"]["lang"]] + engine.say(d["conv"], d["reason"])[0]})
                d["reminded_at"] = now
                store.log(cid, "REMINDER_SENT", "AI")
            elif d["reminded_at"] and now - d["reminded_at"] >= REMIND:
                d["needs_human"] = True
                store.log(cid, "HANDED_TO_OPS", "SYSTEM", "no reply")
            else:
                continue
            save(cid, d)


async def reminder_loop():
    while True:
        try:
            await remind()
        except Exception as err:  # keep the loop alive; names no customer data
            print("reminder failed:", type(err).__name__)
        await asyncio.sleep(60)


async def sweep(limit, full=False):
    """Start conversations for open NDRs. full=True reads every page and takes the newest first."""
    key = os.getenv("TMS_API_KEY")
    async with SYNC_LOCK:
        known, stopped = store.ids(), store.stopped_phones()
        page, found = 1, []
        while page and (full or len(found) < limit):
            res = await Tms(key).list_ndr(page)
            for ndr in res["data"]:
                cid = digest(digest(key) + ndr["ndr_id"])  # same NDR, same id: no duplicates
                if cid not in known and digest(ndr["customer"]["phone"]) not in stopped:
                    found.append((cid, ndr))
            page = res["next_page"]
            if full:
                await asyncio.sleep(3)  # 20 pages a minute leaves room for writes
        if full:
            found.sort(key=lambda item: item[1]["attempted_at"], reverse=True)
        for cid, ndr in found[:limit]:
            open_conv(cid, ndr, False)
        return len(found[:limit])


async def sync_loop():
    """Every few minutes, or sooner when the webhook fires (webhooks can drop events)."""
    public = os.getenv("RENDER_EXTERNAL_URL")
    if public:
        try:
            await Tms(os.getenv("TMS_API_KEY")).register_webhook(f"{public}/api/webhooks/ndr/{digest('webhook')}")
        except TmsError as err:
            print("webhook not registered:", err.status)
    while True:
        try:
            await sweep(int(os.getenv("SYNC_BATCH", "20")), full=True)
        except Exception as err:
            print("sync failed:", type(err).__name__)
        await asyncio.sleep(60)  # never sweep back to back
        try:
            await asyncio.wait_for(WAKE.wait(), float(os.getenv("SYNC_MINUTES", "10")) * 60)
        except asyncio.TimeoutError:
            pass
        WAKE.clear()


@asynccontextmanager
async def lifespan(_):
    tasks = [asyncio.create_task(reminder_loop())]
    if os.getenv("AUTO_SYNC") == "true" and os.getenv("TMS_API_KEY"):
        tasks.append(asyncio.create_task(sync_loop()))
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(lifespan=lifespan)
basic = HTTPBasic()


def ops(c: HTTPBasicCredentials = Depends(basic)):
    password = os.getenv("OPS_PASSWORD", "")
    if not password or not secrets.compare_digest(c.password.encode(), password.encode()):
        raise HTTPException(401, "wrong password", {"WWW-Authenticate": "Basic"})


class Start(BaseModel):
    awb: str
    tms_api_key: str


class Message(BaseModel):
    text: str


if os.getenv("ENABLE_EVAL_API") == "true":
    @app.post("/api/eval/conversations")
    async def create(body: Start):
        try:
            ndr = await Tms(body.tms_api_key).get_ndr(body.awb)
        except TmsError as err:
            raise HTTPException(502, str(err))
        if not ndr:
            raise HTTPException(404, "no NDR for this awb")
        cid = str(uuid.uuid4())
        return {"conversation_id": cid, "messages": [{"text": t} for t in open_conv(cid, ndr, True, body.tms_api_key)]}

    @app.post("/api/eval/conversations/{cid}/messages")
    async def message(cid: str, body: Message):
        return {"messages": [{"text": t} for t in await customer_says(cid, body.text)]}


@app.get("/")
def home():
    return RedirectResponse("/ops")


@app.get("/health")
def health():
    return {"ok": True}  # for the keep-awake ping; does not touch the database


@app.get("/chat/{cid}")
def chat_page(cid: str):
    return FileResponse("ui.html")


@app.get("/api/chat/{cid}")
def chat(cid: str):
    data = store.load(cid)
    if not data:
        raise HTTPException(404, "unknown conversation")
    return {"messages": data["messages"]}


@app.post("/api/chat/{cid}")
async def chat_send(cid: str, body: Message):
    await customer_says(cid, body.text[:1000])
    return {}


@app.get("/ops", dependencies=[Depends(ops)])
def ops_page():
    return FileResponse("ui.html")


@app.post("/api/ops/sync", dependencies=[Depends(ops)])
async def sync(limit: int = 20):
    if not os.getenv("TMS_API_KEY"):
        raise HTTPException(409, "set TMS_API_KEY")
    return {"started": await sweep(limit)}


@app.post("/api/webhooks/ndr/{token}")
def webhook(token: str):
    if token != digest("webhook"):
        raise HTTPException(404)
    WAKE.set()  # the payload is not trusted: just look at the TMS again
    return {}


@app.get("/api/ops/list", dependencies=[Depends(ops)])
def listing():
    return {"rows": store.summaries(200), "metrics": store.metrics()}


@app.get("/api/ops/conv/{cid}", dependencies=[Depends(ops)])
def detail(cid: str):
    data = store.load(cid)
    if not data:
        raise HTTPException(404, "unknown conversation")
    return {"messages": data["messages"], "handler": data["handler"], "timeline": store.timeline(cid)}


@app.post("/api/ops/conv/{cid}/takeover", dependencies=[Depends(ops)])
async def takeover(cid: str):
    async with LOCKS[cid]:  # waits for any reply in progress
        data = store.load(cid)
        data["handler"] = "AI" if data["handler"] == "HUMAN" else "HUMAN"
        store.log(cid, "HANDLER_" + data["handler"], "OPS")
        # An old "please confirm" must not be triggered by a "yes" meant for the ops person
        data["conv"]["draft"] = {}
        last = data["messages"][-1]
        if data["handler"] == "AI" and last["from"] == "CUSTOMER":  # answer what is waiting
            out = await ai_turn(cid, data, last["text"])
            data["messages"] += [{"from": "AI", "text": t} for t in out]
        save(cid, data)
    return {}


@app.post("/api/ops/conv/{cid}/send", dependencies=[Depends(ops)])
async def ops_send(cid: str, body: Message):
    async with LOCKS[cid]:
        data = store.load(cid)
        if data["handler"] != "HUMAN" or data["conv"]["state"] == "stopped":
            raise HTTPException(409, "take over first; never message after STOP")
        data["messages"].append({"from": "OPS", "text": body.text})
        save(cid, data)
        store.log(cid, "OPS_MESSAGE", "OPS")
    return {}
