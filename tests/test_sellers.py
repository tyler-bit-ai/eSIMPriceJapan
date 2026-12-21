import pytest

from app.sellers import canonical_seller


@pytest.mark.parametrize("raw,expected", [
    ("ジェスロモバイルジャパン", "Jethro Mobile"), ("Jethro Trading Ltd.", "Jethro Mobile"),
    ("株式会社DHA Corporation", "DHA Corporation"), ("KANAGAWAストア", "KANAGAWA"),
    ("正規eSIM 即時対応 180万枚突破 ...", "正規eSIM 即時対応"), ("ESIMTONG 公式ストア", "ESIMTONG"),
    ("TSIM Cards", "TSIM Cards"), (None, None),
])
def test_canonical_seller(raw, expected):
    assert canonical_seller(raw) == expected
