"""What each country's workspace starts with for telling callers, asking consent and following up.

These are starting points for the client's own lawyer to confirm, not legal advice: docs/COMPLIANCE_CHECKLIST.md."""
from __future__ import annotations

import re
from datetime import time
from typing import Any

import phonenumbers

from ..platform.errors import Problem

SMS_COUNTRIES = ("US", "AU")  # the only places V1 may fall back to SMS
AI = {"en": "I'm an AI assistant", "hi": "मैं एक AI असिस्टेंट हूँ", "hinglish": "Main ek AI assistant hoon", "bn": "আমি একজন AI সহকারী"}
NOTES = {"en": "and this call is written down so the team can help you.", "hi": "और आपकी मदद के लिए यह बातचीत लिखी जाती है।", "hinglish": "aur aapki madad ke liye yeh baat-cheet likhi jaati hai.", "bn": "এবং আপনাকে সাহায্য করার জন্য এই কথা লিখে রাখা হয়।"}
OBJECT = {"en": "Tell me if you don't want that.", "hi": "अगर आप यह नहीं चाहते, तो बता दीजिए।", "hinglish": "Agar aap yeh nahi chahte to bata dijiye.", "bn": "আপনি না চাইলে বলবেন।"}
# recording: never without a yes on the call. ask_transcription: say plainly that the caller may refuse.
COUNTRY = {"IN": {"disclose_ai": True, "disclose_transcript": True, "ask_transcription": True, "laws": "DPDP Act 2023 and Rules; TRAI commercial-communication rules (inbound only in V1)"},
           "US": {"disclose_ai": True, "disclose_transcript": True, "ask_transcription": True, "laws": "Federal and state recording laws (some need everyone's consent); TCPA and CAN-SPAM for follow-up"},
           "AE": {"disclose_ai": True, "disclose_transcript": True, "ask_transcription": True, "laws": "Federal Decree-Law 45 of 2021 (PDPL); telephone-marketing rules; RERA Dubai advertising rules"},
           "GB": {"disclose_ai": True, "disclose_transcript": True, "ask_transcription": True, "laws": "UK GDPR, Data Protection Act 2018, PECR"},
           "AU": {"disclose_ai": True, "disclose_transcript": True, "ask_transcription": True, "laws": "Privacy Act 1988, Spam Act 2003, state listening-device laws"}}
COMPLIANCE = ("disclose_ai", "disclose_transcript", "ask_transcription")
FOLLOW_UP = {"enabled": True, "max_attempts": 3, "gap_hours": 24, "from": "10:00", "to": "19:00", "sms_fallback": True, "reminder_hours": 24}


def compliance(w: dict[str, Any]) -> dict[str, Any]:
    c = COUNTRY[w["country"]]
    return {**c, **{k: v for k, v in ((w.get("settings") or {}).get("compliance") or {}).items() if v is not None}}


def follow_up(w: dict[str, Any]) -> dict[str, Any]:
    f = {**FOLLOW_UP, **((w.get("settings") or {}).get("follow_up") or {})}
    f["sms_fallback"] = bool(f["sms_fallback"]) and w["country"] in SMS_COUNTRIES
    return f


def disclosure(w: dict[str, Any], lang: str) -> str:
    """Said before anything else on a call. A workspace may word it itself, per language."""
    c = compliance(w)
    if own := (c.get("text") or {}).get(lang):
        return str(own).strip()
    lang = lang if lang in AI else "en"
    parts = [AI[lang] if c["disclose_ai"] else "", NOTES[lang] if c["disclose_transcript"] else "", OBJECT[lang] if c["disclose_transcript"] and c["ask_transcription"] else ""]
    if parts[0] and not parts[1]:
        parts[0] += "." if lang in ("en", "hinglish") else "।"
    if not parts[0] and parts[1]:
        parts[1] = {"en": "This call is written down so the team can help you."}.get(lang, re.sub(r"^(?:और|aur|এবং) ", "", parts[1]))
    return " ".join(p for p in parts if p)


def sms_ok(number: str) -> bool:
    try:
        return phonenumbers.region_code_for_number(phonenumbers.parse(number)) in SMS_COUNTRIES
    except phonenumbers.NumberParseException:
        return False


def check(s: dict[str, Any]) -> None:
    """Workspace settings that carry rules."""
    if (c := s.get("compliance")) is not None:
        if not isinstance(c, dict) or set(c) - {*COMPLIANCE, "text", "reviewed_by", "reviewed_on"} or any(k in c and not isinstance(c[k], bool) for k in COMPLIANCE) or not isinstance(c.get("text", {}), dict):
            raise Problem(422, "The disclosure settings are not valid")
        if c.get("disclose_ai") is False:
            raise Problem(422, "Callers must be told they are speaking with an AI assistant")
    if (f := s.get("follow_up")) is not None:
        try:
            ok = isinstance(f, dict) and not set(f) - set(FOLLOW_UP) and 1 <= int(f.get("max_attempts", 3)) <= 5 and 4 <= float(f.get("gap_hours", 24)) <= 168 and 1 <= float(f.get("reminder_hours", 24)) <= 72 \
                and time(8) <= time.fromisoformat(f.get("from", "10:00")) < time.fromisoformat(f.get("to", "19:00")) <= time(21)
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise Problem(422, "Follow-up: 1 to 5 attempts, 4 to 168 hours apart, between 08:00 and 21:00")
