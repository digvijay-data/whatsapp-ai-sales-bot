"""Loads the business profile (catalog, delivery rules, payment) from YAML."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    price: float
    unit: str  # "kg" or "pc"
    aliases: tuple[str, ...]
    shelf_life_days: int
    storage: str
    allergens: tuple[str, ...]
    pairs_with: str | None = None

    def price_label(self, currency: str = "₹") -> str:
        if self.unit == "kg":
            return f"{currency}{self.price:,.0f}/kg"
        return f"{currency}{self.price:,.0f}/pc"

    def default_qty(self) -> float:
        return 0.5 if self.unit == "kg" else (1 if self.category == "gifting" else 5)


@dataclass
class Business:
    name: str
    short_name: str
    city: str
    tagline: str
    hours: str
    currency: str
    delivery_fee: float
    free_delivery_above: float
    min_order: float
    pincodes: dict[str, str]
    slots: list[dict]
    upi_id: str
    payee_name: str
    payment_methods: list[str]
    owner_wa_id: str
    categories: dict[str, str]
    products: list[Product]
    kb_dir: Path
    by_sku: dict[str, Product] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_sku = {p.sku: p for p in self.products}

    def products_in(self, category: str) -> list[Product]:
        return [p for p in self.products if p.category == category]

    def area_for(self, pincode: str) -> str | None:
        return self.pincodes.get(pincode)

    def slot_label(self, slot_id: str) -> str | None:
        return next((s["label"] for s in self.slots if s["id"] == slot_id), None)

    def delivery_charge(self, subtotal: float) -> float:
        return 0.0 if subtotal >= self.free_delivery_above else self.delivery_fee


def load_business(business_dir: Path) -> Business:
    data = yaml.safe_load((Path(business_dir) / "business.yaml").read_text(encoding="utf-8"))
    products = [
        Product(
            sku=p["sku"],
            name=p["name"],
            category=p["category"],
            price=float(p["price"]),
            unit=p["unit"],
            aliases=tuple(a.lower() for a in p.get("aliases", [])),
            shelf_life_days=int(p.get("shelf_life_days", 0)),
            storage=p.get("storage", "room"),
            allergens=tuple(p.get("allergens", [])),
            pairs_with=p.get("pairs_with"),
        )
        for p in data["products"]
    ]
    d, pay = data["delivery"], data["payment"]
    return Business(
        name=data["name"],
        short_name=data.get("short_name", data["name"]),
        city=data["city"],
        tagline=data.get("tagline", ""),
        hours=data.get("hours", ""),
        currency=data.get("currency", "₹"),
        delivery_fee=float(d["fee"]),
        free_delivery_above=float(d["free_above"]),
        min_order=float(d.get("min_order", 0)),
        pincodes={str(k): v for k, v in d["pincodes"].items()},
        slots=list(d["slots"]),
        upi_id=pay["upi_id"],
        payee_name=pay["payee_name"],
        payment_methods=list(pay["methods"]),
        owner_wa_id=str(data.get("owner", {}).get("wa_id", "")),
        categories=dict(data["categories"]),
        products=products,
        kb_dir=Path(business_dir) / "kb",
    )


@lru_cache
def get_business(business_dir: str | None = None) -> Business:
    from .config import get_settings

    return load_business(Path(business_dir) if business_dir else get_settings().business_dir)
