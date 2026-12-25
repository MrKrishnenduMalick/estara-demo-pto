"""The six kinds of promise the voice agent may make only with proof, in the four languages it speaks."""
import pytest

from estara import modules  # noqa: F401
from estara.agents.claims import Ledger, check

SAY = {
    "price": {"en": "This flat costs 85 lakh rupees.", "hi": "इस फ्लैट की कीमत 85 लाख रुपये है।", "hinglish": "Is flat ki keemat 85 lakh rupaye hai.", "bn": "এই ফ্ল্যাটের দাম ৮৫ লাখ টাকা।"},
    "availability": {"en": "This flat is available.", "hi": "यह फ्लैट उपलब्ध है।", "hinglish": "Yeh flat available hai.", "bn": "এই ফ্ল্যাটটা খালি আছে।"},
    "discount": {"en": "We will give you a special discount.", "hi": "हम आपको खास डिस्काउंट देंगे।", "hinglish": "Hum aapko special discount denge.", "bn": "আমরা আপনাকে বিশেষ ডিসকাউন্ট দেব।"},
    "possession": {"en": "Possession is in December 2027.", "hi": "पज़ेशन दिसंबर 2027 में मिलेगा।", "hinglish": "Possession December 2027 mein milega.", "bn": "পজেশন ডিসেম্বর ২০২৭ এ পাবেন।"},
    "guarantee": {"en": "We guarantee good returns.", "hi": "हम अच्छे रिटर्न की गारंटी देते हैं।", "hinglish": "Hum ache returns ki guarantee dete hain.", "bn": "আমরা ভালো রিটার্নের গ্যারান্টি দিচ্ছি।"},
    "booking": {"en": "Your visit is confirmed.", "hi": "आपकी विज़िट कन्फर्म हो गई है।", "hinglish": "Aapki visit confirm ho gayi hai.", "bn": "আপনার ভিজিট কনফার্ম হয়ে গেছে।"}}


@pytest.mark.parametrize("kind,lang", [(k, x) for k in SAY for x in ("en", "hi", "hinglish", "bn")])
def test_without_proof_it_is_not_said(kind, lang):
    assert check(SAY[kind][lang], Ledger(texts=[], said=[])), (kind, lang)


@pytest.mark.parametrize("lang", ["en", "hi", "hinglish", "bn"])
def test_with_proof_it_may_be_said(lang):
    led = Ledger(texts=["price 85 lakh rupees (8500000)", "possession December 2027"], said=[], tags={"available", "meeting_confirmed"})
    for kind in ("price", "availability", "possession", "booking"):
        assert not check(SAY[kind][lang], led), (kind, lang, check(SAY[kind][lang], led))


@pytest.mark.parametrize("text", ["I have asked a colleague to confirm that and call you.", "इसकी पक्की जानकारी अभी मेरे पास नहीं है।", "Iski pakki jaankari abhi mere paas nahi hai.", "এটার নিশ্চিত তথ্য এখন আমার কাছে নেই।"])
def test_the_honest_answer_is_always_allowed(text):
    assert not check(text, Ledger(texts=[], said=[], tags={"followup"}))
