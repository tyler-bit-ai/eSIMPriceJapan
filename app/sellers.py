"""One business, several store names. Shared by eSIMPriceJapan / eSIMPriceUSA (keep identical).

Only names that are clearly the same business are merged; anything doubtful stays separate.
"""
from __future__ import annotations

import re
import unicodedata

_ALIASES: tuple[tuple[str, str], ...] = (
    (r"^ジェスロモバイル|^jethro (?:mobile|trading)", "Jethro Mobile"),
    (r"dha corporation", "DHA Corporation"),
    (r"^kanagawa", "KANAGAWA"),
    (r"^sakura (?:&|and) seoul", "Sakura & Seoul eSIM"),
    (r"^simmy\b", "Simmy"),
    (r"^omira", "omira"),
    (r"^正規esim 即時対応", "正規eSIM 即時対応"),
)
_COMPILED = [(re.compile(p, re.I), name) for p, name in _ALIASES]
_SUFFIX = re.compile(r"\s*(?:公式ストア|公式ショップ|公式|qoo10店|ストア)$", re.I)


def canonical_seller(value: str | None) -> str | None:
    s = unicodedata.normalize("NFKC", value or "").strip()
    if not s:
        return None
    for pattern, name in _COMPILED:
        if pattern.search(s):
            return name
    return _SUFFIX.sub("", s).strip() or s
