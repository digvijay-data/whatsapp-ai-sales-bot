"""Optional Claude layer. Used only when ANTHROPIC_API_KEY is set; every call has a local fallback.

1. understand(): structured intent + items for messages the local model is unsure about.
2. answer_faq(): a short, grounded answer written from the retrieved knowledge-base sections,
   in the customer's language. It must say NO_ANSWER when the sections do not cover the question,
   and then the bot hands over to a person instead of guessing.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field

from .business import Business
from .rag import Hit

log = logging.getLogger(__name__)

NO_ANSWER = "NO_ANSWER"

IntentName = Literal[
    "greeting", "menu", "price_query", "order", "view_cart", "checkout", "clear_cart", "order_status",
    "cancel_order", "faq", "human", "bulk_order", "complaint", "thanks",
]


class LLMItem(BaseModel):
    sku: str = Field(description="SKU from the catalog")
    qty: float = Field(description="Quantity in the product's unit: kg for kg items, pieces for pc items")
    explicit: bool = Field(description="True if the customer stated a quantity")


class LLMUnderstanding(BaseModel):
    intent: IntentName
    items: list[LLMItem] = Field(default_factory=list)


class ClaudeHelper:
    def __init__(self, api_key: str, model: str, business: Business, effort: str = "low"):
        import anthropic

        self.client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=20.0)
        self.model = model
        self.effort = effort
        self.business = business
        catalog = "\n".join(f"- {p.sku}: {p.name} ({p.price_label()}, sold per {p.unit})" for p in business.products)
        self._nlu_system = (
            f"You read WhatsApp messages sent to {business.name}, a sweet shop in {business.city}, India. "
            "Customers write in English, Hindi or Hinglish. Classify the message and list any products "
            "with quantities. Use only SKUs from this catalog:\n" + catalog
        )
        self._faq_system = (
            f"You are the WhatsApp assistant of {business.name} in {business.city}. Answer the customer's question "
            "using ONLY the shop information provided. Reply in the customer's language and style: if they write "
            "Hinglish, reply in simple Hinglish (Roman script). Keep it under 60 words, friendly, no markdown headings. "
            f"If the information does not answer the question, reply exactly {NO_ANSWER}."
        )

    def understand(self, text: str) -> LLMUnderstanding | None:
        try:
            response = self.client.messages.parse(
                model=self.model,
                max_tokens=2000,
                system=self._nlu_system,
                output_config={"effort": self.effort},
                messages=[{"role": "user", "content": text}],
                output_format=LLMUnderstanding,
            )
            if response.stop_reason == "refusal":
                return None
            result = response.parsed_output
            if result is None:
                return None
            result.items = [i for i in result.items if i.sku in self.business.by_sku and i.qty > 0]
            return result
        except Exception as exc:  # network, rate limit, schema: fall back to the local model
            log.warning("Claude understand() failed: %s", exc)
            return None

    def answer_faq(self, question: str, hits: list[Hit], lang: str) -> str | None:
        if not hits:
            return None
        context = "\n\n".join(f"[{h.chunk.title}]\n{h.chunk.text}" for h in hits)
        style = "Hinglish" if lang == "hi" else "English"
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2000,
                system=self._faq_system,
                output_config={"effort": self.effort},
                messages=[{
                    "role": "user",
                    "content": f"Shop information:\n{context}\n\nCustomer ({style}): {question}",
                }],
            )
            if response.stop_reason == "refusal":
                return None
            text = "".join(b.text for b in response.content if b.type == "text").strip()
            return None if not text or NO_ANSWER in text else text
        except Exception as exc:
            log.warning("Claude answer_faq() failed: %s", exc)
            return None
