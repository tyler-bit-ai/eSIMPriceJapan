"""Same cases in eSIMPriceJapan / eSIMPriceUSA / eSIMPriceCollectorDomestic (app/plan_spec.py is shared)."""
import pytest

from app.plan_spec import classify, classify_scope, spec_key


@pytest.mark.parametrize(
    "text,data_amount,kind,total_mb,daily_mb",
    [
        ("韓国 eSIM 3日間 完全無制限（低速なし）", "unlimited", "unlimited_full", None, None),
        ("韓国 5日間 完全データ無制限 5G", "unlimited", "unlimited_full", None, None),
        ("ベトナム eSIM 4日間 高速データ1GB/日 低速無制限", "1GB/day", "daily", None, 1024),
        ("タイ用データSIMカード 10日間 1日3GB高速＋低速無制限", "3GB/day", "daily", None, 3072),
        ("【3日間 eSIM】韓国eSIM 高速データ通信は無制限 日本国内500MB付き", "unlimited", "unlimited", None, None),
        ("Korea eSIM 30 Days | 15GB High-Speed 5G + Unlimited Data at Reduced Speed", "unlimited", "unlimited_throttled", 15360, None),
        ("Saily, eSIM Data Plan for Japan, 20GB/30 Days", "20GB", "total", 20480, None),
        ("Orange Europe eSIM 20GB 30 Day, Unlimited Local Calls/Text", "20GB", "total", 20480, None),
        ("매일 2GB 이후 저속 무제한", None, "daily", None, 2048),
        ("일본Softbank 4G(LTE) 데일리 상품 / 일본Softbank 매일 1GB / 30일", None, "daily", None, 1024),
        ("[2UP]베트남(로컬) 무제한 5일", None, "daily", None, 2048),
        ("20GB 30일", None, "total", 20480, None),
        ("일본 현지망 7일 무제한", None, "unlimited", None, None),
        ("11日間 5GB", None, "total", 5120, None),
    ],
)
def test_data_kind(text, data_amount, kind, total_mb, daily_mb):
    s = classify(text, data_amount=data_amount)
    assert (s.data_kind, s.data_total_mb, s.data_daily_mb) == (kind, total_mb, daily_mb), s.evidence


@pytest.mark.parametrize(
    "text,expected",
    [
        ("韓国 eSIM 3日間 010電話番号付き 電話/SMS可 KT公式", True),
        ("台湾eSIM 3日間 無制限 データ通信専用", False),
        ("eSIM Korea: Unlimited Calls & Surf - Prepaid eSIM for Korea with Korean Phone Number", True),
        ("eSIM for Global Travel 1GB 30 Days, Data Only", False),
        ("韓国 eSIM 3日間 無制限", None),
    ],
)
def test_phone(text, expected):
    assert classify(text).has_phone_number is expected


@pytest.mark.parametrize(
    "text,country,home,scope",
    [
        ("【香港・マカオ eSIM】3日間完全無制限", "hk", "jp", "single"),
        ("【中国・香港・マカオeSIM】4日間", "hk", "jp", "regional"),
        ("韓国 eSIM 日本テスト用500MB付き", "kr", "jp", "single"),
        ("Asia eSIM 10Days 8GB | Total 11 Countries", "kr", "us", "regional"),
        ("International SIM Card for Travel, 10GB 30-Day, 110 Countries Coverage", "kr", "us", "global"),
        ("Saily, eSIM Data Plan for Japan, 3GB/30 Days", "jp", "us", "single"),
    ],
)
def test_scope(text, country, home, scope):
    assert classify_scope(text, country, home)[0] == scope


def test_spec_key():
    assert spec_key("KR", 3, classify("韓国 3日間 完全無制限")) == "kr|3|unlimited_full|-"
    assert spec_key("vn", 7, classify("매일 2GB 이후 저속")) == "vn|6-7|daily|2GB"
    assert spec_key("jp", 30, classify("20GB 30일")) == "jp|16-30|total|~20GB"
    assert spec_key("jp", None, classify("20GB")) is None


