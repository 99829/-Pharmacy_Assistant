"""The agent graph (LangGraph).

    load_context -> understand -> (router) -> one branch -> save_state -> END

Every node is wrapped by `traced`, which records its name, duration and key
outputs into state["trace"] (shown in the simulator's trace panel).
Dependencies (db session, understander, today) travel in `config["configurable"]`.
"""

from __future__ import annotations

import operator
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated, Any, Callable, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import replies
from app.agent.memory import is_expired, load_conversation, save_conversation
from app.agent.understanding import Understander, Understanding, fast_path, llm_understand
from app.db.enums import ActorType, Channel, OrderStatus
from app.db.enums import ConversationState as CS
from app.db.models import Medicine, Order, Pharmacy
from app.errors import InsufficientStockError, InvalidTransitionError
from app.kb.answer import (
    DISCLAIMER, EMERGENCY, INFO_SECTIONS, Generator, build_query, composition_answer, find_by_use,
    format_answer, grounded_answer, ingredients_of, llm_generate, safety_reply, substitutes,
)
from app.kb.search import retrieve
from app.services import inventory, orders
from app.services.matching import MatchStatus, MedicineIndex
from app.services.pricing import line_for, load_pricing_rules, price_order
from app.services.settings_service import get_typed


class AgentState(TypedDict, total=False):
    pharmacy_id: int
    pharmacy_name: str
    message: str
    state: str  # conversation state
    draft: dict[str, Any] | None
    context: dict[str, Any]
    understanding: Understanding | None
    intent: str
    reply: str
    notes: list[str]
    trace: Annotated[list[dict[str, Any]], operator.add]


# --------------------------------------------------------------------------- helpers

def _deps(config: RunnableConfig) -> tuple[Session, date]:
    c = config["configurable"]
    return c["db"], c["today"]


def _empty_draft() -> dict[str, Any]:
    return {"lines": [], "queue": [], "pending": None}


def _add_line(draft: dict, medicine_id: int, name: str, qty: int, *, replace: bool = False) -> None:
    for line in draft["lines"]:
        if line["medicine_id"] == medicine_id:
            line["quantity"] = qty if replace else line["quantity"] + qty
            return
    draft["lines"].append({"medicine_id": medicine_id, "name": name, "quantity": qty})


def _process_queue(index: MedicineIndex, draft: dict, notes: list[str]) -> dict | None:
    """Match queued items into lines. Stops at the first ambiguous one (returns it)."""
    while draft["queue"]:
        item = draft["queue"].pop(0)
        result = index.match(item["raw_name"])
        if result.status == MatchStatus.MATCHED:
            _add_line(draft, result.medicine.medicine_id, result.medicine.name, item["quantity"])
        elif result.status == MatchStatus.AMBIGUOUS:
            draft["pending"] = {"raw": item["raw_name"], "quantity": item["quantity"],
                                "options": [o.model_dump() for o in result.options]}
            return draft["pending"]
        else:
            notes.append(replies.not_stocked(item["raw_name"], [o.name for o in result.options]))
    return None


def _finish(db: Session, pharmacy: Pharmacy, draft: dict, notes: list[str], today: date) -> dict:
    """Ask the next clarification, or check stock, price and show the quote."""
    pending = _process_queue(MedicineIndex.from_db(db), draft, notes)
    if pending:
        return {"reply": "".join(f"{n}\n" for n in notes) + replies.clarification(
                    pending["raw"], [o["name"] for o in pending["options"]]),
                "state": CS.AWAITING_CLARIFICATION, "draft": draft, "_trace": {"ask": pending["raw"]}}

    expiry_days = get_typed(db, "expiry_alert_days")
    kept = []
    for line in draft["lines"]:  # stock check (partial offers)
        med = db.get(Medicine, line["medicine_id"])
        status = inventory.stock_status(med, today=today, expiry_days=expiry_days)
        if med.stock <= 0 or status == inventory.StockStatus.EXPIRED:
            notes.append(replies.out_of_stock(med.name))
            continue
        if line["quantity"] > med.stock:
            notes.append(replies.partial_stock(med.name, med.stock, line["quantity"]))
            line["quantity"] = med.stock
        kept.append(line)
    draft["lines"] = kept
    if not kept:
        return {"reply": replies.nothing_to_quote(notes), "state": CS.IDLE, "draft": None}

    meds = {m.id: m for m in db.scalars(select(Medicine).where(Medicine.id.in_([x["medicine_id"] for x in kept])))}
    quote = price_order([line_for(meds[x["medicine_id"]], x["quantity"]) for x in kept],
                        load_pricing_rules(db, pharmacy.tier))
    draft["total"] = str(quote.total_amount)
    return {"reply": replies.quote(quote, notes), "state": CS.AWAITING_CONFIRMATION, "draft": draft,
            "_trace": {"lines": [f"{x['name']} x{x['quantity']}" for x in kept], "total": str(quote.total_amount)}}


