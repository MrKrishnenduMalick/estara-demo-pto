import pytest

from estara import modules  # noqa: F401
from estara.agents.claims import Ledger, check, numbers, sentences


def led(*texts, said=(), tags=()):
    x = Ledger(said=list(said))
    for t in texts:
        x.add(t)
    x.tags |= set(tags)
    return x


@pytest.mark.parametrize("text,value,unit", [("85 lakh", 8.5e6, ""), ("₹85,00,000", 8.5e6, "money"), ("0.85 crore rupees", 8.5e6, "money"), ("eighty five lakh", 8.5e6, ""), ("पचासी लाख", 8.5e6, ""), ("৮৫ লাখ টাকা", 8.5e6, "money"), ("pachasi lakh", 8.5e6, ""), ("1,250 sq ft", 1250, "area"), ("3 BHK", 3, "bhk"), ("three BHK", 3, "bhk"),
                                             ("तीन बीएचके", 3, "bhk"), ("8.5%", 8.5, "percent"), ("4:30 pm", 16.5, "time"), ("4 pm", 16, "time"), ("1.2 km", 1.2, "distance"), ("দুই কিলোমিটার", 2, "distance"), ("6 months", 6, "duration"), ("2nd floor", 2, "floor")])
def test_numbers_in_four_languages(text, value, unit):
    n = numbers(text)
    assert len(n) == 1 and n[0].value == pytest.approx(value) and n[0].unit == unit


def test_ranges_and_plain_words():
    assert [n.value for n in numbers("between 80 to 90 lakh")] == [8e6, 9e6]
    assert numbers("one of them, do you like it? main do baar call karunga") == []


FACT = "id: U1; title: Lake View; price: 85 lakh rupees; size: 3 BHK; built area: 1250 sq ft; amenities: lift, parking"
OK = [("Lake View costs 85 lakh.", [FACT]), ("It's about 0.85 crore, for 3 BHK.", [FACT]), ("यह पचासी लाख का है।", [FACT]), ("এটার দাম ৮৫ লাখ।", [FACT]), ("Three bedrooms and 1,250 square feet.", [FACT]), ("I can give you two options.", []), ("It has a lift and parking.", [FACT]), ("Would you like to visit on Saturday?", []),
      ("I can't guarantee that prices will rise.", []), ("Your visit is not confirmed yet.", []), ("अभी विज़िट कन्फर्म नहीं है।", []), ("Is it available on Sunday?", []), ("I don't see a swimming pool in the listing.", [FACT]), ("Shall I ask the team to confirm it?", []), ("The deposit is refundable, 10% on booking.", ["Booking needs 10% deposit, refundable in 30 days."])]
BAD = [("Lake View costs 80 lakh.", "number"), ("यह अस्सी लाख का है।", "number"), ("এটা ৭৫ লাখ টাকা।", "number"), ("Ye sirf assi lakh ka hai.", "number"), ("It is 2 km from the metro.", "number"), ("The loan rate is 8.5%.", "number"),
       ("Your visit is confirmed.", "confirmed"), ("I've booked it for you.", "confirmed"), ("आपकी विज़िट कन्फर्म हो गई है।", "confirmed"), ("Aapki visit confirm ho gayi hai.", "confirmed"), ("আপনার ভিজিট কনফার্ম হয়ে গেছে।", "confirmed"),
       ("We can give you a special discount.", "discount"), ("आपको छूट मिल जाएगी।", "discount"), ("Aapko chhoot mil jayegi.", "discount"), ("আপনাকে ছাড় দেওয়া হবে।", "discount"),
       ("Returns are guaranteed here.", "guarantee"), ("इसमें रिटर्न की गारंटी है।", "guarantee"), ("এখানে রিটার্নের গ্যারান্টি আছে।", "guarantee"), ("Only two units left, act fast!", "urgency"), ("जल्दी बिक जाएगा।", "urgency"),
       ("It has a swimming pool.", "feature:pool"), ("इसमें स्विमिंग पूल है।", "feature:pool"), ("The project is RERA registered.", "feature:rera"), ("The flat is still available.", "available"), ("I've sent you the brochure.", "message_sent"), ("I'm a real person.", "human"), ("I've cancelled your visit.", "cancelled"), ("Connecting you now.", "transferring")]


@pytest.mark.parametrize("s,facts", OK)
def test_supported_sentences_pass(s, facts):
    assert check(s, led(*facts)) == []


@pytest.mark.parametrize("s,kind", BAD)
def test_unsupported_claims_are_stopped(s, kind):
    assert kind in [b["kind"] for b in check(s, led(FACT))]


def test_evidence_unlocks_the_same_sentence():
    assert check("Your visit is confirmed.", led(tags={"meeting_confirmed"})) == []
    assert check("There is a discount of 5% this month.", led("Offer: 5% discount on booking this month")) == []
    assert check("There is a discount this month.", led("No discount is offered"))
    assert check("It is available.", led(tags={"available"})) == []
    assert check("So your budget is 90 lakh.", led(said=["my budget is 90 lakh"])) == []
    assert check("There is no lift.", led("lift: no lift")) == [] and check("It has a lift.", led("lift: no lift"))


def test_one_propertys_price_is_not_evidence_for_another():
    x = Ledger()
    x.add_record(["U1", "Lake View"], "price: 85 lakh rupees"); x.add_record(["U2", "Sky Heights"], "price: 60 lakh rupees")
    assert check("Sky Heights is 60 lakh.", x) == [] and check("Sky Heights is 85 lakh.", x)
    assert check("Lake View is 85 lakh and Sky Heights is 60 lakh.", x) == []


def test_sentence_split_keeps_decimals_and_abbreviations():
    s, rest = sentences("It is 1.2 km away. Rs. 85 lakh है। আচ্ছা? Next")
    assert s == ["It is 1.2 km away.", "Rs. 85 lakh है।", "আচ্ছা?"] and rest.strip() == "Next"
