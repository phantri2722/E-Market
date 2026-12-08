"""Turn a shopping conversation into search constraints (REQ-18, SPEC-18).

The interpreter only extracts *constraints* (what to look for, the per-item budget, whether to ask a
clarifying question). It never writes product claims: suggestions and their explanations come from
current catalog records in ``service.py``.

Two interpreters share one output model:

* ``RuleInterpreter`` – deterministic Vietnamese/English parsing. Always available and used in tests.
* ``ClaudeInterpreter`` – used when ``EMARKET_ASSISTANT_PROVIDER=anthropic`` and the official
  ``anthropic`` SDK is installed. Any SDK or API failure falls back to the rule interpreter.
"""

import logging
import os
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
DEFAULT_MODEL = "claude-opus-5-5"


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1000)


class ShoppingRequest(BaseModel):
    query: str = Field(description="Short product search phrase in English, without budget words. Empty if unknown.")
    max_price_vnd: int | None = Field(description="Per-item price cap in VND, or null when no budget was given.")
    clarification: str | None = Field(
        description="A single clarifying question when ambiguity changes which products qualify, otherwise null.",
    )


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    return "".join(char for char in text if unicodedata.category(char) != "Mn")


AMOUNT = re.compile(
    r"(?P<number>\d+(?:[.,]\d+)?)\s*(?P<unit>trieu|tr|million|m|nghin|ngan|k|thousand|vnd|d|dong)?\b"
)
BUDGET_CUE = re.compile(r"\b(duoi|toi da|khong qua|budget|under|below|max|at most|ngan sach|tam|khoang|gia)\b")
TOTAL_CUE = re.compile(r"\b(tong|ca hai|tat ca|in total|total|for both|for all|cho ca)\b")
PER_ITEM_CUE = re.compile(r"\b(moi|each|per item|per one|mot cai|1 cai|tung)\b")
STOP_WORDS = {
    # Vietnamese (accent-folded) and English filler around a shopping need.
    "toi", "minh", "can", "muon", "mua", "tim", "giup", "cho", "voi", "mot", "cai", "chiec", "nao", "co", "khong",
    "duoi", "toi", "da", "qua", "gia", "tien", "ngan", "sach", "khoang", "tam", "re", "dep", "tot", "loai", "san",
    "pham", "hang", "va", "hoac", "la", "de", "dung", "moi", "tong", "ca", "hai", "tat", "nghin", "trieu", "dong",
    "i", "need", "want", "buy", "find", "looking", "for", "a", "an", "the", "some", "me", "my", "please", "under",
    "below", "max", "budget", "around", "about", "with", "and", "or", "to", "of", "cheap", "good", "each", "item",
    "per", "total", "both", "all", "vnd", "k", "m", "tr", "d", "is", "it", "that", "this", "price", "at", "most",
    "show", "recommend", "suggest", "can", "you", "something", "thing",
}
# Common Vietnamese shopping nouns, mapped to the English catalog vocabulary.
VI_TERMS = {
    "tai nghe": "headphones", "op lung": "phone case", "dien thoai": "phone", "sac": "charger",
    "cap": "cable", "ban phim": "keyboard", "chuot": "mouse", "giay": "shoes", "ao": "shirt", "quan": "pants",
    "tui": "bag", "balo": "backpack", "dong ho": "watch", "kinh": "glasses", "noi": "pot", "chao": "pan",
    "den": "lamp", "goi": "pillow", "chan": "blanket", "binh nuoc": "water bottle", "loa": "speaker",
    "may anh": "camera", "sach": "book", "do choi": "toy", "my pham": "cosmetics", "kem": "cream",
}


def _amount(match: re.Match) -> int | None:
    number = float(match["number"].replace(",", "."))
    unit = match["unit"] or ""
    if unit in {"trieu", "tr", "million", "m"}:
        number *= 1_000_000
    elif unit in {"nghin", "ngan", "k", "thousand"}:
        number *= 1_000
    elif number < 1_000:
        return None  # A bare small number is a quantity or model number, not a VND budget.
    value = int(round(number))
    return value if 1_000 <= value <= 10_000_000_000 else None


