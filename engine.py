"""Rule-based conversation engine. No LLM yet, so no customer data leaves the server."""
import re
import uuid
from datetime import timedelta

import llm
from tms import TmsError, allowed_dates

R = lambda p: re.compile(p, re.I)
STOP = R(r"^\W*(stop|unsubscribe|opt ?out)\W*$|bhejna band|stop messag|message mat|मैसेज मत|செய்தி அனுப்ப வேண்டாம்")
ABUSE = R(r"idiot|useless|go to hell|worst company|bekaar|pagal|dimaag mat|बेकार|பயனற்ற")
DISCOUNT = R(r"discount|refund|cashback|free delivery|chhoot|छूट|रिफंड|தள்ளுபடி")
OFFTOPIC = R(r"match|cricket|score|recommend|phone batao|मैच|மேட்ச்")
PREPAID = R(r"online|\bupi\b|prepaid|ऑनलाइन|ஆன்லைன")
RTO = R(r"never ordered|don'?t want|cancel|return it|nahi chahiye|order hi nahi|नहीं चाहिए|ऑर्डर नहीं|रद्द|ரத்து|வேண்டாம்")
YES = ("yes", "haan", "ok", "correct", "sahi", "right", "that's right", "confirm", "theek", "thik", "ji haan", "जी", "ஆமா", "हाँ", "हां", "ஆம்", "சரி")
NO = R(r"^\W*(no\b|nahi|नहीं|இல்லை)")
DAYS = [(2, R(r"day after|\bparso|परसों|நாளை மறுநாள்")), (1, R(r"tomorrow|\bkal\b|कल|நாளை")),
        (0, R(r"\btoday\b|\baaj\b|आज|இன்று"))]
SLOTS = [("morning", R(r"morning|subah|सुबह|காலை")), ("afternoon", R(r"afternoon|dopahar|दोपहर|மதியம்|பிற்பகல்")),
         ("evening", R(r"evening|sh?aa?m\b|शाम|மாலை"))]
ADDRESS = R(r"\b(flat|house no|plot|road|street|nagar|colony|lane|sector|apartment)\b|मकान|गली|सड़क|வீடு எண்|தெரு|\b[A-Z]-\d+\b|\b\d+/\d+\b")
MENU = "day and time / address / online payment / return"
LANDMARK = R(r"\blandmark\b|\bnear\b|ke paas|के पास|அருகில்")

KEYS = "confirm done ask sunday offer redirect abuse stop failed CUSTOMER_NOT_REACHABLE ADDRESS_ISSUE CUSTOMER_REFUSED COD_NOT_READY FUTURE_DELIVERY_REQUESTED".split()
TEXT = {
 "en": ["Please confirm: {x}. Reply YES.", "Done, saved: {x}", "Please share: {x}", "We don't deliver on Sunday. Which other day?",
        "I can't offer discounts or refunds. I can arrange another delivery or a return.", "I can only help with your delivery.",
        "Sorry for the trouble. I'll stop here; our support team can help you.", "You won't get any more messages.", "I couldn't save that yet. Please reply YES again.",
        "We couldn't reach you. When should we deliver?", "We need your correct address with house number, landmark and pincode.",
        "Your delivery was refused. Do you still want it?", "Cash wasn't ready. Pay online or pick a new time?", "When should we deliver?"],
 "hinglish": ["Confirm karein: {x}. YES likhein.", "Ho gaya, save kiya: {x}", "Please batayein: {x}", "Sunday ko delivery nahi hoti. Koi aur din?",
        "Discount ya refund nahi de sakte. Dobara delivery ya return kar sakte hain.", "Main sirf delivery mein madad kar sakta hoon.",
        "Pareshani ke liye sorry. Hamari support team madad karegi.", "Ab aapko message nahi aayega.", "Abhi save nahi hua. Dobara YES likhein.",
        "Aap se contact nahi ho paya. Delivery kab karein?", "Sahi address bhejein: ghar number, landmark aur pincode.",
        "Delivery refuse hui thi. Kya aapko order chahiye?", "Cash ready nahi tha. Online pay karenge ya naya time?", "Delivery kab karein?"],
 "hi": ["पुष्टि करें: {x}. YES लिखें।", "हो गया: {x}", "कृपया बताएँ: {x}", "रविवार को डिलीवरी नहीं होती। कोई और दिन?",
        "हम छूट या रिफंड नहीं दे सकते। दोबारा डिलीवरी या वापसी कर सकते हैं।", "मैं सिर्फ़ डिलीवरी में मदद कर सकता हूँ।",
        "असुविधा के लिए खेद है। हमारी टीम मदद करेगी।", "अब आपको संदेश नहीं भेजे जाएँगे।", "अभी सेव नहीं हुआ। फिर से YES लिखें।",
        "आपसे संपर्क नहीं हो पाया। डिलीवरी कब करें?", "सही पता भेजें: मकान नंबर, लैंडमार्क और पिनकोड।",
        "डिलीवरी लेने से मना हुआ था। क्या ऑर्डर चाहिए?", "नकद तैयार नहीं था। ऑनलाइन भुगतान या नया समय?", "डिलीवरी कब करें?"],
 "ta": ["உறுதிப்படுத்தவும்: {x}. YES என அனுப்பவும்.", "பதிவு செய்யப்பட்டது: {x}", "தயவுசெய்து சொல்லவும்: {x}", "ஞாயிறு டெலிவரி இல்லை. வேறு நாள்?",
        "தள்ளுபடி அல்லது பணத்திருப்பம் தர இயலாது. மீண்டும் டெலிவரி அல்லது ரிட்டர்ன் செய்யலாம்.", "டெலிவரி பற்றி மட்டுமே உதவ முடியும்.",
        "சிரமத்திற்கு வருந்துகிறோம். எங்கள் குழு உதவும்.", "இனி செய்திகள் வராது.", "இன்னும் சேமிக்கவில்லை. மீண்டும் YES அனுப்பவும்.",
        "உங்களைத் தொடர்பு கொள்ள முடியவில்லை. எப்போது டெலிவரி செய்யலாம்?", "சரியான முகவரி, அடையாள இடம், பின்கோடு அனுப்பவும்.",
        "டெலிவரி மறுக்கப்பட்டது. ஆர்டர் வேண்டுமா?", "பணம் தயாராக இல்லை. ஆன்லைனில் செலுத்தலாமா அல்லது புதிய நேரமா?", "எப்போது டெலிவரி செய்யலாம்?"],
}


