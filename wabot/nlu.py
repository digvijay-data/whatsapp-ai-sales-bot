"""Understanding customer messages: intent, products, quantities, pincode, order number, language.

Works offline (rules + a small TF-IDF/logistic-regression model trained on seed utterances).
In live mode with an API key, messages the local model is unsure about go to Claude (see llm.py).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from .business import Business, Product

TRAIN_FILE = Path(__file__).resolve().parent / "data" / "intents_train.yaml"

INTENTS = (
    "greeting", "menu", "price_query", "order", "view_cart", "checkout", "clear_cart", "order_status",
    "cancel_order", "faq", "human", "bulk_order", "complaint", "thanks",
)

# Words that only show up in Romanised Hindi. Used to answer in the customer's own register.
HINGLISH_MARKERS = {
    "hai", "hain", "kya", "kitne", "kitna", "kitni", "chahiye", "mujhe", "karo", "kardo", "bhejo", "bhej", "dikhao",
    "nahi", "nahin", "aur", "kahan", "kab", "bhaiya", "bhai", "haan", "theek", "thik", "karna", "mera", "meri", "aapke",
    "aap", "kaise", "milta", "milegi", "chalegi", "batao", "wala", "wali", "abhi", "kal", "aaj", "dena", "lena", "hoga",
    "dhanyavaad", "shukriya", "aayega", "kidhar", "kyun", "accha", "acha", "ji", "daal", "dijiye", "kijiye", "bas",
}

PRICE_WORDS = {"price", "rate", "cost", "kitne", "kitna", "bhav", "daam", "dam", "mrp", "rupees", "rs", "how much", "kya rate"}
INFO_WORDS = {
    "din", "days", "shelf", "fresh", "chalegi", "chalega", "last", "store", "fridge", "allergen", "nuts", "nut", "gluten",
    "egg", "eggless", "ghee", "sugar", "ingredients", "contain", "contains", "jain", "colour", "color", "expiry",
}

NUMBER_WORDS = {
    "ek": 1, "one": 1, "do": 2, "two": 2, "teen": 3, "three": 3, "char": 4, "chaar": 4, "four": 4, "paanch": 5, "panch": 5,
    "five": 5, "chhe": 6, "six": 6, "saat": 7, "seven": 7, "aath": 8, "eight": 8, "nau": 9, "nine": 9, "das": 10, "ten": 10,
    "bees": 20, "twenty": 20, "pachas": 50, "fifty": 50, "sau": 100, "hundred": 100,
}
FRACTION_WORDS = {"aadha": 0.5, "adha": 0.5, "half": 0.5, "paav": 0.25, "pav": 0.25, "pao": 0.25, "quarter": 0.25,
                  "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5}

KG_UNITS = r"(?:kg|kgs|kilo|kilos|kilogram|kilograms|kilo gram)"
G_UNITS = r"(?:g|gm|gms|gram|grams|gr)"
PC_UNITS = r"(?:pc|pcs|piece|pieces|nos|box|boxes|dabba|dabbe|packet|packets|pkt|plate)"

RE_PINCODE = re.compile(r"(?<!\d)(2\d{5})(?!\d)")
RE_ORDER_CODE = re.compile(r"\b(as\s?-?\d{4})\b", re.I)
RE_SPLIT = re.compile(r"\s+(?:aur|and|n|or|tatha|plus)\s+|[,;+&\n]")


@dataclass
class Item:
    sku: str
    qty: float
    explicit: bool  # the customer typed a quantity


@dataclass
class NLUResult:
    text: str
    intent: str
    confidence: float
    lang: str = "en"
    items: list[Item] = field(default_factory=list)
    pincode: str | None = None
    order_code: str | None = None
    source: str = "ml"

    @property
    def skus(self) -> list[str]:
        return [i.sku for i in self.items]


def normalize(text: str) -> str:
    t = text.lower().strip()
    t = t.replace("₹", " rs ").replace("’", "'")
    t = re.sub(r"(\d)\s*(kg|kgs|kilo|g|gm|gms|gram|grams|pc|pcs)\b", r"\1 \2", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)  # drop full stops but keep decimals like 1.5
    t = re.sub(r"[!?]+", " ", t)
    t = re.sub(r"(.)\1{2,}", r"\1\1", t)  # "hiiiii" -> "hii"
    return re.sub(r"\s+", " ", t).strip()


def detect_lang(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    words = set(normalize(text).split())
    return "hi" if words & HINGLISH_MARKERS else "en"


ENGLISH_MARKERS = {"the", "is", "are", "i", "you", "my", "me", "please", "want", "do", "does", "what", "how", "can", "where",
                   "when", "your", "have", "need", "would", "like", "much", "order", "thanks", "thank"}


def is_english(text: str) -> bool:
    """True for messages clearly written in English (used to switch the reply language back from Hinglish)."""
    words = normalize(text).split()
    return detect_lang(text) == "en" and len(set(words) & ENGLISH_MARKERS) >= 1


# --------------------------------------------------------------------------- products & quantities


class ProductMatcher:
    def __init__(self, products: list[Product]):
        self.aliases: list[tuple[str, Product]] = sorted(
            ((a, p) for p in products for a in (*p.aliases, p.name.lower())),
            key=lambda ap: -len(ap[0]),
        )

    def find(self, text: str) -> list[tuple[int, Product]]:
        """Return (token_position, product) for each product mentioned, longest alias first."""
        tokens = normalize(text).split()
        used: set[int] = set()
        found: list[tuple[int, Product]] = []
        for alias, product in self.aliases:
            n = len(alias.split())
            for i in range(len(tokens) - n + 1):
                if used & set(range(i, i + n)):
                    continue
                window = " ".join(tokens[i:i + n])
                if len(window) < 3 or (n == 1 and len(alias) < 4 and window != alias):
                    continue
                score = 100 if window == alias else fuzz.ratio(window, alias)
                threshold = 86 if len(alias) >= 8 else 92
                if score >= threshold:
                    if all(p.sku != product.sku for _, p in found):
                        found.append((i, product))
                    used |= set(range(i, i + n))
        return sorted(found, key=lambda x: x[0])


def _round_kg(qty: float) -> float:
    return max(0.25, round(qty * 4) / 4)


def parse_quantity(segment: str, product: Product) -> tuple[float, bool]:
    s = normalize(segment)
    for word, frac in FRACTION_WORDS.items():
        if re.search(rf"\b{word}\b", s):
            return (frac if product.unit == "kg" else max(1, math.ceil(frac))), True
    m = re.search(rf"(\d+(?:\.\d+)?)\s*{KG_UNITS}\b", s)
    if m:
        q = float(m.group(1))
        return (_round_kg(q) if product.unit == "kg" else max(1, round(q))), True
    m = re.search(rf"(\d+)\s*{G_UNITS}\b", s)
    if m:
        grams = float(m.group(1))
        return (_round_kg(grams / 1000) if product.unit == "kg" else 1), True
    for word, value in NUMBER_WORDS.items():  # "do kilo", "teen kg"
        if re.search(rf"\b{word}\s+{KG_UNITS}\b", s):
            return (_round_kg(value) if product.unit == "kg" else float(value)), True
    m = re.search(rf"(\d+)\s*{PC_UNITS}?\b", s)
    num = float(m.group(1)) if m else None
    if num is None:
        for word, value in NUMBER_WORDS.items():
            if re.search(rf"\b{word}\b", s) and not (word == "do" and re.search(r"\b(bhej|de|kar|daal|dal|book|dikha) do\b", s)):
                num = float(value)
                break
    if num is None or num <= 0:
        return product.default_qty(), False
    if product.unit == "pc":
        return float(min(int(num), 500)), True
    # Bare number for a product sold by weight
    if num <= 5:
        return _round_kg(num), True
    if num >= 100:
        return _round_kg(num / 1000), True
    return _round_kg(num * 0.05), True  # "12 rasgulla" -> about 50 g a piece


def extract_items(text: str, matcher: ProductMatcher) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for segment in RE_SPLIT.split(text):
        for _, product in matcher.find(segment):
            if product.sku in seen:
                continue
            seen.add(product.sku)
            qty, explicit = parse_quantity(segment, product)
            items.append(Item(product.sku, qty, explicit))
    return items


# --------------------------------------------------------------------------- intent model


def load_training() -> tuple[list[str], list[str]]:
    data = yaml.safe_load(TRAIN_FILE.read_text(encoding="utf-8"))
    xs, ys = [], []
    for intent, examples in data.items():
        for ex in examples:
            xs.append(normalize(str(ex)))
            ys.append(intent)
    return xs, ys


@lru_cache
def intent_model() -> Pipeline:
    xs, ys = load_training()
    features = FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, token_pattern=r"[^\s]+")),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True)),
    ])
    model = Pipeline([("features", features), ("clf", LogisticRegression(alpha=0.05, max_iter=3000))])
    model.fit(xs, ys)
    return model


def classify_intent(text: str) -> tuple[str, float]:
    model = intent_model()
    probs = model.predict_proba([normalize(text)])[0]
    best = int(probs.argmax())
    return str(model.classes_[best]), float(probs[best])


def _has_any(text: str, words: set[str]) -> bool:
    t = f" {normalize(text)} "
    return any(f" {w} " in t for w in words)


class NLU:
    def __init__(self, business: Business):
        self.business = business
        self.matcher = ProductMatcher(business.products)

    def parse(self, text: str) -> NLUResult:
        lang = detect_lang(text)
        items = extract_items(text, self.matcher)
        pincode = (m.group(1) if (m := RE_PINCODE.search(text)) else None)
        code = (re.sub(r"[\s-]", "", m.group(1)).upper() if (m := RE_ORDER_CODE.search(text)) else None)
        intent, conf = classify_intent(text)
        source = "ml"
        norm = normalize(text)

        # High-precision rules on top of the model
        if code:
            intent, conf, source = ("cancel_order" if "cancel" in norm or "radd" in norm else "order_status"), 0.99, "rules"
        elif items and intent not in {"complaint", "bulk_order", "cancel_order"}:
            explicit = any(i.explicit for i in items)
            if _has_any(text, INFO_WORDS) and not explicit:
                intent, conf, source = "faq", max(conf, 0.9), "rules"
            elif _has_any(text, PRICE_WORDS) or re.search(r"\b(charge|charges)\b", norm):
                intent, conf, source = "price_query", max(conf, 0.9), "rules"
            elif explicit or intent == "order":
                intent, conf, source = "order", max(conf, 0.9), "rules"
            elif intent != "faq":
                intent, conf, source = "price_query", max(conf, 0.85), "rules"  # "gulab jamun" -> show the product
        elif pincode and len(norm) <= 8:
            intent, conf, source = "faq", 0.95, "rules"  # "226010" alone = "do you deliver here?"
        return NLUResult(text=text, intent=intent, confidence=conf, lang=lang, items=items,
                         pincode=pincode, order_code=code, source=source)
