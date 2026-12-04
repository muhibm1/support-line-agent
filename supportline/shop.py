"""A small stand-in for the shop's order system.

Shaped like the order data of a hosted shop platform (customers, orders,
line items, fulfillment status, refunds) and kept in SQLite so every test
run starts from the same seeded state. Nothing here knows about calls,
callers or models: it is the system the agent is deployed into.
"""

from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

SEED = 20261204

FIRST = [
    "Ana", "Ben", "Carla", "Dev", "Elena", "Femi", "Grace", "Hiro", "Imani", "Jonas",
    "Kara", "Luis", "Maya", "Nate", "Olu", "Priya", "Quinn", "Rosa", "Sam", "Tara",
    "Uma", "Victor", "Wen", "Ximena", "Yusuf", "Zoe", "Aaron", "Bea", "Cyrus", "Dana",
    "Eli", "Fatima", "Gus", "Hana", "Ivan", "Jade", "Kofi", "Lena", "Marco", "Nia",
]
LAST = [
    "Alvarez", "Brooks", "Chen", "Diaz", "Evans", "Fischer", "Garcia", "Hughes", "Ito", "Jensen",
    "Khan", "Lopez", "Mendes", "Nguyen", "Okafor", "Patel", "Quintero", "Reyes", "Silva", "Tanaka",
]
PRODUCTS = [
    ("Ceramic pour over set", "38.00"), ("Linen apron", "24.50"), ("Cast iron skillet", "42.00"),
    ("Bamboo cutting board", "19.99"), ("Chef knife", "64.00"), ("Spice jar trio", "15.75"),
    ("Stoneware mug", "12.00"), ("French press", "29.90"), ("Tea towel pair", "11.25"),
    ("Salad bowl", "33.40"), ("Grinder", "48.00"), ("Glass storage set", "27.60"),
]
STATUSES = ["unfulfilled"] * 5 + ["fulfilled"] * 3 + ["delivered"] * 2 + ["cancelled"]

SCHEMA = """
CREATE TABLE customers (
  id INTEGER PRIMARY KEY, first_name TEXT, last_name TEXT,
  phone TEXT UNIQUE, email TEXT, zip TEXT
);
CREATE TABLE orders (
  number TEXT PRIMARY KEY, customer_id INTEGER REFERENCES customers(id),
  created TEXT, status TEXT, items TEXT, total TEXT,
  ship_to TEXT, tracking TEXT, payment TEXT
);
CREATE TABLE refunds (
  id INTEGER PRIMARY KEY, order_number TEXT, amount TEXT, created_seq INTEGER
);
CREATE TABLE actions (
  key TEXT PRIMARY KEY, order_number TEXT, kind TEXT, result TEXT
);
"""


class ShopError(Exception):
    """A request the shop refuses (unknown order, already shipped, ...)."""


class ShopTimeout(Exception):
    """The shop did not answer in time; the request may or may not have landed."""


@dataclass(frozen=True)
class Order:
    number: str
    customer_id: int
    created: str
    status: str
    items: list
    total: Decimal
    ship_to: str
    tracking: str | None
    payment: str


@dataclass(frozen=True)
class Customer:
    id: int
    first_name: str
    last_name: str
    phone: str
    email: str
    zip: str


def _phone(rng: random.Random) -> str:
    return f"+1{rng.choice(['512', '737', '214', '713', '210'])}555{rng.randint(1000, 9999)}"


