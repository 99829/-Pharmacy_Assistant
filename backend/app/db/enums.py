"""Fixed lists of allowed values used by the models.

StrEnum members behave like normal strings ("GOLD" == Tier.GOLD), so they are
easy to use in JSON and APIs, but a typo like Tier("GOLDD") raises an error.
"""

from enum import StrEnum


class Tier(StrEnum):
    GOLD = "GOLD"
    SILVER = "SILVER"
    STANDARD = "STANDARD"


class Zone(StrEnum):
    NORTH = "NORTH"
    SOUTH = "SOUTH"
    EAST = "EAST"
    WEST = "WEST"


class MedicineForm(StrEnum):
    TABLET = "TABLET"
    CAPSULE = "CAPSULE"
    SYRUP = "SYRUP"
    SUSPENSION = "SUSPENSION"
    INJECTION = "INJECTION"
    DROPS = "DROPS"
    CREAM = "CREAM"
    INHALER = "INHALER"
    SACHET = "SACHET"


class Category(StrEnum):
    FEVER_PAIN = "FEVER_PAIN"
    ANTIBIOTIC = "ANTIBIOTIC"
    COUGH_COLD = "COUGH_COLD"
    GASTRO = "GASTRO"
    ALLERGY = "ALLERGY"
    DIABETES = "DIABETES"
    CARDIAC = "CARDIAC"
    VITAMINS = "VITAMINS"


class OrderStatus(StrEnum):
    ON_HOLD = "ON_HOLD"  # needs admin approval (credit limit / max quantity)
    PLACED = "PLACED"
    DISPATCHED = "DISPATCHED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Channel(StrEnum):
    SIMULATOR = "SIMULATOR"
    WHATSAPP = "WHATSAPP"
    ADMIN = "ADMIN"


class StockMovementReason(StrEnum):
    ORDER_RESERVED = "ORDER_RESERVED"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    RESTOCK = "RESTOCK"
    ADJUSTMENT = "ADJUSTMENT"


class ConversationState(StrEnum):
    IDLE = "IDLE"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    AWAITING_CLARIFICATION = "AWAITING_CLARIFICATION"


class MessageDirection(StrEnum):
    IN = "IN"  # pharmacy -> bot
    OUT = "OUT"  # bot -> pharmacy


class ActorType(StrEnum):
    AGENT = "AGENT"
    ADMIN = "ADMIN"
    SYSTEM = "SYSTEM"


class AdminRole(StrEnum):
    ADMIN = "ADMIN"
    STAFF = "STAFF"
