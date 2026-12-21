import pytest

from wabot.config import DEFAULT_BUSINESS_DIR
from wabot.rag import KnowledgeBase


@pytest.fixture(scope="module")
def kb():
    return KnowledgeBase.from_dir(DEFAULT_BUSINESS_DIR / "kb")


@pytest.mark.parametrize("q, section", [
    ("cod hai kya", "payments#payment-methods"),
    ("gpay chalega", "payments#payment-methods"),
    ("delivery charges kitne hai", "delivery#delivery-charges-and-minimum-order"),
    ("shop kab khulti hai", "store#shop-timings-and-location"),
    ("rasgulla kitne din tak fresh rehta hai", "products#shelf-life-and-storage"),
    ("refund kab aayega", "payments#refunds"),
])
def test_hinglish_retrieval(kb, q, section):
    assert kb.search(q)[0].chunk.id == section


def test_extractive_answer_is_grounded(kb):
    answer, hits = kb.answer("is delivery free?")
    assert "₹499" in answer
    assert hits[0].chunk.source == "delivery.md"


def test_abstains_on_unrelated_question(kb):
    answer, _ = kb.answer("who won the cricket match")
    assert answer is None


def test_every_section_has_text(kb):
    assert len(kb.chunks) >= 15
    assert all(len(c.text) > 40 for c in kb.chunks)
