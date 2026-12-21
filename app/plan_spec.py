"""Plan spec classifier shared by eSIMPriceJapan / eSIMPriceUSA / eSIMPriceCollectorDomestic.

Keep this file identical in the three repos (tests/test_plan_spec.py runs the same cases).
It turns free text (marketplace title, option name, extracted data amount) into comparable plan
attributes for the RoamRadar bundle. It never guesses: when the text does not say, the value is
"unknown" / None, and every decision keeps the matched text in `evidence`.

data_kind
  daily               n GB (or MB) per day; after it the line is throttled or stops
  total               n GB for the whole period, hard cap
  unlimited_throttled n GB high-speed for the whole period, then unlimited at low speed
  unlimited_full      unlimited with an explicit "no throttling" claim (完全無制限 / 低速なし / 완전 무제한)
  unlimited           says unlimited, but the fair-use terms are not stated in the text
  unknown             nothing usable in the text
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field

SPEC_VERSION = 1

DATA_KINDS = ("daily", "total", "unlimited_throttled", "unlimited_full", "unlimited", "unknown")

_NUM = r"(\d+(?:\.\d+)?)"
_UNIT = r"\s*(GB|MB|ギガ|기가)"

_DAILY = [
    re.compile(_NUM + _UNIT + r"\s*(?:/|per|毎|a)\s*(?:日|day|일)", re.I),
    re.compile(r"(?:毎日|(?<!\d)1日あたり|(?<!\d)1日|一日|매일|하루|일일|daily)\s*(?:最大|高速|고속)?\s*" + _NUM + _UNIT, re.I),
    re.compile(_NUM + _UNIT + r"\s*(?:daily|a day|each day|every day)", re.I),
    re.compile(r"\[(\d+(?:\.\d+)?)UP\]", re.I),  # rokebi "[2UP]일본(로컬) 무제한" = 매일 2GB 후 저속
]
_THROTTLE = re.compile(
    r"低速|速度制限|128\s*kbps|256\s*kbps|384\s*kbps|512\s*kbps|1\s*Mbps|3\s*Mbps|5\s*Mbps|throttl|reduced speed"
    r"|lower speed|basic speed|unlimited basic|저속|속도\s*제한|이후\s*무제한|후\s*무제한",
    re.I,
)
_NO_THROTTLE = re.compile(
    r"完全\s*(?:データ)?\s*(?:無制限|使い放題)|低速化?(?:なし|無し)|速度制限(?:なし|無し)|制限(?:なし|無し)|速度無制限|no\s*throttl|without\s*throttl|no speed limit|truly unlimited"
    r"|true unlimited|완전\s*무제한|속도\s*제한\s*없|저속\s*없|진짜\s*무제한",
    re.I,
)
_UNLIMITED = re.compile(r"無制限|使い放題|unlimited(?!\s*(?:local\s*|international\s*)?(?:calls?|calling|talk|texts?|sms|minutes))|무제한|올데이", re.I)
_TOTAL = re.compile(r"(?:合計|総|total|총)?\s*" + _NUM + _UNIT, re.I)
_SPEED = re.compile(r"(\d+(?:\.\d+)?)\s*(kbps|mbps)", re.I)
# Bonus lines that are not the plan's quota: "日本国内500MB付き", "出発前日本テスト用eSIM500MB".
_BONUS = re.compile(r"(?:日本国内|日本テスト|テスト用|お試し|出発前)[^\s|｜】]{0,14}?\d+(?:\.\d+)?\s*(?:MB|GB)(?:付き)?", re.I)

_PHONE_YES = re.compile(
    r"電話番号付|電話番号あり|電話番号発行|通話可|通話\s*[/／・]\s*SMS|電話\s*[/／・]\s*SMS|010\s*番号|010電話"
    r"|with (?:a )?(?:local |korean |\w+ )?phone number|phone number included|calls?\s*(?:&|and|\+|/)\s*(?:text|sms)"
    r"|unlimited calls|voice\s*(?:&|and|\+)|전화번호|통화\s*가능|음성\s*통화|문자\s*수신",
    re.I,
)
_PHONE_NO = re.compile(
    r"データ通信専用|データ専用|電話番号なし|通話不可|data[\s-]*only|no phone number|without phone number|데이터\s*전용|통화\s*불가",
    re.I,
)

# Destination words used for plan_scope. Several countries named in one title = multi-country plan.
_DEST = {
    "kr": r"韓国|韓國|한국|korea|ソウル|釜山|済州",
    "jp": r"日本(?!国内)|japan|일본",
    "cn": r"中国(?!移動|移动)|中國(?!移動)|china(?!\s*mobile)|중국",
    "hk": r"香港|ホンコン|hong\s*kong|홍콩",
    "mo": r"マカオ|澳門|澳门|maca[ou]|마카오",
    "tw": r"台湾|台灣|taiwan|대만",
    "th": r"タイ(?![プムヤルトマツミワ])|thailand|태국",
    "vn": r"ベトナム|vietnam|越南|베트남",
    "sg": r"シンガポール|singapore|싱가포르",
    "my": r"マレーシア|malaysia|말레이시아",
    "id": r"インドネシア|indonesia|인도네시아|バリ|bali",
    "ph": r"フィリピン|philippines|필리핀",
    "us": r"アメリカ|米国|(?<![a-z])usa(?![a-z])|united\s*states|미국|ハワイ|hawaii|グアム|guam",
    "au": r"オーストラリア|australia|호주",
}
_DEST_RE = {c: re.compile(p, re.I) for c, p in _DEST.items()}
_TWIN = {"hk", "mo"}
_REGION = re.compile(r"アジア|asia|아시아|europe|ヨーロッパ|유럽|周遊|multi[\s-]*country|\d+\s*(?:か国|カ国|ヶ国|countries|개국)", re.I)
_GLOBAL = re.compile(r"世界|グローバル|global|worldwide|world\s*wide|전세계|글로벌|(?:1\d\d|[5-9]\d)\s*(?:か国|カ国|ヶ国|countries|개국)", re.I)


@dataclass
class PlanSpec:
    data_kind: str = "unknown"
    data_total_mb: int | None = None
    data_daily_mb: int | None = None
    after_cap_speed: str | None = None
    has_phone_number: bool | None = None
    plan_scope: str = "single"
    evidence: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def _norm(text: str | None) -> str:
    return unicodedata.normalize("NFKC", text or "")


def _mb(amount: str, unit: str) -> int:
    v = float(amount)
    return int(round(v * 1024)) if unit.upper() in ("GB", "ギガ", "기가") else int(round(v))


def _snip(text: str, m: re.Match) -> str:
    return text[max(0, m.start() - 20): m.end() + 20].strip()


def classify_data(text: str, data_amount: str | None = None) -> PlanSpec:
    """data_kind + quotas from free text; `data_amount` is the crawler's extracted label (e.g. "1GB/day")."""
    t = _BONUS.sub(" ", _norm(text))
    spec = PlanSpec()
    spec.after_cap_speed = _after_cap_speed(t)

    for pat in _DAILY:
        m = pat.search(t)
        if m:
            unit = m.group(2) if m.lastindex and m.lastindex >= 2 else "GB"
            spec.data_kind, spec.data_daily_mb = "daily", _mb(m.group(1), unit)
            spec.evidence["data_kind"] = _snip(t, m)
            return spec

    da = _norm(data_amount)
    m = re.match(r"^" + _NUM + r"\s*(GB|MB)\s*/\s*day$", da, re.I)
    if m:
        spec.data_kind, spec.data_daily_mb = "daily", _mb(m.group(1), m.group(2))
        spec.evidence["data_kind"] = f"data_amount:{da}"
        return spec

    no_thr = _NO_THROTTLE.search(t)
    unl = _UNLIMITED.search(t)
    total = _TOTAL.search(t)
    thr = _THROTTLE.search(t)
    if no_thr:
        spec.data_kind = "unlimited_full"
        spec.evidence["data_kind"] = _snip(t, no_thr)
        return spec
    if total and (unl or thr):
        # "15GB High-Speed + Unlimited at Reduced Speed", "10GB 高速 + 低速無制限", "10GB 이후 저속 무제한"
        spec.data_kind, spec.data_total_mb = "unlimited_throttled", _mb(total.group(1), total.group(2))
        spec.evidence["data_kind"] = _snip(t, total)
        return spec
    if unl:
        spec.data_kind = "unlimited_throttled" if thr else "unlimited"
        spec.evidence["data_kind"] = _snip(t, unl)
        return spec
    if total:
        spec.data_kind, spec.data_total_mb = "total", _mb(total.group(1), total.group(2))
        spec.evidence["data_kind"] = _snip(t, total)
        return spec
    m = re.match(r"^" + _NUM + r"\s*(GB|MB)$", da, re.I)
    if m:
        spec.data_kind, spec.data_total_mb = "total", _mb(m.group(1), m.group(2))
        spec.evidence["data_kind"] = f"data_amount:{da}"
    elif da.lower() == "unlimited":
        spec.data_kind = "unlimited"
        spec.evidence["data_kind"] = "data_amount:unlimited"
    return spec


