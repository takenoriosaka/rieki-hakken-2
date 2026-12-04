"""
「正しい / 違う」から覚える仕組みと、種類・形が明らかに違う出品を外す仕組みの確認（ネット・Mac内AI にはつながない）。2026-12-04 追加。
  a) 種類・形の推定（モデル名・検索ワードから）と、画面で選んだ値が優先されること
  b) 文章での除外（ベスト・コート・丈・ブーツの高さ）。付属・2WAY・自分の種類の語が先にあるもの（SEO）は外さない
  c) 画像の AI の答え → 「明らかに違う」ときだけ外す
  d) 「違う」の理由から除外ワードを取り出す（AI なしの簡単な取り出し）
  e) 以前の model_feedback.json（version 1）を引き継ぎ、正しい/違う・理由・覚えた内容が保存・削除できること
  f) 結果への当てはめ: 除外は消さずに印、A（型番一致）は種類・形で外さない、前に「正しい」の出品は外さない

  ./venv/bin/python tests/test_model_learn.py      # 成功なら "OK" と出る
"""

import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_learn as ml  # noqa: E402
import model_match as mm  # noqa: E402
from models import Deal, Item  # noqa: E402

AGORDO = {"id": "56a06e1645", "brand": "タトラス", "name": "アゴルド", "query": "ダウン",
          "words": ["タトラス アゴルド", "TATRAS AGORDO"], "numbers": ["MTK19A4148"], "photos": []}
JACKET = {"id": "aaaaaaaaaa", "brand": "モンクレール", "name": "ダウンジャケット(ブルガリ)", "query": "ダウンジャケット", "photos": []}
COAT = {"id": "bbbbbbbbbb", "brand": "バーバリー", "name": "トレンチコート(ロング)", "query": "トレンチコート", "photos": []}
VEST = {"id": "cccccccccc", "brand": "タトラス", "name": "ダウンベスト(ドラゴ)", "query": "ダウンベスト", "photos": []}
BOOTS = {"id": "dddddddddd", "brand": "シャネル", "name": "ブーツ(スエードロング)", "query": "ブーツ", "photos": []}


def test_shape_infer():
    assert ml.shape_of(AGORDO)["item"] == "" and ml.shape_of(AGORDO)["sleeve"] == "yes"   # 「ダウン」だけ → ベストでないことだけ
    assert ml.shape_of(JACKET)["item"] == "jacket"
    sh = ml.shape_of(COAT)
    assert sh["item"] == "coat" and sh["length"] == "long", sh
    assert ml.shape_of(VEST)["item"] == "vest" and ml.shape_of(VEST)["sleeve"] == "no"
    sb = ml.shape_of(BOOTS)
    assert sb["item"] == "boots" and sb["boot"] == "long" and sb["length"] == "", sb
    # 画面で選んだ値が優先・「判定しない」は空
    e = dict(AGORDO, shape={"item": "jacket"})
    assert ml.shape_of(e)["item"] == "jacket" and ml.shape_of(e)["src"]["item"] == "user"
    e = dict(JACKET, shape={"item": "none"})
    assert ml.shape_of(e)["item"] == ""
    # 写真からの推定は、名前で分からない項目だけに使う
    e = dict(AGORDO, shape_photo={"file": "x", "shape": {"item": "jacket", "sleeve": "yes"}})
    assert ml.shape_of(e)["item"] == "jacket" and ml.shape_of(e)["src"]["item"] == "photo"
    assert ml.clean_shape({"item": "jacket", "length": "bad", "sleeve": "none"}) == {"item": "jacket", "sleeve": "none"}


