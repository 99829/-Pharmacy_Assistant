"""Step 1 of every message: text -> Understanding (intent + items), via the LLM."""

from __future__ import annotations

import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

Intent = Literal[
    "NEW_ORDER", "MODIFY_DRAFT", "CONFIRM", "CANCEL", "ORDER_STATUS", "STOCK_QUERY",
    "PRICE_QUERY", "MEDICINE_INFO", "FIND_BY_USE", "SUBSTITUTE", "GREETING_HELP", "UNKNOWN",
]
InfoType = Literal[
    "USES", "DOSAGE", "SIDE_EFFECTS", "CONTRAINDICATIONS", "WARNINGS", "SPECIAL_POPULATIONS",
    "INTERACTIONS", "STORAGE", "COMPOSITION", "COMPARE",
]


class ExtractedItem(BaseModel):
    raw_name: str = Field(description="medicine exactly as written, with strength, without quantity")
    quantity: int = Field(1, gt=0, le=100_000)
    unit: Literal["strip", "box", "bottle", "unit"] | None = None


class Understanding(BaseModel):
    """What the pharmacy wants."""

    intent: Intent
    items: list[ExtractedItem] = []
    order_ref: str | None = Field(None, description="order number if mentioned, e.g. '125'")
    modification: Literal["set_qty", "add", "remove"] | None = None
    info_types: list[InfoType] = []
    condition: str | None = Field(None, description="health condition for FIND_BY_USE")


class Understander(Protocol):
    """Anything that maps (text, context) -> (Understanding, usage). Tests pass a fake."""

    def __call__(self, text: str, context: str) -> tuple[Understanding, dict[str, Any]]: ...


PROMPT = (Path(__file__).parent / "prompts" / "understand.md").read_text(encoding="utf-8")

YES = re.compile(r"^\s*(yes|y|yeah|yep|ok|okay|haan|han|ha|haa|ji|ji haan|confirm|done|place it|"
                 r"bhej do|theek hai|thik hai)\s*[.!👍]*\s*$", re.I)
NO = re.compile(r"^\s*(no|n|nahi|nahin|nope|cancel|rehne do|mat bhejo)\s*[.!]*\s*$", re.I)


def fast_path(text: str, awaiting_confirmation: bool) -> Understanding | None:
    """Plain yes/no while a quote is waiting needs no LLM call."""
    if not awaiting_confirmation:
        return None
    if YES.match(text):
        return Understanding(intent="CONFIRM")
    if NO.match(text):
        return Understanding(intent="CANCEL")
    return None


@lru_cache
def _structured():
    from app.agent.llm import get_chat_model

    return get_chat_model().with_structured_output(Understanding, include_raw=True)


def llm_understand(text: str, context: str) -> tuple[Understanding, dict[str, Any]]:
    """Real LLM call. One retry on invalid output, then UNKNOWN."""
    messages = [("system", PROMPT), ("system", f"Conversation context: {context}"), ("human", text)]
    usage: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0, "attempts": 0}
    for _ in range(2):
        usage["attempts"] += 1
        started = time.perf_counter()
        try:
            result = _structured().invoke(messages)
        except Exception as exc:  # network / provider error
            usage["error"] = type(exc).__name__
            continue
        finally:
            usage["llm_ms"] = round((time.perf_counter() - started) * 1000)
        meta = getattr(result.get("raw"), "usage_metadata", None) or {}
        usage["input_tokens"] += meta.get("input_tokens", 0)
        usage["output_tokens"] += meta.get("output_tokens", 0)
        if result.get("parsed") is not None:
            return result["parsed"], usage
    return Understanding(intent="UNKNOWN"), usage
