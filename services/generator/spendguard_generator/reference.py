"""Static reference data: countries, merchant categories, and name templates.

Everything here is made up. Values are tuned so the data looks plausible
(grocery is frequent and cheap, travel is rare and expensive), which matters
for the dashboards and the fraud model later.
"""

from dataclasses import dataclass

# Country code -> (latitude, longitude) of a central city.
# Coordinates let us compute travel distance for the impossible travel pattern.
COUNTRIES: dict[str, tuple[float, float]] = {
    "US": (40.71, -74.01),  # New York
    "CA": (43.65, -79.38),  # Toronto
    "MX": (19.43, -99.13),  # Mexico City
    "GB": (51.51, -0.13),  # London
    "FR": (48.86, 2.35),  # Paris
    "DE": (52.52, 13.40),  # Berlin
    "BR": (-23.55, -46.63),  # Sao Paulo
    "NG": (6.52, 3.38),  # Lagos
    "IN": (19.08, 72.88),  # Mumbai
    "JP": (35.68, 139.69),  # Tokyo
    "AU": (-33.87, 151.21),  # Sydney
    "RU": (55.76, 37.62),  # Moscow
}

# Where cardholders live. Weighted toward the US, like a US issuer.
HOME_COUNTRY_WEIGHTS: dict[str, float] = {"US": 0.85, "CA": 0.06, "GB": 0.04, "MX": 0.05}

DEVICES = ["ios_app", "android_app", "web_desktop", "web_mobile", "pos_terminal"]

# US style city and state pairs used in merchant descriptions.
CITIES = [
    ("NEW YORK", "NY"),
    ("BROOKLYN", "NY"),
    ("CHICAGO", "IL"),
    ("AUSTIN", "TX"),
    ("HOUSTON", "TX"),
    ("SEATTLE", "WA"),
    ("OAKLAND", "CA"),
    ("LOS ANGELES", "CA"),
    ("MIAMI", "FL"),
    ("DENVER", "CO"),
    ("BOSTON", "MA"),
    ("ATLANTA", "GA"),
]


@dataclass(frozen=True)
class Category:
    """A merchant category and how spend in it behaves."""

    name: str
    mcc: str  # Merchant Category Code, the 4 digit code card networks use
    median_amount: float  # typical ticket size in USD
    sigma: float  # spread of the log-normal amount distribution
    weight: float  # how often a normal cardholder shops here
    high_risk: bool  # fraudsters favor these (easy to cash out)
    brands: tuple[str, ...]  # merchant name stems


CATEGORIES: dict[str, Category] = {
    c.name: c
    for c in [
        Category(
            "grocery",
            "5411",
            45,
            0.6,
            0.22,
            False,
            ("FRESH MART", "GREEN BASKET", "CORNER GROCER", "VALLEY FOODS", "HARVEST MARKET"),
        ),
        Category(
            "restaurants",
            "5812",
            28,
            0.7,
            0.20,
            False,
            (
                "BLUE BOTTLE CAFE",
                "TACO HOUSE",
                "PIZZA PALACE",
                "NOODLE BAR",
                "BURGER STOP",
                "SUSHI GO",
            ),
        ),
        Category(
            "gas",
            "5541",
            40,
            0.4,
            0.12,
            False,
            ("FUEL STOP", "QUICK GAS", "ROADSIDE FUEL", "PETRO PLUS"),
        ),
        Category(
            "online_retail",
            "5942",
            55,
            0.9,
            0.14,
            False,
            ("SHOPNOW", "MEGASTORE ONLINE", "BOXDROP", "CLICKCART"),
        ),
        Category(
            "travel",
            "4511",
            320,
            0.8,
            0.03,
            False,
            ("SKYWAY AIRLINES", "GRAND HOTEL", "RIDE SHARE", "TRAIN LINES"),
        ),
        Category(
            "electronics",
            "5732",
            180,
            0.9,
            0.04,
            False,
            ("TECH DEPOT", "GADGET WORLD", "BYTE SHOP"),
        ),
        Category(
            "entertainment",
            "7832",
            25,
            0.6,
            0.07,
            False,
            ("CINEMA CITY", "STREAMFLIX", "GAME ZONE", "CONCERT HALL"),
        ),
        Category(
            "utilities",
            "4900",
            95,
            0.4,
            0.05,
            False,
            ("CITY POWER", "WATERWORKS", "FIBERNET", "MOBILE TEL"),
        ),
        Category(
            "health", "5912", 35, 0.7, 0.08, False, ("WELL PHARMACY", "CARE CLINIC", "VITAL DRUG")
        ),
        Category(
            "gift_cards", "5947", 100, 0.5, 0.02, True, ("GIFT HUB", "CARD MALL", "EGIFT DIRECT")
        ),
        Category(
            "crypto", "6051", 250, 0.9, 0.01, True, ("COINSWAP", "BLOCK EXCHANGE", "CRYPTO NOW")
        ),
        Category(
            "wire_transfer",
            "4829",
            400,
            0.8,
            0.01,
            True,
            ("FAST WIRE", "GLOBAL REMIT", "MONEY SEND"),
        ),
        Category(
            "gambling", "7995", 80, 0.9, 0.01, True, ("LUCKY BET", "ACE CASINO", "SPORTS WAGER")
        ),
    ]
}

HIGH_RISK_CATEGORIES = [name for name, c in CATEGORIES.items() if c.high_risk]

# Payment processor prefixes make descriptions messy, like real statements.
# Phase 6 uses embeddings to map these messy strings back to a category.
DESCRIPTION_PREFIXES = ["", "", "", "SQ *", "TST* ", "PAYPAL *", "POS ", "DEBIT "]