class RuleInterpreter:
    name = "rules"

    def interpret(self, turns: list[ChatTurn]) -> ShoppingRequest:
        user_turns = [fold(turn.content) for turn in turns if turn.role == "user"]
        latest = user_turns[-1]
        budget = None
        budget_turn = None
        for index, text in enumerate(user_turns):
            for match in AMOUNT.finditer(text):
                amount = _amount(match)
                if amount and (match["unit"] or BUDGET_CUE.search(text)):
                    budget, budget_turn = amount, index
        query = self._query(user_turns)
        last_assistant = next((fold(turn.content) for turn in reversed(turns) if turn.role == "assistant"), "")
        answered_scope = PER_ITEM_CUE.search(latest) or TOTAL_CUE.search(latest)
        if budget is not None and TOTAL_CUE.search(user_turns[budget_turn]) and not (
            "each item" in last_assistant and answered_scope
        ):
            return ShoppingRequest(query=query, max_price_vnd=budget, clarification=(
                f"Is {budget:,} VND the price limit for each item, or your total budget for everything?"
            ))
        if not query:
            return ShoppingRequest(query="", max_price_vnd=budget,
                                   clarification="What kind of product are you looking for?")
        return ShoppingRequest(query=query, max_price_vnd=budget, clarification=None)

    def _query(self, user_turns: list[str]) -> str:
        for text in reversed(user_turns):
            translated = text
            for vi, en in sorted(VI_TERMS.items(), key=lambda item: -len(item[0])):
                translated = re.sub(rf"\b{vi}\b", f" {en} ", translated)
            translated = AMOUNT.sub(" ", translated)
            words = [word for word in re.findall(r"[a-z0-9]+", translated) if word not in STOP_WORDS and len(word) > 1]
            if words:
                return " ".join(words[:8])
        return ""


class ClaudeInterpreter:
    """Structured extraction with the official Anthropic SDK (``client.messages.parse``)."""

    name = "claude"
    SYSTEM = (
        "You turn a marketplace shopper's chat into search constraints for a product catalog whose listings "
        "are written in English and priced in Vietnamese dong (VND). Return the product phrase in English "
        "without budget words. Convert budgets to an integer VND per-item cap (500k = 500000, 1tr = 1000000). "
        "Ask one short clarifying question only when the answer changes which products qualify, for example "
        "when a budget could be per item or for several items in total, or when no product type is given. "
        "Use the whole conversation; a later answer resolves an earlier question."
    )

    def __init__(self) -> None:
        import anthropic  # Optional dependency; import failure selects the rule interpreter.

        self.client = anthropic.Anthropic(timeout=8.0, max_retries=1)
        self.model = os.environ.get("EMARKET_ASSISTANT_MODEL", DEFAULT_MODEL)

    def interpret(self, turns: list[ChatTurn]) -> ShoppingRequest:
        response = self.client.messages.parse(
            model=self.model,
            max_tokens=1024,
            output_config={"effort": "low"},
            system=self.SYSTEM,
            messages=[{"role": turn.role, "content": turn.content} for turn in turns],
            output_format=ShoppingRequest,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise ValueError("The model did not return shopping constraints")
        return response.parsed_output


_rules = RuleInterpreter()


def interpret(turns: list[ChatTurn]) -> tuple[ShoppingRequest, str]:
    if os.environ.get("EMARKET_ASSISTANT_PROVIDER", "rules").lower() == "anthropic":
        try:
            interpreter = ClaudeInterpreter()
            return interpreter.interpret(turns), interpreter.name
        except Exception as exc:  # noqa: BLE001 - any provider failure keeps the assistant usable.
            logger.warning("assistant_llm_fallback error=%s", type(exc).__name__)
    return _rules.interpret(turns), _rules.name
