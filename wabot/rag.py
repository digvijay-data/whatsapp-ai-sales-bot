"""FAQ retrieval over the business knowledge base (markdown files, one section per answer).

BM25 with a Hinglish synonym map, so "cod chalega?" finds the payments section. The top sections are
either returned as an extractive answer (demo mode) or given to Claude as grounding (llm.py).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .nlu import normalize

STOPWORDS = {
    "a", "an", "the", "is", "are", "am", "do", "does", "you", "your", "i", "me", "my", "we", "to", "of", "in", "on", "for",
    "and", "or", "it", "can", "be", "what", "how", "will", "with", "at", "this", "that", "there", "any", "have", "has",
    "hai", "hain", "kya", "ka", "ki", "ke", "ko", "se", "mein", "aap", "aapke", "ho", "hota", "hoti", "koi", "kuch",
    "bhi", "toh", "ji", "bhaiya", "please", "pls", "plz", "sir", "madam", "batao", "bataiye", "about", "tell",
    "chalega", "chalegi", "chalta", "karte", "karti", "milta", "milti", "milega", "milegi",
}

# Hinglish / colloquial word -> knowledge-base vocabulary
SYNONYMS = {
    "cod": "cash delivery", "cash": "cash delivery", "gpay": "upi google pay", "phonepe": "upi phonepe", "paytm": "upi paytm",
    "paisa": "payment", "pay": "payment", "payment": "payment upi", "card": "card payment", "online": "upi payment",
    "deliver": "delivery", "delivery": "delivery deliver", "bhejoge": "delivery", "bhejte": "delivery", "pahuch": "delivery",
    "charge": "charges", "charges": "delivery charges", "fee": "charges", "shipping": "delivery charges courier",
    "free": "free delivery", "minimum": "minimum order", "min": "minimum order",
    "khulti": "open timings", "khula": "open timings", "khulta": "open timings", "band": "open timings", "timing": "timings open",
    "time": "timings", "sunday": "sundays open", "kahan": "location shop", "address": "location shop", "location": "location shop",
    "din": "days shelf life", "kharab": "fresh shelf life damaged",
    "fridge": "fridge storage", "expiry": "shelf life", "fresh": "fresh shelf life", "last": "shelf life days",
    "ghee": "desi ghee", "oil": "oil fried", "tel": "oil fried", "anda": "eggless", "egg": "eggless vegetarian", "veg": "vegetarian",
    "colour": "artificial colours", "color": "artificial colours", "rang": "artificial colours",
    "nuts": "allergens cashew almond", "nut": "allergens cashew almond", "allergy": "allergens", "gluten": "allergens wheat gluten",
    "sugar": "sugar-free sugar", "sugarfree": "sugar-free", "diabetic": "sugar-free diabetics", "diabetes": "sugar-free diabetics",
    "jain": "jain onion-garlic", "pyaz": "onion-garlic", "lehsun": "onion-garlic",
    "refund": "refunds refund", "wapas": "refund", "return": "refund damaged", "cancel": "cancel order",
    "pickup": "pickup shop", "pick": "pickup shop", "khud": "pickup", "lene": "pickup",
    "outstation": "outside lucknow courier", "bahar": "outside lucknow courier", "courier": "courier outstation", "ship": "courier outside",
    "slot": "slots delivery time", "jaldi": "same evening slot", "same": "same evening", "today": "today slot", "aaj": "today",
    "festival": "festival diwali", "diwali": "festival diwali", "holi": "festival holi", "rakhi": "raksha bandhan festival",
    "gujiya": "gujiya festival", "track": "tracking status", "status": "tracking status", "damaged": "damaged wrong",
    "tuta": "damaged", "toota": "damaged", "wrong": "wrong items", "galat": "wrong items",
}


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9\-]+", normalize(text)) if t not in STOPWORDS and len(t) > 1]


def _stem(token: str) -> str:
    for suffix in ("ing", "es", "s"):
        if len(token) > 4 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def expand(tokens: list[str]) -> list[str]:
    out = list(tokens)
    for t in tokens:
        if t in SYNONYMS:
            out.extend(SYNONYMS[t].split())
    return out


@dataclass(frozen=True)
class Chunk:
    id: str  # "delivery#delivery-charges-and-minimum-order"
    title: str
    text: str
    source: str


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load_chunks(kb_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(Path(kb_dir).glob("*.md")):
        title, buf = None, []
        for line in path.read_text(encoding="utf-8").splitlines() + ["## __end__"]:
            if line.startswith("## "):
                if title and buf:
                    chunks.append(Chunk(f"{path.stem}#{slugify(title)}", title, " ".join(buf).strip(), path.name))
                title, buf = line[3:].strip(), []
            elif title and line.strip():
                buf.append(line.strip())
    return chunks


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.6):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [[_stem(t) for t in tokenize(f"{c.title} {c.title} {c.text}")] for c in chunks]
        self.tf = [Counter(d) for d in self.docs]
        self.avgdl = sum(len(d) for d in self.docs) / max(1, len(self.docs))
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    @classmethod
    def from_dir(cls, kb_dir: Path) -> KnowledgeBase:
        return cls(load_chunks(kb_dir))

    def search(self, query: str, k: int = 3) -> list[Hit]:
        q = [_stem(t) for t in expand(tokenize(query))]
        scores = []
        for i, tf in enumerate(self.tf):
            dl = len(self.docs[i])
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            scores.append(s)
        ranked = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
        return [Hit(self.chunks[i], round(scores[i], 3)) for i in ranked if scores[i] > 0]

    def answer(self, query: str, min_score: float = 2.5, max_sentences: int = 2) -> tuple[str | None, list[Hit]]:
        """Extractive answer: the sentences of the best section that overlap the question most."""
        hits = self.search(query)
        if not hits or hits[0].score < min_score:
            return None, hits
        best = hits[0].chunk
        q = {_stem(t) for t in expand(tokenize(query))}
        sentences = re.split(r"(?<=[.!?])\s+", best.text)
        scored = sorted(
            range(len(sentences)),
            key=lambda i: (-len(q & {_stem(t) for t in tokenize(sentences[i])}), i),
        )[:max_sentences]
        return " ".join(sentences[i] for i in sorted(scored)), hits
