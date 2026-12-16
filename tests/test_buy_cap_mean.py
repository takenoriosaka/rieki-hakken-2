"""
仕入れ上限 = メルカリ売り切れの「平均」× 割合（既定 50%）の確認（ネットにはつながない）。2026-12-16 追加。
  a) 売り切れ3件以上: 平均（上下10%を除いた分）× 割合。中央値ではない
  b) 売り切れ3件未満: 登録した相場 × 割合
  c) ログの「[仕入れ上限]」行に 件数・最高・最低・平均・中央値 が出る
  d) 既定の割合は 50%（model_match・app.py・画面）

  ./venv/bin/python tests/test_buy_cap_mean.py      # 成功なら "OK" と出る
"""

import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import free_research  # noqa: E402
import model_match as mm  # noqa: E402

ENTRY = {"id": "t1", "brand": "タトラス", "name": "アゴルド", "price": 50000, "words": ["タトラス アゴルド"]}


def _market(prices):
    rows = [{"price": p, "title": "TATRAS アゴルド ダウン", "url": f"u{i}", "cat": None} for i, p in enumerate(prices)]
    saved = free_research._sold_items
    free_research._sold_items = lambda page, q, count, hours: rows
    try:
        e = dict(ENTRY)
        return mm.sold_market(None, e, "タトラス", {}, [], mm.name_terms(e, "タトラス"))
    finally:
        free_research._sold_items = saved


def test_mean_not_median():
    mk = _market([40000, 50000, 90000])     # 平均 60,000・中央値 50,000
    assert mk["enough"] and mk["source"] == "sold", mk
    assert mk["base"] == 60000 and mk["mean"] == 60000 and mk["median"] == 50000, mk
    cap, basis = mm.buy_cap(mk, 0.5)
    assert cap == 30000, cap
    for word in ("3件", "最高 ¥90,000", "最低 ¥40,000", "平均 ¥60,000", "中央値 ¥50,000", "平均 ¥60,000 × 50% → 仕入れ上限 ¥30,000"):
        assert word in basis, (word, basis)


def test_trimmed_mean():
    # 10件以上は上下10%（1件ずつ）を除いて平均する（偽物・まとめ売りの混入を除く。中央値と同じ考え方）
    prices = [1000] + [50000] * 8 + [500000]
    mk = _market(prices)
    assert mk["n"] == 10 and mk["used"] == 8 and mk["base"] == 50000, mk
    assert mk["max"] == 500000 and mk["min"] == 1000      # 最高・最低は取れた売り切れ全部
    cap, basis = mm.buy_cap(mk, 0.5)
    assert cap == 25000 and "上下10%の 2件を除いた 8件" in basis, basis


def test_not_enough_uses_registered():
    mk = _market([40000, 90000])
    assert not mk["enough"] and mk["source"] == "registered" and mk["base"] == 50000, mk
    cap, basis = mm.buy_cap(mk, 0.5)
    assert cap == 25000 and "登録した相場 ¥50,000 × 50%" in basis, basis


def test_defaults_50():
    assert mm.DEFAULT_BUY_RATIO == 0.50
    app_src = open(os.path.join(BASE, "app.py"), encoding="utf-8").read()
    assert re.search(r'_to_int\(req\.get\("buy_ratio"\), 50\)', app_src)
    js = open(os.path.join(BASE, "local_ui", "model_reg.js"), encoding="utf-8").read()
    assert "const MR_BUY_RATIO_DEFAULT = 50;" in js and "rieki-mr-buy-ratio-v3" in js
    # 前の版で保存した割合（v2）は読まずに消す＝一度だけ 50% に戻る
    assert "removeItem('rieki-mr-buy-ratio-v2')" in js and "getItem('rieki-mr-buy-ratio-v2')" not in js


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
