"""Core generator: builds cardholders, cards, merchants, and transactions.

Design notes
- One random.Random(seed) drives every choice, so the same seed always
  produces the same users, ids, timestamps, and amounts. Tests rely on this.
- Normal spending is modeled per user: each user has favorite categories,
  a spend level, a home country, and a usual device.
- Fraud is injected as short "episodes" (a burst of related events) using four
  patterns seen in real card fraud. Each event carries a ground truth label.
  Real issuers learn labels later from chargebacks. Synthetic data lets us
  know them up front, which the ML phase uses for training.
- Some legitimate events look suspicious on purpose (travel abroad, round
  utility bills, late night purchases), so the fraud model has to work for it.
"""

from __future__ import annotations

import heapq
import math
import random
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from faker import Faker

from .geo import haversine_km
from .reference import (
    CATEGORIES,
    CITIES,
    COUNTRIES,
    DESCRIPTION_PREFIXES,
    DEVICES,
    HIGH_RISK_CATEGORIES,
    HOME_COUNTRY_WEIGHTS,
)

DEFAULT_START = datetime(2026, 11, 1, tzinfo=UTC)

FRAUD_PATTERNS = (
    "velocity_burst",
    "impossible_travel",
    "unusual_category",
    "round_amount_testing",
)

# Relative activity by hour of day (0 to 23). Quiet at night, busy at lunch and evening.
HOUR_WEIGHTS = [
    0.15, 0.08, 0.05, 0.04, 0.05, 0.10, 0.25, 0.45, 0.60, 0.70, 0.80, 0.90,
    1.00, 0.95, 0.85, 0.80, 0.85, 0.95, 1.00, 0.95, 0.80, 0.60, 0.40, 0.25,
]  # fmt: skip


# ---------- entities ----------


@dataclass
class User:
    user_id: str
    full_name: str
    email: str
    home_country: str
    signup_date: str
    # Behavior fields drive generation. They are not sent to the API.
    favorite_categories: list[str] = field(repr=False)
    spend_level: float = field(repr=False)
    primary_device: str = field(repr=False)

    def to_api(self) -> dict:
        return {
            "user_id": self.user_id,
            "full_name": self.full_name,
            "email": self.email,
            "home_country": self.home_country,
            "signup_date": self.signup_date,
        }


@dataclass
class Card:
    card_id: str
    user_id: str
    card_number: str
    card_type: str
    issued_at: str

    def to_api(self) -> dict:
        return asdict(self)


@dataclass
class Merchant:
    merchant_id: str
    name: str
    description: str
    category: str
    mcc: str
    country: str

    def to_api(self) -> dict:
        return asdict(self)


def luhn_check_digit(partial: str) -> str:
    """Return the Luhn check digit for a card number without its last digit.

    Card numbers end in a check digit so typos are caught. From the right,
    double every second digit, subtract 9 if the result is over 9, then pick
    the digit that makes the total a multiple of 10.
    """
    total = 0
    for i, ch in enumerate(reversed(partial)):
        d = int(ch)
        if i % 2 == 0:  # these positions get doubled once the check digit is appended
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def is_luhn_valid(number: str) -> bool:
    return luhn_check_digit(number[:-1]) == number[-1]


