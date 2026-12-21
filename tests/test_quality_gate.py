"""The evaluation suites as a CI gate. Thresholds sit a little below the current scores (see README)."""

from wabot.evaluate import run_all


def test_quality_gate():
    r = run_all(with_latency=False)
    assert r["intents_heldout"]["accuracy"] >= 0.80
    assert r["intents_dev"]["accuracy"] >= 0.90
    assert r["entities"]["exact_cart_accuracy"] >= 0.95
    assert r["faq"]["hit_at_3"] >= 0.90
    assert r["faq"]["abstain_rate_out_of_scope"] >= 0.5
    assert r["e2e"]["task_success_rate"] == 1.0, r["e2e"]["failures"]
