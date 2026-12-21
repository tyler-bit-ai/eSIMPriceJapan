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