def _find_order(db: Session, pharmacy_id: int, ref: str | None) -> Order | None:
    query = select(Order).where(Order.pharmacy_id == pharmacy_id)
    if ref and (digits := re.findall(r"\d+", ref)):
        query = query.where(Order.order_number.like(f"%-{int(digits[-1]):05d}"))
    return db.scalar(query.order_by(Order.placed_at.desc(), Order.id.desc()).limit(1))


# --------------------------------------------------------------------------- nodes

def load_context(state: AgentState, config: RunnableConfig) -> dict:
    db, _ = _deps(config)
    pharmacy = db.get(Pharmacy, state["pharmacy_id"])
    conv = load_conversation(db, pharmacy.id)
    notes = []
    current, draft = conv.state, conv.draft
    if is_expired(conv):
        notes.append(replies.draft_expired())
        current, draft = CS.IDLE, None
    return {"pharmacy_name": pharmacy.name, "state": current, "draft": draft,
            "context": dict(conv.context or {}), "notes": notes,
            "_trace": {"state": current, "draft_lines": len((draft or {}).get("lines", []))}}


def understand(state: AgentState, config: RunnableConfig) -> dict:
    text = state["message"]
    if EMERGENCY.search(text):
        return {"intent": "SAFETY", "understanding": None, "_trace": {"safety": "emergency"}}
    if state["state"] == CS.AWAITING_CLARIFICATION and re.fullmatch(r"\s*\d{1,4}\s*(mg)?\s*", text, re.I):
        return {"intent": "CLARIFY", "understanding": None, "_trace": {"fast_path": "clarify"}}
    if (u := fast_path(text, state["state"] == CS.AWAITING_CONFIRMATION)) is not None:
        return {"intent": u.intent, "understanding": u, "_trace": {"fast_path": u.intent}}

    understander: Understander = config["configurable"]["understander"]
    context = f"state={state['state']}"
    if state.get("draft"):
        context += "; quote lines: " + ", ".join(
            f"{x['name']} x{x['quantity']}" for x in state["draft"].get("lines", []))
    u, usage = understander(text, context)
    intent = u.intent
    if intent == "NEW_ORDER" and state["state"] == CS.AWAITING_CONFIRMATION and not u.items:
        intent = "UNKNOWN"
    return {"intent": intent, "understanding": u,
            "_trace": {"intent": intent, "items": [f"{i.raw_name} x{i.quantity}" for i in u.items], **usage}}


def build_quote(state: AgentState, config: RunnableConfig) -> dict:
    db, today = _deps(config)
    draft = _empty_draft()
    draft["queue"] = [{"raw_name": i.raw_name, "quantity": i.quantity} for i in state["understanding"].items]
    if not draft["queue"]:
        return {"reply": replies.not_understood(state["pharmacy_name"]), "state": CS.IDLE, "draft": None}
    return _finish(db, db.get(Pharmacy, state["pharmacy_id"]), draft, list(state["notes"]), today)


def clarify(state: AgentState, config: RunnableConfig) -> dict:
    db, today = _deps(config)
    draft = state.get("draft") or _empty_draft()
    pending = draft.get("pending")
    if not pending:
        return {"reply": replies.not_understood(state["pharmacy_name"]), "state": CS.IDLE, "draft": None}
    text = state["message"].strip().lower()
    options = pending["options"]
    chosen = None
    if text.isdigit() and 1 <= int(text) <= len(options):
        chosen = options[int(text) - 1]
    else:  # "650" or "650mg" or part of the name
        key = re.sub(r"\s*mg$", "", text)
        hits = [o for o in options if re.search(rf"\b{re.escape(key)}", o["name"].lower())]
        chosen = hits[0] if len(hits) == 1 else None
    if chosen is None:
        return {"reply": replies.clarification(pending["raw"], [o["name"] for o in options]),
                "state": CS.AWAITING_CLARIFICATION, "draft": draft}
    _add_line(draft, chosen["medicine_id"], chosen["name"], pending["quantity"])
    draft["pending"] = None
    result = _finish(db, db.get(Pharmacy, state["pharmacy_id"]), draft, list(state["notes"]), today)
    result.setdefault("_trace", {})["chosen"] = chosen["name"]
    return result