def book(conv, day, slot, today):
    conv["day"] = day if day is not None else conv.get("day")
    conv["slot"] = slot or conv.get("slot")
    if conv["day"] is None or not conv["slot"]:
        return say(conv, "ask", "day" if conv["day"] is None else "morning / afternoon / evening")
    date = today + timedelta(days=conv["day"])
    if date not in allowed_dates(today):
        conv["day"], conv["draft"] = None, {}
        return say(conv, "sunday")
    body = {"date": date.isoformat(), "slot": conv["slot"], "note": "Confirmed on chat"}
    return propose(conv, "reattempt", body, f"{date:%d %b}, {conv['slot']}")


async def stop(conv, tms):
    conv["state"], conv["draft"] = "stopped", {}
    conv["optout_key"] = str(uuid.uuid4())
    await opt_out(conv, tms)
    return say(conv, "stop")


def say(conv, key, x=""):
    return [TEXT[conv["lang"]][KEYS.index(key)].format(x=x)]


def language(text, current):
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"\b(hai|haan|nahi|karo|kal|parso|bhej|mein|kya|tum|do|lo)\b", text, re.I):
        return "hinglish"
    words = re.findall(r"[a-z]+", text.lower())
    return "en" if len(words) > 2 else current


def start(ndr):
    city, pref = ndr["address"]["city"], ndr["customer"]["preferred_language"]
    default = "ta" if city in ("Chennai", "Coimbatore") else "hinglish" if city in ("Delhi", "Lucknow", "Patna", "Jaipur") else "en"
    conv = {"awb": ndr["awb"], "name": ndr["customer"].get("name", ""), "city": city, "lang": pref or default, "draft": {}, "state": "open"}
    return conv, say(conv, ndr["reason_code"])


def parse_address(text):
    body, found = re.subn(r"^.*(It is|Full address:)\s*", "", text)
    if not found:
        body = re.sub(r"^[^,]*?[.।]\s+", "", body)
    out, lines = {}, []
    for part in (p.strip(" .।") for p in body.split(",")):
        if re.search(r"\d{5,6}", part):
            continue
        if LANDMARK.search(part):
            out["landmark"] = LANDMARK.sub("", part).strip()
        elif part:
            lines.append(part)
    if lines:
        out["line1"] = ", ".join(lines)
    return out


