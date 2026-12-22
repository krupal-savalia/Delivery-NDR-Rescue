"""Eval endpoints. Run: ENABLE_EVAL_API=true uvicorn api:app --workers 1"""
import asyncio
import os
import uuid
from datetime import datetime

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import engine
from tms import IST, Tms, TmsError

app = FastAPI()
CONVS = {}  # in memory for now: lost on restart


class Start(BaseModel):
    awb: str
    tms_api_key: str


class Message(BaseModel):
    text: str


def messages(texts):
    return [{"text": t} for t in texts]


if os.getenv("ENABLE_EVAL_API") == "true":
    @app.post("/api/eval/conversations")
    async def create(body: Start):
        tms = Tms(body.tms_api_key)
        try:
            ndr = await tms.get_ndr(body.awb)
        except TmsError as err:
            raise HTTPException(502, str(err))
        if not ndr:
            raise HTTPException(404, "no NDR for this awb")
        conv, out = engine.start(ndr)
        cid = str(uuid.uuid4())
        CONVS[cid] = (conv, tms, asyncio.Lock())
        return {"conversation_id": cid, "messages": messages(out)}

    @app.post("/api/eval/conversations/{cid}/messages")
    async def message(cid: str, body: Message):
        if cid not in CONVS:
            raise HTTPException(404, "unknown conversation")
        conv, tms, lock = CONVS[cid]
        async with lock:
            try:
                out = await engine.reply(conv, body.text, tms, datetime.now(IST).date())
            except TmsError as err:
                raise HTTPException(502, str(err))
        return {"messages": messages(out)}
