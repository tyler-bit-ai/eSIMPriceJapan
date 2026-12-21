from tools import export_roamradar as ex

RUN = {"site": ex.DEFAULT_SITE, "country": "kr", "crawled_at": "2026-12-14T07:54:01Z"}


def raw(**kw):
    base = {
        "site": ex.DEFAULT_SITE, "country": "kr", ex.PRICE_FIELD: 1200, "usage_validity": "3일",
        "title": "韓国 eSIM Korea 3日間 完全無制限 データ通信専用 SIM SKT", "data_amount": "unlimited",
        "carrier_support_local": {"skt": True, "kt": None, "lgu": False},
        "seller": "ブランド: Almond", "asin": "B0TEST", "product_url": "https://www.amazon.co.jp/some-slug/dp/B0TEST/ref=x",
        "evidence": {},
    }
    return {**base, **kw}


def test_row_has_spec_fields_and_drops_empty():
    r = ex.to_row(raw(), RUN)
    assert r["data_kind"] == "unlimited_full"
    assert r["has_phone_number"] is False
    assert r["carrier_local"] == ["skt"]
    assert r["spec_key"] == "kr|3|unlimited_full|-"
    assert r["seller"] == "Almond"
    assert r["product_url"].endswith("/dp/B0TEST")
    assert "carrier_support_local" not in r and "brand" not in r


def test_unresolved_option_and_invalid_rows():
    assert ex.to_row(raw(evidence={"option_resolution": ["no_confident_option_match", "x"]}), RUN)["price_basis"] == "unresolved"
    assert ex.to_row(raw(**{ex.PRICE_FIELD: 0}), RUN) is None
    assert ex.to_row(raw(title="UQ mobile ウェルカムパッケージ SIM"), RUN) is None or ex.SOURCE == "us"


def test_summarize_counts_single_country_only():
    rows = [ex.to_row(raw(), RUN), ex.to_row(raw(title="韓国 台湾 香港 eSIM 3日間 完全無制限 SIM"), RUN)]
    s = ex.summarize(rows)
    assert s["spec"]["kr|3|unlimited_full|-"] == [1200, 1]
    assert s["carrier"]["kr"]["_total"] == 2


def test_off_destination_rows_are_dropped_and_counted():
    from collections import Counter
    excluded = Counter()
    assert ex.to_row(raw(title="Japan eSIM 30 Days 10GB | Data Only", country="vn"), {**RUN, "country": "vn"}, excluded) is None
    assert sum(excluded.values()) == 1 and next(iter(excluded)).endswith(":vn")  # eSIMPriceJapan drops it as non_travel


def test_title_fills_unknown_network_and_adds_carriers():
    r = ex.to_row(raw(title="Asia eSIM 11 Countries Korea Japan 10 Days Unlimited", network_type="unknown",
                      carrier_support_local={}), RUN)
    assert (r["network_type"], r["network_source"]) == ("roaming", "title")
    r = ex.to_row(raw(network_type="local"), RUN)  # the page's verdict wins
    assert (r["network_type"], r["network_source"]) == ("local", "page")
    assert ex.to_row(raw(title="Korea eSIM 3 Days KT SKT Unlimited SIM", carrier_support_local={"skt": True}), RUN)["carrier_local"] == ["kt", "skt"]


def test_options_expand_to_rows_and_count_once():
    opts = [
        {"label": "3日 (+0円)", "usage_days": 3, "data_amount": "unlimited", "price_jpy": 1000, "representative": True},
        {"label": "5日 (+500円)", "usage_days": 5, "data_amount": "unlimited", "price_jpy": 1500, "representative": False},
        {"label": "5日 お得 (+400円)", "usage_days": 5, "data_amount": "unlimited", "price_jpy": 1400, "representative": False},
    ]
    records = ex.expand_options(raw(options=opts))
    rows = [ex.to_row(r, RUN) for r in records]
    assert [(r["days"], r[ex.PRICE_FIELD], r.get("option_extra")) for r in rows] == [(3, 1000, None), (5, 1400, True)]
    assert ex.summarize(rows)["carrier"]["kr"]["_total"] == 1


def test_top_changes():
    rows = [ex.to_row(raw(search_position=i, asin=f"B{i}", product_url=f"https://x.test/{i}"), RUN) for i in (1, 2)]
    before = ex.top_products(rows[:1])
    changes = ex.top_changes(ex.top_products(rows), before)
    key = next(iter(changes))
    assert len(changes[key]["entered"]) == 1 and changes[key]["left"] == []
