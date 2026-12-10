"""Default business rules, stored in the `settings` table (key -> JSON value).

The seed script writes these. Admins change them later on the Settings page,
and the settings service (Step 1.2) falls back to these if a key is missing.
"""

from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    # % discount by pharmacy tier, applied to the subtotal
    "tier_discounts": {"GOLD": 15, "SILVER": 10, "STANDARD": 0},
    # extra % off when the subtotal reaches the threshold (₹)
    "bulk_discount": {"threshold": 25000, "extra_pct": 2},
    # a single order line above this quantity puts the order ON_HOLD for review
    "max_line_qty": 10000,
    # how long a quote waits for "YES" before it expires
    "draft_ttl_minutes": 30,
    # stock is "expiring soon" within this many days
    "expiry_alert_days": 30,
    "store_info": {
        "name": "Demo Pharma Distributors",
        "phone": "910000000000",
        "email": "orders@demo-distributor.example",
        "gstin": "24DEMO0000D1Z5",  # demo value, not a real GSTIN
        "address": "Demo Industrial Estate, India",
    },
}
