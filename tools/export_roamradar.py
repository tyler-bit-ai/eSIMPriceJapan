"""Build the RoamRadar bundle (track B) from the published dashboard data (track A).

Track A (dashboard/data, the legacy dashboard) is read only. The bundle goes to --out and is pushed
to tyler-bit-ai/roamradar `public/data/<source>/` by tools/push_roamradar.sh.

    <out>/manifest.json            schema_version, datasets (latest + last N crawl dates), series status
    <out>/latest.json              {"id","date","rows":[...]} - rows carry plan spec fields (app/plan_spec.py)
    <out>/snapshots/<date>.json    same shape, last N crawl dates only (full history stays in this repo)
    <out>/history.json             trend medians + per spec_key medians + carrier share + new sellers

Keep in sync with eSIMPriceUSA/tools/export_roamradar.py: only the constants block differs.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app.pipeline.validation import non_travel_reason
from app.plan_spec import SPEC_VERSION, classify, spec_key
from app.sellers import canonical_seller
from tools.publish import build_history, date_key, read_index

# ── constants (the only part that differs from eSIMPriceUSA) ──
SOURCE = "jp"
HOME_COUNTRY = "jp"
CURRENCY = "JPY"
PRICE_FIELD = "price_jpy"
DEFAULT_SITE = "amazon_jp"


def _non_travel(title: str, country: str) -> str | None:
    return non_travel_reason(title, country)
# ─────────────────────────────────────────────────────────────

SCHEMA_VERSION = 2
KEEP_SNAPSHOTS = 12
STALE_DAYS = 3  # a series whose latest crawl is this much older than the newest crawl is "stale"
REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "dashboard" / "data"

KEEP_FIELDS = (
    "site", "country", "title", "product_url", PRICE_FIELD, "usage_validity", "validity", "activation_validity",
    "data_amount", "network_type", "network_generation",
    "review_count", "monthly_sold_count", "is_bestseller", "bestseller_rank", "seller_badge", "search_position",
    "seller", "brand", "asin", "site_product_id",
)


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def _days(raw: dict) -> int | None:
    m = re.search(r"(\d{1,4})\s*일", str(raw.get("usage_validity") or raw.get("validity") or ""))
    return int(m.group(1)) if m else None


def _carriers(raw: dict, country: str) -> list[str]:
    src = raw.get("carrier_support_local") if isinstance(raw.get("carrier_support_local"), dict) else None
    if not src and country == "kr" and isinstance(raw.get("carrier_support_kr"), dict):
        src = raw["carrier_support_kr"]
    return sorted(k for k, v in (src or {}).items() if v is True)


def _price_basis(raw: dict) -> str:
    ev = raw.get("evidence") if isinstance(raw.get("evidence"), dict) else {}
    if ev.get("option_resolution"):
        return "unresolved"  # several day/data options on one page and none matched the title
    if ev.get("representative_option"):
        return "option"
    return "listing"


_SELLER_NOISE = re.compile(r"^(?:ブランド|Brand|Visit the)\s*:?\s*|のストアを表示$|\s+Store$", re.I)


def _clean_name(value) -> str | None:
    s = _SELLER_NOISE.sub("", str(value or "")).strip()
    return s or None


def _short_url(raw: dict) -> str | None:
    """Amazon slugs make URLs ~600 bytes; /dp/<ASIN> opens the same page."""
    url = raw.get("product_url")
    asin = raw.get("asin")
    m = re.match(r"^(https?://(?:www\.)?amazon\.[a-z.]+)/", str(url or ""))
    return f"{m.group(1)}/dp/{asin}" if m and asin else url


_SPEC_OWN = ("evidence", "carriers", "network_type", "destination")


def to_row(raw: dict, run: dict, excluded: Counter | None = None) -> dict | None:
    country = str(raw.get("country") or run.get("country") or "kr").lower()
    title = raw.get("title") or ""
    try:
        price = float(raw.get(PRICE_FIELD))
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    if _non_travel(title, country):
        if excluded is not None:
            excluded["non_travel:" + country] += 1
        return None
    ev = raw.get("evidence") if isinstance(raw.get("evidence"), dict) else {}
    option_text = " ".join((ev.get("representative_option") or [])[:1])
    spec = classify(f"{title} {option_text}", data_amount=raw.get("data_amount"), target_country=country,
                    home_country=HOME_COUNTRY)
    if spec.destination.startswith("off"):
        # a listing for another destination ("Japan eSIM" in a Vietnam search) or not a data plan
        if excluded is not None:
            excluded[spec.destination.split(":")[0] + ":" + country] += 1
        return None
    # the crawler read the product page; the title rules only fill what it left unknown
    network = raw.get("network_type") if raw.get("network_type") not in (None, "", "unknown") else spec.network_type
    row = {k: raw.get(k) for k in KEEP_FIELDS}
    row.update(
        site=raw.get("site") or run.get("site") or DEFAULT_SITE,
        seller=canonical_seller(_clean_name(raw.get("seller"))),
        brand=_clean_name(raw.get("brand")),
        product_url=_short_url(raw),
        country=country,
        crawled_at=run.get("crawled_at"),
        days=_days(raw),
        carrier_local=sorted(set(_carriers(raw, country)) | set(spec.carriers)),
        network_type=network,
        network_source=("page" if network == raw.get("network_type") else "title") if network != "unknown" else None,
        destination=spec.destination if spec.destination != "ok" else None,
        price_basis=_price_basis(raw),
        **{k: v for k, v in spec.as_dict().items() if k not in _SPEC_OWN},
        spec_evidence=spec.evidence,
    )
    if raw.get("option_label"):
        # what the chosen option says beats the title, which describes the whole option range
        own = classify(str(raw["option_label"]))
        if own.data_kind not in ("unknown", "unlimited"):
            spec.data_kind, spec.data_total_mb, spec.data_daily_mb = own.data_kind, own.data_total_mb, own.data_daily_mb
            row.update(data_kind=spec.data_kind, data_total_mb=spec.data_total_mb, data_daily_mb=spec.data_daily_mb)
        row.update(option_label=raw["option_label"], price_basis="option", option_extra=raw.get("option_extra") or None)
    row["spec_key"] = spec_key(country, row["days"], spec)
    return {k: v for k, v in row.items() if v not in (None, "", [], {})}  # absent = unknown


def collect_groups(index: dict) -> list[dict]:
    """latest + one group per crawl date (newest first), each {site|country: run}. Mirrors roamradar buildGroups."""
    by_date: dict[str, dict[str, dict]] = defaultdict(dict)
    for run in index.get("runs") or []:
        if not run.get("jsonl"):
            continue
        k = f"{run.get('site') or DEFAULT_SITE}|{run.get('country') or 'kr'}"
        g = by_date[date_key(run.get("crawled_at"))]
        if k not in g or (run.get("crawled_at") or "") > (g[k].get("crawled_at") or ""):
            g[k] = run
    groups = [{"id": d, "date": d, "runs": g} for d, g in sorted(by_date.items(), reverse=True)]
    latest = {}
    for site, per_country in (index.get("latest") or {}).items():
        for country, rec in (per_country or {}).items():
            if isinstance(rec, dict) and rec.get("jsonl"):
                latest[f"{site}|{country}"] = {**rec, "site": site, "country": rec.get("country") or country}
    if latest:
        newest = max((r.get("crawled_at") or "") for r in latest.values())
        groups.insert(0, {"id": "latest", "date": date_key(newest), "runs": latest})
    return groups


MAX_OPTION_ROWS = 12


def expand_options(raw: dict) -> list[dict]:
    """One record per selectable day/data option (cheapest per combination). Extras carry `option_extra`."""
    options = [o for o in raw.get("options") or [] if o.get("price_jpy") and o.get("usage_days")]
    if len(options) < 2:
        return [raw]
    best: dict[tuple, dict] = {}
    for o in sorted(options, key=lambda o: (not o.get("representative"), o["price_jpy"])):
        best.setdefault((o["usage_days"], o.get("data_amount")), o)
    picked = sorted(best.values(), key=lambda o: (not o.get("representative"), o["usage_days"], o["price_jpy"]))
    out = []
    for i, o in enumerate(picked[:MAX_OPTION_ROWS]):
        out.append({
            **raw,
            PRICE_FIELD: o["price_jpy"],
            "usage_validity": f"{o['usage_days']}일",
            "data_amount": o.get("data_amount") or raw.get("data_amount"),
            "option_label": o["label"],
            "option_extra": i > 0,
            "evidence": {**(raw.get("evidence") or {}), "representative_option": [o["label"]], "option_resolution": None},
        })
    return out


def load_rows(group: dict, excluded: Counter | None = None) -> list[dict]:
    rows = []
    for run in group["runs"].values():
        for raw in _read_jsonl(DATA_DIR / run["jsonl"]):
            for i, record in enumerate(expand_options(raw)):
                if (r := to_row(record, run, excluded if i == 0 else None)):
                    rows.append(r)
    return rows


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _median(values: list[float]):
    m = statistics.median(values)
    return int(m) if m == int(m) else round(m, 2)


def summarize(rows: list[dict]) -> dict:
    """Per crawl date: spec_key medians, carrier share (count and sales-signal weighted), sellers."""
    spec: dict[str, list[float]] = defaultdict(list)
    carrier: dict[str, Counter] = defaultdict(Counter)
    carrier_w: dict[str, Counter] = defaultdict(Counter)
    sellers: dict[str, set] = defaultdict(set)
    cheapest: dict[tuple, float] = {}  # one price per product and spec_key, so long option lists do not dominate
    for r in rows:
        if r.get("spec_key") and r.get("plan_scope") == "single" and r.get("price_basis") != "unresolved":
            k = (r.get("product_url"), r["spec_key"])
            cheapest[k] = min(float(r[PRICE_FIELD]), cheapest.get(k, float("inf")))
    for (_, key), price in cheapest.items():
        spec[key].append(price)
    for r in rows:
        if r.get("option_extra"):
            continue  # shares and sellers count products, not options
        c = r["country"]
        keys = r.get("carrier_local") or ["none"]
        weight = _num(r.get("monthly_sold_count")) or _num(r.get("review_count"))
        for k in keys:
            carrier[c][k] += 1 / len(keys)
            carrier_w[c][k] += weight / len(keys)
        carrier[c]["_total"] += 1
        carrier_w[c]["_total"] += weight
        if r.get("seller"):
            sellers[c].add(str(r["seller"]).strip())
    rnd = lambda cnt: {k: round(v, 2) for k, v in cnt.items()}
    return {
        "spec": {k: [_median(v), len(v)] for k, v in sorted(spec.items())},
        "carrier": {c: rnd(v) for c, v in sorted(carrier.items())},
        "carrier_weighted": {c: rnd(v) for c, v in sorted(carrier_w.items())},
        "sellers": {c: sorted(v) for c, v in sorted(sellers.items())},
    }


def top_products(rows: list[dict], n: int = 10) -> dict[str, dict[str, str]]:
    """{site|country: {product_url: title}} of the n best-placed products (search position, else category rank)."""
    ranked: dict[str, list[tuple[float, str, str]]] = defaultdict(list)
    for r in rows:
        pos = _num(r.get("search_position")) or _num(r.get("bestseller_rank"))
        if pos and r.get("product_url") and not r.get("option_extra"):
            ranked[f"{r.get('site')}|{r['country']}"].append((pos, r["product_url"], str(r.get("title") or "")[:90]))
    return {k: {url: title for _, url, title in sorted(v)[:n]} for k, v in ranked.items()}


def top_changes(now: dict, before: dict) -> dict[str, dict]:
    """Per series present in both collections: titles that entered / left the top list."""
    out = {}
    for k in sorted(set(now) & set(before)):
        entered = [[t, u] for u, t in now[k].items() if u not in before[k]]
        left = [[t, u] for u, t in before[k].items() if u not in now[k]]
        if entered or left:
            out[k] = {"entered": entered, "left": left}
    return out


def series_status(groups: list[dict]) -> list[dict]:
    latest = next((g for g in groups if g["id"] == "latest"), None)
    if not latest:
        return []
    stamps = [r.get("crawled_at") or "" for r in latest["runs"].values()]
    newest = max(stamps) if stamps else ""
    out = []
    for key, run in sorted(latest["runs"].items()):
        at = run.get("crawled_at") or ""
        lag = None
        try:
            lag = (datetime.fromisoformat(newest.replace("Z", "+00:00")) - datetime.fromisoformat(at.replace("Z", "+00:00"))).days
        except ValueError:
            pass
        out.append({"site": run["site"], "country": run["country"], "crawled_at": at, "item_count": run.get("item_count"),
                    "status": "stale" if lag is not None and lag > STALE_DAYS else "ok"})
    return out


def _same_file(a: str, b: str | None) -> bool:
    pa, pb = DATA_DIR / a, DATA_DIR / (b or "")
    return bool(b) and pa.exists() and pb.exists() and pa.read_bytes() == pb.read_bytes()


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def export(out: Path, keep: int = KEEP_SNAPSHOTS) -> dict:
    index = read_index(DATA_DIR / "index.json")
    groups = collect_groups(index)
    if not groups:
        raise SystemExit("no published data in dashboard/data/index.json")
    if out.exists():
        shutil.rmtree(out)
    datasets, summaries, prev_sellers, prev_top = [], {}, {}, {}
    dated = [g for g in groups if g["id"] != "latest"]
    # history: every crawl date (oldest first, so "new sellers" compares with the previous date)
    for g in sorted(dated, key=lambda g: g["date"]):
        day_rows = load_rows(g)
        s = summarize(day_rows)
        top = top_products(day_rows)
        s["top10"] = top_changes(top, prev_top)
        prev_top = {**prev_top, **top}
        s["new_sellers"] = {c: sorted(set(v) - set(prev_sellers.get(c, []))) for c, v in s["sellers"].items() if c in prev_sellers}
        prev_sellers = {**prev_sellers, **s["sellers"]}
        del s["sellers"]
        summaries[g["date"]] = s
    latest_runs = {k: r.get("jsonl") for k, r in groups[0]["runs"].items()} if groups[0]["id"] == "latest" else None
    excluded: Counter = Counter()
    for g in groups[: keep + 1]:
        rows = load_rows(g, excluded if g["id"] == "latest" else None)
        # the newest crawl date usually equals "latest": point it at latest.json instead of a copy
        same_as_latest = (
            g["id"] != "latest" and latest_runs is not None and set(g["runs"]) == set(latest_runs)
            and all(_same_file(r["jsonl"], latest_runs[k]) for k, r in g["runs"].items())
        )
        file = "latest.json" if g["id"] == "latest" or same_as_latest else f"snapshots/{g['id']}.json"
        if not same_as_latest:
            if g["id"] != "latest":  # snapshots are only compared product by product (and keep the repo small)
                rows = [r for r in rows if not r.get("option_extra")]
            _write(out / file, {"id": g["id"], "date": g["date"], "rows": rows})
        datasets.append({
            "id": g["id"], "date": g["date"], "file": file, "count": len(rows),
            "crawled_at": max((r.get("crawled_at") or "") for r in g["runs"].values()) or None,
            "countries": sorted({r["country"] for r in rows}),
            "series": sorted(g["runs"].keys()),
        })
    _write(out / "history.json", {"trend": build_history(DATA_DIR, index.get("runs") or []), "by_date": summaries})
    manifest = {
        "schema_version": SCHEMA_VERSION, "spec_version": SPEC_VERSION, "source": SOURCE,
        "currency": CURRENCY, "price_field": PRICE_FIELD,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_id": datasets[0]["date"], "datasets": datasets, "series": series_status(groups),
        "excluded": dict(sorted(excluded.items())),  # latest rows dropped by plan_spec.classify_destination
        "files": sorted({"latest.json", "history.json", *[d["file"] for d in datasets]}),
    }
    _write(out / "manifest.json", manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=REPO_ROOT / "build" / "roamradar" / SOURCE)
    p.add_argument("--keep", type=int, default=KEEP_SNAPSHOTS)
    a = p.parse_args(argv)
    m = export(a.out, a.keep)
    print(f"roamradar bundle: {a.out} ({len(m['datasets'])} datasets, latest {m['datasets'][0]['count']} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
