"""
検索ワード・型番のモデルは「仕入れ上限」だけで判定することの確認（ネットにはつながない）。2026-12-03 追加。
  a) 上限内なら、計算上の利益がマイナス（タイトルに「傷・汚れあり」等）でも消えない
  b) ヤフオクのオークションも、今の値段が入札上限（上限 − 送料）を超えていれば「上限を超えている」
  c) A/B/C の件数は 上限内だけを数える（画面の見出しと同じ）
  d) 楽天市場の検索結果の読み取り（送料無料・送料あり・分からない・売り切れ）

  ./venv/bin/python tests/test_words_cap_rules.py      # 成功なら "OK" と出る
"""

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import analyzer  # noqa: E402
import model_match  # noqa: E402
from models import Deal, Item, MarketPrice  # noqa: E402
from scrapers import rakuten  # noqa: E402


def _deal(tier, over, profit=-5000, url="u"):
    it = Item(title="t", price=29260, url=url, source="yahoo_shopping")
    d = Deal(item=it, keyword="k", mercari_avg_price=0, net_revenue=0, estimated_profit=profit, roi_percent=-17.0)
    d.free_info = {"registered": {"tier": tier, "over_cap": over}} if tier else {"registered": {"level": "strong"}}
    return d


def test_negative_profit_kept():
    # 2026-12-03 のアゴルド: Yahoo!ショッピング ¥29,260（傷・汚れあり）は上限 ¥30,000 以内なのに消えていた
    market = MarketPrice(keyword="タトラス アゴルド", avg_price=50000, median_price=50000, min_price=50000,
                         max_price=50000, sample_count=10)
    it = Item(title="TATRAS アゴルド MTK19A4148 傷・汚れあり", price=29260, url="https://example/1", source="yahoo_shopping")
    d = analyzer.calculate_deal(it, market.keyword, market, commission_rate=0.10, shipping_cost=1000,
                                min_profit=-10**9, sanity=False)
    assert d is not None
    assert d.estimated_profit < 0 and d.roi_percent < 0, d.estimated_profit
    assert model_match.is_words_deal(_deal("A", False))
    assert not model_match.is_words_deal(_deal("", False))   # 写真だけのモデルは従来どおり（最低利益額で判定）
    # 相場の20%未満でも消さない（sanity=False）。通常（sanity=True）は従来どおり除く
    cheap = Item(title="TATRAS アゴルド", price=5000, url="https://example/2", source="mercari_cheap")
    assert analyzer.calculate_deal(cheap, "k", market, min_profit=-10**9, sanity=False) is not None
    assert analyzer.calculate_deal(cheap, "k", market, min_profit=-10**9) is None


def test_auction_over_cap():
    cap = 30000
    # 送料 1,000円 → 入札上限 29,000円。今の値段 29,500円は「上限を超えている」
    assert model_match.is_over_cap(29500 + 1000, cap)
    assert not model_match.is_over_cap(29000 + 1000, cap)   # ちょうど入札上限は上限内
    assert not model_match.is_over_cap(28000 + 1000, cap)


def test_tier_counts():
    ds = [_deal("A", False, url="1"), _deal("A", True, url="2"), _deal("B", False, url="3"),
          _deal("C", False, url="4"), _deal("C", True, url="5"), _deal("", False, url="6")]
    assert model_match.tier_counts(ds) == {"A": 1, "B": 1, "C": 1, "over": 2}
    # 画面に渡す dict の形でも同じ
    rows = [{"free_info": d.free_info} for d in ds]
    assert model_match.tier_counts(rows) == {"A": 1, "B": 1, "C": 1, "over": 2}


def test_rakuten_parse():
    items = [
        {"name": "TATRAS AGORDO 送料無料", "price": 40000, "url": "https://item.rakuten.co.jp/a/1/?variantId=1",
         "isSoldOut": False, "shipping": {"price": 0}, "itemOptions": {"shop39": True, "used": True},
         "images": [{"resizable_url": "https://thumbnail.image.rakuten.co.jp/x.jpg?_ex=${width}x${height}"}]},
        {"name": "TATRAS AGORDO 送料あり", "price": 30000, "url": "https://item.rakuten.co.jp/a/2/",
         "isSoldOut": False, "shipping": {"price": 800}, "itemOptions": {}, "images": []},
        {"name": "TATRAS AGORDO 送料不明", "price": 20000, "url": "https://item.rakuten.co.jp/a/3/",
         "isSoldOut": False, "shipping": {}, "itemOptions": {}, "images": []},
        {"name": "TATRAS AGORDO 売り切れ", "price": 10000, "url": "https://item.rakuten.co.jp/a/4/",
         "isSoldOut": True, "shipping": {"price": 0}, "itemOptions": {}, "images": []},
        {"name": "TATRAS AGORDO 高い", "price": 90000, "url": "https://item.rakuten.co.jp/a/5/",
         "isSoldOut": False, "shipping": {"price": 0}, "itemOptions": {}, "images": []},
    ]
    state = {"state": {"data": {"ichibaSearch": {"items": items, "pagination": {"numFound": 5}}}}}
    html = "<html><script>window.__INITIAL_STATE__ = " + json.dumps(state, ensure_ascii=False) + ";</script></html>"
    raw, total = rakuten._parse_state(html)
    assert total == 5 and len(raw) == 5
    got = [rakuten._to_item(x, 0, 80000, []) for x in raw]
    a, b, c, sold, high = got
    assert a.url == "https://item.rakuten.co.jp/a/1/" and a.shipping == 0 and a.price == 40000
    assert a.image_url.endswith("_ex=500x500")
    assert b.shipping == 800 and b.base_price == 30000 and b.price == 30800
    assert c.shipping is None and c.price == 20000          # 分からない → 呼び出し側で仮の ¥1,000
    assert sold is None and high is None
    # 送料無料ライン（39ショップ）に届かない安い商品は、送料が分からない扱い
    assert rakuten.shipping_of({"price": 2000, "shipping": {"price": 0}, "itemOptions": {"shop39": True}}) is None
    # 送料込みの合計（model_match._buy_total）
    assert model_match._buy_total(b, {})[:2] == (30800, 800)
    assert model_match._buy_total(c, {})[:2] == (21000, 1000)


if __name__ == "__main__":
    test_negative_profit_kept()
    test_auction_over_cap()
    test_tier_counts()
    test_rakuten_parse()
    print("OK")
