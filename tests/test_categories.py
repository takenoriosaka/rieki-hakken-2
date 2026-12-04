"""
登録モデルのカテゴリー（メルカリのカテゴリー）でカテゴリー違いの出品を外す仕組みの確認（ネットにはつながない）。2026-12-04 追加。
  a) メルカリのカテゴリーID → 名前の並び、各サイトのカテゴリー名 → 性別・種類
  b) 食い違いの強さ（ベスト⇔ジャケット = strong、ダウン⇔ブルゾン・性別違い = weak、「ジャケット・アウター」だけ = なし）
  c) 名前からの推定・カテゴリーから種類・袖・丈（ダウンベスト→ベスト・袖なし、ロングコート→コート・ロング）
  d) 結果への当てはめ: strong は A 以外を外す、weak は C・写真だけのモデルだけ外す、A は外さない、理由は「カテゴリーが○○のため」
  e) 相場（売れ値）: カテゴリー違い（strong）は外す、型番一致は外さない
  f) ラクマ・ヤフオク・Yahoo!フリマ・楽天の検索結果からカテゴリーを読む

  ./venv/bin/python tests/test_categories.py      # 成功なら "OK" と出る
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import categories as cat  # noqa: E402
import model_learn as ml  # noqa: E402
import model_match as mm  # noqa: E402
from models import Deal, Item  # noqa: E402

AGORDO = {"id": "56a06e1645", "brand": "タトラス", "name": "アゴルド", "query": "ダウン",
          "words": ["タトラス アゴルド", "TATRAS AGORDO"], "numbers": ["MTK19A4148"], "photos": [],
          "category": {"id": "318"}}
DRAGO = {"id": "7a2883b459", "brand": "タトラス", "name": "ダウンベスト(ドラゴ)", "query": "ダウンベスト", "photos": [],
         "category": {"id": "334"}}


def test_tree_and_classify():
    assert cat.mercari_path("318") == ["ファッション", "メンズ", "ジャケット・アウター", "ダウンジャケット"]
    assert cat.mercari_path("999999999") == []
    c = cat.classify(cat.mercari_path("334"))
    assert c["gender"] == "men" and c["kind"] == "vest", c
    assert cat.classify(cat.mercari_path("141"))["gender"] == "women"
    assert cat.classify(cat.mercari_path("31"))["kind"] == "outer"
    assert cat.classify(cat.mercari_path("8747"))["kind"] == "shoes"         # ブーツ・革靴 > ローファー
    assert cat.classify(cat.mercari_path("1487"))["kind"] == "boots"         # ブーツ・革靴 > サイドゴアブーツ
    assert cat.classify(cat.mercari_path("8744"))["kind"] == ""              # ブーツ・革靴 > その他 = どちらとも言えない
    assert cat.classify(cat.mercari_path("1498"))["boot"] == "long"
    assert cat.classify(cat.mercari_path("7807"))["kind"] == "kids"
    assert cat.classify(cat.mercari_path("7383"))["kind"] == "other"         # フィギュア
    assert cat.classify(cat.mercari_path("364"))["kind"] == "jacket"         # スーツ > ビジネスジャケット
    assert cat.classify(cat.mercari_path("365"))["kind"] == "vest"           # スーツ > スーツベスト
    # 他のサイトの名前
    assert cat.classify(["メンズファッション", "ジャケット、上着", "ジャンパー、ブルゾン", "ジャンパー、ブルゾン一般", "Lサイズ"])["kind"] == "jacket"
    assert cat.classify(["ファッション", "メンズファッション", "ジャケット", "ダウンベスト"])["kind"] == "vest"
    assert cat.classify(["メンズ", "ジャケット/アウター", "ダウンジャケット"])["kind"] == "down"
    assert cat.classify(["", "メンズファッション", "コート・ジャケット"])["kind"] == "outer"     # 楽天（粗い）
    assert cat.classify(["レディース", "ワンピース", "ジャンパースカート"])["kind"] != "jacket"
    assert cat.classify([])["kind"] == ""


def test_conflict():
    m = cat.of_entry(AGORDO)
    assert m["text"] == "メンズ > ジャケット・アウター > ダウンジャケット"
    assert cat.check(AGORDO, cat.mercari_path("334"), m)[0] == "strong"      # ベスト
    p, why = cat.check(AGORDO, ["メンズファッション", "トップス", "Tシャツ・カットソー"], m)
    assert p == "strong" and why == "カテゴリーが「メンズのTシャツ・カットソー」のため", why
    assert cat.check(AGORDO, cat.mercari_path("330"), m)[0] == "weak"        # ブルゾン（付け間違いもある）
    assert cat.check(AGORDO, cat.mercari_path("141"), m)[0] == "weak"        # レディースのダウンジャケット
    assert cat.check(AGORDO, cat.mercari_path("31"), m)[0] == ""             # 「ジャケット・アウター」だけ
    assert cat.check(AGORDO, cat.mercari_path("318"), m)[0] == ""
    assert cat.check(AGORDO, ["", "メンズファッション", "コート・ジャケット"], m)[0] == ""
    assert cat.check(AGORDO, cat.mercari_path("7807"), m)[0] == "strong"     # キッズ
    assert cat.check(AGORDO, None, m)[0] == ""
    both = dict(AGORDO, category={"id": "318", "both": True})
    assert cat.check(both, cat.mercari_path("141"))[0] == ""                 # 性別を問わない
    v = cat.of_entry(DRAGO)
    assert cat.check(DRAGO, cat.mercari_path("318"), v)[0] == "strong"
    assert cat.check(DRAGO, ["メンズファッション", "トップス", "ベスト・ジレ"], v)[0] == ""
    tj = {"category": {"id": "314", "both": True}}                         # テーラードジャケット
    assert cat.check(tj, cat.mercari_path("137"))[0] == ""                   # レディースのテーラードジャケット
    assert cat.check(tj, cat.mercari_path("330"))[0] == "weak"               # ブルゾン
    assert cat.check(tj, cat.mercari_path("364"))[0] == "weak"               # スーツ > ビジネスジャケット（名前が違う）
    tr = {"category": {"id": "326", "both": True}}                         # トレンチコート
    assert cat.check(tr, cat.mercari_path("150"))[0] == ""                   # トレンチコート・スプリングコート
    rd = {"category": {"id": "317", "both": True}}
    assert cat.check(rd, cat.mercari_path("1441"))[0] == ""                  # レディース > レザージャケット・ライダース > ダブルライダース
    assert cat.check(tj, ["メンズファッション", "ジャケット、上着", "テーラードジャケット", "Lサイズ"])[0] == ""
    # タイトルを信じる（カテゴリーの付け間違い）
    bt = {"category": {"id": "177", "both": True}}
    assert cat.check(bt, ["レディースファッション", "化粧ポーチ"], None, "BOTTEGA VENETA サイドゴアブーツ")[0] == ""
    assert cat.check(bt, ["レディースファッション", "化粧ポーチ"], None, "BOTTEGA VENETA ポーチ")[0] == "strong"
    assert cat.check(DRAGO, cat.mercari_path("141"), None, "TATRAS◆ダウンベスト/1/ウール")[0] == "weak"   # 種類は合う・性別だけ違う
    assert cat.check(DRAGO, cat.mercari_path("318"), None, "TATRAS◆ダウンベスト/1/ウール")[0] == ""
    assert cat.check(AGORDO, cat.mercari_path("334"), None, "TATRAS ダウン ベスト")[0] == "strong"
    assert cat.check(AGORDO, cat.mercari_path("334"), None, "TATRAS アゴルド ダウンジャケット")[0] == ""
    boots = {"category": {"id": "1498"}}
    assert cat.check(boots, cat.mercari_path("1497"))[0] == "weak"           # ロングブーツ ⇔ ブーティ
    assert cat.check(boots, cat.mercari_path("1508"))[0] == "strong"         # サンダル
    setup = {"category": {"id": "1488"}}
    assert cat.check(setup, cat.mercari_path("15"))[0] == "weak"             # セットアップ ⇔ ワンピース
    assert cat.check(setup, cat.mercari_path("20"))[0] == "strong"           # バッグ
    assert cat.exact_match(m, cat.mercari_path("318")) and not cat.exact_match(m, cat.mercari_path("141"))


def test_guess_and_shape():
    assert cat.guess({"name": "ダウンベスト(ドラゴ)", "query": "ダウンベスト"}) == {"id": "334", "both": True}
    assert cat.guess({"name": "アゴルド", "query": "ダウン"}) == {"id": "318", "both": True}
    assert cat.guess({"name": "ムートンコート(ボア)", "query": ""}) == {"id": "1447"}
    assert cat.guess({"name": "ロングパーカー(黒)", "query": ""}) == {}
    assert cat.guess({"name": "ダウンジャケット＋ベスト", "query": "ブーツ"}) == {}
    assert cat.shape_from(DRAGO) == {"item": "vest", "sleeve": "no"}
    assert cat.shape_from({"category": {"id": "149"}}) == {"item": "coat", "sleeve": "yes", "length": "long"}   # ロングコート
    assert cat.shape_from(AGORDO) == {"sleeve": "yes"}         # ダウンジャケット（ロングのダウンコートも入る）
    assert cat.shape_from({"category": {"id": "1498"}}) == {"item": "boots", "boot": "long"}
    # model_learn の種類・形: 画面で選んだもの → カテゴリー → 名前 の順
    sh = ml.shape_of({"name": "ドラゴ", "query": "", "category": {"id": "334"}})
    assert sh["item"] == "vest" and sh["sleeve"] == "no" and sh["src"]["item"] == "category"
    sh = ml.shape_of({"name": "ドラゴ", "query": "", "category": {"id": "334"}, "shape": {"item": "jacket"}})
    assert sh["item"] == "jacket" and sh["src"]["item"] == "user"
    assert cat.clean({"id": "334", "both": 1}) == {"id": "334", "both": True}
    assert cat.clean({"id": "7383"}) == {} and cat.clean({"id": "x"}) == {} and cat.clean(None) == {}
    t = cat.ui_tree()
    assert t["men"][1]["name"] == "ジャケット・アウター" and any(c["name"] == "ダウンベスト・キルティングベスト" for c in t["men"][1]["children"])


def _deal(url, title, tier, names, sim=0.7):
    it = Item(title=title, price=20000, url=url, source="mercari_cheap", image_url="", category=names)
    d = Deal(item=it, keyword="k", mercari_avg_price=0, net_revenue=0, estimated_profit=1000, roi_percent=5.0)
    d.free_info = {"registered": {"id": AGORDO["id"], "tier": tier, "over_cap": False, "similarity": sim}}
    return d


def test_apply():
    import tempfile
    import shutil
    d0 = tempfile.mkdtemp()
    saved = (mm.FEEDBACK_PATH,)
    mm.FEEDBACK_PATH = os.path.join(d0, "model_feedback.json")
    try:
        vest, blouson, same = cat.mercari_path("334"), cat.mercari_path("330"), cat.mercari_path("318")
        deals = [_deal("https://x/a", "TATRAS MTK19A4148", "A", vest),             # A は外さない
                 _deal("https://x/b", "TATRAS AGORDO", "B", vest),                  # strong → 外す
                 _deal("https://x/c", "TATRAS AGORDO", "B", blouson),               # weak・B → 残す
                 _deal("https://x/d", "TATRAS 黒", "C", blouson),                   # weak・C → 外す
                 _deal("https://x/e", "TATRAS 黒", "C", same),                      # 同じ → 残す（画像を省く印）
                 _deal("https://x/f", "TATRAS 黒", "C", None),                      # カテゴリー不明 → 残す
                 _deal("https://x/g", "TATRAS 黒", None, blouson)]                  # 写真だけのモデル・weak → 外す
        ml.reset_stats()
        ml.apply(dict(AGORDO), deals, {}, {"model_shape_image_check": False})
        ex = {d.item.url[-1]: (d.free_info["registered"].get("excluded") or {}).get("by") for d in deals}
        assert ex == {"a": None, "b": "category", "c": None, "d": "category", "e": None, "f": None, "g": "category"}, ex
        assert deals[1].free_info["registered"]["excluded"]["reason"] == "カテゴリーが「メンズのダウンベスト・キルティングベスト」のため"
        assert deals[4].free_info["registered"].get("category_same")
        assert ml.stats["category_excluded"] == 3
        assert "カテゴリーで除外 3件" in ml.summary_line()
    finally:
        (mm.FEEDBACK_PATH,) = saved
        shutil.rmtree(d0, ignore_errors=True)


def test_sold_market():
    import free_research
    rows = [{"price": 60000, "title": "TATRAS AGORDO ダウン", "url": "u1", "cat": cat.mercari_path("318")},
            {"price": 62000, "title": "TATRAS AGORDO 黒", "url": "u2", "cat": cat.mercari_path("318")},
            {"price": 58000, "title": "TATRAS AGORDO", "url": "u3", "cat": None},
            {"price": 15000, "title": "TATRAS AGORDO ベスト", "url": "u4", "cat": cat.mercari_path("334")},        # 外す
            {"price": 16000, "title": "TATRAS MTK19A4148 ベスト", "url": "u5", "cat": cat.mercari_path("334")},     # 型番一致は残す
            {"price": 59000, "title": "TATRAS AGORDO", "url": "u6", "cat": cat.mercari_path("330")}]               # weak は残す
    saved = free_research._sold_items
    free_research._sold_items = lambda page, q, count, hours: rows
    try:
        e = dict(AGORDO, price=50000)
        mk = mm.sold_market(None, e, "タトラス", {}, mm.number_patterns(e["numbers"]), mm.name_terms(e, "タトラス"), [])
        assert mk["n"] == 5 and mk["cat_out"] == 1, mk
        e2 = dict(e)
        e2.pop("category")
        mk2 = mm.sold_market(None, e2, "タトラス", {}, mm.number_patterns(e["numbers"]), mm.name_terms(e, "タトラス"), [])
        assert mk2["n"] == 6 and mk2["cat_out"] == 0
    finally:
        free_research._sold_items = saved


def test_site_parsers():
    from scrapers import rakuma, yahoo_auctions, yahoo_flea_market
    t = "TATRAS タトラス ベスト ジップアップ タトラス(TATRAS)のメンズのジャケット/アウター(ダウンベスト)の商品詳細ページへのリンク"
    assert rakuma.category_names(t) == ["メンズ", "ジャケット/アウター", "ダウンベスト"]
    t2 = "TATRAS 半袖 XL タトラス(TATRAS)のメンズのトップス(Tシャツ/カットソー(半袖/袖なし))の商品詳細ページへのリンク"
    assert rakuma.category_names(t2) == ["メンズ", "トップス", "Tシャツ/カットソー(半袖/袖なし)"]
    assert rakuma.category_names("") is None
    d = {"categoryPath": [{"id": 0, "name": "オークション"}, {"id": 23000, "name": "ファッション"}, {"id": 23176, "name": "メンズファッション"},
                          {"id": 23196, "name": "ジャケット、上着"}, {"id": 1, "name": "ダウンベスト"}]}
    assert yahoo_auctions._category_names(d) == ["ファッション", "メンズファッション", "ジャケット、上着", "ダウンベスト"]
    assert yahoo_auctions._category_names({}) is None
    raw = {"category": {"id": 48263, "name": "ダウンベスト", "path": [{"id": 1, "name": "shopping"}, {"id": 13457, "name": "ファッション"},
                                                                       {"id": 2495, "name": "メンズファッション"}, {"id": 36583, "name": "ジャケット"},
                                                                       {"id": 48263, "name": "ダウンベスト"}]}}
    assert yahoo_flea_market._category_names(raw) == ["ファッション", "メンズファッション", "ジャケット", "ダウンベスト"]
    from scrapers import mercari
    assert mercari._item_id("https://jp.mercari.com/item/m49698440645") == "m49698440645"
    assert mercari.category_names("334")[-1] == "ダウンベスト・キルティングベスト" and mercari.category_names("") is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
