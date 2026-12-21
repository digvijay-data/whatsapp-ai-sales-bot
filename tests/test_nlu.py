import pytest

from wabot.nlu import NLU, detect_lang, extract_items, normalize, parse_quantity


@pytest.fixture(scope="module")
def nlu(business):
    return NLU(business)


@pytest.mark.parametrize("text, expected", [
    ("1 kg kaju katli", {"KK01": 1.0}),
    ("aadha kilo gulab jamun aur 10 samose", {"GL01": 0.5, "SM01": 10.0}),
    ("paav kilo peda", {"MP01": 0.25}),
    ("1.5 kg rasgulla", {"RG01": 1.5}),
    ("do kilo rusk bhej do", {"RU01": 2.0}),
    ("750 gm kaju barfi", {"KK01": 0.75}),
    ("2 gift box", {"GB01": 2.0}),
    ("1kg motichur ladoo + 500g aloo bhujiya", {"ML01": 1.0, "AL01": 0.5}),
])
def test_extract_items(nlu, text, expected):
    assert {i.sku: i.qty for i in extract_items(text, nlu.matcher)} == expected


def test_quantity_without_unit_defaults(business):
    qty, explicit = parse_quantity("kaju katli", business.by_sku["KK01"])
    assert (qty, explicit) == (0.5, False)
    qty, explicit = parse_quantity("12 rasgulla", business.by_sku["RG01"])
    assert explicit and qty == 0.5  # about 50 g a piece, rounded to 250 g steps


def test_fuzzy_product_names(nlu):
    assert [i.sku for i in extract_items("1 kg rasgula", nlu.matcher)] == ["RG01"]
    assert [i.sku for i in extract_items("gulab jamoon 1kg", nlu.matcher)] == ["GL01"]
    assert extract_items("hello how are you", nlu.matcher) == []


def test_language_detection():
    assert detect_lang("mujhe kaju katli chahiye") == "hi"
    assert detect_lang("I want kaju katli") == "en"
    assert detect_lang("मुझे मिठाई चाहिए") == "hi"


def test_normalize_keeps_decimals():
    assert normalize("1.5 KG Kaju!!  ok.") == "1.5 kg kaju ok"


@pytest.mark.parametrize("text, intent", [
    ("hi", "greeting"),
    ("menu bhejo", "menu"),
    ("kaju katli ka rate kya hai", "price_query"),
    ("2 kg rasgulla chahiye", "order"),
    ("where is my order", "order_status"),
    ("cancel AS1004", "cancel_order"),
    ("cod available hai kya", "faq"),
    ("talk to human", "human"),
    ("wedding ke liye 50 kg mithai", "bulk_order"),
    ("mithai kharab nikli", "complaint"),
    ("thank you", "thanks"),
])
def test_intents(nlu, text, intent):
    assert nlu.parse(text).intent == intent


def test_order_code_and_pincode(nlu):
    r = nlu.parse("status of as-1042")
    assert r.order_code == "AS1042" and r.intent == "order_status"
    assert nlu.parse("my pincode is 226010").pincode == "226010"
