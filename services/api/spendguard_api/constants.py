"""Allowed values shared by validation, rules, and GraphQL."""

CATEGORIES = (
    "grocery",
    "restaurants",
    "gas",
    "online_retail",
    "travel",
    "electronics",
    "entertainment",
    "utilities",
    "health",
    "gift_cards",
    "crypto",
    "wire_transfer",
    "gambling",
)
HIGH_RISK_CATEGORIES = frozenset({"gift_cards", "crypto", "wire_transfer", "gambling"})
DEVICES = ("ios_app", "android_app", "web_desktop", "web_mobile", "pos_terminal")
TXN_TYPES = ("purchase", "refund")
CARD_TYPES = ("credit", "debit")
CARD_STATUSES = ("active", "blocked")
REVIEW_STATUSES = ("none", "pending", "approved", "flagged")
ROLES = ("analyst", "admin")
