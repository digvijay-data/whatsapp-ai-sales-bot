"""Offline evaluation of the bot. Runs in CI without any API key.

    python -m wabot.evaluate            # print a report
    python -m wabot.evaluate --json eval/results.json --min-heldout-accuracy 0.85

Suites:
  intents   accuracy and macro-F1 on a dev set and a held-out set (never used for training or tuning)
  entities  exact-cart accuracy on order sentences (product + quantity)
  faq       Hit@1, Hit@3, MRR on answerable questions, and abstention on out-of-scope questions
  e2e       multi-turn conversations: does the customer end up with the right order / hand-off
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from collections import Counter
from pathlib import Path

import yaml
from sklearn.metrics import accuracy_score, f1_score

from .business import Business, load_business
from .config import DEFAULT_BUSINESS_DIR
from .db import Contact, Database, Lead, Order
from .engine import BotEngine, Inbound
from .nlu import NLU, extract_items
from .rag import KnowledgeBase

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def eval_intents(nlu: NLU, path: Path) -> dict:
    rows = _read_csv(path)
    y_true = [r["intent"] for r in rows]
    y_pred = [nlu.parse(r["text"]).intent for r in rows]
    errors = [{"text": r["text"], "expected": t, "got": p} for r, t, p in zip(rows, y_true, y_pred, strict=True) if t != p]
    return {
        "n": len(rows),
        "accuracy": round(accuracy_score(y_true, y_pred), 4),
        "macro_f1": round(f1_score(y_true, y_pred, average="macro", zero_division=0), 4),
        "errors": errors,
    }


def eval_entities(nlu: NLU, path: Path) -> dict:
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))
    exact, errors = 0, []
    for c in cases:
        got = {i.sku: i.qty for i in extract_items(c["text"], nlu.matcher)}
        want = {k: float(v) for k, v in c["items"].items()}
        if got == want:
            exact += 1
        else:
            errors.append({"text": c["text"], "expected": want, "got": got})
    return {"n": len(cases), "exact_cart_accuracy": round(exact / len(cases), 4), "errors": errors}


def eval_faq(kb: KnowledgeBase, path: Path, min_score: float = 2.5) -> dict:
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))
    answerable = [c for c in cases if c["expect"] != "none"]
    oos = [c for c in cases if c["expect"] == "none"]
    hit1 = hit3 = 0
    rr = 0.0
    errors = []
    for c in answerable:
        hits = kb.search(c["q"], k=3)
        ids = [h.chunk.id for h in hits]
        if ids[:1] == [c["expect"]]:
            hit1 += 1
        if c["expect"] in ids:
            hit3 += 1
            rr += 1 / (ids.index(c["expect"]) + 1)
        else:
            errors.append({"q": c["q"], "expected": c["expect"], "got": ids[:1]})
    answered_ok = sum(1 for c in answerable if kb.answer(c["q"], min_score=min_score)[0] is not None)
    abstained = sum(1 for c in oos if kb.answer(c["q"], min_score=min_score)[0] is None)
    return {
        "n_answerable": len(answerable), "n_out_of_scope": len(oos),
        "hit_at_1": round(hit1 / len(answerable), 4), "hit_at_3": round(hit3 / len(answerable), 4),
        "mrr": round(rr / len(answerable), 4),
        "answer_rate": round(answered_ok / len(answerable), 4),
        "abstain_rate_out_of_scope": round(abstained / len(oos), 4) if oos else None,
        "errors": errors,
    }


def _run_turns(engine: BotEngine, wa_id: str, turns: list[str]) -> list:
    replies = []
    for turn in turns:
        msg = Inbound(wa_id=wa_id, name="Eval User", button_id=turn[1:]) if turn.startswith("#") else Inbound(wa_id=wa_id, text=turn, name="Eval User")
        replies = engine.handle(msg)
    return replies


def eval_conversations(business: Business, path: Path) -> dict:
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))
    passed, turns_to_order, failures = 0, [], []
    for i, case in enumerate(cases):
        db = Database("sqlite://")
        engine = BotEngine(db, business)
        wa_id = f"9190000{i:05d}"
        if case.get("setup_turns"):
            _run_turns(engine, wa_id, case["setup_turns"])
        replies = _run_turns(engine, wa_id, case["turns"])
        exp = case["expect"]
        problems = []
        with db.session() as s:
            orders = s.query(Order).filter(Order.wa_id == wa_id).order_by(Order.id).all()
            contact = s.get(Contact, wa_id)
            lead = s.get(Lead, wa_id)
            last = orders[-1] if orders else None
            checks = {
                "orders": len(orders),
                "total": last.total if last else None,
                "payment": last.payment_method if last else None,
                "status": last.status if last else None,
                "handoff": contact.handoff if contact else None,
                "tier": lead.tier if lead else None,
                "stage": lead.stage if lead else None,
            }
        for key, want in exp.items():
            if key == "reply_contains":
                text = " ".join(r.body for r in replies if r.to is None)
                if want.lower() not in text.lower():
                    problems.append(f"reply missing '{want}'")
            elif checks.get(key) != want:
                problems.append(f"{key}: expected {want}, got {checks.get(key)}")
        if problems:
            failures.append({"name": case["name"], "problems": problems})
        else:
            passed += 1
            if exp.get("orders") and not case.get("setup_turns"):
                turns_to_order.append(len(case["turns"]))
    return {
        "n": len(cases),
        "task_success_rate": round(passed / len(cases), 4),
        "avg_turns_to_order": round(sum(turns_to_order) / len(turns_to_order), 2) if turns_to_order else None,
        "failures": failures,
    }


def latency_ms(engine_factory, n: int = 200) -> dict:
    db = Database("sqlite://")
    engine = engine_factory(db)
    texts = ["hi", "1 kg kaju katli", "delivery charges kitne hai", "cart", "where is my order"]
    times = []
    for k in range(n):
        start = time.perf_counter()
        engine.handle(Inbound(wa_id=f"91888{k % 20:05d}", text=texts[k % len(texts)], name="Perf"))
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    return {"p50_ms": round(times[len(times) // 2], 1), "p95_ms": round(times[int(len(times) * 0.95)], 1)}


def run_all(business_dir: Path = DEFAULT_BUSINESS_DIR, eval_dir: Path = EVAL_DIR, with_latency: bool = True) -> dict:
    business = load_business(business_dir)
    nlu = NLU(business)
    kb = KnowledgeBase.from_dir(business.kb_dir)
    results = {
        "intents_dev": eval_intents(nlu, eval_dir / "intents_dev.csv"),
        "intents_heldout": eval_intents(nlu, eval_dir / "intents_heldout.csv"),
        "entities": eval_entities(nlu, eval_dir / "entities.yaml"),
        "faq": eval_faq(kb, eval_dir / "faq.yaml"),
        "e2e": eval_conversations(business, eval_dir / "conversations.yaml"),
    }
    if with_latency:
        results["latency"] = latency_ms(lambda db: BotEngine(db, business, kb=kb))
    return results


def summary_table(r: dict) -> str:
    lines = [
        "| Suite | Metric | Score |", "|---|---|---|",
        f"| Intent (dev, n={r['intents_dev']['n']}) | accuracy / macro-F1 | {r['intents_dev']['accuracy']:.1%} / {r['intents_dev']['macro_f1']:.3f} |",
        f"| Intent (held-out, n={r['intents_heldout']['n']}) | accuracy / macro-F1 | {r['intents_heldout']['accuracy']:.1%} / {r['intents_heldout']['macro_f1']:.3f} |",
        f"| Order parsing (n={r['entities']['n']}) | exact cart (items + qty) | {r['entities']['exact_cart_accuracy']:.1%} |",
        f"| FAQ retrieval (n={r['faq']['n_answerable']}) | Hit@1 / Hit@3 / MRR | {r['faq']['hit_at_1']:.1%} / {r['faq']['hit_at_3']:.1%} / {r['faq']['mrr']:.3f} |",
        f"| FAQ out-of-scope (n={r['faq']['n_out_of_scope']}) | abstains instead of guessing | {r['faq']['abstain_rate_out_of_scope']:.1%} |",
        f"| End-to-end conversations (n={r['e2e']['n']}) | task success | {r['e2e']['task_success_rate']:.1%} |",
    ]
    if r["e2e"].get("avg_turns_to_order"):
        lines.append(f"| End-to-end conversations | avg. messages to a placed order | {r['e2e']['avg_turns_to_order']} |")
    if "latency" in r:
        lines.append(f"| Engine latency (no LLM) | p50 / p95 per message | {r['latency']['p50_ms']} ms / {r['latency']['p95_ms']} ms |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, help="write full results (with errors) to this file")
    ap.add_argument("--min-heldout-accuracy", type=float, default=0.0)
    ap.add_argument("--min-e2e", type=float, default=0.0)
    ap.add_argument("--no-latency", action="store_true")
    args = ap.parse_args()
    results = run_all(with_latency=not args.no_latency)
    print(summary_table(results))
    for suite in ("intents_dev", "intents_heldout", "entities", "faq"):
        errs = results[suite]["errors"]
        if errs:
            print(f"\n{suite} errors ({len(errs)}):")
            for e in errs[:15]:
                print("  ", e)
    if results["e2e"]["failures"]:
        print("\ne2e failures:")
        for f in results["e2e"]["failures"]:
            print("  ", f)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    counts = Counter()
    if results["intents_heldout"]["accuracy"] < args.min_heldout_accuracy:
        counts["intent"] += 1
    if results["e2e"]["task_success_rate"] < args.min_e2e:
        counts["e2e"] += 1
    if counts:
        raise SystemExit(f"Quality gate failed: {dict(counts)}")


if __name__ == "__main__":
    main()
