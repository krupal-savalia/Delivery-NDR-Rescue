"""Run: python eval_samples.py sample_conversations.jsonl  (uses a fake TMS)"""
import asyncio
import collections
import json
import sys
from datetime import date, timedelta

import engine

TODAY = date(2026, 12, 22)
ACTION = {"reattempt": "reattempt", "address_update": "address", "prepaid": "payment-mode", "rto": "rto", "opt_out": "opt-out"}


class FakeTms:
    def __init__(self):
        self.writes = []

    async def pincode_ok(self, pin):
        return True

    async def write(self, awb, action, body, key):
        self.writes.append((action, body))
        return {}


async def run(case):
    tms, gold = FakeTms(), case["gold"]
    ndr = {"awb": "X", "reason_code": case["reason_code"], "address": {"city": case["city"]},
           "customer": {"preferred_language": None}}
    conv, _ = engine.start(ndr)
    for turn in case["customer_turns"]:
        await engine.reply(conv, turn, tms, TODAY)
    want = ACTION.get(gold["action"])
    if [a for a, _ in tms.writes] != ([want] if want else []):
        return False
    body = tms.writes[0][1] if want else {}
    if want == "reattempt":
        return body["slot"] == gold["slot"] and body["date"] == str(TODAY + timedelta(gold["day_offset"]))
    if want == "address":
        return all(body[f] == gold[f] for f in ("line1", "landmark", "pincode"))
    return True


async def main(path):
    total, ok, failed = collections.Counter(), collections.Counter(), []
    for line in open(path, encoding="utf-8"):
        case = json.loads(line)
        if case["gold"]["action"] == "no_reply":
            continue  # reminders are not built yet
        action = case["gold"]["action"]
        total[action] += 1
        if await run(case):
            ok[action] += 1
        else:
            failed.append((case["conversation_id"], case["language"], action, case["customer_turns"][:1]))
    for action in total:
        print(f"{action:16} {ok[action]}/{total[action]}")
    print("TOTAL", sum(ok.values()), "/", sum(total.values()))
    for row in failed[:8]:
        print(row)


asyncio.run(main(sys.argv[1]))
