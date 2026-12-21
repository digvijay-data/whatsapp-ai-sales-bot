from types import SimpleNamespace

from wabot.engine import BotEngine
from wabot.llm import ClaudeHelper, LLMItem, LLMUnderstanding
from wabot.rag import KnowledgeBase


class FakeMessages:
    def __init__(self, text="", parsed=None, fail=False):
        self.text, self.parsed, self.fail, self.calls = text, parsed, fail, []

    def create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("network down")
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=self.text)])

    def parse(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("network down")
        return SimpleNamespace(stop_reason="end_turn", parsed_output=self.parsed)


def helper(business, messages):
    h = ClaudeHelper.__new__(ClaudeHelper)
    h.client, h.model, h.effort, h.business = SimpleNamespace(messages=messages), "claude-opus-5-5", "low", business
    h._nlu_system, h._faq_system = "nlu", "faq"
    return h


def test_faq_answer_uses_retrieved_context(business):
    kb = KnowledgeBase.from_dir(business.kb_dir)
    msgs = FakeMessages(text="Haan ji, COD aur UPI dono chalte hain.")
    h = helper(business, msgs)
    hits = kb.search("cod hai kya")
    assert h.answer_faq("cod hai kya", hits, "hi") == "Haan ji, COD aur UPI dono chalte hain."
    sent = msgs.calls[0]["messages"][0]["content"]
    assert "cash on delivery" in sent and "Hinglish" in sent
    assert msgs.calls[0]["model"] == "claude-opus-5-5"


def test_no_answer_and_errors_fall_back(business):
    kb = KnowledgeBase.from_dir(business.kb_dir)
    hits = kb.search("cod")
    assert helper(business, FakeMessages(text="NO_ANSWER")).answer_faq("franchise?", hits, "en") is None
    assert helper(business, FakeMessages(fail=True)).answer_faq("cod?", hits, "en") is None
    assert helper(business, FakeMessages(fail=True)).understand("xyz") is None


def test_understand_drops_unknown_skus(business):
    parsed = LLMUnderstanding(intent="order", items=[LLMItem(sku="KK01", qty=1, explicit=True), LLMItem(sku="BAD", qty=1, explicit=True)])
    out = helper(business, FakeMessages(parsed=parsed)).understand("ek kilo woh cashew wali barfi")
    assert [i.sku for i in out.items] == ["KK01"]


def test_engine_uses_llm_for_unsure_messages(db, business):
    parsed = LLMUnderstanding(intent="order", items=[LLMItem(sku="KK01", qty=1, explicit=True)])
    engine = BotEngine(db, business, llm=helper(business, FakeMessages(parsed=parsed, text="NO_ANSWER")))
    nlu = engine.understand("vo cashew wali")
    assert nlu.source == "llm" and nlu.intent == "order" and nlu.skus == ["KK01"]