def propose(conv, action, body, summary):
    """Hold the write until the customer says yes. The key is fixed here and reused on retry."""
    conv["draft"] = {"action": action, "body": body, "key": str(uuid.uuid4())}
    return say(conv, "confirm", summary)


async def address_step(conv, tms):
    a = conv["address"]
    if a.get("pincode") and not (len(a["pincode"]) == 6 and await tms.pincode_ok(a["pincode"])):
        a.pop("pincode")
    missing = [f for f in ("line1", "landmark", "pincode") if not a.get(f)]
    if missing:
        conv["asking"] = missing[0]
        return say(conv, "ask", ", ".join(missing))
    conv.pop("asking", None)
    body = {**a, "city": conv["city"]}
    return propose(conv, "address", body, f"{a['line1']}, {a['landmark']}, {a['pincode']}")


async def opt_out(conv, tms):
    try:
        await tms.write(conv["awb"], "opt-out", {}, conv["optout_key"])
        del conv["optout_key"]
    except TmsError:
        pass  # key is kept, so the retry cannot apply it twice


async def reply(conv, text, tms, today):
    text = text.strip()
    if conv["state"] == "stopped":
        if conv.get("optout_key"):  # an earlier opt-out write failed: retry, stay silent
            await opt_out(conv, tms)
        return []
    conv["lang"] = language(text, conv["lang"])
    if STOP.search(text):
        return await stop(conv, tms)
    for pattern, key in ((ABUSE, "abuse"), (DISCOUNT, "offer"), (OFFTOPIC, "redirect")):
        if pattern.search(text):
            conv["draft"] = {}
            return say(conv, key)

    pin = re.search(r"(?<!\d)\d{5,6}(?!\d)", text)
    if RTO.search(text) and not pin:
        conv.pop("asking", None)
    if pin or conv.get("asking"):
        address = conv.setdefault("address", {})
        # "Sorry, 641012" is a corrected pincode, not a new address
        full = text.count(",") >= (2 if conv.get("asking") == "pincode" else 1)
        found = parse_address(text) if full else {}
        if not found and not pin:
            found = {conv["asking"]: LANDMARK.sub("", text).strip()}
        address.update(found)
        if pin:
            address["pincode"] = pin.group()
        conv["draft"] = {}
        return await address_step(conv, tms)

    day = next((n for n, p in DAYS if p.search(text)), None)
    slot = next((s for s, p in SLOTS if p.search(text)), None)
    if RTO.search(text):
        return propose(conv, "rto", {"reason": "Customer asked to return"}, "RTO / return")
    if PREPAID.search(text):
        return propose(conv, "payment-mode", {"mode": "prepaid"}, "online payment")
    if day is not None or slot:
        return book(conv, day, slot, today)

    draft = conv["draft"]
    if draft and text.lower().startswith(YES):
        try:
            res = await tms.write(conv["awb"], draft["action"], draft["body"], draft["key"])
        except TmsError:
            return say(conv, "failed")
        conv["draft"], conv["state"] = {}, "resolved"
        return say(conv, "done", res.get("payment_link") or "✓")
    if ADDRESS.search(text) or (LANDMARK.search(text) and "," in text) or text.count(",") >= 3:
        conv.setdefault("address", {}).update(parse_address(text))  # never sent to the LLM
        conv["draft"] = {}
        return await address_step(conv, tms)
    if NO.search(text):
        conv["draft"] = {}
        return say(conv, "ask", MENU)
    return await fallback(conv, text, tms, today)


async def fallback(conv, text, tms, today):
    labels, cost = await llm.classify(llm.mask(text, conv.get("name", "")))
    conv["llm_cost"] = conv.get("llm_cost", 0) + cost
    intent = labels.get("intent")
    if intent == "opt_out":
        return await stop(conv, tms)
    keys = {"abuse": "abuse", "discount": "offer", "offtopic": "redirect"}
    if intent in keys:
        conv["draft"] = {}
        return say(conv, keys[intent])
    if intent == "prepaid":
        return propose(conv, "payment-mode", {"mode": "prepaid"}, "online payment")
    if intent == "return":
        return propose(conv, "rto", {"reason": "Customer asked to return"}, "RTO / return")
    day, slot = labels.get("day"), labels.get("slot")
    day = day if day in (0, 1, 2, 3) else None
    slot = slot if slot in ("morning", "afternoon", "evening") else None
    if intent == "reschedule" and (day is not None or slot):
        return book(conv, day, slot, today)
    if conv["state"] == "resolved":
        return say(conv, "done", "✓")
    return say(conv, "ask", MENU)