def test_text_conflict():
    jk = ml.shape_of(dict(AGORDO, shape={"item": "jacket"}))
    tc = ml.text_conflict
    assert tc("TATRAS タトラス ダウンベスト ネイビー 2", "", jk)[0].startswith("ベスト")
    assert tc("タトラス ジレ ダウン 黒", "", jk)[0].startswith("ベスト")
    assert tc("TATRAS ダウンコート AGONA ネイビー", "", jk)[0] == "コートのため"
    # 自分の種類の語が先 → SEO・説明とみなして残す
    assert tc("TATRAS ダウンジャケット ベストにも ネイビー", "", jk)[0] == ""
    assert tc("TATRAS ダウンジャケット 黒 ベスト コート", "", jk)[0] == ""
    # 付属・2WAY・「ベストセラー」は数えない
    assert tc("TATRAS AGORDO 2WAY ダウン ベスト", "", jk)[0] == ""
    assert tc("TATRAS ライナーベスト付き ジャケット", "", jk)[0] == ""
    assert tc("TATRAS ベストセラー ダウンジャケット", "", jk)[0] == ""
    assert tc("TATRAS AGORDO アゴルド ダウンジャケット", "", jk)[0] == ""
    # 「ダウン」だけのモデル（袖ありだけ分かる）: ベストは外す・コートは外さない
    ag = ml.shape_of(AGORDO)
    assert tc("TATRAS ダウンベスト", "", ag)[0].startswith("ベスト")
    assert tc("TATRAS ダウンコート", "", ag)[0] == ""
    # 説明文: タイトルで種類が分からないときだけ。ハッシュタグ・宣伝の行は見ない
    assert tc("TATRAS タトラス 美品 2", "ダウンベストです。サイズ2", ag)[0].endswith("（説明文）")
    assert tc("TATRAS タトラス 美品 2", "とても暖かいです。\n#ダウンベスト #タトラス", ag)[0] == ""
    assert tc("TATRAS ダウンジャケット 美品", "ベストも出品中です", ag)[0] == ""
    # 丈・ブーツの高さ
    co = ml.shape_of(COAT)
    assert tc("バーバリー トレンチコート ショート丈 ベージュ", "", co)[0] == "ショート丈のため"
    assert tc("バーバリー トレンチコート ロング ベージュ", "", co)[0] == ""
    bo = ml.shape_of(BOOTS)
    assert tc("CHANEL ショートブーツ スエード 37", "", bo)[0] == "ショートブーツのため"
    assert tc("CHANEL スニーカー 37", "", bo)[0] == "ブーツではない靴のため"
    assert tc("CHANEL ロングブーツ スエード", "", bo)[0] == ""
    # ベストのモデル: ジャケットは外す・「ダウンベスト」は外さない
    ve = ml.shape_of(VEST)
    assert tc("TATRAS ダウンジャケット 黒", "", ve)[0].startswith("袖のある")
    assert tc("TATRAS ダウンベスト ジャケットにも", "", ve)[0] == ""
    # 覚えた「除外しない言葉」
    assert tc("TATRAS インナーダウンベスト", "", jk, allow=["インナーダウンベスト"])[0] == ""
    # 種類・形が空なら何も外さない
    assert tc("TATRAS ダウンベスト", "", ml.shape_of({"name": "CIMA", "words": ["LTA20A4581"]}))[0] == ""


def test_image_verdict():
    v = ml.image_verdict
    jk = {"item": "", "sleeve": "yes"}
    assert v({"verdict": "clearly_different", "ref_type": "jacket", "cand_type": "vest", "cand_sleeves": "no"}, jk).startswith("ベスト")
    assert v({"verdict": "clearly_different", "ref_type": "jacket", "cand_type": "coat", "ref_length": "short",
              "cand_length": "mid", "cand_sleeves": "yes"}, jk) == "コートのため（画像判定）"
    # 迷っている・同じ種類 → 外さない
    assert v({"verdict": "unsure", "ref_type": "jacket", "cand_type": "vest"}, jk) == ""
    assert v({"verdict": "same_kind", "ref_type": "jacket", "cand_type": "jacket"}, jk) == ""
    # 「明らかに違う」でも具体的な食い違いが無ければ外さない
    assert v({"verdict": "clearly_different", "ref_type": "jacket", "cand_type": "jacket", "ref_length": "short",
              "cand_length": "mid", "cand_sleeves": "yes"}, jk) == ""
    # ブーツの高さ（ショート ↔ ロング）
    assert v({"verdict": "clearly_different", "ref_type": "boots", "cand_type": "boots", "ref_length": "long",
              "cand_length": "short"}, {"item": "boots"}).startswith("ショート")


def test_simple_learn():
    got = ml.simple_learn(AGORDO, "TATRAS タトラス ダウンベスト キッズ 140", "キッズ用のベストだった")
    assert got["by"] == "simple"
    assert "キッズ" in got["words"], got
    assert got["points"] == ["キッズ用のベストだった"]
    # ブランド名・モデル名・型番・どの出品にもある言葉は覚えない
    got = ml.simple_learn(AGORDO, "TATRAS AGORDO MTK19A4148 ダウン 美品", "AGORDO じゃなくて MTK19A4148 でもない ダウン 美品")
    assert got["words"] == [], got
    assert ml.clean_words(dict(AGORDO, shape={"item": "jacket"}), ["ジャケット", "ベスト"], "ダウンベスト ジャケット", "") == ["ベスト"]


class _Tmp:
    def __enter__(self):
        self.dir = tempfile.mkdtemp()
        self.saved = (mm.REG_PATH, mm.FEEDBACK_PATH, ml.LEARN_DIR, ml.ai_ok, ml._save_photo)
        mm.REG_PATH = os.path.join(self.dir, "model_registry.json")
        mm.FEEDBACK_PATH = os.path.join(self.dir, "model_feedback.json")
        ml.LEARN_DIR = os.path.join(self.dir, "learn")
        ml.ai_ok = lambda: False
        ml._save_photo = lambda mid, url: ("", "")
        with open(mm.REG_PATH, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": [dict(AGORDO, price=50000, enabled=True)]}, f, ensure_ascii=False)
        # 2026-11-30 の形（version 1・kind なし）
        with open(mm.FEEDBACK_PATH, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "items": [{"model_id": AGORDO["id"], "model": "タトラス アゴルド", "url": "https://x/old",
                                                "title": "TATRAS ダウン", "source": "rakuma", "date": "2026-12-03T11:00:26",
                                                "tier": "A", "matched": "", "found_by": ""}]}, f, ensure_ascii=False)
        return self

    def __exit__(self, *a):
        mm.REG_PATH, mm.FEEDBACK_PATH, ml.LEARN_DIR, ml.ai_ok, ml._save_photo = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)