def modify(state: AgentState, config: RunnableConfig) -> dict:
    db, today = _deps(config)
    draft = state.get("draft")
    if state["state"] != CS.AWAITING_CONFIRMATION or not draft or not draft.get("lines"):
        return {"reply": replies.no_draft_to_modify(), "state": state["state"], "draft": draft}
    u = state["understanding"]
    index = MedicineIndex.from_db(db)
    notes = list(state["notes"])
    for item in u.items:
        result = index.match(item.raw_name)
        candidates = {result.medicine.medicine_id} if result.medicine else {o.medicine_id for o in result.options}
        line = next((x for x in draft["lines"] if x["medicine_id"] in candidates), None)
        if u.modification == "remove":
            if line:
                draft["lines"].remove(line)
            else:
                notes.append(f"'{item.raw_name}' isn't in your quote.")
        elif u.modification == "set_qty" and line:
            line["quantity"] = item.quantity
        else:  # add (or set_qty for something not in the quote yet)
            draft["queue"].append({"raw_name": item.raw_name, "quantity": item.quantity})
    if not draft["lines"] and not draft["queue"]:
        return {"reply": replies.draft_cancelled(), "state": CS.IDLE, "draft": None}
    return _finish(db, db.get(Pharmacy, state["pharmacy_id"]), draft, notes, today)


def confirm(state: AgentState, config: RunnableConfig) -> dict:
    db, today = _deps(config)
    draft = state.get("draft")
    if state["state"] != CS.AWAITING_CONFIRMATION or not draft or not draft.get("lines"):
        return {"reply": replies.nothing_to_confirm(), "state": state["state"], "draft": draft}
    pharmacy = db.get(Pharmacy, state["pharmacy_id"])
    try:  # stock and prices are re-checked inside place_order
        order = orders.place_order(db, pharmacy.id, [(x["medicine_id"], x["quantity"]) for x in draft["lines"]],
                                   channel=Channel.SIMULATOR, actor_type=ActorType.AGENT, today=today)
    except InsufficientStockError:
        result = _finish(db, pharmacy, draft, ["Stock changed since your quote:"], today)
        return result
    context = {**state["context"], "last_order_id": order.id}
    return {"reply": replies.order_placed(order), "state": CS.IDLE, "draft": None, "context": context,
            "_trace": {"order": order.order_number, "status": order.status, "total": str(order.total_amount)}}


def cancel(state: AgentState, config: RunnableConfig) -> dict:
    db, _ = _deps(config)
    u = state.get("understanding")
    ref = u.order_ref if u else None
    if state["state"] != CS.IDLE and not ref:
        return {"reply": replies.draft_cancelled(), "state": CS.IDLE, "draft": None}
    order = _find_order(db, state["pharmacy_id"], ref)
    if order is None:
        return {"reply": replies.order_not_found(ref) if ref else replies.no_orders()}
    try:
        orders.cancel(db, order.id, reason="Cancelled by pharmacy on chat", actor_type=ActorType.AGENT)
    except InvalidTransitionError:
        return {"reply": replies.cannot_cancel(order), "_trace": {"order": order.order_number}}
    return {"reply": replies.order_cancelled(order), "_trace": {"cancelled": order.order_number}}


def status(state: AgentState, config: RunnableConfig) -> dict:
    db, _ = _deps(config)
    ref = state["understanding"].order_ref
    order = _find_order(db, state["pharmacy_id"], ref)
    if order is None:
        return {"reply": replies.order_not_found(ref) if ref else replies.no_orders()}
    return {"reply": replies.order_status(order), "_trace": {"order": order.order_number, "status": order.status}}


def _lookup(db: Session, raw_names: list[str]) -> tuple[list[Medicine], list[str]]:
    index, found, notes = MedicineIndex.from_db(db), [], []
    for raw in raw_names:
        r = index.match(raw)
        if r.status == MatchStatus.MATCHED:
            found.append(db.get(Medicine, r.medicine.medicine_id))
        elif r.status == MatchStatus.AMBIGUOUS:
            found += [db.get(Medicine, o.medicine_id) for o in r.options]
        else:
            notes.append(replies.not_stocked(raw, [o.name for o in r.options]))
    return found, notes


