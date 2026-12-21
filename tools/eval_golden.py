"""Score app/plan_spec.py against tests/fixtures/golden_labels.jsonl (hand labels from listing titles).

    python -m tools.eval_golden            # per-field accuracy + unknown rates
    python -m tools.eval_golden --errors   # also list every miss

Labels are what the title says (a "?" label was ambiguous and is not scored). Keep identical in eSIMPriceJapan
and eSIMPriceUSA; only HOME differs.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from app.plan_spec import classify

HOME = Path(__file__).resolve().parents[1].name == "eSIMPriceUSA" and "us" or "jp"
GOLDEN = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "golden_labels.jsonl"
FIELDS = ("target", "data_kind", "carriers", "network", "has_phone_number", "plan_scope")


def predict(item: dict) -> dict:
    s = classify(item["title"], data_amount=item.get("data_amount"), target_country=item["country"], home_country=HOME)
    return {
        "target": "off" if s.destination.startswith("off") else "ok",
        "data_kind": s.data_kind, "carriers": s.carriers, "network": s.network_type,
        "has_phone_number": "null" if s.has_phone_number is None else s.has_phone_number,
        "plan_scope": s.plan_scope,
    }


def score(path: Path = GOLDEN) -> tuple[dict[str, tuple[int, int]], list[str]]:
    ok, n, misses = Counter(), Counter(), []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        item = json.loads(line)
        want, got = item["label"], predict(item)
        for f in FIELDS:
            if f not in want or (f != "target" and want["target"] != "ok"):
                continue
            n[f] += 1
            if got[f] == want[f]:
                ok[f] += 1
            else:
                misses.append(f"#{i} {item['country']} {f}: want {want[f]} got {got[f]} | {item['title'][:90]}")
    return {f: (ok[f], n[f]) for f in FIELDS if n[f]}, misses


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--errors", action="store_true")
    p.add_argument("--file", type=Path, default=GOLDEN)
    a = p.parse_args(argv)
    result, misses = score(a.file)
    for f, (k, n) in result.items():
        print(f"{f:18} {k:4}/{n:<4} {k / n:6.1%}")
    if a.errors:
        print("\n".join(misses))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
