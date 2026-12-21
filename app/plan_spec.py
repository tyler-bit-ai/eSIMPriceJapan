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

Also from the same text (version 2):
  carriers        destination carriers the text names (CARRIERS aliases)
  network_type    local / roaming / unknown. local needs an official-line claim (公式, 正規, 純正, official...)
                  or a destination phone number; a multi-country plan is roaming. A bare carrier name is not
                  enough: roaming eSIMs also ride SKT, AIS or SoftBank.
  destination     ok / unverified / off:<reason>. "off" = the listing is for another destination (a "Japan eSIM"
                  returned by a Vietnam search) or is not a data plan (travel router); exporters drop it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field

SPEC_VERSION = 2

DATA_KINDS = ("daily", "total", "unlimited_throttled", "unlimited_full", "unlimited", "unknown")

_NUM = r"(\d+(?:\.\d+)?)"
_UNIT = r"\s*(GB|MB|ギガ|기가)"
# "10日20G": a bare G is a quota only when the number cannot be a network generation (2G-6G).
_BARE_G = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*G(?![a-zA-Z])")

_DAILY = [
    re.compile(_NUM + _UNIT + r"\s*(?:/|per|毎|a)\s*毎?\s*(?:日|daily|day|일)", re.I),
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
# (?<!...) skips the upper end of a range ("1-30GB" lists sizes, the option says which one)
_TOTAL = re.compile(r"(?:合計|総|total|총)?\s*(?<![\d.])(?<![\d.][-~〜])" + _NUM + _UNIT, re.I)
_NO_DATA = re.compile(r"データなし|データ通信なし|no data\s*(?:plan|included|$|[|,;)])|data not included|데이터\s*없음", re.I)
_SPEED = re.compile(r"(\d+(?:\.\d+)?)\s*(kbps|mbps)", re.I)
# Bonus lines that are not the plan's quota: "日本国内500MB付き", "出発前日本テスト用eSIM500MB".
_BONUS = re.compile(r"(?:日本国内|日本テスト|テスト用|お試し|出発前)[^\s|｜】]{0,14}?\d+(?:\.\d+)?\s*(?:MB|GB)(?:付き)?", re.I)

_PHONE_YES = re.compile(
    r"電話番号\s*[+＋・/／]?\s*(?:SMS)?\s*付|電話番号あり|電話番号発行|通話可|通話\s*[/／・]\s*SMS|電話\s*[/／・]\s*SMS|010\s*番号|010電話"
    r"|通話付き|通話可能|無料通話|通話\s*[・/／]\s*(?:SMS|VPN)?\s*無料|現地通話"
    r"|with (?:a )?(?:local |korean |\w+ )?phone number|phone number included|calls?\s*(?:&|and|\+|/)\s*(?:\d+\s*)?(?:text|sms)|(?:sms|texts?)\s*(?:&|and|\+|/)\s*calls?"
    r"|unlimited calls|voice\s*(?:&|and|\+)|전화번호|통화\s*가능|음성\s*통화|문자\s*수신",
    re.I,
)
_PHONE_NO = re.compile(
    r"データ通信専用|データ専用|データのみ|データ\s*SIM|電話番号なし|通話不可|data[\s-]*only|no phone number|without phone number"
    r"|no voice|데이터\s*전용|통화\s*불가",
    re.I,
)

# Destination words used for plan_scope. Several countries named in one title = multi-country plan.
_DEST = {
    "kr": r"韓国|韓國|한국|korea|ソウル|釜山|済州|seoul|busan|jeju",
    "jp": r"日本(?!国内)|japan|일본",
    "cn": r"中国(?!移動|移动)|中國(?!移動)|china(?!\s*(?:mobile|telecom|unicom))|중국",
    "hk": r"香港|ホンコン|hong\s*kong|(?<![a-z])hk(?![a-z])|홍콩",
    "mo": r"マカオ|澳門|澳门|maca[ou]|마카오",
    "tw": r"台湾|台灣|タイワン|taiwan|대만",
    "th": r"タイ(?![プムヤルトマツミワ])|thailand|태국",
    "vn": r"ベトナム|vietnam|越南|베트남",
    "sg": r"シンガポール|singapore|싱가포르",
    "my": r"マレーシア|malaysia|말레이시아",
    "id": r"インドネシア|indonesia|인도네시아|バリ|bali",
    "ph": r"フィリピン|philippines|필리핀",
    "us": r"アメリカ|米国|(?<![a-z])usa(?![a-z])|united\s*states|미국|ハワイ|hawaii|グアム|guam",
    "au": r"オーストラリア|australia|호주",
    "mx": r"メキシコ|mexico|멕시코",
    "ca": r"カナダ|canada|캐나다",
    "eu": r"ヨーロッパ|欧州|europe|유럽|england|united\s*kingdom|イギリス|영국|france|フランス|프랑스|italy|イタリア"
          r"|이탈리아|spain|スペイン|스페인|germany|ドイツ|독일|turkey|türkiye|トルコ|터키",
    "other": r"egypt|エジプト|이집트|india(?!n ocean)|インド(?!ネシア)|인도(?!네시아)|dubai|uae|ドバイ|두바이|brazil|ブラジル"
             r"|브라질|new\s*zealand|ニュージーランド|뉴질랜드|cambodia|カンボジア|캄보디아|laos|ラオス|라오스"
             r"|mongolia|モンゴル|몽골|(?<![a-z])uae(?![a-z])|saipan|サイパン|사이판",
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
    carriers: list[str] = field(default_factory=list)
    network_type: str = "unknown"
    destination: str = "ok"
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

    if _NO_DATA.search(t):
        spec.evidence["data_kind"] = _snip(t, _NO_DATA.search(t))
        return spec
    da = _norm(data_amount)
    m = re.match(r"^" + _NUM + r"\s*(GB|MB)\s*/\s*day$", da, re.I)
    # the title's own "7GB" / "完全無制限" beats a crawler label read as "7GB/day"
    if m and not (_TOTAL.search(t) or _UNLIMITED.search(t)):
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
    bare = next((b for b in _BARE_G.finditer(t) if not 2 <= float(b.group(1)) <= 6), None)
    if bare:
        spec.data_kind, spec.data_total_mb = ("unlimited_throttled" if thr else "total"), _mb(bare.group(1), "GB")
        spec.evidence["data_kind"] = _snip(t, bare)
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


# ── carriers / network / destination ─────────────────────────────────────────
# Destination carriers. Aliases are matched on NFKC-lowercased text; ASCII ones need word boundaries.
CARRIERS: dict[str, dict[str, tuple[str, ...]]] = {
    "kr": {"skt": ("skt", "sk telecom", "sktelecom", "skテレコム", "sk텔레콤", "에스케이텔레콤", "sk公式"),
           "kt": ("kt", "kt olleh", "olleh", "ktテレコム", "케이티"),
           "lgu": ("lg u+", "lgu+", "lg u plus", "lgu", "uplus", "lg", "lgユープラス", "ユープラス", "엘지유플러스", "유플러스")},
    "jp": {"docomo": ("docomo", "ntt docomo", "ドコモ", "도코모"), "au": ("kddi", "au by kddi"),
           "softbank": ("softbank", "soft bank", "ソフトバンク", "소프트뱅크"), "rakuten": ("rakuten mobile", "楽天モバイル", "라쿠텐")},
    "vn": {"viettel": ("viettel", "ベトテル"), "vinaphone": ("vinaphone", "vina phone", "vnpt"),
           "mobifone": ("mobifone", "mobi phone"), "vietnamobile": ("vietnamobile", "vietnam mobile")},
    "tw": {"chunghwa": ("chunghwa", "中華電信", "中华电信", "cht", "청화텔레콤"), "taiwan_mobile": ("taiwan mobile", "台灣大哥大", "台湾大哥大", "twm"),
           "fareastone": ("far eastone", "far eas tone", "遠傳", "远传", "fet")},
    "hk": {"cmhk": ("cmhk", "china mobile hong kong", "中國移動香港", "中国移動香港"), "csl": ("csl", "1o1o", "pccw-hkt", "hkt"),
           "smartone": ("smartone", "smart one"), "three_hk": ("3hk", "3 hong kong", "three hk", "3香港")},
    "mo": {"ctm": ("ctm", "macau telecom", "澳門電訊"), "china_telecom_macau": ("china telecom macau", "中國電信澳門"),
           "three_macau": ("3 macau", "three macau", "hutchison telephone macau")},
    "th": {"ais": ("ais", "advanced info service"), "dtac": ("dtac",), "truemove": ("truemove", "truemove h", "true move", "true move h")},
    "us": {"att": ("at&t",), "tmobile": ("t-mobile", "tmobile", "t mobile", "tmo"), "verizon": ("verizon", "ベライゾン")},
    "cn": {"china_mobile": ("china mobile", "中国移動", "中國移動", "中国移动"), "china_unicom": ("china unicom", "中国聯通", "中國聯通", "中国联通"),
           "china_telecom": ("china telecom", "中国電信", "中國電信", "中国电信")},
}
_ASCII_ALIAS = re.compile(r"[a-z0-9&+.\- ]+")
# A claim that the line is the carrier's own (not a roaming partner).
_OFFICIAL = re.compile(r"公式|公認|正規(?!卸)|純正|直営|認証(?!不要)|official|genuine|authori[sz]ed|정품|공식", re.I)
_LOCAL_LINE = re.compile(r"現地回線|現地キャリア|公式キャリア|ローカル回線|ロカール|local\s*(?:sim|network|carrier|line)|현지망|현지\s*통신사|\(로컬\)", re.I)
_ROAMING = re.compile(r"ローミング\s*SIM|国際ローミング|roaming\s*(?:sim|esim|in)|seamless roaming|로밍", re.I)
_NO_ROAMING = re.compile(r"ローミング不要|非ローミング|no roaming|로밍\s*아님", re.I)
_UNAVAILABLE = re.compile(r"[^\s|｜]{0,24}?(?:では|は)?(?:利用|使用|ご利用)不可|[^\s|]{0,24}?\s*not (?:available|supported)", re.I)
_NOT_A_PLAN = re.compile(r"travel router|for (?:travel )?routers|sim card reader|sim adapter|eject pin|SIMカードリーダー|only receive", re.I)


def _alias_hit(lower: str, alias: str) -> re.Match | None:
    a = re.escape(alias.lower())
    if _ASCII_ALIAS.fullmatch(alias.lower()):
        return re.search(rf"(?<![a-z0-9]){a}(?![a-z])", lower)
    return re.search(a, lower)


def classify_carriers(text: str, country: str | None) -> tuple[list[str], dict[str, str]]:
    """Carriers of `country` the text names, with the matched snippet per carrier."""
    t = _norm(text).lower()
    found: dict[str, str] = {}
    for code, aliases in CARRIERS.get(country or "", {}).items():
        for alias in aliases:
            m = _alias_hit(t, alias)
            if m:
                found[code] = _snip(t, m)
                break
    return sorted(found), found


def classify_network(text: str, *, carriers: list[str], has_phone: bool | None, scope: str) -> tuple[str, str | None]:
    t = _norm(text)
    if _NO_ROAMING.search(t) is None:
        r = _ROAMING.search(t)
        if r:
            return "roaming", _snip(t, r)
    if has_phone and scope != "global":  # a destination number; "USA + Mexico" plans are still US lines
        return "local", "destination phone number"
    for pat in (_LOCAL_LINE, _OFFICIAL if carriers else None):
        m = pat.search(t) if pat else None
        if m:
            # 公式キャリア回線 / "SKT公式" / "Mobifone正規回線"; DeSiM正規卸 (a wholesaler) is excluded above
            return "local", _snip(t, m)
    if has_phone and carriers:
        return "local", "phone number on a named carrier"
    if scope in ("regional", "global"):
        return "roaming", f"multi-country plan ({scope})"
    return "unknown", None


def classify_destination(text: str, target_country: str | None, home_country: str | None = None) -> tuple[str, str | None]:
    """ok: target named (or nothing contradicts it) / unverified: a region plan that does not name it / off:<why>."""
    t = _norm(text)
    m = _NOT_A_PLAN.search(t)
    if m:
        return "off:not_a_plan", _snip(t, m)
    if not target_country or target_country not in _DEST_RE:
        return "ok", None
    t = _UNAVAILABLE.sub(" ", t)  # "香港・マカオは利用不可" names the place it does NOT cover
    if _DEST_RE[target_country].search(t):
        return "ok", None
    if target_country in _TWIN and any(_DEST_RE[c].search(t) for c in _TWIN):
        return "ok", None
    named = sorted(c for c, r in _DEST_RE.items() if c not in (home_country, target_country) and r.search(t))
    g = _GLOBAL.search(t)
    eu = _DEST_RE["eu"].search(t) if "eu" in named else None
    # A Europe plan stays off even if a bonus says "calls to Worldwide"; a title that leads with Worldwide is global.
    if eu and not (g and g.start() < eu.start()):
        return "off:" + "+".join(named), "countries:" + ",".join(named)
    if g:
        return "unverified", "global plan"
    asian_region = re.search(r"アジア|asia|아시아|東南|southeast|周遊|countries|か国|カ国|ヶ国|개국", t, re.I)
    if asian_region:
        return "unverified", _snip(t, asian_region)
    if named:
        return f"off:{'+'.join(named)}", "countries:" + ",".join(named)
    return "ok", None


def classify(text: str, *, data_amount: str | None = None, target_country: str | None = None,
             home_country: str | None = None) -> PlanSpec:
    spec = classify_data(text, data_amount)
    spec.has_phone_number, ev = classify_phone(text)
    if ev:
        spec.evidence["has_phone_number"] = ev
    spec.plan_scope, ev = classify_scope(text, target_country, home_country)
    if ev:
        spec.evidence["plan_scope"] = ev
    spec.carriers, hits = classify_carriers(text, target_country)
    if hits:
        spec.evidence["carriers"] = "; ".join(f"{k}:{v}" for k, v in hits.items())
    spec.network_type, ev = classify_network(text, carriers=spec.carriers, has_phone=spec.has_phone_number,
                                             scope=spec.plan_scope)
    if ev:
        spec.evidence["network_type"] = ev
    spec.destination, ev = classify_destination(text, target_country, home_country)
    if ev and spec.destination != "ok":
        spec.evidence["destination"] = ev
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