def classify_phone(text: str) -> tuple[bool | None, str | None]:
    t = _norm(text)
    no = _PHONE_NO.search(t)
    if no:
        return False, _snip(t, no)
    yes = _PHONE_YES.search(t)
    if yes:
        return True, _snip(t, yes)
    return None, None


def classify_scope(text: str, target_country: str | None, home_country: str | None = None) -> tuple[str, str | None]:
    """single / regional / global. `home_country` (the marketplace's own country) is ignored in counts:
    Japanese sellers mention 日本 for a pre-departure test line."""
    t = _norm(text)
    g = _GLOBAL.search(t)
    if g:
        return "global", _snip(t, g)
    hits = sorted(c for c, r in _DEST_RE.items() if c != home_country and r.search(t))
    others = [c for c in hits if c != target_country]
    # 香港・マカオ is sold as one destination (same trip); only a third country makes it multi-country.
    if target_country in _TWIN and set(hits) <= _TWIN:
        others = []
    if others:
        return "regional", "countries:" + ",".join(hits)
    r = _REGION.search(t)
    if r:
        return "regional", _snip(t, r)
    return "single", None


def classify(text: str, *, data_amount: str | None = None, target_country: str | None = None,
             home_country: str | None = None) -> PlanSpec:
    spec = classify_data(text, data_amount)
    spec.has_phone_number, ev = classify_phone(text)
    if ev:
        spec.evidence["has_phone_number"] = ev
    spec.plan_scope, ev = classify_scope(text, target_country, home_country)
    if ev:
        spec.evidence["plan_scope"] = ev
    return spec


