"""Multi-turn conversations with a fake LLM: free, fast, covers every state transition."""

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.agent.graph import run_agent
from app.agent.replies import inr
from app.agent.understanding import ExtractedItem as I
from app.agent.understanding import Understanding as U
from app.db.enums import ConversationState, OrderStatus
from app.db.models import Conversation, Medicine, Order
from app.services.pharmacies import get_by_phone

SCRIPT = {  # what the "LLM" returns for each message
    "need 10 dolo 650 and 5 azee 500": U(intent="NEW_ORDER", items=[I(raw_name="dolo 650", quantity=10), I(raw_name="azee 500", quantity=5)]),
    "paracetamol 20": U(intent="NEW_ORDER", items=[I(raw_name="paracetamol", quantity=20)]),
    "make it 30": U(intent="MODIFY_DRAFT", modification="set_qty", items=[I(raw_name="paracetamol", quantity=30)]),
    "add 2 azee 500": U(intent="MODIFY_DRAFT", modification="add", items=[I(raw_name="azee 500", quantity=2)]),
    "remove azee": U(intent="MODIFY_DRAFT", modification="remove", items=[I(raw_name="azee", quantity=1)]),
    "where is my order": U(intent="ORDER_STATUS"),
    "cancel my order": U(intent="CANCEL"),
    "azee hai kya": U(intent="STOCK_QUERY", items=[I(raw_name="azee 500")]),
    "dolo 650 rate": U(intent="PRICE_QUERY", items=[I(raw_name="dolo 650")]),
    "hi": U(intent="GREETING_HELP"),
    "blah": U(intent="UNKNOWN"),
    "xyzabc 10": U(intent="NEW_ORDER", items=[I(raw_name="xyzabc", quantity=10)]),
}
calls = []


def fake_llm(text, context):
    calls.append(text)
    return SCRIPT[text], {"input_tokens": 0, "output_tokens": 0}


@pytest.fixture
def chat(seeded_db, today):
    star = get_by_phone(seeded_db, "919999999999")
    calls.clear()

    def say(text):
        return run_agent(seeded_db, star.id, text, understander=fake_llm, today=today)
    say.db, say.pharmacy = seeded_db, star
    return say


def conv_state(chat):
    return chat.db.scalar(select(Conversation).where(Conversation.pharmacy_id == chat.pharmacy.id)).state


def test_order_then_yes_places_it(chat):
    r = chat("need 10 dolo 650 and 5 azee 500")
    assert "Paracetamol 650mg × 10" in r.reply and "Azithromycin 500mg × 5" in r.reply and "YES" in r.reply
    assert conv_state(chat) == ConversationState.AWAITING_CONFIRMATION

    r = chat("haan")  # fast path: no LLM call
    assert calls == ["need 10 dolo 650 and 5 azee 500"]
    order = chat.db.scalar(select(Order))
    assert order.status == OrderStatus.PLACED and order.order_number in r.reply
    assert inr(order.total_amount) in r.reply
    assert conv_state(chat) == ConversationState.IDLE
    assert [s["node"] for s in r.trace] == ["load_context", "understand", "confirm", "save_state"]

    assert order.order_number in chat("where is my order").reply


def test_ambiguous_then_pick_then_modify_then_confirm(chat):
    r = chat("paracetamol 20")
    assert "Which one" in r.reply and conv_state(chat) == ConversationState.AWAITING_CLARIFICATION
    r = chat("650")  # answer by strength
    assert "Paracetamol 650mg × 20" in r.reply
    r = chat("make it 30")
    assert "Paracetamol 650mg × 30" in r.reply
    r = chat("add 2 azee 500")
    assert "Azithromycin 500mg × 2" in r.reply
    r = chat("remove azee")
    assert "Azithromycin" not in r.reply and "Paracetamol 650mg × 30" in r.reply
    chat("ok")
    assert chat.db.scalar(select(Order)).items[0].quantity == 30


def test_no_discards_quote_and_cancel_placed_order(chat):
    chat("need 10 dolo 650 and 5 azee 500")
    assert "discarded" in chat("nahi").reply
    assert chat.db.scalar(select(Order)) is None

    chat("need 10 dolo 650 and 5 azee 500")
    chat("yes")
    pcm = chat.db.scalar(select(Medicine).where(Medicine.sku == "PCM650-15"))
    before = pcm.stock
    r = chat("cancel my order")
    assert "cancelled" in r.reply and pcm.stock == before + 10
    assert chat.db.scalar(select(Order)).status == OrderStatus.CANCELLED


def test_partial_stock_offer(chat):
    azi = chat.db.scalar(select(Medicine).where(Medicine.sku == "AZI500-3"))
    azi.stock = 3
    r = chat("need 10 dolo 650 and 5 azee 500")
    assert "Only 3 of 5" in r.reply and "Azithromycin 500mg × 3" in r.reply


def test_questions_and_fallbacks(chat):
    assert any(s in chat("azee hai kya").reply for s in ("Available", "Low", "Out of stock"))
    r = chat("dolo 650 rate")
    assert "Paracetamol 650mg: ₹" in r.reply and "per pack" in r.reply
    assert "Namaste Star Pharmacy" in chat("hi").reply
    assert "didn't get that" in chat("blah").reply
    assert "don't stock 'xyzabc'" in chat("xyzabc 10").reply
    assert conv_state(chat) == ConversationState.IDLE


def test_inr_format():
    assert inr(Decimal("123456.5")) == "₹1,23,456.50"
    assert inr(Decimal("999")) == "₹999.00"
    assert inr(Decimal("10000000")) == "₹1,00,00,000.00"