def test_records():
    with _Tmp():
        assert ml.rejected_urls(AGORDO["id"]) == {"https://x/old"}          # 以前の「違う」を引き継ぐ
        assert mm.rejected_urls(AGORDO["id"]) == {"https://x/old"}
        ml.add({"kind": "wrong", "model_id": AGORDO["id"], "url": "https://x/1", "title": "TATRAS ダウンベスト キッズ 140",
                "reason": "キッズ用だった"}, learn_async=False)
        ml.add({"kind": "right", "model_id": AGORDO["id"], "url": "https://x/2", "title": "TATRAS AGORDO"}, learn_async=False)
        data = ml.load()
        assert data["version"] == 2 and len(data["items"]) == 3
        assert ml.right_urls(AGORDO["id"]) == {"https://x/2"}
        assert ml.rejected_urls(AGORDO["id"]) == {"https://x/old", "https://x/1"}
        r = ml.rules_of(AGORDO["id"])
        assert [w["word"] for w in r["words"]] == ["キッズ"], r
        assert [p["text"] for p in r["points"]] == ["キッズ用だった"]
        s = ml.summary(AGORDO["id"])
        assert s["count"] == 2 and s["right"] == 1
        pub = ml.public(dict(AGORDO), ml.load())
        assert pub["right"] == 1 and pub["wrong"] == 2 and pub["words"][0]["word"] == "キッズ"
        # 除外した商品で「正しい」→ その言葉を「除外しない言葉」に
        ml.add({"kind": "right", "model_id": AGORDO["id"], "url": "https://x/3", "title": "TATRAS ライナーベスト",
                "excluded_by": "text", "excluded_text": "ライナーベスト"}, learn_async=False)
        assert [a["text"] for a in ml.rules_of(AGORDO["id"])["allow"]] == ["ライナーベスト"]
        # 1件ずつ消せる
        ml.delete_rule(AGORDO["id"], "word", "キッズ")
        ml.delete_rule(AGORDO["id"], "allow", "ライナーベスト")
        ml.delete_rule(AGORDO["id"], "example", "https://x/1")
        r = ml.rules_of(AGORDO["id"])
        assert not r["words"] and not r["allow"] and len(r["points"]) == 1
        assert ml.rejected_urls(AGORDO["id"]) == {"https://x/old"}
        # 押し直し（違う → 正しい）は1件のまま書き換える
        ml.add({"kind": "right", "model_id": AGORDO["id"], "url": "https://x/old", "title": "TATRAS ダウン"}, learn_async=False)
        assert ml.rejected_urls(AGORDO["id"]) == set() and len(ml.load()["items"]) == 3


def _deal(url, title, tier, over=False, sim=0.7):
    it = Item(title=title, price=20000, url=url, source="mercari_cheap", image_url="")
    d = Deal(item=it, keyword="k", mercari_avg_price=0, net_revenue=0, estimated_profit=1000, roi_percent=5.0)
    d.free_info = {"registered": {"id": AGORDO["id"], "tier": tier, "over_cap": over, "similarity": sim}}
    return d


def test_apply():
    with _Tmp():
        ml.add({"kind": "right", "model_id": AGORDO["id"], "url": "https://x/right", "title": "TATRAS ダウンベスト"}, learn_async=False)
        data = ml.load()
        ml._rules(data, AGORDO["id"])["words"].append({"word": "キッズ", "from": "", "date": "", "by": "ai"})
        ml.save(data)
        deals = [_deal("https://x/a", "TATRAS MTK19A4148 ダウンベスト", "A"),     # A は種類で外さない
                 _deal("https://x/b", "TATRAS ダウンベスト 黒", "C"),              # 外す（ベスト）
                 _deal("https://x/c", "TATRAS AGORDO ダウンジャケット キッズ", "B"),  # 覚えた除外ワード
                 _deal("https://x/right", "TATRAS ダウンベスト", "C"),             # 前に「正しい」→ 外さない
                 _deal("https://x/d", "TATRAS AGORDO ダウンジャケット", "B")]
        ml.reset_stats()
        ml.apply(dict(AGORDO), deals, {}, {"model_shape_image_check": False})
        ex = {d.item.url: (d.free_info["registered"].get("excluded") or {}).get("by") for d in deals}
        assert ex == {"https://x/a": None, "https://x/b": "text", "https://x/c": "learned", "https://x/right": None,
                      "https://x/d": None}, ex
        assert deals[3].free_info["registered"]["learn"]["right_before"]
        assert len(deals) == 5     # 消さない
        tc = mm.tier_counts(deals)
        assert tc["A"] == 1 and tc["B"] == 1 and tc["C"] == 1 and tc["excluded"] == 2, tc


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