# ── comparable key ────────────────────────────────────────────────────────────
DAY_BUCKETS = [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 7), (8, 10), (11, 15), (16, 30), (31, 9999)]


def day_bucket(days: int | None) -> str | None:
    if not days:
        return None
    for lo, hi in DAY_BUCKETS:
        if lo <= days <= hi:
            return str(lo) if lo == hi else (f"{lo}-{hi}" if hi < 9999 else f"{lo}+")
    return None


def quota_bucket(spec_kind: str, total_mb: int | None, daily_mb: int | None) -> str:
    if spec_kind == "daily" and daily_mb:
        gb = daily_mb / 1024
        for edge, label in [(0.6, "0.5GB"), (1.1, "1GB"), (2.1, "2GB"), (3.1, "3GB")]:
            if gb < edge:
                return label
        return "5GB+"
    if spec_kind in ("total", "unlimited_throttled") and total_mb:
        gb = total_mb / 1024
        for edge, label in [(1.01, "~1GB"), (3.01, "~3GB"), (5.01, "~5GB"), (10.01, "~10GB"), (20.01, "~20GB")]:
            if gb < edge:
                return label
        return "20GB+"
    return "-"


def spec_key(country: str, days: int | None, spec: PlanSpec | dict) -> str | None:
    s = spec if isinstance(spec, dict) else spec.as_dict()
    b = day_bucket(days)
    if not b or s["data_kind"] == "unknown":
        return None
    return "|".join([country.lower(), b, s["data_kind"], quota_bucket(s["data_kind"], s["data_total_mb"], s["data_daily_mb"])])


def _after_cap_speed(t: str) -> str | None:
    """The throttled speed (<= 5 Mbps). Headline speeds like "最大150Mbps" are not a cap."""
    if not _THROTTLE.search(t):
        return None
    for m in _SPEED.finditer(t):
        v, unit = float(m.group(1)), m.group(2).lower()
        if unit == "kbps" or v <= 5:
            return f"{_fmt(m.group(1))}{'kbps' if unit == 'kbps' else 'Mbps'}"
    return None


def _fmt(v: str) -> str:
    return v.rstrip("0").rstrip(".") if "." in v else v