@pytest.mark.parametrize(
    "text,country,home,expected",
    [
        ("【台湾eSIM】4日間 完全無制限", "tw", "jp", "ok"),
        ("【香港・マカオeSIM】3日間", "mo", "jp", "ok"),
        ("Asia eSIM 11 Countries | 10 Days Unlimited Data", "vn", "us", "unverified"),
        ("Japan eSIM 30 Days 10GB | Data Only", "vn", "us", "off:jp"),
        ("TSIM Europe eSIM 30 Day 30GB | Works in 36 Europe Countries", "hk", "us", "off:eu"),
        ("20GB 30 Day Orange Europe eSIM, 30 Minutes+200 Texts to Worldwide", "mo", "us", "off:eu"),
        ("Orange Holiday Worldwide Prepaid eSIM 20GB (Asia America Europe)", "vn", "us", "unverified"),
        ("【中国eSIM】5日間 データ無制限 香港・マカオは利用不可 中国SIM", "mo", "jp", "off:cn"),
        ("GL.iNet SIMPoYo Physical eSIM, 8 Profiles, for Travel Routers", "hk", "us", "off:not_a_plan"),
    ],
)
def test_destination(text, country, home, expected):
    assert classify(text, target_country=country, home_country=home).destination == expected


@pytest.mark.parametrize(
    "text,country,carriers,network",
    [
        ("【SKTelecom公式認証】韓国eSIM 電話番号付き 高速データ無制限", "kr", ["skt"], "local"),
        ("韓国 eSIM 2日間 完全無制限 SKテレコム・LGU+のダブル回線", "kr", ["lgu", "skt"], "unknown"),
        ("【タイeSIM】TRUE MOVE10日50GB 名義認証不要", "th", ["truemove"], "unknown"),
        ("【esim】ベトナム 完全無制限 【Mobifone正規回線】", "vn", ["mobifone"], "local"),
        ("台湾SIM 4日間 無制限データ｜公式キャリア回線｜データ通信専用", "tw", [], "local"),
        ("【韓国eSIM】4日間 3GB DeSiM正規卸 データ通信専用（電話番号なし）", "kr", [], "unknown"),
        ("Japan eSIM | 15DAYS 10GB | KDDI, SoftBank", "jp", ["au", "softbank"], "unknown"),
        ("アジア10ヵ国周遊 eSIM 7日間無制限 ローミングSIM", "th", [], "roaming"),
        ("Asia eSIM 11 Countries | 10 Days Unlimited Data", "th", [], "roaming"),
    ],
)
def test_carriers_and_network(text, country, carriers, network):
    s = classify(text, target_country=country, home_country="jp")
    assert (s.carriers, s.network_type) == (carriers, network), s.evidence


@pytest.mark.parametrize(
    "text,data_amount,kind,total_mb,daily_mb",
    [
        ("【台湾eSIM】1日間 1GB/毎日（コスパ重視）", None, "daily", None, 1024),
        ("Japan & South Korea Travel SIM Card - 6 Days,1GB/Daily High-Speed Data", None, "daily", None, 1024),
        ("DHA SIM for TAIWAN 台湾用 10日20G プリペイドデータ SIM カード 4G／LTE回線", None, "total", 20480, None),
        ("【香港/マカオSIM】7日間 7GB 高速データ", "7GB/day", "total", 7168, None),  # crawler label misread
        ("【 eSIM 台湾 3日間 完全無制限 】", "20GB/day", "unlimited_full", None, None),
        ("アメリカ eSIMカード 30日間 アメリカ電話番号取得可 データなし 使い放題 国際通話", None, "unknown", None, None),
        ("Eskimo Global 1-30GB eSIM | No Data Expiry | 5G High Speed Data (3GB)", None, "total", 3072, None),
    ],
)
def test_data_kind_v2(text, data_amount, kind, total_mb, daily_mb):
    s = classify(text, data_amount=data_amount)
    assert (s.data_kind, s.data_total_mb, s.data_daily_mb) == (kind, total_mb, daily_mb), s.evidence
