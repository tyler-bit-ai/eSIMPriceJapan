"""Accuracy floor on the hand-labelled titles (tests/fixtures/golden_labels.jsonl, see tools/eval_golden.py).

A new rule may move a case or two; a drop below the floor means the rule broke something that used to work.
"""
from tools.eval_golden import score

FLOOR = 0.97


def test_golden_accuracy():
    result, misses = score()
    low = {f: f"{k}/{n}" for f, (k, n) in result.items() if k / n < FLOOR}
    assert not low, f"below {FLOOR:.0%}: {low}\n" + "\n".join(misses)
