"""Synthetic but realistic demo traffic: ~300 customers over 30 days, driven through the real engine.

Every message goes through the same NLU, checkout and lead-scoring code as a live WhatsApp message, so
the dashboard numbers are produced by the bot itself, not typed in. Run:

    python -m wabot.demo --customers 300 --reset
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta

from sqlalchemy import select

from .business import Business
from .db import Order, utcnow
from .engine import BotEngine, Inbound
from .service import BotService

FIRST = ["Aarav", "Priya", "Rohit", "Neha", "Amit", "Sana", "Vikas", "Pooja", "Rahul", "Anjali", "Imran", "Kavya", "Saurabh",
         "Shreya", "Mohit", "Ayesha", "Deepak", "Ritika", "Harsh", "Nidhi", "Faizan", "Meera", "Arjun", "Tanvi", "Kunal", "Zoya",
         "Gaurav", "Simran", "Varun", "Isha", "Manish", "Rekha", "Sunil", "Anita", "Yash", "Divya"]
LAST = ["Sharma", "Verma", "Srivastava", "Gupta", "Khan", "Mishra", "Tiwari", "Singh", "Agarwal", "Yadav", "Pandey", "Siddiqui",
        "Rastogi", "Kapoor", "Saxena", "Awasthi", "Rizvi", "Shukla"]
STREETS = ["Vipul Khand", "Patrakarpuram", "Sector C", "Kapoorthala Complex", "Jopling Road", "Butler Colony", "Sector 14",
           "Ram Ram Bank Chauraha", "Ashiyana Colony", "Viram Khand", "Nirala Nagar", "Sector H", "Lalbagh", "Rajajipuram"]

ORDER_TEMPLATES_HI = [
    "{q} {p} chahiye", "{q} {p} bhej do", "bhaiya {q} {p} aur {q2} {p2}", "mujhe {q} {p} order karna hai", "{q} {p} dena",
]
ORDER_TEMPLATES_EN = ["I want {q} {p}", "please send {q} {p}", "{q} {p} and {q2} {p2}", "order {q} {p}", "{q} {p}"]
FAQS = ["cod hai kya", "delivery charges kitne hai", "do you deliver to gomti nagar", "shop kab khulti hai", "is it eggless",
        "kaju katli kitne din chalegi", "sugar free mithai milti hai", "can i pay by gpay", "same day delivery possible",
        "refund kitne din me aata hai", "are you open on sunday", "rasgulla fridge me rakhna hai kya", "minimum order kitna hai",
        "do you ship outside lucknow", "kya aap ghee me banate ho", "jain samosa milega"]
BULK = ["shaadi ke liye 40 kg mithai chahiye", "we need 150 diwali gift boxes for our office", "corporate gifting with company logo",
        "birthday party ke liye 15 kg mithai", "wholesale rate for namkeen"]
COMPLAINTS = ["gulab jamun khatte the", "box was damaged when it arrived", "wrong item delivered", "delivery bahut late aayi"]
QTY_KG = ["1 kg", "aadha kilo", "500 g", "2 kg", "250 gm", "1kg", "dedh kilo"]
QTY_PC = {"SM01": ["10", "12", "20", "6"], "KC02": ["10", "8", "15"], "GB01": ["1", "2", "3"], "GB02": ["1", "2", "5"]}


class Sim:
    def __init__(self, engine: BotEngine, rng: random.Random):
        self.engine, self.rng = engine, rng

    def run(self, wa_id: str, name: str, turns: list[str], start: datetime) -> datetime:
        now = start
        for turn in turns:
            msg = Inbound(wa_id, name=name, button_id=turn[1:]) if turn.startswith("#") else Inbound(wa_id, text=turn, name=name)
            self.engine.handle(msg, now=now)
            now += timedelta(seconds=self.rng.randint(8, 90))
        return now


def _pick_items(biz: Business, rng: random.Random, hinglish: bool) -> str:
    weights = {"KK01": 9, "GL01": 6, "RG01": 5, "SP01": 3, "ML01": 6, "BL01": 4, "MP01": 3, "KC01": 3, "SF01": 2, "AL01": 4,
               "KM01": 3, "SM01": 7, "KC02": 5, "MT01": 2, "NC01": 2, "AC01": 1, "RU01": 1, "GB01": 4, "GB02": 4}
    skus = rng.sample(list(weights), k=2, counts=list(weights.values())) if rng.random() < 0.6 else \
        rng.choices(list(weights), weights=list(weights.values()), k=2)

    def phrase(sku: str) -> tuple[str, str]:
        p = biz.by_sku[sku]
        alias = rng.choice(p.aliases[:3])
        q = rng.choice(QTY_PC[sku]) if sku in QTY_PC else rng.choice(QTY_KG)
        return q, alias

    (q, p), (q2, p2) = phrase(skus[0]), phrase(skus[1])
    if skus[0] == skus[1]:
        tpl = [x for x in (ORDER_TEMPLATES_HI if hinglish else ORDER_TEMPLATES_EN) if "{p2}" not in x]
    else:
        tpl = ORDER_TEMPLATES_HI if hinglish else ORDER_TEMPLATES_EN
    return rng.choice(tpl).format(q=q, p=p, q2=q2, p2=p2)


def checkout_turns(biz: Business, rng: random.Random, hinglish: bool, saved: bool = False) -> list[str]:
    pincode = rng.choice(list(biz.pincodes))
    address = f"{rng.randint(1, 600)}/{rng.randint(1, 40)}, {rng.choice(STREETS)}, {biz.pincodes[pincode]}"
    turns = ["#checkout"]
    if saved:
        turns.append("#addr:saved")
    else:
        turns += [pincode if rng.random() < 0.7 else f"pincode {pincode}", address]
    if rng.random() < 0.15:
        turns.insert(2, rng.choice(["delivery charge kitna hai?", "cod hai kya?", "can i pay by upi?"]))
    turns.append(f"#slot:{rng.choice(biz.slots)['id']}")
    turns.append("#pay:upi" if rng.random() < 0.35 else ("cod" if hinglish and rng.random() < 0.3 else "#pay:cod"))
    turns.append("haan" if hinglish and rng.random() < 0.4 else "#confirm")
    return turns


def simulate(svc: BotService, customers: int = 300, days: int = 30, seed: int = 7) -> dict:
    rng = random.Random(seed)
    biz, engine = svc.business, svc.engine
    sim = Sim(engine, rng)
    end = utcnow().replace(microsecond=0)
    personas = ["buyer", "browser", "abandoner", "faq", "upi_buyer", "repeat", "bulk", "complaint", "outside"]
    weights = [26, 22, 15, 12, 8, 9, 3, 3, 2]
    counts: dict[str, int] = {}
    for _ in range(customers):
        persona = rng.choices(personas, weights=weights)[0]
        counts[persona] = counts.get(persona, 0) + 1
        wa_id = f"9198{rng.randint(10_000_000, 99_999_999)}"
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        hinglish = rng.random() < 0.6
        # more traffic in the evenings and towards the end (festive season)
        day_offset = days * (1 - rng.random() ** 1.6)
        start = end - timedelta(days=days) + timedelta(days=day_offset)
        start = start.replace(hour=rng.choice([10, 11, 12, 13, 16, 17, 18, 19, 19, 20, 20, 21]), minute=rng.randint(0, 59))
        if start > end:
            start = end - timedelta(hours=rng.randint(1, 6))
        greet = rng.choice(["hi", "hello", "namaste", "hii bhaiya", "good evening"])
        order_text = _pick_items(biz, rng, hinglish)
        if persona in ("buyer", "upi_buyer"):
            turns = ([greet] if rng.random() < 0.6 else []) + [order_text] + checkout_turns(biz, rng, hinglish)
            if persona == "upi_buyer":
                turns[-2] = "#pay:upi"
        elif persona == "browser":
            p = rng.choice(biz.products)
            turns = [greet, rng.choice(["menu", "#menu"]), f"#cat:{p.category}", f"#prod:{p.sku}"]
            if rng.random() < 0.4:
                turns.append(rng.choice([f"{p.aliases[0]} ka rate kya hai", f"price of {p.aliases[0]}"]))
        elif persona == "abandoner":
            turns = [greet, order_text] + (["#checkout"] if rng.random() < 0.5 else [])
        elif persona == "faq":
            turns = rng.sample(FAQS, k=rng.randint(1, 2)) + (["thanks"] if rng.random() < 0.5 else [])
        elif persona == "repeat":
            turns = [order_text] + checkout_turns(biz, rng, hinglish)
            when = sim.run(wa_id, name, turns, start - timedelta(days=rng.randint(5, 12)))
            start = max(start, when + timedelta(days=3))
            turns = ["hi", "#repeat"] + checkout_turns(biz, rng, hinglish, saved=True)
        elif persona == "bulk":
            turns = [greet, rng.choice(BULK)]
        elif persona == "complaint":
            turns = [rng.choice(COMPLAINTS)]
        else:  # outside the delivery area
            turns = [order_text, "#checkout", "226301", "ok thanks"]
        sim.run(wa_id, name, turns, min(start, end))

    # Move older orders along the delivery pipeline, as the shop would
    with svc.db.session() as s:
        for o in s.scalars(select(Order)).all():
            age = end - o.created_at
            if o.status == "cancelled":
                continue
            if o.status == "awaiting_payment":
                o.status = "confirmed" if rng.random() < 0.85 or age < timedelta(hours=2) else "cancelled"
            if age > timedelta(days=1) and o.status == "confirmed":
                o.status = "delivered" if rng.random() < 0.97 else "cancelled"
            elif age > timedelta(hours=5) and o.status == "confirmed":
                o.status = rng.choice(["preparing", "out_for_delivery", "delivered"])
        s.commit()
    while svc.flush_outbox()["delivered"]:
        pass
    return counts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=300)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()
    svc = BotService()
    if args.reset:
        svc.db.reset()
    counts = simulate(svc, args.customers, args.days, args.seed)
    print("Simulated personas:", counts)


if __name__ == "__main__":
    main()
