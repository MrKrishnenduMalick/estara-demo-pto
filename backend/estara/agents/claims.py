"""The claim gate. A sentence is spoken only if every number, promise and status in it is backed by something the
backend looked up, a person approved, or the customer said. Works in English, Hindi, Hinglish and Bengali."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from ..knowledge.text import DIGITS

_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
# Everyday Hindi and Bengali number words, in their scripts and in Latin spelling.
_INDIC = {"ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "dus": 10, "gyarah": 11, "barah": 12, "pandrah": 15, "bees": 20, "pachees": 25, "tees": 30, "paintis": 35, "chalis": 40, "chaalis": 40, "paintalis": 45, "pachas": 50, "pachaas": 50, "pachpan": 55, "saath": 60, "painsath": 65, "sattar": 70, "pachhattar": 75, "assi": 80, "pachasi": 85, "nabbe": 90, "pachanve": 95, "sau": 100,
          "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "पंद्रह": 15, "बीस": 20, "पच्चीस": 25, "तीस": 30, "पैंतीस": 35, "चालीस": 40, "पैंतालीस": 45, "पचास": 50, "पचपन": 55, "साठ": 60, "पैंसठ": 65, "सत्तर": 70, "पचहत्तर": 75, "अस्सी": 80, "पचासी": 85, "नब्बे": 90, "पचानवे": 95, "सौ": 100,
          "এক": 1, "দুই": 2, "দু": 2, "তিন": 3, "চার": 4, "পাঁচ": 5, "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "দশ": 10, "এগারো": 11, "বারো": 12, "পনেরো": 15, "কুড়ি": 20, "বিশ": 20, "পঁচিশ": 25, "ত্রিশ": 30, "পঁয়ত্রিশ": 35, "চল্লিশ": 40, "পঁয়তাল্লিশ": 45, "পঞ্চাশ": 50, "পঞ্চান্ন": 55, "ষাট": 60, "পঁয়ষট্টি": 65, "সত্তর": 70, "পঁচাত্তর": 75, "আশি": 80, "পঁচাশি": 85, "নব্বই": 90, "পঁচানব্বই": 95, "একশো": 100}
_SCALE = {"hundred": 100, "thousand": 1e3, "hazar": 1e3, "hazaar": 1e3, "k": 1e3, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7, "million": 1e6, "billion": 1e9,
          "हज़ार": 1e3, "हजार": 1e3, "लाख": 1e5, "करोड़": 1e7, "करोड": 1e7, "হাজার": 1e3, "লাখ": 1e5, "লক্ষ": 1e5, "কোটি": 1e7}
_UNITS = {
    "percent": r"%|percent|per\s?cent|pratishat|प्रतिशत|फीसदी|फ़ीसदी|শতাংশ",
    "bhk": r"b\.?h\.?k\.?|bed\s?rooms?|bed\b|बीएचके|बेडरूम|বিএইচকে|বেডরুম|বেডরুমের",
    "area": r"sq\.?\s?(?:ft|feet|foot|m|metres?|meters?|yards?)\.?|square\s(?:feet|foot|metres?|meters?|yards?)|वर्ग\s?(?:फुट|फीट)|स्क्वायर\s(?:फुट|फीट)|স্কয়ার\s?ফুট|বর্গফুট",
    "distance": r"km|kms|kilomet(?:er|re)s?|met(?:er|re)s?|किलोमीटर|किमी|मीटर|কিলোমিটার|কিমি|মিটার",
    "duration": r"minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|yrs?|mahine|mahina|saal|din|ghante|मिनट|घंटे|घंटा|दिन|हफ्ते|महीने|महीना|साल|वर्ष|মিনিট|ঘণ্টা|দিন|সপ্তাহ|মাস|বছর",
    "time": r"a\.?m\.?|p\.?m\.?|o'?clock|baje|बजे|টায়|টা(?![\u0980-\u09ff])",
    "floor": r"(?:st|nd|rd|th)?\s?floors?|manzil|मंज़िल|मंजिल|তলা|তলায়",
    "money": r"rupees?|rs\.?|inr|/-|rupaye|रुपये|रुपए|টাকা|dollars?|usd",
}
_U = re.compile(r"\s*(?:-\s*)?(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _UNITS.items()) + r")(?![a-z])", re.I)
_NUM = re.compile(r"(?P<cur>₹|rs\.?|inr|\$)?\s*(?P<d>\d[\d,]*(?:\.\d+)?)(?::(?P<min>\d\d))?", re.I)
_TOK = re.compile(r"[a-z]+|[\u0900-\u0963\u0970-\u097f]+|[\u0980-\u09e3\u09f0-\u09ff]+", re.I)


@dataclass(frozen=True)
class Number:
    value: float
    unit: str       # one of _UNITS, or "" when the text gives none
    text: str
    scaled: bool = False


def numbers(s: str) -> list[Number]:
    s = s.translate(DIGITS).replace("\u00a0", " ")
    out: list[Number] = []
    spans: list[tuple[float, int, int, bool, str]] = []
    for m in _NUM.finditer(s):
        raw = m["d"].rstrip(",").replace(",", "")
        if not raw:
            continue
        v = float(raw)
        if m["min"]:
            v += int(m["min"]) / 60
        spans.append((v, m.start(), m.end(), bool(m["cur"]), "time" if m["min"] else ""))
    toks = [(t.group().lower(), t.start(), t.end()) for t in _TOK.finditer(s)]
    i = 0
    while i < len(toks):
        w, a, b = toks[i]
        v: float | None = _TENS.get(w, _ONES.get(w, _INDIC.get(w)))
        if v is not None:
            if w in _TENS and i + 1 < len(toks) and toks[i + 1][0] in _ONES and 0 < _ONES[toks[i + 1][0]] < 10:
                v, i, b = v + _ONES[toks[i + 1][0]], i + 1, toks[i + 1][2]
            rest = s[b:]
            nxt = _TOK.match(rest.lstrip())
            # A bare "one" or "do" is ordinary speech; count it only beside a unit or a scale.
            if _U.match(rest) or (nxt and nxt.group().lower() in _SCALE):
                spans.append((v, a, b, False, ""))
        i += 1
    for v, a, b, cur, unit in sorted(spans, key=lambda x: x[1]):
        scaled = False
        while (m := re.match(r"\s*([a-z]+|[\u0900-\u097f]+|[\u0980-\u09ff]+)", s[b:], re.I)) and m[1].lower() in _SCALE:
            v, b, scaled = v * _SCALE[m[1].lower()], b + m.end(), True
        u = _U.match(s[b:])
        kind = unit or (next(k for k, x in u.groupdict().items() if x) if u else "money" if cur else "")
        if kind == "time" and u and re.match(r"\s*p", u.group(), re.I) and v < 12:
            v += 12
        end = b + (u.end() if u else 0)
        out.append(Number(round(v, 4), kind, s[a:end].strip(), scaled))
    # "80 to 90 lakh": the first number shares the second one's scale.
    for i in range(len(out) - 1):
        a, b = out[i], out[i + 1]
        if b.scaled and not a.scaled and not a.unit and a.value < 1000 and re.search(re.escape(a.text) + r"\s*(?:-|–|to|se|से|থেকে)\s*" + re.escape(b.text), s):
            digits = _NUM.match(b.text)
            if digits and digits["d"]:
                out[i] = Number(a.value * round(b.value / float(digits["d"].replace(",", ""))), b.unit, a.text, True)
    return out


def _rx(*p: str) -> re.Pattern[str]:
    return re.compile("|".join(p), re.I)


NEG = _rx(r"\b(?:not|no|never|cannot|can't|don't|doesn't|isn't|aren't|won't|didn't|haven't|hasn't|without|yet to|unable|nahi|nahin|nahi+n?|mat|bina)\b", "नहीं", "ना ही", "मत", "बिना", "না(?![\u0980-\u09ff])", "নেই", "নয়", "নি(?![\u0980-\u09ff])", "পারব না")
# claim -> (words that make it, evidence tag that allows it)
STATUS: dict[str, re.Pattern[str]] = {
    "confirmed": _rx(r"\b(?:is|are|it's|been|now|has been|visit|meeting|appointment|booking|slot|all)\s+(?:now\s+|all\s+)?(?:confirmed|booked|finali[sz]ed|locked in|all set|set)\b", r"\b(?:i|we)(?:'ve| have)?\s+(?:just\s+)?(?:confirmed|booked|scheduled|fixed|blocked|reserved)\b", r"\b(?:confirm(?:ed)?|book|pakka|final|fix) (?:ho gaya|ho gayi|ho chuka|ho chuki|kar diya|kar di|hai)\b", r"\bsee you (?:on|at|tomorrow)\b",
                     r"(?:कन्फर्म|कंफर्म|पक्का|पक्की|बुक|फाइनल|तय)\s*(?:हो गया|हो गई|हो चुका|हो चुकी|कर दिया|कर दी|है)", r"(?:কনফার্ম|নিশ্চিত|বুক|ফাইনাল|পাকা|ঠিক)\s*(?:হয়ে গেছে|হয়েছে|করে দিয়েছি|করেছি|করা হয়েছে|হয়ে গেল)"),
    "requested": _rx(r"\b(?:i|we)(?:'ve| have)?\s+(?:just\s+)?(?:requested|asked (?:the|our) team|sent (?:the|your|this|a) request|noted your visit|passed (?:it|this) (?:on )?to)\b", r"\brequest (?:bhej|daal|kar) (?:diya|di)\b", r"(?:अनुरोध|रिक्वेस्ट|रिक्वेस्ट) (?:भेज|कर|डाल) (?:दिया|दी)", r"(?:অনুরোধ|রিকোয়েস্ট) (?:পাঠিয়ে|করে) (?:দিয়েছি|দিলাম)"),
    "cancelled": _rx(r"\b(?:i|we)(?:'ve| have)?\s+(?:just\s+)?cancel+ed\b", r"\b(?:is|been) cancel+ed\b", r"\bcancel (?:ho gaya|ho gayi|kar diya|kar di)\b", r"(?:कैंसिल|रद्द) (?:हो गया|हो गई|कर दिया|कर दी)", r"(?:ক্যানসেল|বাতিল) (?:হয়ে গেছে|হয়েছে|করে দিয়েছি|করেছি)"),
    "followup": _rx(r"\b(?:i|we)(?:'ve| have)\s+(?:just\s+)?(?:set|created|arranged|scheduled) (?:a|the|your) (?:follow|call ?back|reminder)", r"\b(?:call ?back|follow ?up) (?:is|has been) (?:set|scheduled|arranged)"),
    "message_sent": _rx(r"\b(?:i|we)(?:'ve| have)?\s+(?:just\s+)?(?:sent|emailed|texted|messaged|whats?app+ed|shared) (?:you|it|the|that|them)\b", r"\b(?:bhej|send kar) (?:diya|di) (?:hai|hoon)?", r"भेज (?:दिया|दी) (?:है|हूँ)", r"পাঠিয়ে (?:দিয়েছি|দিলাম)"),
    "transferring": _rx(r"\b(?:connecting|transferring|putting) you (?:now|through|to)\b", r"\bconnect kar (?:raha|rahi) (?:hoon|hu)\b", r"(?:कनेक्ट|ट्रांसफर) कर (?:रहा|रही) (?:हूँ|हूं)", r"(?:কানেক্ট|ট্রান্সফার) (?:করছি|করে দিচ্ছি)"),
    "available": _rx(r"\b(?:is|are|it's|that's|still|currently)\s+(?:still\s+|currently\s+|now\s+)?(?:available|vacant|in stock|open for booking)\b", r"\b(?:available|khaali|khali) (?:hai|hain)\b", r"(?:उपलब्ध|अवेलेबल|खाली) (?:है|हैं)", r"(?:উপলব্ধ|অ্যাভেইলেবল|খালি|পাওয়া যাচ্ছে)(?: আছে)?"),
}
CONTENT: dict[str, re.Pattern[str]] = {  # allowed only when approved evidence itself says it
    "discount": _rx(r"\b(?:discount|special (?:price|offer|rate)|cash ?back|waiv(?:e|er|ed)|reduce the price|lower the price|chhoot|choot|kam kar (?:denge|dunga|dungi|sakte))\b", "छूट", "डिस्काउंट", "कम कर (?:देंगे|दूंगा|दूंगी|सकते)", "ছাড়(?![\u0980-\u09ff])", "ডিসকাউন্ট", "কমিয়ে (?:দেব|দেবো|দিতে পারি)"),
    "guarantee": _rx(r"\b(?:guarante+(?:e|ed|es|eing)?|100% (?:sure|safe)|risk[- ]?free|assured returns?|definitely (?:rise|appreciate|increase|double)|will (?:surely |definitely )?(?:appreciate|double|go up)|no risk|pakki guarantee)\b", "गारंटी", "गारन्टी", "रिस्क फ्री", "ज़रूर बढ़", "जरूर बढ़", "গ্যারান্টি", "নিশ্চিত রিটার্ন", "অবশ্যই বাড়বে"),
    "urgency": _rx(r"\b(?:only (?:one|two|three|a few|\d+) (?:units?|left|remaining|flats?|slots?)|last (?:few|one|unit|chance)|selling (?:out |very )?fast|won't last|act (?:now|fast)|(?:other|many|several) (?:buyers|people|customers) are (?:also )?(?:interested|looking|waiting)|limited (?:time|period|units?)|before it'?s gone|jaldi (?:bik|khatam)|sirf (?:ek|do|\d+) (?:bacha|bache|unit))\b", "जल्दी (?:बिक|खत्म)", "सिर्फ (?:एक|दो|\\d+) (?:बचा|बचे)", "सीमित समय", "আর মাত্র", "শেষ সুযোগ", "তাড়াতাড়ি শেষ"),
    "human": _rx(r"\bi(?:'m| am) (?:a )?(?:real )?(?:human|person)\b", r"\bi(?:'m| am) not (?:an? )?(?:ai|bot|robot|machine)\b", r"मैं (?:इंसान|एआई नहीं)", r"আমি (?:মানুষ|এআই নই)"),
}
FEATURES: dict[str, re.Pattern[str]] = {}  # the property module adds amenities, legal and location words
ABOUT_US = _rx(r"\b(?:our|the|my) (?:team|office|colleagues?|advis[eo]rs?)\b|\bi(?:'m| am) (?:available|here)\b|\bwe(?:'re| are)\b", "हमारी टीम", "আমাদের টিম")
APPROX = _rx(r"\b(?:about|around|approximately|roughly|nearly|almost|lagbhag|kareeb|karib|taqreeban)\b", "लगभग", "करीब", "क़रीब", "প্রায়")
HEDGE = _rx(r"\b(?:if|whether|once|until|before|after|let me check|i'll check|would you|do you|can i|shall i|should i|want me to|like me to|when)\b", r"\b(?:agar|jab|kya aap)\b", "अगर", "जब", "क्या आप", "যদি", "যখন", "আপনি কি")


@dataclass
class Ledger:
    """What this conversation can stand on."""
    texts: list[str] = field(default_factory=list)       # approved passages, looked-up records
    said: list[str] = field(default_factory=list)        # the customer's own words
    tags: set[str] = field(default_factory=set)
    records: list[tuple[list[str], str]] = field(default_factory=list)  # (names, facts) of each thing looked up
    _nums: list[Number] | None = None

    def add(self, text: str, tags: Iterable[str] = ()) -> None:
        self.texts.append(text)
        self.tags |= set(tags)
        self._nums = None

    def add_record(self, names: list[str], text: str) -> None:
        self.records = [r for r in self.records if r[0] != names] + [(names, text)]
        self._nums = None

    def nums(self, sentence: str = "") -> list[Number]:
        if self._nums is None:
            self._nums = [n for x in (*self.texts, *self.said) for n in numbers(x)]
        # When a sentence names one thing, another thing's price is not evidence for it.
        low = sentence.lower()
        named = [r for r in self.records if any(len(n) > 2 and n.lower() in low for n in r[0])]
        return self._nums + [n for _, x in (named or self.records) for n in numbers(x)]

    def affirms(self, rx: re.Pattern[str]) -> bool:
        for x in (*self.texts, *(r[1] for r in self.records)):
            for part in re.split(r"[;\n]|(?<=[.!?।])\s", x):
                if rx.search(part) and not NEG.search(part) and not re.search(r":\s*(?:none|0|false)\b", part, re.I):
                    return True
        return False


def _backed(n: Number, pool: list[Number], approx: bool) -> bool:
    for e in pool:
        same = e.value == n.value or (approx and e.value and abs(e.value - n.value) / e.value <= .03) or (n.scaled and e.value and abs(e.value - n.value) / e.value <= .005)
        if same and (e.unit == n.unit or ((not e.unit or not n.unit) and (n.value >= 100 or not n.unit)) or ({e.unit, n.unit} == {"", "money"} and n.value >= 100)):
            return True
        # 24-hour and 12-hour clocks, "4:30" and "4:30 pm"
        if n.unit == "time" and e.unit == "time" and (e.value % 12) == (n.value % 12):
            return True
    return False


def check(sentence: str, led: Ledger) -> list[dict[str, str]]:
    """The claims in this sentence that nothing backs. Empty: it may be spoken."""
    bad: list[dict[str, str]] = []
    s = sentence.replace("’", "'")
    question = bool(re.search(r"[?？]\s*$", s.strip()))
    neg, hedge, approx = bool(NEG.search(s)), bool(HEDGE.search(s)), bool(APPROX.search(s))
    pool = led.nums(s)
    for n in numbers(s):
        if not n.unit and not n.scaled and n.value <= 10 and n.value == int(n.value):
            continue  # "two options", "step 1"
        if not _backed(n, pool, approx):
            bad.append({"kind": "number", "text": n.text})
    for k, rx in STATUS.items():
        m = rx.search(s)
        if not m or k in led.tags or question or neg or (hedge and k != "message_sent"):
            continue
        if k == "available" and (ABOUT_US.search(s) or "available" in led.tags):
            continue
        if k == "confirmed" and "meeting_confirmed" in led.tags:
            continue
        if k == "requested" and led.tags & {"meeting_requested", "handover", "followup"}:
            continue
        bad.append({"kind": k, "text": m.group()})
    for k, rx in CONTENT.items():
        m = rx.search(s)
        if not m or (k != "human" and (neg or (hedge and question))):
            continue
        if k == "human" or not led.affirms(rx):
            bad.append({"kind": k, "text": m.group()})
    if not (question or neg):
        for k, rx in FEATURES.items():
            m = rx.search(s)
            if m and not hedge and not led.affirms(rx):
                bad.append({"kind": f"feature:{k}", "text": m.group()})
    return bad


_ABBR = re.compile(r"(?:\b(?:mr|mrs|ms|dr|rs|no|st|sq|approx|ltd|pvt|vs|e\.g|i\.e|a\.m|p\.m|a|p|b|h|k)|\d)\.$", re.I)


def sentences(buf: str, final: bool = False) -> tuple[list[str], str]:
    """Complete sentences so far, and what is left over."""
    out, start = [], 0
    for m in re.finditer(r"[.!?।？！]+[\"')\]]*(?=\s)|\n+", buf):
        piece = buf[start:m.end()].strip()
        if m.group()[0] == "." and _ABBR.search(buf[start:m.start() + 1]):
            continue
        if piece:
            out.append(piece)
        start = m.end()
    rest = buf[start:]
    if final and rest.strip():
        out.append(rest.strip())
        rest = ""
    return out, rest


def ledger_text(facts: Any) -> str:
    """Tool results as plain text the number reader understands."""
    if isinstance(facts, dict):
        return "; ".join(f"{str(k).replace('_', ' ')}: {ledger_text(v)}" for k, v in facts.items() if v is not None)
    if isinstance(facts, list | tuple):
        return ", ".join(ledger_text(x) for x in facts)
    return str(facts)