def money(value: float) -> str:
    """Round to cents and return a string. Strings avoid float drift in JSON."""
    return str(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# ---------- generator ----------


class TransactionGenerator:
    """Builds a reproducible synthetic world and streams transactions from it."""

    def __init__(
        self,
        seed: int = 42,
        n_users: int = 500,
        fraud_share: float = 0.02,
        start: datetime = DEFAULT_START,
        txns_per_user_per_day: float = 1.5,
    ) -> None:
        if not 0 <= fraud_share < 0.5:
            raise ValueError("fraud_share must be between 0 and 0.5")
        self.rng = random.Random(seed)
        self.fake = Faker()
        self.fake.seed_instance(seed)
        self.fraud_share = fraud_share
        self.start = start
        # Mean seconds between candidate events. Hour thinning (see _next_time)
        # rejects some candidates, so scale the gap down by the average weight
        # to keep the real daily volume near txns_per_user_per_day.
        avg_weight = sum(HOUR_WEIGHTS) / len(HOUR_WEIGHTS)
        self.mean_gap_s = 86400 * avg_weight / (n_users * txns_per_user_per_day)

        self.merchants = self._build_merchants()
        self.users = [self._build_user(i) for i in range(1, n_users + 1)]
        self.cards = [card for u in self.users for card in self._build_cards(u)]
        self._cards_by_user: dict[str, list[Card]] = {}
        for c in self.cards:
            self._cards_by_user.setdefault(c.user_id, []).append(c)
        self._users_by_id = {u.user_id: u for u in self.users}
        self._merchants_by_key: dict[tuple[str, str], list[Merchant]] = {}
        for m in self.merchants:
            self._merchants_by_key.setdefault((m.category, m.country), []).append(m)
        # Transactions use their own random stream, seeded by seed and start time.
        # Same seed = same users and cards. A new start time = a fresh batch of
        # transactions (new ids) for those same users, so you can stream more data later.
        self.rng = random.Random(f"{seed}:{start.isoformat()}")

    # ----- reference data -----

    def _uuid(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128), version=4))

    def _build_merchants(self) -> list[Merchant]:
        merchants: list[Merchant] = []
        n = 0
        for cat in CATEGORIES.values():
            for brand in cat.brands:
                # Domestic chains have a few locations each.
                for _ in range(self.rng.randint(2, 4)):
                    n += 1
                    merchants.append(self._make_merchant(n, brand, cat.name, "US"))
        # Countries where cardholders live get every everyday category, so a
        # Canadian buys groceries in Canada. Other countries get what travelers
        # use, plus high risk categories that fraud rings like.
        travel_cats = ["restaurants", "travel", "online_retail", "grocery"]
        everyday = [c for c, v in CATEGORIES.items() if not v.high_risk]
        for country in COUNTRIES:
            if country == "US":
                continue
            local = everyday if country in HOME_COUNTRY_WEIGHTS else travel_cats
            for cat_name in [*local, *HIGH_RISK_CATEGORIES]:
                n += 1
                brand = self.rng.choice(CATEGORIES[cat_name].brands)
                merchants.append(self._make_merchant(n, brand, cat_name, country))
        return merchants

    def _make_merchant(self, n: int, brand: str, category: str, country: str) -> Merchant:
        store_no = self.rng.randint(100, 9999)
        if country == "US":
            city, state = self.rng.choice(CITIES)
            location = f"{city} {state}"
        else:
            location = country
        prefix = self.rng.choice(DESCRIPTION_PREFIXES)
        # Messy statement style text, for example "SQ *TACO HOUSE #4821 AUSTIN TX".
        description = f"{prefix}{brand} #{store_no} {location}"
        return Merchant(
            merchant_id=f"mer_{n:05d}",
            name=brand.title(),
            description=description,
            category=category,
            mcc=CATEGORIES[category].mcc,
            country=country,
        )

    def _build_user(self, i: int) -> User:
        countries, weights = zip(*HOME_COUNTRY_WEIGHTS.items(), strict=True)
        home = self.rng.choices(countries, weights)[0]
        normal = [c for c, v in CATEGORIES.items() if not v.high_risk]
        favorites = self.rng.sample(normal, k=4)
        # Anchor to a fixed date, not self.start, so users stay identical for any start time.
        signup = DEFAULT_START - timedelta(days=self.rng.randint(30, 1500))
        first, last = self.fake.first_name(), self.fake.last_name()
        return User(
            user_id=f"usr_{i:05d}",
            full_name=f"{first} {last}",
            email=f"{first}.{last}{i}@example.com".lower(),
            home_country=home,
            signup_date=signup.date().isoformat(),
            favorite_categories=favorites,
            spend_level=self.rng.lognormvariate(0, 0.35),
            primary_device=self.rng.choice(DEVICES),
        )

    def _build_cards(self, user: User) -> list[Card]:
        cards = []
        for k in range(1, self.rng.choice([1, 1, 1, 2]) + 1):
            # 400000 is a well known test BIN, so numbers can never be real cards.
            partial = "400000" + "".join(str(self.rng.randint(0, 9)) for _ in range(9))
            issued = datetime.fromisoformat(user.signup_date) + timedelta(
                days=self.rng.randint(0, 20)
            )
            cards.append(
                Card(
                    card_id=f"crd_{user.user_id[4:]}_{k}",
                    user_id=user.user_id,
                    card_number=partial + luhn_check_digit(partial),
                    card_type=self.rng.choice(["credit", "credit", "debit"]),
                    issued_at=issued.date().isoformat(),
                )
            )
        return cards

    # ----- helpers -----

    def _merchant(self, category: str, country: str) -> Merchant:
        options = self._merchants_by_key.get((category, country))
        if not options:  # foreign country with no merchant in this category
            options = self._merchants_by_key[(category, "US")]
        return self.rng.choice(options)

    def _amount(self, category: str, scale: float = 1.0) -> float:
        cat = CATEGORIES[category]
        value = self.rng.lognormvariate(math.log(cat.median_amount * scale), cat.sigma)
        return max(0.5, min(value, 9999.0))

    def _event(
        self,
        when: datetime,
        user: User,
        card: Card,
        merchant: Merchant,
        amount: float | str,
        device: str,
        pattern: str | None = None,
        txn_type: str = "purchase",
        original_id: str | None = None,
    ) -> dict:
        return {
            "transaction_id": self._uuid(),
            "card_id": card.card_id,
            "user_id": user.user_id,
            "merchant_id": merchant.merchant_id,
            "amount": amount if isinstance(amount, str) else money(amount),
            "currency": "USD",
            "category": merchant.category,
            "country": merchant.country,
            "device": device,
            "txn_type": txn_type,
            "original_transaction_id": original_id,
            "occurred_at": when.isoformat(timespec="seconds"),
            "label": {"is_fraud": pattern is not None, "fraud_pattern": pattern},
        }

    # ----- normal behavior -----

    def _normal_events(self, when: datetime) -> list[dict]:
        user = self.rng.choice(self.users)
        card = self.rng.choice(self._cards_by_user[user.user_id])
        if self.rng.random() < 0.8:
            category = self.rng.choice(user.favorite_categories)
        else:
            normal = [c for c, v in CATEGORIES.items() if not v.high_risk]
            category = self.rng.choices(normal, [CATEGORIES[c].weight for c in normal])[0]
        # About 3% of legitimate purchases happen abroad (real travel).
        country = user.home_country
        if self.rng.random() < 0.03:
            country = self.rng.choice([c for c in COUNTRIES if c != user.home_country])
        merchant = self._merchant(category, country)
        device = user.primary_device if self.rng.random() < 0.85 else self.rng.choice(DEVICES)
        amount: float | str = self._amount(category, user.spend_level)
        if category == "utilities" and self.rng.random() < 0.4:
            amount = money(round(amount, -1))  # legit round bills, for example 90.00
        purchase = self._event(when, user, card, merchant, amount, device)
        events = [purchase]
        # About 1.5% of purchases are refunded within 10 days.
        if self.rng.random() < 0.015:
            refund_when = when + timedelta(hours=self.rng.uniform(2, 240))
            refund_amount = Decimal(purchase["amount"]) * Decimal(
                str(self.rng.choice([1.0, 1.0, 0.5]))
            )
            events.append(
                self._event(
                    refund_when,
                    user,
                    card,
                    merchant,
                    money(float(refund_amount)),
                    device,
                    txn_type="refund",
                    original_id=purchase["transaction_id"],
                )
            )
        return events

    # ----- fraud patterns -----

    def _fraud_device(self, user: User) -> str:
        return self.rng.choice([d for d in DEVICES if d != user.primary_device])

    def _velocity_burst(self, when: datetime, user: User, card: Card) -> list[dict]:
        """Many quick online purchases on one card within minutes."""
        device = self._fraud_device(user)
        events = []
        t = when
        for _ in range(self.rng.randint(6, 12)):
            t += timedelta(seconds=self.rng.uniform(10, 60))
            cat = self.rng.choice(["online_retail", "electronics", "gift_cards"])
            merchant = self._merchant(cat, "US")
            amount = self.rng.uniform(20, 200)
            events.append(self._event(t, user, card, merchant, amount, device, "velocity_burst"))
        return events

    def _impossible_travel(self, when: datetime, user: User, card: Card) -> list[dict]:
        """A real purchase at home, then the same card far away minutes later."""
        home_cat = self.rng.choice(user.favorite_categories)
        real = self._event(
            when,
            user,
            card,
            self._merchant(home_cat, user.home_country),
            self._amount(home_cat, user.spend_level),
            user.primary_device,
        )
        # Pick a country at least 5,000 km away: no flight covers that in an hour.
        home_xy = COUNTRIES[user.home_country]
        far = [c for c, xy in COUNTRIES.items() if haversine_km(home_xy, xy) > 5000]
        country = self.rng.choice(far)
        events = [real]
        t = when
        for _ in range(self.rng.randint(1, 3)):
            t += timedelta(minutes=self.rng.uniform(5, 60))
            # Only categories that foreign merchants carry, so the country really is far away.
            cat = self.rng.choice(["online_retail", "restaurants", "travel", *HIGH_RISK_CATEGORIES])
            merchant = self._merchant(cat, country)
            amount = self._amount(cat, 1.5)
            device = self._fraud_device(user)
            events.append(self._event(t, user, card, merchant, amount, device, "impossible_travel"))
        return events

    def _unusual_category(self, when: datetime, user: User, card: Card) -> list[dict]:
        """Large spend in a risky category the user never shops in, at night."""
        night = when.replace(hour=self.rng.randint(1, 4), minute=self.rng.randint(0, 59))
        if night < when:  # never schedule into the past, or events would come out of order
            night += timedelta(days=1)
        cat = self.rng.choice(HIGH_RISK_CATEGORIES)
        events = []
        t = night
        for _ in range(self.rng.randint(1, 3)):
            t += timedelta(minutes=self.rng.uniform(1, 30))
            merchant = self._merchant(cat, self.rng.choice(["US", user.home_country]))
            amount = self._amount(cat, 2.5)
            device = self._fraud_device(user)
            events.append(self._event(t, user, card, merchant, amount, device, "unusual_category"))
        return events

    def _round_amount_testing(self, when: datetime, user: User, card: Card) -> list[dict]:
        """Tiny test charges to check the card works, then large round amounts."""
        device = self._fraud_device(user)
        events = []
        t = when
        for amt in self.rng.sample(["1.00", "2.00", "5.00", "1.50"], k=self.rng.randint(1, 3)):
            t += timedelta(minutes=self.rng.uniform(1, 10))
            merchant = self._merchant("online_retail", "US")
            events.append(self._event(t, user, card, merchant, amt, device, "round_amount_testing"))
        for _ in range(self.rng.randint(1, 2)):
            t += timedelta(minutes=self.rng.uniform(5, 45))
            cat = self.rng.choice(["electronics", "gift_cards"])
            amount = self.rng.choice(["500.00", "1000.00", "1500.00", "2000.00", "2500.00"])
            events.append(
                self._event(
                    t, user, card, self._merchant(cat, "US"), amount, device, "round_amount_testing"
                )
            )
        return events

    def _fraud_episode(self, when: datetime, pattern: str) -> list[dict]:
        user = self.rng.choice(self.users)
        card = self.rng.choice(self._cards_by_user[user.user_id])
        builder = {
            "velocity_burst": self._velocity_burst,
            "impossible_travel": self._impossible_travel,
            "unusual_category": self._unusual_category,
            "round_amount_testing": self._round_amount_testing,
        }[pattern]
        return builder(when, user, card)

    # ----- public API -----

    def _next_time(self, t: datetime) -> datetime:
        """Advance the clock. Thinning by hour weight gives a daily rhythm."""
        while True:
            t += timedelta(seconds=self.rng.expovariate(1 / self.mean_gap_s))
            if self.rng.random() < HOUR_WEIGHTS[t.hour]:
                return t

    def transactions(self, count: int) -> Iterator[dict]:
        """Yield `count` transactions in time order.

        Episodes and refunds create events in the future, so events wait in a
        min-heap keyed by time and come out in order.
        """
        heap: list[tuple[datetime, int, dict]] = []
        seq = 0  # tie breaker so the heap never compares dicts
        fraud_events = 0
        made = 0
        emitted = 0
        clock = self.start
        while emitted < count:
            clock = self._next_time(clock)
            # Start a fraud episode while fraud is below its target share.
            if fraud_events < self.fraud_share * (made + 1) and self.rng.random() < 0.5:
                batch = self._fraud_episode(clock, self.rng.choice(FRAUD_PATTERNS))
            else:
                batch = self._normal_events(clock)
            for ev in batch:
                heapq.heappush(heap, (datetime.fromisoformat(ev["occurred_at"]), seq, ev))
                seq += 1
                made += 1
                fraud_events += ev["label"]["is_fraud"]
            # Release events that are safely in the past of the clock.
            while heap and heap[0][0] <= clock and emitted < count:
                yield heapq.heappop(heap)[2]
                emitted += 1
        # Any events still in the heap are beyond the requested count.

    def user(self, user_id: str) -> User:
        return self._users_by_id[user_id]