def stock(state: AgentState, config: RunnableConfig) -> dict:
    db, today = _deps(config)
    meds, notes = _lookup(db, [i.raw_name for i in state["understanding"].items])
    days = get_typed(db, "expiry_alert_days")
    label = {"OK": "Available", "EXPIRING": "Available", "LOW": "Low", "OUT": "Out of stock", "EXPIRED": "Out of stock"}
    rows = [(m.name, label[inventory.stock_status(m, today=today, expiry_days=days)]) for m in meds]
    context = {**state["context"], "last_medicine_ids": [m.id for m in meds][:5]} if meds else state["context"]
    return {"reply": replies.stock_answer(rows, notes), "context": context, "_trace": {"rows": rows}}


def price(state: AgentState, config: RunnableConfig) -> dict:
    db, _ = _deps(config)
    meds, notes = _lookup(db, [i.raw_name for i in state["understanding"].items])
    rules = load_pricing_rules(db, db.get(Pharmacy, state["pharmacy_id"]).tier)
    rows = []
    for m in meds:
        line = price_order([line_for(m, 1)], rules).lines[0]
        rows.append((m.name, line.line_total, line.discount_pct, m.mrp or 0))
    context = {**state["context"], "last_medicine_ids": [m.id for m in meds][:5]} if meds else state["context"]
    return {"reply": replies.price_answer(rows, notes), "context": context}


def help_node(state: AgentState, config: RunnableConfig) -> dict:
    fn = replies.help_menu if state["intent"] == "GREETING_HELP" else replies.not_understood
    return {"reply": fn(state["pharmacy_name"])}


def _offer(db: Session, pharmacy: Pharmacy, med: Medicine, today: date) -> str:
    """Info answers end with stock + this pharmacy's price, so information can turn into an order."""
    status = inventory.stock_status(med, today=today, expiry_days=get_typed(db, "expiry_alert_days"))
    label = {"OK": "🟢 Available", "EXPIRING": "🟢 Available", "LOW": "🟡 Low stock"}.get(status, "🔴 Out of stock")
    unit = price_order([line_for(med, 1)], load_pricing_rules(db, pharmacy.tier)).lines[0].line_total
    return f"{label}: *{med.name}* · {replies.inr(unit)}/pack incl. GST. Reply *need 10 {med.name.lower()}* to order."


def info(state: AgentState, config: RunnableConfig) -> dict:
    """MEDICINE_INFO (RAG), FIND_BY_USE, SUBSTITUTE, and safety replies."""
    db, today = _deps(config)
    generate: Generator = config["configurable"].get("generator") or llm_generate
    text, intent, u = state["message"], state["intent"], state.get("understanding")
    if (safe := safety_reply(text)) is not None:
        return {"reply": safe, "_trace": {"safety": True}}
    pharmacy = db.get(Pharmacy, state["pharmacy_id"])

    if intent == "FIND_BY_USE":
        condition = (u.condition if u and u.condition else text)
        picked, hits = find_by_use(db, condition)
        if not picked:
            return {"reply": f"I don't have reliable label information for *{condition}*. Please ask about a specific medicine.",
                    "_trace": {"condition": condition, "hits": len(hits)}}
        lines = [f"• *{m.name}* ({m.generic_name}) · used for: {h.text.split(chr(10), 1)[-1][:90]}…" for m, h in picked]
        reply = (f"For *{condition}*, we stock:\n" + "\n".join(lines) + f"\n\n{DISCLAIMER}\n"
                 f"Ask e.g. *{picked[0][0].name.lower()} side effects*, or order with *need 10 {picked[0][0].name.lower()}*.")
        return {"reply": reply, "_trace": {"condition": condition, "matched": [m.name for m, _ in picked]}}

    meds, notes = _lookup(db, [i.raw_name for i in u.items]) if u and u.items else ([], [])
    if not meds and state["context"].get("last_medicine_ids"):  # follow-up: "and storage?"
        meds = [m for i in state["context"]["last_medicine_ids"] if (m := db.get(Medicine, i))]
    if not meds:
        return {"reply": "".join(f"{n}\n" for n in notes) + "Which medicine do you mean? e.g. *azee 500 side effects*"}
    context = {**state["context"], "last_medicine_ids": [m.id for m in meds][:5]}

    if intent == "SUBSTITUTE":
        subs = substitutes(db, meds[0])
        if not subs:
            return {"reply": f"We don't stock another product with the same composition as *{meds[0].name}*.", "context": context}
        lines = [_offer(db, pharmacy, m, today) for m in subs[:4]]
        return {"reply": f"Same composition as *{meds[0].name}*:\n" + "\n".join(lines), "context": context,
                "_trace": {"substitutes": [m.name for m in subs]}}

    types = list(u.info_types) if u else []
    if types == ["COMPOSITION"]:
        return {"reply": composition_answer(meds[:3], db), "context": context}

    ingredients = ingredients_of(db, meds)
    keys = [i.name for i in ingredients]
    sections = sorted({s for t in types for s in INFO_SECTIONS.get(t, [])}) or None
    query = build_query(text, ingredients, types)
    hits = retrieve(db, query, ingredient_keys=keys, sections=sections)
    if not hits and sections:  # widen to all sections before giving up
        hits = retrieve(db, query, ingredient_keys=keys)
    trace = {"query": query, "ingredients": keys, "sections": sections,
             "retrieved": [f"#{h.chunk_id} {h.ingredient_key}/{h.section} cos={h.dense} rrf={h.score}" for h in hits]}
    if not hits:
        return {"reply": f"I don't have reliable information on that for *{meds[0].name}*. Please check the pack insert.\n\n"
                         + composition_answer(meds[:1], db), "context": context, "_trace": trace}
    answer, usage = grounded_answer(text, hits, generate)
    trace.update(usage)
    if answer is None:
        return {"reply": f"The label doesn't answer that for *{meds[0].name}*. Please check with a pharmacist or the pack insert.",
                "context": context, "_trace": trace}
    return {"reply": format_answer(answer, hits, _offer(db, pharmacy, meds[0], today)), "context": context, "_trace": trace}