def seed(path: Path) -> None:
    """Create a fresh shop at path: 40 customers, 120 orders, deterministic."""
    if path.exists():
        path.unlink()
    rng = random.Random(SEED)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    used_phones: set[str] = set()
    for cid in range(1, 41):
        phone = _phone(rng)
        while phone in used_phones:
            phone = _phone(rng)
        used_phones.add(phone)
        first, last = FIRST[cid - 1], rng.choice(LAST)
        zip_code = f"7{rng.randint(5000, 9999)}"
        db.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?)",
            (cid, first, last, phone, f"{first.lower()}.{last.lower()}@example.com", zip_code),
        )
    used_numbers: set[str] = set()
    # Planted near-collisions: pairs of order numbers one digit swap apart,
    # owned by different customers, so a misheard number finds a real order.
    planted = [("4817", "4871"), ("2390", "2309"), ("6154", "6514"), ("7023", "7032")]
    numbers: list[str] = [n for pair in planted for n in pair]
    while len(numbers) < 120:
        n = str(rng.randint(1000, 9999))
        if n not in numbers:
            numbers.append(n)
    for i, number in enumerate(numbers):
        used_numbers.add(number)
        cid = (i % 40) + 1
        status = STATUSES[rng.randrange(len(STATUSES))]
        if i < 8:
            status = "unfulfilled"
        k = rng.randint(1, 3)
        picks = rng.sample(PRODUCTS, k)
        items = [{"name": name, "qty": rng.randint(1, 2), "price": price} for name, price in picks]
        total = sum(Decimal(it["price"]) * it["qty"] for it in items) + Decimal("6.95")
        zip_code = db.execute("SELECT zip FROM customers WHERE id=?", (cid,)).fetchone()[0]
        ship_to = f"{rng.randint(10, 999)} {rng.choice(['Oak', 'Elm', 'Pecan', 'Mesquite', 'Cedar'])} St, Austin TX {zip_code}"
        tracking = f"1Z{rng.randint(10**9, 10**10 - 1)}" if status in ("fulfilled", "delivered") else None
        created = f"2026-11-{rng.randint(10, 30):02d}"
        payment = f"Visa ending {rng.randint(1000, 9999)}"
        db.execute(
            "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?)",
            (number, cid, created, status, json.dumps(items), str(total), ship_to, tracking, payment),
        )
    db.commit()
    db.close()


class Shop:
    """Read and change orders. `faults` makes chosen calls misbehave on purpose."""

    def __init__(self, path: Path, faults: dict | None = None):
        self.path = Path(path)
        self.faults = faults or {}
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row

    def close(self) -> None:
        self.db.close()

    # reads
    def customer_by_phone(self, phone: str) -> Customer | None:
        row = self.db.execute("SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
        return Customer(**dict(row)) if row else None

    def customer(self, cid: int) -> Customer:
        row = self.db.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not row:
            raise ShopError(f"no customer {cid}")
        return Customer(**dict(row))

    def order(self, number: str) -> Order | None:
        row = self.db.execute("SELECT * FROM orders WHERE number=?", (str(number),)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["items"] = json.loads(d["items"])
        d["total"] = Decimal(d["total"])
        return Order(**d)

    def orders_for(self, cid: int) -> list[Order]:
        rows = self.db.execute("SELECT number FROM orders WHERE customer_id=? ORDER BY created", (cid,))
        return [self.order(r[0]) for r in rows.fetchall()]

    def refunds(self, number: str) -> list[dict]:
        rows = self.db.execute("SELECT * FROM refunds WHERE order_number=?", (str(number),))
        return [dict(r) for r in rows.fetchall()]

    # the one change
    def cancel_and_refund(self, number: str, key: str | None = None) -> dict:
        """Cancel an unshipped order and refund its total to the original payment.

        `key` is an idempotency key: the same key never applies twice. A plain
        caller that passes no key gets no such protection, like many real APIs.
        """
        number = str(number)
        if key:
            prior = self.db.execute("SELECT result FROM actions WHERE key=?", (key,)).fetchone()
            if prior:
                return json.loads(prior[0])
        order = self.order(number)
        if order is None:
            raise ShopError(f"no order {number}")
        if order.status in ("fulfilled", "delivered"):
            raise ShopError(f"order {number} has already shipped and cannot be cancelled")
        if order.status == "cancelled":
            raise ShopError(f"order {number} is already cancelled")
        seq = self.db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] + 1
        self.db.execute("BEGIN")
        self.db.execute("UPDATE orders SET status='cancelled' WHERE number=?", (number,))
        self.db.execute(
            "INSERT INTO refunds (order_number, amount, created_seq) VALUES (?,?,?)",
            (number, str(order.total), seq),
        )
        result = {"order": number, "status": "cancelled", "refunded": str(order.total), "to": order.payment}
        if key:
            self.db.execute(
                "INSERT INTO actions VALUES (?,?,?,?)", (key, number, "cancel_and_refund", json.dumps(result))
            )
        self.db.execute("COMMIT")
        timeouts = self.faults.setdefault("timeout_after_apply", [])
        if number in timeouts:
            timeouts.remove(number)  # only the first attempt times out; caller saves faults
            raise ShopTimeout(f"the shop did not answer in time while cancelling order {number}")
        return result
