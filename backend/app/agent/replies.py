"""Reply templates: pure functions, no LLM. Every number comes from the services."""

from __future__ import annotations

from decimal import Decimal

from app.db.enums import OrderStatus
from app.db.models import Order
from app.services.pricing import Quote


def inr(amount: Decimal | int | float) -> str:
    """Indian grouping: 123456.5 -> '₹1,23,456.50'."""
    amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    sign = "-" if amount < 0 else ""
    whole, paise = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join([head, *groups, tail]) if head else ",".join([*groups, tail])
    return f"{sign}₹{whole}.{paise}"


def _notes(notes: list[str]) -> str:
    return "".join(f"{n}\n" for n in notes) + ("\n" if notes else "")


def quote(q: Quote, notes: list[str] = ()) -> str:
    lines = [f"• {line.name} × {line.quantity} = {inr(line.line_total)}" for line in q.lines]
    discount = ""
    if q.discount_amount:
        discount = f"Discount ({q.discount_pct}%{' incl. bulk' if q.bulk_applied else ''}): -{inr(q.discount_amount)}\n"
    return (
        f"{_notes(list(notes))}🧾 *Your quote*\n" + "\n".join(lines) + "\n\n"
        f"Subtotal: {inr(q.subtotal)}\n{discount}GST: {inr(q.gst_amount)}\n"
        f"*Total: {inr(q.total_amount)}*\n\n"
        "Reply *YES* to place the order, or tell me what to change."
    )


def order_placed(order: Order) -> str:
    if order.status == OrderStatus.ON_HOLD:
        return (f"📝 Order *{order.order_number}* received ({inr(order.total_amount)}).\n"
                "It needs a quick review by our team before dispatch. We'll update you soon.")
    return (f"✅ Order *{order.order_number}* placed!\nTotal: {inr(order.total_amount)}\n"
            "We'll message you when it's dispatched.")


STATUS_TEXT = {
    OrderStatus.ON_HOLD: "under review by our team",
    OrderStatus.PLACED: "placed, being packed",
    OrderStatus.DISPATCHED: "dispatched 🚚, on the way",
    OrderStatus.DELIVERED: "delivered ✅",
    OrderStatus.CANCELLED: "cancelled",
}


def order_status(order: Order) -> str:
    return (f"📦 Order *{order.order_number}* ({inr(order.total_amount)}) is "
            f"{STATUS_TEXT[order.status]}.\nPlaced on {order.placed_at:%d %b %Y}.")


def no_orders() -> str:
    return "You don't have any orders yet. Send me a list to place one, e.g. *need 10 dolo 650*."


def order_not_found(ref: str) -> str:
    return f"I couldn't find order {ref} for your pharmacy. Please check the number."


def stock_answer(rows: list[tuple[str, str]], notes: list[str] = ()) -> str:
    icon = {"Available": "🟢", "Low": "🟡", "Out of stock": "🔴"}
    body = "\n".join(f"{icon[s]} {name}: {s}" for name, s in rows)
    return _notes(list(notes)) + (body or "Tell me which medicine to check.")


def price_answer(rows: list[tuple[str, Decimal, Decimal, Decimal]], notes: list[str] = ()) -> str:
    """rows: (name, your price per pack incl. GST, discount %, MRP or 0)."""
    body = "\n".join(
        f"• {name}: {inr(price)} per pack incl. GST"
        + (f" ({pct}% off)" if pct else "") + (f", MRP {inr(mrp)}" if mrp else "")
        for name, price, pct, mrp in rows
    )
    return _notes(list(notes)) + (body or "Tell me which medicine's rate you need.")


def clarification(raw: str, options: list[str]) -> str:
    listed = "\n".join(f"{i}) {name}" for i, name in enumerate(options, 1))
    return f"Which one did you mean for *{raw}*?\n{listed}\n\nReply with the number."


def not_stocked(raw: str, suggestions: list[str]) -> str:
    hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
    return f"❌ We don't stock '{raw}'.{hint}"


def partial_stock(name: str, available: int, asked: int) -> str:
    return f"⚠️ Only {available} of {asked} {name} available, so the quote uses {available}."


def out_of_stock(name: str) -> str:
    return f"🔴 {name} is out of stock right now, so it's left out."


def nothing_to_quote(notes: list[str]) -> str:
    return _notes(notes) + "Nothing left to quote. Send me the items again?"


def not_registered() -> str:
    return "This number isn't registered with us. Please contact your distributor to get started."


def help_menu(name: str) -> str:
    return (
        f"🙏 Namaste {name}! I can help you with:\n"
        "• *Order*: need 20 dolo 650, 10 pan 40\n"
        "• *Status*: where is my order / status 125\n"
        "• *Stock*: azee 500 hai kya?\n"
        "• *Rate*: pan 40 rate?\n"
        "• *Cancel*: cancel order 125"
    )


def not_understood(name: str) -> str:
    return "Sorry, I didn't get that.\n\n" + help_menu(name)


def nothing_to_confirm() -> str:
    return "There's no order waiting for confirmation. Send me your list to start one."


def draft_expired() -> str:
    return "⏰ Your previous quote expired (30 min), so prices and stock may have changed."


def draft_cancelled() -> str:
    return "👍 Okay, I've discarded that quote."


def order_cancelled(order: Order) -> str:
    return f"❌ Order *{order.order_number}* has been cancelled and won't be dispatched."


def cannot_cancel(order: Order) -> str:
    return (f"Order *{order.order_number}* is already {STATUS_TEXT[order.status]}, so it can't be "
            "cancelled on chat. Please call us.")


def no_draft_to_modify() -> str:
    return "There's no quote to change right now. Send me your list to start one."


def info_coming_soon() -> str:
    return "ℹ️ Medicine information answers are coming soon. For now I can take orders, check stock and rates."


def error() -> str:
    return "😓 Something went wrong on our side. Please try again in a minute."