def save_state(state: AgentState, config: RunnableConfig) -> dict:
    db, _ = _deps(config)
    conv = load_conversation(db, state["pharmacy_id"])
    save_conversation(db, conv, state=state.get("state", CS.IDLE), draft=state.get("draft"),
                      context=state.get("context", {}))
    return {"_trace": {"state": state.get("state")}}


# --------------------------------------------------------------------------- graph

def traced(name: str, fn: Callable) -> Callable:
    def node(state: AgentState, config: RunnableConfig) -> dict:
        started = time.perf_counter()
        out = fn(state, config)
        step = {"node": name, "ms": round((time.perf_counter() - started) * 1000, 1)}
        step.update({k: v for k, v in out.pop("_trace", {}).items() if v not in (None, [], {})})
        return {**out, "trace": [step]}
    return node


BRANCHES = {
    "NEW_ORDER": ("build_quote", build_quote), "MODIFY_DRAFT": ("modify", modify),
    "CONFIRM": ("confirm", confirm), "CANCEL": ("cancel", cancel), "ORDER_STATUS": ("status", status),
    "STOCK_QUERY": ("stock", stock), "PRICE_QUERY": ("price", price), "CLARIFY": ("clarify", clarify),
    "GREETING_HELP": ("help", help_node), "UNKNOWN": ("help", help_node),
    "MEDICINE_INFO": ("info", info), "FIND_BY_USE": ("info", info), "SUBSTITUTE": ("info", info),
    "SAFETY": ("info", info),
}


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("load_context", traced("load_context", load_context))
    g.add_node("understand", traced("understand", understand))
    for node_name, fn in {v[0]: v[1] for v in BRANCHES.values()}.items():
        g.add_node(node_name, traced(node_name, fn))
        g.add_edge(node_name, "save_state")
    g.add_node("save_state", traced("save_state", save_state))
    g.set_entry_point("load_context")
    g.add_edge("load_context", "understand")
    g.add_conditional_edges("understand", lambda s: BRANCHES.get(s["intent"], BRANCHES["UNKNOWN"])[0])
    g.add_edge("save_state", END)
    return g.compile()


GRAPH = build_graph()


@dataclass
class AgentResult:
    reply: str
    intent: str | None
    latency_ms: int
    trace: list[dict[str, Any]] = field(default_factory=list)


def run_agent(db: Session, pharmacy_id: int, text: str, *, understander: Understander = llm_understand,
              today: date | None = None, generator: Generator | None = None) -> AgentResult:
    """Handle one incoming message. Flushes; the caller commits."""
    started = time.perf_counter()
    config = {"configurable": {"db": db, "understander": understander, "today": today or date.today(),
                               "generator": generator}}
    out = GRAPH.invoke({"pharmacy_id": pharmacy_id, "message": text, "trace": []}, config)
    return AgentResult(reply=out["reply"], intent=out.get("intent"), trace=out["trace"],
                       latency_ms=round((time.perf_counter() - started) * 1000))
